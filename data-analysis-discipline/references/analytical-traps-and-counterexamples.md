# Analytical Traps and Counterexamples

Worked synthetic examples for Stage 3 and Stage 4 of `data-analysis-discipline`.
Every scenario, metric, and entity below is an invented teaching example designed
to expose exact statistical and forensic failure modes across industries.

---

## 1. Right-Censoring (Follow-Up Horizon Bias)

### Failure mode
Comparing cohorts or items created 1–2 days ago against items created 14–90 days
ago on cumulative totals, then declaring *"the newest batch failed."*

### Synthetic diagnostic calculation
Compare paired snapshots (`T1`, `T2`) of mature items to observe how much volume
arrives after early windows, labeling shares strictly as fractions **observed by
`T2`** (not final lifetime totals):

```text
Cohort A (B2B trial signups, mature):
  Observed at Day 3  (T1):  180 paid conversions
  Observed at Day 14 (T2):  540 paid conversions
  Post-Day-3 share of Day-14 total: 360 / 540 = 66.7% arrived between Day 3 and Day 14

Tutorial B (technical video, long-tail):
  Observed at Day 7  (T1):  12,000 cumulative views
  Observed at Day 21 (T2):  25,000 cumulative views
  Post-Day-7 share of Day-21 total: 13,000 / 25,000 = 52.0% arrived between Day 7 and Day 21
```

### Decision rule
- Right-censoring exists whenever an item's elapsed observation time is shorter
  than the comparison follow-up horizon — even if late share were smaller.
- Compare cumulative outcomes **only over an exact common follow-up horizon**
  (e.g., Day-7 cumulative vs. Day-7 cumulative). Use maturity bands (`Day 0–2`,
  `Day 3–7`, `Day 8–14`, `Day 15–21`) only to group observation status, not to
  compare cumulative totals across unequal elapsed days inside a band.
- Derive age-uncertainty bounds from actual timestamp precision and timezone
  (a date-only column in a known timezone spans one local calendar day —
  normally `24h`, or `23h`/`25h` on daylight-saving transition days; unknown
  timezone widens the bound further).
- Mark immature items as **right-censored / observation pending** and fix a
  same-horizon re-check date.

---

## 2. Time-Pulse Concentration vs. Sustained Regime Shift

### Failure modes
1. **Short-window false positive**: a perfectly flat 3-day window (`100, 100, 100`)
   puts `200 / 300 = 66.7%` in its top 2 days purely because `2 / N = 66.7%`.
2. **Conflating a pulse with a sustained shift**: if the daily median rose from
   `420` to `1,100` *and* two days surged to `32,000` + `28,000`, both a higher
   baseline and an outlier pulse coexist.
3. **Misusing pulse checks on drops or signed series**: top-day concentration
   diagnoses upward spikes on non-negative totals, not sudden drops or signed net
   cash flows (`sum ≤ 0`).

### Synthetic diagnostic calculation (`N = 30` matched daily observations)
```text
Prior 180-day regime (daily):   P50 = 420 | P25–P75 = 280–690 | P90 = 1,450
Current 30-day regime (daily):  P50 = 460 | P25–P75 = 310–740 | Total = 120,000
Uniform 2-day share baseline:   2 / 30 = 6.7%
Top-2 days (Day 18 + Day 19):   34,000 + 28,000 = 62,000
Observed top-2 concentration:   62,000 / 120,000 = 51.7% (>50% alert; 7.8x uniform)
Peak / current-regime P50:      34,000 / 460 = 73.9x
```

### Decision rule
- Apply `top-2` concentration on non-negative series with matched grain and
  `N ≥ 7` periods; compare against both the uniform baseline `2 / N` and the
  `>50%` over-half alert (matching `data-visualization-discipline` Gate 6).
- Always pair `top-2` concentration with `current P50 vs. prior P50` so you know
  whether the underlying steady state moved (`420 → 1,100`) or stayed flat
  (`420 → 460`) underneath the spike.
- Guard edge cases explicitly: if `period_sum ≤ 0` or `P50 == 0`, report raw
  counts and non-zero active days instead of undefined ratios.

---

## 3. Heterogeneous Pools, Scale Confounding, and Non-Circular Stratification

### Failure mode A: pooling incomparable channels
Taking one blended median across Search Ads (high buying intent), Short-Form Feed
(passive discovery), and Community Forums (peer troubleshooting). The blended
median describes no real channel.

**Fix:** Stratify typical-value summaries (`P50 / P25–P75 / P90`) by channel or
platform. If the business decision genuinely needs a portfolio-level number (e.g.,
total spend or weighted blended CAC), declare the exact weighting formula and
show the stratified breakdown beside it.

### Failure mode B: scale confounding and invalid duration proxies
Compare two videos on raw completion rate:
- Teaser (`10s` measured, `62%` completion, `7.5s` avg watch — consistent with
  `62% × 10s + 38% × 3.42s = 7.5s`).
- Walkthrough (`360s` measured, `8%` completion, `52.0s` avg watch, `4.5%` share
  rate).

Evaluating the walkthrough on raw completion rate misses that it drives far
higher sharing and buyer intent. Worse, if an export omits video duration and the
analyst estimates `implied_duration = avg_watch / completion_rate`:

```text
avg_watch = 52.0s, completion_rate = 0.08 -> implied = 52.0 / 0.08 = 650s
Actual measured duration: 360s
```

**Why this proxy is mathematically invalid even with zero replays:**
Let `L` be true duration and `p` be completion rate. For `0 < p < 1` on a shared
viewer denominator with zero replays (at `p = 0`, `avg_watch / p` is undefined):

```text
avg_watch = p * L + (1 - p) * E[watch | incomplete]
avg_watch / p = L + ((1 - p) / p) * E[watch | incomplete]  > L  whenever E[watch | incomplete] > 0
```

With `L = 360s`, `p = 0.08`, and incomplete viewers averaging just `25.22s`:
`0.08 × 360 + 0.92 × 25.22 = 52.0s`, so `52.0 / 0.08 = 650s` **with zero
replays** (replays inflate it even further). Moreover, grouping items by a proxy
that divides by `completion_rate` and then comparing `completion_rate` across
those buckets is **circular** — adding a footnote does not repair circularity.

### Decision rule
- Stratify by **directly measured physical attributes** (file metadata duration,
  word count, contract tier, plan band).
- When physical duration is missing, **do not compare `completion_rate` across
  buckets derived from `completion_rate`**. Either measure file lengths first,
  mark duration buckets unknown, or evaluate length-independent outcomes (shares
  per view, qualified inquiries, demo bookings).

---

## 4. Eligible Population, Unknowns, and Exclusions

### Failure mode
An intake log has `12` leads on Monday, and the `sales_accepted` column is blank
on all `12` rows. Reporting *"0 / 12 (0.0%) — qualification calls failed"* turns
total missingness into a fabricated `0%` outcome.

### Why that is wrong
When all `12` outcomes are blank (`unknown`), the data are consistent with any
true handoff rate from `0%` to `100%`. The only verified fact is a **logging or
routing gap**, not call failure.

### Standard decomposition
Keep four quantities explicit and separate:

```text
Example A (all outcomes unrecorded):
  Eligible leads:            12
  Confirmed sales handoff:    0 / 12 recorded (12 unknown; true handoff rate unknown [0%–100%])

Example B (mixed known, unknown, and step-specific exclusions):
  Total logged inquiries:    24
  Excluded from territory rate (non-customer / vendor spam): 2 -> Eligible inquiries: 22
  Known territory outcomes:  17 (4 in-territory, 13 outside service region) | Unknown: 5
  - Confirmed in-territory share of all eligible: 4 / 22 (18.2%, with 5 unknown -> true range 18.2%–40.9%)
  - Known-outcome in-territory rate:              4 / 17 (23.5%, excluding 5 unknown; check non-response bias)

Example C (percentage-only upstream metric):
  Platform completion rate:  58.4% (source-reported percentage; numerator/denominator not provided)
```

---

## 5. Primary-Source Artifact Inspection (Matched Positive + Counterexample)

### Failure mode
Reading two rows in an ad export:
- Ad A (`180,000` impressions): *"Cut warehouse picking errors by 40%"*
- Ad B (`1,900` impressions): *"Midwest logistics teams cut picking errors by 40%"*

Guessing from titles alone: *"Adding 'Midwest' killed reach because Ad A didn't
narrow by region."*

### What primary-source inspection reveals
Inspecting actual rendered frames (`t=0.5s`, midpoint) and decoded audio tracks
for both Ad A and pre-outcome-matched counterexample Ad B (same platform, same
campaign week, same product offer, same runtime) shows:
- Both videos have identical runtime (`12.0s`), identical decoded audio hash, and
  **identical on-screen text**, including the regional callout on **both** ads.
- What actually differed: Ad A opened with a bright vertical close-up of the
  scanner hardware (`9:16` full-frame), while Ad B opened with a dim wide hallway
  shot in letterboxed landscape framing posted two days later.

### Decision rule
- **Refutation rule**: finding the same feature `X` in both matched items refutes
  the premise *"only A had X"* immediately, regardless of how large the outcome
  ratio is.
- **Pre-outcome matching**: select the closest counterexample using pre-outcome
  attributes (same channel, similar publish window, same offer/format) so you do
  not cherry-pick an unrelated loser.
- **Scope boundary**: when a single incident has a complete primary log (e.g., an
  error trace or call transcript), analyze that log directly without forcing a
  paired counterexample. When one artifact in a comparison is missing, mark it
  **uninspected**, deliver supported findings, and leave the untested mechanism
  open.

---

## 6. Epistemic Ladder and Complete Decision Contracts

### Separating linkage from causal identification
- A row-level join key (`utm_content`, `source_item_id`) proves **recorded
  attribution** (Tier 3), which is still not incremental lift (many buyers might
  have converted organically).
- Conversely, a **randomized geo-lift or holdout test** can identify an
  **incremental causal effect** (Tier 4) from aggregate regional outcomes *even
  without* row-level join keys between impressions and CRM rows.
- Never collapse Tier 2 (adjacent days), Tier 3 (join key), and Tier 4
  (identified causal lift) into one sentence.

### Complete decision contract (all outcome bands covered)

Weak recommendation (reject):
> "Run a paid test on Channel C and keep improving content."

Complete decision contract (accept):
> **Decision: Run a paid acquisition test on Channel C, and for which segment?**
> - **Option A — Segment B in two phases (Recommended)**:
>   - *Phase A (zero media spend)*: retrieve the original policy warning notice,
>     verify account/category eligibility and native lead-form permissions, add
>     `source_campaign_id` to intake, and assign a dedicated responder.
>   - *Phase B ($1,500 hard cap, 14-day test)*: verification fee + capped
>     targeted spend.
>   - **Primary outcome & comparator**: net **qualified demos** in Segment B vs.
>     its matched 14-day pre-test baseline (`1` organic demo/14 days; `0` paid
>     demos).
>   - **Complete band rules at Day 14 or $1,500 cap (whichever comes first)**:
>     - `≥3` incremental qualified demos (`≥4` total vs. `1` baseline) → **continue & scale** next capped tranche;
>     - `1–2` incremental qualified demos (`2–3` total) → **hold flat**, audit cost per demo and
>       lead-to-close economics before adding budget;
>     - `≤0` incremental qualified demos (`0–1` total, including negative net lift) → **pause paid spend**, audit tracking
>       integrity, audience targeting, offer fit, and response speed before any
>       retest (do not assume creative alone failed);
>     - `incomplete measurement` (untagged leads or unlogged dispositions) → **do
>       not scale**; repair logging first and rerun a clean measurement window.
> - **Option B — Segment A first**: wait until active platform restriction lifts
>   and organic baseline is verified.
> - **Option C — Hold all paid spend**: preserves `$1,500` cash, delays
>   attributable paid-channel benchmark data.
