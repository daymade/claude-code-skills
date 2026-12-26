---
name: api-provider-topup
description: >-
  Top up third-party API/data providers: check balance, compare channel fees,
  generate mobile QR codes (WeChat Pay/Alipay/Stripe checkout), renew expired
  QR orders, verify credit arrival, run post-topup gateway resets, and persist
  non-secret provider registries/preferences. Use for API 充值/供应商充值/查余额/生成充值二维码/续费/重置路由/JustOneAPI/TikHub/第三方 API 充值.
  Not for bookkeeping or auto-charging saved cards.
---

# API Provider Top-Up

Self-contained, dependency-inverted workflow for topping up third-party API and
data providers via human-scanned mobile payment QR codes, verifying credit
arrival, and recovering downstream API routers without storing secrets in this
Skill bundle or user state.

## Dependency Inversion & State Boundary

- **Skill bundle (methodology only):** Contains generic workflow rules,
  references, and Python 3.9+ stdlib helpers. Never hardcode personal accounts,
  provider passwords, private IPs, or local repository paths here.
- **External user state:** Persisted outside the bundle at
  `${API_PROVIDER_TOPUP_CONFIG_DIR:-${XDG_CONFIG_HOME:-~/.config}/api-provider-topup}/`
  (`preferences.json` and `providers/<slug>.json`, mode `0600` in `0700` dirs).
- **Zero-Secret-in-State:** Persist only typed `credential_ref` pointers,
  console/top-up URLs, account identifiers, browser profile IDs, fee notes, and
  declarative `post_topup_hook` definitions. Never store raw passwords, API
  keys, cookies, Bearer tokens, or checkout session IDs.
- **Thin-orchestrator composition:** Reuse installed browser automation Skills
  (such as `ego-browser` / `ego-lite-use`) when present; read the active
  browser Skill before driving it instead of rebuilding browser internals.

## Mandatory Entry: Resolve → Diff → Ask Once → Persist

Before searching local files, opening a browser, or asking the user questions,
run the deterministic resolver first:

```bash
python3 <skill-dir>/scripts/provider_registry.py resolve --provider <slug-or-alias> --mode <mode>
```

Handle the exit code deterministically:

- **Exit `0` (`ready`):** All blocking slots and local pointer paths are live.
  Proceed directly into the selected mode using the resolved profile and
  effective preferences.
- **Exit `3` (`needs_context` or `ambiguous`):** Stop before acting. Emit one
  consolidated **Ask-Once Card** showing (a) matched profile or ambiguous
  candidates, (b) durable slots already satisfied, and (c) only missing blocking
  slots or disappeared local pointer paths. When the user authorizes one-time
  local discovery or supplies answers, persist non-secret pointers via
  `save-provider` before continuing.
- **Exit `2` (error):** Malformed JSON, symlinked state, unsafe slug, invalid
  schema, or secret-in-state violation. Halt and report the exact JSON error on
  `stderr`; never silently overwrite or guess.

When emitting an **Ask-Once Card** (exit `3`), include:
1. Matched profile slug (or ambiguous candidate slugs if `status == "ambiguous"`).
2. Durable slots already satisfied (reused automatically; never re-asked).
3. Only the missing blocking slots or disappeared `missing_local_paths`, with
   one-line examples (inline non-secret values or local pointer paths).
4. Optional authorization request if the user wants one-time local credential
   file / browser-profile discovery before persisting pointers via `save-provider`.

## Execution Modes

| Mode | Purpose | Blocking Slots | Core Actions & Stop Boundary |
|---|---|---|---|
| `check-balance` | Read-only balance check | `console_url`, `account_identifier`, `credential_ref` | Verify browser profile, log in with in-memory credentials, read live balance, close temporary TaskSpace if opened solely for reading. |
| `topup-qr` *(default)* | Generate mobile payment QR | `console_url`, `topup_url`, `account_identifier`, `credential_ref` | Read `balance_before`, compare channel fees, pick requested QR channel (WeChat Pay / Alipay) + amount, crop & render card via `scripts/render_qr_card.py`, keep browser TaskSpace open, **STOP for human scan**. |
| `reissue-qr` | Renew expired QR order | `console_url`, `topup_url`, `account_identifier`, `credential_ref` | Navigate fresh to `topup_url` for a new order (never reuse a stale modal), verify distinct QR SHA-256 via `scripts/render_qr_card.py --previous-qr <old.png>`, deliver new visual card, **STOP for human scan**. |
| `confirm-and-recover` | Verify arrival & reset downstream | `console_url`, `account_identifier`, `credential_ref` | Refresh console and confirm `balance_after > balance_before`, close temporary browser TaskSpace (`finish({ keep: [] })` + `listTaskSpaces()` readback), execute `scripts/provider_registry.py run-hook --slug <slug> --execute` + readback, run optional bounded smoke call only within `max_autonomous_verification_probe_usd`. |
| `register` / `preferences` | Manage local registry & caps | None | Persist/merge provider pointers (`save-provider`), clear optional fields (`--clear-field`), delete only with `--confirm`, or update `preferences.json` (`save-preferences`). |

## Hard Safety & Privacy Invariants

1. **Fail-closed defaults when unconfigured:**
   `require_explicit_user_payment_action = true`,
   `allow_auto_charge_saved_card = false`, and
   `max_autonomous_verification_probe_usd = 0.0`.
2. **No autonomous card charges:** Never click confirm on a saved bank/credit
   card. Always stop at the human-scanned QR payment step.
3. **Zero secret leakage:** Never log, echo, write to temp files, or embed in
   QR card metadata any raw password, API key, cookie, `Authorization` value,
   or checkout session token (`cs_live_<session>`, `?token=`, `?secret=`). Strip
   URL query strings and checkout session segments before printing snapshots.
4. **Explicit browser profile binding:** Always inspect `profiles()` before
   creating a TaskSpace. Never assume `isDefault: true` is the target profile.
5. **No gate bypasses:** Hand the open browser TaskSpace cleanly to the user
   for CAPTCHA, 2FA, or manual SSO login, then verify live account state upon
   return.
6. **Fail-closed post-topup hooks:** `run-hook` defaults to `--dry-run`, rejects
   non-HTTP(S) schemes, blocks non-private hosts unless `allow_non_private_host`
   is explicitly `true` in the saved provider profile, and reads auth tokens in
   memory without printing them.

## Action-Time Pointers

- **Registering a provider, schemas, `credential_ref`, or `post_topup_hook`:**
  Read [provider-schema-and-hooks.md](references/provider-schema-and-hooks.md).
- **Browser login, fee comparison, embedded iframe checkout, QR capture, reissue, or recovery:**
  Read [browser-qr-checkout-sop.md](references/browser-qr-checkout-sop.md).
- **State store, anti-secret gate, liveness check, and hook execution:**
  Run `scripts/provider_registry.py --help`.
- **QR cropping, duplicate-QR hash guard, and Orca inline HTML card rendering:**
  Run `scripts/render_qr_card.py --help`.
