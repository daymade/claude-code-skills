---
name: macos-cleaner
description: >-
  Diagnoses and safely reclaims macOS disk space: caches, logs, app remnants, large/duplicate files,
  Docker/OrbStack, Chromium code-sign clones, developer caches, and an interactive disk usage tree. Use when a Mac is low on storage,
  shows “Caching needs more space”, when consolidating old task evidence, or before deleting anything to avoid data loss. Not for
  Windows/Linux or permission issues (use macos-permissions).
---

# macOS Cleaner

Diagnose the actual source of disk pressure, reclaim only approved space, and prove that the cleanup did not damage user data or co-resident services.

## Entry router

Choose the narrowest path that can answer the request:

| User signal | Route |
|---|---|
| The user explicitly asks to scan or reconcile the whole startup disk, including with GrandPerspective | Use [whole-volume diagnosis](references/whole-volume-diagnosis.md). A named suspect is one branch of the requested audit. |
| Old task directories need useful work retained and intermediate state retired | Use [task evidence closeout](references/task-evidence-closeout.md); separate implementation, originals, rebuildable output and active/unknown inputs before copying or deleting |
| A directory was already copied to an external disk; compare, sync recent work, or retire the internal copy | Start at [lightweight copied-directory verification](references/external-cold-archives.md#verify-an-already-copied-directory-lightly); reuse the copy and existing evidence, then use `scripts/relocate_directory.py` for journaled cutover and retirement |
| The internal disk is filling now, or a background job may be refilling it | [Trace the active writer](references/growth_attribution.md#6-disk-full-emergencies-still-enter-through-here) first |
| The user asks for a whole-disk overview, a size-sorted directory tree, or drill-down by folder | Export the [offline disk usage tree](references/storage-diagnosis.md#interactive-disk-tree) within the approved scan scope |
| Move selected cold data to an SD card or external disk while retaining its original entry | Read [external cold archives](references/external-cold-archives.md) before copying; bind volume identity, pilot metadata fidelity, verify the retained copy and test original-path consumption before retiring the internal payload |
| Identical inactive local files must retain every path and offline availability | Read `references/apfs-shared-blocks.md`; use only authorized explicit pairs, native APFS checks and the bundled guarded executor |
| macOS System Data or protected Apple-managed assets are the named suspect | Start with [System Data and managed assets](references/cleanup_targets.md#system-data-and-managed-assets) for storage categories and read-only reclaim evidence |
| Apple Content Caching, `AssetCacheManagerUtil`, `CacheUsed`, `ActualCacheUsed`, iCloud cache, or “Caching needs more space” | Read `references/apple_content_caching.md` completely before probing or proposing commands |
| Docker, OrbStack, images, containers, or volumes | Read [Docker analysis and object verification](references/docker_analysis.md) |
| Docker build cache | Read [exact-record BuildKit eviction](references/docker_analysis.md#exact-record-buildkit-eviction) |
| Cargo `target` trees or manual CI outputs | Read `references/cleanup_targets.md` → Cargo and manual CI outputs before selecting files; requested test executables and unknown results can live inside dependency-named directories |
| Exact dependency/build trees, retired test Apps, release payloads or generated CI copies | Use [generated-payload plan facts](references/generated-payload-plans.md) in Phase 2; the plan checker consumes current-use, unique-state, recovery and retention facts before returning decisions. If the target contains Git metadata, use `git-safety-net` Mode E before classifying any rebuildable interior |
| Chrome, ChromeDriver, Playwright, Codex Computer Use, Edge, or Chromium has large `*.code_sign_clone` directories | Read `references/chromium_code_sign_clones.md` completely; use the bundled analyzer to separate active, inactive, and unknown exact children and never equate `du` with physical release |
| The user requests inspection of a named cache, directory, application, or service only | Inspect that target first and read the matching semantics in `references/cleanup_targets.md`; do not start a home-directory or whole-disk scan |
| The user asks what has been growing or filling the disk lately, free space fell between two readings, or an older scan export exists (GrandPerspective text export, saved `du` output) | Read `references/growth_attribution.md`; answer with a delta table whose rows name their writer, not a size ranking |
| The source is genuinely unknown | Use the general analysis workflow below; Mole is optional, not the universal first step |

User-provided scope exclusions override every generic scan suggestion. Do not inspect personal directories, credentials, databases, application state, or unrelated services when the user excludes them.

## Safety and authorization contract

1. **Separate observation from mutation.** Complete a read-only diagnosis first. Do not delete, stop a service, edit settings, install or upgrade tools, or run a cleanup preview that may mutate state during that phase.
2. **Confirm the exact target.** On a remote Mac, record the current host identity before any other work. Never infer the machine from an IP, old PID, directory name, or prior report.
3. **Plan before asking.** Before any state change, list every command, what it changes, expected physical space reclaimed, impact, recoverability, and postconditions. Then stop if the user requested a plan-only phase.
4. **Resolve existing authorization before asking.** If the user supplies an exact confirmation phrase, require that phrase. Otherwise reuse an explicit cleanup instruction within its stated scope and conditions. For “clean anything proven safe,” bind exact targets to verified disposable contents, inactivity, retained source/state and restoration cost, then execute those targets without asking again. Unknown contents, unique work, active resources or wider scope need a separate decision; a peer's non-use report supplies evidence, never authorization.
5. **Use precise supported controls — and check them for known defects first.** Prefer an application's supported cache-management command or an exact object ID. "Official" and "precise" are not evidence of safety, so before the first supported-control command runs, do a known-issue check on that exact command at the installed version: a search of the tool's issue tracker for the command name, plus its changelog for fixes landing in a later release than the one installed. A command with an open, version-relevant defect is not a supported control for this skill — treat it like the category-wide commands in the next rule and either upgrade past the fix or use an exact-path alternative. If no supported control exists, an exact application-owned cache directory may be removed only after verifying its owner, confirming the application is stopped or the directory is otherwise inactive, explaining rebuild/redownload impact, and receiving approval. Never target a broad cache root or active application state.
6. **Use the canonical Docker procedure.** Apply [Docker analysis and object verification](references/docker_analysis.md) before selecting Docker cleanup controls.
7. **Avoid broad destructive shell forms.** Do not recommend or execute broad `rm -rf` or glob deletion. For exact approved ordinary files, prefer Finder Trash. The bundled legacy helper permanently deletes and has only the limited guards documented below; never treat it as equivalent to Trash.
8. **Preserve valuable state.** Never target user documents, credentials, SSH material, active databases, application configuration, or running-service state merely to increase the reported savings. Read `references/safety_rules.md` before any file deletion.
9. **Execution follows the user's authorization.** If the user asks only for analysis or wants to run commands personally, hand off the commands. When explicit existing authorization covers the verified targets, execute the exact approved actions and verify them. Unattended recurring deletion logic needs separate approval before it is written or enabled.
10. **Fail fast within the affected target.** An unexpected non-zero command, a mismatched postcondition, an unexpected target, or a changed dependency stops that action. Interpret documented probe statuses such as `lsof` exit 1 with empty output before deciding they are failures. Preserve unresolved state and continue independent authorized targets. A failed optional backup is a reason to reassess whether the backup is needed before changing transfer tools or retrying.
11. **Before promising physical release, establish current allocation and references.** Recover the creating command through an authorized, bounded source when available; it explains initial copy semantics, not today's private blocks or remaining references. A folder name, a sampled shared file, or a small/negative whole-volume `df` change cannot establish zero reclaim or a failed deletion. Keep missing evidence unknown and follow `references/growth_attribution.md` for target measurement and concurrent allocation.

    Distinguish these mechanisms; release depends on the current selected set and references outside it:

    | Created by | `du` nominal | Deleting the copy releases | Fingerprint |
    |---|---|---|---|
    | Independent copy | allocated bytes attributed per inode | Its current private allocation, subject to other retained references and snapshots | Verify allocation; the copy verb alone is insufficient |
    | `cp -c` / `cp -cR` (clonefile) | shared extents may be attributed to every path | Private blocks plus shared blocks whose last references are removed; a fresh clone with a retained source can release little | Different inodes; inspect current native sharing and the selected cohort |
    | `ln` / `cp -l` (hard link) | inode deduplication depends on the traversal's scope | Removing one name does not release an inode still named elsewhere; close every link before estimating | Same device/inode; compare observed names with `nlink` |
    | Retained APFS snapshot | path totals do not reveal all pinned extents | Blocks still referenced by a retained snapshot remain allocated | Inspect snapshots on the affected volume within authorized scope |

    If a copy experiment is needed, use the creating command's actual flags and state its scope. One newly shared sample does not measure an aged directory, partial sharing, or deletion of a whole clone cohort. Distinguish clone streams from hard links using native metadata; do not infer either mechanism from a net `df` delta. Preserve the original observation when later evidence changes its interpretation.

## Phase contract

Use this state machine for every cleanup:

1. **Observe — read-only.** Capture identity, disk baseline, the suspected subsystem's status and configuration, physical allocation, and critical-service health.
1b. **Authorize stateful inspection when unavoidable.** If deeper evidence requires creating a temporary container, pulling an image, mounting a volume, or writing a snapshot, first finish the metadata-only observation, list the exact inspection commands and their side effects, and obtain separate approval. Inspection approval is not cleanup approval.
2. **Plan — no mutation.** Pass the Phase 2 entry gate first, then explain findings, commands, impact, recovery, expected release, and success criteria. Stop at the confirmation gate when authorization is missing or the user requested a plan-only phase.
3. **Execute — approved scope only.** Re-read live state immediately before acting, then run each approved command separately and check its exit status and postcondition.
4. **Verify — independent readback.** Measure disk space and subsystem state again, recheck protected services, and observe long enough to detect immediate refill.

When authorization is missing, stop between phases 2 and 3; printing a plan does not create approval. When an existing instruction already covers the verified targets and consequences, proceed after the gate without reopening the same permission question.

### Choose the deletion basis before creating a backup

- Protect unique source edits, local Git state, credentials, databases and user records. A directory name, age or empty `lsof` result alone does not establish disposability. A backup does not turn an unjustified deletion into a justified one.
- For an inactive, reproducible dependency directory, build cache or retired packaged test App, retain its source/lockfile or current installation and state the rebuild cost. Do not archive, duplicate, extract or hash a second full copy unless the user explicitly asks to preserve that artifact. Evidence of hand edits, unavailable private packages or embedded unique state changes the classification; an imagined possibility does not.
- Treat “safe” as no loss of unique work and no disruption of live use, with restoration cost understood. Do not substitute byte-identical recovery of every disposable artifact for that condition. Do not require exact reproducibility of a retired binary the user has explicitly chosen to discard.
- For each preserved candidate, give the concrete blocking fact and the smallest next check. Resolve those checks within the task; neither “uncertain” nor a modest free-space improvement completes an authorized cleanup while known candidates remain unchecked.
- Before any necessary backup/copy/extraction, run the existing plan checker with `--copy-budget <manifest.json>` on the destination host. Account for all simultaneously retained archives, extracted trees, verification copies and retry partials at uncompressed source size; do not assume compression or APFS sharing will save space. Recheck destination free space before each stage; stop that copy when the declared reserve cannot be kept. Continue independent cleanup. See `references/safety_rules.md` for the manifest contract and limits.

## Phase 1: read-only diagnosis

### Establish the baseline

At minimum, capture:

```bash
/bin/date "+%F %T %Z %z"
/usr/sbin/scutil --get ComputerName
/usr/sbin/scutil --get LocalHostName
/usr/bin/sw_vers
/usr/sbin/sysctl kern.boottime vm.swapusage
/bin/df -k /System/Volumes/Data
/bin/df -h /System/Volumes/Data
```

Use `df -k` for calculations and `df -h` for the human-readable report. Treat an extension, label, or old report as a hint until the live command confirms it.

If the host has a scheduled read-only storage reporter or governance manifest, start with its latest run status and directory report.
Treat listings as evidence only. Even when the managed sweep is empty, classify remaining unregistered hotspots from current evidence before proposing cleanup.

Copy a user-supplied free-space or capacity target exactly. A read-only inventory can proceed without one: report the current values and locate the largest occupants within the authorized read scope. Do not delay that diagnosis to ask for a cleanup target. A cleanup without an explicit target cannot claim that the user's capacity goal has been met; report measured release and remaining candidates instead.

Keep this first phase read-only. Do not run `scripts/cleanup_report.py --snapshot` yet: snapshot mode creates a local state directory and file. Its `--inventory <JSON-or->` mode only consumes existing evidence; follow [the diagnosis CLI](references/storage-diagnosis.md) for exact-file metadata or a non-overlapping inventory report. On a remote target, always run measurement commands on that host; a controller's snapshot must not stand in for the target volume.

### Follow the named suspect before broad scans

- Query the subsystem's own status and settings.
- Measure physical allocation with a bounded `du` on the exact data path only when permissions and user scope allow it.
- Distinguish logical content size, sparse-file apparent size, purgeable space, and physically allocated bytes.
- For APFS clones, label `du` as path-accounted or nominal rather than physical: shared extents can be attributed to every path, so actual release remains unknown until deletion and `df` readback.
- For a suspected growing log, record exact file sizes at two or more timestamps. One large file or one recent mtime does not prove sustained growth.
- Capture the current process, listeners, launch mechanism, and supported health probe of any co-resident service the user marks as critical. Re-resolve PIDs at each checkpoint.

For a named-target-only diagnosis, stop when the known suspect explains the pressure or can meet the requested free-space target. Continue the whole-volume diagnosis when the user explicitly requested reconciliation of the startup disk.

### General analysis when the source is unknown

First separate **occupancy discovery** from **cleanup selection**. Within each authorized root, obtain one shallow size breakdown (for example `du -x -k -d 1 "<approved-root>"`); include hidden children, record inaccessible paths as unknown, and reuse completed measurements. Show the largest occupants even when they must be preserved. Deepen only branches that can materially explain the pressure, close a meaningful coverage gap, meet the requested capacity target, or change a keep/archive/remove decision. Before another pass, state which decision it could change. Defer individually small items unless they are a material aggregate or a proven growth source. Do not rescan completed siblings unless their state changed. This is read-only sizing, not permission to read file contents or delete anything; the approved-path contract below still governs content-bearing roots.

Then run the smallest ordered sequence below that can classify the relevant occupants. For a cleanup target, candidates need supported exact actions and defensible expected physical release before they can satisfy it. Raw allocation totals, logical cache sizes, shared Docker layers, Trash moves, and unverified “potential savings” do not satisfy the stop condition. For an inventory-only request, stop when the authorized roots' largest occupants and coverage gaps are explained; keep deletion pending authorization.

Do not make the physical-confidence ranking hide the user's largest visible
hotspot. When a nominal/path-accounted candidate is larger than the recommended
action, show both numbers and explain why its physical release is uncertain.
Rank by defensible physical release, safety, and effort; report nominal size as
a separate column instead of silently treating it as either zero or fully
reclaimable.

| Order / signal | Read-only action | Stop or continue |
|---|---|---|
| 1. Always | Capture identity and `df -k/-h`; inventory user exclusions | Stop on target mismatch |
| 2. Cache/log pressure, and `~/Library/Caches`, `~/Library/Logs`, plus the XDG dev caches are approved read scopes | `uv run scripts/analyze_caches.py --user-only --include-dev` | Stop when measured candidates can meet the target |
| 3. Developer tools are present and the script's fixed scope is approved | `uv run scripts/analyze_dev_env.py` reads Docker/package managers plus existing `~/Projects`, `~/workspace`, `~/dev`, `~/src`, and `~/code` roots | Route Docker/OrbStack findings to their dedicated reference; skip this helper when any fixed root is out of scope |
| 4. Uninstalled-app residue is plausible and its fixed roots are approved | `uv run scripts/find_app_remnants.py` reads `/Applications`, `~/Applications`, and documented `~/Library` application-state roots | Treat every result as a candidate, never proof of abandonment; skip when that scope is not approved |
| 5. A content-bearing path is explicitly approved | `uv run scripts/analyze_large_files.py --threshold 100 --path "<approved-path>"` | Do not substitute `~`, Downloads, Documents, or the data-volume root when no path was approved |
| 6. Still unknown after bounded checks, and the user explicitly approves Mole's fixed broad scan roots | Read `references/mole_integration.md` and use `mo analyze` through a TTY | Mole cannot accept an arbitrary path scope; skip it when approval is narrower than its documented roots |

An `<approved-path>` is an exact path the user named or explicitly accepted after its scope was described. If none exists, skip large-file and duplicate-content scanning, state that this evidence branch was not authorized, and continue with non-content-bearing evidence. Do not install or upgrade Mole during a read-only phase unless the user separately authorizes that change.

Mole's analyzer scans a fixed set that includes the home directory, application data, system libraries, applications, and volumes. Navigation inside the results does not make the underlying scan path-scoped. If that broad read scope is not approved, do not run Mole; stop with the bounded evidence already collected or ask for the missing scan authorization in the plan.

For an explicitly approved duplicate-file investigation, read the “Optional duplicate files” section in `references/cleanup_targets.md`. It is read-only and never uses an automatic-delete option.

**A large data folder is not a cache — proposing its deletion needs an evidence chain, not a size ranking.** When discovery surfaces a big project-asset / media / dataset directory (not a cache, not an app remnant), read `references/proving-redundancy-before-deletion.md` before proposing deletion. For an already-authorized external relocation, use the copied-directory route above; do not reopen the user's storage decision or require historical non-use to preserve the same entry on another disk.

When discovery is fanned out to sub-agents, each returns candidates and measurements only — the classification, the acceptance, and the proposal happen in the session that runs the Phase 2 entry gate. A sub-agent's inventory is input to the classification table, never the plan.

### Docker and OrbStack

Read `references/docker_analysis.md` before reporting Docker savings. List every image, container, volume and selected build-cache record individually; inspect references and database-like contents; use actual sparse-file allocation rather than apparent size. A resource reported as dangling is not proof that its data is worthless. Build-cache deletion uses that reference's exact-record procedure; installed filter support, reclaimability or ownership left unknown blocks that record's deletion.

## Phase 2: report and resolve authorization

### Phase 2 entry gate

Before starting or extending a long batch, read `references/batch-selection.md`.
Use `scripts/batch_budget.py` to relate the measured pilot, remaining reclaim
ceiling and time to the actual free-space gap; an item count is not capacity success.

A real 2026-09-19 run followed the Phase 1 machinery to the letter and still shipped three bad plans: it proposed preserve-by-default caches (npm `_cacache`, Playwright browsers, Homebrew) as a "low-risk combo" because the rule lives in `references/cleanup_targets.md` — a file the discovery workflow never opens; it proposed `uv cache prune` as zero-impact from a `--help` line plus size ratios, never verifying semantics or the installed version; and it led with 2 GB items beside a 91 GB candidate because no free-space target had been set. The rules that would have caught all three already existed in this skill — in a reference the procedure never opened, which makes them not rules in practice. A prose checklist is only one level better than the reference it summarizes: an independent review of the first draft of this gate found thirteen blocking defects, the deepest being that the gate itself had no mechanical enforcement. Step 4 is therefore a script, not a promise — run it, or the plan does not exist.

1. **State the outcome being reported.** For a cleanup target, use the user's exact value. Without one, deliver the occupancy inventory or ranked decision list; do not invent a capacity target or claim it has been met.
2. **Open `references/cleanup_targets.md`** and classify every candidate the discovery produced into this table, written to a file (step 4 parses it):

   | Target | Nominal size | Physical confidence | Class | Governing rule (verbatim quote) | Expected physical release + basis | Restoration cost | Verdict |
   |---|---|---|---|---|---|---|---|
   | exact target: a path, a service setting (e.g. `AssetCacheManagerUtil` or a plist key), or a supported control (e.g. `chrome://settings/clearBrowserData`) | du output | path-accounted (Phase 1's label for APFS-shared or nominal du) / sparse-aware / engine-reported (a subsystem's own accounting, e.g. Docker `system df`) / unknown — never enter a nominal number as release | PRESERVE / PROPOSABLE / REBUILDABLE / USER-DATA / USER-DECISION | a quote from `cleanup_targets.md`, the route's dedicated reference, or this skill's own SKILL.md (the checker verifies every quote against the whole bundle and prints per-file provenance, so SKILL.md-only quotes stay visible); "no rule found" is itself a finding | an estimate plus how it was derived; unknown is an allowed value | redownload/rebuild cost, or n/a | in action set / not in action set / unlocked by user (quote the direction) |

   - **PRESERVE** — every row of the preserve-by-default table in `cleanup_targets.md` (opened in this step, quoted in the table — step 4 verifies the quotes, so a fabricated quote fails). Out of the action set unless (a) verified never-used evidence exists for the target, or (b) the user explicitly names that target for cleaning knowing the cost. Acknowledging the cost alone does not authorize removal. For a stopped Docker container, an existing conditional Docker cleanup instruction can also unlock an exact object after the Docker procedure proves it safe to retire and binds it to that instruction. Mark the row `unlocked by user`, quote the existing instruction, and state the object-level evidence.
   - **PROPOSABLE** — verified never-used evidence (a dead project, an explicit user statement, an artifact check). Ratios between cache entries and project environments do not establish that any entry was never used.
   - **REBUILDABLE** — not in the preserve-by-default table, has a supported management command or cheap rebuild (Homebrew, pip), restoration cost stated in the row.
   - **USER-DATA** — never in an action set; report the location, never a command.
   - **USER-DECISION** — the user's workflow or ownership knowledge decides; ask, don't propose. Also the home for targets no reference covers ("no rule found"): the plan asks before proposing anything for them.

   If no reference anywhere covers a target, say "no rule found" and classify it USER-DECISION — do not stretch an unrelated rule to cover it.

3. **Apply the gate rules.** Step 4's checker enforces each one mechanically — that is what makes them rules rather than reminders:
   - The action set contains exactly the rows marked "in action set" plus rows marked "unlocked by user" with the user's direction quoted. No state-changing command may name a target absent from the table. PRESERVE rows enter the action set only via never-used evidence or explicit user direction (step 2).
   - The plan leads with the in-action-set row holding the largest expected physical release — unless the table marks another row as the user-visible hotspot or bottleneck (the thing the disk pressure is actually about) with a stated reason. Any other lead row fails this gate; that is the small-fish failure, not conservatism. Never rank by nominal size alone: nominal is not release, and for shared-extent candidates the release is unknown until deletion and `df` readback (step 2's labels).
   - Every destructive command records the owning tool's installed version (or the owning application/service), its semantics source and the selected scope. If the only source is this skill's transcription, say so and verify cheaply against the live tool. Category-wide commands additionally require a known-issue check. `uv cache prune`, `npm cache clean`, `brew cleanup --prune` and unscoped Docker prune are category-wide; the exact-record BuildKit procedure is classified by its selected record, not by the word prune.
   - Unsanctioned category-wide commands (`uv cache prune`, `npm cache clean`, broad Docker prune) stay outside the action set regardless of size or version. `npm cache clean` wipes the preserve-by-default `_cacache` wholesale. Only explicit user direction for an exact unsanctioned command moves it to Phase 3 as a directed action. The scoped BuildKit exception follows `references/docker_analysis.md` and the ordinary object/authorization gates; it does not unlock broad deletion.
   - Zero in-action-set rows is a legitimate outcome: deliver the ranked decision list (PRESERVE and USER-DECISION rows with their unlock costs and evidence) and ask the user which to unlock. An empty action set with a decision list passes; inventing rows or downgrading PRESERVE to fill it does not.

4. **Write the plan to a file, then run the checker before sending it:**
   ```bash
   uv run scripts/check_gate_plan.py --table <gate-table.md> --plan <plan.md>
   ```
   For generated payloads, include the typed facts from `references/generated-payload-plans.md` in the table file. The same checker returns `RETIRE-CANDIDATE` or `PRESERVE`, checks required facts for conventional generated paths, and rejects historical-only retention or unbudgeted backup. Inspect the decisions and unresolved checks; it does not authorize or execute deletion. Other plan families keep their existing table.
   Read the examined-command count and every coverage diagnostic: a proposed deletion with zero commands examined is unchecked. Unrecognized command forms fail `target_coverage` with a nonzero exit; use a supported exact form and rerun before execution. Read-only probes and explicit non-proposals remain excluded. The checker verifies table classification, verbatim rule quotes, recognized destructive-command targets, action classes and unlock rules, preserve-by-default protections, category-wide exclusions, release ranking, and tool verification. It checks each literal operand of `rm` or `/bin/rm`, including `--` and quoted Unicode paths, against its own exact row; shell expansions, unsupported options and unresolved operands fail coverage. It also recognizes `uv run` and Python calls to `safe_delete.py` with relative or absolute script paths. A failing run names the violated rule — fix the plan; do not weaken the checker.

   For `task_evidence_archive.py retire`, the checker reads only the literal, hash-bound schema-1 manifest (up to 16 MiB) and matches every `files[].source` to its own exact row. Missing or changed inputs fail coverage. `prepare` and `verify` are not source deletions; `prepare` still requires `--copy-budget`. Follow [task evidence closeout](references/task-evidence-closeout.md) for archive verification, live-consumer checks, authorization and recovery.

   Failure shapes caught by the checker in a historical plan; fix the plan rather than weakening the checker:
   - **Path form mismatch** (`target_coverage`): the table must carry the same full absolute path the command uses; a `~/` shorthand row does not match a command that names `/Users/…`.
   - **Two targets on one row**: a row naming two paired targets fails to parse — split into one row per target.
   - **"du nominal" in the release column** reads as a nominal number and is rejected; state how the expected release was derived instead, or enter `unknown`.
   - **A single-line osascript inside a table cell** gets cut into pipe-delimited chunks the command matcher cannot reassemble — put the canonical multi-line osascript in the plan's code block, not in a table row.
   - **Naming the command in prose** (an intro sentence mentioning osascript) is parsed as a command start with no matching row — keep command names out of prose, and start table rows with a path, not a label (a row leading with `OrbStack` fails).

Report observed values rather than inferred properties. Use `references/report_templates.md` for the long-form layout and include these fields for every proposed action:

| Field | Required content |
|---|---|
| Current state | Timestamp, target identity, disk used/free/capacity, and subsystem status |
| Evidence | The command and observed value; state whether the number is logical or physical |
| Exact command | The command that would change state, with the exact target or object ID |
| Change | What the command modifies or removes |
| Recoverability | Reversible command, Trash recovery, backup restore, or redownload-only |
| Expected release | Physical-space estimate with unit and assumptions |
| Service impact | User-visible effects and protected-service invariants |
| Postconditions | Values that must be true before the action is called successful |

Classify findings by consequence, not by how tempting the number is:

- **Rebuildable cache:** deletion loses only a local copy, but state the redownload or rebuild cost. Apply the preserve-by-default table in `references/cleanup_targets.md` and the Phase 2 entry gate before moving a preserved target into the action set.
- **User decision required:** value depends on the user's workflow or ownership knowledge.
- **Preserve:** user data, credentials, database state, active configuration, or anything whose role is uncertain.

Do not call a cache “absolutely safe” merely because software can regenerate it. Regeneration time, bandwidth, authentication, and offline availability are real costs.

## Phase 3: execute the confirmed plan

Immediately before the first state-changing command:

1. Reconfirm the target identity and current disk state.
2. Re-query the objects or subsystem status; cleanup plans expire when live state changes.
3. Recheck protected-service health.
4. Compare the approved commands and exact target set with the commands about to run. Any wider or different target set requires new approval. A separately preserved item becoming inactive does not invalidate the plan when it remains explicitly excluded and the approved target-set hash still matches.

Keep approvals and exclusions attached to the original inventory. “Delete these; keep the rest” approves only those targets; “continue looking” resumes read-only discovery. If some approved paths have disappeared, stop the batch and report original, remaining and missing counts. Proceed with a smaller set only after proving it is a subset of that inventory with unchanged identity/content and consequences; the existing authorization can cover that verified remainder. A newly generated replacement at the same path is a changed target. Do not substitute a peer's inactivity report for user approval, or report already-absent paths as deleted by this run. The legacy helper still stops on missing targets; reconcile the plan before invoking it again.

If the approved plan includes creation of a local before/after report artifact, capture the before snapshot now, after approval and before the first cleanup command:

```bash
uv run scripts/cleanup_report.py --snapshot before
```

This writes under `~/.macos-cleaner`, so list it in the plan. It is optional and local-target only; direct `df -k/-h` readings remain the source of truth. Never run it on the controller Mac as a substitute for measuring a remote target.

Run one state-changing command at a time. Read the result before sending the next command. After each command, run the postcondition that can distinguish success from partial success.

For an exact ordinary file that is not user data, application state, a database, or a protected path, prefer a recoverable Finder Trash move after the user confirms the exact path:

```bash
/usr/bin/osascript \
  -e 'on run argv' \
  -e 'tell application "Finder" to delete (POSIX file (item 1 of argv))' \
  -e 'end run' -- "<exact-path>"
```

Moving to Trash usually releases no physical space until Trash is emptied; state that in the plan.

**Remote and headless targets: the Finder channel needs Automation consent, and ssh-originated AppleEvents hang without it.** Measured 2026-10-07 on a headless worker: an ssh session driving the osascript Trash move above blocked indefinitely — nine targets in, target one still present, Trash unchanged, and even a harmless Finder probe (`count of items`) never returned. There is no error to catch; the tell is the silence. Before relying on the Finder channel over ssh, run a bounded probe first and treat a hang as the channel being closed, not as a slow Finder. Stock macOS has no `timeout(1)`, so bound it in AppleScript itself:

```bash
/usr/bin/osascript \
  -e 'with timeout of 1 second' \
  -e 'tell application "Finder" to count of items of trash' \
  -e 'end timeout'
```

The same-volume fallback is a quarantine move, not Trash: `mv` each exact approved target to a directory on the same volume (`<approved-dir>/_quarantine-<date>/`), writing a MANIFEST (original path, size, timestamp) beside it — the original path is what an `mv`-back recovery needs. It shares Trash's safety properties — same-volume `mv` is metadata-only, fully recoverable, and releases no space until a separately approved permanent pass — and it needs no Automation consent. Keep the two phases split exactly as with Trash: the quarantine move and the later permanent deletion are separate approvals, and the plan must name the quarantine location and the MANIFEST. The Phase 2 plan checker recognizes the quarantine form specifically (a leading `mv`, tolerating a command-table cell's backtick, whose first argument is a quoted or path-ish token and whose command carries the `_quarantine-` marker) and binds each such command to its table row exactly as it does the osascript Trash form; an ordinary `mv`, `git mv`, `sudo mv`, a non-quarantine rename, or a prose sentence that merely starts with the word "mv" is deliberately not recognized, so a quarantine command still states each target explicitly in the table.

`scripts/safe_delete.py` is a legacy permanent-deletion helper with an interactive prompt and a limited system/credential denylist. It does not move to Trash, check every user-data root, detect open files, or independently prove reclaimed bytes. Passing multiple paths switches it to one batch confirmation accepting `all`, an index list, or `none` — piping `yes` feeds `y`, which the batch parser rejects as an invalid selection and then cancels the whole batch deleting nothing (measured 2026-10-23); a pre-authorized batch answers `all`. Use it only when the exact non-user-data target and irreversible deletion were explicitly approved:

```bash
uv run scripts/safe_delete.py <exact-path> [<exact-path> ...]
```

Do not use this helper for user documents, application-managed caches such as Apple Content Caching, databases, credentials, or any target whose role is uncertain.

Two narrow Finder-Trash branches remain available without weakening those exclusions:

- For an exact inactive application cache with no verified supported management control, follow the named-cache discovery/in-use protocol in `references/cleanup_targets.md`, explain the rebuild cost, and obtain explicit approval for that exact cache path.
- For duplicate files inside an exact approved user-data root, first show each duplicate set's size/hash and every path. The user must name the copy to keep and each copy to remove. Move only those confirmed files to Finder Trash; never use the permanent helper, an automatic duplicate-selection flag, `all`, a glob, or a directory-level target. Verify the source paths moved to Trash, and state that physical space is not released until Trash is separately reviewed and emptied.

## Phase 4: verify and observe

Verification must cover all clauses of the approved plan:

- Re-read `df -k` and `df -h`; report the net change over the measured window separately from the path-accounted size removed. Check timestamps and `kern.boottime`: a reboot, swap release or concurrent writer makes this a mixed window, not proof that deletion caused the full change. Report the unexplained remainder rather than forcing it onto a directory.
- Re-query the cleaned subsystem's activation, configuration, and physical usage.
- Re-resolve each protected service's PID, listeners, launch mechanism, and health probe. A healthy disk does not prove the service survived. Report a failed invariant and stop the affected action; disk cleanup does not authorize restarting services, terminating other sessions, or repairing an unrelated application.
- Observe at bounded intervals when APFS accounting can lag or the source may refill. Record each timestamp and value.
- When internal disk pressure came from large downloads or desktop cloud-drive clients (such as BaiduNetdisk or QuarkCloudDrive), verify each client's active download and cache destination settings (or run the host's configured download-client placement preflight check, if available) so the next download does not immediately refill the internal volume.
- If the free-space target is missed, stop all deletion. Begin a second read-only analysis and rank remaining sources by measured physical allocation.

Never report “fixed” when only the command exit code is known. A successful cleanup requires both the intended state and the protected invariants. Use the [Phase-4 result fields and representative cases](references/report_templates.md#phase-4-result) to distinguish emergency recovery from an unfinished capacity investigation and to close already-explained work without extra scans.

For a local target whose before snapshot was captured by the helper, generate the comparison with:

```bash
uv run scripts/cleanup_report.py --snapshot after --compare
```

## Resources

- `references/batch-selection.md` and `scripts/batch_budget.py` — select a bounded next batch using supplied capacity and pilot evidence; unknown ceilings stay unknown.
- `references/task-evidence-closeout.md` and `scripts/task_evidence_archive.py` — consolidate exact inactive evidence into a verified original-path archive; bind retirement to that manifest and resume only recorded source intents.
- `references/external-cold-archives.md` and `scripts/relocate_directory.py` — verify a copied directory with metadata and selected content checks, then journal the same-volume rollback rename, original-entry consumer test and exact internal retirement; resume after interruption without copying or hashing the whole payload again.
- `references/apfs-shared-blocks.md` and `scripts/apfs_cow.py` — preserve exact inactive local paths with guarded APFS cloning, pinned rollback, per-item lock release and an exact remainder.
- `scripts/stream_accounting.py` — calculate internal full-clone allocation upper bounds from supplied native observations; not a probe or physical-release measurement.
- `scripts/measure_apfs_allocation.py` — bounded, metadata-only private-allocation observations for explicit physical paths; report partial/unsupported results as unknown, not zero reclaim.
- `references/storage-diagnosis.md` and `scripts/storage_diagnosis.py` — shared analysis/report contract, non-overlapping inventory accounting, role/reference next actions and representative sparse/clone cases; retain unknowns and large visible hotspots without estimating cleanup credit.

Load only the branch relevant to the current task:

- `references/apple_content_caching.md` — Apple Content Caching diagnosis, unit interpretation, supported remote controls, confirmation plan, and post-cleanup verification.
- `references/chromium_code_sign_clones.md` — Chrome/Chromium/Edge code-sign-clone semantics, nominal-versus-physical reporting, exact inactive-target manifests, cleanup verification, and recurrence prevention.
- `references/cleanup_targets.md` — cache, log, application, developer, large-file, and Time Machine target semantics.
- `references/proving-redundancy-before-deletion.md` — Load BEFORE proposing deletion of any big project-asset / media / dataset directory; a size ranking is not evidence.
- `references/whole-volume-diagnosis.md` — reconcile an explicitly requested startup-volume audit, use GrandPerspective or bounded CLI discovery, and rank decision-changing follow-up.
- `references/growth_attribution.md` — "what grew lately" questions: finding and calibrating a baseline export, the not-scanned trap, which file timestamp answers "arrived since", reconciling path-accounted deltas with `df` (swap, snapshots, short-lived copies), and naming the writer.
- `references/docker_analysis.md` — per-object Docker and OrbStack analysis, database-volume safeguards, and refill root-cause diagnosis.
- `references/mole_integration.md` — TTY workflow for interactive Mole analysis and preview.
- `references/report_templates.md` — long-form general and Docker report templates.
- `references/safety_rules.md` — blocked paths, confirmation, recovery, and file-deletion safety checks.
- `scripts/analyze_caches.py` — bounded cache inventory; retain `unknown` measurements and diagnostics, treat incomplete subtotals as known lower bounds, and interpret exit 1 as incomplete measurement or unresolved developer paths rather than zero usage.
- `scripts/check_gate_plan.py` — Phase 2 entry gate checker: parses the classification table and the plan, verifies governing-rule quotes against the references, destructive-command target coverage, action-set class and unlock rules, the preserve-by-default downgrade cross-check, category-wide exclusions, the lead-row ranking rule, and tool verification. Exit 0 is required before a plan may be sent. Command forms outside its declared allowlist fail coverage rather than returning a checked pass.
- `scripts/analyze_code_sign_clones.py` — read-only current-user code-sign-clone inventory; after approval it can revalidate an exact candidate SHA and write a non-overwriting batch manifest.
- `scripts/find_app_remnants.py` — application-remnant candidates; reads its fixed Applications and `~/Library` roots, so require that scope first.
- `scripts/analyze_large_files.py` — large-file discovery inside an approved path; exit 1 marks an incomplete scan (find errors, timeout, unreadable files), never a clean result. "No single file above the threshold" does not make the path small: many below-threshold files can make one directory the dominant cost, so read directory aggregates independently of top single files. Preserving content on a NAS is not the same as local residency. Use an installed, authorized NAS transfer owner (`nas-use` where available); it is not bundled here. Without one, retain the assets and report migration as unverified instead of improvising a copy.
- `scripts/analyze_dev_env.py` — Docker/package-manager inventory plus fixed common-project-root `.git` sizing; require that full read scope first.
- `scripts/safe_delete.py` — legacy guarded permanent deletion for exact approved non-user-data targets; it is not a Trash or recovery tool.
- `scripts/cleanup_report.py` — read-only `--inventory` diagnosis or local-target `--snapshot` before/after observations for `/System/Volumes/Data` by default, with an explicit `--volume` override in snapshot mode.

## Do not use this skill when

- The target is Windows or Linux.
- The requested action requires disabling SIP or bypassing macOS protections.
- The user asks for silent or automatic deletion without an auditable scope and confirmation gate.
- The task is only to tune application behavior and has no disk-space diagnosis or recovery goal.
