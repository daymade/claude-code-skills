# Continue a reviewed transcript

Use this route when dated Native/review evidence covers the exact canonical file
and only pending items or a human answer remain. If coverage is missing, or new
unreviewed text was added, return to the native route for the uncovered content.
Read the file's provenance and exact-file queue; a global pending count or an old
completion message cannot establish coverage.

Before selecting more audio evidence or retrying a verdict, inspect
[pending execution state](review_queue_dashboard.md#pending-execution-state)
and follow the recorded blocker's recovery route. A failed write alone does not
establish that the wording still lacks evidence.

## Pending audio evidence

Reuse the completed local ladder and independent review when their input and
authority are unchanged. Read
[batch pending adjudication](advanced_correction_evidence.md#batch-pending-adjudication--queue-level-clip-cross-check)
for clock mapping, two-window evidence and the bounded re-cut rule.
Inspect target-neighbour coverage before comparing recognizer readings.
An absent target in an off-target window is no evidence for or against a spelling.
Leave conflicting names pending; recognizer agreement never establishes identity.
For wrong-window, misleading component and evidence-interface cases, use the
[audio-evidence replays](evidence-replay-cases.md). A verified city-name replay
uses [its source-bound queue record](review_queue_dashboard.md#a-place-name-heard-again-in-the-same-recording);
it does not authorize generic name classification or a bypass after refusal.

Handle items that can change an edit, a quoted figure, an attribution, or a
decision first. When the speaker is reading a display or the meeting replays a
clip, locate that exact occurrence and read the relevant caption, meter, or
table before cutting more audio. Use the tight and medium audio windows to
resolve remaining ambiguity. A display can confirm a reference or clarify
uncertain speech. When clearly audible speech and the display give different
values, preserve the spoken value and record the display value with the media
location. Leave a decision unresolved when the recorded evidence supports more
than one interpretation.

Apply supported changes in place through the review queue and read back the
transcript before handing over remaining items. Record a confirmed original
with `kept_original`. For remaining items that affect the reader's next action,
give the timestamp, the consequence of the ambiguity, and the evidence needed
to settle it.

## An explicit human verdict has arrived

1. Read the actual answer together with its original question. Bind it to the
   exact file, queue row and occurrence; a name mentioned elsewhere is not a
   verdict. Read
   [cited answers and ledger writes](review_queue_dashboard.md#cited-answers-and-ledger-writes)
   for supported answer shapes, authority-record fields and interrupted-write
   recovery. For dashboard answers, read back the existing queue state first.
2. Resolve that row through the existing CLI with the cited authority. Use
   `accepted` for the stored suggestion, `overridden` for a different confirmed
   form, or `kept_original` when the original was right. For `accepted` or
   `overridden`, append `--ledger-entry` in the same verdict transaction when
   the file has a correction ledger (it must already be a single-line frontmatter
   `asr_note`; the CLI refuses otherwise). For batch resolves, export each
   `--ledger-entry` programmatically from the queue JSON — each entry must start
   with the row's actual `original→resolved` pair, and hand-typed loop data is
   exactly where direction flips and token corruption come from. Use
   `kept_original` without that option.
   Preserve historical entries rather than rewriting old pending wording.
3. Inspect the command's exit status and exact row/file readback. On refusal,
   follow the stated re-anchor or recovery path; do not bypass it with a separate
   file edit or ledger claim. Do not rerun ASR or repeat a settled question.
4. Follow [finalization](native_action_details.md#finalization) and
   [learning and entity propagation](native_action_details.md#native-correction-checklist):
   exact-file pending check, final diff and required scans, sidecar closure,
   correct learning destination, and review of affected owning-project derived
   references. Preserve raw ASR.
   A one-off confirmed name does not authorize a bare dictionary rule.
5. Follow the owning repository's commit/publication and independent readback
   contract. For an already delivered transcript, update its existing revision
   record through the ingest owner; old pushed bytes do not prove this correction
   was delivered.

The verdict covers only the exact rows and occurrences identified above. Do not
sweep other files or the historical backlog without a separate request; finish
this file's required publication and readback, then stop.

Report remaining pending rows and audio coverage separately. Zero pending rows
closes this file's queue; it does not prove the whole audio was listened to.
