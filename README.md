# Firefly Financial AI

**Local AI-assisted financial analysis and receipt processing for Firefly III.**

[![Release](https://img.shields.io/badge/release-0.1.0--beta.4-orange)](CHANGELOG.md) [![License](https://img.shields.io/badge/license-AGPL--3.0-blue)](LICENSE)

Firefly Financial AI combines a read-only financial analytics server, a receipt importer and an optional Android scanner. It is an independent community project, not an official Firefly III, Ollama or Open WebUI product.

Use a local language model to ask questions about your finances, but leave accounting calculations, receipt reconciliation and validation to Python. No cloud model is required. The initial beta focuses on EUR receipts, including Greek supermarket receipts; analytics reports multiple currencies separately.

> **Beta software.** Review every transaction and compare analytics with your ledger. The OCR and vision model can miss items, misread prices or misclassify purchases. Do not expose the services publicly. The guided installer, Windows/AMD profiles and full Android build still require end-to-end integration testing.

## What it does

| Financial analyst | Receipt processing | Android scanner |
| --- | --- | --- |
| 20 read-only MCP tools | Greek/English Tesseract OCR and local vision | Quick photos and multi-photo scanning |
| Cash flow, budget and category analysis | Quantity, discount and price reconciliation | Live focus, lighting and motion guidance |
| Ledger and transaction-note queries | Card-ending mappings and cash detection | Optional cropping and perspective correction |
| Product history and historical unit prices | Verified product/barcode memory | One `.receiptpack` per multi-photo receipt |
| Deterministic calculations, HTML reports | Manual approval before Firefly writes | Offline folder export; sync separately |

## Architecture

```mermaid
flowchart TD
  Phone[Android scanner] -->|JPEG or receiptpack| Inbox[Local inbox / optional Syncthing]
  Inbox --> Sorter[Receipt sorter]
  Sorter -->|OCR + extraction| Vision[Ollama vision model]
  Sorter -->|Human-approved import| WP[Restricted receipt API proxy]
  WP --> FF[Existing Firefly III]
  Sorter --> State[(Private receipt state)]
  State -->|Read-only mount| Gateway[Purchase-history gateway]
  Gateway -->|Two bounded read-only queries| MCP[Financial Analytics MCP]
  FF -->|GET-only proxy| MCP
  MCP --> UI[Open WebUI]
  UI --> LLM[Ollama financial model]
```

The analytics container does **not** mount receipt state and does not receive the importer's Firefly token. The gateway has no Firefly token; it exposes only purchase history and price comparisons on a private Docker network. See [security and data handling](docs/SECURITY.md) for boundaries and limitations.

## Quick start (Linux or Windows 11 with WSL2)

Install Docker Engine + Compose v2 and Python 3 on Linux. On Windows, install WSL2 Ubuntu and Docker Desktop with Ubuntu integration, and keep the repository in the WSL Linux filesystem. See [installation and hardware profiles](docs/INSTALLATION.md).

For a **fresh separate Firefly ledger** (local port 8080):

```sh
python3 scripts/install.py --new-firefly --backend auto
```

To attach to an **existing Firefly III installation** without modifying its ledger:

```sh
python3 scripts/install.py --existing-firefly --backend auto
```

The guided installer creates private config, asks for separate Firefly tokens after account creation, checks both API paths, starts the services, obtains the chosen models, then provisions Open WebUI's financial preset and verifies its MCP connection using your local administrator login. It never saves your Open WebUI password. The administrator account and the two Firefly tokens must still be created by you. Re-run the same command after a failed step; generated ledger keys and existing managed presets are preserved. Use `--help` for model/context overrides or skip options.

New presets use the bundled system prompt, the financial MCP connection, native tool calling and at least 16K context. The preset is private and becomes the default only if none is configured. Existing presets and connections are not blindly overwritten. See [provisioning and migration](docs/INSTALLATION.md#existing-beta2-installations) to refresh the managed preset explicitly.

## Manual setup / troubleshooting (Linux, Docker Compose)

### Prerequisites

- An existing, backed-up Firefly III installation reachable through a Docker network, or use the optional guided fresh-ledger installer above.
- Docker Engine and Docker Compose v2; Python 3 for the initialization script.
- Two Firefly personal access tokens, issued for your own installation: one for analytics and one for the importer. Firefly tokens are not assumed to be scope-restricted; the separate proxies enforce their route/method restrictions.
- Sufficient RAM and storage for the models. NVIDIA GPU acceleration is optional (NVIDIA Container Toolkit required); AMD ROCm on native Linux and native Windows Ollama use separate profiles. See [hardware setup](docs/INSTALLATION.md).

### 1. Configure

Run in the repository as your normal user:

```sh
bash scripts/init-local.sh
```

Edit `.env` with the actual Firefly network name and internal HTTP service address. Find these using `docker network ls` and `docker inspect <firefly-container>`. For example:

```dotenv
FIREFLY_NETWORK=my-firefly-network
FIREFLY_UPSTREAM=http://firefly-iii:8080
TZ=Europe/Paris
```

Use an internal Docker DNS name (or network alias) and port, not a localhost browser URL. Set the timezone to your own IANA timezone. Leave the UID/GID generated by the initialization script unless using a different Docker user mapping. The receipt writer and the read-only gateway use the same non-root UID/GID by default; rootless Docker/user namespace remapping may require additional ownership configuration.

Set `FIREFLY_PAT` in `local/analytics.env` and `local/receipt.env` separately. The initialization script creates empty token placeholders and a random WebUI secret; it never replaces existing files. Edit `local/config/financial-config.json` to match your own Firefly category names and optional confirmed history. Do not store tokens in the financial config.

### 2. Start the stack and pull models

CPU/default:

```sh
docker compose config --quiet
docker compose up -d --build
docker compose exec ollama ollama pull gpt-oss:20b
docker compose exec ollama ollama pull qwen3.5:9b
```

For an NVIDIA GPU, use **both** Compose files for all operations:

```sh
docker compose -f compose.yaml -f compose.gpu.yaml up -d --build
docker compose -f compose.yaml -f compose.gpu.yaml exec ollama ollama pull gpt-oss:20b
docker compose -f compose.yaml -f compose.gpu.yaml exec ollama ollama pull qwen3.5:9b
```

These are example models, not minimum hardware requirements. Smaller compatible models can be substituted. The receipt model must support images and structured responses; the analyst must support native tool calling. Image tags and Python dependency ranges are configurable but not locked to digests in this beta; record tested versions before production use. Initial downloads require internet access; no remote AI service is needed for routine local inference.

### 3. Connect the financial assistant

Open <http://localhost:3000>. Create the first local administrator account, then run:

```sh
python3 scripts/configure-webui.py --model gpt-oss:20b --context 32768 --lock-signup
```

If the installed Open WebUI version does not support provisioning or you prefer manual configuration, restrict signup and add a Streamable HTTP MCP external-tool connection in the administrator settings (menu names can vary by version):

- URL: `http://finance-analytics:8000/mcp`
- Name: `Financial Analytics`
- Connection ID: `finance-analytics`
- Authentication: none, **internal Docker network only**

Create a model preset based on your chosen local tool-calling model. Use [the supplied strict system prompt](prompts/financial-analyst-strict.md), enable native function calling and this MCP connection, and disable unrelated tools/web search/remote providers. Set `num_ctx` in the preset (at least 16384; start at 32768 if memory allows). Start a new chat. For GPT-OSS 20B, a 32K context, medium reasoning effort and ~4K output allowance are an initial benchmark configuration, not a guarantee of accuracy. Adjust for available memory and model support.

Try:

- “Summarize my financial position. Separate verified ledger figures from incomplete history.”
- “Show my withdrawals in the Groceries category this month.”
- “How much do I have in recorded linked discounts, and how complete is my receipt history?”
- “Recommend a monthly budget using my confirmed funding, savings target and irregular-purchase reserve.”

### 4. Import receipts

Open <http://localhost:3080>. Upload a JPEG/PNG/WebP or copy a photo or `.receiptpack` to `local/inbox/`. The worker periodically scans the inbox. Use the review page to verify all products, amounts, discounts, date, currency, category and payment account, then approve. Configure card/account mappings and verified product mappings in the corresponding pages. A reconciled, newly approved withdrawal contributes structured purchase history; attachment-only or unreconciled imports do not backfill it.

If approval fails, the submitted corrections are kept in private local state (not continuously autosaved while typing). After a definite Firefly rejection, correct the error and review again. After an ambiguous write failure, search Firefly for the displayed receipt SHA256, date, total and merchant. Only use **Return to review** if you have positively established that no transaction was created. If Firefly already records the transaction, do not reimport; use the existing Firefly record. An uncertain attachment is separate from transaction recovery. Skipped receipts can be restored from their review page.

Merchant and printed-label matches now ignore case and accents without removing pack sizes or punctuation. Existing conflicting dictionary rows remain intact and require manual correction. The purchase-history MCP tool also accepts a literal partial product name (e.g. `milk` matches `Milk 1L`). Review variants individually; a text match is not a barcode identity.

Set `RECEIPT_KEEP_ALIVE=2m` in `.env` (the default) to retain the vision model briefly between extraction and retry/batch calls. Use `0` for immediate unloading if VRAM is constrained. The container still permits only one loaded model at once.

The sorter is deliberately not exposed to the LAN. For remote personal use, prefer an SSH local port tunnel rather than opening the unauthenticated review endpoint. See the [receipt guide](docs/RECEIPTS.md).

### 5. Optional mobile scanner

The [Android scanner source](mobile/) is included. It can export offline to a user-selected folder; configure Syncthing (or another trusted local sync workflow) separately to deliver the folder to `local/inbox/`. No backend changes are needed. See [mobile installation](mobile/README.md). Never discard a receipt before checking that all its text and payment details are readable.

[![Download APK](https://img.shields.io/badge/Download-Android%20APK-3DDC84?style=for-the-badge&logo=android&logoColor=white)](https://github.com/devAineias/firefly-financial-ai/releases)

No Google Play account or cloud service is required. Scanner v0.3.1 uses a new Android application ID; existing beta.1 users must install it as a separate app and reselect their export folder. See the [mobile migration notes](mobile/README.md#build).

## Check the installation

```sh
docker compose exec finance-analytics python -m unittest discover -v
docker compose exec receipt-sorter python -m unittest discover -v
docker compose exec finance-analytics python -c 'import purchases, analytics as a; d=a.today().isoformat(); r=purchases.history(d,d); print(r["status"],r.get("count"))'
```

An `ok` status with count zero is normal on a fresh install. An `unavailable` status is not zero purchases; check gateway logs, database initialization and filesystem ownership. Compare a known transaction privately with Firefly before relying on any result. See [testing](docs/TESTING.md) and [migration](docs/MIGRATION.md) for existing development installations.

Generate a deterministic previous-month HTML report locally (contains private financial data):

```sh
umask 077
mkdir -p local/reports
docker compose exec -T finance-analytics python report.py > local/reports/monthly.html
```

## Project status

- Financial Analytics: **v0.4.2** (20 tools)
- Receipt Sorter: **v0.5.2** (review recovery and focused transcription)
- Mobile Scanner: **v0.3.1** (continuous photo collection)
- Combined release: **v0.1.0-beta.4**, candidate for public testing

The receipt importer is EUR-only. Budget recommendations currently use EUR and the categories Needs, Wants and Irregular Purchases. Product history is an approved receipt snapshot, not a live mirror of edited or refunded transactions. Receipt coverage verification, deterministic cross-photo row reconstruction and real-time on-device OCR are not complete. The model may make mistakes even with verified tool results; manually verify important decisions. Read [limitations](docs/SECURITY.md) and the [changelog](CHANGELOG.md).

## Contributing and license

See [CONTRIBUTING.md](CONTRIBUTING.md) for development and safe synthetic test fixtures. Original project code is provided under the [GNU Affero General Public License v3.0 only (AGPL-3.0-only)](LICENSE); upstream projects, models and dependencies retain their own licenses. Do not post real receipts, PATs, balances or unredacted logs in issues. See [SECURITY.md](SECURITY.md) for reporting security issues.

Copyright (c) 2026 Firefly Financial AI contributors.

Commercial use is permitted under the AGPL. Distributed covered derivatives must comply with its copyleft terms; modified versions used over a network must offer their corresponding source to interacting users under Section 13. Third-party dependencies and models retain their own licenses.
