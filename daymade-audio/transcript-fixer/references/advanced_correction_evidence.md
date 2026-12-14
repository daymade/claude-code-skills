# Advanced correction evidence

Read the matching section when the transcript contains load-bearing numbers, a second recording, an authorized clip-level recognizer cross-check, in-room written artifacts, or a multi-file batch.

### Common ASR Error Patterns

AI product names are frequently garbled. These patterns recur across transcripts:

| Correct term | Common ASR variants |
|-------------|-------------------|
| Claude | cloud, Clou, calloc, 克劳锐, Clover, color |
| Claude Code | cloud code, Xcode, call code, cloucode, cloudcode, color code |
| Claude Agent SDK | cloud agent SDK |
| Opus | Opaas |
| Vibe Coding | web coding, Web coding |
| GitHub | get Hub, Git Hub |
| prototype | Pre top |
| AI | a 夜, a 爱, ai, 阿伊 — two-letter English terms get heard as phonetic syllables when spoken mid-sentence in Chinese speech ("All in a 夜吧" = "All in AI 吧", user-confirmed 2026-08-08) |
| skill | SQL, SKU, 死抠 — same two-letter splitting, `skill` is a high-frequency word in AI-tool conversations (SQL/SKU are real words elsewhere — context-judge, never a bare dictionary rule) |

**The two-letter-English-in-Chinese-speech pattern generalizes**: `AI` / `skill` / `SDK` / `API` spoken inside a Chinese sentence are short enough that ASR maps them to any near-sounding syllables (including whole-word confusions like `a 夜`). When a transcript is about AI tooling and a syllable string reads as meaningless Chinese but sits where an English abbreviation belongs, run the abbreviation hypothesis first — then confirm by sound distance before fixing.

Person names and company names also produce consistent ASR errors across sessions — route confirmed variants through [dictionary_identity_and_context.md](dictionary_identity_and_context.md), using a project domain or people roster rather than a global rule.

### Numbers: the category the dictionary structurally cannot fix

A dictionary rule needs the error to be *stable* — one wrong string, one right
string. Numeric errors have no stable mapping (`80` becomes `800` in one
recording and `18` in the next), so no amount of dictionary work reaches them.
They are also the errors that cost the most. The ASR literature on
entity-level error consistently ranks numbers and named entities as the worst
categories — far worse than headline WER suggests — and reports numeral
*continuation* tokens (the digits after the first) as worse still than the
leading digit. That ordering is the load-bearing claim here, and it matches what
you will see in practice: the first digit group is usually right and the tail is
where it breaks, which is exactly why a wrong number still reads fluently.
(Specific percentages circulate in secondary summaries of this literature; they
are not reproduced here because they were not verified against the primary
sources. Search "ASR named entity error rate" / "entity-preserved ASR" if you
want the numbers with their datasets attached.)

Each numeric error class needs a different check. None can be auto-applied —
a number can only be resolved by evidence, never by pattern:

| Sub-class | What it looks like | How to settle it |
|---|---|---|
| **Magnitude** | the same amount restated with an extra or missing zero | arithmetic against a figure stated elsewhere in the same passage; or the second recording (below) |
| **Measure word dropped** | `30+` where the speaker said "30 家/个" (nobody says "plus" aloud) | the scanner below finds these (`orphan-plus`); the measure word is then usually recoverable from the object in the same clause |
| **Polarity inverted** | a stated *ceiling* transcribed as a *floor* — "只能给 N" arriving as "超过 N…保底" | scan the same session for the other statements of that number; the one carrying a limiting modal (只能/最多/至多/封顶/不超过/至少/起码/超过/保底/最少 — the script prints this same list) is almost always the true one, because a speaker states a bound once and paraphrases it loosely afterwards |

Polarity is the dangerous one and the one no tool catches: the sentence is
grammatical, the number is right, and the meaning is reversed. It is worth a
deliberate read whenever a number in the transcript will end up in a decision
document — a price, a cap, a share, a deadline.

**Two recordings of one meeting are the strongest evidence you will get.** When
a session was captured by two independent systems (two platforms, or a platform
plus a local recorder), their numeric errors are uncorrelated, so disagreement
localises the error and agreement settles it. This is the manual, two-system
case of ROVER (Recognizer Output Voting Error Reduction, NIST 1997) — worth
knowing by name, because the published work explains why voting across systems
beats improving any one of them. Do not discard a "redundant" second recording
of a meeting you already have; it is a reference transcript for exactly the
values that matter most. If only one recording exists, a number remains
load-bearing and ambiguous, and the original audio is accessible, use the
transcript's `audio:` frontmatter (see [review_queue_dashboard.md](review_queue_dashboard.md)), enqueue the number as a review item, and press `Q` in the review
dashboard — it plays the anchored utterance. If audio is inaccessible, return to
[evidence selection and escalation](native_ai_full_workflow.md#evidence-selection-and-escalation):
use available evidence, preserve unresolved readings, and continue other items.
Do not require export permission or change the value merely to fit domain knowledge.
For names and terms rather than numbers, a
photographed in-room artifact can stand in as the second system — see "In-room
artifacts are another independent engine" below.

**Coverage is a separate claim from item correctness.** A clip can settle one
anchored name or number; a handful of clips cannot prove that a two-hour
transcript was checked end to end. For a high-stakes request to produce a
higher-quality or complete transcript, designate one canonical body, run an
independent ASR across the complete clearest/canonical recording by loading
**`/daymade-audio:asr-transcribe-to-text`** and using its full-file route, then compare
the complete overlap from every additional recording. Bring over only a
genuinely non-overlapping tail; never interleave two bodies or their speaker
labels. If the independent ASR covered only selected clips, say `sampled
cross-check only — incomplete` and keep the whole-transcript completion gate
open. Prefer a recognizer different from the canonical body's producer. A
full-file run with the same recognizer proves coverage, not independent recognizer
agreement, so label that evidence boundary instead of calling it corroboration.

**Entity disagreement is a human gate, not a vote.** When channels produce
different plausible people, companies, products, or places and the local
authority ladder does not settle the slot, collect the forks into one shortlist
and ask the user. This is mandatory for person names. After the user confirms
that two legitimate forms are aliases for the same person, preserve the form
actually spoken in each utterance; identity equivalence does not authorize
normalizing one valid alias into another.

**Queue presence is not issue resolution.** A native pass can correctly detect
a nonsense span and enqueue it while the canonical body still contains that
span verbatim. Before claiming a higher-quality or final transcript, re-list
the queue against the exact canonical file and require zero `pending` rows. If
any remain, enumerate them and label the artifact `draft / unresolved —
incomplete`; never translate “the tool caught it” into “the transcript fixed
it.” When independent channels support different plausible replacements, the
row stays pending until evidence or the human settles it — recognizer count is
not a verdict.

**Numeric-slot damage — when a replacement overshoots into a number.** A
distinct failure with the same symptom: a global replace aimed at something else
lands inside a numeral. The classic trigger is relabelling a speaker whose
diarization label is a bare digit — replacing that digit globally fixes the
speaker lines and quietly corrupts every number containing it (`21 册`,
`3+1`, `8.8 折`, and the date in the title all lose a digit to a name). The
transcript still reads fluently; only the numbers are wrong. A dictionary rule
that overshoots produces the same signature.

```bash
# Scan for canonical terms sitting where a digit belongs. The needle list is the
# dictionary's own to_text values — the strings this toolchain writes INTO
# transcripts are exactly the ones that shouldn't be inside a number.
uv run scripts/scan_numeric_consistency.py transcript.md --domain <project>
```

Everything it prints is a **candidate to read**, never an edit to apply — and
the polarity class is deliberately not automated, because a check that fires on
healthy input is one people stop running.

What you can verify yourself: `scripts/tests/test_numeric_consistency.py` pins
both halves of that promise on synthetic fixtures — every damage shape above is
detected, and the healthy-input shapes that killed two earlier versions of this
scanner (a term merely co-occurring with digits, a term *before* a digit, a
title's leading date, a timezone offset) stay silent. Run it with
`uv run --with pytest python -m pytest scripts/tests/test_numeric_consistency.py`.
The false-positive *rate* behind those choices was measured on a private
transcript corpus that cannot ship, so the rate is not reproducible here — the
behaviour it bought is.

### One recording, two engines — the cross-check you can run yourself

The two-recordings rule above needs a second recording, and the artifact rule
below needs somebody to have photographed the board. Neither is available on a
typical call. A second recognizer from a genuinely different family can still
provide useful, partially independent evidence from the same signal. This is a
clip-level application of recognizer-output comparison, not proof: correlated
training data and shared acoustic ambiguity can make two engines agree while
both are wrong.

This fills a real gap in the paths above, not a duplicate of them. Whole-file
independent ASR is the answer to "produce a better complete transcript"; the
dashboard's `Q` is the answer to "let a human hear this one utterance." Neither
is the answer to "the agent is stuck on one word right now" — which is precisely
where an agent, out of cheaper options and under delivery pressure, starts
reasoning from world knowledge and writes a fluent wrong guess. **That is the
failure this section exists to prevent: it gives an exhausted search ladder a
sanctioned next step.**

**Method.** This route requires `ffmpeg` and `ffprobe` plus a recognizer whose
family and authorization are already known. Check those prerequisites before
starting; do not install a model, download weights, or send audio externally just
because this section names the capability.

This is an optional evidence route. If the source cannot be downloaded or the
recognizer is unavailable, return to [evidence selection and escalation](native_ai_full_workflow.md#evidence-selection-and-escalation).
Do not turn this route's prerequisites into prerequisites for the entire correction
task, or require someone to enable exports before other items can be adjudicated.

- **Get the source audio** from whichever channel owns the recording — the
  meeting platform's API, the local file the transcript came from, the
  recorder's export. `fetch_minute_audio.py` implements one such platform; the
  method is not limited to it. For a Feishu/Lark minute, run the bundled helper
  only under the already-authorized source profile and read its pairing status:

  ~~~bash
  uv run scripts/fetch_minute_audio.py --token <minute-token> \
    --profile <authorized-profile> --as <source-identity> --output <session.m4a> \
    --transcript <transcript.md>
  ~~~

  Follow [source audio and timeline pairing](review_queue_dashboard.md#source-audio-and-timeline-pairing)
  for source identity, exit handling and frontmatter setup. A duration mismatch
  prevents dashboard wiring. A batch check against an original-speed master
  requires independently verified clock mapping, as described below; a mismatch
  alone does not establish a speed factor.

  `ffmpeg -ss` counts from the start of the media file. Before trusting a
  transcript timestamp, calibrate one timestamp whose neighbouring words you can
  hear; a trimmed recording or wall-clock timestamp uses a different clock and
  otherwise reproduces the same mis-cut failure this rung is meant to prevent.
  When the owning meeting platform's API exposes only a playback page rather than
  a direct audio download URL, use that platform's authorized recording-retrieval
  workflow to obtain the verified source media before treating audio as unavailable.
- **Verify screen-shared UI tokens with a same-timestamp video frame.** When a
  disputed span refers to an on-screen artifact during a screen-shared meeting
  (a spreadsheet column letter, menu label, or slide heading) and even two audio
  recognizers fail to resolve a short spoken letter/code into intelligible text
  (synthetic example: the speaker points at a sheet saying "widen column F" and
  both audio engines render it as meaningless Chinese syllables), extract a single
  identity-bound PNG frame from the clock-calibrated source video via
  `uv run scripts/source_clip.py frame --source-spec <spec.json> --cache-dir <cache> --timestamp <t> --output <frame.png>`
  (or `ffmpeg -ss <t> -i <video> -frames:v 1 <frame.png>` when no source spec is
  configured) and inspect the visible label. The frame is independent visual
  evidence for that screen-referenced occurrence only; do not generalize it into a
  dictionary rule.
- **Triangulate dual-engine same-bias and OOV proper nouns.** Two text
  recognizers can share the same homophone bias or both fail on an
  out-of-vocabulary proper noun (an uncommon personal name, local site/project
  name, or short English acronym). When neither engine outputs a clean written
  form, combine direct multimodal listening of the extracted clip with an
  authoritative project roster/glossary and, when screen-sharing video exists in
  that meeting or a same-day sibling session, a single calibrated frame
  (`source_clip.py frame`) showing the written spelling. Without a written or
  authoritative anchor, keep the raw text pending rather than guessing a spelling
  from sound alone.
- **Direct multimodal clip listening when supported by the runtime.** When
  authorized source audio has been downloaded (for example via
  `fetch_minute_audio.py`) and the active runtime can read short audio files
  directly, extracting a calibrated ~6–30 s clip with `ffmpeg` and listening
  directly can adjudicate acoustic ambiguities, near-homophones, and speaker-vs-noise
  disputes without waiting for an external second ASR engine. Acoustic listening
  confirms what was spoken, not the canonical spelling of an out-of-vocabulary
  proper noun; pair it with a roster, glossary, or screen-share frame before
  changing spelling.
- **Identify and preserve in-meeting media playback mis-clustered under a participant label.**
  When a participant plays an external video, reference recording, or voice clip
  aloud during a call, platform diarization frequently attributes that playback
  to an active speaker's label, causing sudden shifts in topic, register, or
  scripted phrasing. Confirm playback from explicit conversational cues ("let me
  play this clip", immediate live commentary referencing the clip) or acoustic
  shift in a calibrated clip. Preserve the verbatim spoken/played text without
  rewriting it into the meeting's internal terminology or inventing a new speaker
  label, and record the timestamp span in `asr_note` so downstream readers do not
  misattribute the played clip to the live speaker.
- **Record confirmed far-field / background-noise hallucinations explicitly.**
  When direct listening on both tight and medium clips proves the active speaker
  was silent and the disputed text was hallucinated from distant room chatter,
  echo, or microphone noise rather than deliberate speech, preserve the original
  verbatim body text (do not delete it or replace it with a guess), record
  explicitly in the transcript's provenance note (`asr_note`) that the span is a
  verified background-noise hallucination, and resolve any matching review-queue
  row with `kept_original` citing the clip so `stats.pending_total == 0` holds.
  That closes the item cleanly so future audits neither rewrite it nor re-flag
  it as an unverified pending row.
- **Resolve load-bearing pendings at rung 7 before parking when media is accessible.**
  Do not reflexively park high-impact unresolved items (decisions, action owners,
  dates/budgets, attrition/contract reasons, key proper nouns, or screen-shared UI
  references) as "no audio checked" when authorized source audio/video and a
  permitted second recognizer or multimodal inspection channel are already
  available. Reserve parking without rung 7 for genuinely low-stakes/noise spans
  or inaccessible/unauthorized media, and record the concrete media boundary when
  rung 7 cannot run.
- **Cut two clips, not one.** A tight cut (~±5 s around the token) stops a
  second engine from being dragged by surrounding context into "repairing" the
  token into something fluent. A medium cut (~±20 s) keeps enough acoustic
  context that the tight clip's own truncation doesn't distort it. A mismatch
  between the two windows is itself a signal. Mono 16 kHz is what engines want; the
  preprocessing is owned by `/daymade-audio:asr-transcribe-to-text`.
- ⚠️ **A long turn's timestamp marks the turn's start, not the token's.** Cut
  from the line's timestamp on a multi-minute turn and the clip can end tens of
  seconds before the word ever arrives. You then read "the engine didn't produce
  that token" as evidence, when you simply never played the right audio.
  Use the following steps:
  - **Estimate the offset by position in the turn**, since speech rate within one
    turn is roughly constant: `token_start ≈ turn_start + (characters before the
    token ÷ characters in the turn) × turn_duration`, where `turn_duration` is the
    next speaker timestamp minus this one. To compute this mechanically instead of
    by hand, run `uv run scripts/source_clip.py locate --transcript <transcript.md> --needle '<phrase>' [--line N] [--source-spec <source.json>]`, which emits exploratory tight/medium windows directly from turn-start timestamps and character offsets (falling back to `--speech-rate` when no later turn exists). For the final timestamped turn (or a
    one-speaker file with no later timestamp), read the media duration and use
    `audio_duration - turn_start` instead:

    ~~~bash
    ffprobe -v error -show_entries format=duration \
      -of default=noprint_wrappers=1:nokey=1 <source-audio>
    ~~~

    If neither a later timestamp nor media duration is available, do not invent a
    duration: enqueue the token or ask once. Widen the window rather than trusting
    the estimate — a ±20 s cut absorbs a sizeable error.
  - **Cut with the offsets you computed**, mono 16 kHz. Clamp each start at zero
    and use distinct filenames; otherwise the medium cut can overwrite the tight
    one and make a clip look as though it corroborated itself:

    ~~~bash
    TOKEN_START_SECONDS=123.456  # replace with the computed offset
    SOURCE_AUDIO=/tmp/session.m4a
    TIGHT_CLIP=/tmp/clip-tight.wav
    MEDIUM_CLIP=/tmp/clip-medium.wav
    tight_start="$(awk -v t="$TOKEN_START_SECONDS" 'BEGIN{s=t-5; if(s<0)s=0; printf "%.3f",s}')"
    medium_start="$(awk -v t="$TOKEN_START_SECONDS" 'BEGIN{s=t-20; if(s<0)s=0; printf "%.3f",s}')"
    ffmpeg -y -ss "$tight_start" -t 10 -i "$SOURCE_AUDIO" \
      -ac 1 -ar 16000 -c:a pcm_s16le "$TIGHT_CLIP"
    ffmpeg -y -ss "$medium_start" -t 40 -i "$SOURCE_AUDIO" \
      -ac 1 -ar 16000 -c:a pcm_s16le "$MEDIUM_CLIP"
    ~~~

  - **Distinguish "I missed the token" from "the engines disagree"** — otherwise a
    mis-cut reads as a finding. Check the returned text for the words that
    *surround* the token in the transcript: absent → the window was wrong, re-cut;
    present while the token itself differs → that is a real disagreement. **Stop
    after two re-cuts** that still don't land the token: at that point the anchor
    itself is unreliable, so enqueue the item rather than cutting indefinitely.
    If the tight and medium windows yield different readings, that is
    non-convergence; never choose the window whose answer you prefer.
- **Use an engine from a different family than the one that produced the
  transcript** — the same constraint the whole-file rule above states. Re-running
  the same engine reproduces its own error, and two builds of the same family are
  weak evidence. Use the second recognizer only when the current authorization
  already covers its local or external execution; otherwise enqueue the item or
  ask once rather than silently spending money or sending audio away. Route an
  authorized clip through
  `/daymade-audio:asr-transcribe-to-text` and take its plain-text opt-out
  (`--no-diarization`) — speaker diarization on a ten-second clip is noise.
  **Find out what produced the canonical text before you pick the second engine**:
  the transcript's frontmatter or the project's ingest log normally names it (a
  meeting platform's built-in ASR, a local model run). When nothing records it,
  one extra result cannot establish cross-family agreement: use two clip engines
  known to differ by construction, or keep the token Uncertain. When provenance
  is known, the transcript producer plus one different-family clip result is the
  minimum pair; the transcript text is evidence only after neighbouring words
  prove the clip is aligned. **If the only recognizer available is the one that
  produced the transcript**, you may still cut and read the clip yourself, but
  say so: that run is not independent corroboration, the token stays Uncertain,
  and the boundary gets stated the same way the whole-file rule states it.

**Reading the result — and the first row's limit matters more than the row:**

| Engines | Verdict |
|---|---|
| **Agree on token X** | The sound is strongly corroborated, not proven. Reject an unsupported rewrite of X into something that sounds different. If X is unfamiliar, keep it unchanged while checking an authority that is permitted for that token. |
| **Disagree, and one reading is settled by the in-document self-proof** — step 6's conditions, all required: the proof occurrence is verified in the **raw** text, only one of the candidates occurs correctly, and the passage is genuinely *about* that referent | Minimal edit to that reading, recorded like any other fix. **Person names are excluded from this row** — they go to the human gate whatever the clip says. |
| **Don't converge** | Keep the original, enqueue it (the review queue), and wire the clip so a human listens once instead of the agent guessing four times. |

**For an alphabetic token, try an exact local search before the clip.** An
acronym, ticker, or model ID is often written byte-for-byte in project docs,
configs, or the domain ledger; that local lookup is cheaper and does not expose
an unknown internal token to an external service. Use WebSearch only when
existing evidence makes the entity public, or the user explicitly authorizes the
lookup. Whatever a search returns, it licenses no expansion: keep the token the
speaker uttered rather than replacing it with a full phrase.

**Agreement corroborates the sound, not the word.** Cross-family convergence is
evidence about what was pronounced; it does not choose which written word that
pronunciation denotes. For an alphabetic token — an acronym, ticker, or model
ID — sound and spelling are often the same object, so the evidence is stronger.
For a Mandarin homophone it settles much less: engines agreeing on `lì zhì`
leaves `利智` / `离职` entirely open, and the correct written form may be a
homophone neither engine produced. Use the first row only to reject unsupported
sound-distant rewrites; it never overrides in-document self-proof or the human
gate for person names. Tone alone is not sound distance for this decision: a
tone-only difference remains a homophone question for the local authority ladder.

**Cost boundary.** One token costs a download plus several ASR passes. Spend it
only on a **load-bearing** token — one naming an entity, carrying a number, or
anchoring a claim someone will act on — and only after the cheaper rungs have
struck out. Firing it at ordinary disfluency is the over-armed check that trains
operators to skip gates.

That definition asks what the token *is*, which is exactly what you don't know in
the case this rung exists for. Use the operational form instead: **an unresolvable
non-word sitting in a document that will drive a decision is load-bearing by
default** — the cost of one clip is small against a wrong entity in a deliverable.
What the boundary actually excludes is the residue you *can* already read: filler,
repetition, an intelligible common word you merely find inelegant.

**Coverage is still a separate claim.** Clips constrain their own anchors and
nothing else; the completeness rule above is unchanged by this section.

**Example.** If both tight and medium clips return the same unfamiliar
alphabetic token and its neighbouring words prove the window is correct, keep
that token unchanged and search the permitted local authorities for its exact
spelling. Do not replace it with a familiar phrase merely because the phrase
fits the topic.

### Batch pending adjudication — queue-level clip cross-check

Before declaring the batch unit's audio channel blocked, verify that the fetch used the profile
recorded in the artifact's own acquisition channel (the `artifact_key` form
`feishu:<profile>:<token>`): a cross-tenant profile returns the same Feishu 2091005 permission-
denied as a genuine grant gap, so retrying under the acquiring profile is the first probe, not a
permissions change (2026-12-11: both `user` and `bot` identities returned 2091005 under a wrong-
tenant profile; the same minute downloaded cleanly under its acquiring profile with timeline pairing
intact). Only when the correct profile still denies the download does the channel-blocked
disposition apply: every pending row keeps its recorded text-evidence status, do not require the
user to change download permissions, record the channel blockage in the run's `asr_note`, and replay
the batch through this section when the channel restores.

When the original stays on an already authorized remote machine, use the
[source clip adapter](source_clips.md) with the same two-window command below.
It binds the full source hash, source-host identity and clock, avoiding a whole
original transfer. Existing local-file and URL inputs remain available.

The single-token rung above scales to a backlog. A finished native pass often
leaves a queue of pendings whose local ladder is already exhausted (entities,
garbled terms, numbers). Check available audio before handing the entire queue
to the user. The batch unit is *one transcript's own pending rows*, one source
audio, one second recognizer. The tool is
`scripts/verify_queue_audio.py`:

```bash
uv run scripts/verify_queue_audio.py \
  --transcript /abs/path/meeting.md --audio /abs/path/source.wav \
  --time-overrides /abs/path/verified-times.json \
  --engine-script /abs/path/stdout_recognizer.py --outdir /abs/path/audio-evidence
```

It parses speaker turns, maps each pending row to its recorded body line and
verbatim context/`context_offset`, validates the selected occurrence, then uses
its checked media position or an exploratory character estimate. It cuts
tight+medium windows, and writes `<outdir>/results.json` with both windows'
complete recognized text per row. Missing or ambiguous anchors produce an
`anchor_error` result without cutting clips, running recognition or attaching
evidence; re-anchor that queue row before retrying. If the rendered clips have identical bytes, it skips
recognition for that row. A supported suggestion may gain an `音证` citation in
the review queue; this is evidence, not a verdict or a transcript edit. The
exact automatic-attachment gate lives in `verify_queue_audio.py`, with the
operator-facing CLI contract in [script_parameters.md](script_parameters.md#verify_queue_audiopy)
and executable options available through that script's `--help`.

The first character estimate is exploratory. Locate the utterance in the source
audio and supply checked neighbouring words before collecting evidence for a
verdict. Use the [CLI contract](script_parameters.md#verify_queue_audiopy) for
the override schema, clock mapping, result statuses and exit codes. The override
records the operator's checked anchor, not independent proof that the operator
chose correctly. Inspect coverage before comparing readings; failed coverage
cannot distinguish a recognizer miss from an off-target cut. Re-cut only within
the bounded rule below. Evidence collection leaves every row pending until the
separate verdict command.
The executing agent can group several doubts in one utterance and reuse two
distinct windows covering that utterance and its surrounding speech. Use an
already available, authorized second recognizer; local GPU execution follows
`asr-transcribe-to-text`. In a deployment that supplies daudio, the shared-service route
(`audio-router`'s `references/shared-service-access.md`) selects the second-engine backend;
an unconfigured endpoint keeps the local runner, and a transport error never switches
backends on its own. Keep each window's full output, source-time range and
source identity before adjudicating each occurrence. For the existing local MLX
runner, add `--engine-format mlx-file` and point `--engine-script` at
`asr-transcribe-to-text`'s `transcribe_local_mlx.py`. The helper invokes that owner
through `uv run` once for each pair, with a fresh output directory and offline
model lookup. Prepare the authorized pinned model through the owning ASR Skill
first; missing runner/cache/GPU leaves evidence incomplete rather than switching
models or using CPU. It reads `.txt` plus a complete source-bound checkpoint
manifest, retains logs and records model revision, device, producer, clip and text
hashes. A successful process with missing, empty, stale or mismatched output is
`engine_failed`. Keep other file-output engines on their own workflow until an
explicit adapter exists; do not use progress logs as recognition text.
Written sources settle spelling; acoustic agreement supports a reading, while
conflicts retain the original and pending state. Do not report a clip-only check
as complete independent transcription of the recording.

**Know the timestamp-to-audio mapping before cutting anything.** `ffmpeg -ss`
counts from the start of the media file; the transcript's clock may be
different. The recurring shapes:

- **Straight-through** (local recording, same file): transcript timestamps are
  media offsets. `--speed 1.0`.
- **Uniformly sped-up upload** (e.g. a DJI auto-sync that uploads a 1.3x
  m4a to save minute quota): transcript timestamps run on the *sped-up* clock,
  so a token's position in the original-speed master is `timestamp × 1.3` —
  pass `--speed 1.3`. Recover the factor from evidence, never assume: ratio of
  source duration to platform duration (`ffprobe` on the master vs the
  platform's reported duration), upload logs, or the producer's provenance
  file. A wrong factor puts every clip on the wrong audio, and each window then
  "fails to corroborate" for the wrong reason.
- **Wall-clock start** (platform records the sync/upload time as the meeting
  start): the relative offsets inside the body are still usable, but verify one
  anchor word before trusting any absolute position.

**Long turns defeat the character-ratio estimate.** A timestamp marks the
turn's *start*; inside a multi-minute turn the ratio estimate can drift tens
of seconds (measured: ±70 s on a >90 s turn, enough to land the clip on a
different game segment). Treat the estimate as a starting point, not a cut
line: when a window returns text that visibly belongs to a *different* topic
than the anchor, the offset drifted — re-anchor by sliding ±30–60 s, or by
listening for the turn's *end* (the estimate's error grows toward it). Cap
re-cuts at two; a token that cannot be pinned after that stays pending with
the drift recorded as evidence. A cut that lands silently off-target is worse
than no cut, because "the engine didn't produce the token" reads as
corroboration of a wrong guess.

# Advanced correction evidence

Read the matching section when the transcript contains load-bearing numbers, a second recording, an authorized clip-level recognizer cross-check, in-room written artifacts, or a multi-file batch.

### Common ASR Error Patterns

AI product names are frequently garbled. These patterns recur across transcripts:

| Correct term | Common ASR variants |
|-------------|-------------------|
| Claude | cloud, Clou, calloc, 克劳锐, Clover, color |
| Claude Code | cloud code, Xcode, call code, cloucode, cloudcode, color code |
| Claude Agent SDK | cloud agent SDK |
| Opus | Opaas |
| Vibe Coding | web coding, Web coding |
| GitHub | get Hub, Git Hub |
| prototype | Pre top |
| AI | a 夜, a 爱, ai, 阿伊 — two-letter English terms get heard as phonetic syllables when spoken mid-sentence in Chinese speech ("All in a 夜吧" = "All in AI 吧", user-confirmed 2026-08-08) |
| skill | SQL, SKU, 死抠 — same two-letter splitting, `skill` is a high-frequency word in AI-tool conversations (SQL/SKU are real words elsewhere — context-judge, never a bare dictionary rule) |

**The two-letter-English-in-Chinese-speech pattern generalizes**: `AI` / `skill` / `SDK` / `API` spoken inside a Chinese sentence are short enough that ASR maps them to any near-sounding syllables (including whole-word confusions like `a 夜`). When a transcript is about AI tooling and a syllable string reads as meaningless Chinese but sits where an English abbreviation belongs, run the abbreviation hypothesis first — then confirm by sound distance before fixing.

Person names and company names also produce consistent ASR errors across sessions — route confirmed variants through [dictionary_identity_and_context.md](dictionary_identity_and_context.md), using a project domain or people roster rather than a global rule.

### Numbers: the category the dictionary structurally cannot fix

A dictionary rule needs the error to be *stable* — one wrong string, one right
string. Numeric errors have no stable mapping (`80` becomes `800` in one
recording and `18` in the next), so no amount of dictionary work reaches them.
They are also the errors that cost the most. The ASR literature on
entity-level error consistently ranks numbers and named entities as the worst
categories — far worse than headline WER suggests — and reports numeral
*continuation* tokens (the digits after the first) as worse still than the
leading digit. That ordering is the load-bearing claim here, and it matches what
you will see in practice: the first digit group is usually right and the tail is
where it breaks, which is exactly why a wrong number still reads fluently.
(Specific percentages circulate in secondary summaries of this literature; they
are not reproduced here because they were not verified against the primary
sources. Search "ASR named entity error rate" / "entity-preserved ASR" if you
want the numbers with their datasets attached.)

Each numeric error class needs a different check. None can be auto-applied —
a number can only be resolved by evidence, never by pattern:

| Sub-class | What it looks like | How to settle it |
|---|---|---|
| **Magnitude** | the same amount restated with an extra or missing zero | arithmetic against a figure stated elsewhere in the same passage; or the second recording (below) |
| **Measure word dropped** | `30+` where the speaker said "30 家/个" (nobody says "plus" aloud) | the scanner below finds these (`orphan-plus`); the measure word is then usually recoverable from the object in the same clause |
| **Polarity inverted** | a stated *ceiling* transcribed as a *floor* — "只能给 N" arriving as "超过 N…保底" | scan the same session for the other statements of that number; the one carrying a limiting modal (只能/最多/至多/封顶/不超过/至少/起码/超过/保底/最少 — the script prints this same list) is almost always the true one, because a speaker states a bound once and paraphrases it loosely afterwards |

Polarity is the dangerous one and the one no tool catches: the sentence is
grammatical, the number is right, and the meaning is reversed. It is worth a
deliberate read whenever a number in the transcript will end up in a decision
document — a price, a cap, a share, a deadline.

**Two recordings of one meeting are the strongest evidence you will get.** When
a session was captured by two independent systems (two platforms, or a platform
plus a local recorder), their numeric errors are uncorrelated, so disagreement
localises the error and agreement settles it. This is the manual, two-system
case of ROVER (Recognizer Output Voting Error Reduction, NIST 1997) — worth
knowing by name, because the published work explains why voting across systems
beats improving any one of them. Do not discard a "redundant" second recording
of a meeting you already have; it is a reference transcript for exactly the
values that matter most. If only one recording exists, a number remains
load-bearing and ambiguous, and the original audio is accessible, use the
transcript's `audio:` frontmatter (see [review_queue_dashboard.md](review_queue_dashboard.md)), enqueue the number as a review item, and press `Q` in the review
dashboard — it plays the anchored utterance. If audio is inaccessible, return to
[evidence selection and escalation](native_ai_full_workflow.md#evidence-selection-and-escalation):
use available evidence, preserve unresolved readings, and continue other items.
Do not require export permission or change the value merely to fit domain knowledge.
For names and terms rather than numbers, a
photographed in-room artifact can stand in as the second system — see "In-room
artifacts are another independent engine" below.

**Coverage is a separate claim from item correctness.** A clip can settle one
anchored name or number; a handful of clips cannot prove that a two-hour
transcript was checked end to end. For a high-stakes request to produce a
higher-quality or complete transcript, designate one canonical body, run an
independent ASR across the complete clearest/canonical recording by loading
**`/daymade-audio:asr-transcribe-to-text`** and using its full-file route, then compare
the complete overlap from every additional recording. Bring over only a
genuinely non-overlapping tail; never interleave two bodies or their speaker
labels. If the independent ASR covered only selected clips, say `sampled
cross-check only — incomplete` and keep the whole-transcript completion gate
open. Prefer a recognizer different from the canonical body's producer. A
full-file run with the same recognizer proves coverage, not independent recognizer
agreement, so label that evidence boundary instead of calling it corroboration.

**Entity disagreement is a human gate, not a vote.** When channels produce
different plausible people, companies, products, or places and the local
authority ladder does not settle the slot, collect the forks into one shortlist
and ask the user. This is mandatory for person names. After the user confirms
that two legitimate forms are aliases for the same person, preserve the form
actually spoken in each utterance; identity equivalence does not authorize
normalizing one valid alias into another.

**Queue presence is not issue resolution.** A native pass can correctly detect
a nonsense span and enqueue it while the canonical body still contains that
span verbatim. Before claiming a higher-quality or final transcript, re-list
the queue against the exact canonical file and require zero `pending` rows. If
any remain, enumerate them and label the artifact `draft / unresolved —
incomplete`; never translate “the tool caught it” into “the transcript fixed
it.” When independent channels support different plausible replacements, the
row stays pending until evidence or the human settles it — recognizer count is
not a verdict.

**Numeric-slot damage — when a replacement overshoots into a number.** A
distinct failure with the same symptom: a global replace aimed at something else
lands inside a numeral. The classic trigger is relabelling a speaker whose
diarization label is a bare digit — replacing that digit globally fixes the
speaker lines and quietly corrupts every number containing it (`21 册`,
`3+1`, `8.8 折`, and the date in the title all lose a digit to a name). The
transcript still reads fluently; only the numbers are wrong. A dictionary rule
that overshoots produces the same signature.

```bash
# Scan for canonical terms sitting where a digit belongs. The needle list is the
# dictionary's own to_text values — the strings this toolchain writes INTO
# transcripts are exactly the ones that shouldn't be inside a number.
uv run scripts/scan_numeric_consistency.py transcript.md --domain <project>
```

Everything it prints is a **candidate to read**, never an edit to apply — and
the polarity class is deliberately not automated, because a check that fires on
healthy input is one people stop running.

What you can verify yourself: `scripts/tests/test_numeric_consistency.py` pins
both halves of that promise on synthetic fixtures — every damage shape above is
detected, and the healthy-input shapes that killed two earlier versions of this
scanner (a term merely co-occurring with digits, a term *before* a digit, a
title's leading date, a timezone offset) stay silent. Run it with
`uv run --with pytest python -m pytest scripts/tests/test_numeric_consistency.py`.
The false-positive *rate* behind those choices was measured on a private
transcript corpus that cannot ship, so the rate is not reproducible here — the
behaviour it bought is.

### One recording, two engines — the cross-check you can run yourself

The two-recordings rule above needs a second recording, and the artifact rule
below needs somebody to have photographed the board. Neither is available on a
typical call. A second recognizer from a genuinely different family can still
provide useful, partially independent evidence from the same signal. This is a
clip-level application of recognizer-output comparison, not proof: correlated
training data and shared acoustic ambiguity can make two engines agree while
both are wrong.

This fills a real gap in the paths above, not a duplicate of them. Whole-file
independent ASR is the answer to "produce a better complete transcript"; the
dashboard's `Q` is the answer to "let a human hear this one utterance." Neither
is the answer to "the agent is stuck on one word right now" — which is precisely
where an agent, out of cheaper options and under delivery pressure, starts
reasoning from world knowledge and writes a fluent wrong guess. **That is the
failure this section exists to prevent: it gives an exhausted search ladder a
sanctioned next step.**

**Method.** This route requires `ffmpeg` and `ffprobe` plus a recognizer whose
family and authorization are already known. Check those prerequisites before
starting; do not install a model, download weights, or send audio externally just
because this section names the capability.

This is an optional evidence route. If the source cannot be downloaded or the
recognizer is unavailable, return to [evidence selection and escalation](native_ai_full_workflow.md#evidence-selection-and-escalation).
Do not turn this route's prerequisites into prerequisites for the entire correction
task, or require someone to enable exports before other items can be adjudicated.

- **Get the source audio** from whichever channel owns the recording — the
  meeting platform's API, the local file the transcript came from, the
  recorder's export. `fetch_minute_audio.py` implements one such platform; the
  method is not limited to it. For a Feishu/Lark minute, run the bundled helper
  only under the already-authorized source profile and read its pairing status:

  ~~~bash
  uv run scripts/fetch_minute_audio.py --token <minute-token> \
    --profile <authorized-profile> --as <source-identity> --output <session.m4a> \
    --transcript <transcript.md>
  ~~~

  Follow [source audio and timeline pairing](review_queue_dashboard.md#source-audio-and-timeline-pairing)
  for source identity, exit handling and frontmatter setup. A duration mismatch
  prevents dashboard wiring. A batch check against an original-speed master
  requires independently verified clock mapping, as described below; a mismatch
  alone does not establish a speed factor.

  `ffmpeg -ss` counts from the start of the media file. Before trusting a
  transcript timestamp, calibrate one timestamp whose neighbouring words you can
  hear; a trimmed recording or wall-clock timestamp uses a different clock and
  otherwise reproduces the same mis-cut failure this rung is meant to prevent.
  When the owning meeting platform's API exposes only a playback page rather than
  a direct audio download URL, use that platform's authorized recording-retrieval
  workflow to obtain the verified source media before treating audio as unavailable.
- **Verify screen-shared UI tokens with a same-timestamp video frame.** When a
  disputed span refers to an on-screen artifact during a screen-shared meeting
  (a spreadsheet column letter, menu label, or slide heading) and even two audio
  recognizers fail to resolve a short spoken letter/code into intelligible text
  (synthetic example: the speaker points at a sheet saying "widen column F" and
  both audio engines render it as meaningless Chinese syllables), extract a single
  identity-bound PNG frame from the clock-calibrated source video via
  `uv run scripts/source_clip.py frame --source-spec <spec.json> --cache-dir <cache> --timestamp <t> --output <frame.png>`
  (or `ffmpeg -ss <t> -i <video> -frames:v 1 <frame.png>` when no source spec is
  configured) and inspect the visible label. The frame is independent visual
  evidence for that screen-referenced occurrence only; do not generalize it into a
  dictionary rule.
- **Triangulate dual-engine same-bias and OOV proper nouns.** Two text
  recognizers can share the same homophone bias or both fail on an
  out-of-vocabulary proper noun (an uncommon personal name, local site/project
  name, or short English acronym). When neither engine outputs a clean written
  form, combine direct multimodal listening of the extracted clip with an
  authoritative project roster/glossary and, when screen-sharing video exists in
  that meeting or a same-day sibling session, a single calibrated frame
  (`source_clip.py frame`) showing the written spelling. Without a written or
  authoritative anchor, keep the raw text pending rather than guessing a spelling
  from sound alone.
- **Direct multimodal clip listening when supported by the runtime.** When
  authorized source audio has been downloaded (for example via
  `fetch_minute_audio.py`) and the active runtime can read short audio files
  directly, extracting a calibrated ~6–30 s clip with `ffmpeg` and listening
  directly can adjudicate acoustic ambiguities, near-homophones, and speaker-vs-noise
  disputes without waiting for an external second ASR engine. Acoustic listening
  confirms what was spoken, not the canonical spelling of an out-of-vocabulary
  proper noun; pair it with a roster, glossary, or screen-share frame before
  changing spelling.
- **Identify and preserve in-meeting media playback mis-clustered under a participant label.**
  When a participant plays an external video, reference recording, or voice clip
  aloud during a call, platform diarization frequently attributes that playback
  to an active speaker's label, causing sudden shifts in topic, register, or
  scripted phrasing. Confirm playback from explicit conversational cues ("let me
  play this clip", immediate live commentary referencing the clip) or acoustic
  shift in a calibrated clip. Preserve the verbatim spoken/played text without
  rewriting it into the meeting's internal terminology or inventing a new speaker
  label, and record the timestamp span in `asr_note` so downstream readers do not
  misattribute the played clip to the live speaker.
- **Record confirmed far-field / background-noise hallucinations explicitly.**
  When direct listening on both tight and medium clips proves the active speaker
  was silent and the disputed text was hallucinated from distant room chatter,
  echo, or microphone noise rather than deliberate speech, preserve the original
  verbatim body text (do not delete it or replace it with a guess), record
  explicitly in the transcript's provenance note (`asr_note`) that the span is a
  verified background-noise hallucination, and resolve any matching review-queue
  row with `kept_original` citing the clip so `stats.pending_total == 0` holds.
  That closes the item cleanly so future audits neither rewrite it nor re-flag
  it as an unverified pending row.
- **Resolve load-bearing pendings at rung 7 before parking when media is accessible.**
  Do not reflexively park high-impact unresolved items (decisions, action owners,
  dates/budgets, attrition/contract reasons, key proper nouns, or screen-shared UI
  references) as "no audio checked" when authorized source audio/video and a
  permitted second recognizer or multimodal inspection channel are already
  available. Reserve parking without rung 7 for genuinely low-stakes/noise spans
  or inaccessible/unauthorized media, and record the concrete media boundary when
  rung 7 cannot run.
- **Cut two clips, not one.** A tight cut (~±5 s around the token) stops a
  second engine from being dragged by surrounding context into "repairing" the
  token into something fluent. A medium cut (~±20 s) keeps enough acoustic
  context that the tight clip's own truncation doesn't distort it. A mismatch
  between the two windows is itself a signal. Mono 16 kHz is what engines want; the
  preprocessing is owned by `/daymade-audio:asr-transcribe-to-text`.
- ⚠️ **A long turn's timestamp marks the turn's start, not the token's.** Cut
  from the line's timestamp on a multi-minute turn and the clip can end tens of
  seconds before the word ever arrives. You then read "the engine didn't produce
  that token" as evidence, when you simply never played the right audio.
  Use the following steps:
  - **Estimate the offset by position in the turn**, since speech rate within one
    turn is roughly constant: `token_start ≈ turn_start + (characters before the
    token ÷ characters in the turn) × turn_duration`, where `turn_duration` is the
    next speaker timestamp minus this one. To compute this mechanically instead of
    by hand, run `uv run scripts/source_clip.py locate --transcript <transcript.md> --needle '<phrase>' [--line N] [--source-spec <source.json>]`, which emits exploratory tight/medium windows directly from turn-start timestamps and character offsets (falling back to `--speech-rate` when no later turn exists). For the final timestamped turn (or a
    one-speaker file with no later timestamp), read the media duration and use
    `audio_duration - turn_start` instead:

    ~~~bash
    ffprobe -v error -show_entries format=duration \
      -of default=noprint_wrappers=1:nokey=1 <source-audio>
    ~~~

    If neither a later timestamp nor media duration is available, do not invent a
    duration: enqueue the token or ask once. Widen the window rather than trusting
    the estimate — a ±20 s cut absorbs a sizeable error.
  - **Cut with the offsets you computed**, mono 16 kHz. Clamp each start at zero
    and use distinct filenames; otherwise the medium cut can overwrite the tight
    one and make a clip look as though it corroborated itself:

    ~~~bash
    TOKEN_START_SECONDS=123.456  # replace with the computed offset
    SOURCE_AUDIO=/tmp/session.m4a
    TIGHT_CLIP=/tmp/clip-tight.wav
    MEDIUM_CLIP=/tmp/clip-medium.wav
    tight_start="$(awk -v t="$TOKEN_START_SECONDS" 'BEGIN{s=t-5; if(s<0)s=0; printf "%.3f",s}')"
    medium_start="$(awk -v t="$TOKEN_START_SECONDS" 'BEGIN{s=t-20; if(s<0)s=0; printf "%.3f",s}')"
    ffmpeg -y -ss "$tight_start" -t 10 -i "$SOURCE_AUDIO" \
      -ac 1 -ar 16000 -c:a pcm_s16le "$TIGHT_CLIP"
    ffmpeg -y -ss "$medium_start" -t 40 -i "$SOURCE_AUDIO" \
      -ac 1 -ar 16000 -c:a pcm_s16le "$MEDIUM_CLIP"
    ~~~

  - **Distinguish "I missed the token" from "the engines disagree"** — otherwise a
    mis-cut reads as a finding. Check the returned text for the words that
    *surround* the token in the transcript: absent → the window was wrong, re-cut;
    present while the token itself differs → that is a real disagreement. **Stop
    after two re-cuts** that still don't land the token: at that point the anchor
    itself is unreliable, so enqueue the item rather than cutting indefinitely.
    If the tight and medium windows yield different readings, that is
    non-convergence; never choose the window whose answer you prefer.
- **Use an engine from a different family than the one that produced the
  transcript** — the same constraint the whole-file rule above states. Re-running
  the same engine reproduces its own error, and two builds of the same family are
  weak evidence. Use the second recognizer only when the current authorization
  already covers its local or external execution; otherwise enqueue the item or
  ask once rather than silently spending money or sending audio away. Route an
  authorized clip through
  `/daymade-audio:asr-transcribe-to-text` and take its plain-text opt-out
  (`--no-diarization`) — speaker diarization on a ten-second clip is noise.
  **Find out what produced the canonical text before you pick the second engine**:
  the transcript's frontmatter or the project's ingest log normally names it (a
  meeting platform's built-in ASR, a local model run). When nothing records it,
  one extra result cannot establish cross-family agreement: use two clip engines
  known to differ by construction, or keep the token Uncertain. When provenance
  is known, the transcript producer plus one different-family clip result is the
  minimum pair; the transcript text is evidence only after neighbouring words
  prove the clip is aligned. **If the only recognizer available is the one that
  produced the transcript**, you may still cut and read the clip yourself, but
  say so: that run is not independent corroboration, the token stays Uncertain,
  and the boundary gets stated the same way the whole-file rule states it.

**Reading the result — and the first row's limit matters more than the row:**

| Engines | Verdict |
|---|---|
| **Agree on token X** | The sound is strongly corroborated, not proven. Reject an unsupported rewrite of X into something that sounds different. If X is unfamiliar, keep it unchanged while checking an authority that is permitted for that token. |
| **Disagree, and one reading is settled by the in-document self-proof** — step 6's conditions, all required: the proof occurrence is verified in the **raw** text, only one of the candidates occurs correctly, and the passage is genuinely *about* that referent | Minimal edit to that reading, recorded like any other fix. **Person names are excluded from this row** — they go to the human gate whatever the clip says. |
| **Don't converge** | Keep the original, enqueue it (the review queue), and wire the clip so a human listens once instead of the agent guessing four times. |

**For an alphabetic token, try an exact local search before the clip.** An
acronym, ticker, or model ID is often written byte-for-byte in project docs,
configs, or the domain ledger; that local lookup is cheaper and does not expose
an unknown internal token to an external service. Use WebSearch only when
existing evidence makes the entity public, or the user explicitly authorizes the
lookup. Whatever a search returns, it licenses no expansion: keep the token the
speaker uttered rather than replacing it with a full phrase.

**Agreement corroborates the sound, not the word.** Cross-family convergence is
evidence about what was pronounced; it does not choose which written word that
pronunciation denotes. For an alphabetic token — an acronym, ticker, or model
ID — sound and spelling are often the same object, so the evidence is stronger.
For a Mandarin homophone it settles much less: engines agreeing on `lì zhì`
leaves `利智` / `离职` entirely open, and the correct written form may be a
homophone neither engine produced. Use the first row only to reject unsupported
sound-distant rewrites; it never overrides in-document self-proof or the human
gate for person names. Tone alone is not sound distance for this decision: a
tone-only difference remains a homophone question for the local authority ladder.

**Cost boundary.** One token costs a download plus several ASR passes. Spend it
only on a **load-bearing** token — one naming an entity, carrying a number, or
anchoring a claim someone will act on — and only after the cheaper rungs have
struck out. Firing it at ordinary disfluency is the over-armed check that trains
operators to skip gates.

That definition asks what the token *is*, which is exactly what you don't know in
the case this rung exists for. Use the operational form instead: **an unresolvable
non-word sitting in a document that will drive a decision is load-bearing by
default** — the cost of one clip is small against a wrong entity in a deliverable.
What the boundary actually excludes is the residue you *can* already read: filler,
repetition, an intelligible common word you merely find inelegant.

**Coverage is still a separate claim.** Clips constrain their own anchors and
nothing else; the completeness rule above is unchanged by this section.

**Example.** If both tight and medium clips return the same unfamiliar
alphabetic token and its neighbouring words prove the window is correct, keep
that token unchanged and search the permitted local authorities for its exact
spelling. Do not replace it with a familiar phrase merely because the phrase
fits the topic.

### Batch pending adjudication — queue-level clip cross-check

Before declaring the batch unit's audio channel blocked, verify that the fetch used the profile
recorded in the artifact's own acquisition channel (the `artifact_key` form
`feishu:<profile>:<token>`): a cross-tenant profile returns the same Feishu 2091005 permission-
denied as a genuine grant gap, so retrying under the acquiring profile is the first probe, not a
permissions change (2026-12-11: both `user` and `bot` identities returned 2091005 under a wrong-
tenant profile; the same minute downloaded cleanly under its acquiring profile with timeline pairing
intact). Only when the correct profile still denies the download does the channel-blocked
disposition apply: every pending row keeps its recorded text-evidence status, do not require the
user to change download permissions, record the channel blockage in the run's `asr_note`, and replay
the batch through this section when the channel restores.

When the original stays on an already authorized remote machine, use the
[source clip adapter](source_clips.md) with the same two-window command below.
It binds the full source hash, source-host identity and clock, avoiding a whole
original transfer. Existing local-file and URL inputs remain available.

The single-token rung above scales to a backlog. A finished native pass often
leaves a queue of pendings whose local ladder is already exhausted (entities,
garbled terms, numbers). Check available audio before handing the entire queue
to the user. The batch unit is *one transcript's own pending rows*, one source
audio, one second recognizer. The tool is
`scripts/verify_queue_audio.py`:

```bash
uv run scripts/verify_queue_audio.py \
  --transcript /abs/path/meeting.md --audio /abs/path/source.wav \
  --time-overrides /abs/path/verified-times.json \
  --engine-script /abs/path/stdout_recognizer.py --outdir /abs/path/audio-evidence
```

It parses speaker turns, maps each pending row to its recorded body line and
verbatim context/`context_offset`, validates the selected occurrence, then uses
its checked media position or an exploratory character estimate. It cuts
tight+medium windows, and writes `<outdir>/results.json` with both windows'
complete recognized text per row. Missing or ambiguous anchors produce an
`anchor_error` result without cutting clips, running recognition or attaching
evidence; re-anchor that queue row before retrying. If the rendered clips have identical bytes, it skips
recognition for that row. A supported suggestion may gain an `音证` citation in
the review queue; this is evidence, not a verdict or a transcript edit. The
exact automatic-attachment gate lives in `verify_queue_audio.py`, with the
operator-facing CLI contract in [script_parameters.md](script_parameters.md#verify_queue_audiopy)
and executable options available through that script's `--help`.

The first character estimate is exploratory. Locate the utterance in the source
audio and supply checked neighbouring words before collecting evidence for a
verdict. Use the [CLI contract](script_parameters.md#verify_queue_audiopy) for
the override schema, clock mapping, result statuses and exit codes. The override
records the operator's checked anchor, not independent proof that the operator
chose correctly. Inspect coverage before comparing readings; failed coverage
cannot distinguish a recognizer miss from an off-target cut. Re-cut only within
the bounded rule below. Evidence collection leaves every row pending until the
separate verdict command.
The executing agent can group several doubts in one utterance and reuse two
distinct windows covering that utterance and its surrounding speech. Use an
already available, authorized second recognizer; local GPU execution follows
`asr-transcribe-to-text`. Keep each window's full output, source-time range and
source identity before adjudicating each occurrence. For the existing local MLX
runner, add `--engine-format mlx-file` and point `--engine-script` at
`asr-transcribe-to-text`'s `transcribe_local_mlx.py`. The helper invokes that owner
through `uv run` once for each pair, with a fresh output directory and offline
model lookup. Prepare the authorized pinned model through the owning ASR Skill
first; missing runner/cache/GPU leaves evidence incomplete rather than switching
models or using CPU. It reads `.txt` plus a complete source-bound checkpoint
manifest, retains logs and records model revision, device, producer, clip and text
hashes. A successful process with missing, empty, stale or mismatched output is
`engine_failed`. Keep other file-output engines on their own workflow until an
explicit adapter exists; do not use progress logs as recognition text.
Written sources settle spelling; acoustic agreement supports a reading, while
conflicts retain the original and pending state. Do not report a clip-only check
as complete independent transcription of the recording.

**Know the timestamp-to-audio mapping before cutting anything.** `ffmpeg -ss`
counts from the start of the media file; the transcript's clock may be
different. The recurring shapes:

- **Straight-through** (local recording, same file): transcript timestamps are
  media offsets. `--speed 1.0`.
- **Uniformly sped-up upload** (e.g. a DJI auto-sync that uploads a 1.3x
  m4a to save minute quota): transcript timestamps run on the *sped-up* clock,
  so a token's position in the original-speed master is `timestamp × 1.3` —
  pass `--speed 1.3`. Recover the factor from evidence, never assume: ratio of
  source duration to platform duration (`ffprobe` on the master vs the
  platform's reported duration), upload logs, or the producer's provenance
  file. A wrong factor puts every clip on the wrong audio, and each window then
  "fails to corroborate" for the wrong reason.
- **Wall-clock start** (platform records the sync/upload time as the meeting
  start): the relative offsets inside the body are still usable, but verify one
  anchor word before trusting any absolute position.

**Long turns defeat the character-ratio estimate.** A timestamp marks the
turn's *start*; inside a multi-minute turn the ratio estimate can drift tens
of seconds (measured: ±70 s on a >90 s turn, enough to land the clip on a
different game segment). Treat the estimate as a starting point, not a cut
line: when a window returns text that visibly belongs to a *different* topic
than the anchor, the offset drifted — re-anchor by sliding ±30–60 s, or by
listening for the turn's *end* (the estimate's error grows toward it). Cap
re-cuts at two; a token that cannot be pinned after that stays pending with
the drift recorded as evidence. A cut that lands silently off-target is worse
than no cut, because "the engine didn't produce the token" reads as
corroboration of a wrong guess.

**A near-floor span needs one gain re-listen before an empty/noisy disposition.** A span near
the noise floor (measured: RMS ≈ −49 dB) can be unreadable in a long window — the engine may
return only the loud opening of the window and skip the rest, so thin wide-window output is a
coverage report, not proof that the span is silent. Before recording "empty window" or
"genuinely noisy", re-cut the disputed span once with a one-shot boost and high-pass
(`volume=20dB,highpass=f=80`) and re-run the same engine. Then:

- Boosted re-run reads the span and is stable → normal matrix.
- Boosted re-run reads the span but the same engine's readings are unstable across runs
  (measured: digit strings differed run to run) → the ladder is exhausted and no reliable
  replacement text exists: adjudicate through the normal verdict command as `kept_original`
  with the row's confidence explicitly lowered in `asr_review` — a terminal disposition on
  sufficient evidence ("no reliable replacement exists"), not a pending state; do not select
  a fluent guess.
- Boosted re-run still empty or unstable → genuinely noisy; the row stays pending.

**A near-floor span needs one gain re-listen before an empty/noisy disposition.** A span near
the noise floor (measured: RMS ≈ −49 dB) can be unreadable in a long window — the engine may
return only the loud opening of the window and skip the rest, so thin wide-window output is a
coverage report, not proof that the span is silent. Before recording "empty window" or
"genuinely noisy", re-cut the disputed span once with a one-shot boost and high-pass
(`volume=20dB,highpass=f=80`) and re-run the same engine. Then:

- Boosted re-run reads the span and is stable → normal matrix.
- Boosted re-run reads the span but the same engine's readings are unstable across runs
  (measured: digit strings differed run to run) → the ladder is exhausted and no reliable
  replacement text exists: adjudicate through the normal verdict command as `kept_original`
  with the row's confidence explicitly lowered in `asr_review` — a terminal disposition on
  sufficient evidence ("no reliable replacement exists"), not a pending state; do not select
  a fluent guess.
- Boosted re-run still empty or unstable → genuinely noisy; the row stays pending.

**Adjudication matrix** (per row, both windows in hand):

- **Both windows support the queue's suggestion** → inspect any attached
  citation and its context. If the gate did not attach one, the row stays
  pending. Resolve separately only when the reading is justified; an audio
  citation never executes `accepted` by itself.
- **Both windows return a different form** → compare it with the original
  transcript and independent authorities. Use `overridden` only for a justified
  replacement; use `kept_original` when the original was right. Do not treat
  recognizer spelling as proof of a person's identity.
- **Clips are identical, a window is empty, audio is genuinely noisy, or the windows
  conflict at the disputed term or its boundary** → leave the row pending and inspect the saved result.
  Do not select whichever reading fits a domain prior or substitute a reasoning
  pass for acoustic evidence.
- **The engine returns a plausible familiar form that contradicts your domain
  prior** — test the prior against the acoustic result. Real case 2026-09-13: an operator "corrected"
  `京剧名段` into `金骏眉` because the lecturer runs a tea business; the
  second recognizer returned `京剧名段`/`西湖风景图` in both windows, and the
  tea reading was the fluent wrong guess. Domain plausibility is a hypothesis
  to be tested, not evidence; identity and exact spelling still need their
  own authority.

**Numbers are the exception, not the rule.** For money/score arithmetic inside
a game or estimate, both windows frequently disagree with each other and with
the transcript (speakers misadd, engines mis-hear digits). A number row that
stays contradictory after both windows stays pending — arithmetic truth is not
recoverable from acoustics.

**Scope.** Run the check on a transcript's *own* queue, not across files. It
checks queue rows only; it is not a completeness claim about the transcript
(that stays with the full-file path above), and it never overrides the
person-name gate: a name the engine spells differently still walks the roster
ladder, and speaker identity is never settled from audio by an agent.

### In-room artifacts are another independent engine (whiteboard and slide photos)

The two-recordings rule above has a cross-modal sibling. When the meeting
produced a written artifact — a whiteboard, a flip chart, a projected slide — a
photo of it is an independent recognizer alongside the recording(s): the second
engine when you have one recording, the third when you have two. Handwriting
fails on strokes (illegible scrawl) and ASR fails on sounds (homophones), so in
principle their errors are largely uncorrelated — that is the mechanism claim;
the yield reported at the end is one observed case (n=1), not a measured rate.

Ask for the artifact before triaging: does a photo of the board or slides
exist? A minutes-pipeline transcript often has the meeting's attachments
nearby; if the owner is not obvious, ask rather than guess. Then locate the
segment where the artifact was **created** — search the transcript for the
artifact's own phrases, falling back to photo-talk cues, the photo file's
timestamp against the transcript timeline, or speaker-turn structure. A
zero-hit grep for a board word is an instrument report, not absence: the
board's words are exactly what ASR may have garbled. And note the photo you
hold may have been taken later than any photo-talk in the text — the talk
locates the writing moment, not necessarily this shot.

Prefer phrase-matching and treat the timestamp fallback as the weakest of the
four, because for relayed media it is not merely absent but *systematically
wrong*: a photo forwarded through a chat app carries the **re-export** time,
not the capture time. Measured on one WeChat-relayed board photo, both the
filesystem creation date and the ms-epoch embedded in its `mmexport…`
filename decoded to the same value — the moment it was re-downloaded, hours
after the meeting it documented. Leaning on that would have placed the
artifact *after* the discussion and argued against a pairing that
phrase-matching then confirmed. So when the file's time says "later," treat
that as unresolved rather than as evidence, and go find the phrases.

**Work board-first, and remember a garbled name reads as fluent text, not as
noise.** For each board token, find the moment it was written and ask what in
that utterance corresponds to it. The ASR side of a name garble is usually a
fluent, semantically unrelated phrase sitting in the right slot (a latin
company name arriving as an ordinary two-word Chinese phrase) — so test the
slot; scanning for gibberish finds nothing. Use the following outcomes:

- **Speech garbled, board legible** — the board spelling wins *only when the
  writer plausibly knows the canonical form* (their own org, their client, a
  name they use daily). A name the writer first heard in that same meeting is
  a same-source error — the writer may have misheard it too — not a second
  engine: route it to the queue. Where this anchor holds and the raw text
  confirms it, it discharges [native_ai_full_workflow.md](native_ai_full_workflow.md)
  step 6's route-to-queue exception for that item; absent it, that exception stands.
- **Board illegible, speech clear** — the spoken words resolve the scrawl.
- **Both channels carry a plausible but different reading** of the same slot —
  that is a disagreement, never a garble-resolution, even when one side looks
  stronger. Enqueue it as an uncertain item ([native_ai_full_workflow.md](native_ai_full_workflow.md)
  step 7,
  `kind: entity`); in a batch it also joins the batch strategy's step-7
  shortlist below.
- **Only one channel has the item at all** (a board word nobody spoke, a
  spoken name never written) — single-source: a lead, not a confirmation.

A fix anchored by both channels clears the bar two independent recognizers
set — **but evidence strength does not change destination routing**. The
The matrix in [dictionary_identity_and_context.md](dictionary_identity_and_context.md) applies in full: real-name /
real-brand rows stay ❌ no matter how well anchored; deterministic non-word
fixes go to `--add` / the roster, context-dependent ones to the domain context
file; the FROM-side collision check and corpus probe still run. When recording
the fix, note which two channels anchored it in the destination itself (the
context file's trap line or the roster's variant line — e.g. `双证:白板+口述
2026-08`).

Observed once (2026-08, one 8-minute write-while-talking segment × one phone
photo): four transcript fixes anchored by the board — two of them company
names neither engine had settled alone — plus three board scrawls resolved
from speech, and one both-sides-plausible disagreement correctly left open.

### Efficient Batch Fix Strategy

0. **Inventory the canonical working copies and their distinct sources.** If upstream correction changed the filed version, compare it with the raw version where available. Check every upstream difference against sound distance and the prior decision or dictionary rule that produced it. Preserve confirmed decisions and revert unsupported rewrites. A copy of the same archived bytes gives no independent source evidence. When only the filed version is available, review it and record the limit.
1. **Run safe Stage 1 on each ready file.** Keep its JSON result and diff with the frozen input. Give each file a single writer and keep evidence attached to the occurrence and version it describes.
2. **Read the complete file and relevant same-meeting evidence before applying changes.** Reuse a verified roster or spelling within its scope. Build the correction list by file, line or time, literal old and new forms, and local context. Test recurring candidates against nearby real uses and route reusable rules through [dictionary identity and context](dictionary_identity_and_context.md).
3. **Apply the supported occurrences and verify the complete diff.** Check exact occurrence counts, speakers, timestamps and intact turns. Keep the reviewed copy and its sidecars available for reconciliation. An unchanged file can be a complete review.
4. **Run the trap scan on each file.** Inspect hits and unparsed declarations. Use [Native review packets and recovery](native_review_packets.md) to verify the expected independent coverage for every Full file and adjudicate returned candidates, including reversals. Missing coverage remains pending.
5. **Resolve uncertainties with available evidence; retain the rest in the background queue.** The agent checks existing source evidence first. If the user cannot or does not want to annotate, preserve the original wording and pending evidence, continue ordinary draft archival, and do not send a mandatory shortlist. Ask only when a consequential task decision requires information held by the user. Apply confirmed occurrences immediately, then use the destination matrix in `SKILL.md`: only recurring deterministic garbles go to `--add`; important people go to the roster; contextual traps go to the domain context; rare sentence-local errors stay file-only. A human verdict proves the occurrence, not the replacement's reusability. Only after every item represented by a retained `*_changes.md` / `*_needs_review.md` report has an explicit disposition may that report be removed. `--close-sidecars --input <file>` decides that mechanically and removes the reports on `closed` (script_parameters.md); moving reports outside the library does not close their items. A version claim that contradicts stale model knowledge is not itself an error; verify current evidence before proposing a correction. No automatic tool decides when a user-only business decision is necessary; the agent applies that boundary.

### Parallel via Dynamic Workflow (large batches)

For a large batch (10+ files), a Dynamic Workflow — one subagent per file, running in parallel — is faster than a shell loop and gives each file full AI attention. These rules were established from prior failures; skipping any of them has caused real damage:

1. **Hardcode the file list into the script — don't pass it through `args`.** A Workflow `args` array of strings containing non-ASCII characters, brackets, or path separators can silently arrive empty: the script sees zero files, no agents spawn, and it exits instantly with something like "no files". Plain alphanumeric tokens pass fine, but file paths should go straight into a `const FILES = [...]` literal in the script body, guarded with `if (!FILES.length) return`.

2. **Scope each agent to exactly one file, and forbid cross-file `grep -r` / `sed` in its prompt.** Left unconstrained, an agent will turn a local fix ("this garbled term → correct term, here") into a global search-and-replace and edit unrelated files that were never part of the batch. State the single file path and an explicit "only edit this one file" instruction.

3. **After the batch, verify with `git diff` before trusting it** (works when the files are under version control):
   - `git diff --name-only` against your intended list — this catches any agent that strayed outside its assigned file. Stop and inspect each stray under the repository's own worktree-safety process; never run a blanket `git checkout`/restore that can discard another writer's work.
   - `grep` the deleted (`-`) lines for invariants that must never change. For speaker-diarized transcripts, that invariant is the **speaker-label lines** — an ASR fix should only ever touch spoken content, never alter or reassign who-said-what. Confirm zero speaker lines were deleted or changed.

4. **Run the aggregated dictionary suggestions through the false-positive filter before saving any of them.** Parallel agents collectively propose far more rules than are safe — and they don't see each other's suggestions, so duplicates and overreach pile up. Keep only unambiguous **non-word → correct-term** mappings. Drop anything whose "from" side is a real word in some context: a common word, or a term that's only wrong inside one domain. A global dictionary rule on a real word silently corrupts every future transcript — exactly what [false_positive_guide.md](false_positive_guide.md) warns about. (In one real batch, ~80 raw suggestions collapsed to ~18 safe ones after this filter.)
