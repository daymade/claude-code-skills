# Dictionary, identity, and domain-context workflow

Read this file before adding reusable corrections, resolving names, editing the people roster, or maintaining a domain context file.

### Dictionary Addition After Fixing

After native AI correction, review all applied fixes and decide which to save. Use this decision matrix:

| Pattern type | Example | Action |
|-------------|---------|--------|
| Non-word → correct term | 克劳锐→Claude, cloucode→Claude Code | Add for a verified recurring ASR error. |
| Rare word → correct term | 拉行链→LangChain, 哈金费斯→Hugging Face | ✅ Add (verify it's not a real word first) |
| Person/company name ASR error | 卡帕西→Karpathy, Anthropics→Anthropic | For an **important recurring** person/entity and a recurring deterministic garble, use the **people roster** or `--add --domain` as described below. A one-off or rare sentence-local name error is a file-only edit; do not create a reusable rule. |
| Common word → context word | 争→蒸, 减→剪, affect→effect | ❌ Never add as a rule — record the trap + its disambiguating cue in the domain's context file instead (see "Domain Correction Contexts") |
| Correction valid only in a recurring phrase | Phrase-scoped wording | Use a database context rule through the [CLI reference](script_parameters.md#fix_transcriptionpy). |
| Confirmed-correct entity repeatedly reopened | A verified spelling | Use a confirmed-correct record in the [domain context](domain_context_guide.md#format). |
| One-off sentence-local wording | An isolated dictation error | Edit the file only; do not add a reusable rule. |
| Real brand → different brand | Xcode→Claude Code, Clover→Claude | ❌ Skip (real words in other contexts) |
| Real name → different real name | `李明`→`黎明` (two real people in different projects) | ❌ Never a rule — same hazard as real brand → brand, but it corrupts a real person's name. Domain context trap with a disambiguating cue instead (see [native_ai_full_workflow.md](native_ai_full_workflow.md)) |

**The common-word exception.** The
*common word → context word* row (`争`→`蒸`) forbids a **bare** common word as a
rule, because it fires everywhere the word is legitimately used. It does not
forbid the same fix carried by enough surrounding text that the phrase only
occurs in the mishearing — `村里商量` → `<name>商量` is defensible where bare
`村里` would be reckless. **The *real name → different real name* row is not
relaxed by this and never anchored into the dictionary**: keep it in the domain
context file as the row itself says.

That exclusion holds because **the validator cannot be trusted either way on a
person's name.** `--add` runs a jieba check that warns when the FROM side
decomposes into all-known words, and whether a name counts as "known" is an
accident of jieba's dictionary: measured, `李娜商量` warns (`李娜` has frequency
438) while `张伟商量` is silent (`张伟` is out-of-vocabulary, frequency 0). So a
name-anchored rule that passes quietly tells you nothing, and one that warns
tells you nothing either. With no reliable signal on the class whose blast radius
is a real person's name in every future transcript, the row stays out. (The same
reasoning excludes the *real brand → different brand* row: `Xcode`→`Claude Code`
is right in one project and destroys a build log in the next, and no validator
knows which one you are in.)

**Warning versus error, because they end differently.** A `valid_phrase` warning
means *review this by hand*, **not** *it was rejected* — the rule is added and
`--add` exits 0. Before safety scoring runs, any real-word-shaped FROM (`common_word`,
`both_common`, `≤2 chars`, `substring_collision`, or jieba-decomposable phrase)
hits the corpus-probe gate and exits **2** unless `--check-corpus --corpus <dir>`
is supplied (`--force` does not bypass that gate). Once probed, `common_word` and
`both_common` are **errors**: `--add` exits 1 and writes nothing unless `--force`
is also supplied. `substring_collision`
is *both*, depending on which branch fires — a hit against the curated collision
map is an error, while the broader dynamic check is only a warning and the rule
lands. So read the exit status rather than the noise: a loud add may have
succeeded, and a rule you believe you saved may not be in the database at all.
Reach for `--force` only after reading *which* check objected, since it silences
the blocking ones too.

One caveat decides whether an anchored rule is worth adding: anchor to a
**recurring collocation**, not to a one-off sentence fragment. A snippet of one
particular sentence never matches again — it costs a dictionary row, compounds
nothing, and dead rows are what make a domain slow to load and hard to audit.
When even a collocation would be too narrow, the trap belongs in the domain
context file with its disambiguating cue.

**Measure the corpus before you add — the validators can't see your project.**
The built-in safety checks answer "is this a real word in Chinese"; they cannot
answer the question that actually decides a project-domain rule: *"when this
word appears in THIS project's transcripts, is it ever the real meaning?"* That
is empirical, and the evidence is one command away:

```bash
# How does this term actually appear across the project's transcripts?
uv run scripts/fix_transcription.py --probe "候选误识词" --corpus /path/to/transcripts/

# Or probe as part of the add itself (prints the evidence before writing):
uv run scripts/fix_transcription.py --add "候选误识词" "正确词" --domain myproject \
  --check-corpus --corpus /path/to/transcripts/
```

The probe prints per-file counts plus sampled context windows, with the
decision rule attached: every sampled occurrence an ASR error → a bare rule is
safe; any real meaning present → anchored form, or don't add (record the trap
in the domain context file instead); zero occurrences → a bare rule is
zero-risk but compounds nothing. The surprise this kills: intuition says "this
is obviously an error form", and a 30-second sweep finds the word carrying
perfectly real meanings all over the corpus — or the reverse, a "real word"
whose every single in-corpus occurrence is the mishearing, making the bare
rule safe where a word-checker would have scared you off it. Reactivating a
previously disabled short or real-word-shaped rule requires **both** `--force`
(to clear the disabled-row guard) **and** `--check-corpus --corpus <dir>` on
the same `--add` call (see [Re-adding a disabled rule](false_positive_guide.md#re-adding-a-disabled-rule)):
the real-word corpus gate is deliberately not bypassed by `--force`, so dropping
`--check-corpus` on the retry exits 2.

Batch add multiple corrections in one session:
```bash
uv run scripts/fix_transcription.py --add "错误1" "正确1" --domain tech
uv run scripts/fix_transcription.py --add "错误2" "正确2" --domain business
# Chain with && for efficiency
```

## Project-Specific & Person-Name Corrections (`--domain` isolation)

The most important pattern for **recurring, project-specific errors** — person names, project jargon, shelf codenames — is the `--domain` flag. It is also the *answer* to the false-positive worry above: a person-name fix that's right **in your project** (a teammate's name the ASR keeps garbling) might collide with a real, differently-spelled person in someone else's transcript — so it must NOT go into the global (`general`) dictionary.

`--domain` limits where such rules run:

```bash
# Add the rule under an isolated, project-named domain (not 'general')
uv run scripts/fix_transcription.py --add "<ASR-garbled-name>" "<correct-name>" --domain <project>
# Apply ONLY that domain's rules to this project's transcripts
uv run scripts/fix_transcription.py --input meeting.md --stage 1 --domain <project>
```

A rule added under `--domain <project>` only fires when you pass that domain at correction time. This limits exposure; it does not establish the identity of a particular occurrence. The same project may contain a company name or a longer person's name that includes the variant. Apply the occurrence check below before accepting a deferred match; an explicit domain is not evidence for that slot.

### Minimum occurrence checks for name candidates

Inspect the complete name-bearing phrase before resolving a dictionary or cold-read
candidate. Read both roster sources, then distinguish the recorded person's name,
a company/entity slot, an address and a longer name. A known target spelling
answers how that person is written; it does not identify this occurrence.

Use these wholly synthetic contrasts, without adding their mappings:

| Raw occurrence / candidate | Required action |
|---|---|
| `苓可公司预算35万` / a roster variant proposes `苓可`→`Nora` | Keep the company occurrence unless source evidence identifies the company wording. Rejecting this candidate does not disable the person's confirmed variant elsewhere. |
| `让岑若正有这个能力` / a short rule proposes `岑若`→`岑若辰` | Do not manufacture `岑若辰正`. Judge the full `岑若正` name as its own occurrence; preserve it pending identity evidence. A short-match `kept_original` verdict does not settle the longer name's spelling. |

For a safe-mode false positive, record `kept_original` with its occurrence reason.
If the full name remains uncertain, enqueue the complete literal span separately;
retain its context/offset and the original speaker, timestamp and numbers. Keep
ordinary wording on the [written-wording route](review_queue_dashboard.md#written-evidence-for-ordinary-wording)
when supported, or pending when not. Do not turn a one-off adjudication into a bare
dictionary replacement or use `--apply-all` to silence a disagreement.

### Dictionary direction vs review-queue direction conflict

The same word pair can sit active in the dictionary while pending review rows ask for the
opposite direction (real case: `富锦→复锦` active since 2026-07-30, while 2026-11-11 rows
pend `复锦→富锦`). The queue direction usually reflects later evidence the dictionary never
absorbed — the rule was never retired when the verdict reversed. When `--lookup` shows this
conflict, do not let Stage 1's automatic application silently settle the question: keep the
occurrence in its current written form and pending, and adjudicate the dictionary rule
itself (retire or flip with fresh evidence) before the next sweep — the mechanical state
disagrees with itself, and the next sweep would re-apply the stale direction to every new
transcript.

### Stage 1 variant matching

`--apply-domain` trusts rules from the explicitly selected domains for ordinary
risk scoring; without a specific domain selection it adds no trust. Match-time
refusals remain active; text-context vetoes follow the
[Domain Context Guide](domain_context_guide.md#format).
The occurrence guard below can still defer a trusted rule.

Stage 1 matches registered variants against the source once. At the leftmost
matching position, the longest variant starting there wins, including when
deferred, and replacement output is not
matched again. For a same-initial, 2/3-character CJK variant expanded by one
character, an adjacent standalone CJK tail raises the occurrence to review even
with `--apply-domain`; its queue provenance is
`corrections_dict:uncovered_cjk_tail`. A known multi-character following word
(including company suffixes), `的/地/得`, punctuation or whitespace supplies a
boundary; missing segmentation leaves an adjacent CJK tail deferred. This narrow
guard preserves raw text rather than identifying a person or removing a tail.
Explicit override options are defined in the [CLI reference](script_parameters.md#fix_transcriptionpy).

### Why this beats a one-off script (the core value, do not skip)

Facing a transcript — or a whole batch — full of the same ASR-garbled names, the tempting move is a quick `sed` / `python` find-and-replace. **Don't.** That is the single biggest anti-pattern with this skill:

- A throwaway script fixes *this batch* and the knowledge then evaporates: next batch, next week, next project, you rewrite it from scratch. It does not compound.
- The dictionary **compounds**: `--add` once, and every future transcript auto-corrects via `--stage 1 --domain <project>`. Wire that one command into the project's ingest step and the names are fixed forever, for free.
- The dictionary has false-positive protection (short-word warnings, the `audit` command, `--report-false-positive`); a raw `sed` has none and will silently corrupt look-alike words.

**Rule of thumb: recurring, deterministic project error → `--add ... --domain <project>` (it compounds). Never use a throwaway cross-file sed/python replace.** For a genuinely one-time, never-recurring fix, edit only the exact occurrence in the file and stop; a reusable dictionary row would add blast radius without compounding value.

ASR is especially unstable on Chinese names: one person can shatter into a dozen homophone variants (in one real project a single surname+given-name was seen as 13+ `[姓变体]×[名变体]` combinations). Capture every confirmed **recurring deterministic** variant with `--add --domain <project>` so it collapses to the canonical name on future runs; leave rare sentence-local variants file-only.


### People Roster (long-term person-name SSOT)

For **important recurring people** whose names ASR consistently garbles
(coworkers, clients, family, workshop attendees), maintain a **people roster**
markdown file — the SSOT for person names — rather than adding them one-by-one
to the DB. Transcript-fixer auto-loads person-name corrections from this roster
at Stage 1 time when `people_roster_path` is set in
`~/.transcript-fixer/config.json`.

Auto-loading is only one input to name correction, not an identity verdict.
Before changing any person name, directly read both the configured global
roster and the owning project's explicit person roster or alias ledger. The
project source is never auto-loaded, while a direct global-roster read can
surface suppressed, disabled, relationship-only, and not-yet-variant entries
that Stage 1 does not expose. If either expected source is unavailable or the
sources disagree, leave the token unchanged and enqueue it or ask once. Never
use the most frequent spelling in the transcript as identity evidence.

**A high-frequency token that reads as an ordinary word: form of address or ASR
error?** Frequency cannot answer this — it is equally consistent with a nickname
everyone really uses and with one systematic misrecognition. Settle it with a
*co-occurrence* test instead of a count:

- **Real form of address** — the token appears in the same channel as the
  person's own handle or display name, and that person answers under it. A
  WeChat group-archive line shaped `@<displayName> <nickname>` followed by the
  same account replying to the same thing is the double-read; a file title that
  binds the two (`和<full name>聊….md`, opening with the nickname) corroborates.
  Treatment: **no body edit, no dictionary rule** — record it once in the
  project's alias ledger so the next run does not reopen it, and close any queue
  row `kept_original` with the co-occurrence citation in `--authority` (see
  `SKILL.md` step 10).
- **ASR error** — the token appears only where the person is meant, and no
  channel ever binds it to their handle. Treatment: roster variant or domain
  rule, per the rest of this file.

Real case 2026-09-22: a two-character job title occurred 5269 times across the
corpus and no other person in the roster shared the surname. Neither number was
the evidence — the `@displayName`/nickname co-occurrence was, and the resulting
disposition (keep, no rule) was the *opposite* of what a "frequent = established"
reading would have produced. One case: treat the shape as what to look for, not
as a proven general rule.

When the disagreement is about **canonical direction** — one source lists
spelling A as the canonical form with B as the variant, the other lists the
reverse — you have found a defect in the records, not just in this transcript.
Surface the conflict to the user in the same turn, get the direction ruled,
and repair the losing source immediately; a conflict left standing re-decides
itself wrongly on every future run. Two cautions on the evidence you bring to
that ruling: a **count cited inside a context file** ("form A appears 128
times, form B 5") is a point-in-time observation that a historical bad rule
may have manufactured — re-measure the corpus before repeating it, so the
number you lay in front of the user is real rather than inherited pollution
(real case 2026-09: a context file's majority claim was inherited from a
window when a reversed dictionary rule had been rewriting the correct form
into the wrong one; re-measured after the repair, the corpus ran 209:32 the
other way). And no count, however clean, settles canonical direction at all —
the frequency ban above covers identity, and it covers direction for the same
reason: prevalence is not provenance.

### A person absent from every roster: the user-controlled sources come first

**A free-text ledger line is not a registered authority.** The resolve gate
checks the dictionary, the global people roster, registered context rules, and
the review queue only — a 台账 row inside a project `context.md` that the
fixer never loads counts as *not obtained*, and the gate refuses the
convergence with 「全库查无」 (rc=2) even though the line exists on disk. To
spend such a line, first register the fact in a consumable form (a roster row
or a registered context rule, recording the ledger as the authority source),
then resolve. (2026-12-02: a person-name variant backed only by a `context.md`
ledger line was refused and correctly kept pending.)

The frequency ban above says the transcript's own majority is not identity
evidence. It does not say "then guess the nearest homophone". When neither the
global roster nor the project ledger holds the person, **stop converging and go
look where the user controls the spelling.** Those sources outrank every
inference you can make from the audio, because a human typed them:

- **A WeChat group member's own group nickname.** The most productive rung
  found so far — but only one of the three names a chat store holds for a
  person qualifies, and reading the wrong one turns this rung into a fresh way
  to launder a guess:

  | Field | Who typed it | Use for name correction? |
  |---|---|---|
  | `displayName` (group nickname) | **the member, for this group** | ✅ wins when the two disagree |
  | `nickName` (WeChat nickname) | the member, but globally | ✅ usable, and the only field everyone has |
  | `remark` | **you, about them** | ❌ never — validating your own memory against your own memory |

  So do **not** take the name off a chat read: `read_chat.py --talker … --layout ai`
  labels speakers by `remark` first, which is exactly the field that is yours,
  not theirs. Go to the directory endpoint and read `users[].displayName`:

  ```bash
  curl -s --noproxy '*' -G --data-urlencode "keyword=<群名>" \
    --data-urlencode "format=json" "http://<host>:5030/api/v1/chatroom"
  ```

  Training/cohort groups often shape it as `真名-业务方向-期数` or
  `Name-Company-Role`, which hands you the real name and the person's line of
  work at once. The group itself is findable from something the transcript
  already contains — a trainer's name, a brand, a cohort label.

  **`displayName` is sparse; `nickName` is not.** Setting a per-group nickname
  is optional — measured 2026-09-16 in a 34-person cohort group, 7 had one. All
  34 had a `nickName`. Treating the other 27 as unreachable is what leaves a
  cohort mostly unregistered, so read both: the group nickname decides the
  canonical spelling when the two disagree, and the WeChat nickname is what you
  have for everyone else.

  A `nickName` is often decorated, and the real name is usually still in there:
  `文案有为王乙霖🐱京杭传媒` → 王乙霖 (a *fuller* name than the group nickname's
  `乙霖`), `踏雪无痕（戊悦）` → 戊悦, `Eric@己强|某商学院` → 己强, `HerX庚流` → 庚流.
  Take the name, record the decorated form as `别名`, and never convert either
  into an `ASR 变体` — a 花名 is a name the person actually uses, not a mishearing,
  so it is findable but never rewritten. Still never fill a gap from `remark`.

  **Register the whole group, not just the names today's file needed.** The
  roster's second job is answering "is this string even a person" *before*
  anyone decides it is an ASR error, and that only works for people who are in
  it. Same 2026-09-16 cohort: 6 of the 34 had entries, and the two names that
  got overwritten with phonetic neighbours were both in the unregistered 28.
  A member with no known mishearing still gets a `###` entry with `身份` — it
  costs one line and it is the line that refuses the collapse.
- **Project delivery docs, attendee lists, contracts, reimbursement ledgers** —
  already rung 2 of the native ladder; the point here is only that they are not
  optional once the rosters come up empty.
- **Anything the user typed in chat** around the meeting window (rung 4).

Then read the roster entry the group hands you *as a name*, not as a variant to
be normalized away.

**Real case (2026-09-16, cost two wrong fixes shipped to a pushed commit).** A
post-class debrief named a classmate four ways across one file — `乙林/乙琳/乙玲/
乙灵` — plus a second person as `丙胜/丙盛`. Neither was in the global roster nor
the project ledger. Both were "resolved" by collapsing each family onto its
transcript-majority form, which is exactly the banned move; the two fixes went
out in a commit. The user then pointed out that the class had a WeChat group,
whose nicknames read `乙霖-老板IP操盘-第一期` and `丙盛-ip变现-第一期` — **both
canonical forms were the minority spellings, and both of my fixes were wrong.**
One `--find` would have settled it before any edit was made.

**The shape to remember: a homophone family with no roster entry is a question,
not a coin flip.** Enumerate the family, find the user-controlled source, and if
none is reachable leave the raw form and enqueue `kind: entity`. What you must
not do is pick whichever variant the transcript used most — that manufactures a
confident wrong name that then gets committed, quoted into notes, and swept into
a dictionary rule where it keeps firing.

**Recording it:** once the group settles a canonical name, write both sides
where they compound — the roster's `ASR 变体` line (listing every observed
misspelling, explicitly marked as misspelling) *and* the domain context file,
where you also name the group as the authority for that project's people so the
next run reads it instead of re-deriving. A project whose people live in a
nicknamed group should say so in its context file, with the room's findable
label.

**The engine now refuses the banned move at both write points.** Everything
above was prose when the 2026-09-16 pair shipped; it is since a fail-closed
gate (`scripts/core/name_convergence_guard.py`), not a reminder. The gate
fires when the mapping is a person-name question — the review item's `kind`
is `entity`/`homophone`, or the pair is 2-4 CJK characters one edit apart
(the phonetic-neighbour shape, so `--add` is gated without any kind) — at
`--resolve-review --decision accepted|overridden` and at `--add`, and decides
in order:

| The target form is… | Verdict |
|---|---|
| a roster `###` entry, or an ACTIVE dictionary rule's `to_text` | pass — converging onto a claimed canonical form is the ordinary correction |
| ONLY someone's recorded `ASR 变体` | refuse, naming the canonical — rewriting onto a documented mishearing manufactures the error |
| found NOWHERE (dictionary / roster / context rules / **decided** queue rows) AND the evidence names no authority | refuse — the majority-collapse shape verbatim; the message names the exits (`--enqueue-review` `kind:entity`, or name the authority) |
| evidence names an authority — roster line / 名册 / group `displayName` / 群昵称 / 用户…裁决 / 音证 / 音频 / StepFun / dashboard | pass |

Additional invariants keep the gate honest. A PENDING review row never counts as a claim:
at resolve time it is the question testifying for its own answer, and the
incident pair would otherwise read "claimed" at its own accept. And `--force`
buys nothing past the gate — the missing piece is named evidence, not
confidence. `--add` has no evidence field, so `--note` doubles as its
authority channel at the name-convergence check and is persisted to `corrections.notes` (omitted or whitespace-only `--note` stores `NULL`).

Sibling `--add` gates run alongside it. An OPEN review source or any appended candidate
containing the literal FROM refuses the add, including a longer phrase containing
it: the replacement would rewrite an undecided question. Resolve those rows first.
A different source merely proposing the same TO remains pending and does not block
the new rule. And a real-word FROM (common word
/ ≤2 chars / substring of common words / jieba-decomposable phrase) refuses
without `--check-corpus --corpus <dir>` on the record — 真实词只能作 context
rule（`--add-context-rule`）或先 `--probe` 标定, because the add-time
validators can only say "it is a real word in Chinese", never "how often it
is real in this corpus".

**Unlock order for a ruled family.** A user ruling makes the canonical form
authoritative, but the resolve gate reads machine-readable claims only, and
`--add` is refused while its FROM would rewrite an OPEN source or candidate. The working sequence:
`--add-context-rule <variant> <canonical>` first — anchored context rules have
no person-gate and no OPEN-row block — which puts the canonical form into the
"context rules" lookup class in the table above; then resolve each OPEN row
with `--authority` citing the rule or the ruling. Prose citations like
「context.md 台账行」 in `--authority` fail `target_unknown`: the gate reads
artifact classes, not prose. (2026-10-28: first applied end-to-end on a
21-variant person-name family.)
```markdown
### Ada Lovelace
- **ASR 变体**: Aida, 艾达

### 小明
- **身份**: 项目组成员            # 身份 alone is a complete entry
- **别名**: 「小明 M2」            # findable, never rewritten; quote if it has spaces
- **ASR 变体**: 晓明, 小铭          # optional — only for forms actually misheard
```

**Each field line has a distinct job.** `ASR 变体` is the only one that changes
text: each variant is rewritten to the heading. `别名` and the heading itself are
*findable but never rewritten* — `--lookup` reports them so "is this string a
real person" is answerable, while nothing edits them. That distinction is why a
花名 goes on `别名`: `踏雪无痕` is a name its owner uses, and auto-replacing it
with `戊悦` would destroy information, but a run that cannot find `踏雪无痕` at
all is one step from deciding it is a mishearing of something else.

So an entry with no `ASR 变体` line is not a dead entry. It is the normal state
for someone who has never been misheard, and it still does the roster's other
job. Write it for every person you know about, not only the ones a file has
already gotten wrong.

**The shape is load-bearing and a wrong one fails silently.** The loader keys on
the `###` heading and on `- **别名**:` / `- **ASR 变体**:` lines under it. Write
the same facts as a bullet list, a table row, or under a different heading level
and nothing is loaded — no warning, no error, exit 0. The entry looks filed and
is inert. A 34-person cohort written up as a markdown table scored zero on every
one of them while reading, to a human, like a complete ledger.

Cheap verification checks catch silent load failures. The run prints what it actually took:
`👥 People roster: +N person-name corrections (people.md)` — N should climb by
roughly the variants you added. And `--lookup <the canonical name>` should
answer from the roster; a `no trace anywhere` on a name you just filed means the
shape is wrong, not that the file is unsaved. (2026-09-16: six new people were
added as `- **Name**（role）— **ASR 变体**：…` bullets; `--lookup` returned zero
for every one of them, and the rules were dead until they were rewritten as
headings.)

Both example shapes are worth copying. An English given name spoken inside
Chinese speech produces misspellings (`Aida`) and
Chinese transliterations (`艾达`), while a Chinese name produces homophone
variants (`小铭`). List only the misrecognized name token, not a whole
honorific-bearing form: the `小铭` rule can correct `小铭老师` while preserving
the spoken `老师`; a whole-string `小铭老师` roster entry would wrongly replace
the honorific too. List only forms that actually recurred and are safe to reuse.

**Bare numbers are refused at load, not merely deferred.** A numeric variant
(`95` → a person) matches timestamps, scores, and prices in every transcript,
so the roster loader rejects it with a loud stderr warning instead of letting
the risk gate defer it a hundred times, and `--add` / `--import` likewise
refuse a pure-digit FROM with an error that `--force` does not override. A number genuinely heard as a name in
one recurring context belongs in the owning domain's context file as a
cue-scoped trap, never on `ASR 变体` or in the dictionary. (Real case 2026-09:
a roster line carrying a numeric variant deferred 122 items across five files
in a single rerun — most of them `.950` millisecond timestamps.) The refusal
covers decimal digits only; CJK numerals (e.g. 九五) are ordinary real-word
variants — they load, defer under safe mode, and stay a human-judged class
like any other common-word variant.

**A single surname plus an honorific is refused the same way.** `朱老师` or `王总`
names everyone with that surname, so one person's misheard surname recorded as a
variant rewrites people who were named correctly (real case 2026-09-07: seven
such variants from one meeting turned an unrelated `朱老师` into a different
person). The loader refuses a one-character surname followed by `老师`/`老師` or
`总`/`總`, and `--add` / `--import` refuse it as a FROM — `--force` does not
override it either. A given name plus an honorific
(`明源总`) and a bare misheard name token (`小铭`) still load. When the mapping
really holds only under a cue, put it in the owning domain's context file.

**Keep legitimate aliases out of the replacement field.** An English name,
Chinese full name, and nickname may all identify one person while each remains
correct speech. Record that identity relationship in the roster's relationship
context or the owning domain's alias ledger, but put only observed ASR
*misrecognitions* on `ASR 变体`. Do not turn a confirmed English-name / Chinese-name /
nickname relationship into replacement pairs; doing so rewrites words the
speaker actually said. Public examples must stay synthetic rather than copying
a real person's aliases.

**Setup** (once):
```bash
# Edit ~/.transcript-fixer/config.json and add:
#   "paths": { "people_roster_path": "/path/to/people.md" }
```

After this, every `--stage 1` run automatically merges roster corrections
(in-memory only — never written to DB). The DB always wins on conflicts, so the
roster fills gaps without overriding hand-tuned entries. See
`scripts/core/people_roster.py` for the parser.

**Precedence is asymmetric because the roster is global while disabled-rule suppression is domain-scoped:**

1. A DB rule active in the run's domain wins.
2. Otherwise the roster supplies the pair.
3. **Unless** the pair is disabled in the run's domain — then the roster copy is
   suppressed too, and the run prints `🚫 People roster: N variant(s) suppressed`.

That suppression is per-domain, so retiring a pair with `--report-false-positive
--domain A` does **not** retire it under `--domain B`: the roster is global and
nothing vetoes it there, so the rule keeps firing in B. That is intended (a
false positive in one domain is often correct in another), but it means "I
disabled it and it still fires" almost always means *a different domain* —
check that before editing the roster, which stops the pair everywhere at once,
including in other projects sharing the same file. `--report-false-positive`
now names the domains where the pair is still active, and exits `3` (already
disabled here) or `4` (roster-only, no DB row to disable) so automation can
tell those apart from a real failure.

**When to use the roster vs `--add` to DB:**

| Person | Go to | Why |
|--------|-------|-----|
| Long-term recurring (coworker, client, family, workshop attendee) | **people.md** | SSOT with relationship context; survives DB resets |
| One-off / minor name | **Exact transcript file only** | A rare occurrence does not justify reusable state; do not add it to the DB or roster |

**Name-variant explosion — one person, every initial consonant.** A person
whose name a diarizer labels once can still shatter in the body into a whole
family of variants, sometimes across *different initial consonants* (h/f/w/g/zh
all heard for one surname in a single 56-minute call — real case 2026-08-08:
one speaker surfaced under seven different surname-initials). This is not a bug
to chase per-variant; it is the canonical-name problem in disguise. Handle it
as a unit:

1. **Fix the canonical FIRST** — ask the user or use a confirmed
   human-annotated diarization label, settle one spelling, and only then sweep.
   An auto-assigned label, or one whose provenance is unknown, remains a
   candidate and must follow the verification ladder below. A variant family
   resolved without a canonical produces seven half-fixes and a confused roster.
2. **Sweep every variant in the file in ONE pass** (single-file `sed` with all
   variants in one command, then re-grep to zero), not variant-by-variant.
3. **Record the whole family in the roster's `ASR 变体` line** — every form
   you actually saw, including the weird ones. The next transcript will
   produce new members of the family, and the roster is what keeps the
   canonical stable while the family grows.
4. **Preserve honorific forms (`X老师` / `X总`)** — an honorific is what a
   speaker actually said, so never store the whole honorific-bearing phrase as
   a variant that maps to a bare name. Sweep and record only the misrecognized
   name token inside it; that lets Stage 1 correct the name while retaining the
   spoken suffix.

**Mid-turn verdicts land immediately — reusability is a separate decision.**
When the user answers a name/number question while you are still working (a
mid-message correction, a one-word answer to your shortlist), fix the file in
the same turn. Then run the destination matrix above. Add only a recurring,
deterministic ASR variant; update relationship context for a confirmed identity;
leave a rare sentence-local mishearing file-only. The user's answer is the
strongest source for what this occurrence says, but it does not prove that the
same from→to pair is safe on future transcripts. A user verdict that
contradicts your search results is still the verdict winning, not an anomaly to
double-check.

**Verdict shapes that need distinct handling.**
- *"Fix this occurrence — never a rule."* The user confirms the swap for the sentence in front of you while explicitly forbidding the standing pair. Landing spots, all in the same turn: the file edit; a caution line in the owning roster or domain context ("A→X forbidden as a rule — one-off mishearing, judge per occurrence"); if a queue item exists for this occurrence, its `decision_note` quoting the prohibition verbatim — a mid-turn chat verdict often has none, and in that case do **not** manufacture a queue item just to hold the note, the caution line is the carrier; and *nothing* in the dictionary. The verdict fixes one occurrence; the recorded prohibition is what saves the next session from compounding it.
- *A rejected merge is not a person.* `kept_original` — or the user rejecting your merge candidate — settles only that the text stands as written. It does not establish that the token is a real entity, and it does not license creating a roster entry asserting real-personhood for a token you know nothing about. Roster entries require positive identity knowledge (who this person is, from the user or a ledger); manufacturing an entry from the negation of your own wrong guess poisons the very SSOT the next run reads. If the user then tells you the token is nobody, or names the actual person, *that* is the fact to record.
- *One token, two real referents — within one domain.* The same garbled string can be a mishearing of person X in one file and person Y in another — same week, same engine. Once a verdict reveals that, record **both** directions as trap bullets marked `禁裸词` in the owning domain's context file (the veto machinery under "Domain Correction Contexts" below demotes any same-FROM dictionary rule, and `--scan-traps` then surfaces each new occurrence for per-case enqueue); there is no dictionary-safe form of "A sometimes means X, sometimes Y" *in the same domain*. The cross-project escape hatch is narrower than it looks: if the two referents separate cleanly by project, domain-scoped rules (`A→X` under `--domain P1`, `A→Y` under `--domain P2`) are the domain-isolation section's sanctioned move **only when the FROM token is garble-shaped** — when the FROM is itself a plausible real name, the matrix's *real name → different real name* row still wins, because a P1 transcript can always mention the person from P2.

## Domain Correction Contexts (per-domain AI priors)

During [native correction](native_ai_full_workflow.md), read the transcript's
domain context before triaging. Use the [context location](domain_context_guide.md#location)
and [format/template](domain_context_guide.md#format) maintained in the Domain
Context Guide; keep project knowledge outside the installed Skill bundle.

What must NOT go in a context file: hard replacement rules. `减→剪` as a rule belongs in NEITHER the context file NOR the dictionary — the file primes your judgment with priors and cues; it never authorizes blind replacement. Every fix still goes through the confidence triage in [native_ai_full_workflow.md](native_ai_full_workflow.md).

Maintenance loop (mirrors the dictionary's `--add` habit): when a native session surfaces a **context-dependent** recurring error — you fixed it here, and it'll recur in this domain's future transcripts — append it to the domain's context file with its disambiguating cue. Deterministic non-word/name fixes keep going to `--add --domain` / the roster as before.

Note: the cue prose itself is consumed by the **native workflow** (the agent reads the file); API mode (`--stage 2/3`, the backup channel) does not inject contexts yet; Stage 1 consumes only the [machine-readable annotations](domain_context_guide.md#format), never the cue prose.
