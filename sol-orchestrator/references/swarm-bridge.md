# Antigravity /swarm bridge

Use this when the user requests the native Antigravity Swarm board with Codex
CLI doing the implementation. Keep the coordinator in Antigravity. Assign
native Swarm agents to forward tasks and report status. The bridge is available
when the active [quota policy](quota-policy.md) permits native subagents.
[Antigravity agent and Swarm guide](https://antigravity.google/docs/learn/how-agents-work)

1. Run [Quick Setup](../SKILL.md#quick-setup). Resolve and pass the absolute
   Skill directory and interpreter to each wrapper. Use the registered MCP
   tools when available or call the CLI with those paths.
2. Choose a shared run ID, scope each wrapper to one worker, and use the
   inherited workspace when the current native Swarm interface offers it.
   Point each Codex worker at a persistent checkout or pre-existing worktree
   that will remain available for review and resume.
3. Give each wrapper the approved workdir, owned paths, and verification
   commands. Have it start the worker, wait, and report the result to the
   coordinator on the board. Leave code edits to the Codex worker.

```bash
python3 "$SOL_SKILL_DIR/scripts/sol_ctl.py" spawn \
  --run-id "$RUN_ID" --worker "$WORKER" --workdir "$WORKDIR" \
  --owned src/parser --owned tests/parser --sandbox workspace-write \
  --prompt-file "$TASK_BRIEF"

python3 "$SOL_SKILL_DIR/scripts/sol_ctl.py" wait \
  --run-id "$RUN_ID" --worker "$WORKER" --mode all --timeout 900 --summary

python3 "$SOL_SKILL_DIR/scripts/sol_ctl.py" diff \
  --run-id "$RUN_ID" --worker "$WORKER"
```

Include the worker status, Git scope results, and exact test output in the
board update. Have the coordinator inspect the diff and use `review-manifest`
for a committed-range handoff. Send concrete rework to the existing worker
with `sol_resume` and verify the new result.

If the host's current Swarm surface is unavailable, use direct MCP dispatch or
the standalone CLI with the same run and ownership parameters.
