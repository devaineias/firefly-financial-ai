#!/usr/bin/env python3
"""Conservative source-tree scan. This is NOT a complete secret scanner."""
from pathlib import Path
import re, subprocess, sys
root=Path(__file__).resolve().parents[1]
# In Git, inspect tracked and non-ignored files (including staged additions).
if (root/'.git').exists():
    out=subprocess.check_output(['git','ls-files','-z','--cached','--others','--exclude-standard'],cwd=root)
    files=[root/p.decode() for p in set(out.split(b'\0')) if p]
else:
    files=[p for p in root.rglob('*') if p.is_file() and not any(x in ('.git','__pycache__','.venv','local','build') for x in p.relative_to(root).parts)]
errors=[]
private_suffixes={'.sqlite','.sqlite3','.db','.receiptpack','.pdf','.jpg','.jpeg','.png','.webp','.heic','.log','.pem','.key','.jks','.keystore','.p12','.pfx','.original','.apk','.aab'}
patterns=[re.compile(r'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----'),re.compile(r'\b(?:ghp_|github_pat_|sk-proj-)[A-Za-z0-9_]{20,}'),re.compile(r'(?im)^\s*(?:FIREFLY_PAT|WEBUI_SECRET_KEY)\s*=\s*[A-Za-z0-9_-]{20,}\s*$'),re.compile(r'\beyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]{15,}\b')]
for p in sorted(files):
    rel=p.relative_to(root)
    if p.name==Path(__file__).name and p.parent.name=='scripts': continue # regex examples
    if any(x in ('local','.git','__pycache__','analytics-config') for x in rel.parts) or p.name.lower() in ('.env','key.properties') or (p.suffix=='.env') or p.suffix.lower() in private_suffixes:
        errors.append(f'Unexpected private/generated file: {rel}'); continue
    if p.is_symlink(): errors.append(f'Unexpected symlink: {rel}'); continue
    if not p.exists(): continue
    try: content=p.read_text(encoding='utf-8')
    except UnicodeError: errors.append(f'Unexpected binary: {rel}'); continue
    if any(pattern.search(content) for pattern in patterns): errors.append(f'Potential credential: {rel}')
if errors:
    print('\n'.join(errors),file=sys.stderr);sys.exit(1)
print(f'Basic source audit passed ({len(files)} files considered). Review staged contents and Git history separately.')
