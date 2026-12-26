---
name: macos-load-doctor
description: >-
  Diagnoses macOS system-level slowness, heat and fleet-wide timeouts: high load
  average, leaked per-session child processes (MCP servers, helpers), fork
  storms, busy loops. Use when the Mac feels slow or hot, fans spin up, or
  everything times out at once (电脑发烫/卡顿/负载高/全部超时). Not for single-app
  bugs, network slowness (use tunnel-doctor), launchd watchdog design (use
  macos-watchdog), or disk-full (use macos-cleaner).
---

# macOS Load Doctor

Find what is making the Mac slow or hot, attribute it to an owner, and act
within the shared-machine boundary. The skill's job is a correct, evidence-backed
attribution — not process cleanup.

## The one rule that orders everything else

**A fleet-wide symptom is an environment problem until proven otherwise.** When
independent apps, hooks or agents all start timing out or crawling at the same
time, check shared resource pressure before blaming each component. Check the
machine first; pursue an individual defect when its own evidence distinguishes
it from that shared pressure.

## Triage (READ-DO, in order)

### 1. Load first, always

```bash
sysctl -n vm.loadavg; uptime
```

Expected: three numbers, e.g. `{ 3.12 4.01 5.20 }`. Read against the core
count, not an absolute: single digits are calm on a modern Mac; tens are busy;
**hundreds signal severe scheduling or wait pressure and everything on
the machine can be affected** — hooks time out, keystrokes lag, pushes stall. A
load in the hundreds with no obvious culprit in the CPU column usually means
hundreds of small processes, not one big one.

Treat load as a triage signal, not a causal verdict or a count of busy CPU cores.
Overload can coexist with an individual hook's repeated work. Before deriving a
CPU rate or process-creation rate, use the
[measurement controls](references/incident-playbook.md#measurement-controls):
calibrate units, measure elapsed time and state the sampler's coverage.

### 2. Process census — run the bundled script

```bash
LOAD_DOCTOR_DIR='<absolute directory containing this SKILL.md>'
bash "$LOAD_DOCTOR_DIR/scripts/load_census.sh"
```

Resolve that directory from the loaded Skill entry; the caller's project directory
is not the Skill directory. The census readings answer different questions:

- **By parent (PPID aggregation)** — *who owns many children?* A large count
  identifies fan-out and resource overhead, not a proven leak. Compare births,
  exits and counts across a bounded window with the owner's active workload and
  intended lifecycle. A stable pool or helpers for active sessions can be valid;
  a leak claim needs evidence that children outlive the work they serve or that
  retained counts grow after equivalent work completes. Do not terminate sessions
  to manufacture that evidence; use existing lifecycle records or your own test.
- **By cumulative CPU time** — *who has been burning for hours?* Distinguish
  sustained work from a spike, then check expected work, progress and hot stacks
  before calling it a busy loop. A legitimate test or export can also stay busy.
- **By instantaneous %CPU** — *who is burning right now?* Catches the active
  storm that the cumulative view dilutes.

For retained agent/MCP children, read
[Stateful agent and MCP children](references/incident-playbook.md#stateful-agent-and-mcp-children)
before treating them as waste.

#### Bounded fallback when the full census times out

A full `ps`/`top` timeout leaves the census unknown; it does not show that no
process matches. Keep the timed-out result and choose one targeted route instead
of restarting full enumeration:

```bash
ps -o pid=,ppid=,lstart=,etime=,time=,%cpu=,rss=,vsz=,comm= -p <pid>[,<pid>...]
pgrep -x -l -- '<exact-process-name>'
# Only when the identifying token is in argv; run this as a standalone command:
pgrep -f -- '[s]ome-worker'
```

Start with a known PID or exact process name. For the argv form, replace
`some-worker` with a distinctive token and keep the character class so the
literal token does not appear in the invoking shell's own command line. Send
only the selected PIDs back through the same `ps -p` command; keep the candidate
set narrow and do not print full argv or environment values. Give each probe a
single bounded deadline; another timeout remains unknown.

`vsz` is virtual address space, not physical memory; interpret `rss` with
[Memory evidence](#memory-evidence). A new PID or later `lstart` records a new
process identity/start time, not by itself a respawn mechanism. Attribute revival
only with repeated exit/start identity and parent or launchd evidence. See the
[targeted-lookup procedure](references/incident-playbook.md#bounded-targeted-lookup-after-full-enumeration-times-out)
for its evidence limits.

### 3. Attribute the owner

Trace the parent chain of the suspect until it ends at something ownable:

```bash
ps -o pid,ppid,etime,command -p <pid>     # then repeat on its PPID
launchctl list | awk '$2 != "-" && $2 != "0"'   # jobs with abnormal last-exit codes
```

The `launchctl` filter also prints its header line, and many system daemons
sit at status `-9` (SIGKILL) permanently — that is routine noise, not a crash
loop. The respawn-loop signal is a job whose PID keeps *changing* between
runs, not any single status value.

Attribution determines which product/session owns it, whether it is
supposed to be long-lived (a daemon) or short-lived (a helper that forgot to
die), and who is allowed to stop it.

Continue past a generic interpreter or shared daemon to the actual business
operation: use the relevant command, working directory, parent chain and, when
needed, repository/ref or deployed version. Select only decision-bearing fields
and redact credentials; never dump the environment. Group a launcher and its
children as one task when the chain supports that grouping; distinguish separate
jobs that happen to use the same executable or shared parent.

For “what are these processes doing?”, lead with that work and its current
state, not a CPU ranking. Follow [Writing the report](references/incident-playbook.md#writing-the-report)
for the explanation format and short-lived-process evidence. Identify the work
separately from whether it is faulty or causes the reported lag; keep an unknown
task, owner, lifecycle or causal link explicit.

For recurring conflicts, retries, or timeouts in scheduled jobs, trace
[duplicate scheduled work](references/incident-playbook.md#duplicate-scheduled-work)
through the active producer routes and their receiving system.

If a slow round is still in progress, [capture its stage evidence](references/incident-playbook.md#capture-a-slow-round-while-it-is-active)
before it exits.

### 4. Classify the shape before proposing a fix

For an idle Node/Vite preview, follow
[development preview watchers](references/dev-server-watchers.md) before changing
the shared process. It covers effective watcher scope, safe reuse and page/HMR
preservation alongside CPU measurement.

| Shape | Signature | Typical cause |
|---|---|---|
| **Leak candidate** | retained child count grows after comparable work finishes, or helpers outlive their documented lifecycle | missing cleanup; confirm workload and lifecycle before calling it a leak |
| **Fan-out / pool** | many children correlate with active sessions or a stable configured pool | per-thread ownership can be expensive without being a leak |
| **Storm** | many processes with seconds-short etimes, high fork rate | unthrottled loop (test replay, batch scan, retry without backoff) |
| **Busy loop candidate** | sustained CPU with repeated hot work and no expected progress; verify with a bounded stack/progress probe | app polling without sleep |
| **Cascade** | load high but suspects scattered | a system service amplifying each new process (security scans, file-sync, Spotlight) |

The fix is different for each: a confirmed leak wants the spawner fixed or restarted, a
storm wants throttling at the loop, a busy loop wants the app relaunched or its
scan disabled, a cascade wants fewer new processes, not faster ones.

### 5. Act within the boundary

On a shared machine, **diagnosis is read-only; remediation has an owner**.

A verified PID identifies the target; it does not establish exclusive use.
In a Spotlight case, normal exit was followed immediately by launchd restart
for unfinished work or IPC despite disabled overrides. Treat that observation
as a failed durable stop, not permission to chase new PIDs or restart the login
session. A lost override's cause remains unknown unless its change is traced.

- Never terminate another session's, agent's or user's processes. A "service
  restart" whose side effect is killing the daemon's children is the same
  action in a nicer wrapper — it counts as terminating them.
- What you may do yourself: throttle your own loops, renice your own
  processes, stop your own background jobs.
- Terminating or restarting another session's, agent's, service's or user's
  process requires the **current user's explicit authorization**. Coordinate
  ownership with peers, but their agreement does not grant that authorization.
  Pause only the intervention that needs approval; continue the authorized
  read-only investigation that does not depend on it.
  Once the current user authorizes a specific termination, run the five-step
  authorized-kill sequence in `~/.claude/references/irreversible-gates.md`
  §终止进程 (parent-chain trace, visible-window check, side-effect list,
  SIGTERM first — never `-9` first — and post-kill readback including
  terminal mouse-mode reset via `~/scripts/pty-tui-reset/pty-tui-reset.sh`).
- For a named alert, reconstruct its recorded window, measurement units and
  trigger calculation before attributing the cause. Another process being
  hotter does not explain why this alert fired. Keep alert validity and the
  machine's actual workload as separate conclusions.
- For a diagnosis or remediation request, progress reports do not end the task.
  Do not send a closing answer with the cause unknown while an authorized probe
  can still distinguish the competing explanations. Diagnosis completes when a
  specific mechanism explains the requested symptom or alert and has evidence
  that discriminates those explanations; an approved repair continues through
  independent readback. A standalone snapshot-only request can end after that
  snapshot; a status question during active diagnosis gets a progress update
  while investigation continues. An explicit pause is honored. If an
  external condition blocks all remaining probes, name it and the missing
  evidence as unfinished, rather than claiming completion.
- Once the current user authorizes an intervention, execute and verify it;
  handing an already authorized action back as another report is not completion.
- After any remediation (yours or the owner's), **read back**: re-run
  `sysctl -n vm.loadavg` and the census, then exercise the user's original
  capability through its actual consumer. Disabling a service can relieve load
  while removing that capability: report mitigation until it works again.
  Before a configuration reload, establish whether its scope includes other
  threads/services. Compare target and non-target helpers before/after; an
  unchanged master PID does not prove that other helpers were unaffected.

For a slow or hot desktop where appearance changes are proposed, use the
[desktop workload comparison](references/incident-playbook.md#compare-the-affected-desktop-workload)
to test the reported symptom with the user's preferred appearance as the baseline.

## Memory evidence

For a memory complaint, measure pressure and activity alongside process counts:

```bash
sysctl vm.swapusage
vm_stat -c 4 2
ps -axo pid,ppid,rss,command
```

Read the page size printed by `vm_stat`; its first row is cumulative and later
rows show interval activity. Existing swap allocation does not establish current
thrashing: inspect swap-in/out activity over the sampled window and report that
window. RSS totals can count shared resident pages repeatedly and are not unique
physical memory. For a suspect, use `vmmap -summary <pid>` to distinguish its
reported physical footprint from RSS; retain separately reported GPU/IOKit
allocations instead of silently adding unlike counters. A large allocation or
compressed-memory snapshot alone does not identify retained objects or a leak.

[Apple's memory guide](https://support.apple.com/guide/activity-monitor/view-memory-usage-actmntr1004/mac)
defines memory pressure using free memory, swap rate, wired memory and cached
files. The executing agent interprets those signals and the observed workload;
the census does not mechanically classify a leak.

## Common leak patterns

Worked cases with real probe outputs live in
[references/incident-playbook.md](references/incident-playbook.md) — read it
when the census shows something you have not seen before, or when you need a
precedent for the report you are about to write.

- **Per-thread MCP spawners**: an agent runtime can retain separate proxy/helper
  sets for resident conversations. Check its documented startup/unload behavior
  and state ownership before calling retention a leak. GUI-flavored helpers can
  add window-service work; attribute that cost rather than assuming it.
- **Unthrottled batch loops**: a replay/fuzz/migration loop with no rate limit
  is indistinguishable from a fork bomb to the rest of the machine — same
  rate, same heat, same cascading security-scan load.
- **GUI busy-loop candidates**: a menu-bar or settings app can poll without
  sleep. Use cumulative time to locate it, then confirm repeated polling and
  missing expected progress before naming that mechanism.
- **Respawn loops**: a launchd job crashing and restarting every few seconds —
  `launchctl list` shows a non-zero last-exit code and a PID that keeps
  changing.
- **Cross-layer idle leaks**: leaked automated browser media tabs/spaces,
  unmultiplexed SSH `ProxyCommand` relays, and idle local container stacks —
  see [Case 5](references/incident-playbook.md#case-5--idle-background-leaks-across-browser-ssh-transport-and-container-layers).
- **CoreSpotlight & SpotlightKnowledge sawtooth burn**: `corespotlightd` and
  `spotlightknowledged.updater` can burn high cumulative CPU in periodic bursts
  even when `mdutil -a -s` shows `Indexing disabled.` — see
  [Case 6](references/incident-playbook.md#case-6--corespotlight-and-spotlightknowledge-sawtooth-burn-even-with-mdutil-off).

## Troubleshooting

- **One background round is taking much longer than usual**: follow
  [live stage attribution](references/incident-playbook.md#capture-a-slow-round-while-it-is-active)
  to separate time spent waiting, processing input and producing output.
- **Load is high but every reading looks normal**: the suspects are short-lived
  — two `ps -Ao pid=` snapshots a few seconds apart identify surviving new PIDs:
  count the PIDs that appear only in the second
  (`comm -13 <(sort old.txt) <(sort new.txt) | wc -l`, divided by the interval).
  This is a lower bound, not the fork rate: children born and exited between
  snapshots are invisible. A small difference does not rule out a storm. Follow
  the measurement controls above when this gap could change the diagnosis.
- **The obvious big-CPU process is innocent**: WindowServer, a terminal, or a
  screen-sharing client at high CPU is often *downstream* of the real cause
  (hundreds of GUI app copies each needing window service). Keep tracing.
- **Everything points at a system service**: investigate a possible cascade.
  Identify the work reaching it and distinguish normal upstream demand from a
  defect in the service before choosing an intervention.
