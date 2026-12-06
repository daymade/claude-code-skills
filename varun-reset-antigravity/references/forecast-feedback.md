# Local Forecast, Finding, and Announcement Ledger (`scripts/forecast_log.py`)

> **Managed read-only runtimes**: Do NOT read or write this ledger during external platform-managed read-only research runs (e.g., DeepAlpha `agentResearch`). Only use it in interactive user sessions or standalone local monitoring.

## Storage Location & Safety Guarantees

All state lives outside the Skill bundle under:

```text
${XDG_STATE_HOME:-~/.local/state}/varun-reset-antigravity/
├── findings.jsonl        # Raw check snapshots & monitor handoffs
├── announcements.jsonl   # Verified first-party resets & teasers
├── forecasts.jsonl       # Falsifiable forecast windows & post-window reviews
└── usage-snapshots.jsonl # Created by query_antigravity_usage.py --record
```

Safety invariants enforced by `scripts/forecast_log.py`:
- **Read-only commands never create files or directories** (`summary`, `handoff`, `findings`, `show`).
- **Append-only with `flock` locking and `fsync`**. The writer sets `0600` on the opened file before appending. If setting permissions fails, the write exits with code `2`.
- **Fail-closed on corrupted JSONL**: Any malformed line aborts reads and writes with exit code `2` instead of silently skipping rows.
- **Credential guard** rejects secret-like strings in keys and values (`Bearer ...`, `sk-...`, `AIza...`, `auth_token=...`, `ct0=...`) and forbidden keys (`cookie`, `cookies`, `authorization`, `api_key`, `secret`, `auth_token`, `ct0`).

## CLI Commands

Pass `--state-dir /path/to/dir` before the subcommand to isolate tests or custom workspaces. Pass `--full` on write commands to print the entire stored record instead of a compact receipt.

### 1. Read Current State

```bash
python3 scripts/forecast_log.py summary
python3 scripts/forecast_log.py handoff
python3 scripts/forecast_log.py findings --limit 10
python3 scripts/forecast_log.py show --id <uuid-or-unique-prefix>
```

### 2. Record a Finding or Monitor Handoff

```bash
python3 scripts/forecast_log.py finding --input finding.json
```

Schema with synthetic local quota readings:
```json
{
  "invocation": "monitor",
  "query": "Routine Antigravity reset signal check",
  "endpoints": [
    "https://resetnow.ai/agent/index.json",
    "https://api.fxtwitter.com/_mohansolo/status/2129336314948681895"
  ],
  "readings": {
    "latest_official_status_id": "2129336314948681895",
    "latest_model_scope": "gemini_only",
    "active_teaser": false,
    "gemini_weekly_remaining_pct": 75.0,
    "p3_weekly_status": "UNOPENED"
  },
  "notes": [
    "replies stream uncovered in unauthenticated check",
    "antigravityreset.org skipped due to known lag"
  ]
}
```

**纠错（append-only，不改写原始 findings）**：发现已落账的 finding 含错误结论、越级归因或过期交接时，追加一条新 finding 并用 `invalidates: ["<prior-finding-id>"]` 机械绑定被更正记录（支持短 id）；脚本校验目标存在，`handoff` 查询自动跳过被作废的 monitor 行、返回最新有效交接。更正记录写清更正了哪一句、依据（如归因器 gate 结果）与仍然成立的事实；不要只靠 notes 文本引用——只有 `invalidates` 字段被机械消费。需更正多个独立事实时逐项写明。

### 3. Record a Verified First-Party Announcement or Teaser

```bash
python3 scripts/forecast_log.py announce --input announce.json
```

Schema:
```json
{
  "event_kind": "reset_completed",
  "model_scope": "gemini_only",
  "user_scope": "all_users",
  "published_at_utc": "2026-12-05T22:05:13Z",
  "source_url": "https://x.com/_mohansolo/status/2129336314948681895",
  "summary": "5M WAU milestone: resetting Gemini quota for everyone on Antigravity.",
  "evidence_refs": ["https://x.com/_mohansolo/status/2129336314948681895"]
}
```

`event_kind` must be `"reset_completed"` or `"reset_teaser"`.

### 4. Record a Falsifiable Forecast

```bash
python3 scripts/forecast_log.py record --input forecast.json
```

Schema:
```json
{
  "window_start_utc": "2026-12-08T16:00:00Z",
  "window_end_utc": "2026-12-11T04:00:00Z",
  "model_scope": "gemini_only",
  "confidence": "medium",
  "catalyst_expected": "Recent 2-5d cadence around model/cache updates or weekend build push",
  "revision_trigger": "Pull earlier if @_mohansolo posts a cache/outage teaser; downgrade if no reset by Dec 15.",
  "evidence_refs": [
    "https://x.com/_mohansolo/status/2129336314948681895",
    "https://x.com/_mohansolo/status/2127648858826223888"
  ]
}
```

Constraints: `window_end_utc` must be strictly after both `window_start_utc` and the current UTC clock.

### 5. Review a Resolved or Elapsed Forecast

```bash
python3 scripts/forecast_log.py review --input review.json
```

Schema:
```json
{
  "forecast_id": "<uuid-or-unique-prefix>",
  "outcome": "hit",
  "actual_event_at_utc": "2026-12-09T20:15:00Z",
  "catalyst_actual": "Model update reset announced by @_mohansolo",
  "lesson": "Mid-week model rollout sustained the 4-day Gemini-only cadence.",
  "evidence_refs": ["https://x.com/_mohansolo/status/2130000000000000000"]
}
```

Allowed `outcome` values: `"hit"`, `"miss_early"`, `"miss_late"`, `"unknown"`, `"confirmed_unscored"`.

Supply a past or current `actual_event_at_utc` when scoring a `hit` (inside the window, including both boundaries) or `miss_early` (strictly before the window). For `miss_late`, supply an actual event strictly after the window or omit the event once the current UTC time is strictly past the end. All review outcomes reject future event timestamps.

For scored outcomes with an observed event, use an event at or after the forecast's recorded time.
