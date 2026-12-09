---
name: periodic-observation-cost
description: Check cold, warm and incremental work before deploying or integrating a periodic health observer.
---

# Periodic observation cost and acceptance

Apply when creating, changing or integrating a recurring health observer. Keep
business backfills and historical audits under their own execution contracts;
do not make them an implicit prerequisite of each short health observation.

## Choose frequency from the business window

Before choosing a cadence, name the captured state, tolerated staleness or
missed-change window, the lifetime of relevant changes, and each round's reads
and cost. Compare reasonable intervals by nominal capture delay and scheduled
checks over the same period; include collection, scheduling, sleep and failure
delays. Use probe cost to choose among cadences that meet the business window.

An explicit user interval or applicable domain SLA takes precedence. Without a
user SLO, state a reversible default, its basis and any unverified lifecycle or
coverage assumptions in the current task's plan or result. Existing authorization
governs the change; reversible parameters need no separate approval gate.
No workflow's default interval is a global minimum: short-lived states may require faster capture.

## Bind producer and consumer to one cadence contract

When one job produces timed evidence and another consumes its freshness, select
and validate their budgets together. A healthy producer can otherwise publish
`stale` at its consumer between every two normal segments. Treat this as a
producer–consumer contract defect, not as a network anomaly and not as a reason
to weaken missing-evidence handling.

Record the actual configuration and measured worst case for each term:

| Term | What to record |
|---|---|
| Capture work | Segment duration, preparation/teardown time, heartbeat period and the timestamp carried by each report |
| Scheduling | Native trigger and start-to-start interval; verify work finishes before the next eligible start |
| Observation gap | Largest measured age of the oldest required frame/report, including normal between-segment gaps |
| Consumption | Reader poll interval, decode/read time, and where age is evaluated (use observation completion) |
| Tolerated gap | Maximum acceptable missing-observation window from the business requirement or a declared reversible default |

Require `max_frame_age_seconds` and `max_status_age_seconds` to cover the
producer's measured normal maximum age plus reader/decoder/scheduling margin.
Derive the values from the configured durations and observed rotations; do not
copy a constant from another deployment. Keep independent budgets when frame
freshness and report freshness have different predicates.

Add a deterministic contract test that reads the deployed producer schedule and
consumer configuration, so a later cadence change cannot silently invalidate
the budgets. Then run the installed producer through real file rotation and
sealing while sampling the actual consumer. Require zero normal-gap
`unknown`/`stale` results and completed units with the intended target evidence.
Inject a genuine sustained gap or missing target and require the consumer to
remain failed/unknown; a budget widened until real anomalies disappear is not a
fix.

For example, a 45-second capture started every 60 seconds has normal
between-segment report ages above 20 seconds; a 20-second consumer budget will
misclassify that schedule. The replacement budget must come from the measured
maximum plus margin, not from the fact that 90 seconds happened to pass once.
This procedure defines the contract; the owning project supplies its scheduler,
consumer and regression tests.

## Verify observation cost and delivery

1. Fix the business predicate before optimizing. Preserve owner intent, original
   event time, per-source failures and the distinction between observer failure
   and business failure. Compare old and new verdicts on the same sealed cohort.
2. Inspect every read and query, including reused helpers. Declare the data
   scope, frequency, completion deadline and how work grows with retained history.
   Cache parsed current state durably or use the owner's qualified projection;
   caching raw bytes while decoding all history each cycle still repeats the work.
   Do not use projection refresh time as proof of new business work.
3. Separate cold initialization/rebuild, unchanged warm reads, new-event reads
   and integrity audits. Verify required indexes for lookups and deletions during
   ingestion as well as current-state queries. Declare remaining filename
   enumeration, metadata audits and rebuild cost rather than claiming constant
   work for the whole observer. Preserve explicit invalidation/recovery behavior.
4. Bound external reads with a supervisor the scanned code cannot swallow.
   On timeout, partial input, lock contention or corrupt state, report observation
   failure/unknown; do not restart business work or clear prior failures from
   missing evidence. Judge event age at observation completion. Fit nested polls
   and waits inside the original recovery deadline.
5. Measure actual work with small and larger retained histories: JSON parses,
   bytes opened or SQL execution steps, not only wall-clock time or self-reported
   cache counters. Exercise cold, warm, delta and failure paths. Reintroduce full
   replay and an unindexed query while preserving verdicts: the cost regression
   must reject both. Bind automated checks to the exact source being committed;
   a healthy installed twin cannot certify a bad staged version.
   For verdicts derived from time windows or cumulative counters, inject
   scheduling delay: the same underlying average workload must not become an
   alert merely because sampling took longer. Also exercise a genuine sustained
   anomaly, and missing, empty or invalid time evidence. Delay must not create a
   false alert, real anomalies must remain detectable, and unavailable timing
   must report observation failure. Use measured monotonic intervals for rates;
   a requested sleep or scheduler cadence is not the measured denominator.
6. Run the installed launchd job and independently read its completed report,
   business timestamp, error exit and duration. Interactive speed or launchctl
   registration alone does not pass. Respect other active workloads when a test
   would pause the host. Treat simulated interruption and real sleep/wake
   continuity as separate acceptance evidence. Bind every health verdict to the
   exact completed attempt's `attempted_at`, `completed_at` or `attempt_id`. A
   later round can supersede an earlier timeout or success while other closeout
   work is still running; report the earlier state only as history. One
   successful round establishes that attempt's health, not permanent future health.
7. When the job runs installed byte-copies instead of the source in place, also
   verify the reverse direction: healthy or merged source does not prove the
   runtime was refreshed. Stamp the declared managed files with their selected
   source location and content hashes; report `current`, `stale`,
   `source-unavailable` or `no-stamp` from status and each completed round's
   health record. Exercise unchanged and source-advanced inputs, then require a
   real completed native round to report `current`. An install receipt, missing
   stamp or corrupt stamp is not freshness evidence.

Execute these checks as the deploying operator. Use workload-specific counters
and regression tests; this Skill supplies no universal scan detector. Keep
acceptance incomplete where the observations cannot be obtained.

Stop when equivalent business verdicts, growth/failure controls and the native
completed round are established. Keep power savings and improved delivery
reliability unknown until those outcomes have their own measurements.

Sources: Google's [monitoring guidance](https://sre.google/sre-book/monitoring-distributed-systems/)
separates simple critical monitoring from long-horizon analysis; SQLite's
[query planner](https://www.sqlite.org/queryplanner.html) explains indexed lookup
and full scans. Use executed workload evidence to set the local budget.
