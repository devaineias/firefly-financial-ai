# Changelog

## 0.1.0-beta.3 — guided installation and MCP trust metadata

- Adds resumable guided Linux/WSL setup, optional independent Firefly III ledger, securely generated APP_KEY/DB/cron credentials, and token/API readiness checks. Existing Firefly installations and runtime data are preserved.
- Adds native Linux ROCm and Windows-host Ollama Compose profiles alongside CPU/NVIDIA; conservative hardware defaults and selectable model/context settings. Container Ollama defaults to local-only operation, one loaded model and one parallel request. Native Windows setup requires the documented environment settings.
- Adds authenticated local Open WebUI provisioning: bundled system prompt, MCP registration and verification, native tools, context/output limits, private preset and default selection if unset. Existing custom presets/connections are preserved; updating the managed preset requires explicit opt-in. First local accounts and Firefly tokens remain manual.
- Financial Analytics v0.4.1: all 20 read-only MCP tools explicitly declare safety hints. Adds registry/handler and Streamable HTTP protocol tests, plus installer/provisioning regression tests. No receipt format or scanner changes.
- Adds deployment/upgrade instructions and CI configuration checks. Windows/AMD/real Firefly/Open WebUI full integration remains unverified in the packaging environment.

## 0.1.0-beta.2 — Android namespace and release packaging

- Bumps Android Receipt Scanner to v0.3.1 (Android version code 2).
- Changes the Android application ID and Kotlin namespace to `org.devaineias.receipt_scanner`. Earlier APKs remain separate installations; reselect the export folder after installation and preserve unsynced receipts.
- Retains the receiptpack format and backend compatibility; analytics and receipt sorter versions are unchanged.
- Updates the mobile setup, JVM test runner, migration helper and release documentation.
- Ignores Android signing properties and PKCS#12/PFX key files and rejects them in the source audit if tracked.

## 0.1.0-beta.1 — initial combined release candidate

- Licenses original project code under AGPL-3.0-only.

- Consolidates Financial Analytics v0.4 (20 read-only tools), Receipt Sorter v0.5.1 and Android Receipt Scanner v0.3.
- Adds a private purchase-history gateway; removes the analytics service's direct receipt-state mount in the public Compose configuration.
- Parameterizes timezone and existing Firefly network/upstream. Adds initialization script with separate private token files, configurable model and image references, optional GPU override and local-only published ports.
- Includes receipt bundles, OCR quality/focused transcription fallback, masked card and cash evidence, verified product and barcode mappings, deterministic quantity and discount reconciliation, structured purchase history, and manual approval safeguards.
- Adds portable Flutter project setup with a neutral namespace, generic strict system prompt, example financial configuration, documentation and CI workflows.
- Replaces user-specific fixtures with synthetic data; no real receipts, financial records or credentials are distributed.

Known limitations: initial integration build and full Android device test pending; no automated complete-receipt coverage guarantee, deterministic cross-photo merge or live reconciliation of purchase history with subsequent Firefly edits. See `docs/TESTING.md` and `docs/SECURITY.md`.
