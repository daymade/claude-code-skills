# Antigravity Reset History, Cadence, and Forecast Patterns

## First-Party Accounts

| Handle | Role | Signal Authority |
|---|---|---|
| `@_mohansolo` | Varun Mohan — Head of Antigravity at Google DeepMind | Primary announcer of quota resets and advance teasers |
| `@antigravity` | Official Google Antigravity product account | Official product launches, availability changes, and reset amplifications |
| `@kevinhou22` | Kevin Hou — Head of Product Engineering at Antigravity | Secondary product/engineering updates and occasional quota context |

## Verified First-Party Reset & Teaser Log (Nov–Dec 2026)

Every row below was verified from first-party X post text via `api.fxtwitter.com` on 2026-12-06.

| UTC Timestamp | Beijing Time (CST) | Type | Model Scope | User Scope | Catalyst & Verified Wording Excerpt | Source |
|---|---|---|---|---|---|---|
| `2026-12-05T22:05:13Z` | `2026-12-06 06:05:13` | Completed | `gemini_only` | `all_users` | 5M WAU milestone — *"Resetting Gemini quota for everyone!"* | `https://x.com/_mohansolo/status/2129336314948681895` |
| `2026-12-01T06:19:52Z` | `2026-12-01 14:19:52` | Completed | `gemini_only` | `all_users` | Gemini 3.8 Flash launch & Argon leaving AGY — *"Resetting Gemini quota on AGY for all users"* | `https://x.com/_mohansolo/status/2127648858826223888` |
| `2026-11-26T07:19:24Z` | `2026-11-26 15:19:24` | Completed | `gemini_only` | `all_users` | Thanksgiving — *"Resetting Gemini quota for all Antigravity users"* | `https://x.com/_mohansolo/status/2125851902009311306` |
| `2026-11-23T20:16:58Z` | `2026-11-24 04:16:58` | Completed | `gemini_only` | `all_users` | Carbon for Pro & Hydrogen for all — *"Resetting Gemini quotas for everyone on Antigravity"* | `https://x.com/_mohansolo/status/2124960419429458207` |
| `2026-11-21T09:18:53Z` | `2026-11-21 17:18:53` | Completed | `gemini_only` | `all_users` | Neon cache hit rate +22% rollout done — *"Reset everyone's Gemini quota on Antigravity."* | `https://x.com/_mohansolo/status/2124070033534161407` |
| `2026-11-20T18:38:40Z` | `2026-11-21 02:38:40` | **Teaser** | `unspecified` (landed `gemini_only`) | `unspecified` | Neon cache rollout — *"Will issue a reset after it's done since it burned quota faster!"* (landed **14.7h** later) | `https://x.com/_mohansolo/status/2123848516581892181` |
| `2026-11-17T23:38:48Z` | `2026-11-18 07:38:48` | Completed | **`all_models`** | `all_users` | Antigravity 1st Anniversary — *"resetting quota for everyone across all models!"* | `https://x.com/_mohansolo/status/2122836883877347836` |

### Earlier Historical Index (May–Nov 2026, Tracker-Indexed)

The secondary archive (`https://antigravityreset.org/quota-reset-history`) indexes earlier `@_mohansolo` reset posts from May through Nov 13, 2026. Before quoting wording or scope for any older row, fetch the live post text with `python3 scripts/fetch_signals.py --skip-resetnow --status-id <id>`:

- `2026-11-13`: `2121380918355234957`
- `2026-11-06`: `2118855362518675720`
- `2026-10-16`: `2111220356178751860`
- `2026-09-16`: `2100088051934601229`
- `2026-09-03`: `2095568203799806235`
- `2026-07-21`: `2079636156589994347`
- `2026-06-19`: `2068054113104069058`
- `2026-06-12`: `2065227875947872472`
- `2026-06-02`: `2061960989143441735`
- `2026-05-25`: `2058740603563966758`
- `2026-05-22`: `2057910616153882949`, `2057656550286885284`
- `2026-05-21`: `2057331857755422922`

## Observed Cadence & Catalyst Taxonomy

### Cadence Shift

- **May–Oct 2026 baseline**: Sparse, event-driven resets — roughly every 1–4 weeks (with clustered multi-day bursts during major launch weeks in May and June).
- **Mid-Nov to early-Dec 2026 acceleration**: 7 global resets in 22 days (`Nov 13 → Nov 17 → Nov 21 → Nov 23 → Nov 26 → Dec 1 → Dec 5`), with inter-reset gaps of **2.5 to 4.7 days** (median ~3.8 days).
- **Important forecast discipline**: Do NOT blindly extrapolate a 3–4 day cadence forever as guaranteed. Always check whether recent high cadence was driven by a temporary launch/anniversary wave or an ongoing catalyst queue.

### Five Catalyst Types

1. **Growth / Usage Milestones** (e.g., 5M WAU on Dec 5; 1st Anniversary on Nov 17) — anniversaries are the strongest candidate for rare `all_models` resets; ordinary WAU milestones have so far been `gemini_only`.
2. **Model Rollouts & Deprecations** (e.g., Gemini 3.8 Flash + Argon sunset on Dec 1; Carbon/Hydrogen tier changes on Nov 23) — almost always `gemini_only`.
3. **Cache / Quota-Burn Remediation** (e.g., Neon cache hit rate rollout on Nov 20–21) — **highest advance-warning probability**, because Varun may announce the rollout before it completes and promise a post-rollout reset.
4. **US Holidays & Weekend Build Drives** (e.g., Thanksgiving Nov 26, Friday PT evening/night celebrations such as Dec 5 `22:05 UTC` = `14:05 PT` Saturday / Friday–Saturday boundary).
5. **Silent / Unannounced Recovery Resets** — theoretically possible during backend incidents; require paired local `agy /usage` snapshots plus ≥2 independent community reports to attribute as global.

## Public Discovery Trackers & Reliability Notes

| Tracker | Endpoint | Empirical Behavior (as of Dec 2026) | Usage Rule |
|---|---|---|---|
| **resetnow.ai** | `https://resetnow.ai/agent/index.json` (also `/agent/index.jsonl`, `/feed.xml`) | Structured schema v1 JSON; fresh (indexed Dec 5/6 reset within hours); includes original X `source` URLs. | Primary discovery index (`discovery_only: true`). Always follow `source` URL via `api.fxtwitter.com`. |
| **antigravityreset.org** | `https://antigravityreset.org/quota-reset-history` | Empirically lagged 10+ days on 2026-12-06 (stopped at Nov 26, missing Dec 1 & Dec 5), but keeps May–Nov historical IDs. | Secondary historical index only (`--include-secondary`). Never cite absence here as "no reset". |

## Forecasting & Revision Triggers

When producing a forecast window for the next Antigravity reset:

1. **Always specify `model_scope`** (default `gemini_only`; only predict `all_models` when an explicit anniversary or first-party multi-model cue exists).
2. **Anchor on concrete catalysts, not pure calendar arithmetic**:
   - **High confidence (`<24h` window)**: Only when a verified first-party teaser exists (e.g., *"Will issue a reset after rollout completes"*).
   - **Medium confidence (`2–5 day` window)**: Active model/infrastructure rollout wave or upcoming major holiday/milestone while cadence remains 2–5 days.
   - **Low confidence (`5–10 day` window)**: No visible teaser or scheduled launch; base rate only.
3. **Required `revision_trigger`**: State explicitly what event pulls the window earlier (new `@_mohansolo` cache/outage teaser, sudden model deprecation notice) or invalidates it (10+ days of silence signaling return to baseline sparse cadence).
