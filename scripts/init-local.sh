#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname -- "$0")/.."
if [[ $(id -u) == 0 ]]; then echo 'Run as your regular user, not root.' >&2; exit 1; fi
command -v python3 >/dev/null
umask 077
mkdir -p local/{config,inbox,state}
chmod 700 local local/inbox local/state
if [[ ! -e .env ]]; then
  sed -e "s/^RECEIPT_UID=.*/RECEIPT_UID=$(id -u)/" -e "s/^RECEIPT_GID=.*/RECEIPT_GID=$(id -g)/" .env.example > .env
fi
if [[ ! -e local/config/financial-config.json ]]; then cp config/financial-config.example.json local/config/financial-config.json; fi
# The analytics container uses a different UID and must read only this non-secret config.
chmod 755 local/config
chmod 644 local/config/financial-config.json
for name in analytics receipt; do
  if [[ ! -e local/$name.env ]]; then printf 'FIREFLY_PAT=\n' > "local/$name.env"; fi
done
if [[ ! -e local/webui.env ]]; then
  python3 -c 'import secrets; print("WEBUI_SECRET_KEY="+secrets.token_urlsafe(48))' > local/webui.env
fi
chmod 600 .env local/*.env
printf '%s\n' 'Local directories created. Edit .env, local/analytics.env and local/receipt.env; see README.md. Existing files preserved.'
