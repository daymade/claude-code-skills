# macOS Cleanup Targets Reference

Detailed explanations of cleanup targets, their safety levels, and impact.

## System Data and managed assets

On macOS 27, read General → Storage in System Settings first. Apple describes
[System Data](https://support.apple.com/en-mt/guide/mac-help/syspf5a64aa6/27/mac/27)
as a variable, system-managed category that also includes data outside the named
categories. Record the category and startup-volume baseline before attributing
any of it to MobileAsset. If the asset directory is protected, use the category
and existing `mobileassetd` reclaim logs before attempting filesystem traversal.
Keep the directory protections in place.

Read a short window around an existing scan or reclaim event. For example:

```bash
/usr/bin/log show --last 15m --style compact --info \
  --predicate 'process == "mobileassetd" AND (eventMessage CONTAINS[c] "dirSize" OR eventMessage CONTAINS[c] "RECLAIMED" OR eventMessage CONTAINS[c] "never remove")'
```

Identify one scan from its event boundaries. Sum `dirSize` once per distinct
asset path within that scan. Count a repeated path with the same size once. Keep
redacted paths, conflicting sizes and incomplete scan coverage explicit. Label
the subtotal as bytes for the assets visible in that scan. Keep three observations
separate in the report:

- **Occupied** — the System Data category for the volume and, where available,
  the scan-visible `dirSize` subtotal for the named assets. The two measurements
  have different scopes.
- **Reclaimable** — bytes the system identifies as eligible, or unknown if the
  scan does not establish eligibility or size. Treat `never remove` as the
  recorded policy for that asset.
- **Reclaimed** — the bytes the daemon reports for a completed event, including
  a recorded zero such as `RECLAIMED:0`. Check the volume's free space before and
  after when both readings are available. An empty or truncated log window
  leaves the event result unknown.

Treat retention policy and zero-byte reclaim as diagnostic results. Leave
protected assets to the system and continue with the other storage categories if
more explanation of the volume's occupancy is needed.

## System Caches

### ~/Library/Caches

**What it is**: Application-level cache storage for user applications.

**Contents**:
- Browser caches (Chrome, Firefox, Safari)
- Application temporary files
- Download caches
- Thumbnail caches
- Font caches

**Safety**: 🟡 **Rebuildable, not automatically disposable**

**Impact**:
- Apps may be slower on first launch after deletion
- Websites may load slower on first visit (need to re-download assets)
- Local cache copies are regenerated, but redownload time, bandwidth, authentication, and offline availability may matter

**Size**: Typically 10-100 GB depending on usage

Inventory exact application-owned subdirectories first and prefer the application's supported cache-management command when one exists. If none exists, verify the owning application is stopped or the directory is otherwise inactive. After the user approves the named directory and rebuild/redownload impact, use the recoverable Finder Trash command from the main skill. Do not route application state through the legacy permanent-deletion helper.

Do not pass `~/Library/Caches/*` or the whole cache root. Do not remove an exact cache directory while its owning application or service is using it. The application may store active state beside disposable cache files.

### /Library/Caches

**What it is**: System-level cache storage (shared across all users).

**Safety**: 🟡 **System-managed; inspect and use the owning subsystem's supported control**

**Impact**: System-wide redownload/rebuild cost; some entries are protected or active.

Do not delete `/Library/Caches/*` as a category. Identify the owning subsystem, confirm the exact target, and prefer its supported reset or cache-management command.

### Package Manager Caches

#### Homebrew Cache

**Location**: `$(brew --cache)` (typically `~/Library/Caches/Homebrew`)

**What it is**: Downloaded package installers and build artifacts

**Safety**: 🟡 **Rebuildable**

**Impact**: Re-downloading packages on next install/upgrade; `brew cleanup` (including `-s` and `--prune=all`) also removes older installed `/opt/homebrew/Cellar` or `/usr/local/Cellar` formula versions, not only cached downloads, which can disrupt background services or scripts pinned to a specific Cellar path. Run `brew cleanup --prune=all -n` (`--dry-run`) first to verify whether Cellar versions or only cache files are listed.

**Cleanup after the exact Homebrew impact is approved**:
```bash
brew cleanup -s          # Safe cleanup (removes old versions)
brew cleanup --prune=all # Category-wide: removes all cache files AND old Cellar versions of installed formulae
```

Note that `brew cleanup -s` scrubs cache downloads while keeping downloads for currently installed formulae/casks, whereas `brew cleanup --prune=all` removes all cache files; both also delete old Cellar formula versions. If active daemons or scripts depend on pinned Homebrew Cellar versions and Cellar paths must stay untouched, do not run `brew cleanup` wholesale; inspect exact files inside `$(brew --cache)/downloads` instead and move only approved download archives to Trash.

#### npm Cache

**Location**: `~/.npm` or configured cache directory

**Safety**: 🟡 **Rebuildable**

**Impact**: Packages will be re-downloaded when needed

**Cleanup after the redownload impact is approved**:
```bash
npm cache clean --force
```

Under the Phase 2 entry gate this command is category-wide and unsanctioned in a plan's action set — it wipes the preserve-by-default `_cacache` wholesale, the same reasoning that bars `uv cache prune`. It stays available as a user-directed action or an unlock option with the redownload cost stated, never as a skill-proposed action-set entry. The narrow `_npx` target below is the skill-sanctioned form.

#### pip Cache

**Location**: `~/Library/Caches/pip` (macOS)

**Safety**: 🟡 **Rebuildable**

**Impact**: Packages will be re-downloaded when needed

**Cleanup after the redownload impact is approved**:
```bash
pip cache purge
# or for pip3
pip3 cache purge
```

**pnpm store.** Always run `pnpm store path` in the relevant project context
before classifying any `store/v*` directory as obsolete. Directory version numbers
alone cannot identify the active store. Check other pnpm configurations that may
use the candidate. For hard-link/clone allocation and store-retirement
classification, see [node_modules](#node_modules).

## Application Logs

### ~/Library/Logs

**What it is**: Application log files

**Safety**: 🟡 **Diagnostic history; inspect before deletion**

**Impact**: Loss of diagnostic information (only matters if debugging)

**Typical size**: 1-20 GB

After confirming no active investigation needs the logs, move exact named files/directories through the recoverable Finder Trash path in the main skill. Do not remove the whole log root.

### /var/log (System Logs)

**What it is**: System and service log files

**Safety**: 🟡 **System-managed diagnostic history**

**Impact**: Loss of system diagnostic history

**Note**: macOS automatically rotates logs, manual deletion rarely needed

### App-Private Transfer / Kernel Logs under ~/Library/Application Support

**What it is**: Rotating diagnostic logs stored inside desktop sync or cloud-drive client data directories (for example `~/Library/Application Support/com.baidu.BaiduNetdisk-mac/BaiduYunKernel/Data/*_kernel.log`), which can accumulate gigabytes outside `~/Library/Logs`.

**Safety**: 🟡 **Diagnostic history inside an application-support root; inspect exact log files only**

**Impact**: Loss of historical transfer debug logs; removing the parent application-support directory would destroy client state and settings.

**Cleanup and recurrence check**: Never target the parent `Application Support` directory. After confirming active transfers are idle and no investigation needs the historical logs, propose only exact rotated log files via the recoverable Finder Trash path. Separately verify the client's active download and cache destination across its real preferences/transfer state (GUI settings, `NSOSPLastRootDirectory` plist bookmark, and transfer DB) rather than trusting a single historical kernel cache DB alone, so future downloads target an external volume when intended.

## Application Data

### ~/Library/Application Support

**What it is**: Persistent application data, settings, and databases

**Safety**: 🟡 **Caution required**

**Contains**:
- Application databases
- User preferences and settings
- Downloaded content
- Plugins and extensions
- Save games

**When it may become a removal candidate**:
- Application is confirmed uninstalled
- Folder belongs to trial software no longer used
- Folder is for outdated version of app (check first!)

**When to KEEP**:
- Active applications
- Any folder you're uncertain about

**Recommendation**: Use `find_app_remnants.py` to identify orphaned data

**Derived search indexes and local VM images.** Distinguish rebuildable SQLite
full-text search indexes and stopped local sandbox VM images (`rootfs.img`) from
live application databases. Before proposing removal, verify the owning app and
its processes have stopped, the file can be regenerated or is no longer needed,
and it contains no unique user state. Honor the no-touch rules below.

### ~/Library/Containers

**What it is**: Sandboxed application data (for App Store apps)

**Safety**: 🟡 **Caution required**

**Same rules** as Application Support - only delete for uninstalled apps

### ~/Library/Preferences

**What it is**: Application preference files (.plist)

**Safety**: 🟡 **Caution required**

**Impact of deletion**: App returns to default settings

**When to delete**:
- App is confirmed uninstalled
- Troubleshooting a misbehaving app (as last resort)

## Development Environment

### High-value developer caches: preserve by default

These were explicit decision points in the original skill and remain reachable for any named-cache request. A cache can be rebuildable and still be valuable. Measure the exact live path and establish acceptable rebuild or download cost before proposing removal. Apply the Phase 2 entry gate for never-used evidence or explicit user direction, including its Docker-specific instruction for previously used containers.

| Target | Value retained | Real deletion impact | Default |
|---|---|---|---|
| Xcode DerivedData | Compiled products and indexes for active projects | The next full build can take materially longer; prior field examples were 10–30 minutes | Keep unless the user names inactive projects or accepts the rebuild |
| npm `_cacache` | Downloaded package content | `npm install` redownloads packages; constrained networks can turn this into a long reinstall | Keep; do not confuse it with `_npx` |
| uv cache | Downloaded/built Python packages | Environments may need to fetch or rebuild dependencies again | Keep unless the user accepts dependency restoration cost |
| Playwright browser cache | Browser binaries used by automation | Browsers must be downloaded again; this can be several GiB | Keep when tests or automation use Playwright |
| iOS DeviceSupport | Symbols/support files for attached iOS versions | Xcode/device debugging may need to download support again | Keep for iOS versions still in use |
| Hugging Face cache | Model weights and datasets | Large models may take hours to redownload and may be unavailable offline | Keep unless exact artifacts are obsolete |
| ModelScope cache | Model weights and datasets, often chosen for China-accessible delivery | Same redownload/offline cost as other model stores | Keep unless exact artifacts are obsolete |
| JetBrains caches | IDE indexes and caches | The IDE must re-index; prior field examples were 5–10 minutes | Keep for active projects |
| Stopped Docker containers | Writable container state and restartable instances | Removing them can lose state and prevents `docker start` reuse | Inspect every container; never classify by stopped status alone |

The historical time/size examples above are impact illustrations, not current measurements. Use live allocation and the user's actual network/project activity in the plan.

#### Targeted discovery and measurement

Do not reopen a broad Mole scan for a named developer cache. Resolve one exact path from the current tool/application configuration, then measure only that path.

| Target | Authority for the exact live path | Default candidate only when no override is found | Supported/narrow next step |
|---|---|---|---|
| Chromium code-sign clones | `scripts/analyze_code_sign_clones.py` resolves the current user's `DARWIN_USER_TEMP_DIR` sibling `X` directory and validates exact owned roots | None; do not scan every user's `/private/var/folders` tree | Read `chromium_code_sign_clones.md`; preserve active/unknown children and bind any inactive batch to the analyzer's exact candidate SHA |
| Xcode DerivedData | Xcode **Settings → Locations → Derived Data** | `~/Library/Developer/Xcode/DerivedData` | Quit Xcode; prefer removing an exact inactive project child. Whole-root Trash requires explicit rebuild-cost approval. |
| npm `_cacache` / `_npx` | `npm config get cache`, then append the exact child name | None; do not guess around npm's returned root | `_npx` may go to Trash after confirming no `npx` process. Keep `_cacache` by default; whole-cache removal requires explicit redownload approval. |
| uv cache | `uv cache dir` (honors `--cache-dir`, `UV_CACHE_DIR`, and uv config) | `$XDG_CACHE_HOME/uv` or `~/.cache/uv` only as a candidate | [uv cache retirement](#uv-cache-retirement) |
| Playwright browsers | The project's `PLAYWRIGHT_BROWSERS_PATH` / runner configuration | `~/Library/Caches/ms-playwright` only as a candidate | Stop Playwright/browser processes. Prefer project-supported browser removal; otherwise move the verified whole inactive cache to Trash, not internal browser files guessed by name. |
| iOS DeviceSupport | Xcode's active platform/device support view plus the exact on-disk directory | `~/Library/Developer/Xcode/iOS DeviceSupport` | Quit Xcode; move only an exact OS-version child no longer needed for connected-device debugging. |
| Hugging Face cache | Active service/project values for `HF_HOME`, `HF_HUB_CACHE`, or `XDG_CACHE_HOME` | `~/.cache/huggingface` only as a candidate | Prefer the installed Hugging Face cache-management command after verifying its current help. Without a verified supported control, keep internal cache subsets; whole inactive cache Trash is a separate user decision. |
| ModelScope cache | Active service/project cache configuration | `~/.cache/modelscope` only as a candidate | Prefer the installed ModelScope cache-management command after verifying its current help. Without one, keep internal subsets; whole inactive cache Trash needs explicit redownload approval. |
| JetBrains caches | **Help → Diagnostic Tools → Special Files and Folders** or `idea.system.path` | `~/Library/Caches/JetBrains/<product><version>` | Quit the IDE; prefer its cache invalidation UI. An exact cache for an uninstalled/retired product version may go to Trash. Never target config/plugins/local history by assuming every JetBrains directory is cache. |
| Stopped Docker container | Projected identity, state and image from Step 2A of `references/docker_analysis.md` | None | Use Step 2C to account for the writable layer and mounted data, then bind the exact object to the applicable cleanup instruction. |

**Xcode CoreSimulator.** If `~/Library/Developer/CoreSimulator` appears large,
use `xcrun simctl list devices` to identify devices marked `Unavailable` because
their runtimes are no longer installed. Record one exact device UDID per Phase 2
candidate. The per-device form `xcrun simctl delete <EXACT_DEVICE_UDID>` must name
an approved UDID and may enter the action set only if the checker verifies the
command against that exact row. If coverage fails, report the candidate and keep
it outside the action set. Bulk `xcrun simctl delete unavailable` selects devices
at execution time. Reserve it for explicit user direction outside the checker's
literal-object action set, and immediately before execution verify that the
unavailable set still matches the approved UDIDs exactly.

#### uv cache retirement

Before classifying a uv target, distinguish its role from its directory name:

| Role | Check before retirement | Consequence |
|---|---|---|
| Downloaded/built package archives | Resolve the configured cache and exact package names; check current references and restoration inputs | A later install may download or build again; shared extents/hard links can limit physical release |
| Cache-managed execution environments | Inspect the actual launcher, environment configuration and active consumers | A running or later invocation may depend on the cached environment; preserve active or unresolved references |
| Service-private uv cache | Resolve the owning service's non-default `UV_CACHE_DIR`, plist/installer and active `.lock` holder | This is service runtime state, not global-cache garbage; retire it only through that service's lifecycle |
| Per-invocation uv temporary cache | Resolve the exact `uv run --no-cache` process and its `DARWIN_USER_TEMP_DIR/.tmp*` child | Normal exit removes it; `SIGKILL`, panic or power loss can leave an owned stale directory. Remove only the exact directory after proving its owner is gone and obtaining the required cleanup authorization |
| Project/service persistent virtual environment | Resolve its Python, base interpreter, lockfile and owning installer | This is a runtime, even when reproducible; retire it through its project/service lifecycle, not a cache cleanup |

Treat internal bucket names and suffixes as installed-version details. Do not
infer abandonment from a name, age, bucket version or cache-to-project count.
Keep missing reference evidence `unknown`; a cache's total allocation is not a
garbage estimate. Never manually delete an internal cache subset.

Do not broad-delete `DARWIN_USER_TEMP_DIR` or every `.tmp*` directory to clean
uv leftovers. Many tools create same-shaped directories, and a live uv process
can still hold one. Resolve the exact directory from the target process's open
file descriptors, prove that process is gone, and keep the removal bounded to
that path. A service-private `UV_CACHE_DIR` is expected to persist across
restarts and may stay small and stable; that is not evidence of abandonment.

For an approved finite package list, check `uv --version`, `uv cache clean --help`
and relevant known issues for that installed release before selecting the command.
When its help accepts `[PACKAGE]...`, clean the approved names in one official
invocation, for example `uv cache clean <package-a> <package-b>`; otherwise retain
the supported single-package form. Keep whole-cache cleanup separately authorized.

If another uv command holds the cache lock, identify its owner and active work
read-only. A transient busy observation is not a cleanup failure: allow one
bounded official wait using `UV_LOCK_TIMEOUT=<seconds> uv cache clean <package-a> <package-b>`,
with the duration chosen for this task and confirmed against current
uv documentation. Do not use `--force`, stop another job, or repeatedly restart the
same attempt. On timeout, report the holder and remaining approved targets; resume
only after a changed condition, such as the holder completing its work. Recheck
the target and protected consumers before resuming.

After success, verify the approved package postcondition, preserved environments
and a real affected consumer through the existing Phase 4 checks. Do not infer
physical release from the command's estimate or include non-target objects in the
claimed cleanup. The executing agent owns this classification and lock decision;
the plan checker does not prove environment liveness or approval of each package
argument. Compare every supplied name with the approved list before execution.

Use the current [uv cache documentation](https://docs.astral.sh/uv/concepts/cache/)
for bucket versioning, supported cleanup, cache locks and `UV_LOCK_TIMEOUT`.

**Recorded calibration windows (2026-10-21, same disk):** a 123 G uv cache path account accompanied ~38 GiB of reported net `df` recovery; a 108 G clonefile snapshot accompanied little reported net recovery. Preserve those observations without treating either mixed window as the batch's exclusive physical release or proof that its target was wrong. A hard-link probe returned no matches and sampled archive-v0 files had nlink=1; that does not rule out clone sharing or establish the full tree's current allocation. Measure selected targets and references before retirement, then report their removal separately from same-volume net change and unknown concurrent activity, as in SKILL.md safety rule 11 and `growth_attribution.md`. If the installed version documents `--preview-features cache-physical-space`, it changes cleanup accounting; `uv cache clean` remains a mutating operation under the exact retirement authorization. Treat its estimate as another scoped diagnostic, not exclusive release established by `df`.

**Growth semantics (measured 2026-10-21, three-way checked against docs + installed help + source comments).** uv has no cache size limit and no stable auto-prune: issue #5731 (cache size limit) was still open/needs-design as of 2026-10-12 and the auto-prune PR (#20116) had not landed in the installed 0.12.17 stable — so retention exists only via an externally scheduled `uv cache clean`. Growth engine measured on this machine: 41.3 GiB (post 09-19 prune) → 123 GiB (10-21), ~2.6 GB/day; composition ≈ environments-v2 (1,966 ephemeral environments, 48-58 new/day ≈ 1.3 GB/day, mostly agent-session `uv run --script`) + archive-v0 ≈ 1.2 GB/day; 22 LaunchAgents invoke uv ~2,800 times/day. Without a scheduled clean this is a monthly +78 G-class refill loop — the 09-19 prune → 10-21 full disk was one complete measured cycle. Scheduled-clean wrapper design: weekly, no `--force`; rely on uv's own lock wait plus bounded retries (5 x 120 s) to absorb the ~2,800/day short-task jitter; precheck network (one small online resolve) before cleaning and abort the run if it fails — a full clean followed by an offline rebuild window silently breaks dependent jobs; total retry failure needs a notification exit, not a log line (one missed week ≈ +18 G on a 99%-full disk); stagger the window against other heavy-IO jobs. Post-clean, the only truly hurt consumer class is `--offline` jobs with non-empty dependencies (e.g. a 45-second scheduled sync) whose failure mode is a silent stall writing only a local last-failure JSON; warm the cache through the real chain (run the actual launcher once so the forked inner script rebuilds its own PEP-723 environment), never through guessed `--with` keys — cache keys drift silently across release switches.

**Lock semantics (source-verified 2026-10-21).** While the cache is active, any running uv command holds a read (shared) lock that prevents cache cleaning; `clean`/`prune` need the exclusive lock (`<cache>/.lock`). `UV_LOCK_TIMEOUT` defaults to 300 s (configurable since 0.9.4); a timeout is a retryable failure exit, not corruption — do not read it as damage and do not "fix" it with `--force`, which skips the in-use check and can turn the ~2,800 daily short jobs into real failures inside a millions-of-files delete window. A full clean of a 123 G / millions-of-files cache is slow (issue #9790 has a '270 GB took hours' sample — duration unmeasured here, treat as unknown); high-frequency jobs that hit the window will fail transiently on their own 300 s wait and self-heal after the clean, except `--offline` consumers (see the growth-semantics entry).

#### `uv cache prune` is not sanctioned here — a hard exclusion (verified 2026-09-19)

`uv cache prune` may never appear in a plan's action set:

- **"Unreachable" is cache-graph reachability, not venv liveness.** `uv cache prune` does not track which environments use which objects (astral-sh/uv#10153, maintainer), so "the cache holds 586 environments but only 28 project venvs exist" is not evidence that the rest are dead.
- **Pre-0.12.x builds follow symlinks out of the cache during prune** (astral-sh/uv#19542; fixed in 0.12.x by PR #19543). Measured on a machine running uv 0.11.21: `environments-v2` held 1918 symlinks, 1775 of them pointing at managed Python install trees under `~/.local/share/uv/python/`, and prune's removal is directory-level — it can delete the interpreter trees of live venvs.

In a recorded 2026-09-19 run, upgrading 0.11.21 → 0.12.17 and pruning changed cache readings from 92.2 to 41.3 GiB, with sampled venvs still importing and the managed Python tree intact. A user who explicitly directs that command may run it in Phase 3 — but a version fix addresses only the symlink bug, not the reachability semantics, so this stays a directed action, never a skill proposal. Do not cite that historical cache-size change as a reason to propose it: size is not evidence, and the Phase 2 entry gate's lead rule would otherwise structurally reward exactly that. For the supported alternative, follow [uv cache retirement](#uv-cache-retirement).

This entry is the worked example for safety rule 5's known-issue check. What made it decisive was searching the command's defect history **before** running it — the session that found #19542 this way was one search away from pruning a machine whose 1775 cache symlinks pointed at the interpreter trees of live venvs, and it had no independent way to notice the damage afterward. Note the shape of both defects: neither is visible from the tool's own help text or from the size of the cache, and both are specific to a *version* of the command, which is why the check must name the installed version rather than the command. Apply the same check to every supported control in this table before it enters a plan — including the ones already recommended here.

For an ordinary resolved `<exact-cache-path>`, use path-accounted blocks and an
in-use check. APFS code-sign clones use their dedicated analyzer/reference
instead because shared extents and multi-child activity need separate handling:

```bash
/usr/bin/du -sk "<exact-cache-path>"
/usr/sbin/lsof +D "<exact-cache-path>"
```

Canonicalize the target path before interpreting `lsof`. Reserve `lsof +D` for
narrow leaf directories; for high-inode volume roots, follow the mountpoint
fallback in [whole-volume diagnosis](whole-volume-diagnosis.md#choose-one-broad-discovery-pass). Any output record
naming the target or one of its descendants proves it is in use. Exit 1 with
empty stdout/stderr is the no-open-files result. The bundled `lsof` 4.91
observed during validation also returned 1 while printing valid `+D` matches,
so treat exit 0 or 1 with empty stderr as a completed scan. A timeout, stderr,
or an exit outside 0/1 leaves
unmatched paths unknown; do not convert an incomplete scan into “not in use.”
Combine this with the live owning-process check—an empty process-name search
alone does not prove a path is inactive.

The plan must name the exact supported command or exact Finder Trash target, rebuild/redownload impact, and a postcondition. After action, re-resolve the configured path, re-run `du -sk`, and read target-volume `df -k/-h`. Trash is a recovery step, not physical reclamation; do not claim freed bytes until the separately approved removal from Trash is reflected in `df`.

Source notes (accessed 2026-08-24):

- uv cache resolution and supported `uv cache dir` / `uv cache clean [package]`: <https://docs.astral.sh/uv/concepts/cache/> and <https://docs.astral.sh/uv/reference/storage/>
- Playwright browser binaries, macOS cache default, and `PLAYWRIGHT_BROWSERS_PATH`: <https://playwright.dev/docs/browsers#managing-browser-binaries>
- Hugging Face cache environment variables: <https://huggingface.co/docs/huggingface_hub/en/package_reference/environment_variables>
- JetBrains live-path authority, `idea.system.path`, and macOS cache layout: <https://www.jetbrains.com/help/idea/directories-used-by-the-ide-to-store-settings-caches-plugins-and-logs.html>

### Narrow npm `_npx` candidate

`_npx` stores temporary packages fetched for `npx` executions. It is narrower than npm's content-addressed `_cacache`; deleting it means future `npx` commands may download those packages again.

Resolve the current npm cache root first:

```bash
npm config get cache
```

Then measure the exact returned `<npm-cache-root>/_npx` path. If no `npx` process is using it and the user approves the redownload cost, move that exact directory to Trash using the main skill's Finder command. Permanent deletion through the legacy helper requires separate irreversible approval. Never replace this narrow target with the whole npm cache.

### Docker

For images, containers, volumes and build cache, use
[Docker analysis and object verification](docker_analysis.md).

### node_modules

**What it is**: Installed npm packages for Node.js projects

**Safety**: 🟡 **Rebuildable**

**Impact**: Restore with the project's package manager and retained lockfile. Verify registry/private-package availability and any patch inputs rather than assuming `npm install` reproduces every project.

**Finding large node_modules inside an exact approved project root**:
```bash
find "<approved-project-root>" -name "node_modules" -type d -prune -print 2>/dev/null | while read dir; do
  du -sh "$dir"
done | sort -hr
```

**Cleanup**: verify inactivity, retained source/lockfile and reinstall inputs. With an existing instruction covering safe permanent cleanup, remove the exact disposable directory without making a dependency backup or asking again. Otherwise use the main skill's approval/Trash path. Actual hand edits or unavailable dependencies require preservation; do not invent them as a reason to copy every dependency tree.

Classify mixed project directories by their actual contents. A private `tools/node`
prefix can be an installed global CLI toolchain, even inside an old test directory;
a process exiting does not retire that installation. Preserve source edits, model
data and installed tools, and select only the verified dependency or build roots.
The executing agent establishes those roles from installation metadata and live
consumers; the directory name and the deletion helper do not establish them.

**pnpm imports require current allocation evidence.** A retained store can keep
hard-linked or cloned content allocated after a dependency tree is removed.
Inspect the exact candidate's device/inode, link names and native sharing; import
modes and independently generated files can differ within one tree. A hard-link
sample does not prove the whole directory has zero reclaim, and `nlink=1` does
not rule out APFS clones. Use the main Skill's mechanism table and growth
attribution procedure; report target allocation separately from mixed `df` change.
Reclaiming the store itself remains a separate USER-DECISION (it is not a row in
the preserve-by-default table, so the Phase 2 cross-check does not apply; ask,
don't propose). The 2026-10-07 sample of 200 hard-linked files in four dependency
trees established that sample's links, not a whole-tree physical-release total.

### Cargo and manual CI outputs

For a Cargo or ad-hoc CI output, identify the creating command, retained source/lockfile,
task owner, completed child processes and requested finished artifacts before selecting files.
Read the producing project's lifecycle entry; use its existing ownership/budget/finish mechanism
when authorized. An unregistered old directory cannot be adopted merely by naming it as output.

- **Cargo:** `target/.../deps` may contain a finished test executable from `cargo test --no-run`
  or `cargo build --tests`. Preserve those requested executable products. For an owned run,
  compiler-artifact JSON can identify generated files, but interpret its `executable` field with
  the actual command: a runner used by a completed ordinary test and a requested build-only
  executable have different retention roles. Unknown files remain outside the selection.
- **Manual CI:** `.test-assets`, `node_modules` and `dist` are names, not provenance. A check can
  write a unique analysis result inside any of them. For automatic dependency retirement, snapshot
  the successful locked installation before running the user command; remove only registered files
  whose content, size and permissions still match that baseline. Preserve later edits, additions,
  partial failed preparations and requested finished output. Do not register the whole tree after
  the command and thereby relabel its unknown results as disposable.
- **Finish:** after success, failure or a catchable interruption, preserve the original command
  outcome and archive/verify the required evidence before retirement. If evidence verification or
  active-reader checks fail, retain inputs and use the producer's recovery-only finish operation;
  do not rerun the build or reset the task's cumulative budget to make cleanup succeed. Runtime
  logs and result records do not require keeping every round's heavy dependency/source copies.

These are selection rules, not deletion authorization. Keep source, user records and unrelated
processes protected; a process ending or a successful test alone does not authorize removal.

### Retired packaged test Apps and build caches

Verify that an exact bundle/cache is a generated test artifact rather than an installed or currently selected application. Check current processes, open files and live launch/configuration references; retain source, build inputs and diagnostic records outside the deletion target. Confirm retirement independently of inactivity: an offline installer or required historical reproduction may still matter.

Under an existing safe-cleanup instruction, delete a verified disposable build cache or retired test bundle without first cloning or archiving it. An explicit instruction to discard the old binary does not require proving that the identical signed binary can be rebuilt. Embedded unique data, an active/reference-dependent runtime or a still-required offline artifact stays protected until resolved. Report physical release from `df`, not the bundle's nominal size.

### Python Virtual Environments

**What it is**: Isolated Python environments

**Location**: `venv/`, `.venv/`, `env/` in project directories

**Safety**: 🟡 **Rebuildable; confirm the environment can be recreated**

**Impact**: Need to recreate virtualenv and reinstall packages

**Finding venvs inside an exact approved project root**:
```bash
find "<approved-project-root>" -type d \( -name "venv" -o -name ".venv" \) 2>/dev/null
```

### Optional duplicate files

Duplicate detection reads file metadata and contents and can be expensive. Run it only when the user explicitly approves each search root. Never default to the whole home directory, Downloads, Documents, or the data volume.

If `fdupes` is already installed:

```bash
fdupes -r "<approved-path>" [<approved-path> ...]
```

This is discovery only. Do not use `fdupes -d`, `--delete`, or any automatic-selection option. Present each duplicate set with paths and sizes; the user decides whether the files are semantically interchangeable. If `fdupes` is missing, report that fact—do not install it inside a read-only phase.

### Git Repositories (.git directories)

**What it is**: Git version control data

**Safety**: 🟡 **Depends on use case**

**When it may be expendable**:
- The project is archived
- Every commit and branch is proven present in a reachable remote or verified bundle
- The user explicitly wants a plain source folder without local history

**When to KEEP**:
- Active development
- No remote backup exists
- You might need the history

Prefer archiving or removing the whole obsolete project through a separate, explicitly approved plan. Do not recommend deleting only `.git`: it silently converts a repository into an unversioned folder and destroys local-only history, reflogs, branches, and recovery data.

### Git LFS object caches (`.git/lfs/objects`)

Use `git lfs env` to locate the effective object store and reference stores. Resolve symlinks and check the actual volume before measuring or acting. Cache objects with verified full copies at the configured endpoint are re-downloadable.

When a media repository is a top disk consumer, measure working-tree payloads separately from the LFS cache. A pathname can hold either a small pointer or the full file. Locate the custom transfer client's actual payload temporary directory as well as Git LFS `TempDir`, and check which setup or sync entry can write each location. Measure those paths on their physical volumes and avoid double-counting shared caches. Use growth evidence before naming the process that filled the disk.

After moving media off the internal volume or changing its download default, exercise the ordinary setup or sync and a checkout with a known cached object. Read the resulting internal file to confirm it stays a pointer. Separately retrieve one authorized file from the intended external entry, verify its path, size and SHA-256, and confirm where the adapter staged the bytes. A cache-only restore proves recovery from that cache. To prove remote retrieval, use the repository owner's isolated empty-cache test. Tell the user what still works with the drive disconnected and where to open the media.

**Ordinary cache pruning.**

1. For a named set, verify the expected OID and size at the configured endpoint through the repository's own transfer helper. During an authorized upload, a successful `git lfs push --all origin` with no bytes transferred provides push-side evidence for its ref scope. Under a standalone transfer agent, `git lfs prune --verify-remote` can report success for objects absent from the endpoint (reproduced with Git LFS 3.7.1). Treat its result as unverified in that configuration.
2. Remote absence alone leaves the object's origin and recovery status unknown. Check current and local-only Git history, including other worktrees, stashes and reflogs. `git lfs prune` retains current checkouts, recent commits, stashes and unpushed branches, and ignores reflog-only objects. Preserve any sole copy unless its loss is explicitly authorized.
3. Measure the resolved cache with `du -x -k -s` and the HEAD-referenced payload with `git lfs ls-files --size HEAD`. Report the identified payload and the time-stamped `df` change on the affected volume separately.

**Suspected truncated cache objects.** Git LFS 3.7.1 can persist the bytes received by its `clean` filter after an early end of input. The cache object's SHA-256 can match its name even when the source file is incomplete. A video box extending past end of file or a ZIP missing its central directory identifies a candidate for verification.

1. Pin the exact paths, OIDs and sizes. Check for pointers to those OIDs in the repository's stored blobs, including locally available unreachable objects, and relevant worktrees or other repositories sharing the store. Use ref/blob reads and direct file inspection to avoid triggering worktree filters. Preserve any referenced, unverified or in-use object.
2. Find the complete retained original. Verify its size and SHA-256 against its source record and require it to be longer than the candidate. Hash the candidate and the first candidate-sized bytes of the original. Require both candidate hashes to match the exact fragment OID before classifying it as a recoverable prefix. A matching header, missing upload receipt or malformed media container is insufficient.
3. Before authorized removal, record each cache location, fragment OID and byte length, and the verified original location, OID and size. Restore a representative sample from its original into a scratch path and independently check the reconstructed byte count and SHA-256. Remove only the listed objects after rechecking their identities and that their recovery inputs and reference status are still valid. Verify their absence, the continued availability of the originals, and actual same-volume free space. Use the reconstruction record to restore a fragment to a new path if needed.

## Large Files

### Downloads Folder

**What it is**: Files downloaded from internet

**Safety**: 🟡 **User judgment required**

**Common cleanable items**:
- Old installers (.dmg, .pkg)
- Zip archives already extracted
- Temporary downloads
- Duplicate files

**Check before deleting**: Might contain important downloads

**Scanning and deleting are separate authorizations.** A metadata-level inventory and classification (names, sizes, ages — never content reads) may be standing-authorized by the user; deleting any batch still requires the user to name that exact batch. A classification table is the deliverable, not a deletion list.

### Disk Images (.dmg, .iso)

**What it is**: Mountable disk images, often installers

**Safety**: 🟡 **User decision; the image may still be needed for offline reinstall or recovery**

**Typical location**: ~/Downloads

**Cleanup**: After the user confirms the installer is no longer needed, move the exact file to Trash

### Archives (.zip, .tar.gz)

**What it is**: Compressed archives

**Safety**: 🟡 **Check if extracted**

**Before deleting**: Verify contents are extracted elsewhere

### Old iOS Backups

**Location**: `~/Library/Application Support/MobileSync/Backup/`

**What it is**: iTunes/Finder iPhone/iPad backups

**Safety**: 🟡 **Caution - backup data**

**Check**:
```bash
ls -lh ~/Library/Application\ Support/MobileSync/Backup/
```

**Cleanup**: Delete old backups via Finder preferences, not manually

### Old Time Machine Local Snapshots

**What it is**: Local Time Machine backups

**Safety**: 🟡 **System-managed; normally leave it to macOS**

**macOS automatically deletes** these when disk space is low

**Check**:
```bash
tmutil listlocalsnapshots /
```

**Manual cleanup** (rarely needed):
```bash
tmutil deletelocalsnapshots <snapshot_date>
```

## What to NEVER Delete

### User Data Directories

- `~/Documents`
- `~/Desktop`
- `~/Pictures`
- `~/Movies`
- `~/Music`

### Agent Session History (user's absolute ruling, 2026-09-19)

- `~/workspace/claude-dotfiles/projects/` — local Claude/Codex session
  transcripts and per-project session data. The user ruled this **absolutely
  off-limits** after it appeared once in a "large items" candidate list. It can
  be many tens of GB (one project directory held 15 GB) and it looks like
  reclaimable session cruft by every size heuristic — it is not. Never propose,
  never include in a candidate list, never "helpfully" clean it. If the user
  ever wants it trimmed, that is their instruction with their scope, not a
  cleanup proposal.
- `~/.codex/sessions/` — Codex session transcripts. The user extended the same
  absolute off-limits ruling to all agent chat history on 2026-10-23
  (standing): never propose deleting, archiving, or migrating it as a cleanup
  move.

### Application Chat Data (user's absolute ruling, 2026-10-23)

- `~/Library/Containers/com.tencent.xinWeChat` — WeChat's sandboxed container,
  including anything reachable through the app's own storage manager. Ruled
  absolutely off-limits (standing). It shows up large in every container
  inventory; it is never a candidate.

### System Files

- `/System`
- `/Library/Apple` (unless you know what you're doing)
- `/private/etc`

### Security & Credentials

- `~/.ssh` (SSH keys)
- `~/Library/Keychains` (passwords, certificates)
- Any files containing credentials

### Active Databases

- `*.db`, `*.sqlite`, `*.sqlite3` files for running applications
- Docker volumes in active use

For SQLite databases growing with historical revisions, never assume a row is
disposable because one column no longer references it. Verify incoming and
outgoing foreign references and substantiate any claims about shared-file safety
or erasure. Prefer lossless compression or compaction that preserves revision
history over destructive pruning. Use either method only on an authorized offline
copy or through an application-supported maintenance workflow. Never rewrite a
live database file in place.

Apply the main skill's [safety and authorization contract](../SKILL.md#safety-and-authorization-contract) together with the target-specific semantics in this reference.

## Recovery Options

### Trash vs. Permanent Deletion

**Use Trash when possible**:
```bash
# Move exact target to Trash (recoverable)
/usr/bin/osascript \
  -e 'on run argv' \
  -e 'tell application "Finder" to delete (POSIX file (item 1 of argv))' \
  -e 'end run' -- "/exact/approved/path"
```

**Legacy permanent deletion for an exact non-user-data target after separate irreversible confirmation**:
```bash
uv run scripts/safe_delete.py "/exact/approved/path"
```

### Time Machine

If you deleted something important:

1. Open Time Machine
2. Navigate to parent directory
3. Select date before deletion
4. Restore

### File Recovery Tools

If no Time Machine backup:
- Disk Drill (commercial)
- PhotoRec (free, for photos)
- TestDisk (free, for files)

**Note**: Success rate depends on how recently deleted and disk usage since deletion.
