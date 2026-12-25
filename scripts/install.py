#!/usr/bin/env python3
"""Interactive first-run setup (Linux or Ubuntu on WSL2). Safe to resume."""
import argparse
import getpass
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

ROOT=Path(__file__).resolve().parents[1]
LEDGER_NETWORK='firefly-financial-ai-ledger'
LEDGER_DIR=ROOT/'local/firefly'
ENV=ROOT/'.env'


def run(cmd, cwd=ROOT, capture=False, check=True):
    return subprocess.run(cmd,cwd=cwd,check=check,text=True,capture_output=capture)


def read_env(path):
    result={}
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        match=re.fullmatch(r'\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*',line)
        if match:
            key,val=match.groups()
            if key in result: raise ValueError(f'Duplicate {key} in {path.name}. Resolve before setup.')
            if val.startswith(('"',"'")) and val[-1:]==val[:1]: val=val[1:-1]
            result[key]=val
    return result


def write_private(path, content):
    # Replace atomically, mode 0600. Never print contents or write to a symlink.
    if path.is_symlink(): raise ValueError(f'Refusing symlink {path.name}')
    fd,temp=tempfile.mkstemp(prefix='.setup-',dir=path.parent)
    try:
        with os.fdopen(fd,'w',encoding='utf-8',newline='\n') as f: f.write(content)
        os.replace(temp,path)
    finally:
        if os.path.exists(temp): os.unlink(temp)


def update_env(path, updates):
    read_env(path)  # Reject duplicate entries instead of silently choosing one.
    pattern=re.compile(r'^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=')
    remaining=dict(updates);out=[]
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        match=pattern.match(line)
        if match and match[1] in remaining: out.append(f'{match[1]}={remaining.pop(match[1])}')
        else: out.append(line)
    out.extend(f'{k}={v}' for k,v in remaining.items())
    write_private(path,'\n'.join(out)+'\n')


def create_ledger(directory, timezone):
    """Initialize an isolated ledger directory once; never rotate existing keys."""
    ZoneInfo(timezone)
    if directory.exists():
        if directory.is_symlink() or not all((directory/x).is_file() and not (directory/x).is_symlink() for x in ('compose.yaml','.env','.db.env','.cron.env')):
            raise ValueError('Existing ledger directory is incomplete; restore it or investigate before proceeding.')
        config=read_env(directory/'.env'); db=read_env(directory/'.db.env'); cron=read_env(directory/'.cron.env')
        if (len(config.get('APP_KEY',''))!=32 or len(config.get('STATIC_CRON_TOKEN',''))!=32
                or not config.get('DB_PASSWORD') or config['DB_PASSWORD']!=db.get('MYSQL_PASSWORD')
                or config['STATIC_CRON_TOKEN']!=cron.get('STATIC_CRON_TOKEN')):
            raise ValueError('Existing ledger credentials failed validation. Do not regenerate keys or database passwords.')
        return False
    app_key=secrets.token_hex(16); cron_token=secrets.token_hex(16); password=secrets.token_hex(24)
    staging=Path(tempfile.mkdtemp(prefix='.ledger-',dir=directory.parent))
    try:
        shutil.copyfile(ROOT/'deploy/firefly/compose.yaml',staging/'compose.yaml')
        write_private(staging/'.env', f'APP_ENV=production\nAPP_DEBUG=false\nAPP_KEY={app_key}\nSTATIC_CRON_TOKEN={cron_token}\nTZ={timezone}\nAPP_URL=http://localhost:8080\nDB_CONNECTION=mysql\nDB_HOST=db\nDB_PORT=3306\nDB_DATABASE=firefly\nDB_USERNAME=firefly\nDB_PASSWORD={password}\nMAIL_MAILER=log\n')
        write_private(staging/'.db.env',f'MYSQL_DATABASE=firefly\nMYSQL_USER=firefly\nMYSQL_PASSWORD={password}\nMYSQL_RANDOM_ROOT_PASSWORD=yes\n')
        write_private(staging/'.cron.env',f'TZ={timezone}\nSTATIC_CRON_TOKEN={cron_token}\n')
        staging.rename(directory)
    finally:
        if staging.exists(): shutil.rmtree(staging)
    return True


def compose_command(backend, settings=None):
    overlays={'cpu':None,'nvidia':'compose.gpu.yaml','amd':'compose.amd.yaml','windows':'compose.windows.yaml'}
    settings=settings or {}
    if backend=='amd' and settings.get('AMD_RENDER_GID') and settings.get('AMD_RENDER_GID')==settings.get('AMD_VIDEO_GID'):
        overlays['amd']='compose.amd-single-group.yaml'
    command=['docker','compose','-f','compose.yaml']
    if overlays[backend]: command += ['-f',overlays[backend]]
    return command


def detect_backend():
    if 'microsoft' in Path('/proc/sys/kernel/osrelease').read_text().lower(): return 'windows'
    if Path('/dev/kfd').exists() and list(Path('/dev/dri').glob('renderD*')): return 'amd'
    if shutil.which('nvidia-smi') and run(['nvidia-smi','-L'],capture=True,check=False).returncode==0: return 'nvidia'
    return 'cpu'


def default_model(backend):
    # Conservative low-memory profile unless a more capable adapter is known.
    if backend=='nvidia':
        out=run(['nvidia-smi','--query-gpu=memory.total','--format=csv,noheader,nounits'],capture=True,check=False)
        try:
            if max(map(int,out.stdout.splitlines()))>=16000: return 'gpt-oss:20b',32768,'qwen3.5:9b'
        except ValueError: pass
    if backend in ('amd','windows'): return 'qwen3.5:9b',32768,'qwen3.5:9b'
    return 'qwen3.5:4b',16384,'qwen3.5:4b'


def safe_value(value, pattern, label):
    if not re.fullmatch(pattern,value): raise ValueError('Invalid '+label)
    return value


def token(path, label):
    value=read_env(path).get('FIREFLY_PAT','')
    if value: return
    if not sys.stdin.isatty(): raise ValueError('Enter the token in an interactive terminal; do not pipe secrets.')
    value=getpass.getpass(label+' personal access token (hidden): ').strip()
    safe_value(value,r'[A-Za-z0-9._~+/-]+={0,2}', 'token')
    update_env(path,{'FIREFLY_PAT':value})


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None


def http_wait(url, seconds=180):
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        try:
            with opener.open(url,timeout=5) as response:
                if 200<=response.status<400: return
        except urllib.error.HTTPError as error:
            if 300<=error.code<400: return
        except (OSError,urllib.error.URLError): pass
        time.sleep(3)
    raise RuntimeError(f'{url} not ready; check docker compose logs (no need to delete volumes).')


def verify_pat(command, service):
    check="""import os, urllib.request
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None
req=urllib.request.Request(os.environ['FIREFLY_URL'].rstrip('/')+'/accounts?limit=1',headers={'Authorization':'Bearer '+os.environ['FIREFLY_PAT'],'Accept':'application/json'})
with urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect()).open(req,timeout=20) as r:
    assert r.status==200
print('Firefly read access OK')
"""
    result=run(command+['exec','-T',service,'python','-c',check],capture=True,check=False)
    if result.returncode: raise RuntimeError(f'{service}: Firefly token/proxy check failed. Check URL, network and token privately.')
    print(service+': Firefly read access OK')


def host_models(command, required):
    # Native Windows Ollama is intentionally not exposed on the LAN by our installer.
    # Return JSON rather than Python repr, and do not print the entire model catalogue.
    code="import json,urllib.request; print(json.dumps([m['name'] for m in json.load(urllib.request.build_opener(urllib.request.ProxyHandler({})).open('http://host.docker.internal:11434/api/tags',timeout=10))['models']]))"
    result=run(command+['exec','-T','open-webui','python','-c',code],capture=True,check=False)
    if result.returncode: raise RuntimeError('Native Windows Ollama is unreachable from Docker. Start Ollama and verify host.docker.internal:11434; do not open it to the public network.')
    names=set(json.loads(result.stdout)); missing=required-names
    if missing:
        print('Run these commands in Windows PowerShell, not Ubuntu:')
        for model in sorted(missing): print('ollama pull '+model)
        input('Press Enter after download: ')
        result=run(command+['exec','-T','open-webui','python','-c',code],capture=True,check=False)
        if result.returncode or required-set(json.loads(result.stdout)): raise RuntimeError('Required models not found. Complete the downloads and rerun setup.')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    ledger=parser.add_mutually_exclusive_group(required=True)
    ledger.add_argument('--new-firefly',action='store_true',help='Create a separate local ledger, not a migration.')
    ledger.add_argument('--existing-firefly',action='store_true')
    parser.add_argument('--backend',choices=['auto','cpu','nvidia','amd','windows'],default='auto')
    parser.add_argument('--model');parser.add_argument('--receipt-model');parser.add_argument('--context',type=int)
    parser.add_argument('--timezone');parser.add_argument('--skip-models',action='store_true');parser.add_argument('--skip-webui',action='store_true')
    args=parser.parse_args()
    if os.getuid()==0: raise ValueError('Run as your regular Linux/WSL user, not root.')
    run(['docker','info'],capture=True);run(['docker','compose','version'])
    new=not ENV.exists();run(['bash','scripts/init-local.sh'])
    cfg=read_env(ENV)
    backend=detect_backend() if args.backend=='auto' else args.backend
    model,ctx,receipt=default_model(backend)
    model=args.model or (cfg.get('ANALYST_MODEL') if not new else None) or model
    receipt=args.receipt_model or (cfg.get('RECEIPT_MODEL') if not new else None) or receipt
    ctx=args.context if args.context is not None else int((cfg.get('ANALYST_CONTEXT') if not new else None) or ctx)
    if not 16384<=ctx<=131072: raise ValueError('Analyst context must be 16384–131072; use 32768 initially or 16384 on low memory.')
    for val in (model,receipt):
        safe_value(val,r'[A-Za-z0-9._:/-]+','local model name')
        if val.endswith('-cloud') or val.endswith(':cloud'): raise ValueError('Use a local model, not cloud tags.')
    tz=args.timezone or cfg.get('TZ','UTC');safe_value(tz,r'[A-Za-z0-9_+/-]+','timezone');ZoneInfo(tz)
    updates={'TZ':tz,'ANALYST_MODEL':model,'RECEIPT_MODEL':receipt,'ANALYST_CONTEXT':str(ctx),'OLLAMA_CONTEXT_LENGTH':str(ctx)}
    if backend=='amd':
        if not Path('/dev/kfd').exists(): raise ValueError('ROCm device /dev/kfd missing. Install native Linux AMD drivers or use Windows backend.')
        render=sorted(Path('/dev/dri').glob('renderD*')); card=sorted(Path('/dev/dri').glob('card[0-9]*'))
        if not render or not card: raise ValueError('AMD render/card devices missing.')
        updates.update(AMD_RENDER_GID=str(render[0].stat().st_gid),AMD_VIDEO_GID=str(card[0].stat().st_gid))
    if args.new_firefly:
        if cfg.get('FIREFLY_NETWORK') not in ('your-firefly-network',LEDGER_NETWORK,None,''):
            raise ValueError('This installation already points to an existing ledger. Use --existing-firefly; no automatic migration.')
        if not LEDGER_DIR.exists():
            # Refuse to generate new credentials over existing Docker ledger state.
            volumes=run(['docker','volume','ls','--filter','label=com.docker.compose.project=firefly-financial-ai-ledger','-q'],capture=True).stdout.strip()
            network=run(['docker','network','inspect',LEDGER_NETWORK],capture=True,check=False)
            if volumes or network.returncode==0: raise ValueError('Managed ledger data/network exists without local configuration. Restore local/firefly rather than generating new credentials.')
        create_ledger(LEDGER_DIR,tz)
        run(['docker','compose','config','--quiet'],cwd=LEDGER_DIR)
        run(['docker','compose','up','-d'],cwd=LEDGER_DIR)
        updates.update(FIREFLY_NETWORK=LEDGER_NETWORK,FIREFLY_UPSTREAM='http://app:8080')
        update_env(ENV,updates)
        http_wait('http://127.0.0.1:8080',300)
        print('Visit http://localhost:8080, create your account and generate two personal access tokens in Profile.')
    else:
        network=cfg.get('FIREFLY_NETWORK','')
        if not network or network=='your-firefly-network': network=input('Existing Firefly Docker network: ').strip()
        upstream=cfg.get('FIREFLY_UPSTREAM','')
        if not upstream or upstream=='http://firefly-iii:8080': upstream=input(f'Internal Firefly URL [{upstream or "http://app:8080"}]: ').strip() or upstream or 'http://app:8080'
        updates.update(FIREFLY_NETWORK=safe_value(network,r'[A-Za-z0-9_.-]+','network'),FIREFLY_UPSTREAM=safe_value(upstream,r'https?://[A-Za-z0-9_.-]+:[0-9]+','internal upstream URL'))
        run(['docker','network','inspect',network],capture=True)
        update_env(ENV,updates)
        print('Use your existing Firefly account to create two separate personal access tokens.')
    token(ROOT/'local/analytics.env','Analytics'); token(ROOT/'local/receipt.env','Receipt importer')
    command=compose_command(backend,updates)
    if not read_env(ROOT/'local/webui.env').get('WEBUI_SECRET_KEY'):
        raise ValueError('WEBUI_SECRET_KEY is missing/empty; investigate existing configuration before starting.')
    print('Backend:',backend,'; analyst:',model,'; context:',ctx,'; receipt model:',receipt)
    print('Subsequent Compose commands:', ' '.join(command))
    run(command+['config','--quiet'])
    if backend=='windows':
        # Stop any previously active container Ollama belonging to this project; keep its volume.
        run(compose_command('cpu')+['stop','ollama'])
    run(command+['up','-d','--build'])
    http_wait('http://127.0.0.1:3000/health',300);http_wait('http://127.0.0.1:3080',180)
    verify_pat(command,'finance-analytics');verify_pat(command,'receipt-sorter')
    probe="import purchases as p, analytics as a; d=a.today().isoformat(); assert p.history(d,d).get('status')=='ok'; print('Purchase history available')"
    run(command+['exec','-T','finance-analytics','python','-c',probe])
    if not args.skip_models:
        print('Model downloads may consume several GB.')
        if backend=='windows': host_models(command,{model,receipt})
        else:
            for name in dict.fromkeys((model,receipt)): run(command+['exec','-T','ollama','ollama','pull',name])
    if not args.skip_webui:
        print('Open http://localhost:3000 and create the first administrator account if needed.')
        input('Press Enter when the account exists: ')
        run([sys.executable,'scripts/configure-webui.py','--model',model,'--context',str(ctx),'--lock-signup'])
    print('Setup finished. Review local/config/financial-config.json, test a known ledger result and confirm GPU/context with ollama ps.')

if __name__=='__main__':
    try: main()
    except (ValueError,RuntimeError,subprocess.CalledProcessError,KeyboardInterrupt,EOFError,KeyError,OSError) as exc:
        print('Setup stopped:', (f'command failed (exit {exc.returncode})' if isinstance(exc,subprocess.CalledProcessError) else str(exc)),file=sys.stderr)
        print('No volumes deleted. Fix the issue and rerun with the same options.',file=sys.stderr);sys.exit(1)
