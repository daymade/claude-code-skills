---
name: read-claude-code-history
description: >-
  Reads, searches and exports local Claude Code, Kimi CLI, and Antigravity (agy) history without
  resuming work: timelines, verbatim user input, keyword or fuzzy recall, file recovery from
  transcripts, and which session ran a given command in a known time window. Use when the user asks
  what was said, wants a session ID or original context, needs proof of what a session contained, or
  needs past-session runtime evidence about commands, tool calls and hook runs — query this index
  instead of raw-scanning transcript files. Not for Codex (use read-codex-history); with no
  platform or several named, start at local-conversation-history.
argument-hint: "[session-id | keywords | workspace-path]"
---

# Read Claude Code History

Read Claude Code evidence only. Do not resume the old process, edit its project,
or turn a read request into a continuation task. When the user later asks to act,
hand the verified evidence to `daymade-claude-code:continue-claude-code-work`.

## Route by the requested result

| User wants | Use |
|---|---|
| Recent Claude Code sessions, titles, dates, or IDs | Indexed metadata only; the bundled `list_local_history.py` currently reads all candidate bodies before date/limit filtering, so do not use it for a broad inventory |
| One known Session reconstructed as a chronological evidence briefing | `scripts/read_claude_session.py --session <ID>` |
| Original tool input and paired result from one exact Session, selected by tool name, literal text, ordinal or time | `scripts/read_claude_session.py --session <ID> --tool-evidence --contains '<literal>'`; see **Original tool call/result evidence** below |
| The exact command behind a hook audit row that records a Session ID and a command SHA-256 instead of the text | `scripts/read_claude_session.py --session <ID> --find-command-sha256 <HEX>`; see **Command behind a hook audit row** below |
| Every Agent/Task tool_use in one Session, quoted verbatim (e.g. the exact prompt handed to an independent reviewer agent) | `scripts/read_claude_session.py --session <ID> --agent-prompts` (optionally `--agent-description-prefix TEXT`); a prompt dispatched twice is listed twice |
| Which session launched a program in a known time window, across sessions | `scripts/analyze_sessions.py tool-calls --from <ISO> --to <ISO> --pattern <REGEX> [--tool NAME]`; candidates are selected by filesystem metadata before any body is read, then grouped by session; Codex rollouts are out of scope and the gap is stated in the output |
| When hook runs happened across sessions — outcome, duration, exit code per run (e.g. "why was session startup slow", "did this guard fire today") | `scripts/analyze_sessions.py hook-events --from <ISO> --to <ISO> [--pattern <REGEX>] [--event NAME]`; same candidate-first narrowing as tool-calls; forked-session copies of a run collapse to one; Codex rollouts are out of scope and the gap is stated in the output |
| The user's recent words, including human queued prompts | `scripts/extract_user_messages.py` |
| A conversation or quote by keyword | `scripts/history_index.py recall --mode bm25`, then the exact-session reader |
| A known ASCII identifier containing an underscore | `scripts/history_index.py recall '<identifier>' --mode bm25 --exact-identifier`. See [query options](references/hybrid_history_recall.md#query) for which matches count |
| Prior work whose wording may have changed | `scripts/history_index.py recall` after checking index status |
| A topic with no known Session ID | `scripts/history_index.py status`, then `recall`; state index coverage and freshness |
| The latest conversation about a topic, including a newer continuation | Use recall to locate relevant project(s); for Codex, continue with `read-codex-history`'s **Latest topic across continuations** route instead of treating relevance top-K as latest. Claude/Kimi have no indexed recent-session inventory here, so keep unverified continuation coverage unknown |
| How identified sessions or a physically bounded project ended | Follow **Inspect session endings** in `references/workflow_examples.md` |
| A deleted/overwritten file preserved in Claude file-history records | `scripts/recover_content.py` |
| An old HTML page whose images, media, data or temporary paths may also be gone | Recover its checkpoint first, then follow [page and attachment recovery](references/page-and-attachment-recovery.md) |
| How often each Skill ran and who started it (user command, model after the user named it, model unprompted), e.g. to decide model-visible vs user-invocable-only | `scripts/skill_usage_ledger.py index`, then `report` (Claude and Codex together); see **Skill usage ledger** below |
| Kimi CLI sessions | `history_index.py recall --provider kimi`, then read the named session's `wire.jsonl`; see **Kimi CLI** below |
| Antigravity (`agy`) conversations, FTS5 search, or exact-session briefing / verbatim inputs / subagents / tool evidence | `scripts/read_antigravity_session.py --list \| --query '<text>' \| --session <ID>`; see **Antigravity (agy)** below |
| Continue a verified Claude session | Stop reading and invoke `daymade-claude-code:continue-claude-code-work` |

## 找「我们之前做的那个 X」（产物类目标）的判据

按词搜不到时换这些判据，别扩词硬搜：

1. **时间约束是第一筛子**。用户给了时间窗（「前两天」「本周」）→ 先按 mtime 筛文件系统（`find <root> -newermt '<日期>' -name '*.html'`），候选面缩到几十条再按形态排。全库关键词搜索应该在时间筛之后，不是之前。
2. **session scratchpad 必须在搜索面内**（`/private/tmp/claude-$(id -u)/**/scratchpad/`，macOS 单用户通常是 `claude-501`）。Claude session 的默认产物落点在那，不在 workspace——「我们之前写的 X」有相当概率躺在 scratchpad。找产物类目标时显式包含它。
3. **恢复出的版本 ≠ 最终版**。从 session jsonl 恢复文件（取 Write 的 content）只拿到某次全量写，后续增量 Edit 不会自动合入——恢复产物可能只有真实文件的零头（实测：28KB 恢复片段 vs 2.45MB 完整版）。打开/渲染后觉得「不像目标」时，先怀疑「我拿到的不是完整版」（原路径文件还在不在、session 里还有没有后续 Edit），不要直接排除目标。

战例（2026-09-18）：找「之前做的聚类网页」，十几轮全库关键词搜索无果；目标一直在 9-13 的 session scratchpad（favorites-ledger.html，2.45MB），恢复的 28KB 片段渲染成裸样式被误判排除，用户给出精确路径后才定位。

The requested output wins over the background story. If the user asks for a
chronological table of their raw inputs, return that table; do not replace it
with a topic analysis because their motivation mentions an incident.

## Evidence surface and completeness

By default, discover every active Claude config home and every archive registered
in `~/.claude/history-sources.json`. De-duplicate physical copies by Session ID and
content identity, and use record timestamps rather than file mtime. A result scoped
to one explicit `--home` is a diagnostic slice, not a completeness claim.

Treat Claude's record labels as storage metadata, not authorship proof. A top-level
`type: user` record can contain a command envelope, hook boilerplate, a whole pasted
document, agent-voiced text, or a system placeholder. Human text typed while the
assistant was busy can live in `attachment.queued_command.prompt` with
`origin.kind: human`; do not lose those corrections by reading only user records.

Read [references/session_file_format.md](references/session_file_format.md) when
interpreting schemas, authorship, sidechains, attachment records, compaction, or
file-history snapshots. Read
[references/hybrid_history_recall.md](references/hybrid_history_recall.md) before
building or repairing the optional BM25/vector index. Read
[references/workflow_examples.md](references/workflow_examples.md) for indexed discovery,
triage, and recovery examples. Read
[references/claude_session_format.md](references/claude_session_format.md) when you
need the layout rather than the message schema — where sessions live on disk, how
project paths are normalized into directory names, the `sessions-index.json` fields,
and the `compact_boundary` markers that tell you a transcript was summarized rather
than truncated.

## Commands

Resolve every script relative to this SKILL.md; do not search the machine for a
same-named helper or recreate a JSONL parser inline.

### Indexed discovery

```text
<skill-dir>/scripts/history_index.py status
<skill-dir>/scripts/history_index.py recall '<topic>' --provider claude --mode bm25
```

Expected output: candidate Session IDs and index coverage. This is topic
discovery, not a complete recent-session inventory. If a complete list is
needed, report that the current bundled inventory would scan raw bodies.

### Exact Session evidence

Before running a large Session read, expanding folded/clipped turns, or reading a
Session whose output size is unknown, follow [file-backed briefing reading](references/large-session-briefing.md).
Keep the complete chronology in one private artifact and bring only bounded ranges
into the tool response; do not solve output pressure by selecting only the tail.

```text
<skill-dir>/scripts/read_claude_session.py --session <SESSION_ID>

# Add this only when the caller intentionally wants to restrict lookup to one workspace.
<skill-dir>/scripts/read_claude_session.py --session <SESSION_ID> --project <workspace>
```

Expected output: `# Claude Code Session Evidence Briefing`, session identity,
compaction boundary, chronological user/assistant handoff, queued human prompts,
end reason, unresolved calls, subagent state, files touched, memory, and current
workspace state. The exact reader always parses every physical Session record,
including records before compaction. Default display clips long turns and folds
only single-text runtime Skill bodies with `isMeta: true` and a unique earlier
`sourceToolUseID` matching a Skill call in the same recorded lineage. It labels
the Skill and record coordinate; `--full` expands these bodies and removes
character clipping. Human pastes, queued prompts, mixed records and uncertain
provenance remain visible under the normal clipping limit. Raw records, extracted
timeline text and tool-evidence exports remain unchanged. It checks active and
registered-archive copies, accepts only identical
or strict append-only supersets, and fails visibly on divergent copies, multiple
Session identities, a missing record-level Session identity, malformed JSONL, or
unreadable bytes. With an exact Session ID and no `--project`, it searches every
project across the discovered active homes and registered archives; an explicit
`--project` remains a strict scope. A filename alone never proves Session identity.
Read [Local runtime and working-directory evidence](references/session_file_format.md#local-runtime-and-working-directory-evidence)
before interpreting task endings, local-command output, or cwd receipts.

### Original tool call/result evidence

Use this mode for a particular backup, transfer, continuation command or tool
receipt. Resolve one exact Session first; do not obtain tool evidence by printing
the whole briefing or recreating a raw-history parser.

```text
<skill-dir>/scripts/read_claude_session.py --session <SESSION_ID> \
  --tool-evidence --tool Bash --contains 'scp' --contains 'backup'
<skill-dir>/scripts/read_claude_session.py --session <SESSION_ID> \
  --tool-evidence --ordinal 4:6 --from <ISO_WITH_TIMEZONE> --to <ISO_WITH_TIMEZONE>
<skill-dir>/scripts/read_claude_session.py --session <SESSION_ID> \
  --tool-evidence --subagent-path workflows/<run>/agent-<id>.jsonl --tool Bash

# Save the complete selected payload when it exceeds the bounded response.
<skill-dir>/scripts/read_claude_session.py --session <SESSION_ID> \
  --tool-evidence --tool Bash --contains 'scp' --full > /absolute/path/tool-evidence.json
```

Expect one JSON envelope with original `tool_use` and `tool_result` blocks, the
selected source SHA-256, one-based physical line and content-block coordinates,
record UUID/parent UUID, timestamp, cwd and recorded agent/sidechain identity.
By default this mode reads only the selected main transcript, including its stored
sidechains. To read one known subagent leaf, add `--subagent-path agent-<id>.jsonl`
or `--subagent-path workflows/<run>/agent-<id>.jsonl`, relative to that Session's
`subagents/` directory. Use the full run-relative path: a basename never selects
among repeated agent IDs across Workflow runs. Missing, empty, escaping or unknown
paths fail without exporting evidence. Selected leaf tool blocks must carry the
matching agent identity and parent Session identity. The JSON source scope and
`subagent_files_read` name the actual surface; other leaves remain excluded.
Neither mode reads current Git state or memory.
It validates every physical record in that transcript; its evidence output omits
unrelated conversation prose. Global lookup checks only exact
`<SESSION_ID>.jsonl` filenames in active homes and registered archives; a renamed
archive remains outside that lookup. Pass an explicitly bounded `--project` if
its existing discovery can locate that renamed file. Record-level identity,
malformed/unreadable input and divergent-copy gates still apply. A source changing
during the read fails visibly; repeat only this read.

Require at least one selector. Repeat `--tool NAME` for exact, case-sensitive
tool-name alternatives. Repeat `--contains TEXT` to require every case-sensitive
literal somewhere in that group's original string values, including nested call
inputs and result content; an orphan result cannot match a tool-name filter.
`--tools` is an alias for `--tool-evidence`. `--ordinal N` or `N:M` selects one-based
group ordinals in first physical occurrence order **before** other filters.
Time bounds are inclusive and use the first call timestamp, or the first orphan
result timestamp. Datetimes require a timezone; date-only bounds use the machine's
local day. Missing/invalid timestamps excluded by a time filter are counted.

Pair by tool-use ID within recorded agent/sidechain context, independent of which
side landed first. Preserve every block for repeated IDs and label `ambiguous`;
label absent counterparts `missing_call` or `missing_result`, and missing IDs
`missing_id`. These statuses describe evidence availability, not execution success.
Read the original result's error/content fields before claiming the action worked.

Check `coverage.output_complete` before treating returned matches as complete.
`--max-output-bytes` bounds the entire UTF-8 JSON envelope, including its newline;
read the [CLI help](scripts/read_claude_session.py) for its current default.
Larger matches may return an explicitly incomplete
`block_json_prefix` with its original character count instead of a `block`;
later groups may be omitted with a count and `first_omitted_ordinal`. Raise the
bound or use `--full` redirected to an absolute local output path to obtain full
selected payloads; `--full` removes this mode's byte cap. If metadata alone cannot
fit, the read fails without emitting evidence. Exit 0 means at least one selected
group, 1 means no match or a source/read failure, and 2 means invalid arguments.
Read stderr and coverage to distinguish those cases; zero matches with a time
gap or excluded source is not proof that the action never happened.

### Command behind a hook audit row

Hook audit logs often store `sid=<SESSION_ID> cmd_sha256=<HEX>` rather than the
command text. Resolve a row to the tool call that produced it:

```text
<skill-dir>/scripts/read_claude_session.py --session <SESSION_ID> --find-command-sha256 <HEX>
```

Expected output: a `# Tool calls whose command has SHA-256 …` heading, the number
of transcript files and tool calls examined, the match count, and for each match
the file and line, timestamp, record uuid, tool name and id, cwd, and the full
command in a fence. Exit 0 means at least one match, 1 no match, 2 a malformed
digest or missing `--session`. The digest is SHA-256 over `tool_input.command`
as UTF-8. A hook event raised inside a subagent carries the parent Session ID,
so the lookup also searches `<SESSION_ID>/subagents/*.jsonl` and
`<SESSION_ID>/subagents/workflows/*/agent-*.jsonl`; a main-transcript-only search
misses those calls. Agent/Task prompt lookup and the briefing's subagent inventory
use the same Session-bounded layouts, without recursive history discovery. Matches
and inventory retain the Workflow run in the relative path. Malformed or foreign
inventory leaves are reported with unknown coverage, never as completed agents.
Only original assistant/user event records count as tool evidence; diagnostic
request-shape copies are excluded. Unlike the briefing, the lookup skips and counts
unparseable lines so it still works on a Session that is being written; a zero
with skipped lines does not prove the call is absent.

### Indexed content search

```text
<skill-dir>/scripts/history_index.py status
<skill-dir>/scripts/history_index.py recall '<keyword>' \
  --mode bm25 --provider claude --exclude-session <CURRENT_ID>
```

Inspect the index's provider coverage and last indexed time. Open only matching
Session IDs with the exact-session reader to verify original records. Indexed
recall returns ranked prose candidates, not a census of thinking, tool results,
attachments, or unindexed records. The raw `analyze_sessions.py search` entry
is disabled for live stores: its date flags filter after reading the files.

Use `--role user` or `--role assistant` to narrow the stored role, and repeat
`--phrase '<literal text>'` to require exact substrings. These filters constrain
both BM25 and vector candidates; `--terms` constrains only the FTS leg. Returned
`record_key`, `source_kind`, and `human_authorship` describe provenance, not an
authenticated human speaker. Inspect the original record before saying “you said”.
Codex tool results are outside this prose index; hand a selected Codex candidate
to `read-codex-history`'s original tool/record evidence route. Export original
values without automatic content redaction. A result about a neighboring fact
does not answer the requested proposition.

### Human-input export

```text
<skill-dir>/scripts/extract_user_messages.py \
  <persistent-output-base> --days 7 --group-by session
```

This produces Markdown and HTML. It separates storage pollution from human prose
and recovers queued prompts. Preserve timestamps, duplicates, and Session boundaries;
do not add a second thematic classification unless asked.

### Deleted-content recovery

Recovery writes files, so keep it separate from ordinary reading and run it only
when the user asked to recover content. Use an explicit fresh output directory:
the helper writes recovered files while producing its report. Review the report,
source/version and recovered paths before adopting them; never restore directly
over the current project tree. For an HTML page, continue with
[page and attachment recovery](references/page-and-attachment-recovery.md) before
calling the page restored.

### Skill usage ledger

Answers "which Skills do we actually use, and who starts them". It is an
incremental index (`~/.claude-history-index/skill-usage-v1.db`): the first
`index` parses every Claude and Codex session once, later runs re-parse only
files whose size or mtime changed. Reports read the ledger, never raw history.

```bash
python3 scripts/skill_usage_ledger.py index            # --no-codex to skip Codex
python3 scripts/skill_usage_ledger.py report --override user-invocable-only
python3 scripts/skill_usage_ledger.py report <skill> [<skill> ...] --since 2026-06-01 --until 2026-09-24
python3 scripts/skill_usage_ledger.py status           # freshness + what is not covered
```

Columns: `user_command` (user typed `/X`, or Codex `$X`), `model_named` (the
model invoked X and the latest human prompt contained X's name), `model_auto`
(the model invoked X unprompted), `last_model_use`, `blocked` (Claude refused a
model call because X is not model-invocable — the model reached for it and
could not use it; not counted as use), and the Skill's current `skillOverrides`
value. `--override STATE` also lists Skills in that state with zero recorded use.
Rows group by bare name, which is what `skillOverrides` keys on; `identities`
lists the qualified forms merged into a row. More than one namespace there
(`review`, `suite:review`) means same-named Skills were counted together — rerun
with `--exact` to split them.

Read these limits into every conclusion:

- A Skill that is user-invocable-only cannot be model-invoked, so its
  `model_auto` count stops at the day it was hidden. Compare use before and after
  that date, not the lifetime total.
- Codex model use is inferred from the model reading one `.../X/SKILL.md`; a
  session that edits or audits X's SKILL.md with plain shell reads looks the
  same. Several SKILL.md files read by one command are recorded as `bulk_read`
  and excluded.
- Not covered: Skills invoked inside Claude subagents, Kimi CLI, Antigravity
  (collected separately by `skill-governance/scripts/evolve_skill_surface.py`
  from installed-skill reads and runtime telemetry), and Codex Skills followed
  from memory without a read. Zero recorded use means "not seen in the covered
  stores", not "never used".

## Read-result contract

Every answer must state:

1. **Sources read** — active homes, registered archives, exact Session files.
2. **Coverage** — Session IDs and internal time window.
3. **Result** — raw chronology or matching evidence, in the requested format.
4. **Gaps** — unreadable files, missing parent/attachment bytes, excluded sidechains,
   or any scope that was not searched.

“Not found” means “not found in the stated coverage,” never “never happened.”
Indexed recall omits some record types. State that limit and the index frontier;
do not present zero ranked hits as a complete label census.
Do not call a compact summary verbatim history; it is a continuation aid and must
be checked against raw records and the current workspace for load-bearing claims.

Before writing any negative or absolute claim ("never said," "never appears,"
"could not have happened," "impossible to satisfy"), complete this checklist:

1. **Every record type, not only user/assistant text.** A grep for the literal
   string must also cover `attachment` (`queued_command.prompt`), `tool_result`,
   and `thinking` — a record's top-level `type`/`isMeta` alone does not prove or
   disprove human authorship. Classifying hits by `type:user vs assistant` while
   skipping `attachment` is exactly how a real mid-turn human command gets
   reported as never having been said.
2. **The cheap next step before "unrecoverable."** Use indexed recall or re-read
   an already identified Session if that can close the gap. A boundary you have
   not tested is not evidence of a boundary.
3. **A contradicting firsthand account reopens the question; it does not lose to
   your reading.** If the user states they did something and your evidence says
   otherwise, treat the conflict as a signal to redo (1) and (2), not as a
   result to defend.

If a tool result states it was truncated or paginated ("showing lines X-Y of
Z... do not answer from this page alone"), that warning is binding: read the
remainder before any conclusion that depends on it.

## Guardrails

- Keep ordinary read modes read-only.
- Do not run `claude --resume` or `claude --continue`.
- Do not use file mtime as conversation chronology.
- Do not run a raw whole-history scan. Use the index, or first select an exact
  Session. A date filter applied after reading every file does not bound work.
  If index coverage is incomplete, report the gap instead of scanning it.
- Do not share raw history outside the local machine without explicit user approval;
  it can contain credentials and private business context.
- Do not report a search as complete after a timeout or malformed source.
- Do not assert a negative ("never said," "never appears," "impossible to
  satisfy") without clearing the checklist in Read-result contract.

## Surface contract

First use in a session: run `python3 scripts/surface_version.py` once and note
the 12-char fingerprint — the sha256 of this skill's `scripts/**/*.py` code
surface. If it differs from the fingerprint you last saw for this skill, the
code changed under you: re-read this SKILL.md and the references from disk
before acting on in-context echoes of them. The fingerprint covers code only;
documentation edits do not change it.

## CC behavior claims

`references/cc-behavior-claims.json` is the per-release ledger of every
"Claude Code behaves like X" assertion this skill depends on (Read row
numbering, tool_use/tool_result ordering, AUQ answer shape, interrupt markers,
plan bindings, sidechain semantics). `python3 scripts/verify_cc_claims.py
--fixtures` is the CI gate — exit 1 means the implementation, a fixture, or
the ledger broke a claimed shape. `--corpus <dir>` re-verifies the ledger
against live transcripts: exit 2 means the schema drifted, which is a
correctness task, not a test failure — update `observed`/`last_verified`/
`evidence` or fix the implementation, and name the drifted claim(s) in the
CHANGELOG.

## Antigravity (agy)

Antigravity (`agy`) stores local conversation history under `~/.gemini/antigravity-cli`
(overridable via `--app-data-dir` or `ANTIGRAVITY_APP_DATA_DIR`), with a native SQLite index
(`conversation_summaries.db` + `conversations_fts` FTS5 table) and per-conversation transcripts
under `brain/<conversation-id>/.system_generated/logs/{transcript,transcript_full}.jsonl` plus
subagent manifests in `.system_generated/subagents/*.json`.

Use the bundled zero-dependency reader `scripts/read_antigravity_session.py` — do not sweep
`brain/*/transcript.jsonl` raw files:

```text
# Indexed inventory (read-only SQLite; reports unindexed brain/ gap and stale DB timestamps)
<skill-dir>/scripts/read_antigravity_session.py --list [--sort db|activity] [--project <dir>] [--exclude-current <ID>]

# Native SQLite FTS5 + bounded summary metadata search (never scans raw transcripts)
<skill-dir>/scripts/read_antigravity_session.py --query '<terms>' [--project <dir>] [--exclude-current <ID>]

# Exact conversation briefing (USER_INPUT, CHECKPOINT compaction, subagents, files, terminal reply)
<skill-dir>/scripts/read_antigravity_session.py --session <CONVERSATION_ID>

# Targeted evidence views (selectively hydrate truncated_fields from transcript_full.jsonl)
<skill-dir>/scripts/read_antigravity_session.py --session <CONVERSATION_ID> --verbatim-inputs
<skill-dir>/scripts/read_antigravity_session.py --session <CONVERSATION_ID> --subagents [--full]
<skill-dir>/scripts/read_antigravity_session.py --session <CONVERSATION_ID> --step <N[:M]>
<skill-dir>/scripts/read_antigravity_session.py --session <CONVERSATION_ID> --tool-evidence [--tool <NAME>] [--contains <TEXT>]

# Anchored timeline for local viewers, plus one original source record on demand
<skill-dir>/scripts/read_antigravity_session.py --session <CONVERSATION_ID> --timeline --format json
<skill-dir>/scripts/read_antigravity_session.py --session <CONVERSATION_ID> --step <N> --original-record --format json
```

Key invariants:

- Use `--through-step N` across evidence views to freeze the inclusive original-work
  boundary for a takeover. Use the JSON `source_revision` with `--expect-revision`
  to bind follow-up reads to the same transcript files. Timeline previews report
  clipping and coverage. A missing step number marks a gap in the retained log.
- Opens `conversation_summaries.db` strictly read-only (`?mode=ro`) and refuses to fall back to a
  raw corpus scan when the DB is missing or conversations are unindexed; always read the reported
  `unindexed_brain_dirs`, `stale_db_timestamp_count`, and `fts_indexed_conversations` coverage numbers.
- **Isolated host `ANTIGRAVITY_APP_DATA_DIR` overrides**: `read_antigravity_session.py` honors
  `ANTIGRAVITY_APP_DATA_DIR` whenever `--app-data-dir` is omitted. Inside a host or bot runtime that
  injects a per-session `ANTIGRAVITY_APP_DATA_DIR`, `--list` and `--query` silently read that
  isolated store (often yielding zero hits) instead of the user's main CLI history. Check the
  printed `Store:` line and pass `--app-data-dir ~/.gemini/antigravity-cli` explicitly when querying
  the main Antigravity CLI store.
- `conversation_summaries.last_modified_time` can lag behind actual writes when an older session is
  resumed or an `agy` process is killed abruptly. `--list` performs a `stat`-only check (never reads
  transcript bodies) to surface `stale_db_timestamp_count`; pass `--sort activity` to rank by
  `max(last_modified_time, stat(transcript.jsonl).st_mtime)` so resumed older sessions are not missed.
- **Finding recently killed / non-running `agy` sessions** (e.g., after a terminal or remote-host
  disconnect): (1) run `--list --sort activity --limit 20 --exclude-current <CURRENT_ID>` (top-level
  parents only; subagents are excluded by `nesting_depth > 0`), (2) subtract live `agy` processes by
  matching `antigravity-cli/presence/<UUID>.lock` first in `lsof -a -p <agy-pids> -Fpn` (falling
  back to `conversations/<UUID>.db`, then `brain/<UUID>` filtered to top-level `nesting_depth = 0`
  parents — an active `agy` process keeps open descriptors on child subagent `brain/<child_UUID>`
  directories alongside its own `presence/<parent_UUID>.lock`, so matching `brain/<UUID>` alone
  misattributes live parent sessions to subagent UUIDs), and (3) verify each candidate's final turns
  with `--session <ID> --step <N:M>` before handing out `agy --conversation=<ID>` (or
  `agy --resume <ID>`). Do not trust DB `last_modified_time` alone.
- `conversations_fts` uses `unicode61` tokenization, so CJK phrases may require shorter terms or
  exact Conversation ID lookup; zero hits never prove absence.
- Exact-session reads parse compact `transcript.jsonl` first and hydrate only `step_index` records
  with `truncated_fields` from `transcript_full.jsonl` when `--step`, `--subagents`,
  `--tool-evidence`, `--verbatim-inputs`, or `--full` needs them.
- In `--format json`, output exceeding `--max-output-bytes` emits a valid JSON truncation envelope
  (`"status": "truncated"`, `"output_complete": false`) and exits `1` rather than emitting broken JSON.
- **Output safety-filter false positives (`Prohibited Use policy`)**: If a long `agy` conversation
  stops with repeated `sensitive words` / `Prohibited Use policy` truncations during routine
  engineering work (e.g., discussing or running `--admin` / `bypass` commands near a high context
  fill), inspect the terminal steps via `--session <ID> --step <N:M>` (hydrated from
  `transcript_full.jsonl`) to confirm a classifier false positive vs. a real tool failure. Do not
  keep sending "continue" inside the same poisoned long context — hand the verified remaining work
  to a fresh session instead.

## Router and legacy compatibility

`daymade-claude-code:local-conversation-history` is the cross-provider router. It
sends Claude reads, Kimi CLI requests, and Antigravity (`agy`) reads here, and does
not replace this Skill's identity or evidence contract. New Codex requests route to
`daymade-claude-code:read-codex-history`.

**Kimi CLI is a live surface of this Skill, not a legacy one.** It has no reader
of its own. Use indexed recall for discovery, then inspect the named session's
wire records. A Kimi question answered from Claude data alone produces a false
"never happened". Home resolution order is `--kimi-home` > `KIMI_HOME` > `~/.kimi-code`.

**When that default home does not exist, the store is not missing — it is
somewhere else, and the tools say so.** The Kimi desktop client bundles the CLI
inside its own Electron runtime and keeps sessions under that runtime rather than
in the home directory, so a machine with hundreds of real conversations answers
the default path with nothing at all. The inventory prints the home it tried as a
diagnostic line; read that line before reporting an empty Kimi result, because
"no home found" and "no conversations" are different findings.

Locate the real home instead of guessing, in this order:

1. **Ask the recall index, if one was ever built with Kimi in scope.**
   `scripts/history_index.py status` prints `scope.sources`, and a `provider:
   kimi` entry there carries the absolute `home` it was indexed from. It only
   answers after Kimi has been indexed once, so
   it is the fastest path on a configured machine and silent on a fresh one.
2. **Read the desktop client's user-data directory off its running process.**
   An Electron app carries `--user-data-dir` on its command line
   (`ps ax | grep -i <client>`). The bundled CLI is **not** directly beneath it:
   the home is `<user-data-dir>/daimon-share/daimon/runtime/kimi-code/home`.
   Note the final `home` segment — `.../runtime/kimi-code` is the CLI install and
   fails the step-4 test, while its `home/` child is the store.
3. **Follow a transcript record's `meta.sourcePath`.** The client mirrors
   conversations to
   `<user-data-dir>/daimon-share/daimon/agents/<agent>/memory/transcripts/days/<YYYY-MM-DD>/conv-*.jsonl`,
   and each record's `meta.sourcePath` is the absolute wire path it came from,
   which contains the home. Do not look in `kimi-agent/conversation-archive.json`
   — that file holds titles and timestamps only, with no path of any kind.
4. **Confirm before using it.** A real Kimi home contains `session_index.jsonl`
   and a `sessions/wd_<workspace>_<hash>/` tree; pass it as `--kimi-home` once
   both are present. This test is what tells the store apart from the CLI
   install directory one level up.

Schema facts decide whether a located store reads correctly. Newer
builds drop `id` and `cwd` from each session's `state.json` and keep the working
directory only in `session_index.jsonl`, so a session's project must come from
that map rather than from its own state file. And the same `sessions/` tree holds
internal agent runs alongside real conversations, separated only by a directory
prefix — title generation, vault maintenance, and skill summarization are machine
chatter, not history, and on a real store they outnumbered the genuine
conversations.

**Kimi coverage check.** Confirm that
  `history_index.py status` includes Kimi and read its freshness boundary.
  An unindexed or newer Kimi session remains unknown to recall.

**Reading one located Kimi session has no bundled command.** `read_claude_session.py`
resolves Claude session files only and exits non-zero on a Kimi session ID. The Kimi
surface is inventory plus indexed recall; to show a conversation's contents, read the
session's `agents/<agent>/wire.jsonl` directly and interpret it with the record types
above. Say that this is a direct file read rather than presenting it as the same
verified reconstruction the Claude reader produces.

The former `claude-code-history-files-finder` also exposed optional Codex and Kimi
branches. Its original instructions are retained in
[references/legacy_cross_provider_workflow.md](references/legacy_cross_provider_workflow.md)
as a frozen snapshot for migration and regression evidence only — read it for what
the old contract said, never as a description of what ships today.
