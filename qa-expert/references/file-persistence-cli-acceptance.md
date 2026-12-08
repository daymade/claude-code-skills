# File persistence and CLI acceptance

Load for file-backed state, snapshot dependency validation, recovery, CLI arguments,
wrappers, compatibility aliases, output or read-cost changes. The QA engineer or
agent turns the affected rows below into AAA cases in the repository's existing
harness, using its real writers, readers,
executor and child-process CLI. Keep the existing tracking/reporting workflow;
this recipe requires neither CSV initialization nor a new global test program.

Freeze the original and candidate revisions, supported format/consumer contracts,
selected operation IDs and expected results. Use synthetic files in an isolated
temporary state root. Bind each fault to the actual read/write boundary; retain
the original failure and a healthy counterexample. An injected impossible state
is a robustness probe, not evidence that production reaches it.

## Persisted-state upgrade and recovery

Use this recipe when a reader, projection, checkpoint, journal or retry fingerprint
changes. Select cases from the affected transition; a stateless edit does not need
the whole matrix. Financial migration policy stays in
[migration and fixture acceptance](migration-fixture-acceptance.md).

1. **Locate the boundary.** Record states, events, guards, side effects, durable
   write points and restart/recovery entries. Identify which changed before
   selecting cases. Use the application's versioned writers/readers and existing
   harness; a substitute persistence implementation cannot prove compatibility.
2. **Generate old state independently.** Freeze the effective old writer and reader
   at immutable refs. Have the actual old writer create synthetic records through
   its accepted workflow, then close it. Capture exact file bytes/digests, format
   version, operation/request/scope identities and old-reader decisions. Keep fixture
   provenance. A candidate writer's legacy flag or hand-built JSON alone does not
   prove that an old writer could produce the state; label impossible damage as a
   robustness case.
3. **Reopen with the candidate.** Use a separate restart/reader against the frozen
   records. Assert identities, complete business decisions and authoritative bytes,
   rather than parsing or a checksum alone. Include a normal candidate write/read.
   Test new-writer/old-reader only when rollback or mixed versions are promised;
   otherwise record the explicitly approved compatibility boundary. Preserve accepted
   causal links/version ancestry: a new timestamp sort must not break an old chain.
4. **Interrupt at durable boundaries.** Use controlled barriers or an actual write
   failure, then restart recovery. Deliver a duplicate or delayed completion after
   a conflicting edit or terminal event. Inspect persisted state and independently
   count attempted effects. Pair each rejected case with a healthy continuation.

| Selected boundary | Failure oracle and healthy control |
|---|---|
| Partial write, restart, duplicate or late completion | Recover according to the original operation's contract, or retain its explicit unknown/conflict state. Count attempts as well as effects; do not replace newer state, repeat a non-repeatable effect or advance another scope. A fresh valid operation must still complete. |
| Missing/corrupt journal, result or selected dependency | Preserve absence/original bytes and return the specified unknown, integrity error or conflict. Do not invent defaults, replace evidence or rerun a side effect. Verify documented repair or legitimate first creation separately. Zero improper writes means no forbidden mutation; contract-authorized recovery bookkeeping may still occur. |
| Conflicting profile, record, owner or scope | Compare complete before/after identity and lineage against independent source records. Reject before overwrite; an ID or equal value alone is not ownership proof. Exact completed retries and valid conditional retries must remain usable. |
| Changed hash/fingerprint version after a deterministic failure | Persist the failure with the old writer, then schedule the same semantic input with the candidate. Algorithm/version or encoding changes alone must not admit another paid/provider/send attempt. Preserve a verifiable semantic scope or remain unknown; a meaningful authorized scope edit or documented resolution may advance under the existing retry policy. |

Observe attempt counts at an isolated executor boundary; an empty notification list
does not prove that no paid call was attempted. These cases exercise recovery and
scheduling with synthetic data, not real providers or sends.

### Small synthetic case pair

- **Persisted chain:** an old writer accepts `created -> amended` with explicit
  ancestry even though accepted timestamp offsets place the amendment earlier in
  real time. Freeze its bytes and projected decision. The candidate must recover
  the same amended state without rewriting history or claiming chronological
  validity. On separate copies, remove a required predecessor, introduce a
  conflicting successor, interrupt a write or deliver a stale completion. Assert
  unknown/conflict and zero forbidden writes; a valid next successor and exact
  duplicate still follow the contract. Use this case only if the actual old format
  and writer permit those timestamps and transitions.
- **Failed queued job:** the old writer records a deterministic failure for
  `job-a`/`scope-a` with fingerprint version 1. Version 2 computes a different hash
  for unchanged semantic input: the isolated attempt counter must stay zero. A
  meaningful authorized scope change supplies the positive control and preserves
  the old failure's identity. Missing fingerprint or scope linkage remains unknown;
  a different digest alone does not establish a new job.

Record selected cases, old/candidate refs, fixture provenance, decisions, records
examined, attempt/effect counts, unchanged bytes and unresolved boundaries. Calibrate
the acceptance check against a known faulty reader or deliberately wrong retry
predicate as well as healthy output. Stop when the affected failure and continuation
are decided; this does not establish live-provider behavior or power-loss durability.

## Persistence and CLI matrix

Select rows touched by the change. Each row supplies Arrange, Act and Assert;
derive retry/read bounds from the fixture and existing policy before execution.

| Case | Arrange and act through the actual consumer | Observable assertions and healthy controls |
|---|---|---|
| **Byte identity and Unicode** | Write compressed and plain fixtures through the supported writer. Identify whether each declared digest covers stored-file bytes or decompressed entity bytes; validate raw bytes at that layer before text decoding. For text/entity identity, hash the exact decompressed bytes. Reopen through the normal reader. Separately inject malformed UTF-8, legal U+FFFD, emoji, a UTF-8 BOM, and an escaped isolated UTF-16 surrogate in JSON sent to the plain report path. | Positive controls for both legitimate digest layers pass with their matching declared digest; substituting the other layer fails. Preserve stored-file digest validation where required, and never hash decoded/re-encoded text as a substitute. Invalid bytes fail the encoding contract; literal U+FFFD and valid emoji remain intact. Assert BOM strip/preserve/reject behavior per consumer. JSON parsing alone does not prove report safety: assert the declared reject/escape/normalization result for the isolated surrogate, without silently changing authoritative bytes or digest. |
| **Complete CLI transport** | Spawn the real CLI with stdout connected to an OS pipe. Hold and release the reader at a controlled barrier so output exceeds pipe capacity and encounters backpressure; capture raw stdout, stderr and terminal exit status. Include multibyte text near chunk boundaries and a large JSON result. | Strictly decode the complete captured bytes, parse the whole JSON and compare exact record count, final record, fields and text with the fixture. A prefix with exit 0 fails. Verify ordinary small output too. A mock writer, terminal display or redirected file alone does not exercise the pipe path. |
| **CLI arguments and early exits** | Select for argument-parser or dispatch refactors. Freeze the original CLI contract, then spawn the actual entry with missing, empty, unknown and valid arguments, plus supported special modes such as help, liveness or self-test that legitimately omit ordinary required arguments. For paths that must exit before reading stdin, hold its pipe open without input until a bounded exit deadline; supply input and close stdin as specified for healthy input-consuming paths. | Compare exit status and complete stdout/stderr with each mode's declared contract; do not impose one universal error code. Catch tracebacks replacing usage errors or valid modes becoming argument failures. Observe dispatch and independently read isolated state/journal outputs: paths required to reject or exit before application dispatch and state access dispatch no event/command and create or change no state/journal. Retain permitted effects for valid calls and special modes. Parser/helper-only mocks supplement, rather than replace, these child-process cases. |
| **Wrapper arguments and compatibility aliases** | Select when a Make target, shell wrapper or compatibility entry dispatches to a CLI. Freeze each supported entry's argument mapping and declared differences; spawn the public wrapper and retained aliases with the same supported options, including dry-run, explicit empty values and values containing spaces. Include missing/unknown arguments and supported early-exit modes from the CLI row above. Capture the final executable/argv and isolated effect journal at the downstream operation boundary while executing the real wrapper and dispatch path. | Verify that the downstream consumer receives each option and value with its declared meaning, including argument boundaries. For dry-run, require propagation to the consumer that suppresses effects, or an explicit nonzero refusal before any external operation or state mutation; accepting and silently dropping it fails even with exit 0. Independently read the effect journal to prove no mutation for dry-run/rejected calls. Compare equivalent entries' selected operation, mode, option semantics, exit status and complete output; preserve declared deprecation messages or intentional differences. A healthy non-dry-run control still performs exactly the permitted operation. Calling only the bottom-level parser or checking the wrapper's echoed command does not cover this path. |
| **Interactive wrapper terminal ownership** | Select for changes to interactive wrapper output or input. Freeze the consumer’s existing ownership regions/intervals and permitted status/failure channels before selecting assertions. Drive the real wrapper and a synthetic child through an allocated PTY; capture raw consumed output and child-received exact byte fixtures for Chinese text, bracketed paste, edits and Enter. Trigger affected health transitions, an allowed coordinated status update where supported, and an uncoordinated write. Separately inject operational and relevant persistence failures; exercise the declared output timing, exit and restoration boundaries within predeclared case bounds. | Preserve exact declared input and independently verify affected positive health/state records. For exclusive child output ownership, require zero unsolicited wrapper stdout/stderr during that interval. For declared coordinated ownership, accept only permitted output and verify the reserved region, cursor/redraw and input remain correct; reject injected uncoordinated writes. Retain genuine failure visibility through its declared channel; require post-exit/restored-terminal diagnostics only when that is the existing contract. Mocked streams, pipe-only runs or tool completion alone do not cover this PTY case. Preserve declared noninteractive stdout/stderr and successful-exit output. |
| **Dependency scope and completeness** | Read a selected sealed root whose nested dependency is missing; separately read an unsealed top-level operation. Repeat with a healthy selected root and a damaged unselected root or side branch. | Preserve the contract's distinct integrity-failure versus unfinished/unknown diagnoses. Check which dependencies were selected and actually examined. Unselected damage neither poisons the healthy selection nor causes an older/unrelated fallback; damage on a selected dependency cannot be skipped. If the contract requires validating all branches, make them selected explicitly. |
| **Delivered dependency closure** | Build or select the actual delivered/cache/frozen package. Execute its changed normal and recovery branches, including lazy imports and relevant tool variants, in an isolated consumer with source-checkout fallback disabled. Remove a required packaged helper in a separate fixture. | Healthy packaged branches complete using only declared runtime dependencies; the missing helper fails explicitly. Inspect the consumed paths/module origins so a source checkout or inherited search path cannot hide the omission. One tool/branch passing does not cover another. |
| **State changes after validation** | Validate existing test-owned state, hold a barrier before its final open/write, then separately remove it, corrupt it or remove required schema. Release through the actual final persistence API. Use path/URI-sensitive characters in supported locations. | When the operation requires existing state, final open must not create or migrate a replacement after disappearance. Preserve the original bytes or absence and return the specified structured failure. A completed precheck is not proof of a safe final open. Preserve healthy writes, supported same-operation retry and legitimate first-create/migration operations under their own contracts. |
| **Atomic replace and inode reuse** | Select for lock-free readers of files updated via atomic `os.replace()` / rename swaps (such as operation journals or state snapshots). Exercise rapid consecutive state transitions (e.g. `queued -> running -> terminal`) while a reader opens and re-stats the path, plus a synthetic case where a later replacement reuses the exact `(st_dev, st_ino)` freed by an earlier swap (common on Linux ext4/tmpfs even when macOS APFS rarely reproduces it). Separately inject static byte corruption with an unchanged file stamp. | Readers must distinguish a concurrent atomic swap from static corruption without relying solely on `(st_dev, st_ino)` inequality: valid rapid transitions (including same-inode reuse) recover within the declared bounded retry count and return a coherent state, while a genuinely corrupt stable file still fails closed immediately on attempt 0 with the declared integrity error. |
| **Corruption, repair and retry** | Separately corrupt a completed operation's result and metadata. Invoke the existing recovery path on the same operation ID, repair only the test-owned artifact through the supported procedure, then repeat the operation. Inject a transient I/O failure at the same boundary as a separate case. | Read the diagnosis and recovered result through the public consumer. Preserve operation identity and verify no duplicate executor invocation or side effect after a terminal record exists. Deterministic hash/schema/dependency errors stay integrity errors, rather than silently retrying, falling back or starting new work. Test bounded transient-I/O retries only where policy allows them; valid stored work still succeeds. No supported repair path means report the gap, not invent a rerun. |
| **Terminal state and cleanup** | Hold asynchronous cleanup behind a test barrier after the terminal record is committed. Read that record from a separate reader before releasing cleanup. Then release it and await the public close/drain API, including a cleanup-rejection case. | The terminal result is visible and usable while cleanup is held; close/drain waits for started cleanup and reports its specified failure. Read final persisted state and resource release independently. Do not replace this observation with sleep, swallowed rejections or retry-until-green. A harness without a barrier or completion API leaves that timing claim unverified. |
| **Shared graph and cache cost** | Build distinct snapshot roots with separate metadata that share immutable leaves. Select several roots in one operation and instrument actual filesystem opens/reads, unique visited artifacts/edges and materialized output. For an operation-local cache, end the call, alter a test-owned dependency or root, and start the next call. | Compare actual opens with the fixture's unique graph and declared read bound, not loader-call counts or elapsed time alone. Reuse only verified immutable facts within the operation; still validate every root's identity, metadata and selected edges. Roots sharing leaves remain distinct in the output. The next call rechecks changed files; per-root failures and healthy results match the uncached path. |

Apply the operation-local reuse boundary to configuration snapshots when a call
must use one consistent configuration: change test-owned configuration between
internal reads, verify the declared snapshot governs that call, then verify the
next invocation sees the change. Repeat after an exceptional exit to detect a
leaked snapshot. Revalidate mutable admission state at its own effect boundary;
a configuration snapshot does not freeze permissions. Select this case only for
an affected snapshot contract, not as a global requirement to cache configuration.

## Incremental capture and drift recovery

Select this case for an archive, backup or incremental reader that skips unchanged
sources. The QA engineer executes the actual producer and consumer in the existing
harness, with synthetic source data and isolated source/archive/staging roots.
Intercept transport only to copy the producer's real bytes; do not fabricate its
manifest or row counts. Freeze both implementation refs and the selected version
field before running the sequence.

| Round | Arrange and act | Required observations |
|---|---|---|
| First capture | Create a nonempty source database through its supported writer, with no alternative text/log source. Run capture and consume its actual response. | The producer-selected snapshot is transferred. Reopen the final archive through the consumer and assert its record identities/count and accepted source version. |
| Unchanged reuse | Leave the source and archive unchanged and run the same operation again. | Observe the real producer's unchanged response: it may omit a snapshot and report zero newly captured rows. The consumer still reports the nonempty final archive, with the same accepted version and no transfer for the omitted snapshot. Zero changed rows must not be mistaken for an empty final result. |
| Local drift and recapture | Change only the test-owned archived bytes so their signature no longer matches the accepted version; leave the remote source unchanged. Run again. | The consumer invalidates the local reuse proof before requesting capture. The real producer emits another snapshot and that snapshot is transferred. Reopen the repaired archive and assert the original source records, count and source version, rather than the injected local drift. |

Record capture decisions and transfers with their operation/source/snapshot
identities. Derive expected transfers from the snapshot-bearing responses at run
time and compare their multiset with the actual transfer events; unchanged reuse
must add no transfer. Assert the exact version map sent to each producer call,
each response and the final public result. Validate every unchanged entry used for
reuse, including a mixed response where another source is nonempty; a missing,
null, empty or mismatched version must not borrow that other source's success.
Keep the genuinely empty-source refusal as a separate negative control.

After each round, independently verify that its exact producer-created staging
directory was retired and that the staging parent, a sibling operation and the
archive remain. Do not replace this assertion with a mocked cleanup call. Retain
the pre-repair failure and an untouched healthy archive control; stop when these
transitions and their selected failure cases are decided.

## Bounded concurrent probes and ordered publication

Select for a collector or scheduler that probes in parallel and publishes in
configuration order. The QA engineer freezes that order, concurrency/backlog
limits, timestamp meaning and failure policy from the existing contract, then
uses controlled producer barriers in the actual execution path.

Hold the first configured slot open. Let later slots finish quickly and supply
enough slots to exceed the declared backlog bound if admission only counts running
workers. At each start, completion, consumption and publication, record slot ID,
in-flight count, completed-but-unconsumed count and the producer's capture timestamp.
While the first slot is held, assert both the running limit and the declared bound
on running plus completed-but-unconsumed work. A fixed thread count alone does not
bound queued results or prove backpressure.

Release the first slot and drain through the public completion API. Require exactly
one result per selected slot, published in configuration order despite out-of-order
completion. Compare published capture timestamps with the original producer values;
publication must not replace them with drain time. Pair the held-first case with
ordinary ordered completion and the affected failure/timeout case, preserving each
slot's outcome and the existing policy. Use barriers and recorded events for these
assertions, not a sleep or elapsed-time threshold.

## Synthesis example: stored jobs with shared snapshots

**TC-CLI-001 — Arrange:** In the existing harness, create two completed synthetic
jobs with distinct root metadata and a shared text artifact containing `status � 😀`.
Register expected IDs, digests of exact decompressed bytes under this fixture's
declared entity-digest contract, selected edges, output rows and executor counts.
Add an unselected damaged branch and a barrier for cleanup.

**Act:** Export both jobs through the real CLI into the controlled pipe; read each
job while cleanup is held, then release it and await close. In separate fixture
copies, remove a selected nested leaf, leave a top-level job unsealed, and corrupt
a stored result or metadata. Use the supported repair procedure and request the
same job again. Start a new call after changing a shared leaf.

**Assert:** Full JSON/UTF-8 and both job identities survive; the legal replacement
character and emoji are unchanged. Actual file reads show shared-leaf reuse within
the fixture bound while both roots are checked. The unselected branch has no
effect; selected damage and an unfinished root produce their distinct diagnoses.
Repair preserves the job ID without another executor action, and the next call
detects the changed leaf. Check the matrix's BOM, isolated-surrogate and transient
I/O variants separately when those contracts are affected.

Stop when the affected original defect is reproduced, the candidate passes the
same consumer-level case and healthy controls, and test-owned resources are
closed. Reuse unchanged successful evidence; expand only for a new change,
failure or unresolved axis. Synthetic disk and pipe tests establish those paths,
not live services, power-loss durability or an untested reader version.

Technical boundaries: [RFC 8259 §8](https://www.rfc-editor.org/rfc/rfc8259#section-8)
distinguishes JSON interoperability from Unicode edge cases; the
[Node.js TextDecoder options](https://nodejs.org/api/util.html#new-textdecoderencoding-options)
define fatal decoding and BOM handling, and
[Node.js process I/O](https://nodejs.org/api/process.html#a-note-on-process-io)
explains why early process exit can lose pending stdout. Apply the actual
runtime's contract when testing another implementation.
