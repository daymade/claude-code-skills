# Provider Registry Schema, Receipts, Credential References & Hooks

Defines external local state schemas, mode-scoped readiness rules, order-bound
receipts, safe credential references, and declarative post-top-up hooks for
`api-provider-topup`.

## Storage Location & Hygiene

All user-specific state lives outside the Skill bundle:

- **Root directory:** `${API_PROVIDER_TOPUP_CONFIG_DIR:-${XDG_CONFIG_HOME:-~/.config}/api-provider-topup}`
  (an empty or whitespace-only `API_PROVIDER_TOPUP_CONFIG_DIR` falls back to
  `${XDG_CONFIG_HOME:-~/.config}/api-provider-topup`, matching shell syntax).
- **Global preferences:** `<config-dir>/preferences.json`
- **Per-provider profiles:** `<config-dir>/providers/<slug>.json`
- **Order-bound recovery receipts:** `<config-dir>/receipts/<slug>.json`

`scripts/provider_registry.py` enforces:
- Strict lowercase ASCII slug allowlist: `^[a-z0-9][a-z0-9._-]{0,63}$` (no `..`;
  keep Chinese/mixed labels in `display_name` and `aliases`).
- Directory permissions `0o700` (enforced on both newly created and existing
  directories during `save-*` writes) and file permissions `0o600`.
- Symlink rejection on `<config-dir>`, `providers/`, `receipts/`,
  `preferences.json`, and every `<slug>.json` on read and write.
- Atomic writes via same-directory `mkstemp` + `fchmod(0o600)` + `fsync` + `os.replace`.
- **Update & clear semantics:** `save-provider` merges top-level scalar slots
  and deduplicated list fields, while replacing any supplied `credential_ref`
  or `post_topup_hook` object wholesale. `--clear-field` clears any replaceable
  field (including core blocking slots; clearing a mode's blocking slot makes
  that mode report `ready: false` until re-supplied). `delete-provider` and
  `clear-receipt` require `--confirm`.
- **Canonical path normalization:** `save-provider` and `save-receipt` resolve
  local paths (`credential_ref.path`, `credential_ref.login_data_path`,
  `post_topup_hook.auth_config_path`, `extra_doc_paths`, `receipt.qr_path`) to
  canonical absolute paths before persisting so later invocations from any
  working directory remain valid.
- **Exit-code distinction:** `resolve` exits `0` when `ready: true` and `3`
  when `ready: false` or `ambiguous`. `show-provider` and `list-providers`
  return exit `0` on successful readback even when JSON `ready` is `false` —
  always inspect the JSON `ready` bit and diagnostic lists.

---

## `preferences.json` Schema (`schema_version: 1`)

Manage via `show-preferences` and `save-preferences` (not `resolve --mode`):

```json
{
  "schema_version": 1,
  "require_explicit_user_payment_action": true,
  "allow_auto_charge_saved_card": false,
  "max_autonomous_verification_probe_usd": 0.0,
  "preferred_payment_channels": ["wechat_pay", "alipay"],
  "default_browser_profile": null,
  "qr_output_mode": "auto",
  "notes": ""
}
```

| Field | Type | Default | Semantics |
|---|---|---|---|
| `schema_version` | integer | `1` | Must be `1`. |
| `require_explicit_user_payment_action` | boolean (`true` only) | `true` | **Immutable safety invariant.** Setting `false` via CLI or disk fails closed with exit `2` (`unsafe_payment_policy`). |
| `allow_auto_charge_saved_card` | boolean (`false` only) | `false` | **Immutable safety invariant.** Setting `true` via CLI or disk fails closed with exit `2` (`unsafe_payment_policy`). |
| `max_autonomous_verification_probe_usd` | number >= 0 | `0.0` | Cap for optional automated post-top-up smoke API call; `0.0` disables paid probes without explicit per-run approval. |
| `preferred_payment_channels` | list of strings | `["wechat_pay", "alipay"]` | Ordered QR channel preference during fee comparison. |
| `default_browser_profile` | string or `null` | `null` | Fallback browser profile ID. |
| `qr_output_mode` | `"auto"` \| `"orca-html"` \| `"png"` | `"auto"` | `"auto"` emits inline Orca HTML when `ORCA_CHAT_SCRATCH_DIR` is set. |
| `notes` | string | `""` | Non-secret user reminders. |

---

## `providers/<slug>.json` Schema (`schema_version: 1`)

```json
{
  "schema_version": 1,
  "slug": "example-provider",
  "display_name": "Example API Provider",
  "aliases": ["example", "示例供应商"],
  "console_url": "https://console.example-api.invalid/dashboard",
  "topup_url": "https://console.example-api.invalid/billing/topup",
  "account_identifier": "user@example.com",
  "browser_profile": "profile-main",
  "preferred_channel": "wechat_pay",
  "currency": "USD",
  "fee_notes": "WeChat Pay / Alipay QR: 0% fee; card: 3% fee",
  "credential_ref": {
    "kind": "markdown_file",
    "path": "~/.config/example-vault/provider-credentials.md",
    "section_hint": "Example Provider (Primary)",
    "email_pattern": "\\*\\*Email\\*\\*:\\s*`([^`]+)`",
    "password_pattern": "\\*\\*Password\\*\\*:\\s*`([^`]+)`"
  },
  "post_topup_hook": {
    "kind": "http_post_json",
    "url": "http://127.0.0.1:8787/internal/router/reset",
    "method": "POST",
    "body": {
      "provider": "example-provider",
      "action": "reset_circuit"
    },
    "auth_config_path": "~/.config/example-gateway/config.json",
    "auth_token_json_path": "listen.service_token",
    "verify_url": "http://127.0.0.1:8787/internal/router/status",
    "verify_json_path": "providers.example_provider.healthy",
    "verify_expect_equals": true,
    "allow_non_private_host": false
  },
  "extra_doc_paths": [],
  "notes": "Stripe embedded checkout renders WeChat Pay QR after clicking Continue."
}
```

### Mode-Scoped Readiness & Browser Profile Precedence

- **Blocking slots by mode:**
  - `check-balance`: `console_url`, `account_identifier`, `credential_ref`
  - `topup-qr`: `console_url`, `topup_url`, `account_identifier`, `credential_ref`
  - `reissue-qr`: `console_url`, `topup_url`, `account_identifier`, `credential_ref`, plus `prior_receipt` (a persisted `receipts/<slug>.json` matching the profile's `account_identifier` and `currency`; if absent, `resolve` returns `receipt_status: "missing_prior_receipt"` and exits `3` so the workflow either saves the prior order receipt or switches to `topup-qr`)
  - `confirm-and-recover`: `console_url`, `account_identifier`, `credential_ref`, plus `active_receipt` (a persisted `receipts/<slug>.json` matching the profile's `account_identifier` and `currency`; identity mismatch returns `receipt_status: "identity_mismatch"`, `ready: false`, exit `3`)
  - `register`: none
- **Mode-scoped path & prerequisite checks:**
  - `extra_doc_paths` are supplemental notes (load on demand when troubleshooting provider quirks or billing rules). Missing entries report in `missing_optional_paths` and **never** flip `ready` to `false`.
  - `post_topup_hook` auth (`auth_config_path` + `auth_token_json_path`, or `auth_env_var`) is blocking **only** in `confirm-and-recover` mode.
  - When `credential_ref` is blocking, `provider_registry.py` verifies live prerequisites without disclosing secret values: `markdown_file` checks file readability, optional `section_hint` heading match, regex compilation with at least one capture group `(...)`, and a **non-empty extracted capture group (`group(1)`)** on resolve; `env_var` checks each named variable is set and non-empty in `os.environ`; `browser_autofill` requires a resolved browser profile and valid `origin_hint` URL.
- **Browser profile precedence:**
  `credential_ref.browser_profile` > `provider.browser_profile` > `preferences.default_browser_profile`.
  `resolve` outputs `resolved_browser_profile` and `browser_profile_source`.

---

## Order-Bound Recovery Receipts (`receipts/<slug>.json`)

Persist immediately after generating or reissuing a QR code so a fresh session
can verify exact credit arrival and resume hook verification without repeating
mutations:

```bash
# Save after generating QR (initial awaiting_payment only; requires --order-id, --order-evidence, OR both --qr-path & --qr-pixel-sha256):
python3 <skill-dir>/scripts/provider_registry.py save-receipt \
  --slug example-provider --account "user@example.com" --currency USD \
  --opening-balance 4.00 --expected-credit 10.00 \
  --order-id "ord_20261226_001" \
  --order-evidence "Checkout order #ord_20261226_001 created for $10.00" \
  --qr-path "<qr-png-path>" --qr-pixel-sha256 "<64-hex>"

# Verify receipt/order binding + identity + currency + closing balance + paid-order status before calling run-hook:
python3 <skill-dir>/scripts/provider_registry.py verify-settlement \
  --slug example-provider --expected-order-id "ord_20261226_001" \
  --currency USD --closing-balance 14.00 \
  --order-paid-confirmed --mark-confirmed
```

- **Strict revision, identity & order binding:** `save-receipt` generates a
  unique `receipt_id` (`rcpt_<16-hex>`), creates ONLY initial
  `awaiting_payment` receipts (non-initial `--phase` fails closed with exit `2`
  `invalid_initial_phase`), defaults `--account` to the registered profile's
  `account_identifier`, rejects account/currency mismatches against the profile,
  requires explicit order-binding proof (`--order-id`, `--order-evidence`, or
  both `--qr-path` + `--qr-pixel-sha256`; missing all fails closed with exit `2`
  `missing_order_evidence`), and refuses to overwrite/reset an already-progressed
  order (`order_already_progressed`, exit `2`).
- **Settlement gate:** `verify-settlement` requires `--expected-receipt-id`
  and/or `--expected-order-id` (exit `2` `missing_receipt_binding` if both
  omitted; exit `3` `receipt_order_mismatch` if a replacement order overwrote
  the receipt without mutating the replacement receipt), checks profile account
  + currency identity and live `--currency` (requiring `--currency` whenever
  the profile has no currency configured, exit `2` `missing_currency_observation`),
  and verifies `closing_balance - opening_balance >= expected_credit` (within
  `1e-6` epsilon). Any mismatch or shortfall exits `3` (`reconciliation_needed`)
  without mutating the receipt. Passing `--mark-confirmed` also requires
  `--order-paid-confirmed` (exits `3` `order_paid_unconfirmed` if omitted) and
  never downgrades a receipt already in `hook_dispatching`, `hook_executed`,
  `hook_uncertain`, or `verified`.
- **Receipt phase state machine & `resolve` `next_action`:**
  1. `awaiting_payment` → `next_action: "verify_settlement"`
  2. `balance_confirmed` (requires `order_paid_confirmed: true`) → `next_action: "run_hook_execute"` (or `"complete"` if `post_topup_hook.kind == "none"`)
  3. `hook_dispatching` (persisted under exclusive `fcntl.flock` BEFORE sending POST) → `next_action: "verify_only"` (or `"manual_reconciliation"` with `ready: false` if no `verify_url`)
  4. `hook_executed` (persisted immediately after POST 2xx, before GET verify) → `next_action: "verify_only"` (or `"complete"` if no `verify_url`)
  5. `hook_uncertain` (persisted if POST returns HTTP 5xx, 4xx/redirect failure, or transport/timeout/incomplete error) → `next_action: "verify_only"` (or `"manual_reconciliation"` with `ready: false` if no `verify_url`)
  6. `verified` (persisted when GET verify passes on `--execute` or `--verify-only` for a profile-matched receipt) → `next_action: "complete"`
- Inspect with `show-receipt --slug <slug>`; delete after full recovery via
  `clear-receipt --slug <slug> --confirm`.

---

## Supported `credential_ref` Kinds

Never store raw secrets in `providers/<slug>.json`. Every actionable typed URL
field (`console_url`, `topup_url`, `origin_hint`, `login_url`, `url`,
`verify_url`) is validated strictly for `http` or `https` scheme, zero
whitespace or control characters, pure ASCII RFC 1123 hostname or IP literal,
optional ASCII numeric TCP port (`1..65535`; rejects non-ASCII/full-width
digits), and zero embedded URL userinfo (`user:pass@host`).

| `kind` | Required Fields | Optional Fields | Safe In-Memory Reading Recipe |
|---|---|---|---|
| `markdown_file` | `path` | `section_hint`, `email_pattern`, `password_pattern` | In multi-account docs, set `section_hint` to the exact Markdown heading for that account (e.g., `"Example Provider (Primary)"`). Each `*_pattern` must include a capture group `(...)` matching a non-empty value. Read `path` in memory inside the browser script, isolate the matching heading subsection, extract `group(1)`, and fill form inputs without echoing or writing temp files. |
| `browser_autofill` | `origin_hint` (valid HTTP(S) URL) | `browser_profile`, `login_data_path` | Open `origin_hint` in `resolved_browser_profile` so the browser populates saved credentials. Optional read-only `Login Data` checks inspect ONLY `origin_url, username_value`. |
| `env_var` | `username_env` and/or `password_env` | — | Store environment variable NAMES (`^[A-Za-z_][A-Za-z0-9_]*$`) only; read `os.environ` in memory. |
| `keychain` | `service`, `account` | — | Query OS keychain directly into memory when filling login inputs; never echo output. |
| `password_manager_cli` | `tool`, `item_ref` | `vault` | Invoke installed CLI (`op`, `bw`, etc.) directly into memory with output suppression. |
| `manual_handoff` | — | `login_url`, `instructions` | Hand the TaskSpace to the user for manual login, SSO, 2FA, or CAPTCHA; verify signed-in account on return. |

---

## Supported `post_topup_hook` Kinds

### 1. `none`

```json
{ "kind": "none" }
```

### 2. `http_post_json`

| Field | Required | Default | Rules |
|---|---|---|---|
| `kind` | yes | — | `"http_post_json"` |
| `url` | yes | — | Valid `http` or `https` URL (optional numeric port `1..65535`); no userinfo or secret query params. |
| `method` | no | `"POST"` | `POST`, `PUT`, or `PATCH`. |
| `body` | no | `{}` | JSON object. |
| `auth_config_path` + `auth_token_json_path` | no | — | Both required together; resolves dotted JSON key path in memory. |
| `auth_env_var` | no | — | Mutually exclusive with `auth_config_path`; valid env var name. |
| `auth_header_name` / `auth_scheme` | no | `"Authorization"` / `"Bearer"` | Header name and scheme prefix. |
| `verify_url` | no | — | Optional `GET` readback endpoint (passes the same URL + host policy). Auth header is sent ONLY if `verify_url` shares the exact `(scheme, host, port)` origin of `url`; distinct-origin `verify_url` receives NO mutation auth header. |
| `verify_json_path` | no | — | Dotted JSON path extracted from `verify_url` response. |
| `verify_expect_equals` | no | — | Strict JSON equality target (requires `verify_url` + `verify_json_path`; `true != 1`, `false != 0`). Cannot be combined as `null` with `verify_expect_non_null: true` (rejected exit `2` `contradictory_verify_expectation`). |
| `verify_expect_non_null` | no | `false` | Require extracted value to be non-null (requires `verify_url` + `verify_json_path`; evaluated independently alongside `verify_expect_equals`). |
| `timeout_seconds` | no | `15` | Finite number in `(0, 120]`. |
| `allow_non_private_host` | no | `false` | **Exact default host policy:** allows ONLY exact `localhost` or numeric IPs in `127.0.0.0/8`, `::1/128`, `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`, `100.64.0.0/10` (RFC 6598 / Tailscale CGNAT), and `fc00::/7` (IPv6 ULA). RFC 5737/3849 doc ranges (`192.0.2.1`, `2001:db8::1`), link-local (`169.254/16`), and DNS/MagicDNS hostnames are rejected unless `allow_non_private_host: true` is explicitly persisted. |

### Hook Transport, Exit Codes & Retry Semantics

- **No redirects & incomplete-response rejection:** HTTP 3xx responses fail
  closed (`redirect_blocked`, exit `2`) so `Authorization` headers are never
  forwarded across redirects. `IncompleteRead`, `RemoteDisconnected`, socket
  timeouts, and HTTP bodies shorter than advertised `Content-Length` fail
  closed (GET verify returns `incomplete_response` exit `4` with
  `write_succeeded: true`; POST fails as `hook_uncertain` exit `3`).
- **Minimal safe output with key + value scrubbing:** `run-hook` never dumps
  raw upstream HTTP bodies or raw Python exception strings; extracted
  `verify_json_path` projections recursively scrub configured auth secrets from
  **both dictionary keys and values** and cap serialized output to 2,048 bytes.
- **`--dry-run` (default):** Validates configured auth resolution in memory and
  **exits `2`** if auth cannot be resolved; exits `0` with redacted plan when ready.
- **`--execute` (exclusive pre-send claim fence & idempotency guard):**
  - Acquires an exclusive OS file lock (`receipts/.<slug>.lock`, `0o600`,
    symlink-rejected), re-reads the receipt, and requires a profile-matched
    receipt in phase `balance_confirmed` with `order_paid_confirmed: true`.
    Missing/unconfirmed receipts fail closed (`settlement_unconfirmed`, exit
    `2`); already-executed orders fail closed (`hook_already_executed`, exit
    `2`); active/uncertain claims (`hook_dispatching` / `hook_uncertain`) fail
    closed (`hook_reconciliation_needed`, exit `3`) with ZERO POST sent.
  - **Durably persists `phase = "hook_dispatching"` (`hook_dispatched_at`)
    BEFORE sending any HTTP POST bytes**, so concurrent runs or local
    post-write `OSError` failures never repeat a POST.
  - Transitions to `hook_executed` immediately after POST 2xx (before calling
    `verify_url`), `hook_uncertain` (exit `3`, `write_uncertain: true`) on
    HTTP 5xx or uncertain post-send transport/timeout/incomplete errors (and
    fail-closed `hook_uncertain` on 4xx/redirect errors, never reverting to
    `balance_confirmed`), and `verified` when readback passes (exit `0`).
  - Exit `0`: mutation succeeded and verification passed (receipt advances to
    `verified`, or stays `hook_executed` when no `verify_url`).
  - Exit `2`: pre-flight / config / 4xx / redirect error or duplicate/unconfirmed guard.
  - Exit `3`: active `hook_dispatching` claim, HTTP 5xx, or uncertain POST
    transport error (`write_uncertain: true`) — check live state with `--verify-only`.
  - Exit `4`: mutation **already succeeded** (`write_succeeded: true`), but
    local post-write receipt update failed (`hook_persistence_failed`, leaving
    `hook_dispatching` on disk) or verification failed, timed out, returned an
    incomplete response, or missed `verify_json_path` (`hook_executed`). Do
    **not** repeat POST — retry readback safely with:
    ```bash
    python3 <skill-dir>/scripts/provider_registry.py run-hook --slug example-provider --verify-only
    ```
  - **`--verify-only` (explicit endpoint vs order-recovery distinction):**
    Runs only the `GET verify_url` readback and emits distinct
    `endpoint_verified`, `receipt_present`, `receipt_identity_matched`,
    `receipt_updated`, and `order_recovery_confirmed` fields. It advances a
    matching `hook_dispatching`, `hook_executed`, or `hook_uncertain` receipt
    to `verified` (`status: "verified"`, `receipt_updated: true`,
    `order_recovery_confirmed: true`). If no matching receipt exists or the
    receipt identity mismatches the profile, it leaves the receipt untouched
    and reports `status: "endpoint_verified_only"` (`order_recovery_confirmed:
    false`) so an endpoint health check is never mistaken for order recovery.

---

## Secondary Defense-in-Depth Anti-Secret Guardrail

`provider_registry.py` and `render_qr_card.py` run a secondary defense-in-depth
scan blocking forbidden secret key names, secret-shaped tokens (`sk-<token>`,
GitHub PATs, AWS access keys, Stripe prefixes like `cs_live_<session>`,
`Bearer <token>`, JWTs, PEM headers, cookie values), embedded URL userinfo, and
secret query/fragment params. For `render_qr_card.py`, free-text display
metadata fields (`--fee-note`, `--provider-name`, etc.) are never fetched over
the network, so their scan acts purely as a display-hygiene guardrail (unlike
typed URL fields in `provider_registry.py`, which enforce strict ASCII
host/port syntax). Because pattern scanning cannot mathematically prove
arbitrary free-form notes or encoded strings are secret-free, treat strict
typed schemas, browser autofill, or manual handoff as the primary isolation
boundary.

---

## Onboarding a New Provider (< 2 Minutes)

```bash
python3 <skill-dir>/scripts/provider_registry.py save-provider \
  --slug example-provider \
  --display-name "Example API Provider" \
  --alias example --alias 示例供应商 \
  --console-url "https://console.example-api.invalid/dashboard" \
  --topup-url "https://console.example-api.invalid/billing/topup" \
  --account-identifier "user@example.com" \
  --browser-profile "profile-main" \
  --preferred-channel "wechat_pay" \
  --currency "USD" \
  --fee-notes "WeChat Pay QR: 0% fee; card: 3% fee" \
  --credential-ref-json '{"kind":"markdown_file","path":"~/.config/example-vault/creds.md","section_hint":"Example Provider","email_pattern":"\\*\\*Email\\*\\*:\\s*`([^`]+)`","password_pattern":"\\*\\*Password\\*\\*:\\s*`([^`]+)`"}' \
  --post-topup-hook-json '{"kind":"http_post_json","url":"http://127.0.0.1:8787/internal/router/reset","body":{"provider":"example-provider"},"auth_config_path":"~/.config/example-gateway/config.json","auth_token_json_path":"listen.service_token","verify_url":"http://127.0.0.1:8787/internal/router/status","verify_json_path":"providers.example_provider.healthy","verify_expect_equals":true}'

python3 <skill-dir>/scripts/provider_registry.py resolve --provider example-provider --mode topup-qr
python3 <skill-dir>/scripts/provider_registry.py run-hook --slug example-provider --dry-run
```
