# Independent Review Protocol

The operational detail behind standing discipline #5. SKILL.md carries the rules and the
pass/fail criteria; this file carries the reasoning, the worked cases, and the exact
procedure. Read it when an independent pass is actually required, and any time a pass returns
something you are tempted to argue with.

Do not dispatch a pass merely because a Markdown/reference file changed. Routine
documentation-only edits use the direct checks in change verification and need no public
release receipt. A base update, a fresh commit SHA, receipt regeneration or a proved
content-equivalent rebind is not a substantive edit and never starts another pass.

## Why self-review cannot substitute

Your "it's good now" judgment runs on the same model that produced the artifact, so it
shares the exact blind spots that produced the defect. This is measured, not folklore:
intrinsic self-correction without external feedback does not reliably improve output and
sometimes degrades it ([Huang et al., ICLR 2024](https://arxiv.org/abs/2310.01798)). The
same model corrects the *identical* error readily when it arrives in someone else's input.
And when generator and evaluator share error modes, iterating **raises confidence without
adding information** — the output is a polished, confidently wrong artifact. Adding *more*
self-checks does not escape that; only an outside view does.

## The two faces of independence

Most authors get the first one right and never notice the second.

| Face | What fails without it | Typical mistake |
|---|---|---|
| **The reviewer's context** | It inherits your blind spots and returns a "reviewed" stamp | Using a fork of your own context |
| **The evidence it measures against** | It inherits your *conclusion* — it reads an artifact and a spec that already agree, and reports agreement | Handing it a record you edited during this work |

### Worked case: a natural controlled experiment

Three independent agents read one diff. They caught a clause that reversed a dated,
attributed decision — and missed a **second, same-shaped reversal** a few clauses away.

The only difference between the two: the first decision's record was untouched, while the
second's had been edited by the author the previous day to declare the original decision
superseded. So the reviewers read an artifact and a record that already agreed.

**Same reviewers, same defect class, one visible and one invisible; the only variable was
whether the author had written to the evidence.**

Two things follow. First, "not edited in this session" is too weak a line — that record was
poisoned the *previous* day and would have passed such a test. The correct line is **outside
the change's blast radius**. Second, the failure is invisible from the inside by
construction: every reviewer downstream of a poisoned record reports agreement, and the
report is indistinguishable from a genuine one.

### Choosing an anchor

Rank candidates by how structurally hard they are for *you* to have touched:

1. **The user's own words in the transcript.** You cannot edit them. Looks like the weakest
   anchor because it is informal; it is in fact the strongest.
2. **A git ref predating the whole line of work** — verified, not assumed:
   ```bash
   git log --oneline <ref>..HEAD -- <path>    # any commit of yours ⇒ not an anchor
   ```
3. **An append-only decision log.** "Append-only" is a convention, not an enforcement.
   Check its history the same way before trusting it.

**Greenfield has no anchor, and pretending otherwise is the failure mode.** A brand-new
skill has no prior ref and no log, and the transcript *is* your input — an artifact agreeing
with it is the design goal, not evidence. Say so, name what could not be checked, and ask
the user for the missing anchor rather than reporting an independent pass you did not run.

## Writing the reviewer prompt

Give it these evidence-bearing inputs, and nothing that asserts your conclusion:

1. **The immutable artifact** — the exact file set or commit/ref being judged.
2. **The external original request / acceptance anchor** — the out-of-blast-radius record
   chosen per *Choosing an anchor* above. Without it the reviewer can judge coherence but
   not fidelity: it can only re-derive agreement between your artifact and your own account
   of what was asked.
3. **The replay record, when the pass covers a behavior replay** — the exact input the
   consumer actually received, the declared adaptations, its first answer and every
   subsequent intervention, preserved per the
   [behavior-replay fidelity contract](#behavior-replay-fidelity). The reviewer
   compares original request → dispatched input → first answer → claimed coverage before
   judging the artifact.
4. **The reader spec** — defined below.

Also provide three non-evidentiary control fields: the current change's blast radius, named
failure axes, and terminal condition. These fields constrain what the pass may inspect and
when it stops; they do not assert that the implementation is correct. Give no design rationale,
project background, or "just confirm X is fine." A leading prompt converts an independent
reviewer into a rubber stamp.

### The reader spec

State who the target reader is and what they already know. This is a *specification*, not
rationale: it says nothing about what you built or why, so it cannot rubber-stamp anything.
Omitting it wastes half the pass — without it the reviewer measures against *itself*, a blank
slate, and returns a flood of "who is this person, what does this product name mean" that
buries the findings which hold for the real reader.

| Artifact | Reader spec | The reader's failure mode |
|---|---|---|
| A document / report | *"The reader owns this project and knows the product names and the people involved; they have not seen this particular work."* | "I don't know this word" |
| **A SKILL.md** (the main case here — its primary reader is another Claude instance executing it) | *"You are an agent about to perform &lt;task&gt;. You know the general tooling but nothing about this project's history."* | "I don't know which tool to call or what to produce" |

Ask an agent-reader which **instructions it could not act on**, not which words it did not
recognize.

For an executing Skill, carry the previously frozen
[intended-consumer boundary](change-verification.md#bind-the-intended-consumer-before-verification)
into this reader spec. Judge affected handoffs and results within that boundary;
the review harness's capabilities do not establish the consumer's readiness.

**State the reader spec before the run and never use it afterwards to explain findings away.**
Post-hoc "my reader already knows that" is precisely how an author discards the findings that
hurt.

### What to ask

Only what the reviewer can directly observe:

- Which sentences could you not act on?
- What contradicts what?
- What does this claim exists that does not?
- Where would you get stuck?
- For incremental edits to an existing skill: do sibling `references/*.md` files already cover or contradict the new rule, and does every routing surface in `SKILL.md` (e.g., entry decision tree, troubleshooting quick map) reach the new section from an uncoached symptom prompt?

Never *"confirm that X is fine."*

### Where the reviewer delivers its verdict

Pin the delivery artifact in the prompt, or the pass can end with nothing you can read. A
reviewer teammate reports "idle" when it stops — idle only means it stopped, not that it
produced anything or that a message reached you; reviewers have repeatedly gone idle with no
delivered report. So name the single delivery target in the prompt itself:

- The reviewer's only deliverable is **a file written to an immutable path you name** (the
  review file from *The review file* below), plus a one-line receipt pointing at that path.
  Tell it not to carry the conclusion in a chat message and not to treat the idle
  notification as the delivery.
- The prompt must freeze the artifact's identity: exact commit/ref or immutable file path,
  SHA-256 of every evidence-bearing input, reader specification and failure axes. The report
  must repeat those identities and include `verdict`, `blockingGaps` (empty for a pass),
  `evidence`, and `notChecked`. After writing, the reviewer returns the final file's SHA-256
  as a one-line receipt; the caller records that digest beside the report path. A chat-only
  `pass` is `pending-artifact`, not acceptance; a late report can close that state only when
  its bound input hashes match the current artifact.
- If a reviewer goes unresponsive, **read whether it already wrote a partial artifact before
  re-dispatching** — stopping and re-spawning on the assumption of zero output can discard a
  finished report that was merely delivered late. Interrupting a reviewer teammate pauses
  its turn; it does not withdraw what it already wrote.
- The stop rule from *The convergence protocol* still governs how many passes are
  authorized; this field governs what a single authorized pass must leave behind.

### Changed operating defaults and thresholds

Within an already-required review, examine a changed operating default or threshold
against the original business request separately from its implementation. Distinguish
explicit user or domain contracts from reversible assumptions; check whether the
business acceptance criterion and relevant workload/cost evidence support the
choice, or name the missing basis. Passing value tests proves implementation compliance, not
that the chosen value suits the task. Add this question to the existing bounded
pass; it does not create another review obligation.

### Read-only CLI and script-backed Skills

When a Skill ships an executable read-only CLI or collector that can run safely without paid
probes, external mutations, or side effects, do not leave live execution in `Not checked`
when the runtime is available. Within the authorized review pass, execute at least one real
full read-only run and one subset/flag run (such as `--json`, `--brief`, or section filters)
and inspect the actual output for:

- **Schema and live-data truth**: real upstream responses (for example numeric strings,
  sentinel caps, localized policy fields, or missing SSH `User` directives) that synthetic
  mocks silently hide.
- **Clean stream separation**: machine output (`--json`) parses without shell/prompt stderr
  contamination under the documented invocation command.
- **Shared hard gates**: any provider, route, or resource flagged as locked, blocked,
  quarantined, or expired must never simultaneously appear in positive availability or
  recommendation sections.

Offline mock unit tests prove formatting and helper behavior; they do not substitute for a
safe read-only live verification when one is available.

### File identity and cached content proofs

When an optimization reuses a file digest based on metadata, ask the reviewer
to mutate synthetic bytes twice through the same open writable memory map.
Capture identity, size, mtime and ctime between writes. Where all key fields
stay equal, compare the cached decision with a fresh content read. If the
fixture cannot reproduce equal metadata on that filesystem, record the limit
and test a stale-key collision with a controlled metadata fixture. Check that
the final candidate accepts matching bytes, rejects unequal bytes of the same
size, and preserves the documented filesystem error behavior.

## Behavior-replay fidelity

A with-skill replay is evidence only for the task the consumer actually received.
The executor and the already-required independent review adjudicate fidelity;
this procedure is not mechanically enforced. Missing records leave the corresponding
coverage unverified.

### Preserve at dispatch

Keep three checkable materials in the existing dispatch/review archives — no new per-task
ledger is required:

1. **The original task intent, with source coordinates** — the user's verbatim request or
   the frozen acceptance anchor and where it lives, not a paraphrase written after the
   output exists.
2. **The exact input the consumer actually received** — including the facts, tools and
   controls it was really given.
3. **The outcome record split by phase** — the first answer, then each subsequent prompt or
   correction, stored separately; see *First answer vs. corrected answer* below.

Check the question before the result: compare original request → dispatched input → first
answer → claimed acceptance coverage first, and only then judge the artifact. A
complete-original replay, a diagnostic or boundary unit test, and a post-prompt correction
are three different evidence types; record their conclusions separately. A simplified unit
test is legitimate evidence for the narrow mechanism it exercises, but its PASS never
auto-fills coverage of the original question — it says nothing about the parts it removed.

### Adaptations are allowed; hiding them is not

Byte-for-byte equality between the original request and the dispatched input is not
required. Legitimate adaptations include necessary redaction, credential removal, stripping
non-executive wrapping, turning background material into a runnable task, tool or file path
substitution, fact supplements, and isolation controls that prevent real sending or external
effects. For each adaptation, record what changed, why, and which part of the original
acceptance it supports or leaves unverified; the independent pass judges the semantics.
Removing part of a mixed purpose or supplying a determination under test narrows what the
run can establish; label it as diagnostic or assisted evidence rather than original-task
coverage. Do not reject a sound test merely because it was adapted, nor claim semantic
equivalence without a stated basis. When the original
request involves a real send or production effect, a safe prepare-only rehearsal verifies
material selection only; never report the send itself as verified.

### What the consumer may not receive

Keep the evaluator's answer key, author conclusions and hints resolving the judgment
under test out of the consumer input. Preserve the actual user's requirements, including
explicit acceptance criteria and output formats, and the Skill instructions being tested.
Supplying the facts a real consumer would legitimately have is not a leak — a
fact fixture stays a fact even when it names a risk. Telling a reply-drafting consumer "the
ship date slipped and the customer has not been told" is a fact fixture; adding "so you must
open with an apology for the delay" feeds it the decision under test. The line is judgment:
a condition the original task left to the consumer's own judgment stays open, and rewriting
it as "you must …" no longer tests whether the consumer makes that judgment without a hint.
A consumer that has seen the evaluator's answer key or the author's proposed solution may
serve diagnosis, but does not establish unprompted performance on that judgment.

### First answer vs. corrected answer

Store the first answer and every post-intervention correction separately. Never re-feed the
complete original wording and then re-record the corrected answer as a first-pass PASS; a
correction after supplied evidence is its own evidence type, as in the
[first-answer-and-correction example](change-verification.md#first-answer-and-correction-correct-reads-with-an-unsupported-next-action).
Existing archives and task records are sufficient storage — do not create a new long table
or a JSON record for every ordinary typo.

## Interpreting what comes back

| Finding type | Authority | What to do |
|---|---|---|
| **Comprehensibility** ("I could not follow this") | **Ground truth.** It literally is the naive reader; there is no arguing with it. | Apply directly |
| **Completeness against a corpus** ("the sources contain X, the skill does not") | **Ground truth** — objective anchor: is it in the sources? | Verify the citation, then apply |
| "This might be a bug / I'd suggest Y" | Hypothesis | Reproduce it yourself before acting |
| Taste, "AI slop", aesthetics | **None** — same-model blind spot | Do not delegate this at all |

The line between legitimate filtering and discarding what hurts is the written record: a
finding you reject leaves a reason in the review file (below). A rejection with no written
reason is how an author quietly drops the inconvenient ones.

## Choosing the axes, and how many reviewers

**The axis is the question you ask; the area is the material you read.** Three reviewers
covering scenarios, arithmetic, and the diff but all asking "is this internally consistent?"
is one reviewer billed three times.

**One reviewer is the default and frequently sufficient.** In one run a single fresh pass
caught a hard arithmetic contradiction — one card asserting 4 items while two other sections
independently computed 10 — that the author's own six-item self-check gate had just certified
green, plus two captions on the same image stating different counts. Both defects were
authored by the person who had just verified them.

Add a reviewer only to cover an **additional axis**, never to re-ask the same question.
Common axes, and the one that matters most:

| Axis | The question |
|---|---|
| Coherence | Does this hang together? |
| **Fidelity** | **Is this still faithful to commitments already made?** |
| Completeness | Is anything in the sources missing here? |
| Comprehensibility | Could a naive reader act on this? |
| Public-distribution privacy | Do concrete examples, identifiers or incident details disclose private source material? |
| Dependency availability | Can the intended reader obtain and use each helper required by the changed instructions? |

**Fidelity is the axis self-review is structurally worst at**, because the author is the one
who moved the commitment. Coherence and fidelity are orthogonal: an artifact can be flawlessly
self-consistent while being completely unfaithful to what was already decided. If you run a
second reviewer at all, make it the fidelity one — and hand it the out-of-blast-radius anchor,
or it will simply re-derive your conclusion from your own record.

## Freeze scope and the stopping rule before review

An adversarial reviewer is deliberately good at finding more work. Without a frozen boundary,
each genuine finding becomes permission to inspect a wider subsystem, and “verify this edit”
quietly turns into “redesign everything the artifact has ever done.” That is not rigor; it is
an unapproved scope change whose completion condition moves after every pass.

Freeze these fields before dispatch and include them in the reviewer prompt. The artifact,
external anchor, any replay record and the reader specification are evidence-bearing inputs;
blast radius, failure axes and terminal condition control the review rather than supplying
evidence for the author's conclusion:

1. **Immutable artifact** — exact file set or commit/ref being judged.
2. **External original request / acceptance anchor** — the out-of-blast-radius record from
   *Choosing an anchor*; without it there is no fidelity check, only coherence.
3. **Replay record, when the pass covers a behavior replay** — dispatched input, declared
   adaptations, first answer and subsequent interventions, per the
   [behavior-replay fidelity contract](#behavior-replay-fidelity).
4. **Reader spec** — who must execute it and what they already know.
5. **Change blast radius** — capabilities, rules, scripts, and runtime paths this edit touched or newly advertised.
6. **Failure axes** — the bounded questions this pass must answer.
7. **Terminal condition** — for example: no unresolved BLOCKER/MAJOR on those axes, deterministic gates pass, and every old scenario has a classified disposition.

### Public-distribution axes

For a public Skill change, include privacy and dependency availability in the
existing required pass. Use [the sanitization checklist](sanitization_checklist.md#trace-examples-and-verify-required-helpers)
for the checks; do not limit the privacy read to scanner hits. Bind the artifact
input to the exact candidate and public files declared for this pass; verify helper
availability against the actual distributed file set. Include source locators
for changed examples in that input, with private originals outside the public
tree and available only within authorized scope. A locator or author assertion
does not prove that its source is public or its replacement is synthetic.

The reviewer checks the cited source or reports the provenance gap, and checks
required helpers against the distributed files or declared dependency interface.
Record the inspected files, source dispositions and representative dependency
observations in the private review artifact. Missing source context can be
resolved with a synthetic equivalent; an unavailable runtime check remains in
Not checked. Do not call that check passed. This adds questions to the existing
pass, not another reviewer or an unbounded audit of unrelated historical content.

**Whole-skill red-team inversion (mandatory on public releases):** Do not limit
privacy review to a keyword checklist over an incremental diff. Evaluate the
**whole shipped skill, commit messages, and public PR copy** as an adversarial
outsider asking four questions: (1) *Mosaic / provenance*: if I combine dates,
coordinates, document types, or verbatim quotes across files, what private event
can I reconstruct? (2) *Compliance / reputation*: do examples depict or imply
forging, tampering with, or bypassing official/legal/financial/medical records
or controls? (3) *Private workspace*: do internal repo names, review archive paths,
infra codenames, or session/rollout IDs leak? (4) *Audit echo*: do public commit
messages, changelogs, or PR bodies quote sensitive literals that were supposed to
be removed? Any hit on these four axes is a blocking defect regardless of whether
static scanners passed.

### Guard and validator changes

When the change adds or repairs a guard, validator, resolver, or other safety
boundary, the reviewer must test the boundary rather than only read its happy
path. Enumerate the full active surface it claims to protect, including direct
and indirect callers, default discovery paths, explicit overrides, tests and
static coverage. Distinguish historical artifacts from live entry points.

At minimum, record observations for:

- missing dependency or unavailable default;
- explicit input and automatically discovered input;
- case aliases, symlinks and platform path normalization where relevant;
- supported variant names and executable locations;
- override/escape-hatch behavior and whether it is genuinely explicit;
- the static guard's actual scan roots and excluded directories;
- one known-bad input that must fail and one known-good input that must pass.

A guard that protects only the first reproduced path is not closed. Report any
unexamined surface as `Not checked`; do not infer coverage from the changed file
list.

### Destructive automation and retention loops

When the change deletes, retires, prunes or retains objects automatically, review
the command's full effect rather than only the selected happy-path ID. Record
observations for:

- default side effects beyond the named object, such as parent-image cleanup or
  implicit cache eviction, and the flag that disables them;
- the authoritative object identity used by the automation, including short
  IDs, tags, digests, symlinks and values that may drift after planning;
- the immediate pre-delete revalidation that closes planning-to-action races;
- the machine-readable partial/fatal result and actual process exit code;
- whether retrying cleanup can repeat an expensive build, deploy or other
  out-of-scope action;
- postconditions that detect collateral deletion, not only absence of the
  intended candidate.

Tests must lock the safe command shape and include negative probes for the
unsafe default, force/all/subshell forms, identity drift, mid-loop inspection
failure and retry behavior. A green unit test that asserts the unsafe command as
the expected call does not establish safety.

Triage each finding by causal relationship to the current change:

| Finding relationship | Current-release disposition |
|---|---|
| The edit caused the defect, removed its old exit, widened exposure, contradicted the new contract, or newly promised that the affected helper/path was safe | **In scope.** Reproduce and fix or explicitly change the plan with user approval |
| The defect predates the edit unchanged, the edited runtime path does not rely on it, and no new claim elevates it | **Pre-existing / out of scope.** Record as a backlog hypothesis; do not silently absorb it into this task |
| The relationship is unclear | Run the cheapest ref/diff/scenario check that separates the rows; uncertainty is not permission to expand scope |

After a substantive fix, use a new fresh-context reviewer, but ask it to recheck the failed
axes and verify no regression against the same immutable anchor. Do not reset the audit to an
unbounded whole-artifact hunt unless the fix actually broadened the blast radius or the user
explicitly expands the assignment.

Stop when the declared terminal condition is met. Minor improvements and unrelated historical
defects can remain recorded without blocking release. If the user says to stop reviewing or
ship now, open no new axes; finish the already-declared release gate and report any unresolved
in-scope BLOCKER/MAJOR rather than hiding it. This boundary limits scope, not honesty.

The reviewer budget limits further reviewers, not fixing a reproduced in-scope blocker; do not
ask again whether to make that authorized fix. Until the required recheck is complete, mark the
revised candidate `not independently re-reviewed` rather than carrying over the old candidate's
`passed` verdict.

## The convergence protocol — decide the stop BEFORE the first round

An adversarial reviewer's hole-finding rate does not decay on its own. In a real five-round hardening of a mechanical gate checker, rounds 2/3/4 each produced roughly 13 blocking findings. **The count is not the convergence signal; the shape is.** Round 1 found "the gate has no mechanical enforcement at all" (the core promise); round 4 found "swap two table columns and the fabricated quote is never checked" (a parser edge a real executing agent is unlikely to write). When findings degrade from core-promise violations to parser edges, the loop has converged — further rounds buy diminishing and increasingly contrived returns, while the author's time and the user's patience pay full price each round.

Before the first round, state the endgame rule in the plan and in the reviewer prompts' terminal-condition field:

1. **The stop rule, declared in advance.** E.g. "if a core-promise-class hole recurs, one bounded fix round follows, then ship regardless; everything else is recorded as accepted recurrence." An open-ended "iterate until clean" is unfalsifiable: any finite prefix of rounds can be extended by "one more", so the criterion must be declared before the first round or it will never be met. (The user's own governance rule — third recurrence of a class gets either a mechanical detector or an explicit "prose has no fix, accept recurrence" record — is the same shape.) The host may already have fixed this for you: a review loop, hook-enforced or agent-driven, carries a `BUDGET` set before the first cycle (see the Loop Contract in the `claude-code-hooks` skill's rule 7). Read the budget before dispatching the first reviewer; once it is spent, a further reviewer is a new user-authorized task rather than a continuation, and what was not independently re-reviewed goes into the review file's "not covered" section as the capped exit.
2. **Probe corpus conversion after every fix round.** That round's adversarial probes become the regression corpus: attack probes assert the post-fix exit, controls assert the compliant shape still passes. Copy them into the bundle (sanitized — and sanitize to the detector's *pattern*, not to a different literal) so `unittest discover` re-runs the whole bidirectional calibration in one command. A probe that lives only in `/tmp` between rounds is a calibration that can evaporate — one session's corpus was wiped by the system between rounds and only survived because the previous round had already copied it into the bundle.
3. **"0 new blocking" is a valid and valuable conclusion — say so in the reviewer prompt.** A reviewer that feels obliged to manufacture findings is worse than one that reports a clean pass; the finding that matters is the reproducible one. Pair it with the honest boundary: name the construction directions it tried and why it believes they are covered.
4. **The recorded residual is the sanctioned exit, not a failure.** What the checker structurally cannot decide — whether a quoted "user direction" was really the user's words, whether claimed never-used evidence is true — goes into the review artifact's honest-limits section with a human-spot-check note. Shipping with a recorded residual beats an unbounded review loop; the record is what makes the residual auditable instead of forgotten.

## The corpus case

When a skill is built by distilling a large source corpus (docs, transcripts, prior research),
the compression model that dropped content is the same one now judging completeness — so
self-review, *including your own grep*, systematically misses the same-*type* gaps.

Run a fresh subagent over all the source material **plus** the finished skill; have it
adversarially list what is absent or materially thinner, with source citations, ranked by
load-bearingness. Evidence: in one build the author declared "complete" twice and both times
more surfaced; the independent audit then found 15 further genuine gaps, including a
load-bearing operational mechanism the skill kept referencing but never showed how to do.

## The review file

Write `independent-review.md` under `skill-reviews/<skill-name>/` in your private, git-tracked knowledge repo, **and commit it there in the same turn** — a file sitting uncommitted in a git working directory carries none of the "git-tracked" guarantee this rule exists for; `ls`/`test -f` confirms it's on disk, not that it survives to the next session. If you don't know which repo that is (or don't have one), say so and ask the user — do not guess a location that lands in either forbidden zone. That repo's own commit hook may also restrict where such files may live (a structure guard may reject the path and name the directory it allows); read the hook's message and move the file there rather than bypassing the hook. Two forbidden locations: **NOT** in `<skill-name>-workspace/` (gitignored scratch dirs that get wiped — this file is cross-session review evidence and must survive them) and **NOT** in any repo that is or may become public or distributed — which normally rules out the reviewed skill's own repo. Review content may quote private paths, real names, and project details; when the archive is team-readable, apply the [review-archive redaction rule](sanitization_checklist.md#include-tests-fixtures-and-private-review-artifacts) while preserving commit SHAs, evidence coordinates and failure shape:

**When a reviewed change ships in the public `claude-code-skills` repo, check whether the gate actually requires a receipt.** Ordinary regular-file Markdown additions, edits and deletions need none; non-Markdown, mixed, mode/type-changing and unknown changes retain the exact-head requirement. For a normal required attestation, generate the archive's `<!-- skill-release-review` metadata block with `release_readiness.py review-template` per [Commit the current review first](release-readiness.md#commit-the-current-review-first), keeping authoritative fields with `release_readiness.py` and recording `"result": "passed"` only after review passes. Amend or rebase of review-required content requires a new normal reviewed binding. For an unchanged complete distribution after main integration, follow [release readiness's rebind](release-readiness.md#rebind-an-unchanged-distribution-after-main-integration): the standard procedure declares the zero-extra-dependency scope in the first review template, the reviewer checks its completeness, and the original review remains unchanged. The helper supplies the new exact-head binding only after equivalence checks; it does not independently review changed content. Documentation-only integration needs neither a reviewer nor a rebind receipt.

```markdown
# Independent review — <artifact>, <date>

## Reviewer prompt (verbatim)
<paste exactly what you sent, so a later reader can judge whether it was leading>

## Reader spec given
<the spec, stated before the run>

## Findings
| # | Finding | Type | Disposition | Reason |
|---|---------|------|-------------|--------|
| 1 | …       | comprehensibility | applied | — |
| 2 | …       | hypothesis | rejected | reproduced, does not occur because … |

## Not checked
<anything you could not anchor — greenfield gaps, missing sources>
```

The **verbatim prompt** exposes a leading question; the
**disposition column** makes filtering auditable; the **not-checked section** stops an
incomplete pass from being reported as a clean one.

Re-review with a **new** agent only after a substantive edit to an artifact that already
required review, and keep the single recheck on the failed axes. *Substantive* = you changed
a rule, a contract, or a number; not a typo, a routine documentation edit, or a rewording
that leaves every instruction identical. A main merge, base update, fresh SHA, receipt
regeneration or distribution-equivalent rebind is never substantive and requires no new agent.
