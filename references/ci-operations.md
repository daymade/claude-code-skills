# CI operations

Use this procedure when a marketplace PR check is pending or red, or when extending
its temporary-Git tests.

For CI demand, allowance/storage blocks, notification noise or repeated checks,
start with [github-ops' CI demand workflow](../github-ops/references/ci-demand-and-notifications.md).
For runner eligibility, resource limits or persistent-cache acceptance, use its
[runner acceptance](../github-ops/references/workflow_operations.md#self-hosted-runner-capacity-and-acceptance).

Keep runtime definitions in their executable owners:

- [ci.yml](../.github/workflows/ci.yml): jobs, environments, installation commands,
  conditions and job deadlines. Inspect any command-specific timeout there before
  treating the job deadline as a timeout for each command.
- [test-suites.txt](../scripts/ci/test-suites.txt): admission criteria and registered suites.
- [select_registered_suites.py](../scripts/ci/select_registered_suites.py): diff-based
  suite selection and fail-closed on-demand tool flags (`need_*`).
- [run_registered_tests.sh](../scripts/ci/run_registered_tests.sh): dispatcher commands,
  file selection and aggregate failure status (runs `python-unittest` suites via
  [run_unittest_parallel.py](../scripts/ci/run_unittest_parallel.py)). This runs the
  registry, not every workflow step.

## Repository PII dispatch

Read [.githooks/pre-push](../.githooks/pre-push) for the delegated PII stage's
runtime selection, timeout override and cap, then inspect its referenced shared
runner and guard. Keep those values in the executable owners. The PII stage's
deadline does not measure or bound the entire Git push. Diagnose completed scan
receipts through the guard's existing operating SOP before requesting another scan.

Treat the public PII stage as fail-closed. Missing or non-executable guards,
missing publication runtimes, repository-controlled guard/runtime paths, and
missing, malformed, truncated or incomplete repository worktree inventories all
block the push with exit 2. Restore the external guard or required runtime
through its owner, then retry the normal push. Do not report a mainline-only run
as a successful PII scan, weaken the dispatcher, or bypass it.

Use [test_pii_hook_dispatch.py](../scripts/ci/test_pii_hook_dispatch.py) for the
actual delegation boundary, publication-budget arguments and failure propagation:

```bash
python3 -m unittest discover -s scripts/ci -p test_pii_hook_dispatch.py -v
```

## Bind the check before diagnosing it

Read the PR head, the current required checks and the
[live base branch](../github-review-pr/SKILL.md#1-resolve-the-pr-and-capture-an-evidence-ledger).
Resolve the run and job from the check links, then read their step status and
timestamps. Use the [tested-input procedure](../github-ops/references/ci-demand-and-notifications.md#3-remove-unnecessary-demand-before-moving-execution)
when comparing the PR SHA with the tree the workflow checked out.

Set `BASE_REPO` and `PR_NUMBER` for the PR. Set `RUN_ID` and `JOB_ID` from its
required-check links before running the log queries.

```bash
gh pr view "$PR_NUMBER" -R "$BASE_REPO" --json headRefOid,baseRefName,mergeStateStatus
gh pr checks "$PR_NUMBER" -R "$BASE_REPO" --required
gh run view "$RUN_ID" -R "$BASE_REPO" --json headSha,status,conclusion,jobs
gh run view "$RUN_ID" -R "$BASE_REPO" --job "$JOB_ID" --log
```

Read the selected job's runner ID/name and labels through github-ops'
[job metadata recipe](../github-ops/references/workflow_operations.md#viewing-job-details).
The REST jobs response supplies those fields; `gh run view --json jobs` supplies
step status but does not expose runner identity.

Compare the same job on a recent main run. A missing live log leaves command-level
progress unknown; step timestamps, a live PID or silence alone do not establish
download progress, a dead runner, or a hung test. Read the job's workflow at its exact
commit and any terminal annotations to distinguish its deadline from manual cancellation.
For GitHub readback and authorized reruns, use
[github-ops](../github-ops/SKILL.md) and its
[workflow operations](../github-ops/references/workflow_operations.md).

## Classify the failure from the original output

| Evidence | Meaning and next action |
|---|---|
| Dependency-install step is active or failed; suite step never started | Tests are unrun. Read the installation command, download/retry output and deadline; do not call this an assertion failure or assume a runner fault. |
| Bootstrap rejects the runner's `timeout` before APT | Read the image in `Set up job` and the [APT helper's prerequisite](../scripts/ci/apt_install_bounded.sh); reconcile the job's `runs-on` in the workflow with that dependency. Keep the deadline check. Before accepting an image change, run the helper self-test, real dependency installation and the complete job, including its additional steps. |
| A test traceback points to an assertion or implementation exception | Preserve the exact failing input and compare main. Reproduce the affected suite before changing its implementation; do not weaken the assertion to obtain green. |
| Test body completed, but traceback ends in `TemporaryDirectory.cleanup` / `rmtree` | Fixture lifecycle failed. Inspect the fixture's subprocess ownership and cleanup; a passed assertion does not make the suite pass. |
| A suite reports `PASS`, then a valid next row is truncated, rejected as an unknown runner, or skipped | [Replay the dispatcher boundary](#replay-a-damaged-suite-selection). |
| A readiness poll reads partially written subprocess state | Inspect the producer's write contract before interpreting malformed input. Only a bounded readiness wait may retry a transient parse error; the deadline, terminal receipt and lifecycle assertions must still reject missing or corrupt evidence. The interruption regression is owned by [test_materialize.py](../daymade-skill/skill-creator/tests/test_materialize.py). |

When evidence establishes an installation/environment failure, keep that result and
the unrun steps visible. An authorized retry must bind the same candidate and unchanged
inputs; verify the new runner, actual installation result and final required-check state.
If a release's browser download endpoint repeatedly fails, compare the pinned asset
through the official release API before changing the installer in
[ci.yml](../.github/workflows/ci.yml). Accept recovery only after installation,
the scanner's positive control and the repository scan all succeed.
Do not loop reruns while the cause remains unknown or replace a required check with an
unrelated local green run. Local reproduction must use the workflow's relevant environment
and declared dependencies; preserve prior valid results when their inputs have not changed.

## Replay a damaged suite selection

Compare the saved selection with the dispatcher log in execution order. In
[the video-comparer repair](https://github.com/daymade/claude-code-skills/pull/1612),
FFmpeg read inherited stdin and truncated the next suite's runner name.

On the candidate tree, copy the affected adjacent rows into a temporary selection
in their original order. Use the runner and suite path columns from the
[selector output](../scripts/ci/select_registered_suites.py). If copying from
the registry, omit its dependency-prefix column where present. From the repository
root, set `REPLAY_SELECTION` to the absolute path of that file and run:

```bash
scripts/ci/run_registered_tests.sh --selection "$REPLAY_SELECTION"
```

Check that each selected suite has a `PASS:` line and that the final count matches
the selected rows. To isolate registry ownership from an individual suite's
dependencies, run the [dispatcher regression](../tests/test_registered_suite_selection.py):

```bash
python3 -m unittest discover -s tests -p test_registered_suite_selection.py -k DispatchTests
```

## Deleted-target Markdown links

Use [the checker](../scripts/ci/check_deleted_markdown_links.py) after moving or
removing tracked paths. Bind the baseline and final integrated candidate, then
inspect every Markdown consumer in that candidate, including files outside the
original diff:

```bash
repo="$(git rev-parse --show-toplevel)" || exit 1
base="$(git rev-parse '<base-ref>^{commit}')" || exit 1
candidate="$(git rev-parse '<final-candidate-ref>^{commit}')" || exit 1
uv run --directory "$repo/daymade-skill/skill-creator" --frozen \
  --with markdown-it-py python "$repo/scripts/ci/check_deleted_markdown_links.py" \
  --repo "$repo" --base "$base" --candidate "$candidate"
```

Run this example from the repository checkout; replace the ref placeholders with
the selected baseline and final integrated candidate. The `--directory` option
selects the locked tool project, while `--with` supplies the checker's additional
parser dependency without changing that project's lockfile or installing globally.
Read Git objects rather than working-tree repairs. Exit `0` means no covered stale
link was found (including an explicit no-deletions skip), `1` reports stale consumers,
and `2` means verification
was incomplete or input was invalid. `--json` exposes the exact commits, removed
path count, examined Markdown count and issues. Issue line numbers identify the
containing Markdown block.

Check relative Markdown links/images and this repository's GitHub `blob/main` or
`tree/main` URLs to paths that existed in the baseline and are absent in the final
tree. Ignore code examples, plain mentions, other repositories, immutable-revision
URLs and unrelated inherited broken links. Keep bare paths, Wiki links, raw HTML
and other uncovered forms under
[Docs Cleaner's reference-maintenance procedure](../daymade-docs/docs-cleaner/SKILL.md#updating-references-to-a-file-you-moved-or-deleted).

## Temporary-Git fixture lifecycle

Reuse `init_repo` in [test_git_mainline_guard.py](../tests/test_git_mainline_guard.py)
when creating repositories for that fixture family, including bare remotes and private
review fixtures. Its local configuration owns automatic-maintenance isolation; do not
change the developer's global Git configuration. Keep cleanup failures visible rather
than using `ignore_cleanup_errors` or swallowing `rmtree` exceptions.

For a suspected background Git writer, set `GIT_TRACE2_EVENT` to an absolute private
output file while running the existing failing test. Compare `child_start`, command
arguments and exit timestamps to the fixture's lifetime. A maintenance launch does not
prove a surviving writer; a single green run does not prove the cause of an earlier
cleanup error. Preserve that distinction when reporting a fix.

## Finish the delivery

Watch the exact PR's required checks with `gh pr checks <pr> -R <owner/repo> --required --watch`
and read its exit status. Apply [github-ops' exact-head merge and readback](../github-ops/references/pr_operations.md)
only when the repository's required state is satisfied. Then verify the merged source at
the actual consumer and retire only the authorized task-owned refs/worktree through
[git-safety-net](../git-safety-net/SKILL.md). CI success is verification evidence, not
proof that a user's product outcome occurred.
