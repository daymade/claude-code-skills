# Session liveness and recovery candidate selection

## Resolve artifacts and identity

Use the shared [inventory and liveness implementation](../scripts/ghostty_session.py)
for storage lookup, filename/cwd encoding, process-to-artifact assignment, metadata
bounds and classification settings. Its `list_sessions`, `_assign_transcripts`,
`_assign_agy_sessions`, `_claude_candidates` and `_codex_candidates` define the current
identity checks; `claude_liveness`, `codex_liveness`, `agy_liveness` and `classify`
define the emitted grades.
Do not maintain another filename pattern, timing tolerance or status catalogue here.

When inspecting original history, load the installed `read-claude-code-history`
or `read-codex-history` owner for that provider. Resolve the actual configuration
home and symlink target rather than assuming profiles share one storage pool.
For Codex, use the reader's indexed physical-rollout selection and verify internal
identity; a filename, underscore, matching cwd or newest file alone proves neither
logical identity nor subagent status. Keep missing, ambiguous or mismatched evidence
unknown; do not substitute an older physical segment.

Resolve live TUI identity through the shared inventory, including UUID-less and
forked processes; process-name matching alone cannot establish absence.
A parent selector is not proof of the child's identity; use the
resolver's verified assignment. Preserve unresolved rows when no unique identity
can be established, and do not treat them as replayable commands.

A snapshot TTY is historical evidence, not a standalone live identity key.
Reboots and tab closures can recycle it for an unrelated process. Resolve the
current live SID first, then join the current PID, TTY, `terminal_id` and
`tab_id`. If a recorded TTY now belongs to a different SID or PID, do not retry
or overwrite that surface on the old binding.

A recovery manifest records each conversation ID once. When triaging live tabs,
use `list_sessions(preserve_duplicates=True)` from the shared inventory and join
each row to the window tree by TTY. Match repeated IDs to their separate
surfaces. A `session: null` in the deduplicated tree can be another live copy,
an unresolved process, or an ordinary shell. Use the process attached to the
exact TTY to resolve any unmatched surface before deciding how to handle its tab.

During an AX traversal, discard the old positional map when the tab count or
order changes, or when an identity-bearing title no longer matches its bound
session. Rebuild the mapping from a fresh observation instead of continuing with
old indexes. A status-only title change also requires fresh target binding but
does not itself prove a new session identity. A selector in a title can
corroborate the SID; the current process/SID binding remains authoritative.

## Classification

Read the implementation above when diagnosing an emitted grade or changing its
threshold/error handling. Grades describe captured evidence, not substantive work
inside a requested activity window or the user's current restore preference.
Use the [restore selection rules](../SKILL.md#quick-start) for the requested set.

Inspect original event timestamps and structured errors through the selected
reader. File mtime, quoted error prose and a credential's future expiry do not
establish conversation activity or account health. A verified identity with an
unavailable artifact and an identity that cannot be verified are different evidence
boundaries; preserve the distinction reported by the reader and shared resolver.

## Select recovery candidates by a time window

Enter this recipe before choosing a recovery set when the snapshot is absent,
outdated or partial (unresolved TUIs or retained-unverified rows), without waiting
for a count challenge. Also use it when a user questions a snapshot's size or asks
which sessions were active after a time. The executing agent uses the installed
history readers; the automatic watcher reads only bounded identity metadata,
not conversation-body activity (see [automatic snapshots](automatic-snapshots.md)).
This is a read-only selection step, not authorization to reopen or continue every
candidate.

1. Bind the date, timezone and end of the requested window before querying. For
   reboot recovery, stop at the reboot boundary so the current recovery conversation
   cannot enter the old set. State an inferred date explicitly; do not silently
   replace the user's window with the default `active` threshold.
   If no activity cutoff was requested, use the recovery context to bound lookup,
   not to declare older tabs closed. Inspect known snapshot/retained IDs separately
   from time-window additions; early last activity does not exclude those IDs.
   For a remote-access client restart, apply the
   [host and interruption checks](https://github.com/daymade/claude-code-skills/blob/main/daymade-claude-code/read-codex-history/references/terminal-session-recovery.md#bind-the-affected-surface)
   before querying history.
2. Report automatic backup coverage separately: recorded IDs, identified at
   capture, retained-unverified IDs, and unresolved TUIs. A retained row is neither
   confirmed live nor confirmed closed. Use the
   [observation-health check](automatic-snapshots.md#verify-observation-health)
   before drawing conclusions about backup freshness.
3. Load `read-codex-history` and use its indexed inventory with explicit bounds:

   ```bash
   python3 <codex-reader-dir>/scripts/list_local_history.py \
     --source codex --index-only --all-projects --include-archived \
     --from-date <FROM_ISO_WITH_ZONE> --to-date <TO_ISO_WITH_ZONE> \
     --limit <candidate-cap> --format json
   ```

   Read coverage, warnings and truncation. The index's created/updated interval
   selects candidates only; an older session resumed during the window remains
   eligible. Verify selected rollout identity and original records through that
   reader. Exclude automated/noninteractive work from terminal candidates using
   verified metadata. Preserve unknown when the index or selected artifact is
   unavailable; do not replace it with a raw-history scan.
4. For Claude rows already named in the snapshot, load `read-claude-code-history`
   and read those exact IDs. The Codex inventory above cannot establish Claude
   continuation coverage. Keep absent/unexamined Claude membership explicitly unknown.
   For Antigravity (`agy`) candidates — including sessions whose SQLite
   `last_modified_time` lagged after resume or abrupt termination — load
   `read-claude-code-history` and follow its `Antigravity (agy)` section
   (`SKILL.md#antigravity-agy`, including `--list --sort activity`) rather than
   sweeping raw transcripts or relying on DB timestamps alone.
5. Qualify activity by original event timestamps inside the window: user or agent
   messages, reasoning, and tool calls/results can establish activity. File mtime,
   index update time, metadata-only records and token/heartbeat events cannot.
   Distinguish substantive work, scheduled status reports and peer coordination;
   the latter two do not establish continued work on the business task. Use the
   latest relevant exchange to name the work, rather than an old title or prompt.
6. Return last qualifying activity with timezone, current topic, session ID and
   membership evidence. Separate past-snapshot rows from additional verified
   terminal-origin candidates: terminal origin does not prove Ghostty membership
   or that the tab remained open at shutdown. Do not infer either from a matching cwd.
   After a remote-client restart,
   [correlate the interrupted set and exclude live IDs](https://github.com/daymade/claude-code-skills/blob/main/daymade-claude-code/read-codex-history/references/terminal-session-recovery.md#correlate-the-interrupted-set)
   before freezing the restore manifest.
7. Freeze selected snapshot and Codex rows with `reconstruct --only ... --out ...`.
   For explicit Antigravity (`agy`) conversation IDs, including full UUIDs absent
   from the snapshot, use `reconstruct --agy-id <uuid>... [--agy-cmd <alias>] --out ...`.
   Pass the requested shell alias with `--agy-cmd`, for example `--agy-cmd a`.
   For a mixed set, pass `--agy-id` alongside `--only` and include the chosen
   Antigravity IDs in the filter. Carry the same manifest through preview,
   restore and reconciliation. Keep the original snapshot unchanged.
   Do not automatically discard waiting or older sessions when no time filter was
   requested. Stop selection when the requested set and coverage gaps are clear.
