"""Offline installer and Open WebUI provisioning regression tests."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

HERE=Path(__file__).parent

def load(name):
    spec=importlib.util.spec_from_file_location(name,HERE/(name+'.py'))
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module

install=load('install')
webui=load('configure-webui')

class MockAPI:
    def __init__(self):
        self.connections=[]; self.default='';self.saved=None;self.calls=[];self.verify=True
    def call(self,path,data=None):
        self.calls.append((path,data))
        if path=='/api/models': return {'data':[{'id':'gpt-oss:20b','owned_by':'ollama'}]}
        if path==webui.MODEL_PATH:
            if self.saved is None: raise webui.ApiError(path,404)
            return self.saved
        if path==webui.CONFIG_PATH:
            if data is not None: self.connections=data['TOOL_SERVER_CONNECTIONS']
            return {'TOOL_SERVER_CONNECTIONS':self.connections}
        if path==webui.CONFIG_PATH+'/verify': return {'status':self.verify,'specs':[{}]*20 if self.verify else []}
        if path=='/api/v1/models/create' or path.startswith('/api/v1/models/model/update?'):
            self.saved=data;return data
        if path=='/api/v1/configs/models':
            if data is not None: self.default=data['DEFAULT_MODELS']
            return {'DEFAULT_MODELS':self.default,'DEFAULT_PINNED_MODELS':None,'MODEL_ORDER_LIST':None}
        raise AssertionError(path)

class InstallerTests(unittest.TestCase):
    def test_ledger_secrets_and_idempotence(self):
        with tempfile.TemporaryDirectory() as temp:
            d=Path(temp)/'firefly'
            self.assertTrue(install.create_ledger(d,'UTC'))
            cfg=install.read_env(d/'.env'); db=install.read_env(d/'.db.env'); cron=install.read_env(d/'.cron.env')
            self.assertRegex(cfg['APP_KEY'],r'^[a-f0-9]{32}$')
            self.assertRegex(cfg['STATIC_CRON_TOKEN'],r'^[a-f0-9]{32}$')
            self.assertNotEqual(cfg['APP_KEY'],cfg['STATIC_CRON_TOKEN'])
            self.assertEqual(cfg['DB_PASSWORD'],db['MYSQL_PASSWORD']);self.assertEqual(cfg['STATIC_CRON_TOKEN'],cron['STATIC_CRON_TOKEN'])
            for name in ('.env','.db.env','.cron.env'): self.assertEqual((d/name).stat().st_mode & 0o777,0o600)
            self.assertFalse(install.create_ledger(d,'UTC'))
            self.assertEqual(cfg,install.read_env(d/'.env'))
            (d/'.env').write_text('APP_KEY=\n')
            with self.assertRaises(ValueError): install.create_ledger(d,'UTC')
            self.assertEqual((d/'.env').read_text(),'APP_KEY=\n')
    def test_env_preservation_and_duplicate_guard(self):
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp)/'.env';p.write_text('# settings\nUNCHANGED=yes\nTZ=UTC\n')
            install.update_env(p,{'TZ':'Europe/Athens','NEW':'value'})
            self.assertEqual(p.read_text(),'# settings\nUNCHANGED=yes\nTZ=Europe/Athens\nNEW=value\n')
            p.write_text('TZ=UTC\nTZ=UTC\n')
            with self.assertRaises(ValueError): install.update_env(p,{'TZ':'UTC'})
    def test_backend_flags(self):
        self.assertEqual(install.compose_command('cpu'),['docker','compose','-f','compose.yaml'])
        self.assertTrue(install.compose_command('windows')[-1].endswith('compose.windows.yaml'))
        self.assertTrue(install.compose_command('amd')[-1].endswith('compose.amd.yaml'))

    def test_equal_amd_device_groups_use_single_group_overlay(self):
        same={'AMD_RENDER_GID':'1000','AMD_VIDEO_GID':'1000'}
        distinct={'AMD_RENDER_GID':'1000','AMD_VIDEO_GID':'1001'}
        self.assertEqual(install.compose_command('amd',same)[-1],'compose.amd-single-group.yaml')
        self.assertEqual(install.compose_command('amd',distinct)[-1],'compose.amd.yaml')

class WebUITests(unittest.TestCase):
    def test_create_preserve_default_and_connections(self):
        api=MockAPI();api.default='another-model';old={'url':'http://example.invalid','info':{'id':'other'}};api.connections=[old]
        webui.provision(api,'local-admin','gpt-oss:20b',32768)
        self.assertEqual(api.connections[0],old);self.assertEqual(api.default,'another-model')
        self.assertEqual(api.saved['params']['system'],(webui.ROOT/'prompts/financial-analyst-strict.md').read_text())
        self.assertEqual(api.saved['params']['num_ctx'],32768);self.assertTrue(api.saved['meta']['firefly_managed'])
        old_saved=json.dumps(api.saved);api.calls=[]
        webui.provision(api,'local-admin','gpt-oss:20b',65536)
        self.assertEqual(json.dumps(api.saved),old_saved);self.assertFalse(any(data is not None for path,data in api.calls))
    def test_refresh_opt_in_and_default(self):
        api=MockAPI();webui.provision(api,'local-admin','gpt-oss:20b',32768)
        self.assertEqual(api.default,webui.MODEL_ID)
        api.saved['params']['custom_parameter']=True
        webui.provision(api,'local-admin','gpt-oss:20b',65536,refresh=True)
        self.assertTrue(api.saved['params']['custom_parameter']);self.assertEqual(api.saved['params']['num_ctx'],65536)
        self.assertEqual(len(api.connections),1)
    def test_no_write_when_verification_fails_or_collision(self):
        api=MockAPI();api.verify=False
        with self.assertRaises(RuntimeError):webui.provision(api,'admin','gpt-oss:20b',32768)
        self.assertIsNone(api.saved);self.assertEqual(api.connections,[])
        api.saved={'meta':{}}
        with self.assertRaises(RuntimeError):webui.provision(api,'admin','gpt-oss:20b',32768,refresh=True)
        api.saved=None;api.connections=[{'url':'http://other','info':{'id':webui.CONNECTION_ID}}]
        with self.assertRaises(RuntimeError):webui.provision(api,'admin','gpt-oss:20b',32768)
    def test_invalid_context(self):
        with self.assertRaises(ValueError):webui.make_preset('gpt-oss:20b',2048,'test','prompt',4096)

if __name__=='__main__':unittest.main()
