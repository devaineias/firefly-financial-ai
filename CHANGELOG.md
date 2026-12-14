# Changelog

## 0.1.0-beta.1 — initial combined release candidate

- Licenses original project code under AGPL-3.0-only.

- Consolidates Financial Analytics v0.4 (20 read-only tools), Receipt Sorter v0.5.1 and Android Receipt Scanner v0.3.
- Adds a private purchase-history gateway; removes the analytics service's direct receipt-state mount in the public Compose configuration.
- Parameterizes timezone and existing Firefly network/upstream. Adds initialization script with separate private token files, configurable model and image references, optional GPU override and local-only published ports.
- Includes receipt bundles, OCR quality/focused transcription fallback, masked card and cash evidence, verified product and barcode mappings, deterministic quantity and discount reconciliation, structured purchase history, and manual approval safeguards.
- Adds portable Flutter project setup with a neutral namespace, generic strict system prompt, example financial configuration, documentation and CI workflows.
- Replaces user-specific fixtures with synthetic data; no real receipts, financial records or credentials are distributed.

Known limitations: initial integration build and full Android device test pending; no automated complete-receipt coverage guarantee, deterministic cross-photo merge or live reconciliation of purchase history with subsequent Firefly edits. See `docs/TESTING.md` and `docs/SECURITY.md`.
