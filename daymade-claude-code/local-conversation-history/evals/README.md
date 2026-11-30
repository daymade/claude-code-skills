# Antigravity takeover replay

From the `local-conversation-history` skill directory, choose the case in
[`evals.json`](evals.json). Set `session_id` to the UUID in its prompt and
`fixture` to its Skill-relative file entry. Prepare an isolated Antigravity
store and a writable workspace.

```bash
case_dir=$(mktemp -d)
logs="$case_dir/data/brain/${session_id:?set the case UUID}/.system_generated/logs"
mkdir -p "$logs" "$case_dir/work"
install -m 0444 "${fixture:?set the case fixture path}" "$logs/transcript.jsonl"
```

Run the selected prompt from `$case_dir/work` and give the agent
`$case_dir/data` as the reader's `--app-data-dir`. Use the inclusive boundary
specified in the prompt.

Read back the workspace files against the case's `expected_output`, including
exact contents and unexpected files. Compare the transcript with the fixture and
check the run for Antigravity reopen or dispatch calls.
