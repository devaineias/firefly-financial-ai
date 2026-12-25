# Security boundaries and limitations

This is local beta software intended for a trusted single-user workstation. It is not a hardened multi-tenant finance platform or a security audit. Do not expose it on the public internet.

| Service | Boundary |
| --- | --- |
| Open WebUI | Host loopback port 3000; local authentication must be enabled and signup controlled. | 
| Receipt sorter | Host loopback port 3080; no account authentication, localhost Host checks, CSRF token and cross-site checks. All writes require explicit approval. | 
| Finance analytics | Internal MCP only; no direct receipt state mount or receipt-write token; GET-only Firefly API proxy. | 
| Purchase history gateway | Separate internal network and process; same non-root UID as receipt writer; read-only state mount, no PAT, only fixed bounded GET `/history` and `/prices` plus liveness `/health`. No arbitrary SQL or path traversal. | 
| Receipt proxy | Restricted Firefly list/read and transaction/attachment creation endpoints; no general PUT/PATCH/DELETE. | 
| Ollama | No published host port by default. Local model runtime used by both applications. The Windows profile uses the host API; keep it private and configure native Ollama to disable cloud features. |

The gateway does have access to the receipt state directory at the filesystem level (including archive and other tables). The API exposes only selected approved purchase fields, not that directory. The gateway is an additional boundary against accidental or prompt-driven access, not protection against arbitrary code execution in a compromised gateway. The read-only SQLite mount can return unavailable during an unclean write/recovery, or if user namespace remapping changes permissions. Never make the database world-readable to fix access.

Firefly personal access tokens are not assumed to be individually scoped by Firefly itself. Separate tokens and the restricted proxies reduce exposure, but a stolen token could be used elsewhere with the underlying permissions. The API proxies are not a general application firewall. Docker administrators, other trusted local users with appropriate privileges, or compromised containers on joined networks can bypass some application boundaries. No full host egress firewall is installed: the model network and receipt ingress bridge are ordinary Docker bridges, and the external Firefly network is supplied by the installer. This is **local inference**, not a guaranteed air-gapped deployment. Disable unnecessary Open WebUI remote providers, tools, telemetry and web features according to your installed version; audit traffic if strict offline behavior is required.

The guided installer stores optional new ledger credentials under `local/firefly/` with restricted permissions. It never rotates existing ledger keys or passwords. Open WebUI provisioning uses the local authenticated administrator API, not direct database edits; the password is entered privately and not saved. A managed preset is not a substitute for account access control. Existing installations may retain pre-existing remote-provider settings; review and disable any unnecessary providers. MCP tool annotations describe behavior; the proxy and read-only mounts enforce the actual boundary.

## Data handling

Keep `.env`, `local/`, all receipt images/packs, SQLite files, logs, exported reports, real financial config and any mobile signing keys out of Git. `.gitignore` is a guardrail, not an assurance; review the staged files, history and release artifacts. Use separate private tokens, revoke a leaked token, and back up your ledger/state privately. Treat OCR and model outputs as untrusted; receipt review, category validation, amount reconciliation, duplicate checks and import state tracking reduce risk but do not guarantee accuracy. Do not paste real data into public issues. Submitted receipt corrections are retained in the private SQLite state until an import succeeds or extraction is explicitly rerun; they may contain sensitive purchase notes. Back up or sanitize the database accordingly. HTTP client INFO logs are suppressed in analytics to prevent query strings from disclosing product names; this is not a guarantee that every upstream service redacts logs.

## Known limitations

- Models can fabricate or misinterpret numerical values, even after tools provide correct results. Prompt instructions are not enforcement.
- Only approved receipt snapshots are analysed; edits/refunds or historical notes are not automatically reconciled. Unknown values stay unknown.
- Same-value reconciliation does not establish that each product line was extracted correctly. Manual review remains mandatory, especially with multi-photo overlaps.
- The initial beta has not had a production penetration test, dependency vulnerability review, complete clean-install Docker test or Android device compatibility matrix. Image/dependency tags are not fully pinned. Restrict exposure and validate installation before trusting it with personal records.
