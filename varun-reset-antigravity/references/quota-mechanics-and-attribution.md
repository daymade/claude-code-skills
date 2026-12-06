# Antigravity Quota Mechanics, Local Telemetry, and Attribution Gates

## Dual-Pool Architecture

`agy -p /usage --output-format json` reports two independent quota groups, each with a `weekly` and a `5h` rolling bucket:

| Pool | Group Name in `agy /usage` | Typical Bucket IDs | Reset Exposure |
|---|---|---|---|
| `gemini` | `Gemini Models` | `gemini-weekly`, `gemini-5h` | Target of almost all Antigravity resets |
| `3p` | `Claude and GPT models` | `3p-weekly`, `3p-5h` | Isolated from `gemini_only` resets; only affected by explicit `all_models` resets |

Reading `/usage` via `agy -p /usage --output-format json` executes a local/control-plane quota query with **zero model inference and zero token consumption**.

## Bucket States & Sentinel Semantics

`scripts/query_antigravity_usage.py` classifies each bucket deterministically:

| `status` | Condition | Interpretation |
|---|---|---|
| `UNOPENED` | `reset_time <= 1970-01-01T00:00:01Z` | Rolling window has not been opened yet (e.g., fresh after a reset before the first prompt, or an unused 3P pool). `reset_time_utc` and `implied_window_start_utc` are normalized to `null`. |
| `LOCKED` | `remaining_fraction <= 0.0` (with active `reset_time`) | Pool exhausted until `reset_time_utc` or an intervening reset. |
| `SOFT_LOCKOUT` | `0.0 < remaining_fraction < 0.01` | Below Antigravity's 1% pre-reservation floor; requests fail with quota-exhausted errors even though displayed remaining fraction is non-zero. |
| `ACTIVE` | `remaining_fraction >= 0.01` (with active `reset_time`) | Usable quota inside an active rolling 5h or 7d window. |

### Why `reset_time - 7d` Is NOT the Server Reset Timestamp

Antigravity rolling windows open when your **first request after a reset** lands:

- Suppose Varun Mohan resets everyone's Gemini quota at `2026-12-05T22:05:13Z`.
- If you do not send a Gemini prompt until `2026-12-06T01:30:00Z`, `agy /usage` will show `gemini-weekly` `reset_time = 2026-12-13T01:30:00Z`.
- Subtracting 7 days yields `implied_window_start_utc = 2026-12-06T01:30:00Z` — your **first post-reset request**, not the server reset instant.
- Conversely, if your `implied_window_start_utc` is slightly *before* the tweet timestamp (for example, `21:51:28Z` vs tweet at `22:05:13Z`), that is consistent with the backend executing the reset rollout ~15 minutes before the public X post went live.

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

- `transitions[].before` / `after`:
  - `account_id` accepts a non-empty local label or `null`. Verify the account on both reads and use the same opaque label, such as `--account-id primary` on a local usage query. Keep email addresses and other personal information out of labels.
  - `pool`: `"gemini"` | `"3p"`
  - `window`: `"5h"` | `"weekly"`
  - `status`: `"ACTIVE"` | `"UNOPENED"` | `"SOFT_LOCKOUT"` | `"LOCKED"` (default `"ACTIVE"`)
  - `remaining_fraction`: float in `[0.0, 1.0]`
  - `checked_at_utc` is required. Use ISO-8601 with a timezone. The after observation must be strictly later than the before observation.
  - `reset_time_utc`: ISO-8601 UTC timestamp (required unless `status == "UNOPENED"`, where `null` is allowed)
- `events[]`:
  - `kind`: `"official_announcement"` | `"official_teaser"` | `"community_report"`
  - `model_scope`: `"gemini_only"` | `"gemini_and_argon"` | `"all_models"` | `"unspecified"`
  - `user_scope`: `"all_users"` | `"paid_plans"` | `"unspecified"`
  - `verified_full_text`: boolean (must be `true` for first-party posts whose full text you actually read; summary-only tracker titles stay `false` and cannot unlock official gates)
  - `published_at_utc` is required for verified announcements and teasers. Supply a timezone-qualified publication timestamp.
  - `independent_source` defaults to `false`. Set it to `true` only for an independent community report. For corroboration, provide its `source_url` and `published_at_utc`. Count each HTTP(S) URL once after normalizing scheme and host case and dropping trailing slashes, query strings, and fragments. Count reports published from one hour before the before observation through 24 hours after the after observation of a premature transition, inclusive.

Use `--no-ledger` for managed or current-only quota checks. It skips local ledger access and returns exit `2` when combined with `--diff` or `--record`. On local runs, a failed snapshot permission change exits with code `1` before writing.

Usage snapshots without account labels still support current quota display. A local diff labels mismatched accounts as `account_mismatch` and labels a premature shape with a missing account as `unverified_account_binding`. Equal or reversed observation times produce `non_monotonic_observation` in usage diffs and fail validation in attribution bundles.

### Claim Gate Matrix

| Gate | Unlocks (`allow`) Only When |
|---|---|
| `claim_global_reset` | A single verified first-party announcement specifies a known model scope and `user_scope` in `{"all_users", "paid_plans"}`, or ≥2 qualifying independent community reports each correlate with a same-account premature transition in the bundle |
| `claim_all_models_reset` | Verified first-party announcement with `model_scope == "all_models"` |
| `claim_3p_affected` | `claim_all_models_reset` is `allow`, **OR** premature local transition observed on `pool == "3p"` |
| `claim_gemini_reset` | Verified first-party announcement with `model_scope` in `{"gemini_only", "gemini_and_argon", "all_models"}`, **OR** premature local transition on `pool == "gemini"` |
| `claim_teaser_pending` | ≥1 verified teaser has no strictly later verified completion covering its scope. All-model completions cover every teaser scope. Any later completion covers an unspecified teaser. For other scopes, match the scope or use `gemini_and_argon` to cover `gemini_only`. |
| `claim_local_reset_observed` | ≥1 strictly time-ordered, same-account transition classified as `premature_quota_jump` |
| `claim_exact_reset_timestamp` | **Always `block`** — never claim exact server execution timestamps from rolling-window arithmetic or tweet time |

Report `teaser_pending` as the headline verdict when the latest unfulfilled teaser is at least as recent as every verified completion. If a later completion covers a different model scope, report the completion verdict and use `claim_teaser_pending` to surface the still-open teaser. Derive `official_global_all_models` and `official_global_gemini` from the model and user scopes of the same announcement.
