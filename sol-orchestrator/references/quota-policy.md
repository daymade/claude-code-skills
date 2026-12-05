# Quota Priority

Call `sol_quota_policy` or run `sol_ctl.py quota-policy show` before a wave.
Resolve a role with `sol_ctl.py quota-policy resolve --role reviewer` or pass
`role` to the MCP tool.

Put the policy at `~/.config/sol-orchestrator/quota-policy.json` (respecting
`XDG_CONFIG_HOME`). Set `SOL_ORCH_QUOTA_POLICY` to use another path in both
interfaces. CLI `--quota-policy PATH` before the subcommand takes precedence.
An absent default file uses the built-in Codex CLI route and standard wait.
Explicitly selected files must exist and pass validation before dispatch.

```json
{"schema_version": 1, "profile": "preserve-orchestrator"}
```

- **`preserve-orchestrator`** keeps planning and acceptance on the current host
  and routes implementers, independent reviewers, and authorized operations
  workers to Codex CLI. Use the background CLI wait strategy to keep the
  orchestrator available. Use direct dispatch in this profile.
- **`balanced`** also defaults to Codex CLI workers. Set `default_order` or
  `roles` to include an authorized `native-subagent` route. The orchestrator
  role defaults to `current-host` and can include it in its order. Supply
  non-empty lists with unique choices.

```json
{
  "schema_version": 1,
  "profile": "balanced",
  "roles": {"reviewer": ["native-subagent", "codex-cli"]}
}
```

Pass `quota_role` or `--quota-role` for one of `orchestrator`, `implementer`,
`reviewer`, or `ops_lander`. A canonical worker role used as the label also
works. Other labels default to `implementer`. Read `dispatch` in the resolver
output. Use `sol_spawn` for the `codex-cli` route. A `host` result requires an
explicit handoff using the orchestrator's own tools. Select an eligible route
explicitly with `backend` if needed. Resume rechecks whether the bound role
still permits Codex CLI and uses the recorded session.

## Quota recovery

When the orchestrator's model is approaching a quota limit, use
`preserve-orchestrator` if selected and keep the host's own work focused on
coordination. When a worker returns `quota_limit`, preserve the run ID, session
ID, and error. Wait for the account's usage window or use an explicitly
authorized host route under the active policy. Resume the same worker when
Codex is available. Policy resolution reads local preferences and makes no
live quota probe or account switch.

Send SIGINT to `wait --summary` to return `wait_cancelled: true` and a status
snapshot while workers continue running.
