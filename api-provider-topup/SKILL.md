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
data providers via human-scanned mobile payment QR codes, verifying order-bound
settlement, and recovering downstream API routers without storing credentials in
this Skill bundle or user state.

## Dependency Inversion & State Boundary

- **Skill bundle (methodology only):** Generic workflow rules, references, and
  Python 3.9+ stdlib helpers. Never hardcode personal accounts, passwords,
  private IPs, or local repository paths here.
- **External user state:** Lives outside the bundle at
  `${API_PROVIDER_TOPUP_CONFIG_DIR:-${XDG_CONFIG_HOME:-~/.config}/api-provider-topup}/`
  (`preferences.json`, `providers/<slug>.json`, and `receipts/<slug>.json`;
  `0600` files in `0700` dirs; empty env override falls back to XDG default).
- **Zero-Secret-in-State:** Persist only typed `credential_ref` pointers,
  URLs, account identifiers, browser profile IDs, fee notes, order receipts,
  and declarative `post_topup_hook` definitions. Regex/signature scanning in
  `provider_registry.py` and `render_qr_card.py` is a **secondary
  defense-in-depth guardrail** (it cannot prove arbitrary opaque notes contain
  no secrets); pair it with strict schemas, secret-free browser tooling, and
  manual login handoff whenever isolation cannot be guaranteed.
- **Thin-orchestrator composition:** Reuse installed browser automation Skills
  (such as `ego-browser` / `ego-lite-use`) when present; if unavailable, fall
  back to the host's authorized browser tool or manual user browser handoff.

## Mandatory Entry: Resolve → Diff → Ask Once → Persist

Before searching local files, opening a browser, or asking questions, run:

```bash
python3 <skill-dir>/scripts/provider_registry.py resolve --provider <slug-or-alias> --mode <mode>
```

Handle exit codes deterministically:

- **Exit `0` (`ready`):** All mode-scoped blocking slots, credential
  prerequisites, active receipt (for `confirm-and-recover`), and required local
  paths are verified. Proceed using `resolved_browser_profile` and effective
  preferences. *(Note: `show-provider` and `list-providers` exit `0` even when
  `ready` is `false` — always inspect the JSON `ready` field.)*
- **Exit `3` (`needs_context` or `ambiguous`):** Stop before acting and emit
  one consolidated **Ask-Once Card**:
  - When `reason == "provider_not_found"` or `"no_providers_registered"`, state
    no profile matched, list `available_providers`, and ask once for the mode's
    blocking fields (plus optional authorization for one-time local discovery).
  - When `status == "ambiguous"`, list candidate slugs and ask the user to pick.
  - Otherwise show the matched slug, already-satisfied slots (never re-asked),
    and only remaining `missing_blocking`, `missing_local_paths`,
    `missing_env_vars`, `credential_issues`, `hook_issues`, or `receipt_issues`
    (`missing`, `missing_prior_receipt`, or `identity_mismatch`). Persist durable
    non-secret updates via `save-provider` (merges top-level fields; replaces
    supplied `credential_ref` or `post_topup_hook` whole; `--clear-field` clears
    any replaceable slot).
- **Exit `2` (error):** Malformed JSON, symlinked state, unsafe slug/URL/port,
  unsafe payment preference, contradictory hook expectations, missing order
  evidence, unconfirmed/duplicate hook execution, or secret-in-state violation.
  Halt and report the exact JSON error on `stderr`; never overwrite silently.

## Execution Modes & Preferences CLI

| Mode / Command | Blocking Slots | Core Actions & Stop Boundary |
|---|---|---|
| `resolve --mode check-balance` | `console_url`, `account_identifier`, `credential_ref` | Verify browser profile, log in, read live balance, close temporary TaskSpace. |
| `resolve --mode topup-qr` *(default)* | `console_url`, `topup_url`, `account_identifier`, `credential_ref` | Read `opening_balance`, compare fees, verify button only generates a QR order, render card via `scripts/render_qr_card.py`, persist receipt via `save-receipt`, keep TaskSpace open, **STOP for human scan**. |
| `resolve --mode reissue-qr` | `console_url`, `topup_url`, `account_identifier`, `credential_ref`, `prior_receipt` | Require a matching prior receipt (if `missing_prior_receipt`, save prior order evidence or switch to `topup-qr`). Create a **new provider order** at `topup_url` (new order ID != prior order ID is primary freshness proof); pass `--previous-qr <old.png>` to `scripts/render_qr_card.py` when `prior_qr_available` is true (omit with note if prior PNG is absent), update `save-receipt`, **STOP for human scan**. |
| `resolve --mode confirm-and-recover` | `console_url`, `account_identifier`, `credential_ref`, `active_receipt` *(account & currency matched)* | Follow `resolve`'s `receipt_phase` & `next_action`: `awaiting_payment` → read live `closing_balance` & currency, run `verify-settlement --expected-order-id <id> --currency <cur> --order-paid-confirmed --mark-confirmed` (stop on exit `3`), close TaskSpace (`finish({ keep: [] })` + `listTaskSpaces()` readback); `balance_confirmed` → `run-hook --execute` (exclusively claims `hook_dispatching` before POST, then `hook_executed`/`hook_uncertain`, blocking duplicate POST); `hook_dispatching`/`hook_executed`/`hook_uncertain` → `run-hook --verify-only` (check `order_recovery_confirmed`, advances to `verified`); optional bounded smoke probe within `max_autonomous_verification_probe_usd`. |
| `resolve --mode register` / `save-provider` | None | Persist or update provider profiles (`save-provider`, `delete-provider --confirm`). |
| `show-preferences` / `save-preferences` | *(Separate CLI — not a `resolve --mode`)* | Inspect or update non-payment preferences (`max_autonomous_verification_probe_usd`, `default_browser_profile`, `preferred_payment_channels`, `qr_output_mode`). |

## Hard Safety & Privacy Invariants

1. **Single unified QR/human payment boundary:** This Skill prepares
   QR-based / human-confirmed checkout ONLY and **never** clicks final payment
   confirmation on a saved bank card. `require_explicit_user_payment_action = true`
   and `allow_auto_charge_saved_card = false` are immutable enforced invariants
   (unsafe values fail closed with exit `2`). `max_autonomous_verification_probe_usd`
   defaults to `0.0`.
2. **Verify QR-only action before clicking:** Before clicking `Continue` / `Pay`
   in checkout, verify on-page evidence that it only creates/shows a scannable
   QR order. On card-only providers, STOP and hand the browser TaskSpace to the user.
3. **Zero secret leakage:** Never log, echo, write to temp files, or embed in
   QR card metadata any raw password, API key, cookie, URL userinfo, or checkout
   session token (`cs_live_<session>`, `?token=`, `?secret=`). Strip query
   strings and checkout session segments before printing snapshots.
4. **Explicit browser profile binding:** Always inspect `profiles()` before
   creating a TaskSpace; follow `resolved_browser_profile` precedence
   (`credential_ref.browser_profile` > `provider.browser_profile` >
   `preferences.default_browser_profile`) and never assume `isDefault: true`.
5. **No gate bypasses:** Hand the TaskSpace cleanly to the user for CAPTCHA,
   2FA, or manual SSO login, then verify live signed-in account identity.
6. **Fail-closed post-top-up hooks:** `run-hook` defaults to `--dry-run` (exits
   `2` if configured auth is missing), disables HTTP redirects, rejects
   incomplete responses, scrubs configured secrets from both JSON keys and
   values, scopes auth strictly to `post_topup_hook.url`'s exact
   `(scheme, host, port)` origin, restricts hosts to explicit
   private/loopback/CGNAT/ULA CIDRs unless `allow_non_private_host: true`, and
   uses an exclusive file lock + pre-send `hook_dispatching` claim fence so
   concurrent, failed, or resumed runs never repeat an accepted POST.

## Action-Time Pointers

- **Schemas, receipts, `credential_ref`, `post_topup_hook`, and readiness rules:**
  Read [provider-schema-and-hooks.md](references/provider-schema-and-hooks.md).
- **Browser login, fee comparison, embedded iframe checkout, QR capture/reissue, settlement, and recovery:**
  Read [browser-qr-checkout-sop.md](references/browser-qr-checkout-sop.md).
- **Registry, receipts, preferences, and hook CLI:** Run `scripts/provider_registry.py --help`.
- **QR decode/crop, pixel-duplicate guard, and Orca HTML card CLI:** Run `scripts/render_qr_card.py --help`.
