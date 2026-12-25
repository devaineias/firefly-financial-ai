# Guided installation and hardware profiles

Beta.4 supports a guided local deployment on Linux and WSL2. It installs containers, not host drivers, WSL or Docker. The Windows and AMD profiles are candidates for hardware integration testing. Use Docker Compose **2.24.4 or newer** (the Windows overlay uses `!override`), Python 3.10+ and a regular non-root user with Docker access. Install the time zone database (`tzdata`) if missing.

## Windows 11 (AMD or NVIDIA)

1. In administrator PowerShell run `wsl --install -d Ubuntu`, reboot and complete Ubuntu setup. Install [Docker Desktop](https://docs.docker.com/desktop/setup/install/windows-install/) and enable the WSL2 engine and Ubuntu integration. Install [native Ollama](https://ollama.com/download/windows) and current GPU drivers. Windows native ROCm compatibility depends on driver/card; Vulkan may be available. Verify actual GPU placement (`ollama ps`), don't assume full offload.
2. In regular PowerShell, set user environment variables (keep the host API local, never forward port 11434 from the router):

   ```powershell
   setx OLLAMA_NO_CLOUD 1
   setx OLLAMA_CONTEXT_LENGTH 32768
   setx OLLAMA_MAX_LOADED_MODELS 1
   setx OLLAMA_NUM_PARALLEL 1
   ```

   Quit Ollama from the system tray and reopen it. The web UI and receipt sorter use `host.docker.internal:11434`; if Docker cannot reach it, investigate host networking and firewall, rather than exposing the unauthenticated API to the internet. This overlay disables the duplicate container Ollama service and must not be combined with NVIDIA/ROCm Docker overlays.
3. In Ubuntu (not PowerShell), install Git/Python, clone under the Linux home directory (`~/docker`, not `/mnt/c`) and run:

   ```sh
   sudo apt update && sudo apt install -y git python3 tzdata
   mkdir -p ~/docker && cd ~/docker
   git clone https://github.com/devaineias/firefly-financial-ai.git
   cd firefly-financial-ai
   python3 scripts/install.py --new-firefly --backend windows --timezone Europe/Athens --model gpt-oss:20b --context 32768
   ```

   Substitute your timezone/model. Use `--existing-firefly` instead if you already have an independent Firefly III stack. The installer will prompt for model pulls in native Windows PowerShell when required. An RX 9070 XT with 16 GB VRAM may fit GPT-OSS 20B at some context lengths, but memory and context depend on model version and backend. Prefer 16K or a smaller tool-capable model when excessive CPU offload occurs. Never assume a model's advertised maximum fits your GPU.

## Linux

| Backend | Requirements | Select |
| --- | --- | --- |
| CPU | Enough system RAM; may be slow | `--backend cpu` |
| NVIDIA | Working host GPU driver and NVIDIA Container Toolkit | `--backend nvidia` |
| AMD ROCm | Supported GPU/driver, `/dev/kfd` and `/dev/dri` device access | `--backend amd` |
| Auto | Checks WSL, AMD devices, then NVIDIA tools; not a GPU performance benchmark | `--backend auto` |

Example: `python3 scripts/install.py --existing-firefly --backend nvidia --model qwen3.5:9b --context 32768`.

The installer chooses smaller example models and 16K context for CPU/low-memory NVIDIA; AMD/Windows default to a 9B model and 32K context because VRAM detection is not reliably available on all hosts. Use `--model`, `--receipt-model`, and `--context` explicitly for your hardware. The receipt model must support vision and structured output; the analyst must support native tool calling. Existing saved `.env` model choices are preserved unless overridden. Larger context costs memory; check `ollama ps` while responding and lower context or select a smaller model if memory is constrained.

Use the same Compose files for later operations (installer prints the command):

```sh
# CPU: base only; NVIDIA: compose.gpu.yaml; AMD: compose.amd.yaml.
docker compose -f compose.yaml -f compose.windows.yaml ps
docker compose -f compose.yaml -f compose.windows.yaml logs --tail=80 finance-analytics
```

For manual Linux ROCm setup, set `AMD_RENDER_GID` and `AMD_VIDEO_GID` in `.env` to the numeric group IDs of the appropriate `/dev/dri/renderD*` and `/dev/dri/card*` devices, and run with `-f compose.yaml -f compose.amd.yaml`. If both GIDs are the same, use `-f compose.yaml -f compose.amd-single-group.yaml` **instead** (never both AMD overlays). The guided installer selects this automatically. Do not invent a second group ID. `OLLAMA_ROCM_IMAGE` can be set to a compatible ROCm-tagged image. On systems with multiple GPUs verify the selected devices/permissions. No chmod to world-writable device nodes is needed.

## Fresh ledger vs existing ledger

`--new-firefly` generates a private `.env`, `.db.env` and `.cron.env` in `local/firefly/` and declares a separate Docker project, named database/upload volumes and network `firefly-financial-ai-ledger`. It publishes Firefly on `127.0.0.1:8080` only. Its `APP_KEY` and cron token are distinct random 32-character strings; database password is random and identical across the app and DB. Existing files are validated and preserved, never regenerated to fix an existing ledger. If named volumes or network already exist without their private configuration the installer refuses to proceed. Backup the Firefly database and its key together privately. Manage the optional ledger with `cd local/firefly && docker compose ps` (and the same directory for start/stop/logs). Do not use `down -v` to troubleshoot.

`--existing-firefly` attaches the assistant to your configured network and internal URL, without installing/modifying Firefly III. Do not select `--new-firefly` to upgrade or migrate existing accounts. Always ensure the existing Firefly instance is backed up and locally reachable. Firefly credentials are distinct from the Open WebUI login.

## What still requires you

- Create your own account in Firefly III (`localhost:8080` for the optional bundled instance). In Profile, generate two different personal access tokens and enter them into the installer's hidden prompts. If a token is already present it is preserved; edit `local/analytics.env` or `local/receipt.env` privately to replace an expired one.
- Create your first local Open WebUI admin account at `localhost:3000`. Enter that login in the provisioning prompt; credentials travel only over host loopback and are not written to disk by the script. It verifies MCP, creates the private preset and disables signup if requested. No automatic creation of an admin password, disabling authentication or PAT scope escalation.
- Review `local/config/financial-config.json` and change category names/optional targets for your ledger. Confirm actual balances and one known transaction, then test a single receipt at `localhost:3080`.
- `--skip-models` skips pulling, not the requirement for models to exist when provisioning. `--skip-webui` skips assistant provisioning. To resume, rerun with the same options or use `scripts/configure-webui.py` separately. Password/MFA/SSO configurations unsupported by the provisioning script can use manual setup in the README. If Windows can access the published localhost ports but Ubuntu cannot, use [WSL mirrored networking](https://learn.microsoft.com/windows/wsl/networking#mirrored-mode-networking) on supported Windows versions or finish the WebUI configuration manually from Windows; do not broaden service bindings just to make setup work.

## Existing beta.3 installations

Back up `local/` while the receipt sorter is stopped; keep Firefly, WebUI and Ollama data, the existing Compose project name and tokens. Update the source and run the same Compose command used for your current hardware profile with `up -d --build`. Use the single-group AMD overlay if your actual GIDs coincide. There is no need to re-run the installer, regenerate tokens or rebuild the APK. The receipt sorter adds the draft/skip fields on startup, preserving old rows and archive paths. If you have an older unconfirmed receipt, inspect Firefly before unblocking it.

The managed prompt has a small update for partial product search. The tool works even with the older prompt; if you want to refresh the managed preset explicitly, run `python3 scripts/configure-webui.py --model YOUR_CURRENT_MODEL --context YOUR_CURRENT_CONTEXT --refresh-preset` with your actual values, then start a new chat. Custom prompts need not be replaced.

### Budget planning settings

In your existing private `local/config/financial-config.json`, optionally add this top-level object:

```json
"budget_planning": {
  "monthly_funding_eur": null,
  "irregular_reserve_eur": null
}
```

Replace null with your own positive monthly funding and nonnegative irregular reserve assumptions (decimal strings such as `"123.45"`), or leave them unset to supply explicit values in a budget tool call. Explicit arguments take precedence. No personal funding or reserve is preconfigured. Keep the rest of the JSON valid and preserve existing settings. The existing `target_savings_rate_pct` determines the default target.

### Deployment reproducibility

The upstream image references are intentionally configurable via `.env`; the defaults still use moving tags. Set tested immutable image tags/digests for your hardware and the compatible Firefly/Open WebUI versions before production use. Record the resolved images with `docker compose config --images` and the installed dependency versions from your tested containers with `python -m pip freeze`. Do not assume a lock made on another machine matches your architecture. A fully pinned, tested multi-platform dependency/image matrix and a disposable real Firefly integration suite remain follow-up work.

## Existing beta.2 installations

Apply the source update to your existing beta.2 checkout. Back up `local/`, your Firefly ledger and WebUI/Ollama named volumes privately; keep your existing `.env`, Compose project name and tokens. No Android APK rebuild or receipt migration is required. If you have an older hand-written Windows `compose.override.yaml`, use explicit `-f compose.yaml -f compose.windows.yaml` rather than implicitly loading it. Do not delete it until the new profile works. The installer uses explicit Compose files and stops any container Ollama in this project when switching to native Windows (its model volume is retained).

1. For the appropriate profile, run `docker compose -f compose.yaml [-f appropriate-overlay.yaml] up -d --build` (replace the bracketed example with the actual flag, or omit it on CPU). Existing named volumes are reused.
2. If you already built your own model, keep it; use manual settings or provision a separate managed preset. Once the chosen model is available, run:

   ```sh
   python3 scripts/configure-webui.py --model gpt-oss:20b --context 32768
   ```

   The script checks connection ID collisions, reuses an equivalent enabled local connection, verifies 20 tools, and creates `firefly-financial-ai` only if no model occupies that ID. It preserves an existing global default unless `--make-default` is explicitly supplied. Existing managed settings are preserved unless you specify `--refresh-preset`, which explicitly replaces the managed prompt, base model, params and tool bindings while retaining unrelated metadata/access grants. A custom model sharing the same ID is never overwritten. Review model controls/per-chat settings so they don't override the preset's `num_ctx` (some WebUI versions toggle it to 2048). If the provisioner hits a version incompatibility, manually configure the preset and connector as shown in README; no database edits are necessary. Run the setup while no one else is editing settings.
3. Start a **new chat**, select the correct preset and request a known ledger result. Verify the tool actually executes. In Windows PowerShell `ollama ps`, or on Linux `docker compose ... exec ollama ollama ps`, check context and GPU/CPU placement. Native Windows Ollama settings are managed outside Docker.

The optional managed ledger, AMD profile and Windows profile have not been tested end-to-end on physical hardware in the packaging environment. No claim is made of a formal or comprehensive security audit. For version-specific details see [Open WebUI MCP documentation](https://docs.openwebui.com/features/tools/mcp/), [Ollama context configuration](https://docs.ollama.com/context-length) and [Firefly III Docker instructions](https://docs.firefly-iii.org/how-to/firefly-iii/installation/docker/).
