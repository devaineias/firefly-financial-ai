# Migrating an existing development installation

This combined release is a new clean deployment, not an in-place patch chain. Do **not** copy it over your existing working Docker or Flutter project. It uses a different Compose project name, network setup and `local/` layout. Existing Firefly remains authoritative.

1. Back up your private Firefly database and receipt state; do not commit them. Stop the old receipt sorter before copying its SQLite state and archive so it is consistent.
2. Initialize the new release with `scripts/init-local.sh`. Manually set the existing Firefly network/service alias and timezone in `.env`. Copy your own PAT values into the new token files without printing or sharing them. Copy your financial configuration into `local/config/financial-config.json`.
3. If you want to migrate receipt history, copy the contents of the old receipt state directory into the new `local/state/` privately. Ensure the files are owned by the configured receipt UID/GID and permissions are restrictive. `receipts.sqlite3` and `archive/` belong together. Existing schemas are reused. The gateway reads the same state through a read-only mount; analytics no longer mounts it directly.
4. Do not run both import workers against the same inbox. Stop the old stack (without deleting volumes) to avoid port conflicts on 3000/3080. Keep old Ollama and WebUI volumes until you have a verified migration plan: the new stack uses new named volumes by default, so models may need downloading again. Do not delete the original Firefly network or data volumes.
5. Start the clean deployment, reconfigure Open WebUI's MCP connection and prompt, and verify one known ledger transaction and the expected purchase-history count. An empty history is valid. Test a synthetic or manually verified receipt. Do not reimport already recorded purchases.
6. Roll back by stopping the new stack without `-v` and restarting the old one. If new receipts were imported, keep the current Firefly ledger; check the transaction IDs before any further import. Do not overwrite or restore Firefly with a stale backup merely to change application versions.

The public scanner build uses a different application namespace. You may continue using your existing v0.3 scanner and its receiptpack export; no mobile migration is necessary for the new backend.
