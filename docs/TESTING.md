# Testing and release validation

This candidate combines the final receipt sorter source, the v0.4 analytics tools and the v0.3 scanner. It also introduces a separate purchase-history HTTP gateway, a fresh-install Compose stack and a neutral mobile app namespace. Development receipts and user-specific test inputs have been replaced with synthetic fixtures.

## Verified in the packaging environment

- Receipt sorter: 164 Python tests pass (OCR parsing, pricing, receipt bundles, import guards, mappings, history and focused transcription).
- Analytics: 46 Python tests pass (42 existing tests + 4 gateway tests, including HTTP roundtrip, blocked writes/unknown queries, unavailable state and bounded inputs).
- Native JVM Kotlin quality, geometry, registration and receipt pack tests pass.
- Python source compilation, shell syntax, YAML parsing and Nginx template syntax checks.
- Release file/secret checks described in `scripts/audit-release.py`.

## Not verified here

Docker Engine, Flutter, the Android SDK and the MCP SDK are unavailable in the packaging environment. The full Compose launch, official MCP handshake, real Firefly integration, fresh mobile build and new namespace/device capture need testing. GitHub Actions configuration is supplied but has not run. Unit tests use mocks or synthetic receipts and do not prove real OCR/model accuracy. No professional security review or current dependency vulnerability scan was performed.

## Before a public tag

1. Extract the clean release on a separate machine or directory. Run `bash scripts/init-local.sh`, then `docker compose config --quiet` and `docker compose build`.
2. Start against a disposable Firefly test instance or a carefully isolated existing installation, with different test tokens where possible. Verify local-only exposed ports and that no token appears in UI or logs.
3. Confirm Open WebUI registers all 20 tools, verify a known ledger withdrawal, and check purchase history initially reports `ok` with zero rows.
4. Import a synthetic or personally verified receipt. Check total, split amounts, notes, discount snapshot and gateway retrieval; ensure a duplicate bundle is not imported twice. Test a failed query/import and confirm it is not silently treated as success.
5. Build the Android project using `mobile/setup.sh` and test both modes with a non-sensitive receipt. Confirm `.receiptpack` arrives as one receipt and review all original images.
6. Run `python3 scripts/audit-release.py` on a clean source tree and review the actual staged diff. Publish only source; do not upload `local/`, backups, or unredacted screenshots. Start with a private repo or prerelease if integration checks remain incomplete.
