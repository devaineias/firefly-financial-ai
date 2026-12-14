# Contributing

Use a clean checkout and synthetic data. Never copy a live finance directory into this repository. Reproduce issues with a fake merchant, invented barcode, unrelated amounts and no identifying account data. Never submit API tokens, logs containing private records, or images of real receipts.

Python components:

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -r analytics-mcp/requirements.txt -r receipt-sorter/requirements.txt
bash scripts/test.sh
```

In fish, activate the environment using `source .venv/bin/activate.fish`. Tesseract with English/Greek language packs is required for OCR integration tests. Pure Kotlin checks require `kotlinc` and Java. See `mobile/README.md` for the separate Android build.

Changes to money calculations must use Decimal or integer cents, add explicit regression tests for rounding, missing values and duplicate rows, and preserve manual approval and read-only boundaries. New tools should be bounded, deterministic where practical and return explicit unavailable/empty statuses. Do not bypass validation to make an LLM output reconcile.

PRs should explain the change, limitations and tests, particularly whether a live Firefly/MCP or Android device test was performed. Keep external model/provider code out of the repository. Follow the MIT license for original contributions.

## Licensing

Contributions to the original project code are submitted under [AGPL-3.0-only](LICENSE). Only submit material you have the right to contribute under these terms. Preserve applicable third-party license and copyright notices.
