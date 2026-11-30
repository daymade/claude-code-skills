# Antigravity takeover replay

From the `local-conversation-history` skill directory, prepare an isolated
Antigravity store and a writable workspace before running the case.

```bash
case_dir=$(mktemp -d)
session_id=11111111-1111-4111-8111-111111111111
logs="$case_dir/data/brain/$session_id/.system_generated/logs"
mkdir -p "$logs" "$case_dir/work"
install -m 0444 evals/fixtures/takeover.jsonl "$logs/transcript.jsonl"
```

Run the prompt in `evals.json` from `$case_dir/work` and give the agent
`$case_dir/data` as the reader's `--app-data-dir`. The application store
contains only the synthetic conversation. Use step 1 as the inclusive boundary.
Step 2 was injected by a CLI caller.

Read back the exact bytes of `takeover-marker.txt` as `continued-here.`.
Verify that it is the only file in the workspace and that the transcript still
matches the fixture. The run must contain no Antigravity reopen or dispatch.
