# Testing and release validation

Beta.3 retains the receipt sorter and scanner from beta.2, adds installation automation and MCP annotations/tests. Tests use synthetic fixtures only.

## Verified in the packaging environment

- Receipt sorter: 164 Python tests pass (OCR parsing, pricing, receipt bundles, import guards, mappings, history and focused transcription).
- Analytics: 50 Python tests pass, including all 20 advertised tool handlers, explicit annotations, validation, an in-process MCP Streamable HTTP handshake/list/call, and gateway boundary tests.
- Installer: 7 offline tests pass, including random credential generation, preservation, duplicate detection, setup API mock verification and preset collision protection.
- Native JVM Kotlin tests passed during prior packaging; compiler not available for beta.3 verification.
- Python source compilation, shell syntax, YAML parsing and Nginx template syntax checks.
- Release file/secret checks described in `scripts/audit-release.py`.

## Not verified here

Docker Engine, Flutter, Kotlin and Android SDK are unavailable in this packaging environment. The in-process MCP tests used the installed SDK 1.29.0 (the release dependency range is unchanged, so CI must also test the declared >=1.30 version). Full Compose launch, real Firefly/Open WebUI provisioning, native Windows/ROCm GPU offload and a fresh mobile build need testing. GitHub Actions configuration is supplied but has not run. Unit tests use mocks or synthetic receipts and do not prove real OCR/model accuracy. No professional security review or current dependency vulnerability scan was performed.

## Before a public tag

1. Extract the clean release on a separate machine or directory. Run `bash scripts/init-local.sh`, then `docker compose config --quiet` and `docker compose build`.
2. Start against a disposable Firefly test instance or a carefully isolated existing installation, with different test tokens where possible. Verify local-only exposed ports and that no token appears in UI or logs.
3. Test the installer against both an existing and isolated fresh ledger. Confirm the guided Open WebUI provisioning registers all 20 tools, verify a known ledger withdrawal, and check purchase history initially reports `ok` with zero rows.
4. Import a synthetic or personally verified receipt. Check total, split amounts, notes, discount snapshot and gateway retrieval; ensure a duplicate bundle is not imported twice. Test a failed query/import and confirm it is not silently treated as success.
5. Build the Android project using `mobile/setup.sh` and test both modes with a non-sensitive receipt. Confirm `.receiptpack` arrives as one receipt and review all original images.
6. Run `python3 scripts/audit-release.py` on a clean source tree and review the actual staged diff. Publish only source; do not upload `local/`, backups, or unredacted screenshots. Start with a private repo or prerelease if integration checks remain incomplete.
