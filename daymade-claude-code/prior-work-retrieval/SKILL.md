---
name: prior-work-retrieval
description: >-
  Only for explicit prior-work/reuse/history requests, not status checks. Finds and verifies
  existing work before new production when reuse is plausible. Use when the user explicitly
  references earlier work, existing code, history, or prior decisions, or says 以前做过, 已有代码, 别重复造轮子.
  Not for current tests, files, bug fixes, or mechanical verification. Produces a reuse/adapt/reject
  receipt; zero hits never prove absence.
argument-hint: "<task or question>"
---

# Prior Work Retrieval

Run this before substantial production **only when the trigger above is present**. Read-only
current-state checks stay direct unless the user asks for history. Its job is not to generate another
summary. Its job is to answer: **what already exists, which source is current,
what should be reused, and what remains genuinely new?**

**Not for**: current-file inspection, ordinary bug fixes, mechanical verification, or a task
merely because the final answer happens to be a report/summary. A mention of current/现有 tests,
README, files, implementation, behavior, or validation is not by itself a prior-work request. Do
not infer the trigger merely because new work might duplicate something — that risk alone does not
make a request explicit.

## Completion contract

A retrieval pass is complete only when all conditions below are true:

1. The task's real business outcome is written as one sentence.
2. Every relevant carrier declared in the manifest reports `searched`,
   `manual_completed`, or an explicit failure/coverage gap.
3. Candidate claims are opened at their original path or record, not accepted
   from a search snippet alone.
4. Each adopted item has a `reuse` or `adapt` decision and a reason tied to the
   current task. If nothing is adopted, the receipt carries a concrete
   `no_reuse_reason`.
5. `scripts/prior_work.py check` accepts the receipt for this session.

`retrieved` is not `verified`; `verified` is not `reused`. Keep those states
separate so “I searched” cannot impersonate “I used our best prior work.”

## Workflow

### 1. Read the local operating context first

Before querying, read the current project's `AGENTS.md`/`CLAUDE.md`, navigation
index, and any North Star/current-decision file they name. Historical material
cannot override a newer explicit decision.

### 2. Validate the explicit source manifest

Treat the manifest as a source inventory, not authorization to read every listed
directory. Bind each filesystem search to a concrete project directory authorized
for the current task with `retrieve --filesystem-scope <project-dir>`. Repeat only
for explicitly relevant projects or bounded asset directories. Never derive these
arguments by copying every manifest root. Workspace, home and cross-project
collection roots are not substitutes for a project scope; use an existing index
to locate the project first. Validate the selected manifest:

Run the commands below from the actual installed Skill directory. When invoking
them from a project directory, use the bundled scripts' absolute paths.

```bash
uv run --no-project python scripts/prior_work.py \
  --manifest <path> validate-manifest
```

The CLI's `--manifest` override applies only to that invocation. Hooks use
`PRIOR_WORK_MANIFEST` inherited by their host, or
`~/.config/daymade/prior-work/sources.json` when unset. Keep CLI operations and
hooks on the active requirement's required-source contract and recorded state;
manifest paths may differ when that contract agrees and the hooks can read the
requirement and receipt.

An `export` in a child shell does not change an already running parent host's
environment. Complete that host's legitimate current contract. Bind the intended
manifest for a future host before its hooks activate; do not replace required
sources mid-task to make a receipt pass.

Place global options before the subcommand. The schema and carrier examples are
in `references/source-manifest.md`.

### 3. Retrieve across declared carriers

For a follow-up on an already retrieved incident, check the existing session
receipt before starting another full pass. A valid receipt permits reusing its
verified originals while their scope, authority and inputs remain applicable;
inspect only a decision-bearing gap or changed state. Answer a recurrence
question from the old action/result and current identities, rather than
substituting a new remedy for the explanation requested.

The hook strips supported machine envelopes before classifying the human
request. It recognizes specific phrasing for current-code follow-ups and
reuse of verified digests or cached results for the current task. Recognized
current-task follow-ups leave the existing requirement untouched.
An explicit historical request still re-arms retrieval, including a human
request after a supported envelope has been stripped. A session context-carryover
envelope that opens with `[Conversation context carried over` and ends its
quoted background with an explicit single-line, non-nested `[End of prior conversation context...]`
marker is classified only on the text after the **last** marker (also before
guidance/opt-out/incapability checks); blocks missing either boundary stay
intact. Weak recall can reuse a valid receipt.

A native `user` role can carry an automatic reminder. A host adapter that owns
the trusted producer can exclude known standalone reminders before
classification by matching their complete payload against the producer's
approved messages. A prefix match alone supplies insufficient evidence. Keep
messages containing extra text eligible for normal classification, including
an explicit history request appended to a known reminder.

If `check` reports an older prompt, complete the current requirement through
this workflow. Preserve receipt identities and required sources. Scope
reclassification applies only to a proven false-positive requirement.
Distinguish an exact replay, a clarification using the same evidence, and a
request for different historical work before proposing a trigger change.
Trigger changes require the hook owner's real-history false-positive and
recall calibration.

Write the user-world outcome separately from the proposed implementation. Then
provide:

- `--outcome-term`: 1–5 artifact/event/entity/date terms that could locate an
  already-finished result (accepted deliverable, canonical transcript, deployed
  service, decision, or operating evidence).
- `--term`: 1–8 implementation terms (code symbols, old workflow names,
  technical nouns, failure symptoms).

The runtime sends the business-outcome query to documents, meetings, archives,
and conversations; it sends the implementation query to code and Skill
carriers. Outcome candidates are ranked first. A code search can therefore no
longer stand in for checking whether the requested result already exists. Do
not pass generic verbs such as “做 / 优化 / 系统” alone.

```bash
uv run --no-project python scripts/prior_work.py retrieve \
  --filesystem-scope '<absolute-authorized-project-directory>' \
  --business-outcome 'the observable result the user actually needs' \
  --outcome-term 'accepted artifact, entity, event, or date' \
  --query 'the implementation or workflow currently being considered' \
  --term 'distinctive entity' \
  --term 'old workflow name' \
  --term 'failure symptom' \
  --session-id "$CODEX_SESSION_ID"
```

Do NOT redirect the output (`> /tmp/run.txt`) to save it: a file
redirection trips the write gate even on a
read-only route command, so a redirected retrieve is blocked and the run
JSON never lands where you aimed. Let the output print and read it from the
transcript; the durable copy is the run JSON under the manifest's `state_dir`
(its `run_path` is printed on the last line).

`--session-id`: use it only with `retrieve`, `complete`, and `check`; `validate-manifest`
does not accept it. On Codex use `$CODEX_SESSION_ID`. Claude Code has no such env
var, so take the exact id carried verbatim in prior-work hook messages
(UserPromptSubmit inject / PreToolUse deny / Stop block). The receipt filename
shown beside it is the id's sha256, not the id itself; completing a receipt
under a guessed id writes a file `check` will never read and the gate keeps
rejecting. Never substitute the hash-looking filename for the id.

When a normally optional live carrier is material to the request, promote it
explicitly: `--require-source live-wechat`. The receipt cannot complete until
that manual route is recorded.

Without a matching task scope, filesystem sources report `manual_required` with
`filesystem_scope_required` or `filesystem_scope_mismatch` before any search or
Git freshness probe starts. A child project does not authorize its parent source:
use a source rooted inside that project or its existing index, and retain the
coverage gap. Neither `required=true`, a timeout nor a missing receipt authorizes
widening the scope. Record actual scoped/indexed work with `--manual-complete`;
do not claim an unsearched collection was searched or rerun it to satisfy a gate.

The command searches task-scoped filesystem carriers with `rg`, calls explicitly declared
command adapters (for example the formal Claude-history finder), and surfaces
manual routes such as live WeChat. Content search is always bounded by declared
globs; full path enumeration runs only when an outcome/implementation term is
explicitly path-shaped (a filename, path, or ISO date). A symbol such as
`project_doc_max_bytes` does not justify walking every filename in a workspace.
The command writes an immutable run JSON under the manifest's `state_dir` and
returns its `run_id`.

If a required carrier says `manual_required`, perform that named Skill route and
record its result before completion. A local WeChat archive search does not
prove live WeChat coverage; a conversation index does not prove meeting or code
coverage.

### 4. Verify candidates at authority

For a request to recover a deployed artifact, first bind the named system and
the requested state (historical edition, used at a specific time, or current
deployment). A related design document is a candidate, not the recovered file.
Follow the project's artifact/deployment owner before selecting a similarly
named experiment. If runtime proof is accessible, obtain it before delivering;
an “unverified” disclaimer does not complete the lookup. If the user explicitly
wants a historical draft, return that edition without imposing a live check.

For an explicit request to reuse a historically successful method — the user
asks how something was done successfully before, or wants a proven approach
repeated — a navigation document, catalog entry, or index hit is only a
locator. Continue from it to the actual operable method (the steps or commands
that ran) and its outcome recorded at the time: success, failure, or
unconfirmed. Adopt a candidate as a historical success only after opening
both, and record the method, its recorded outcome, and current-environment
applicability differences (tooling, version, account, data shape) in the
existing adoption reason. When the old outcome cannot be read back — logs
gone, record expired — report the historical success as unverified rather
than claiming it, and continue with a currently verifiable authorized SOP
when one exists: an unreadable old log is not a hard blocker. Ordinary code
reuse, current-state checks, and simply locating an entry point carry no
success-evidence requirement.

Open promising candidates at their original path. Check:

For a visual artifact or a request to improve an older visual, follow
[visual-result reuse](references/visual-result-reuse.md) while inspecting candidates.
Compare the actual rendered editions as well as their source; preserve effective
visual decisions without importing superseded facts or inventing user style approval.

- **Match**: does it solve the same business problem, not merely share words?
- **Authority**: current implementation/SSOT beats a historical proposal;
  raw transcript proves what was said, not that it remains correct.
- **Freshness**: compare current Git HEAD, file mtime, decision date, and any
  superseded marker. Do not use an archive to overwrite current behavior.
- **Outcome evidence**: prefer code/tests/accepted deliverables and operating
  results over a process that merely looks complete.

**Dismissing a batch of hits is itself a claim.** When a carrier returns many
matches and you judge all of them irrelevant — "those are just the term being
quoted in documentation", "that is an unrelated module" — that judgement is a
finding you are about to report, not a filtering step you did on the way to one.
Open at least one hit per distinct shape you are dismissing, and say in the
receipt which shapes you ruled out and on what evidence. A carrier that returns
47 matches and contributes nothing to the answer is the same observation as a
carrier that returns nothing, and it deserves the same scepticism as any other
negative result: the run that produced it may be fine while your reading of it
is not.

### 5. Complete the reuse receipt

When an archived request contains an actual file read, first use
[`verify_artifact.py`](scripts/verify_artifact.py) to compare the **selected
deliverable**, not a nearby reference, against its correlated tool result:

```bash
uv run --no-project python scripts/verify_artifact.py \
  --candidate /tmp/agent-backup.zip --member skills/editor/SKILL.md \
  --archive /tmp/request.json.gz --read-path /agent/skills/editor/SKILL.md
```

The checker accepts JSON/gzip bundles with `request_id`, a timezone-qualified
`timestamp`, and `request.body.messages` in Anthropic tool-call format. Omit
`--member` for a plain file. Exit 0 means the candidate's bytes appeared in a
successful correlated `read` at the recorded time — byte-exact for raw-byte
readers (`read`/`read_file`), or, for Claude Code's `Read`, a line-numbered
result whose absolute row numbers provably span the whole file and reconstruct
it (a partial `offset`/`limit` read can never pass; the JSON's `match_basis`
says which proof held, and `rejected_read_reconstructions` counts numbered
reads that failed the coverage preconditions). 1 means no matching proof; 2
means invalid/ambiguous evidence. Path mentions, failed reads and related old
files do not pass. Other evidence formats remain supported by the
source-specific reader; do not convert an unsupported format into a negative
claim.

The archive must come from the verified system's source-specific reader or
observability tool. This check cannot authenticate an archive, decide which
system the user meant, or establish current deployment. It also does not prove
that every dependency was recovered. Preserve these distinctions in the handoff.
For artifact retrieval, record the selected artifact/member and its matching
evidence in the adoption reason. A receipt about a locator document alone does
not establish that the final artifact is correct — or, for a successful-method
request, that the located method actually succeeded.

Classify the items you actually inspected:

```bash
uv run --no-project python scripts/prior_work.py complete \
  --run <run_id> \
  --reuse '<candidate_id>=reuse unchanged because ...' \
  --adapt '<candidate_id>=adapt boundary X because ...' \
  --session-id "$CODEX_SESSION_ID"
```

Run `check --session-id "$CODEX_SESSION_ID"` immediately after `complete`.
When the requested work depends on this retrieval, verify the receipt before
starting that work. If the index returns no candidate but a required manual
route leads to the original record, open it and verify the result there. For
example, a meeting index can lead to a prior corrected transcript and its raw
version at one Git commit. Compare the same utterance and the recorded method,
then cite the exact source, method, and observed outcome in
`--manual-complete`. Record decisions for the run's actual candidates and
describe manually verified reuse and remaining coverage limits in the receipt.

If none qualify, use `--no-reuse-reason` with the verified mismatch. “No hits”
is not a reason; it is a retrieval observation and may require widening terms or
resolving a failed carrier. A zero-candidate required carrier cannot be
reported as "none exists" by paraphrase either. Check index provider coverage
and freshness, refine indexed terms, and report the remaining gap. Do not run
an unindexed whole-history label census.

**Returned results need inspection.** When a carrier reports
`result_count > 0` alongside `terms_passed: false`, expand those ranked results
before writing the receipt. Interpret that adapter field through the
[command-source contract](references/source-manifest.md#source-fields), not as
a literal-match, ranking-confidence or relevance verdict. Write the receipt only
after reading the results.

That requirement is about what the receipt must be able to show. A
`no_reuse_reason` has to point at named results and say why each one does not
solve this task — "I read these three and they cover a different system" is a
reason; "no record of the user discussing this" is not, when the carrier returned
twelve hits nobody opened. Pair this with the zero-candidate clause above: that
one governs a carrier that returned nothing, this one governs a carrier that
returned something you have not yet earned the right to dismiss. Both directions
have to close, or an unopened batch silently becomes an absence claim.

The completed receipt preserves `business_outcome` and `outcome_terms`; `check`
rejects legacy or hand-built receipts that omit either field. Receipt freshness
is bound to the definitions of **required** carriers. Editing an optional carrier
does not invalidate already verified required coverage; changing a required root,
route, mode, authority, or limit does. The full manifest hash remains provenance.
Between `retrieve` and `complete`, required Git-backed filesystem sources and
optional sources with a reuse/adapt/reject decision retain their search scope
and selected file bytes. An unrelated commit or a pure rebase
does not require retrieval again when those inputs agree. Changes within the
source's include/exclude scope (including new, deleted or unselected candidates),
working files, or ignore dependencies require another search. The CLI checks
this scope with ripgrep's glob rules; legacy runs retain the stricter HEAD and
mtime checks. Non-Git and command adapters do not acquire a Git scope proof.
This comparison completes the original retrieval; it does not continuously
refresh a completed receipt or exempt a new user requirement.
Gitlink changes do not qualify for this narrow rebinding proof.
If completion reports changed source evidence or scope, retrieve again for the
current requirement, inspect the affected results and complete the new run.
If a Git probe is temporarily unavailable, restore access and retry the same
`complete --run` command. No receipt is accepted while verification fails;
the retry still checks for scope changes. An unreadable directory or failed
history adapter remains unresolved, not evidence that no prior work exists.
Do not edit saved runs or old receipts to make stale evidence pass.
Then verify:

```bash
uv run --no-project python scripts/prior_work.py check \
  --session-id "$CODEX_SESSION_ID"
```

Only after this passes should substantial production begin. Cite adopted
candidate IDs in the implementation/plan so the receipt is connected to the
result instead of becoming ceremonial paperwork.

`check` accepting a receipt validates this session's searched sources,
classified candidates, and declaration contract. It does not prove an adopted
candidate's business success, or that a locator's target was actually read;
those remain the verification duties above.

### Inspect a saved run or receipt

For read-only diagnosis during an active requirement, set `SESSION_ID` to the
exact session from the hook and `STATE_FILE` to the single `run_path` printed
by `retrieve` or the receipt path reported by `check` or the hook. If `jq` is
available, print the identity and status fields directly:

```bash
jq -ces --arg session "$SESSION_ID" '
  if length == 1 and ($session | length > 0) and
     (.[0] | type == "object" and .session_id == $session and
      (.kind == "prior_work_retrieval_run" or .kind == "prior_work_retrieval_receipt"))
  then .[0] | {kind, session_id, run_id, requirement_id, required_sources_sha256, status}
  else error("Expected one prior-work record for this session")
  end
' "$STATE_FILE"
```

Otherwise, use the host's read-only file tool on that exact file and compare
its `session_id` before using the fields. Use `check` to decide whether the
receipt is valid for the active prompt. A saved `status: complete` describes
the receipt when it was written and can still fail the current check.

## Companion hooks

For standalone registration, install after the manifest is valid and the
self-test is green:

```bash
scripts/prior-work-retrieval.sh --selftest
scripts/prior-work-retrieval.sh --install
scripts/prior-work-retrieval.sh --check-install
```

`--check-install` compares the standalone handler entries and wrapper link. It
does not inspect a managed dispatcher's activation, selected rules or loaded
source. If the host already delegates this rule to a managed-hook owner, use
that owner's update and verification procedure instead of adding standalone
handlers. Confirm the active rule and source, then probe the affected behavior;
a missing/stale standalone result alone does not establish integration failure.

The versioned wrapper owns standalone hook launch and interpreter selection.
It resolves a direct Python interpreter and never enters a package-manager/cache
lifecycle. Keep the `uv run ... prior_work.py` commands above as explicit retrieval and
receipt operations, not as hook launchers.

The standalone installer adds the required handlers to both Claude and Codex
without replacing unrelated hooks:

- `UserPromptSubmit` creates a prompt-scoped requirement only for an explicit
  prior-work/reuse/history signal and injects the Skill route. The filters keep
  that signal from firing on things the user did not ask for:
  - **Not the user speaking.** Exclude internal templates (`You are a/an …`,
    `# Overview`), XML harness envelopes (`<agent-message …>`,
    `<task-notification …>`, `<system-reminder …>`), pasted transcript lines
    (`⏺ …`), and headless orchestrator envelopes whose first nonblank line matches
    `[<PREFIX>-ORCHESTRATOR EXECUTOR CONTRACT]` or
    `[<PREFIX>-ORCHESTRATOR REVIEW FEEDBACK / FOLLOW-UP | run=… worker=…]`.
    Start `<PREFIX>` with a letter. See [`NON_USER_PROMPT`](scripts/prior_work_hook.py) for exact matching.
  - **The executor cannot satisfy a gate.** A prompt that forbids reading
    skills or running the shell has removed the capabilities completing a
    receipt needs; gating it blocks work with no path to unblock. A prompt that
    says outright it is opting out of prior-work retrieval is honoured in the
    spellings people actually use (`Do NOT perform prior-work retrieval`,
    `opts out of prior-work retrieval`), not just `skip`/`disable`.
  - **Negated reuse.** “不要复用 X”, “别沿用”, `don't reuse` decide *against*
    prior work; dating something as old (“很久之前写的”) argues it is stale
    rather than asking to find it. Both are excised before matching, so a
    genuine ask in the same sentence still counts, while 别重复造轮子 /
    不希望你重新造 — which ask *for* reuse — keep arming.
  - **Hedge recall needs a distal referent.** 上次 / 好像是 / 我记得是 / 记不清
    arm only alongside a work noun carrying a distal or indefinite determiner
    (那个/某个/哪个 脚本), because 这个脚本 is the object in front of you — “这个
    脚本好像是死循环” is a bug report, not a recall. Bare `history` likewise
    needs a carrier (`conversation history`, not `git history`).
  - **A valid receipt already covers this session.** Hedge-phrased recall no
    longer mints a fresh requirement that strands the completed receipt. An
    explicit new prior-work ask still does.
  - **Current execution continuity.** Instructions such as `沿用当前 child`,
    continuing the current session, working directory, read-only scope or an
    explicitly timestamped current execution deadline do not request historical
    retrieval. Exclude only a complete list of execution
    objects; keep `沿用` when the same list also names a historical asset.
    Historical reuse requests elsewhere in the prompt still count.
  - **Fix recurring automation prompts at the source.** When a scheduled
    prompt you own repeatedly arms retrieval because `沿用` refers to current
    instructions or Skills and the prompt excludes old chats, inspect the
    emitted prompt and use `遵循`, `按` or a supported explicit opt-out where
    intended. In an isolated hook probe, verify that the revised prompt stays
    unarmed and that a genuine historical reuse request still arms. Keep broad
    natural-language regex exemptions out of the global classifier for this
    producer-specific fix.
  - **Current exact-candidate recheck.** When a recheck binds distinct full
    40-hex current and previously reviewed candidates, exclude only the local
    reuse of supplied passed checks, axes or evidence after confirming the
    relevant inputs unchanged. Missing bindings, ambiguous reuse and unguarded
    results remain armed; classify all remaining text normally so a mixed
    historical retrieval request still creates a requirement.

Run `scripts/prior_work.py audit` to see whether the gate is behaving: it
reports the trigger mix, the empty-gate rate (armed requirements that never
produced a receipt — the signature of gating something that cannot comply),
stranded receipts, non-user-input arms, and the matched token behind each
still-arming entry. `--json` for machine output. Judge the gate by that number,
not by whether its own tests pass.
- `PreToolUse` blocks substantial writes only when that explicit requirement
  has not finished enforcement and lacks a valid receipt. It never turns an ordinary write
  into a retrieval obligation. Read-only discovery and small mechanical edits
  remain available while a requirement is active.
- `Stop` validates an explicit requirement that has not finished enforcement. It never invents
  one from output length, code, tool use, or a generic production request.
  A successful validation ends this batch's enforcement scope while retaining
  the receipt; a later explicit retrieval request starts a new requirement.
  Until then, ordinary follow-ups and continuation wording do not automatically
  clear it; use the existing user opt-out for an explicit release.
- A standalone status prompt such as 「检查现状」or「查看进度」is a one-turn
  Stop exception for an existing requirement, bound to that prompt's `prompt_id`
  and status marker; `turn_id` alone is not a substitute. It does not satisfy or
  clear the retrieval obligation, and `PreToolUse` still blocks substantial
  writes. A non-status real user prompt or Stop consumes the exception. If either
  binding is missing or belongs to another turn, Stop fails closed, clears the
  stale exception and performs normal receipt validation; machine-generated
  envelopes neither consume nor extend it.

For a requirement incorrectly armed by current-execution continuity, the operator
can replay its original event after deploying the reviewed classifier correction.
Confirm through the execution owner that no prompt writer is active for that
target. Set `REQUIREMENT_ID` to the original exact id and `ORIGINAL_EVENT_JSON`
to the preserved original `UserPromptSubmit` event, then run:

```bash
scripts/prior-work-retrieval.sh --reclassify-requirement "$REQUIREMENT_ID" < "$ORIGINAL_EVENT_JSON"
```

This maintenance mode requires the original session, complete prompt hash,
requirement id and manifest to match the stored required state. It accepts only
the current-execution false-positive shape. It retires enforcement and records
the correction while preserving the original requirement; it creates neither an
opt-out nor a receipt. Missing or changed identity fails without changing state.
Ordinary follow-ups, including an ordinary replay of that prompt, never invoke
this correction.

An adapter that also corrects stale requirements created by its own automatic
messages uses its existing correction path. Bind the active requirement to the
exact session, manifest and complete prompt hash, and verify the original
prompt matches a known standalone payload. Verify that exact known messages
stay quiet, appended human history requests still arm, and prefix imitations or
mismatched requirement hashes cannot retire existing enforcement.

The companion hook migrates the narrower unversioned `recall-first-evidence` UserPromptSubmit
handler into this superset while leaving its script on disk for recovery. The
old trigger families (“我们之前”, “什么来着”, fuzzy memory) are regression tests.
Run the machine's profile-settings synchronizer after installation so every
Claude profile receives the main settings. Codex requires one human trust review
through `/hooks`; the installer never forges it.

The user can explicitly say not to search prior work for the current prompt.
That opt-out becomes prompt-scoped state, not an environment-variable bypass.
Recognized phrasings pair a refusal verb (不用/不要/不需要/跳过, or
skip/disable/opt out/do not perform) with a retrieval noun (查历史/历史检索/
prior-work/prior work/history retrieval) in the same breath. When that session
already has an active requirement, the human's standalone 「跳过流程」 /
「跳过一切流程」 / 「跳过所有流程」 also releases it. A trailing direct
artifact request such as 「给我 zip」 is accepted; every other continuation
fails closed. The hook reads the current requirement before accepting this
generic form: without an active requirement it creates no state; negations such
as 「不要跳过流程」, questions or discussion about whether to skip (including
「跳过流程？」 and 「跳过流程，是否合适？」), unrelated objects such as
「流程图」, peer/task envelopes and assistant transcripts do not match. This
releases only prior-work retrieval, never Git, PII, send, remote-machine or
other safety gates. A bare 「不需要检索」 still lacks the carrier phrase and
does not match.
Malformed/missing manifest or receipt state fails closed only at substantial
production; read-only investigation and a write targeting exactly the manifest
path remain possible so the agent can repair the gate without bypassing it.

## Search routing

| Need | Route |
|---|---|
| Known exact string, symbol, path in project code/docs | Filesystem carrier (`rg`), confined to that project; do not recursively grep conversation stores |
| Meaning remembered, wording changed | Declared semantic adapter (gbrain or indexed history recall), with provider scope and freshness checked first |
| Meaning remembered, platform may be Codex | `history_index.py recall --provider codex` when the index covers Codex; otherwise report the gap |
| Exact prior Claude tool/thinking/file-history evidence | Indexed candidate discovery, then the exact-session reader; if no candidate can be selected without a raw corpus scan, report unknown |
| Prior conversation evidence whose platform is unknown, plural, or not Claude | `local-conversation-history`; each provider is a separate store, so a Claude-only answer cannot support "we never discussed it" |
| Meeting decision or speaker claim | Project transcript carrier; open raw speaker turn |
| Archived WeChat text/voice transcription | Declared WeChat archive carrier |
| Live/latest WeChat | `read-wechat-messages`; record manual coverage |
| Current code behavior | Open implementation/tests at current Git revision |
| Work targets a remote box or a foreign checkout (deploy dir, upstream fork) | That repo's own `docs/`, `Makefile`, deploy README **first** — they are not manifest carriers, so record them as manual coverage; never reconstruct a build/deploy command the box already documents |

## Boundaries

- The manifest is explicit and versioned separately from mutable index state.
- Search results are hypotheses. The receipt records verification and reuse.
- Do not copy private project data into a public example or Skill fixture.
- Do not silently fall back from a failed required carrier. Record the gap.
- Keep formal read-only discovery available before a receipt: the owned Codex
  inventory in `--source codex --index-only` mode, UUID lookup, exact-session
  reader and this Skill's no-argument surface fingerprint. The hook validates
  the source-bound entry and supported arguments; an arbitrary script with the
  same filename, an unknown mode or an adjacent write does not acquire this exemption.
- External web research starts after local prior work, unless the user explicitly
  asks for current external facts or the local evidence cannot answer.
- This Skill is the workflow. Companion hooks may require a fresh receipt before
  `Write`/`Edit`; Stop may enforce that same existing obligation, but final-answer
  shape cannot create a new one. Hooks do not decide which candidate is good.

## Surface contract

First use in a session: run `python3 scripts/surface_version.py` once and note
the fingerprint — the sha256 of this skill's `scripts/**/*.py` code
surface. If it differs from the fingerprint you last saw for this skill, the
code changed under you: re-read this SKILL.md and the references from disk
before acting on in-context echoes of them. The fingerprint covers code only;
documentation edits do not change it.

## Maintainer verification

If a continuation surfaces `Receipt required-source contract is stale`, compare
the currently normalized required-source fingerprint with the receipt and check
`active_for_prompt` before choosing recovery. An active explicit retrieval with
required-source drift keeps its obligation. Complete it against the current
manifest. A completed obligation retired by a successful Stop stays retired
across ordinary continuations, including later manifest changes. A new explicit
history request arms its own requirement. Test these together by changing an
actual required source in an isolated manifest. A status-only exception must be
bound to its prompt identity and leave the write gate in force.

```bash
uv run --no-project python -m unittest discover -s tests -p 'test_*.py'
uv run --no-project python scripts/prior_work.py \
  --manifest tests/fixtures/manifest.json validate-manifest
scripts/prior-work-retrieval.sh --selftest
```

Regression cases must include the real failure families: cross-project rules not
loaded, existing provider contract ignored, old decision beating North Star,
artifact capability declared nonexistent, adjacent agent evidence missed, and
conversation/meeting/WeChat carrier gaps hidden by a global “searched” claim.
