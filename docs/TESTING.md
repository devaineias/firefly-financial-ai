# Testing and release validation

Beta.4 adds receipt recovery, draft preservation, normalized search and privacy regressions. The mobile scanner is unchanged. Tests use synthetic fixtures only.

## Verified in the packaging environment

- Receipt sorter: 180 Python tests pass (OCR parsing, pricing, receipt bundles, import guards, mappings, history, focused transcription, failure recovery, draft migration and event-loop responsiveness).
- Analytics: 52 Python tests pass, including all 20 advertised tool handlers, explicit annotations, validation, an in-process MCP Streamable HTTP handshake/list/call, and gateway boundary, Unicode/partial search and log privacy tests.
- Installer: 8 offline tests pass, including random credential generation, preservation, duplicate detection, setup API mock verification and preset collision protection and AMD shared-GID selection.
- Native JVM Kotlin tests passed during prior packaging; compiler not available for beta.4 verification.
- Python source compilation, shell syntax, YAML parsing (not Compose validation), and patch/ZIP checks.
- Release file/secret checks described in `scripts/audit-release.py`.

## Not verified here

Docker Engine, Flutter, Kotlin and Android SDK are unavailable in this packaging environment. The in-process MCP tests used the installed SDK 1.29.0 (the release dependency range is unchanged, so CI must also test the declared >=1.30 version). Full Compose launch, real Firefly/Open WebUI provisioning, native Windows/ROCm GPU offload and a fresh mobile build need testing. Beta.4 GitHub Actions configuration is supplied but has not run here. Unit tests use mocks or synthetic receipts and do not prove real OCR/model accuracy. No professional security review or current dependency vulnerability scan was performed.

## Before a public tag

1. Extract the clean release on a separate machine or directory. Run `bash scripts/init-local.sh`, then `docker compose config --quiet` and `docker compose build`.
2. Start against a disposable Firefly test instance or a carefully isolated existing installation, with different test tokens where possible. Verify local-only exposed ports and that no token appears in UI or logs.
3. Test the installer against both an existing and isolated fresh ledger. Confirm the guided Open WebUI provisioning registers all 20 tools, verify a known ledger withdrawal, and check purchase history initially reports `ok` with zero rows.
4. Import a synthetic or personally verified receipt. Check total, split amounts, notes, discount snapshot and gateway retrieval; ensure a duplicate bundle is not imported twice. Test a definitive rejected import and an ambiguous write failure against a disposable ledger. Confirm the draft persists, no automatic retry occurs, and recovery requires checking Firefly. Test Skip/Restore and literal product search.
5. Build the Android project using `mobile/setup.sh` and test both modes with a non-sensitive receipt. Confirm `.receiptpack` arrives as one receipt and review all original images.
6. Run `python3 scripts/audit-release.py` on a clean source tree and review the actual staged diff. Publish only source; do not upload `local/`, backups, or unredacted screenshots. Start with a private repo or prerelease if integration checks remain incomplete.
