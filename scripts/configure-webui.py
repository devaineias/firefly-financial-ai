#!/usr/bin/env python3
"""Provision the local Open WebUI assistant with the signed-in administrator.
No database manipulation, saved passwords, remote API calls or blind overwrite.
"""
import argparse
import getpass
import http.cookiejar
import json
from pathlib import Path
import sys
import urllib.error
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
BASE = 'http://127.0.0.1:3000'
MODEL_ID = 'firefly-financial-ai'
CONNECTION_ID = 'finance-analytics'
MCP_URL = 'http://finance-analytics:8000/mcp'
CONFIG_PATH = '/api/v1/configs/tool_servers'
MODEL_PATH = '/api/v1/models/model?id=' + MODEL_ID

class ApiError(RuntimeError):
    def __init__(self, path, status):
        self.status = status
        super().__init__(f'Open WebUI {path.split("?")[0]}: HTTP {status}. Check version, login and settings.')

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

class LocalAPI:
    def __init__(self):
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect(),
                            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.token = None

    def call(self, path, data=None):
        if not path.startswith('/') or path.startswith('//'):
            raise ValueError('Expected a local API path.')
        headers = {'Accept':'application/json'}
        if data is not None: headers['Content-Type'] = 'application/json'
        if self.token: headers['Authorization'] = 'Bearer ' + self.token
        req = urllib.request.Request(BASE + path, headers=headers,
                        data=None if data is None else json.dumps(data).encode())
        try:
            with self.opener.open(req, timeout=45) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            # Never print a server-supplied response body; it may contain private data.
            raise ApiError(path, error.code) from None
        except (urllib.error.URLError, TimeoutError, ValueError):
            raise RuntimeError('Local Open WebUI unavailable or returned invalid JSON.') from None

    def login(self):
        if not sys.stdin.isatty(): raise ValueError('Run provisioning in an interactive terminal; do not pipe passwords.')
        email = input('Open WebUI administrator email: ').strip()
        password = getpass.getpass('Open WebUI password (not saved): ')
        try:
            user = self.call('/api/v1/auths/signin', {'email':email,'password':password})
        finally:
            del password
        if user.get('role') != 'admin' or not user.get('id'):
            raise RuntimeError('Use the local administrator account; MFA/SSO may require manual setup.')
        self.token = user.get('token')  # Newer versions may use HTTP-only session cookie instead.
        return user['id']


def choose_connection(connections, user_id):
    """Reuse a safe existing local connection, preserving all other connections."""
    for conn in connections:
        ident = (conn.get('info') or {}).get('id')
        matches_url = conn.get('url','').rstrip('/') == MCP_URL
        if ident == CONNECTION_ID and not matches_url:
            raise RuntimeError('Connection ID finance-analytics is already used by another server.')
        if matches_url:
            if (conn.get('type') != 'mcp' or conn.get('auth_type') != 'none'
                    or not (conn.get('config') or {}).get('enable') or not ident
                    or conn.get('headers') or conn.get('forward_cookies')):
                raise RuntimeError('Existing local analytics connection is disabled or customized. Review in Settings.')
            return conn, False
    return {'url':MCP_URL,'path':'','type':'mcp','auth_type':'none','key':'',
            'config':{'enable':True,'access_grants':[{'principal_type':'user','principal_id':user_id,'permission':'read'}],
                      'access_control':{'read':{'user_ids':[user_id],'group_ids':[]},'write':{'user_ids':[user_id],'group_ids':[]}}},
            'info':{'id':CONNECTION_ID,'name':'Firefly Financial Analytics','description':'Read-only financial analytics'}}, True


def make_preset(model, context, conn_id, prompt, output_tokens):
    if not 16384 <= context <= 131072 or not 1024 <= output_tokens <= min(16384, context//4):
        raise ValueError('Context 16384–131072; output tokens 1024–16384 and at most one quarter of context.')
    params = {'system':prompt, 'function_calling':'native','num_ctx':context,
              'max_tokens':output_tokens,'keep_alive':'5m'}
    if model.startswith('gpt-oss:') or model == 'gpt-oss': params['think'] = 'medium'
    return {'id':MODEL_ID,'name':'Firefly Financial AI','base_model_id':model,'is_active':True,
            'meta':{'description':'Local, read-only financial analytics with verified ledger tools.',
                    'toolIds':['server:mcp:'+conn_id], 'firefly_managed':True,
                    'capabilities':{'web_search':False,'image_generation':False,'code_interpreter':False}},
            'params':params,'access_grants':[]}


def preferences(api, make_default=False, lock_signup=False, default_if_empty=False):
    if make_default or default_if_empty:
        defaults = api.call('/api/v1/configs/models')
        if make_default or not defaults.get('DEFAULT_MODELS'):
            defaults['DEFAULT_MODELS'] = MODEL_ID
            api.call('/api/v1/configs/models', defaults)
    if lock_signup:
        config = api.call('/api/v1/auths/admin/config')
        if config.get('ENABLE_SIGNUP'):
            config['ENABLE_SIGNUP'] = False
            api.call('/api/v1/auths/admin/config',config)


def provision(api, user_id, model, context, output_tokens=4096, refresh=False, make_default=False, lock_signup=False):
    available = api.call('/api/models')
    if not any(row.get('id') == model and row.get('owned_by') == 'ollama' for row in available.get('data', [])):
        raise RuntimeError('Base model not listed as a local Ollama model in Open WebUI. Pull it and verify the Ollama connection first.')
    try:
        existing = api.call(MODEL_PATH)
    except ApiError as error:
        if error.status != 404: raise
        existing = None
    if existing is not None and not existing.get('meta',{}).get('firefly_managed'):
        raise RuntimeError('A custom model already uses firefly-financial-ai. It will not be overwritten. Rename it or configure manually.')
    if existing is not None and not refresh:
        preferences(api, make_default, lock_signup)
        print('Existing managed preset preserved. Use --refresh-preset to replace its bundled prompt/settings explicitly.')
        return
    current = api.call(CONFIG_PATH)
    connections = current.get('TOOL_SERVER_CONNECTIONS') or []
    connection, add = choose_connection(connections, user_id)
    result = api.call(CONFIG_PATH+'/verify', connection)
    if not result.get('status') or len(result.get('specs') or []) < 20:
        raise RuntimeError('MCP verification did not return all 20 financial tools; check finance-analytics logs.')
    if add:
        api.call(CONFIG_PATH, {'TOOL_SERVER_CONNECTIONS': [*connections,connection]})
    preset = make_preset(model, context, connection['info']['id'], (ROOT/'prompts/financial-analyst-strict.md').read_text(encoding='utf-8'), output_tokens)
    if existing is not None:
        # Only the managed fields change on explicit request; retain unrelated metadata/grants.
        preset['meta'] = {**existing['meta'], **preset['meta']}
        preset['params'] = {**(existing.get('params') or {}), **preset['params']}
        if 'access_grants' in existing: preset['access_grants'] = existing['access_grants']
        else: preset.pop('access_grants',None)
        if 'access_control' in existing: preset['access_control'] = existing['access_control']
        api.call('/api/v1/models/model/update?id='+MODEL_ID, preset)
    else:
        # access_control={} also keeps the preset private on legacy versions.
        preset['access_control'] = {}
        api.call('/api/v1/models/create', preset)
    saved = api.call(MODEL_PATH)
    if (saved.get('base_model_id') != model or saved.get('params',{}).get('num_ctx') != context
            or saved.get('params',{}).get('function_calling') != 'native'
            or 'server:mcp:'+connection['info']['id'] not in saved.get('meta',{}).get('toolIds', [])):
        raise RuntimeError('Preset read-back differed; review Open WebUI settings before using it.')
    preferences(api,make_default,lock_signup,default_if_empty=True)
    print('Financial preset saved. 20 MCP tools verified. Start a new chat and select Firefly Financial AI.')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model',default='gpt-oss:20b')
    parser.add_argument('--context',type=int,default=32768)
    parser.add_argument('--output-tokens',type=int,default=4096)
    parser.add_argument('--refresh-preset',action='store_true',help='Explicitly refresh this project’s managed preset; never overwrite another model.')
    parser.add_argument('--make-default',action='store_true')
    parser.add_argument('--lock-signup',action='store_true')
    args=parser.parse_args()
    # Validate immediately; do not make partial changes on invalid input.
    make_preset(args.model,args.context,CONNECTION_ID,'',args.output_tokens)
    api=LocalAPI()
    provision(api,api.login(),args.model,args.context,args.output_tokens,args.refresh_preset,args.make_default,args.lock_signup)

if __name__=='__main__':
    try: main()
    except (RuntimeError, ValueError, KeyError, TypeError, KeyboardInterrupt, EOFError) as error:
        print(f'Setup stopped: {error}. No volumes deleted. Manual setup remains available in README.',file=sys.stderr)
        sys.exit(1)
