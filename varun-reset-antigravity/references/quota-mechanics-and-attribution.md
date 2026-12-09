# Antigravity Quota Mechanics, Local Telemetry, and Attribution Gates

## Dual-Pool Architecture

`agy -p /usage --output-format json` reports two independent quota groups, each with a `weekly` and a `5h` rolling bucket:

| Pool | Group Name in `agy /usage` | Typical Bucket IDs | Reset Exposure |
|---|---|---|---|
| `gemini` | `Gemini Models` | `gemini-weekly`, `gemini-5h` | Target of almost all Antigravity resets |
| `3p` | `Claude and GPT models` | `3p-weekly`, `3p-5h` | Isolated from `gemini_only` resets; only affected by explicit `all_models` resets |

Reading `/usage` via `agy -p /usage --output-format json` executes a local/control-plane quota query with **zero model inference and zero token consumption**.

## Bucket States & Sentinel Semantics

`scripts/query_antigravity_usage.py` maps the provider's `reset_time <= 1970-01-01T00:00:01Z` sentinel to `null`. The usage ledger and attribution reject raw sentinel timestamps. Use these normalized conditions for stored snapshots and attribution observations.

| `status` | Condition | Interpretation |
|---|---|---|
| `UNOPENED` | `reset_time_utc` is `null` and `remaining_fraction` is within `1e-6` of `1.0` | A fresh or unused window. Its implied start is also `null`. |
| `LOCKED` | A valid `reset_time_utc` and `remaining_fraction == 0.0` | Pool exhausted until `reset_time_utc` or an intervening reset. |
| `SOFT_LOCKOUT` | A valid `reset_time_utc` and `0.0 < remaining_fraction < 0.01` | Below Antigravity's 1% pre-reservation floor. |
| `ACTIVE` | A valid `reset_time_utc` and `remaining_fraction >= 0.01` | Usable quota inside an active rolling 5h or 7d window. |

Both scripts round the change in remaining fraction to six decimals before applying the five-percentage-point jump threshold.

### Why `reset_time - 7d` Is NOT the Server Reset Timestamp

Antigravity rolling windows open when your **first request after a reset** lands:

- Suppose Varun Mohan resets everyone's Gemini quota at `2026-12-05T22:05:13Z`.
- If you do not send a Gemini prompt until `2026-12-06T01:30:00Z`, `agy /usage` will show `gemini-weekly` `reset_time = 2026-12-13T01:30:00Z`.
- Subtracting 7 days yields `implied_window_start_utc = 2026-12-06T01:30:00Z` — your **first post-reset request**, not the server reset instant.
- Conversely, if your `implied_window_start_utc` is slightly *before* the tweet timestamp (for example, `21:51:28Z` vs tweet at `22:05:13Z`), that is consistent with the backend executing the reset rollout ~15 minutes before the public X post went live.

## Identity Gate (Pairing Requires the Same Login Credential)

`agy /usage` exposes no account identity: it has no whoami/account subcommand, and
the raw JSON, the response table, and the `credential-user-scope` file carry no
email or account id. The only local account-bound signal is the login credential
itself: the macOS keychain item `service=gemini, account=antigravity` holding the
opaque (non-JWT) agy credential. Switching accounts overwrites that item, so a
truncated SHA-256 fingerprint of the secret changes on a switch while remaining
stable on the same account.

`query_antigravity_usage.py --diff/--record` collects opaque identity
fingerprints into each snapshot (`identity.signals`; hashes only — never the
credential material or an account email) and computes `identity_binding`:

| `identity_binding` | Condition | Effect on the pair |
|---|---|---|
| `verified` | At least one account-bound fingerprint exists on both sides and every shared one matches | Normal classification; premature shapes may pair |
| `mismatch` | A shared account-bound fingerprint differs | Pair breaks: transitions become `account_mismatch`, never reset evidence |
| `unverified` | Any side lacks an account-bound fingerprint (legacy rows, keychain denied) | Premature shapes downgrade to `unverified_account_binding` |

Rules:

- `account_binding` is `mismatch` if labels differ **or** fingerprints differ; it
  is `verified` only from fingerprints. Label equality (two reads both labeled
  `primary`) is display-only and never proves binding.
- Keychain `mdat` rotates on token refresh — use the fingerprint, never the
  timestamp. A token rotation while staying on the same account produces a
  conservative false `mismatch` (it breaks a pair); re-record the baseline after
  re-auth. It can never fabricate a reset shape.
- `credential-user-scope` is collected as secondary evidence but is not
  account-bound; it never contributes to `verified`.
- When building `reset_attribution.py` bundles, use distinct `account_id` labels
  whenever `identity_binding` is not `verified` — the gate rejects mismatched
  labels instead of pairing them.

## Use-or-Lose Burn Strategy (No Banked Vouchers)

Because Antigravity does **not** bank extra resets into vouchers:

1. **Before a teased reset (highest-leverage window)**:
   - Check `python3 scripts/query_antigravity_usage.py --markdown --no-ledger`.
   - If the teaser targets Gemini (or unspecified scope during a Gemini cache/model rollout), prioritize burning remaining **Gemini** weekly/5h quota on queued heavy tasks before the reset lands — whatever remains unspent is overwritten back to 100%.
   - Do **not** burn scarce **3P (Claude/GPT)** quota based on a Gemini-only teaser.
2. **Immediately after a confirmed reset**:
   - Check whether the reset pool returned to `UNOPENED` (`100%`) or already opened a fresh rolling window.
   - If you had 10–20% left yesterday and see 85–100% today with a shifted `reset_time` far before your old `reset_time`, run `fetch_signals.py` + `reset_attribution.py` to distinguish a confirmed global reset from natural 7d rollover.

## `scripts/reset_attribution.py` Evidence Bundle Schema

Feed a JSON object to `python3 scripts/reset_attribution.py --input bundle.json` (or via stdin):

```json
{
  "transitions": [
    {
      "event_id": "milestone-reset",
      "before": {
        "account_id": "primary",
        "pool": "gemini",
        "window": "weekly",
        "status": "ACTIVE",
        "remaining_fraction": 0.15,
        "checked_at_utc": "2026-12-05T14:00:00Z",
        "reset_time_utc": "2026-12-08T10:00:00Z"
      },
      "after": {
        "account_id": "primary",
        "pool": "gemini",
        "window": "weekly",
        "status": "ACTIVE",
        "remaining_fraction": 0.87,
        "checked_at_utc": "2026-12-06T12:40:00Z",
        "reset_time_utc": "2026-12-12T21:51:28Z"
      }
    }
  ],
  "events": [
    {
      "kind": "official_announcement",
      "event_id": "milestone-reset",
      "model_scope": "gemini_only",
      "user_scope": "all_users",
      "verified_full_text": true,
      "published_at_utc": "2026-12-05T22:05:13Z",
      "source_url": "https://x.com/_mohansolo/status/2129336314948681895"
    }
  ]
}
```

### Field Values

- `transitions[].event_id` is an optional, case-sensitive label for the reset being investigated. Supply a non-empty string or `null`. Surrounding whitespace is removed.
- `transitions[].before` / `after`:
  - `account_id` accepts a non-empty local label or `null`. Bind readings with the snapshot identity fingerprints (`identity_binding=verified`), not label equality; use distinct labels whenever fingerprints mismatch or are missing. Keep email addresses and other personal information out of labels.
  - `pool`: `"gemini"` | `"3p"`
  - `window`: `"5h"` | `"weekly"`
  - `status`: `"ACTIVE"` | `"UNOPENED"` | `"SOFT_LOCKOUT"` | `"LOCKED"` (default `"ACTIVE"`)
  - `remaining_fraction`: float in `[0.0, 1.0]`
  - `checked_at_utc` is required. Use ISO-8601 with a timezone. The after observation must be strictly later than the before observation.
  - `reset_time_utc` is `null` for `UNOPENED`. Supply an ISO-8601 timestamp with a timezone for all other states.
- `events[]`:
  - `kind`: `"official_announcement"` | `"official_teaser"` | `"community_report"`
  - `model_scope`: `"gemini_only"` | `"gemini_and_argon"` | `"all_models"` | `"unspecified"`
  - `user_scope`: `"all_users"` | `"paid_plans"` | `"unspecified"`
  - `event_id` and `fulfills_event_id` accept non-empty strings or `null` and are trimmed. Use `fulfills_event_id` only on a completion announcement to link it to a named teaser.
  - `verified_full_text` is a boolean. Set it to `true` after reading the original full text. An official announcement or teaser also needs `published_at_utc` with a timezone and an HTTPS `source_url` with a `/<handle>/status/<10–25 digits>` path. Use `x.com`, `www.x.com`, `twitter.com`, `www.twitter.com`, or `mobile.twitter.com` and one of `_mohansolo`, `antigravity`, or `kevinhou22`. Handle and host matching are case-insensitive. Missing or non-first-party URLs leave official claims blocked.
  - `independent_source` defaults to `false`. Set it to `true` only for an independent community report. Supply an HTTPS `source_url` and `published_at_utc` for corroboration.

### Match a Teaser to a Completion

Use a strictly later verified completion. Match a named teaser's `event_id` against either `event_id` or `fulfills_event_id` on the completion. When all identifiers are absent, allow a delay of up to 72 hours. An untagged teaser cannot match a tagged completion.

Require the completion to cover both scopes. `all_models` covers every model scope and `gemini_and_argon` covers `gemini_only`. Otherwise, use an exact model match or an `unspecified` teaser. `all_users` covers every user scope. Otherwise, use an exact user-scope match or an `unspecified` teaser.

### Corroborate a Local Transition

Count two independent reports for the same premature transition. Use the inclusive interval from one hour before its before observation through 24 hours after its after observation. Gemini accepts every supported report model scope. A 3P transition accepts `all_models` or `unspecified`.

When both a transition and a report carry an `event_id`, require equality. A report with no event label can support a compatible named event. Reports with different non-null event labels cannot form a pair. Count X/Twitter status links once per status ID across the default HTTPS port, host aliases, and the `/status/`, `/statuses/`, `/i/status/`, and `/i/web/status/` forms. For other HTTPS pages, lowercase the host, drop the default port, collapse path slashes, and ignore trailing path slashes, query parameters, and fragments. The evidence count reports the largest qualifying group for any single transition.

Use `--no-ledger` for managed or current-only quota checks. It skips local ledger access and returns exit `2` when combined with `--diff` or `--record`. On local runs, a failed snapshot permission change exits with code `1` before writing.

Usage snapshots without account labels still support current quota display. A local diff labels mismatched accounts as `account_mismatch` and labels a premature shape with a missing account as `unverified_account_binding`. Equal or reversed observation times produce `non_monotonic_observation` in usage diffs and fail validation in attribution bundles.

### Claim Gate Matrix

| Gate | Unlocks (`allow`) Only When |
|---|---|
| `claim_global_reset` | A single verified first-party announcement specifies a known model scope and `user_scope` in `{"all_users", "paid_plans"}`, or ≥2 qualifying independent community reports corroborate the same premature transition |
| `claim_all_models_reset` | Verified first-party announcement with `model_scope == "all_models"` |
| `claim_3p_affected` | `claim_all_models_reset` is `allow`, **OR** premature local transition observed on `pool == "3p"` |
| `claim_gemini_reset` | Verified first-party announcement with `model_scope` in `{"gemini_only", "gemini_and_argon", "all_models"}`, **OR** premature local transition on `pool == "gemini"` |
| `claim_teaser_pending` | ≥1 verified teaser has no later verified completion that matches its event and covers both scopes |
| `claim_local_reset_observed` | ≥1 strictly time-ordered, same-account transition classified as `premature_quota_jump` |
| `claim_exact_reset_timestamp` | **Always `block`** — never claim exact server execution timestamps from rolling-window arithmetic or tweet time |

Report `teaser_pending` as the headline verdict when the latest unfulfilled teaser is at least as recent as every verified completion. When a later completion leaves that teaser open, use `claim_teaser_pending` alongside the completion verdict. Derive `official_global_all_models` and `official_global_gemini` from the model and user scopes of the same announcement.
