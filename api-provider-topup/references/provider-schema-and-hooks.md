# Provider Registry Schema, Credential References & Post-Top-Up Hooks

This reference defines the external local state schemas, safe credential
reference recipes, declarative post-top-up hook contract, and onboarding steps
for `api-provider-topup`.

## Storage Location & Hygiene

All user-specific configuration lives outside the Skill bundle:

- **Root directory:** `${API_PROVIDER_TOPUP_CONFIG_DIR:-${XDG_CONFIG_HOME:-~/.config}/api-provider-topup}`
- **Global preferences:** `<config-dir>/preferences.json`
- **Per-provider profiles:** `<config-dir>/providers/<slug>.json`

`scripts/provider_registry.py` enforces:
- Strict slug allowlist: `^[a-z0-9][a-z0-9._-]{0,63}$` (and no `..`).
- Directory permissions `0o700`, file permissions `0o600`.
- Symlink rejection on `<config-dir>`, `providers/`, `preferences.json`, and
  every `<slug>.json` on both read and write.
- Atomic writes via same-directory `mkstemp` + `fchmod(0o600)` + `fsync` + `os.replace`.
- Partial-update merges on `save-provider` (untouched fields remain intact;
  use `--clear-field <name>` to clear an optional field; `delete-provider`
  requires `--confirm`).
- **Liveness invariant:** `resolve`, `show-provider`, and `list-providers` all
  check live readability of every local file pointer (`credential_ref.path`,
  `credential_ref.login_data_path`, `post_topup_hook.auth_config_path`, and
  `extra_doc_paths`) and set `ready = (not missing_blocking and not missing_local_paths)`.

---

## `preferences.json` Schema (`schema_version: 1`)

When absent or partially set, fail-closed defaults apply automatically:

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
| `require_explicit_user_payment_action` | boolean | `true` | Requires human scan/confirmation before payment. |
| `allow_auto_charge_saved_card` | boolean | `false` | Must remain `false` for QR-only workflows. |
| `max_autonomous_verification_probe_usd` | number >= 0 | `0.0` | Maximum spend allowed for an automated post-top-up smoke API call; `0.0` disables paid probes without explicit per-run approval. |
| `preferred_payment_channels` | list of strings | `["wechat_pay", "alipay"]` | Ordered channel preference during fee comparison. |
| `default_browser_profile` | string or `null` | `null` | Fallback browser profile ID when a provider profile omits `browser_profile`. |
| `qr_output_mode` | `"auto"` \| `"orca-html"` \| `"png"` | `"auto"` | `"auto"` emits inline Orca HTML when `ORCA_CHAT_SCRATCH_DIR` is set, otherwise PNG. |
| `notes` | string | `""` | Non-secret user reminders. |

---

## `providers/<slug>.json` Schema (`schema_version: 1`)

```json
{
  "schema_version": 1,
  "slug": "example-provider",
  "display_name": "Example API Provider",
  "aliases": ["example", "ex-api"],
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
    "allow_non_private_host": false
  },
  "extra_doc_paths": [],
  "notes": "Stripe embedded checkout renders WeChat Pay QR after clicking Continue."
}
```

### Blocking Slots by Execution Mode

- `check-balance`: `console_url`, `account_identifier`, `credential_ref`
- `topup-qr`: `console_url`, `topup_url`, `account_identifier`, `credential_ref`
- `reissue-qr`: `console_url`, `topup_url`, `account_identifier`, `credential_ref`
- `confirm-and-recover`: `console_url`, `account_identifier`, `credential_ref`
- `register`: none

---

## Supported `credential_ref` Kinds

Never store raw credentials in `providers/<slug>.json`. Choose one typed
pointer below and read the secret strictly inside in-memory browser execution:

| `kind` | Required Fields | Optional Fields | Safe In-Memory Reading Recipe |
|---|---|---|---|
| `markdown_file` | `path` | `email_pattern`, `password_pattern`, `section_hint` | Read `path` directly inside the browser automation script's memory using the regex patterns; fill form fields directly without printing or writing passwords to temporary files. |
| `browser_autofill` | `origin_hint` | `browser_profile`, `login_data_path` | Open the login page in the bound `browser_profile` so the browser fills saved credentials. If verifying whether an account exists locally first, copy `Login Data` read-only and query ONLY `origin_url, username_value` (never decrypt stored password blobs). |
| `env_var` | At least one of `username_env`, `password_env` | — | Store environment variable NAMES (`^[A-Za-z_][A-Za-z0-9_]*$`), never values. Read `os.environ` in-memory during form fill. |
| `keychain` | `service`, `account` | — | Query the OS keychain directly into memory when filling login inputs; never echo output to logs. |
| `password_manager_cli` | `tool`, `item_ref` | `vault` | Invoke the user's installed password manager CLI (such as `op` or `bw`) directly into memory with output suppression; never write to scratch files. |
| `manual_handoff` | — | `login_url`, `instructions` | Open `console_url` (or `login_url`) in the TaskSpace and hand control to the user for manual login, SSO, 2FA, or CAPTCHA; resume only after confirming live logged-in account identity. |

---

## Supported `post_topup_hook` Kinds

### 1. `none`

No downstream gateway reset needed:

```json
{ "kind": "none" }
```

### 2. `http_post_json`

Sends a JSON request to a local/private API router or circuit-breaker endpoint
after balance arrival is verified, then optionally reads back a verification
endpoint:

| Field | Required | Default | Rules |
|---|---|---|---|
| `kind` | yes | — | `"http_post_json"` |
| `url` | yes | — | `http` or `https` scheme only; query string must not carry secret params. |
| `method` | no | `"POST"` | One of `POST`, `PUT`, `PATCH`. |
| `body` | no | `{}` | JSON object (scanned by the Anti-Secret Gate). |
| `auth_config_path` + `auth_token_json_path` | no | — | Both required together. Reads JSON file at runtime and walks dotted keys (e.g. `listen.service_token`) in memory. |
| `auth_env_var` | no | — | Mutually exclusive with `auth_config_path`. Valid env var name holding the runtime token. |
| `auth_header_name` / `auth_scheme` | no | `"Authorization"` / `"Bearer"` | Header name and scheme prefix. |
| `verify_url` | no | — | Optional `GET` readback endpoint; subject to the same scheme and private-host guard as `url`. |
| `verify_json_path` | no | — | Optional dotted JSON path extracted from `verify_url` response. |
| `timeout_seconds` | no | `15` | Positive number, `<= 120`. |
| `allow_non_private_host` | no | `false` | Fail-closed host guard: when `false`, `url`, `verify_url`, and any HTTP redirect target must be `localhost`, loopback (`127.0.0.0/8`, `::1`), RFC1918 private IPs, IPv6 ULA/link-local, or Tailscale CGNAT (`100.64.0.0/10`). Set `true` only when explicitly targeting an external webhook host. |

### Running & Verifying Hooks

```bash
# Always preview first (default is --dry-run; makes zero network requests):
python3 <skill-dir>/scripts/provider_registry.py run-hook --slug example-provider --dry-run

# Execute after balance_after > balance_before is confirmed:
python3 <skill-dir>/scripts/provider_registry.py run-hook --slug example-provider --execute
```

`run-hook` bypasses system proxy variables for private/loopback hosts, rejects
redirects to disallowed hosts, and scrubs resolved auth tokens from all output
and error text.

---

## Anti-Secret Gate

Both `preferences.json` and `providers/<slug>.json` are recursively validated
on every write AND read:

- **Forbidden keys:** raw secret keys (`password`, `passwd`, `secret`,
  `api_key`, `apikey`, `token`, `access_token`, `refresh_token`,
  `service_token`, `cookie`, `cookies`, `private_key`, `authorization`,
  `auth_header`, `client_secret`, and `*_secret` / `*_token` / `*_api_key` /
  `*_password` variants) are rejected with exit `2`.
- **Allowed pointer metadata keys:** `credential_ref`, `password_pattern`,
  `email_pattern`, `username_env`, `password_env`, `token_json_path`,
  `auth_token_json_path`, `auth_env_var`, `auth_config_path`,
  `auth_header_name`, `auth_scheme`, `post_topup_hook`, `login_data_path`,
  `item_ref`.
- **Blocked value patterns:** secret-shaped strings (`sk-<token>`, GitHub PATs,
  AWS access keys, Stripe checkout/API prefixes such as `cs_live_<session>`,
  `Bearer <token>`, JWTs, PEM headers, cookie assignments, or URL query params
  like `?token=` / `?secret=` / `?apikey=`) are rejected everywhere, including
  inside allowed keys and hook bodies.

---

## Onboarding a New Provider (< 2 Minutes)

1. Save non-secret profile metadata and pointers:
   ```bash
   python3 <skill-dir>/scripts/provider_registry.py save-provider \
     --slug example-provider \
     --display-name "Example API Provider" \
     --alias example --alias ex-api \
     --console-url "https://console.example-api.invalid/dashboard" \
     --topup-url "https://console.example-api.invalid/billing/topup" \
     --account-identifier "user@example.com" \
     --browser-profile "profile-main" \
     --preferred-channel "wechat_pay" \
     --currency "USD" \
     --fee-notes "WeChat Pay QR: 0% fee; card: 3% fee" \
     --credential-ref-json '{"kind":"markdown_file","path":"~/.config/example-vault/creds.md","email_pattern":"\\*\\*Email\\*\\*:\\s*`([^`]+)`","password_pattern":"\\*\\*Password\\*\\*:\\s*`([^`]+)`"}' \
     --post-topup-hook-json '{"kind":"http_post_json","url":"http://127.0.0.1:8787/internal/router/reset","body":{"provider":"example-provider"},"auth_config_path":"~/.config/example-gateway/config.json","auth_token_json_path":"listen.service_token","verify_url":"http://127.0.0.1:8787/internal/router/status","verify_json_path":"providers.example_provider.healthy"}'
   ```
2. Verify live pointer readability and mode readiness:
   ```bash
   python3 <skill-dir>/scripts/provider_registry.py resolve --provider example-provider --mode topup-qr
   ```
3. Dry-run the post-top-up hook to verify URL, host guard, and auth pointer resolution without making network calls:
   ```bash
   python3 <skill-dir>/scripts/provider_registry.py run-hook --slug example-provider --dry-run
   ```
