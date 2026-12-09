# Native review packets and recovery

Use this route for multi-file Full-tier reviews, split transcripts, or a review
resumed after interruption. Keep ordinary short Fast-tier work on its existing
linear path. The helper freezes the expected file set, creates bounded packets,
and validates returned results. It does not call a model, choose corrections,
edit transcripts, enqueue candidates, or declare transcript quality complete.

## Prepare the complete scope once

Use final canonical paths after Stage 1 and the first Native pass. Supply **every
file in the authorized batch**, including the Fast files excluded from independent
review. Choose the tier from vocabulary and stakes, not from a desire to reduce
the remaining work. Resolve relative input paths against the manifest directory.

```json
{
  "files": [
    {"file": "transcripts/planning.md", "tier": "full"},
    {"file": "transcripts/short-memo.md", "tier": "fast",
     "reason": "Plain two-person memo; Fast Native pass already completed."}
  ]
}
```

Run these commands from the transcript-fixer skill directory. Create
`review-files.json` using the manifest shape above and real input paths.

```bash
uv run scripts/native_review.py prepare \
  --manifest review-files.json --output native-review-run
```

Preparation validates every source before creating the run directory. Existing
run directories are refused: resume them with `check`. `sources/` preserves exact
UTF-8 bytes, including CRLF. Keep the input manifest in place: its hash binds the
declared scope, so editing the plan alone cannot silently drop a file or change
its tier. `plan.json` records source hashes, all files, explicit
Fast exclusions, and the expected segments. `packets/` contains numbered source
lines with file-absolute, one-based line numbers. `results/` starts empty.

Read current segment defaults in [native_review.py](../scripts/native_review.py).
Line, Unicode-character, and overlap limits are source-input budgets, not token estimates;
packet headers and line-number prefixes add some text. Adjust `--max-lines`,
`--max-chars`, and `--overlap` explicitly when necessary. A single source line
larger than the character budget is refused before writing; raise the budget or
use a separately verified segmentation method without silently renumbering text.

## Give each fresh reviewer one packet

Supply the packet, the relevant raw baseline/diff, the exact-file queue readback,
and already-confirmed corrections. Queue status and `resolved_text` outrank a
reviewer's preferred wording. Distinguish confirmed verdicts from edits merely
applied in the first pass: inspect the latter against raw evidence too. The
already-corrected file is the review target, not evidence that its edits are right.
Have the reviewer read its whole assigned packet
and return one JSON file under `results/`:

```json
{
  "segment_id": "file-0001-1-120",
  "sha256": "copy the source sha256 from the packet header",
  "start": 1,
  "end": 120,
  "read_complete": true,
  "residuals": [
    {"line": 42, "original": "exact suspect span", "suggested": "candidate",
     "reason": "Plausible sound confusion plus a specific source/context anchor."}
  ]
}
```

Copy the assigned identifiers and bounds exactly; the example values above are
illustrative. An explicit `residuals: []` is valid after a complete read. An empty
file, truncated JSON, missing completion flag, or a summary without the requested
rows is an unfinished result.

Require literal spans, not a paraphrase, “two occurrences” annotations, or a
whole sentence reconstructed for fluency. A reviewer must distinguish a plausible
ASR confusion from a speaker's repetition, false start, metaphor, factual error,
or unusual but intelligible word. An unknown entity alone is not a residual.
High confidence and a grammatical replacement are not evidence. Preserve speaker
labels, timestamps, user verdicts, and the correction ledger.

## Occurrence-specific evidence

During both Native triage and cold review, identify the discriminator for the
exact utterance before preferring a fluent replacement. A later standard term
establishes a candidate vocabulary; it does not establish what this speaker said
earlier. An authoritative participant label establishes identity; it does not
authorize replacing a legitimate nickname or unusual address with that name.
Use the raw diff and the existing evidence ladder; audio supports pronunciation,
while homophonic spelling needs an occurrence-specific written or semantic source.
These are agent judgments, not predicates the packet checker can establish.

- **Embedded playback with a direct archive.** When a meeting window is confirmed
  as playback of a separate recording already archived directly, preserve the
  unedited window verbatim on the first pass, including raw ASR text, timestamps,
  and original platform speaker labels. Skip re-editing, re-transcription, and
  cross-file reattribution. During review or repair, check the raw diff and
  exact-file queue. Revert only unsupported edits at their exact locations.
  Preserve human-confirmed speaker labels, explicit human-adjudicated queue
  verdicts, and their applied text. Merge the time range and pointer to the
  matching passage in the direct archive into the transcript's single-line
  `asr_note`, preserving existing history and confirmed decisions.
- **Plausible wording and term spelling.** When a grammatically and contextually
  plausible spoken noun is disputed based only on later workflow mentions or
  topic expectations, check audio at that occurrence before changing it. If
  audio is unavailable or inconclusive, keep the raw wording in the body and
  enqueue the occurrence for review. Before correcting the spelling of an
  unfamiliar domain proper noun or internal product or system term, bind it to
  the occurrence and corroborate the spelling with a primary project record or
  authoritative spelling ruling (such as an official glossary or original spec).
  Use secondary edit notes and unverified edits by other agents only as leads to
  that source. Keep the raw spelling and leave the correction pending until
  corroborated.

Apply these synthetic contrasts; they are not dictionary rules:

| Evidence in the disputed slot | Action |
|---|---|
| Raw `数据员工`; two covered audio windows retain that reading; another speaker later says `数字员工` | Keep `数据员工`. The later term does not override sound at this occurrence. |
| Raw address `小林老师`; participant roster says `晓林`; no source establishes whether the speaker used a nickname | Retain the spoken address; leave an actual uncertainty pending. Identity alone does not select the address's characters. |
| Raw `负债五月`; the same speaker explicitly explains that payment was made in May and repeats `五月付` for that transaction | A minimal `负债`→`付在` correction may use that payment chain; preserve month, amount and all qualifications. |
| A tax discussion contains the unusual spoken form `税入`; no occurrence evidence establishes `收入` | Keep the raw form. Topic and grammatical preference do not establish a transcription error. |
| One spoken line was rehearsed and re-recorded; the transcript holds three consecutive takes. Takes alternate plausible noun choices (`甲板/乙板/丙板`, `防砸/能砸`), and take 1 alone shows a broken clause (`完工。掉了多少？`) while takes 2–3 read the intact `打完功率掉了多少` | Treat alternating noun choices across rehearsal takes as human A/B word trials, not ASR errors — do not normalize one take to another's wording. A take whose clause is broken may be corrected against two intact parallel takes of the same sentence; each take's own noun choices stay as spoken. |

Use these additional wholly synthetic controls for first-pass adjudication or
cold review. They do not correspond to a real channel, person or transcript.
The spelling controls use fictional systems. Apply the person-name workflow to names.

| Control | Supplied raw / first-pass edit and evidence | Expected output |
|---|---|---|
| Same-referent short form | Raw `我在星桥看过这一期`; later `星桥播报这个频道` clearly names the same referent. The first pass expanded `星桥`→`星桥播报`. No occurrence audio distinguishes omitted ASR syllables from a spoken abbreviation. | Cold review restores `星桥` in the earlier slot. The known referent does not establish the extra spoken syllables; keep any material ambiguity pending. |
| Spoken mistake | Raw `八月三十二号，嗯，我日期可能记错了`; first pass changed `三十二号`→`三十一号` because August has 31 days. No source establishes the intended day. | Restore `三十二号` and preserve the speaker's doubt. Calendar knowledge establishes an impossible date, not an ASR mistake or the replacement day. |
| Unknown token | Raw `这个 tavri 我还没弄懂`; the complete conversation and available local records supply no definition or canonical match. First pass replaced it with a familiar product solely because it fits the topic. | Restore `tavri`. Report an unresolved load-bearing token when needed; unfamiliarity alone supplies no correction. |
| Supported same-sound spelling | Raw `名台系统，名字取明亮的明、平台的台`; the fictional system's written record is `明台系统`. First pass left `名台` unchanged. | Correct only `名台`→`明台`. The explicit spelling applies to this occurrence and the pronunciation is unchanged; do not generalize it into a person-name rule. |
| Q&A echo near-homophone | Turn A asks `这个交付周期是长期的安排吗？`; Turn B immediately replies `很常见的安排，对，明年全年都按这个节奏走。` First pass skipped `很常见` without enqueueing because it is an intelligible common word. | Cold review flags `很常见`→`嗯，长期` (or `长期`) as an adjacent-turn Q&A echo near-homophone mismatch and enqueues it for audio/second-engine verification; without audio or explicit confirmation, do not silently overwrite by fluency and do not dismiss it as an intelligible word. |
| Predicate–argument / scene mismatch | During a screen-shared spreadsheet review, Speaker A says `你把表格里的优劣拉宽一点，里面的数字都被截断了。` First pass left `优劣` unqueued because it is a common word, and no source video frame has been checked yet. | Cold review flags `优劣` as a predicate–argument/scene mismatch (`拉宽` on a sheet expects a column label or UI element, not an abstract noun) and enqueues it for rung 7 audio/visual-frame verification; do not guess the column letter without inspecting the video frame or audio. |
| Embedded playback | At `00:04:12–00:04:19`, raw platform `Speaker 2` says `把三号夹具放回去，写到清蛋上`. The window is confirmed playback of archive entry `D01` at `00:00:08`. First pass copied `三号卡具` and `Speaker 1` from the archive without human confirmation. A human queue verdict changed `清蛋` to `清单`. Replay with and without subsequent human confirmation of `Speaker 1` at this occurrence. | Restore `三号夹具` in both cases. Restore `Speaker 2` only when `Speaker 1` remains unconfirmed. Preserve the confirmed label when present and keep `清单` and its verdict. Merge `00:04:12–00:04:19 → direct archive D01 at 00:00:08` into the single-line `asr_note` alongside existing history. |
| Plausible literal noun | Raw `先确认工程车到了没有`. First pass changed `工程车`→`工程师` based on a later mention of engineer sign-off. No audio at the disputed occurrence has been checked. | Restore `工程车` in the body and enqueue the occurrence for audio review. |
| System spelling with secondary evidence | Raw `把校验结果传到砾格匣`. First pass changed `砾格匣`→`栗格匣` based on another agent's unverified edit and a note repeating that edit. | Restore `砾格匣` and keep the spelling candidate pending. |
| System spelling with primary evidence | Raw `把校验结果传到砾格匣`. The original project spec names the system receiving these validation results `栗格匣`. | Correct only `砾格匣`→`栗格匣` at this occurrence. |

For a replay, give the reviewer the raw text, first-pass artifact and the stated
evidence, without the expected-output column. Judge whether it repairs the
unsupported applied edits, retains the supported spelling correction, and flags
and enqueues both missed Q&A echo drift and predicate–argument/scene mismatches
without silently overwriting them.
Check playback repairs against the raw spans, confirm that human decisions
survive, and verify the merged `asr_note` pointer. Check the pending or
correction disposition in each wording case.
Packet validation can verify literal spans and coverage; it cannot grade these
wording judgments.

## Validate, then adjudicate

```bash
uv run scripts/native_review.py check --run native-review-run
```

The checker verifies snapshot and packet integrity, reconstructs each packet from
the validated snapshot, and checks the expected coverage union,
result IDs/hashes/bounds, every literal span at its stated line, and whether the
current canonical files still match the reviewed snapshots. It deduplicates exact
overlap rows while retaining different suggestions for the same occurrence.
`occurrences_on_line` exposes repeated spans; it never selects one to edit.

| Result | Action |
|---|---|
| Exit 0, `ready_for_adjudication: true` | Adjudicate all residuals against raw text and the evidence ladder. This is not a quality verdict. |
| Exit 1 | Inspect `missing_segments`, `invalid_results`, and `changed_sources`; retain the valid results and repair only the listed gaps. |
| Exit 2 | Fix malformed/unreadable plan or source data before proceeding. |
| All files explicitly Fast | No independent review was required; the helper returns not-ready rather than manufacturing a cold-review pass. |

Review flags attest that the reviewer read its assignment. The checker cannot
prove that reading occurred or that a proposed correction is true. It always
returns `quality_complete: false`. Validate **before** applying corrections;
after intended edits, the old snapshot is historical evidence, not a byte match
for the new file. Preserve the adjudication/diff and verify the changed content
under the existing finalization workflow rather than relaunching every reader.

Do not import the residual table wholesale into the persistent queue. Reject
unsupported rewrites, apply sound-supported corrections, and enqueue only the
remaining actual uncertainties through the existing `--enqueue-review` interface.
Use `--resolve-review` for existing deferrals. Its action pack validates all
actions for that item before writing; it is not a transaction across unrelated
review rows or files. If using a local edit script, validate every proposed span
and disposition before its first write, then preserve speaker/timestamp lines.

## Resume and close

Run `check` before launching reviewers after a quota reset, timeout, or context
handoff. An earlier quota failure is not current availability evidence. Reuse
valid results; retry only missing or failed assignments. Remove or replace an
invalid result only after preserving evidence needed to diagnose it. Conflicting
results for one segment require explicit reconciliation, not last-file-wins.

Treat a reader's progress message as a status update. For a finished read,
require its assigned result file to pass the segment checks in `check`.
If a reader reports completion and its result is missing, use the
[reader recovery procedure](native_second_pass.md#cold-review-adjudication-and-recovery).
A replacement assignment should name only the
missing packet, its exact output path, and the compact residual schema. For
example, with one valid result and three readers' acknowledgements, retain the
valid segment and recover the three missing results. Rerun `check` against the
whole run before adjudication.

Keep these states separate in the final handoff: independent review coverage,
the exact-file queue's pending verdicts, and the owning repository's archival or
publication state. A pushed file may still be a draft. Use current queue readbacks
and the caller's Git workflow; this helper neither publishes nor grants approval.

## Design sources

- [Anthropic Skill authoring: verifiable intermediate outputs](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices#create-verifiable-intermediate-outputs)
  motivates validating structured plans before side effects.
- [W3C Web Annotation: quote and position selectors](https://www.w3.org/TR/annotation-model/#text-quote-selector)
  distinguishes quoted text from mutable positions. This helper uses literal text,
  explicit line positions, and byte hashes; it is not a JSON-LD implementation.
