---
name: sol-orchestrator
description: >-
  Coordinates local Codex CLI workers from WorkBuddy, Claude Code, or Antigravity CLI.
  Use for parallel implementation, independent Git review, resuming workers with
  feedback, or the Antigravity /swarm bridge. If asked to install or use this
  Skill inside Codex itself, explain the host choice and skip setup.
---

# Sol Orchestrator

Keep planning, task assignment, integration, and acceptance in the orchestrator.
Use local Codex CLI workers for scoped edits, tests, and independent reviews.

## Check the host first

Use the intended installation or execution host. If the user just asks to
install or run this Skill, the target is the current host.

- **Codex.** Tell the user this Skill adds little inside Codex because Codex can
  already do the work directly. Its purpose is to let WorkBuddy, Claude Code, or
  Antigravity CLI delegate to Codex CLI workers. Point the user to this Skill in
  one of those apps and stop before installing files, registering MCP, or
  launching a worker.
- **WorkBuddy, Claude Code, or Antigravity CLI.** Continue with the setup for the
  target host. Codex CLI is the worker on the same machine.

## Quick Setup

Install Git, Python 3.10 or later, and [Codex CLI](https://developers.openai.com/codex/cli)
on macOS or Linux. Use `CODEX_BIN` to select an executable and `CODEX_HOME` to
select an existing Codex configuration. Check `codex login status` with that same
executable and configuration, and reuse the configured ChatGPT login. If there
is no configured login, run `codex login` and choose ChatGPT login. For a rejected
existing login, use [the recovery steps](#recover-a-failed-turn).
Worker subprocesses remove `OPENAI_API_KEY` and `CODEX_API_KEY` from their
environment and keep the configured login.

**Claude Code marketplace.** Run these inside Claude Code, then reload plugins.

```text
/plugin marketplace add daymade/claude-code-skills
/plugin install sol-orchestrator@daymade-skills
```

**WorkBuddy and Antigravity CLI.** Get the full
[`sol-orchestrator/` directory](https://github.com/daymade/claude-code-skills/tree/main/sol-orchestrator)
from the public marketplace checkout. Keep `scripts/` and `references/` with
`SKILL.md`.

- In the **WorkBuddy desktop app**, open a local workspace and use **Skills →
  Add Skill → Upload Skill** to import the local bundle. Keep a copy at a stable
  local path for MCP registration. [WorkBuddy Skill installation](https://www.codebuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Skills-Market)
- For **Antigravity CLI**, copy the directory to `~/.gemini/antigravity-cli/skills/`
  for user-wide discovery or `.agents/skills/` in the target workspace.
[Antigravity discovery paths](https://antigravity.google/docs/customization-discovery?tab=cli)

Set `SOL_SKILL_DIR` to the absolute directory containing the **active** `SKILL.md`.
For a marketplace install, resolve it from the installed Skill, since the marketplace
cache location changes with the version. For a copied Skill, use the copy path.
Use the same path from any working directory.

```bash
python3 "$SOL_SKILL_DIR/scripts/sol_ctl.py" health
python3 "$SOL_SKILL_DIR/scripts/sol_ctl.py" quota-policy show
```

Look for `login_present: true`, `auth_mode: "chatgpt"`, and an empty `errors` list.
Health reads local login status. Use the first worker below to confirm that the
selected login can complete a model turn. A null `default_model` means that Sol
leaves model selection to Codex.

**Optional MCP registration.** Register the stdio server in the host you use.
Resolve the interpreter and Skill to absolute paths first. Restart or reload
the host's MCP connection after changing the installed version or path.

```bash
SOL_PYTHON="$(command -v python3)"
claude mcp add --transport stdio --scope user sol-orchestrator -- \
  "$SOL_PYTHON" "$SOL_SKILL_DIR/scripts/mcp_server.py"
agy mcp add --type stdio sol-orchestrator \
  "$SOL_PYTHON" "$SOL_SKILL_DIR/scripts/mcp_server.py"
```

For WorkBuddy, add this entry under `mcpServers` in the local workspace's
`.workbuddy/mcp.json`. Replace both example paths with absolute paths on that
machine, using the stable bundle copy for the server.

```json
{
  "mcpServers": {
    "sol-orchestrator": {
      "command": "/absolute/path/to/python3",
      "args": ["/absolute/path/to/sol-orchestrator/scripts/mcp_server.py"]
    }
  }
}
```

[WorkBuddy MCP configuration](https://www.codebuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/MCP-Guide)

For Antigravity CLI workspace-only registration, add the same entry under
`mcpServers` in `.agents/mcp_config.json`.
[Antigravity MCP configuration](https://antigravity.google/docs/mcp/)

Call `sol_health` in the host to confirm the connection.

### First worker

Open a clean Git checkout you may read in WorkBuddy, Claude Code, or Antigravity
CLI. Ask that host to run its first worker:

```text
Use Sol Orchestrator to have one read-only Codex worker summarize this repository's
top-level README in two bullets. Wait for the worker, return its result, and
verify that it changed no files.
```

With MCP, call `sol_spawn`, `sol_wait`, then `sol_diff`. If using the host's
terminal instead, run the equivalent commands below. This consumes one Codex
model turn.

```bash
python3 "$SOL_SKILL_DIR/scripts/sol_ctl.py" spawn \
  --run-id first-run --worker inspect --workdir "$PWD" --sandbox read-only \
  --prompt "Summarize the top-level README in two bullets. Leave all files untouched."
python3 "$SOL_SKILL_DIR/scripts/sol_ctl.py" wait \
  --run-id first-run --worker inspect --mode all --summary
python3 "$SOL_SKILL_DIR/scripts/sol_ctl.py" diff \
  --run-id first-run --worker inspect --no-patches
```

Check the worker's result and confirm that `changed_files` is empty in a clean
checkout. Use a new run ID for subsequent independent runs.

## Run a parallel wave

1. **Assign scope.** Share a `run_id` and `run_goal` across the wave. Give each
   worker a goal, permitted edits, and exact acceptance checks. Assign disjoint
   repository-relative `owned_paths` (`--owned` can repeat). An empty list
   claims the whole workdir. Additional writable roots (`add_dirs` / `--add-dir`)
   also participate in the cross-run collision guard. Use `allow_overlap` only
   for intentional sharing. Treat ownership as scheduling and audit metadata
   and choose the Codex sandbox for actual process permissions.
2. **Dispatch.** Call `sol_spawn` per slice with `worker_name`, `workdir`, and
   `prompt`. The call returns after scheduling. Use `workspace-write` for
   implementation and `read-only` for review. Use `danger-full-access` only with
   explicit authorization for the required access. Inspect
   [Quota Priority](references/quota-policy.md) before choosing a fallback.
3. **Wait and inspect.** Use a single bounded background CLI wait per wave,
   especially under `preserve-orchestrator`. Supply one `--worker` per wave
   member when reusing a run ID. `--summary` keeps workers that finished before
   waiting began. For short interactive waits call `sol_wait`; MCP caps waits
   at 150 seconds, while the CLI accepts up to 3600 seconds. Use
   `sol_status(compact=true)` to inspect active commands, event recency, errors,
   and cache metrics. A timed-out or interrupted wait leaves worker turns active.
4. **Review and rework.** Call `sol_diff` for the run or an individual worker.
   Read `owned_changed_files`, `sibling_owned_files`, `preexisting_dirty_files`,
   and `out_of_scope_files`. Inspect `post_completion_head_drift` on the worker
   diff before attributing later commits. Check whether HEAD preserves the bytes
   of pre-existing tracked edits. Treat lost edits as out of scope even when Git
   reports a clean worktree.
   Verify actual patches and run the relevant checks. When
   `verification_mode: "external_probe"` applies, read
   back the live consumer before accepting. Use `sol_resume` with concrete
   feedback to reuse the worker's `codex_session_id`. Read per-turn
   `cache_hit_pct` from reported usage. Use `sol_cancel` to stop a worker and
   inspect partial changes before assigning the slice again. Cancellation verifies
   the recorded process start identity before signaling. If a live process's
   identity cannot be verified, keep its write scope reserved and check its
   status again before assigning overlapping work.

Override the worker model with `model` / `--model` (for example,
`gpt-6.2-sol` when available in the active account). Spawn precedence is
explicit model, then `SOL_DEFAULT_MODEL`, then Codex's effective configuration.
Resume uses the saved override unless a new one is supplied. Omit
`reasoning_effort` / `--effort` to leave it to Codex. Worker launches default to
disabling configured MCP servers, apps, and external plugins on `read-only`
and `workspace-write`. Set `disable_mcp` explicitly or use `--enable-mcp` or
`--disable-mcp` on spawn. Resume keeps the setting.

### Independent commit review

Run `sol_ctl.py review-manifest --run-id ID` for exact full spawn-base and live
HEAD SHAs, changed paths, and unavailable workspaces. Add `--markdown` for a
readable handoff. Ask an independent read-only reviewer to inspect
`git diff BASE..HEAD` and relevant blobs with `git show HEAD:path`. Review
uncommitted and staged work with `sol_diff`. In shared workdirs, cross-check
manifest paths against ownership before attributing changes. Repeat review at
the actual new head after edits.

### macOS Seatbelt prerequisites

Use in-memory or mocked socket probes when the sandbox denies loopback binds.
For `workspace-write`, use an allowed cache directory or run uv with
`UV_NO_CACHE=1 UV_NO_SYNC=1` in a prepared environment. For `read-only`, use an
existing interpreter and keep probes in memory when temporary writes are denied.
Use a stable read-only SQLite snapshot for checks that would otherwise need WAL
sidecars. Docker, native database setup, browser launches, and
`git merge-tree --write-tree` can need additional host access. Have an authorized
executor run those checks and read back the result.

### Recover a failed turn

Read `error_class` and `latest_turn.stderr_file` in `sol_status` before retrying.

| Signal | Action |
|---|---|
| `auth_error` | Resolve the executable, `CODEX_HOME`, and credential store the worker actually used. Select its intended existing ChatGPT login and retry one read-only worker. If that login is unavailable, follow [Codex OAuth recovery](https://github.com/daymade/claude-code-skills/blob/main/daymade-codex/local-codex/references/oauth-guide.md#remote-account-switch-and-expired-login-recovery). |
| `quota_limit` | Preserve the session and use [Quota Priority](references/quota-policy.md#quota-recovery). |
| `sandbox_error` | Inspect Seatbelt startup errors and the required sandbox privileges before relaunching. |
| `network_error` | Check local DNS, proxy, TLS, and service status before retrying. |
| `timeout` | Inspect partial changes and recent events. After `turn.completed`, a fresh current-turn answer can yield `completed` with `post_turn_hook_timeout: true` and preserved usage. Without a fresh answer, status is `timeout`. |
| `cancelled` | Inspect partial edits before resuming or assigning a fresh worker. |
| `launch_failed` / `exec_error` | Use `health` and stderr to check executable, workdir, flags, or sandbox permissions. |
| `runner_exited_unexpectedly` | Inspect the diff and stderr. Resume if a recorded Codex session survived. |

The runner starts a separate 45s grace window for post-turn hooks after
`turn.completed`, bounded by the remaining `timeout_seconds`. Before Codex
maintenance, run `sol_list_runs(only_running=true)` to scan all recorded runs
past the recent 50-run cap. Cross-check live OS processes for unrecorded workers.

## Commands and resources

The [stdio server](scripts/mcp_server.py) exposes `sol_health`, `sol_quota_policy`,
`sol_spawn`, `sol_wait`, `sol_status`, `sol_diff`, `sol_resume`, `sol_cancel`,
and `sol_list_runs`. The [CLI](scripts/sol_ctl.py) exposes the same operations
(`runs` lists runs), plus `review-manifest`, `summary`, and `prune`. Run any
subcommand with `--help` for its flags. Use `summary --markdown` for a scorecard.
Use `prune --older-than 14` to preview pruning terminal runs and orphan run
directories with no `run.json`. It skips active runs and symlinks. Pass
`--apply` to remove eligible runs after reviewing the dry run.

Set `SOL_ORCH_STATE_DIR` or pass `--state-dir` before the CLI subcommand or to
the MCP server to override `~/.local/share/sol-orchestrator/codex-cli/`. Use one
ledger for all waves that share writable workdirs. Keep prompts, results, and
workspace paths in that local ledger.

Read the [Antigravity /swarm bridge](references/swarm-bridge.md) when the user
requests the native board. Runtime modules include the
[engine](scripts/sol_engine.py), [quota resolver](scripts/quota_policy.py),
[state and locking](scripts/sol_store.py), [process identity](scripts/sol_process.py),
[Git audit](scripts/sol_diff.py),
[Codex event parser](scripts/sol_jsonl.py), and [config fallback](scripts/sol_toml.py).
