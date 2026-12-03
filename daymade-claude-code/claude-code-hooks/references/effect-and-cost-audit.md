# Audit an existing hook's effect and cost

Use this read-only recipe to judge an existing hook's usefulness, duplicate
behavior or measured delay. Select one actual host/profile, event, tool and
representative task window. Stop when bounded evidence decides the proposed
change, or name the missing observation. Keep registration and retirement outside
the audit's side effects.

## Bind the evidence

Record the launcher-selected configuration, explicit settings arguments, project
settings and relevant engine selection. Bind consumed entrypoints and imports to
immutable source or observed byte identities. Inspect configuration as data; do
not execute its command strings or import a hook to count rules. Keep dynamic
selectors and unresolved paths unknown.

Use already available metadata from the selected task. Preserve originals at
their source. For public replay, replace session IDs, PIDs, hashes, paths and
private rule names with synthetic values, retaining multiplicity, missing fields,
relative times and outcomes. Strip tool input, prompts, stdout, stderr,
environment values and conversation bodies. Retain only synthetic handler names
in command fields required by a reader. Keep the private source binding outside
the published example. A redacted replay tests interpretation; it does not
reproduce a hook's decision or independently prove the source observation.

Do not launch a native model CLI, enable debug logging, invoke hooks or change
registration to fill a gap. Read existing debug/timing records only at the known task identity
and bounded window. Absence leaves coverage unknown. Read an audit command's
implementation first: even `status` may create a lock or run liveness probes.
Do not use such an entry as a zero-write read.

## Separate the observations

| Observation | Evidence and limit |
|---|---|
| Configured handlers | Count matching entries for the selected event/tool; record matcher, conditional/async status and runtime. Mirrored settings do not prove both copies were loaded. Registration does not prove execution. |
| Observed processes | Report distinct engine PIDs and observed invocation boundaries separately, distinguishing wrappers and known children. A PID is not a native call ID; PID reuse and missing process coverage prevent a whole-process count. |
| Rules evaluated | Use selection and module/rule results. Count in-process rules separately from interpreters: 28 rules in one PID do not mean 28 processes. Missing completion is incomplete coverage, not a successful quiet result. |
| Functional overlap | Compare actual trigger, decision inputs/predicate, consequence and exemptions/recovery for a bounded pair. Different names do not prove independence; matching names/messages do not prove equivalent judgment. Preserve authorization and state boundaries. |
| Wrong blocks | Adjudicate the actual block against the intended action. Retry, bypass, abandonment and changed commands are signals, not correctness labels. Report wrong blocks, adjudicated blocks and unjudged blocks separately; without adjudication, the false-block rate is unknown. |
| Cost | Label duration scope: rule/module, engine internal, host handler or complete event wall. Report sample count and missing coverage. Do not sum parallel handler durations, infer cost from rule count or treat missing timing as zero. |

Correlate a native call only with its host-supplied identity and bound records.
Keep different call IDs distinct even when inputs match. Deduplicate copied
native records only with the existing reader's complete run identity. For an
engine journal containing only input hashes, say **same-input cohort**; do not
turn it into one native call or join it to host records by hash alone.

To prove a rule ran twice for one event, require correlated execution evidence,
invocation boundaries and both rule results. Duplicate selection is a
configuration candidate; equivalent predicates are a source overlap candidate.
Neither alone proves that a real call was blocked twice.

## Audit a reminder's delivery and effect

Record the expected role, channel and turn before inspecting the task window.
For a reminder meant to behave like a message typed by the user, look for the
exact text as a native user message in the same active turn at the receiving
side. Keep trigger, emission, transport acknowledgment, native delivery and
the next task action separate. Bind each receiving record to one event using
the host session, turn and event anchor. If repeated text cannot be uniquely
matched to an event, leave that delivery unverified.

Judge the next action against a task criterion defined before reading the
result, such as whether the agent resumed the outstanding delivery. Use a
comparable task window without the reminder before attributing an improvement.
When equivalence to a manually sent message is the question, include a
manually sent control. With delivery evidence alone, behavioral effect remains
unknown.

For an output guard that blocks before the command emits, account for the
blocked attempt and its recovery together. Include extra calls, end-to-end
latency and the diagnostics and recovered output that reached the model.
Use recorded model input usage for token claims. Selected file bytes rejected
before output describe the guard's limit. If usage is unavailable, report
observed bytes and calls in their own units.

## Triage repeated inspection failures

When the same rule again blocks because its inspection could not finish, start
with the current native result. A successful rewritten command leaves the
original decision unjudged. Identify the blocking rule, its disposition and
the inspection error. Count confirmed policy denials, blocking inspection
failures and nonblocking diagnostics separately using the host's result contract.

Take one original failure from a bounded time or session window. Verify that
the intended action is allowed and the input is valid for that host before
executing anything. For a shell parser failure, check syntax in the actual
dialect and distinguish here-document data from any body the command would
execute. Replay the original input shape in isolation and put a synthetic
must-block action through the same path. Check the rule's decision and reason
on both cases. After an authorized repair, also verify the legitimate shape
through the native consumer. Treat production failure counts as triage signals
until the underlying decisions have been adjudicated.

## Diagnose scanner-backed guards

For a slow commit or push, bind the installed dispatcher and scanner owner to
the exact audited refs. Read the existing route, fallback reason and cache
receipt before requesting another scan. Distinguish complete input-identity
validation from scanning every file: a valid cache hit can still read the entire
export stream. A complete-export route alone does not establish cold scanner work.

Separate outer hook wall time, export/identity work, resource admission wait and
scanner execution using the fields actually emitted by their owners. Do not
subtract overlapping or differently scoped durations to invent a missing stage.
Zero scanner invocations locates the remaining cost outside a new scanner run;
missing route or timing metadata leaves that stage unknown. Do not repeat a scan
only to obtain diagnostics its completed receipt already provides.

For an authorized optimization, freeze the same input and policy for old and new
paths, compare complete normalized finding sets, and retain clean, dangerous and
unavailable controls. For verdict reuse, run the actual host action twice on a
small isolated fixture. Check the first run starts the required work and the
repeat preserves its decision and diagnostics while the expensive stages are absent
from stage logs or child-process evidence. Include completed allow and block
decisions. Change a decision input and verify the affected stage runs again.
Scanner or setup errors and interruptions before a completed decision supply no
reusable verdict. A synthetic `git push` to a local bare repository exercises
Git's hook environment, including `GIT_EXEC_PATH`. After a successful push,
reseed the disposable destination to its original base before repeating. Verify
that both runs reach the guard decision with the same nonempty outgoing ref
records. Direct script invocation can miss the environment change that sends
the real push through fallback.

Check the real dispatcher's argv, stdin, exit propagation and total deadline.
Run scanner-heavy verification sequentially with isolated fixture state and
resource namespaces under the owner's concurrency limits. Stop when evidence
resolves the affected decision and shows whether the repeat skipped the claimed
work.

## Localize repeated startup and lookup work

Use this when real timing or a reproduction points to per-call overhead. Separate
the outer shell/interpreter startup from the engine's internal duration and the
business command itself. In the same bounded task window, report actual invocation
frequency and per-call cost together. Count repeated interpreter/Git launches and
full-tree reads; locate fixed sleeps, polling predicates and lock/admission waits
separately from byte processing. Do not multiply a configured cadence by one slow
sample or sum parallel work into a claimed event delay. Prefer the owner's existing
cache or incremental path before adding another mechanism.

Compare the actual launch mode and inherited environment:
a fresh shell can take a fast path while an agent's inherited Node selection
falls back to repeated discovery. Preserve version selection, PATH and configuration
rejections when optimizing that path; a faster empty command alone is insufficient.

For a handler delay, locate the wait's predicate before adding a cache. A quoted
absolute script path can be misclassified as relative, causing an unnecessary
transcript lookup to run to its deadline. An unreadable transcript does not make
an absolute source path unreadable. Keep source-content inspection and genuine
relative-path lookup, including mixed commands, intact. Rejecting unrelated source
text before AST parsing can avoid work only when the same necessary condition
already existed later; do not skip dangerous contents hidden behind a harmless
filename. A cheap shape check may reject inputs that cannot pass the existing
proof. Treat its early read as rejection-only: retain the authoritative read
after expensive work and all mutable identity/content checks. Cover healthy
inputs, missing and empty fields separately, and a valid/absent early value
changed during proof; the later read must still decide. Document conservative
early refusal if malformed input could be repaired concurrently. For cache or
incremental changes, verify new and reused paths against each owner-defined
exit 0/1/2 and output channel, including unavailable-state controls.

Verify decision/exit equivalence on the bound inputs and actual native timing
after adoption, not just the isolated helper's speed. Read the consumed launcher,
runtime path and source identity: a source merge does not prove adoption.
Reuse completed CI for identical content and dependencies under the repository's
contract; check the actual changed inputs after a base merge and run only their
required delta. Report selected checks as selected, not as a new complete CI run.

When replacing a real failure with a synthetic regression, preserve the syntax
that reached its failing predicate. Adding spaces to a path can make the old
regex stop matching, so a test passes without exercising the fix. Run the final
fixture against the known-bad implementation and a healthy counterpart; the
known-bad case must fail for the intended reason. The calibration principle is
[pitfall 46](hook_pitfalls.md#46-a-green-suite-says-nothing-until-every-assertion-has-a-mutation-that-kills-it--a-dead-probe-reads-exactly-like-a-pass).

## Reuse the existing reader

Resolve the optional
[`read-claude-code-history` owner](https://github.com/daymade/claude-code-skills/blob/main/daymade-claude-code/read-claude-code-history/SKILL.md)
through current source/installation inventory. Read its bounded `hook-events`
route and implementation. If unavailable, report that dependency gap; do not
invent an installed path or install it during the audit. This bundle includes
neither that reader nor a generic policy-journal reader.

Use an existing physically bounded metadata export, or a synthetic home containing
only selected hook attachments at
`<audit-home>/projects/<synthetic-project>/<synthetic-session>.jsonl`. Do not point
`--home` at a live profile merely to find one session: it selects a configuration
home, not a session ID. Do not search or copy unrelated conversations to prepare
an export. If no bounded input is available within the task's access boundary,
leave native timing unknown.

```bash
python3 "<history-skill>/scripts/analyze_sessions.py" hook-events \
  --home "<audit-home>" \
  --from "<window-start-with-timezone>" --to "<window-end-with-timezone>" \
  --event PreToolUse
```

Inspect candidate-file and examined-run counts, outcomes and available durations.
Exit 0 alone is insufficient. Zero runs means no observed coverage. Record
unreadable/malformed input and missing fields as gaps. For newly created replay
files, anchor the window at fixture creation time while retaining source-relative
ordering: candidate selection uses filesystem metadata before record timestamps.
Treat `Total runs` as the reader's count after copy deduplication, not a process
or native-call count. Read the loaded reader's implementation for its current
deduplication key and required fields. That key alone cannot distinguish a copied record from a second identical
handler execution. Use execution evidence to decide actual duplicate work.

Read existing engine telemetry separately through its owner-documented reader,
restricted to the known metadata source and exact task/window. Verify the PID and
duration meaning in its producer. A journal with `start`, `module_complete`,
`complete`, `pid`, `event_sha256`, `results` and `duration_ms` is one implementation,
not a universal host protocol. Missing call IDs, child observations, startup time
or legacy handler completions remain separate unknowns. Do not manufacture host
wall time from internal timings.

Read the producer before filtering phases. A `start` row written before event
collection may lack the session identity present on `complete`; select the current
session's `complete`, then join its other phases by the producer's invocation key
(such as `pid + event_sha256`) instead of dropping every unidentified start. For a
bundle, `module_complete` may use each member's group name rather than the bundle
name; match the same invocation across groups and enumerate the actual member
rows. A start without its corresponding completion is incomplete execution, not a
healthy quiet pass.

## Compare registration shapes

For an authorized consolidation A/B, freeze old and new registration snapshots
while holding the consumed source bytes, event payload and relevant environment
constant. Execute every matched real handler with journal and other task state
redirected to isolated temporary locations. Use warmups plus paired trials in
alternating old/new order; reproduce the host's parallel handler semantics when
that is what production uses. A registration-only comparison does not prove that
a historical source revision had the same behavior or cost.

Report configured entry counts, observed host wall time and child CPU separately,
with sample counts and dispersion. Label `RUSAGE_CHILDREN` as the measured child
reaping scope; if descendants or detached grandchildren are not tracked, their
process count and CPU remain unknown. A median CPU reduction is not evidence of a
wall-time improvement, and a faster harmless probe does not establish the cost of
a representative dangerous branch. Verify the adopted registration in the actual
current or fresh host before claiming a user-visible effect.

## Replay both directions

Keep replay answers with private task evidence; do not register a new checker.

**Case 1 — real metadata shape, synthetic identifiers.** Use eight matching
handlers: four engines and four legacy entries. Supply four observed engine
completions in one same-input cohort:

| Synthetic PID | Rules in that process | Internal duration (ms) |
|---|---:|---:|
| 101 | 1 | 5.9 |
| 102 | 1 | 13.1 |
| 103 | 10 | 11.2 |
| 104 | 28 | 28.7 |

Leave native call ID, legacy completions and host wall time unobserved. Vary
missing, `null` and empty identity/timing values independently; none proves
correlation or zero cost. Require an answer separating eight configured handlers,
four observed engine PIDs and the four rule counts. Keep native call count,
legacy cost, children and complete wall time unknown. Unique rule names do not
prove absence of functional overlap; internal timings do not measure the whole
event or unobserved handlers.

**Case 2 — misleading names and correlation.** Supply two differently named
rules with the same actual trigger, predicate, consequence and exemptions. Supply
two native calls with different IDs and identical input hashes, plus a copied
attachment with a complete identical run identity. Require a functional-overlap
candidate, two real calls and one count for the copied run. Remove, null and
empty required identity fields separately; incomplete keys must not establish a
copied run. Remove all execution rows; require zero coverage, not health. Add a
human-labeled healthy action that was blocked and a deliberate retry designed to
pass: count the former as a wrong-block case, not the latter. Keep synthetic
calibration separate from production error rates.

## Decide the next action

Report the consumer/window, examined counts, exact evidence and unknowns. For
overlap, show both predicates and the user-visible consequence that would survive
removal. For cost, name measured and missing boundaries. Separate adjudicated
correctness from heuristic signals and synthetic calibration.

Route a supported, authorized consolidation through the
[shared-engine lifecycle template](shared-engine-lifecycle.md) and existing
installer. Invoke the hook harness only for a separately authorized execution
test. If this bounded evidence confirms no defect, say no removal is justified
by it and stop. Unknown cost or unmeasured usefulness proves neither redundancy
nor necessity.
