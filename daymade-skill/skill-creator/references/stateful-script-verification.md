# Stateful script verification

Use these recipes when a change touches persisted formats, partial state updates,
permission-sensitive checks, or output too large for a tool response. Select only the affected recipes. Run
against an isolated state directory with synthetic values; do not mutate live
accounts or journals to obtain test evidence. For reusable Skills storing local
domain/project context profiles outside the bundle, pair the recipes below with
[context inversion and persistent local state](context-inversion-and-state.md#5-verify-the-inversion-and-persistence-contract)
(empty-store exit-3 Ask-Once, stale local-pointer liveness alignment, partial
merge, and malformed/symlinked profile rejection). Stop when the changed contract is
decided by the checks below; the selected verification tier still governs review.

## Persisted-format compatibility

Before editing, name the supported reader versions, files and behaviors. Freeze
the old reader and writer from an immutable release/ref; a new parser with a
`legacy=True` flag is not an independent old reader.

| Writer | Reader | Required observation |
|---|---|---|
| Old | Old | Baseline fixture is valid and produces the expected result |
| Old | New | Historical records retain their identities and business meaning |
| New | New | Changed records produce the intended new behavior |
| New | Old | Still-supported behavior remains usable without crashes or silent reinterpretation |

Write through each version's actual writer into a temporary directory, then close
and reopen the files through the other version's actual reader. Assert counts,
record identities and decisions, not only successful parsing. Exercise the new
record type and an existing resolved record. Compare the old reader's result
before and after the new write.

When removing persisted derived fields or normalizing evidence, include malformed
lists in that same round trip. A filter that drops non-string members can turn
`[1]` into `[]`, or `["manual_gap", null]` into `["manual_gap"]`; a returned
validation error is insufficient if the writer saves the cleaned result and the
next reader interprets it as valid or complete. Validate evidence before cleaning
it, or preserve an explicit invalid/unknown diagnosis according to the owning
format. Missing, empty, null, scalar and mixed-list inputs need separate controls;
their meanings come from that format, not from this recipe. On rejection, verify
that the last valid record remains intact.

The runnable example is `tests/test_persisted_receipt_roundtrip.py`: it exercises
this Skill's actual `release_readiness.attest` writer and `verify` reader, with an
exact old implementation frozen under `tests/fixtures/persisted-receipt/`. Its
mixed-list control fails when the reader's deciding predicate is mutated to
filter malformed members. Run from the locked Skill project:

```bash
uv run --frozen python -m pytest tests/test_persisted_receipt_roundtrip.py -q
```

This proves the receipt-format control, not another Skill's media completeness.
Apply the recipe to that capability's actual writer and consumer to establish
its business decisions after persistence.

The last row covers the declared compatibility surface, not features the old
reader never supported. A new sidecar file may be ignored by the old reader;
verify that the shared journal still works. If old readers cannot safely consume
the changed format, publish the approved migration/version boundary rather than
claiming bidirectional compatibility. Keep frozen code as a test-only fixture
with exact ref/path provenance; it is not another runtime implementation.

This matrix follows the mixed-version rollout concern in the
[Protocol Buffers best practices](https://protobuf.dev/best-practices/dos-donts/).
Its binary-format guarantees do not establish compatibility for JSON/JSONL;
exercise the actual format and consumers used by the Skill.

## Establish recovery-test prerequisites

Before asserting a recovery, cache-miss or failure branch, name the state that
selects it and inspect that state independently of the tested verdict. For a
derived-proof recovery test, check whether a retained native proof can satisfy
the request first. Removing one report does not prove all reusable evidence is
absent. Use the owner's actual selection rules rather than the fixture's label.

Exercise a valid prerequisite, its absence and a malformed/empty value where the
owner treats those states differently. Keep cold and reused decision paths
separate. If an existing assertion fails, reproduce it on the immutable old
implementation and check the fixture premise before attributing it to the edit.
Correct a disproved fixture premise and rerun the affected assertion without
loosening the product's decision; a valid premise with an incorrect result stays
a product failure. Preserve the original failure and the deciding observations.

Isolate state reached through HOME, cache/config roots, locks and execution-slot
namespaces as well as fixture payloads. Inspect the owner's path resolution;
changing HOME alone need not isolate every resource. Use synthetic fixture
identities and the owner's existing runtime limits. Verify the fixture resolves
away from live state; do not delete live caches, alter shared budgets or stop
another caller to make a test pass. Keep any authorized read-only real-input
replay separate from these synthetic controls.

For a local write that can enqueue or dispatch a background sync, trace the
normal command through its post-commit workers and child processes. Give the test
scratch configuration, cache and outbound queue roots. Remove inherited service
config and credential overrides according to the actual lookup order.

Run the normal entry with outbound access denied for the test and its children.
Confirm a controlled local listener is reachable, then repeat the same harmless
connection from the constrained child and observe an explicit policy denial.
Verify the expected local result through the real consumer.
Inspect any queue written by the command in the scratch directory. A pass
requires the expected local state and no unexpected dispatch. For a test that
explicitly exercises transport, verify that the permitted fixture endpoint
succeeds and a second controlled endpoint outside the allowlist is denied.

## Partial updates and persisted evidence

List the independent state dimensions and what makes an update explicit. Start
from established values, not only an all-unknown fixture. For an event journal,
use a scored hit, a confirmed event and two distinct accounts with unresolved
arrival gaps; adapt these values to the domain's real states.

1. Capture each dimension's value, identity and deciding record before updating.
2. Update one dimension through the real command. Read persisted data through the
   normal consumer and compare every other dimension with the captured baseline.
   Include updating one entity while a second entity retains its unresolved gap.
3. Separately exercise an explicit correction/retraction of the changed dimension.
   Distinguish omitted fields (no update), explicit unknown, empty and null according
   to the existing contract; do not invent a universal meaning for these inputs.
4. For each changed write branch, supply required evidence fields, including the
   normal and unknown branches. Close the writer, reopen the JSONL/database and
   assert the exact persisted values and the consumer's decision. Inspect both
   storage and projection when the consumer hides fields. Returned objects and
   validation success alone do not prove persistence.
5. Exercise missing keys and empty values separately (and null if accepted by the
   interface). Assert the specified rejection or observable default. On rejection,
   verify that the authoritative records remain intact; an empty file created by
   the command is not itself evidence of data loss.

Prove the regression detects the original failure using the frozen faulty code or
an isolated mutation of the same write/read path. Use synthetic evidence URLs and
account identifiers; do not copy live secrets into fixtures.

## Interrupted writes and later human changes

Select this case when a resumable writer can update state that people also edit.
The author exercises the real writer and recovery consumer against an isolated
state directory and a synthetic target. Adapt version transitions and request
identities to the target's documented contract; do not assume every API advances
a revision by exactly one or offers an idempotency key.

A value returning to its baseline does not establish that nothing happened. For
example, start with a width of 100 at revision 4, apply the writer's change to 180
at revision 5 but lose its reply, then let a person set 100 at revision 6. Recovery
must preserve the person's 100 and stop further writes; accepting either the old
or intended value would incorrectly treat that edit as unfinished work.

Use the owning writer's durable checkpoint to retain the pre-write identity and
version, intended request and expected complete affected state before the side
effect. After restart, compare authoritative readback with that checkpoint under
the API's actual concurrency semantics. A success receipt does not waive this
check, and checking only the field just written can miss another edited field.

| Control | Required observation through the recovery consumer |
|---|---|
| Write succeeds, reply is lost, no later edit | The completed operation is recognized without another mutation. |
| Lost reply, then a human returns the value to its baseline | Recovery reports a conflict, preserves the human value and performs no further mutation. |
| A normal reply is followed by an unexpected version or another field changing | Recovery preserves that change and stops before a later write can overwrite it. |
| Required post-write baseline or revision evidence is missing | Outcome remains unknown/pending; recovery does not invent a default or resend to obtain a receipt. |
| The exact pre-write checkpoint remains and the API permits a safe conditional/idempotent retry | Recovery follows that documented retry path without a duplicate effect; value equality alone is insufficient. |

Close and reopen the actual persisted checkpoint before the recovery step. Assert
the final values, recovery decision and mutation count, including zero writes on
the conflict controls. Reuse the domain repository's existing regression for this
failure instead of duplicating its publisher in the Skill. Prove the bad recovery
predicate fails that regression using a frozen faulty implementation or isolated
mutation. These tests enforce the domain behavior; this recipe alone does not.
Keep private document identities, URLs and checkpoint files out of shipped examples.

## Operational route changes

Use this recipe when replacing a provider, changing the normal route or disabling
an optional leg. The author records the original user-visible result, the changed
leg and its actual downstream consumer before editing. Approval to replace the
means does not retire the result; a boundary change still follows the migration gate.

Follow one exact object through the ordinary trigger, handoff and final consumer.
Use the existing state and verification owners. Record what wakes the consumer,
what input identity/profile crosses the seam, and what proves final delivery or
the precise pending human action. A named downstream Skill, a file that exists,
an empty upstream queue or a successful subprocess is insufficient.

Select the affected controls; they extend the existing narrow evidence plan:

| Case | Required observable result |
|---|---|
| Replacement route, optional leg disabled | The same user result is delivered, or a genuine review boundary is visible; no implicit restart of the optional leg |
| Upstream succeeds, downstream is disconnected | Final-result check reports incomplete with the exact object; it cannot self-certify from upstream success |
| Input device disappears before asynchronous completion | Durable downstream work continues without the device; completed upstream work is not repeated |
| Human review remains unresolved | The exact pending action is retained; later authoritative resolution continues from that step |
| Repeated trigger or interrupted worker | One object/attempt is active, completed side effects are reused, and failures remain observable |
| Valid completed object | The normal consumer still recognizes its verified result without a false alarm |

Run the deciding check first on a known incomplete state and on an independently
verified completed state. Keep actual argv and examined-object counts in the
existing evidence. A fixture must exercise the real consumer's command parser;
a stub that accepts every argv can hide a broken handoff. Remove or isolate-mutate
the handoff itself and confirm the affected regression fails, rather than mutating
an unrelated helper. Synthetic controls prove logic; an authorized live object
proves the deployed seam. Neither alone proves the other.

For an agent-authored completion message, compare its claimed scope with the
consumer's object-level result. Keep upload/backup/processing/review/delivery
separate in the actual reply; do not promote one stage into a whole-flow result.
The recipe is applied by the author and verified by the domain regression/runtime
probe; prose itself does not enforce it. Stop when the changed cases have decisive
evidence, and retain an unavailable live case as unverified rather than expanding
into a generic monitoring framework.

### Installed consumer projection

For an affected installed route, follow the selected source revision through its
actual binding/helper, consuming interpreter, loaded service and ordinary entry.
Read the binding before changing it: a source-backed Skill can dispatch to an
older frozen producer, and a service can use a different environment from its
client. Install missing dependencies only through the owning environment's setup.

| Controlled state | Required outcome |
|---|---|
| New source, old frozen helper still selected | Report the consumer unchanged; source version/tests cannot close installation. |
| Dependency installed in service environment, absent in the bound client interpreter | Keep that consumer pending; prepare the declared client environment rather than silently loading another runtime. |
| Correct helper/interpreter, service still running the old provider | Preserve the request and pending state; coordinate an authorized idle version switch, then read the loaded provider back. |
| New route active, human-edited native result already exists | The normal operation returns a usable result while retaining original input, old derived versions and applicable human edits. |

Use synthetic owned files for destructive/recovery controls. Native originals and
completed inference remain reusable; this recipe does not authorize another model
call, service restart during active work or broad installation. Readback through
the actual installed entry completes this check; a temporary candidate entry only
proves its declared distribution form.

### Optional dependencies and the repository test entry

Read the repository's real runner and dependency-install steps before selecting
tests. Execute its ordinary discovery/import path without optional packages, then
run the affected assertions with those packages installed. Record a skip as a
skip, not a passed feature test. Catch only the exact declared optional package;
a missing transitive dependency must remain an error.

The following synthetic module-level pattern is compatible with stdlib unittest
discovery; replace `optional_vendor` with the actual declared optional dependency.

<!-- optional-test-import-example -->
```python
from unittest import SkipTest

try:
    import optional_vendor
except ModuleNotFoundError as error:
    if error.name != "optional_vendor":
        raise
    raise SkipTest("Optional tests require optional_vendor") from error
```

Verify three controls through the real runner: the dependency present executes
the assertion, exact optional absence is an explicit skip, and a transitive
missing module fails. For multiple optional packages name each exact package;
do not catch all import errors. [The executable recipe check](../tests/test_documented_optional_dependency_guard.py)
tests this snippet with isolated synthetic packages; application-specific test
bodies still need their own affected checks.

## Execution identity and permission fixtures

Before a permission-sensitive check, state which identity the tested behavior
serves and what that identity is expected to be allowed or denied. The verification
agent records the actual test process's effective identity and groups, plus any
elevation, capabilities, ACLs, mount restrictions or sandbox rules that affect
that expectation. Observe the test process itself; the launching terminal's
identity alone does not establish its child's permissions.

Use an isolated temporary fixture and low-level permission probes independent of
the product's logic to confirm both a normally writable control and the expected
permission-denied control. Run these probes in the same test process against the
fixture's actual target paths; do not use the product's own result as the control.
File mode bits alone do not establish rejection: a root or otherwise privileged test context
may bypass a restriction that applies to an ordinary user. When the fixture expects
ordinary-user rejection, run it with that intended identity and restrictions.
For a genuinely privileged runtime branch, retain its real execution identity and
state its expected result separately; do not force every test to run unprivileged.

Only when an independent control disproves the fixture's permission assumption,
report an **environment mismatch** and preserve the failed result. Correct the test
context, then rerun the affected gate unchanged. When the controls match the
assumption but product behavior is wrong, retain the failure as a product defect
or unresolved investigation; do not change the environment to make it pass.
Still complete the repository's required checks. Do not change product
code to satisfy an invalid fixture, broaden permissions on real account data, or
suppress a failed check. Reuse a suitable existing test environment; this recipe
does not require a new container or a blanket identity change for unrelated tests.

## Large command output

Use the standalone [bounded I/O contract](bounded-io.md#large-command-output).
It owns command capture, result handles, exit status, bounded schema/leaf reads
and truncation recovery. This Skill consumes that generic tool; ordinary file
reading does not enter Skill development.

## Complete file reads

Use the same [bounded I/O contract](bounded-io.md#complete-file-reads), including
its [Codex receipt](bounded-io.md#codex-code-mode-receipt) and
[hash-bound ranges](bounded-io.md#planned-ranges-and-whole-file-coverage).
The generated bundled contract and implementations keep a standalone Skill
package usable. Existing `creator.py skill_read_plan`, direct
`scripts/skill_read_plan.py`, and `creator.py capture_command` calls remain
supported compatibility entries; prefer the generic commands for business work.

### Codex Code Mode receipt

Follow the standalone [Code Mode receipt procedure](bounded-io.md#codex-code-mode-receipt).
This compatibility anchor retains existing callers; the complete contract lives there.

### Planned ranges and whole-file coverage

Follow the standalone [hash-bound range procedure](bounded-io.md#planned-ranges-and-whole-file-coverage).
This compatibility anchor retains existing callers without duplicating that contract.

## Local automation, MCP tools, and LaunchAgent guardrails

When a Skill ships a local MCP server, CLI catalog/loader, or scheduled background runner
(LaunchAgent/cron) that mutates shared host configs, verify these four contracts before calling
the change done:

1. **Bounded tool/MCP output & strict input validation**: cap every file/catalog read with an
   explicit `max_chars` default + hard ceiling + `offset` pagination (never dump an unbounded
   `SKILL.md` or full catalog into context); return raw Markdown rather than JSON-escaped prose;
   require an explicit boolean guard (e.g. `confirm_full_scan=true`) for full-catalog scans and
   parse booleans strictly (never `bool("false") -> True`); validate non-dict JSON-RPC `params`/`arguments`.
2. **Scheduled runner hygiene (macOS LaunchAgent)**: explicitly resolve a Python 3.11+ binary
   when relying on stdlib modules like `tomllib` (macOS `/usr/bin/python3` is 3.9.x); fail loud on
   missing scripts or dependencies rather than degrading to shell `:` no-ops; write a machine-readable
   `.status` heartbeat (`OK`/`FAIL`, timestamp, elapsed time) so silent stalls are immediately visible;
   never write non-actionable browse events into a `WatchPaths`-monitored file where cooldown can
   starve real events.
3. **Cross-daemon locking & transactional host projection**: use kernel `fcntl.flock` on a shared
   sidecar lock file across both readers/appenders and rewriters/pruners (never shell `mkdir` PID
   locks with TOCTOU races); when coordinating with an existing host daemon touching the same
   config, match its exact lock protocol (for example, `sync-local-skill-sources.py` uses a `0o600`
   `~/.claude/.daymade-skill-sync.lock.guard` `flock` paired with a `0o700` directory/PID marker at
   `~/.claude/.daymade-skill-sync.lock` — opening the directory path as a flat file breaks sibling
   daemons); merge host configs non-destructively
   (preserving sibling keys and nested rules), validate syntax (JSON/TOML) before replace, auto-roll
   back atomically on mid-flight error, and keep unchanged `apply` runs a true no-op with bounded
   backup retention.
4. **Independent adversarial audit + official host readback**: author unit tests only verify the
   happy paths the author remembered. Before declaring a multi-host automation change ready, run at
   least one fresh-context read-only adversarial audit targeting edge cases and token budgets, plus
   the affected host's official surface probe (e.g. `audit_codex_skill_surface.py`,
   `audit_claude_skill_surface.py`, or a fresh `agy -p` session).

## Subprocess timeouts, process groups, and cached-artifact invariants

Apply these controls when tests mock delays, subprocess cleanup must terminate a
shell wrapper and its children, or a tightened invariant must apply to reused
stage artifacts.

1. **Keep global sleep mocks away from real subprocess timeouts.** stdlib
   `Popen._wait(timeout)` polls with `time.sleep`, so `patch.object(time,
   "sleep")` also changes the wait mechanism of a real
   `subprocess.run(..., timeout=...)`. Route application retries through an
   injectable module-local `_retry_sleep` helper and patch that helper instead;
   retain an unmocked, short-timeout real-subprocess control.
2. **Terminate the whole POSIX process group.** `Popen.kill()` alone can leave
   shell-wrapped children holding `stdout`/`stderr` pipes open, so
   `communicate()` waits until those children exit. Spawn timeout-guarded
   subprocesses with `start_new_session=True`; on timeout, call
   `os.killpg(proc.pid, signal.SIGTERM)`, escalate to `SIGKILL` after a bounded
   grace period, and drain the pipes. Test with a shell-wrapped child and assert
   prompt return and no surviving child.
3. **Re-check tightened invariants inside every cached stage artifact.** A
   `previous_sha256` match proves artifact identity, not compliance with a new
   security or hardware invariant such as disallowing CPU fallback. Validate the
   cached payload at each per-stage reuse boundary, not only final bundle reuse.
   Include a matching-hash but newly noncompliant artifact that must be rejected
   and a compliant cached artifact that must remain reusable.

4. **Reap an exited group leader before `killpg`, and handle XNU lone-zombie
   `EPERM`.** When a completion predicate returns on output (e.g. `</html>`) and
   the runner returns immediately without `process.poll()`, a child that exited
   on its own can still be an **unreaped zombie** in its process group. On macOS
   (XNU), `os.killpg(pgid, signal.SIGKILL)` on a group whose remaining members are
   only unreaped zombies raises `PermissionError` (`EPERM`, `[Errno 1] Operation
   not permitted`) instead of `ProcessLookupError` (`ESRCH`); once `poll()` or
   `waitpid()` reaps the leader, the same `killpg` raises `ProcessLookupError`.
   Controlled probes verified that a group with **any live process** is signalled
   and its live processes killed normally. Implement cleanup as:
   - call non-blocking `process.poll()` before `os.killpg`;
   - on `PermissionError` (only reachable when no live member accepted the signal),
     retry `killpg` with `process.poll()` between attempts inside a short bounded
     window (for example `min(0.2s, cleanup_budget / 2)`) and still report
     `cleanup_error` if it persists — never catch `PermissionError` with a bare
     `pass` to get a green run;
   - preserve the existing `communicate`/`kill()` fallback and never let a cleanup
     exception mask an original body exception (`TimeoutExpired`,
     `KeyboardInterrupt`); and
   - surface process/cleanup `OSError` as process/cleanup failures, not under an
     outer file-creation message from a shared multi-stage `try` block.

   Bidirectional regression recipe: build one real-OS test along the exact
   immediate-return path (child prints a marker and sleeps `0.15s`; callback
   returns `False` until the marker is observed, then sleeps `0.4s` — longer than
   the child's post-print sleep — and returns `True` without calling `poll()`),
   confirm it fails on unpatched code where the platform raises `EPERM`, then pass
   on the fix. Keep the patched assertion platform-neutral (Linux typically
   returns `ProcessLookupError` or signal success on zombie groups and must also
   pass via `poll()` + `ProcessLookupError` handling), and pair it with a
   persistent-`PermissionError` must-raise control and a zombie-leader + live-helper
   kill control. Never infer process-group survival from `EPERM` alone without
   checking member states.
