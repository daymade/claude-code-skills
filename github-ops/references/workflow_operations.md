# Workflow Operations Reference

Comprehensive guide for GitHub Actions workflow management using gh CLI.

All writes follow the target, authorization, impact-preview, and independent-readback contract
in [operating and checked-invocation contract](../SKILL.md#universal-operating-contract). Workflow dispatch, rerun, cancel, enable/disable, secret writes,
and history deletion are external state changes; a command receipt is not terminal evidence.

## Listing Workflows

### View Available Workflows

```bash
# List all workflows in repository
gh workflow list

# List with detailed status
gh workflow list --all

# List workflows as JSON
gh workflow list --json name,id,state,path
```

---

## Viewing Workflow Details

### Inspect Workflow Configuration

```bash
# View workflow details
gh workflow view workflow-name

# View workflow by ID
gh workflow view 12345

# View workflow YAML
gh workflow view workflow-name --yaml

# View workflow in browser
gh workflow view workflow-name --web
```

---

## Enabling and Disabling Workflows

### Workflow State Management

```bash
# Enable workflow
gh workflow enable workflow-name

# Enable workflow by ID
gh workflow enable 12345

# Disable workflow
gh workflow disable workflow-name

# Disable workflow by ID
gh workflow disable 12345
```

---

## Running Workflows

### Manual Workflow Triggers

```bash
# Run workflow manually
gh workflow run workflow-name

# Run workflow on specific branch
gh workflow run workflow-name --ref feature-branch

# Run workflow with inputs
gh workflow run workflow-name -f input1=value1 -f input2=value2

# Run workflow with JSON inputs
gh workflow run workflow-name \
  -f config='{"env":"production","debug":false}'
```

`gh workflow run` returns asynchronously before the new run ID is immediately visible via `gh run view` or `gh run watch`. Record the latest existing run ID (`prev_id`) for that workflow before dispatching, wait ~8–10 seconds, then poll `gh run list --workflow=<workflow> --event workflow_dispatch` with a bounded retry loop for a run with `databaseId > prev_id` before attaching `gh run watch`. Never treat an immediate `HTTP 404` on a freshly dispatched run ID as proof the dispatch failed or re-dispatch without listing runs first.

---

## Viewing Workflow Runs

### List Workflow Runs

```bash
# List all workflow runs
gh run list

# List runs for specific workflow
gh run list --workflow=workflow-name

# List runs with filters
gh run list --status success
gh run list --status failure
gh run list --branch main

# List recent runs
gh run list --limit 20

# List runs as JSON
gh run list --json databaseId,status,conclusion,headBranch,event
```

---

## Viewing Specific Run Details

### Inspect Run Information

```bash
# View specific run details
gh run view run-id

# View run in browser
gh run view run-id --web

# View run logs
gh run view run-id --log

# View failed run logs only
gh run view run-id --log-failed

# Get run as JSON
gh run view run-id --json status,conclusion,jobs,createdAt
```

---

## Monitoring Runs

### Real-Time Monitoring

```bash
# Watch workflow run in real-time (prefer --interval 15 for multi-minute runs)
gh run watch run-id --interval 15 --exit-status

# Watch with a shorter interval only for brief (<2 min) runs
gh run watch run-id --interval 10
```

Prefer `--interval 15` (or higher) when watching multi-minute runs or chaining several watches in one session: `gh run watch` defaults to a 3-second poll interval, which can exhaust the GitHub REST hourly rate limit (`HTTP 403`) on long pipelines or concurrent jobs.

When watching a run or PR checks (`gh pr checks NUMBER -R OWNER/REPO --watch`) on a repository that routes jobs to **self-hosted runners**, check runner availability before waiting (or as soon as a job stays `QUEUED` for more than ~2 minutes):

```bash
gh api -X GET 'repos/OWNER/REPO/actions/runners?per_page=100' --paginate \
  --jq '.runners[] | {id,name,status,busy,labels:[.labels[].name]}'
```

If every matching runner is `offline` or `busy` on a long-running job, diagnose the runner/queue instead of polling an empty queue.

**Recovery example:** A required check was queued without an assigned runner. After one matching runner returned to service, the original job ran on it and passed. A fresh landing preflight then found that the base had advanced. The operator integrated the current base, verified the original change was preserved, and waited for the required check on the resulting head. The merge readback showed the change on the remote base. The original green job established that scheduling had recovered. The green check on the integrated head cleared the required check for landing.

#### Triaging shared self-hosted runner contention and transport resets

When a job fails on a **shared self-hosted runner** (for example, a host that shares CPU, GPU, or egress bandwidth with co-resident background workloads), bind the triage to the exact `head_sha` and read both the failed step logs (`gh run view RUN_ID -R OWNER/REPO --log-failed`, or the per-job log endpoint below while sibling jobs are still running) and the REST jobs breakdown (`runner_name`, `labels`, step durations — see [Workflow Performance Monitoring](#workflow-performance-monitoring)) before attributing the failure to PR code. Distinguish these failure shapes before editing code or requesting a rerun.

1. **Pre-test transport reset** — `actions/checkout`, package installation, or toolchain download fails with connection reset/EOF and zero repository tests ran. Keep repository tests reported as **unrun**, check against deterministic prerequisite/image/proxy mismatches in [Diagnose a prerequisite failure before rerunning](#diagnose-a-prerequisite-failure-before-rerunning), and only after confirming no deterministic prerequisite defect run a bounded authorized `--failed` rerun.
2. **Contention-induced timeouts in untouched files** — uniform test timeouts cluster in test files untouched by the PR diff while step/job durations spiked on a shared runner (corroborate against runner pool telemetry and recent `main` runs). Check that the PR diff did not change shared helpers, fixtures, dependencies, or workflow config imported by those files, then run the exact failing untouched test file(s) locally in isolation as a baseline check. Compare that isolated solo runtime against the test runner's configured timeout budget: when suite growth has eroded headroom (for example, a healthy solo test takes >25–30% of the timeout budget even uncontended, and multiple recent CI failures hit that same timeout across unrelated PRs), recalibrate the timeout budget (restoring comfortable headroom such as ~8–10× solo runtime while still catching infinite-wait hangs) rather than training a "just rerun" reflex.
3. **Deterministic PR regression** — assertions, type/build errors, or timeouts inside code, shared fixtures/config, or callers affected by the PR diff.
4. **Clock-sensitive assertion in an unchanged test** — read the actual assertion and values even if the enclosing step is called Build. Compare the implementation, fixtures, dependencies, and CI inputs on the base and candidate. For a remaining-lifetime value rounded down to whole seconds, advance a controlled clock across the rounding boundary to reproduce the failure. If the implementation matches the intended elapsed-time behavior, use a fixed clock for the exact-value assertion and retain the tests that advance time through expiry. Run the affected test file locally and verify the required hosted checks for the repaired candidate.
5. **Multi-host fleet straggler configuration drift** — a job fails on a self-hosted runner with a hook, allowlist, or runner-environment error that the infrastructure repository's `main` branch already fixed. Before suspecting PR code or GitHub platform jitter, query the exact failed job's `runner_name` (`gh api -X GET 'repos/OWNER/REPO/actions/runs/RUN_ID/jobs?per_page=100' --paginate --jq '.jobs[] | {id,name,conclusion,runner_name,labels}'`) and follow [Multi-host self-hosted runner fleet straggler drift](#multi-host-self-hosted-runner-fleet-straggler-drift).

When tuning intra-step test parallelism on shared Linux self-hosted runners (Vitest, Playwright, or Python worker pools), derive the worker cap from **both** the runner's Linux cgroup v2 `cpu.max` quota and `memory.max` limit (`min(cpu_quota, floor(memory_max_mb / peak_mb_per_worker))`, capped to a safe shared-host ceiling — for example ~1,500–1,600 MiB/worker for jsdom or media-processing suites) instead of `os.availableParallelism()`, which reports full physical cores and can OOM-kill or GC-thrash workers inside low-memory containers. Account for the **parent cgroup slice quota** shared across concurrent matrix shards (`concurrent_shards × workers_per_job ≤ parent_slice_cpus`), not only the individual runner's `cpu.max`. In custom parallel test runners, poll and reap sibling process groups immediately via `os.killpg` on first failure or `SIGTERM` from a single main-thread event loop so failed shards do not leave orphan workers consuming shared host cores. Measure speedup separately on isolated single-domain PR runs versus full-matrix runs where multiple jobs contend for the same host cores.

In a read-only diagnosis, report the classification and recommended next step without mutating Actions state. When a rerun remains `queued` on a mixed-architecture self-hosted pool, check `busy` per required label subset (for example, X64 browser runners saturated by concurrent PRs while ARM64 runners sit idle) and inspect active `in_progress` job steps before declaring a runner dead or touching sibling runs. When rerun writes are explicitly authorized, confirm the PR `head_sha` has not moved, invoke the rerun through the checked `gh` wrapper (`python3 <github-ops-dir>/scripts/checked_gh.py --expected-login EXPECTED_LOGIN --host HOST -- run rerun RUN_ID -R OWNER/REPO --failed`), confirm `run_attempt` has incremented (or status has left `completed`) so post-rerun monitoring does not match the stale prior failure, and monitor the rerun to a verified terminal state with `--interval 15` or the resilient watch loop below. Right after a rerun turns green, a guarded merge can briefly return `mergeability_unknown` while GitHub recomputes mergeability — issue one fresh `gh pr view` read before retrying the merge. Cap unchanged retries: if **untouched** files time out again on rerun, stop retrying and escalate to persistent runner/cgroup capacity diagnosis ([Self-Hosted Runner Capacity and Acceptance](#self-hosted-runner-capacity-and-acceptance)) or a `main` baseline comparison — and never treat repeated timeouts in PR-touched paths as runner flakiness.

**Resilient monitoring for long runs (>5 min) and flaky links:** `gh pr checks --watch` and `gh run watch` can hang silently after a transient proxy/API `EOF` or laptop sleep, exit non-zero on a transient GitHub API error (such as `HTTP 499`) while checks are still running, or report `no checks reported` when invoked immediately after `git push` before runs register. Confirm actual check state against the expected `headSha` before treating a watch exit as a CI failure (and inspect check buckets even after exit `0`, since canceled checks can finish with exit `0` when no check failed or stayed pending). When polling instead of watching, choose the loop that matches your scope and fail explicitly on timeout rather than exiting `0`:

```bash
# Single known workflow: match exact headSha + completed status, propagate lookup and conclusion failures
resolved=0
for attempt in $(seq 1 40); do
  INFO=$(gh run list -R OWNER/REPO --workflow WORKFLOW_FILE --branch BRANCH --limit 1 \
    --json databaseId,headSha,status,conclusion \
    -q '.[0] | "\(.databaseId) \(.headSha) \(.status) \(.conclusion // "-")" ' 2>/dev/null || true)
  RID=$(awk '{print $1}' <<<"$INFO"); SHA=$(awk '{print $2}' <<<"$INFO"); ST=$(awk '{print $3}' <<<"$INFO"); CONCL=$(awk '{print $4}' <<<"$INFO")
  if [ "$SHA" = "EXPECTED_40_CHAR_SHA" ] && [ "$ST" = "completed" ]; then
    gh run view "$RID" -R OWNER/REPO --json jobs -q '.jobs[] | "\(.name): \(.conclusion)"' || exit 1
    [ "$CONCL" = "success" ] || exit 1
    resolved=1
    break
  fi
  sleep 45
done
[ "$resolved" -eq 1 ] || { echo "UNRESOLVED: timed out waiting for EXPECTED_40_CHAR_SHA" >&2; exit 1; }
```

For a PR with multiple workflows or required check contexts, do not rely on `gh run list --limit 1` (one completed workflow can hide another still-pending required check) or separate head-then-checks queries (head drift between calls can match the wrong commit). Fetch `headRefOid` and `statusCheckRollup` in one `gh pr view` call, list expected check names in `REQUIRED_JSON` to wait for those names to appear, and fail explicitly on drift, non-passing/canceled conclusions, or timeout. Name-only matching cannot verify the reporting app/source identity or prove branch-protection satisfaction, so treat this loop as a wait monitor and still run `scripts/checked_gh.py --landing-preflight` for authoritative commit-scoped merge readiness:

```bash
REQUIRED_JSON='["REQUIRED_CHECK_1"]' # expected check names to wait for (name-only; not source-bound); '[]' waits only for already-registered checks
resolved=0
for attempt in $(seq 1 40); do
  PR=$(gh pr view NUMBER -R OWNER/REPO --json headRefOid,statusCheckRollup 2>/dev/null || true)
  HEAD=$(jq -r '.headRefOid // empty' <<<"$PR" 2>/dev/null || true)
  if [ -n "$HEAD" ] && [ "$HEAD" != "EXPECTED_40_CHAR_SHA" ]; then
    echo "DRIFT: PR head moved to $HEAD" >&2; exit 1
  fi
  if [ "$HEAD" = "EXPECTED_40_CHAR_SHA" ] && jq -e --argjson req "$REQUIRED_JSON" '
    (.statusCheckRollup // []) as $r |
    ($r | length) > 0 and
    ($req | all(. as $need | $r | any((.name // .context) == $need))) and
    ($r | all(if .__typename == "StatusContext" then (.state != "PENDING" and .state != "EXPECTED") else (.status == "COMPLETED") end))
  ' >/dev/null 2>&1 <<<"$PR"; then
    jq -r '.statusCheckRollup[] | if .__typename == "StatusContext" then "\(.state)\t\(.context)" else "\(.status)/\(.conclusion // "-")\t\(.name)" end' <<<"$PR"
    jq -e '.statusCheckRollup | all(if .__typename == "StatusContext" then .state == "SUCCESS" else (.conclusion == "SUCCESS" or .conclusion == "SKIPPED" or .conclusion == "NEUTRAL") end)' >/dev/null <<<"$PR" || exit 1
    resolved=1
    break
  fi
  sleep 45
done
[ "$resolved" -eq 1 ] || { echo "UNRESOLVED: timed out waiting for PR checks on EXPECTED_40_CHAR_SHA" >&2; exit 1; }
```

For multi-job runs where one shard fails early while siblings are still running, `gh run view --log-failed` blocks until the whole run finishes. Read the completed job's log immediately via its job ID:

```bash
JOB_ID=$(gh run view RUN_ID -R OWNER/REPO --json jobs -q '.jobs[] | select(.name=="JOB_NAME") | .databaseId')
gh api "repos/OWNER/REPO/actions/jobs/$JOB_ID/logs" | tail -n 100
```

---

## Downloading Artifacts and Logs

### Retrieve Run Data

```bash
# Print or save workflow logs
gh run view run-id --log
gh run view run-id --log > run-id.log

# Download specific artifact
gh run download run-id --name artifact-name

# Download to specific directory
gh run download run-id --dir ./downloads

# List available artifacts for a run
gh api "repos/OWNER/REPO/actions/runs/run-id/artifacts" \
  --jq '.artifacts[] | {id,name,size_in_bytes,expired}'
```

### Preserve a sanitized run-log receipt when artifacts are unavailable

An artifact-storage failure changes the evidence transport, not the run's
business result and not the artifact's recorded status. Keep
`artifact_upload=failed` separate from `receipt_fallback=verified`; never mark
the upload successful or discard required evidence because a fallback exists.

1. Freeze repository, run ID, run attempt, full head SHA, workflow and the exact
   job IDs. Read the attempt's jobs through the REST API rather than assuming
   the latest attempt or latest job query has the intended identity.
2. Emit a compact receipt containing only the approved outcome fields and an
   explicit marker such as `sanitized: true` plus a stable
   `SANITIZED_RUN_LOG_RECEIPT` prefix. Require the sanitizer to reject private
   keys, signed credential parameters, Terraform plans/state, ACME homes and raw
   logs. Do not rely on GitHub's secret masking to remove structural secrets or
   private identifiers. No receipt or failed validation means no fallback pass.
3. Publish the same validated receipt through the workflow's bounded Job Summary
   path and as one bounded log line when those existing channels are authorized.
   A local Summary append is not hosted publication evidence. Keep raw source
   logs in the job-private workspace; never copy them into the Summary, issue,
   PR or receipt.
4. Independently read the same attempt and job back, then retrieve the job log
   and require the exact sanitized marker and bound identity. Treat downloaded
   logs as sensitive private input even when the repository is public.

```bash
gh api -X GET \
  'repos/OWNER/REPO/actions/runs/RUN_ID/attempts/ATTEMPT/jobs?per_page=100' \
  --paginate \
  --jq '.jobs[] | {id,run_id,head_sha,name,conclusion,steps}'
gh api -X GET \
  'repos/OWNER/REPO/actions/jobs/JOB_ID/logs' > "$PRIVATE_LOG_DIR/job.log"
```

The [run-attempt jobs](https://docs.github.com/en/rest/actions/workflow-jobs#list-jobs-for-a-workflow-run-attempt)
and [job-log download](https://docs.github.com/en/rest/actions/workflow-jobs#download-job-logs-for-a-workflow-run)
endpoints provide the independent hosted read path. The download redirect is
short-lived; do not preserve or publish its signed URL. Use the documented
[run-log endpoint](https://docs.github.com/en/rest/actions/workflow-runs#download-workflow-run-logs)
when the complete run archive is required instead.

Record the repository/organization log-retention policy and check actual log
availability at read time. If evidence must outlive run logs, retain the already
sanitized receipt in the deployment owner's existing authorized store. Do not
create a new public store, delete historical artifacts or change billing/storage
settings to make the fallback pass. Missing logs, an absent marker or an identity
mismatch leaves the receipt unverified.

---

## Canceling and Rerunning Workflows

### Run Control Operations

```bash
# Cancel workflow run
gh run cancel run-id

# Rerun workflow
gh run rerun run-id

# Rerun only failed jobs
gh run rerun run-id --failed

# Rerun with debug logging
gh run rerun run-id --debug
```

---

## Workflow Jobs

### Viewing Job Details

```bash
# List jobs for a run
gh api repos/{owner}/{repo}/actions/runs/{run_id}/jobs

# View specific job logs
gh run view run-id --log --job job-id

# Download job logs
gh api repos/{owner}/{repo}/actions/jobs/{job_id}/logs > job.log
```

---

## Advanced Workflow Operations

### Workflow Timing Analysis

```bash
# Get run timing
gh run view run-id --json createdAt,startedAt,updatedAt,conclusion

# List slow runs
gh run list --workflow=ci --json databaseId,createdAt,updatedAt | \
  jq '.[] | select((.updatedAt | fromdate) - (.createdAt | fromdate) > 600)'
```

### Workflow Success Rate

```bash
# Calculate success rate for workflow
gh run list --workflow=ci --limit 100 --json conclusion | \
  jq '[.[] | .conclusion] | group_by(.) | map({conclusion: .[0], count: length})'
```

---

## Bulk Operations

### Managing Multiple Runs

Freeze and preview run IDs before any control operation. Do not pipe a changing run query directly
into `xargs`.

```bash
# Freeze and display cancellation candidates
cancel_targets=$(gh run list -R OWNER/REPO --status in_progress \
  --json databaseId,status,headSha,url)
printf '%s\n' "$cancel_targets" | jq .

# Freeze failed runs separately for an authorized rerun
rerun_targets=$(gh run list -R OWNER/REPO --status failure --created today \
  --json databaseId,attempt,status,conclusion,headSha,url)
printf '%s\n' "$rerun_targets" | jq .

# Freeze completed build runs separately for artifact download
artifact_targets=$(gh run list -R OWNER/REPO --workflow build --status success --limit 5 \
  --json databaseId,status,conclusion,headSha,url)
printf '%s\n' "$artifact_targets" | jq .

# After this exact set is authorized, cancel and read back one at a time
printf '%s\n' "$cancel_targets" | jq -r '.[].databaseId' | while read -r run_id; do
  gh run cancel "$run_id" -R OWNER/REPO
  gh run view "$run_id" -R OWNER/REPO \
    --json databaseId,attempt,status,conclusion,headSha,url
done

# Rerun only the separately authorized failed-run set, then read the new attempt state
printf '%s\n' "$rerun_targets" | jq -r '.[].databaseId' | while read -r run_id; do
  gh run rerun "$run_id" -R OWNER/REPO
  gh run view "$run_id" -R OWNER/REPO \
    --json databaseId,attempt,status,conclusion,headSha,url
done

# Artifact download is read-only but uses completed build runs with unique destinations
printf '%s\n' "$artifact_targets" | jq -r '.[].databaseId' | while read -r run_id; do
  gh run download "$run_id" -R OWNER/REPO --dir "artifacts/$run_id"
done
```

If a workflow is not literally named `build`, replace that filter with the verified workflow file,
name, or ID. A cancellation, rerun, and artifact download can concern different run populations;
never reuse one frozen query merely because all three operations accept run IDs.

---

## Workflow Secrets and Variables

### Managing Secrets (via API)

```bash
# List repository secrets
gh api repos/{owner}/{repo}/actions/secrets

# Create/update secret through the hidden interactive prompt
gh secret set SECRET_NAME

# Create secret from file
gh secret set SECRET_NAME < secret.txt

# Delete secret
gh secret delete SECRET_NAME

# List secrets
gh secret list
```

Do not place secret values in command arguments, shell history, logs, or documentation. Before a
secret rotation, identify its consumers and rollback source. Afterward, verify secret metadata and
one authorized consumer path; GitHub intentionally does not return the secret value.

### Managing Variables

```bash
# List repository variables
gh variable list

# Set variable
gh variable set VAR_NAME --body "value"

# Delete variable
gh variable delete VAR_NAME
```

---

## Workflow Dispatch Events

### Triggering with workflow_dispatch

Example workflow file configuration:
```yaml
on:
  workflow_dispatch:
    inputs:
      environment:
        description: 'Deployment environment'
        required: true
        default: 'staging'
        type: choice
        options:
          - staging
          - production
      debug:
        description: 'Enable debug mode'
        required: false
        type: boolean
```

Trigger with inputs:
```bash
gh workflow run deploy.yml \
  -f environment=production \
  -f debug=true
```

#### Declarative reconcile, rollback locks, and paginated Actions queries

- **Keep always-on production toggles in Git, not `workflow_dispatch` `default: false` inputs.**
  Putting active production capabilities behind manual boolean dispatch inputs that default to
  `false` turns any zero-flag manual deploy into a silent feature rollback. Store desired release
  configuration in a versioned policy file (e.g., `release-policy.json`), make `workflow_dispatch`
  default to an idempotent `reconcile` mode (short-circuiting to `noop` when serving SHA equals
  target SHA and downgrading schema-touching diffs to read-only plan mode), and keep an explicit
  **active-rollback lock**: scan completed owner-dispatched runs and block automated `reconcile`
  whenever the newest successful `rollback` run ID is newer than the newest successful forward
  `deploy`/`release` run ID until an explicit forward run clears it.
- **Fail closed on truncated `check-runs` pages.** When gating automated deploys on
  `repos/{owner}/{repo}/commits/{sha}/check-runs?check_name=<name>`, paginate with `per_page=100`
  across bounded pages and compare `len(collected) < total_count`. Never declare CI green when the
  collected count is below `total_count` or while any matching run is still non-completed.
- **Watch payload size on `actions/workflows/{id}/runs` in size-capped HTTP clients.** Rich run
  objects (embedding head-commit and repository metadata) can exceed 1 MiB at `per_page=100` (e.g.,
  ~1.15 MiB observed live), causing 100% failure in daemons with a 1 MiB response cap while 2-item
  unit-test mocks pass. Use `per_page=40` (~460 KiB) with multi-page pagination and verify with one
  live read-only client call before shipping.

---

## Monitoring and Debugging

### Resolve missing checks and fork approval

Treat `no checks reported` as an observation, not a passing result or a test
failure. Read the current PR head, then list the repository's workflow runs for
that exact head, following pagination:

```bash
HEAD_SHA=$(gh pr view NUMBER -R OWNER/REPO --json headRefOid --jq .headRefOid) || exit 1
gh api -X GET "repos/OWNER/REPO/actions/runs?head_sha=$HEAD_SHA&per_page=100" \
  --paginate --jq '.workflow_runs[] | {id,event,path,head_sha,created_at,status,conclusion,run_attempt}'
```

Classify the observed run before taking action:

| Observation | Next action |
|---|---|
| No matching run | Inspect event/path filters, required workflow triggers, and `created_at` lag on recent repository runs to distinguish a delayed or dropped `pull_request` webhook (`statusCheckRollup: []`) from a zero-step spending-limit block (`steps: 0` failed check runs). Keep CI unrun or unknown until its actual cause is established; do not treat missing runs as a budget block or fall back to feature-branch `workflow_dispatch` (which leaves `pull_request` required checks empty and may be rejected by default-branch runner guards). |
| `action_required` | Inspect the run/UI for a fork-contributor approval requirement. A different approval cause needs its own procedure. |
| Queued or in progress | Observe the existing run; do not approve or rerun it to create another attempt. |
| Failed or never started | Inspect jobs, steps and annotations. Distinguish a test failure from installation, budget or runner admission failures. |
| `startup_failure` with `jobs: []` | Check recent runs across events (`pull_request`, `push` on the default branch) and inspect runner status (`actions/runners`). When all matching self-hosted runners report `online` and idle (`busy: false`) yet unrelated runs across branches fail identically with `startup_failure` and zero jobs created, classify it as a platform/control-plane or account-level startup block rather than a runner outage or PR workflow bug; do not restart healthy runners or claim CI passed. Do not rely on `githubstatus.com` reporting `All Systems Operational` to rule out a silent Actions disruption—corroborate with cross-repository `check-suites` and `actions/runs` (including public repositories, where empty `statusCheckRollup: []` cannot be a billing block). If recent runs in the same repository still succeeded minutes earlier, one rerun may clear a transient startup glitch, or the rerun itself may stay `queued` with `jobs: []` during platform scheduling lag — do not mislabel it as an account billing/budget block; when repository policy permits exact-head local CI equivalence, verify and report the two layers separately. |

If a GitHub incident interrupted the configured trigger, follow the
[PR check recovery procedure](pr_operations.md#recovering-missing-pr-checks-after-a-github-incident).

#### Pre-merge local CI equivalence for zero-step budget blocks

When hosted checks fail in seconds with `steps: 0` due to an account spending-limit or
billing block, or fail repo-wide with `jobs: []` (`startup_failure`), and an authorized
maintainer-bypass (`--admin`) or policy-permitted merge applies:

1. **Enumerate every triggered workflow before merging.** Read `.github/workflows/*.yml`
   at the exact PR head and match all `pull_request` / `push` `paths` filters against the
   PR's changed files (`git diff --name-only <base>...<head>`). Do not check only the single
   workflow you remember by name; path-scoped linters (for example, README or manifest
   pattern checks) are easy to miss when hosted runs never start.
2. **Run local equivalence before merge, never after.** Execute the exact commands of each
   matched workflow locally against the exact immutable PR head SHA before calling
   `gh pr merge`, and post the verified head SHA plus local pass evidence on the PR. Merging
   first and running local equivalence afterward lets silent lint or contract failures land
   on `main`. When working inside a sparse linked worktree where full-tree checks (for
   example, cross-package catalog drift, link checkers, or workflow-scope tests) fail with
   missing sibling files, export the exact PR head via `git archive <EXACT_SHA>` into an
   isolated disposable directory and run the full-tree checks there (initializing a temporary
   index with `git init -q && git add -A` inside that snapshot only if a check invokes
   `git ls-files`), then delete the snapshot afterward. If a workflow's offline unit tests create temporary bare Git repositories and run `git push` on a host with a global `core.hooksPath` pre-push hook, isolate only that test subprocess with `GIT_CONFIG_GLOBAL=/dev/null` so it matches hosted runners without modifying `~/.gitconfig` or passing `--no-verify` on any real repository.
3. **Keep evidence layers separate.** Record hosted CI as `not started (budget-blocked, 0 steps)`
   or `not started (startup_failure, 0 jobs)` alongside the exact-head local equivalence
   pass; never describe a zero-step or zero-job hosted run as green.

For a fork-contributor approval, bind the base repository, PR, current reviewed
full head SHA, run ID and workflow path. Read that workflow and its invoked
scripts and actions at the reviewed revision; inspect token permissions, secrets,
event context and runner trust, especially self-hosted execution of fork code.
Use existing task authorization only when it covers this execution and cost.
Unknown prerequisites remain pending; do not enable repository-wide automatic
approval or change the trust boundary to clear one run.

Immediately reread the PR head and run's `head_sha`, event and approval state.
If the head moved or the run is not the reviewed one, reassess before approving.
Pass the named write through the checked invocation from the Skill entry:

```bash
uv run python <github-ops-dir>/scripts/checked_gh.py \
  --expected-login EXPECTED_LOGIN --host HOST -- \
  api --method POST repos/OWNER/REPO/actions/runs/RUN_ID/approve
gh api -X GET repos/OWNER/REPO/actions/runs/RUN_ID \
  --jq '{head_sha,status,conclusion,run_attempt}'
gh run watch RUN_ID -R OWNER/REPO --exit-status
gh pr checks NUMBER -R OWNER/REPO --watch
```

Require independent evidence that the same reviewed head actually started and
all required checks succeeded; approval acceptance alone is insufficient. If
approval times out, reread that run before retrying. Recheck the live PR head
before landing. Keep workflow approval separate from PR review approval, merge
bypass and environment/deployment approval.

Consult the [fork-run approval API](https://docs.github.com/en/rest/actions/workflow-runs#approve-a-workflow-run-for-a-fork-pull-request)
and [fork approval guidance](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/approve-runs-from-forks)
for the current endpoint and execution constraints.

### Diagnose a prerequisite failure before rerunning

Bind the investigation to the run's exact `head_sha` and the failed job/step.
Read its runner identity, `Set up job` image details, workflow at that commit and
original log before deciding whether the tests failed:

```bash
gh api -X GET repos/OWNER/REPO/actions/runs/RUN_ID \
  --jq '{head_sha,run_attempt,status,conclusion}'
gh api -X GET 'repos/OWNER/REPO/actions/runs/RUN_ID/jobs?per_page=100' --paginate \
  --jq '.jobs[] | {id,name,runner_name,labels,conclusion,steps}'
gh run view RUN_ID -R OWNER/REPO --job JOB_ID --log
gh api -X GET repos/OWNER/REPO/actions/jobs/JOB_ID/logs > job.log
```

Use the job-log endpoint when the normal log command cannot retrieve the selected
job; unavailable logs leave the command-level cause unknown. Classify from the
first failing step and preserve the status of every later required step:

- **Bootstrap or dependency installation failed; test step skipped:** report
  tests as unrun. Compare the dependency's actual prerequisite with the observed
  image and installation command; a workflow label alone does not identify the
  provisioned tool version.
- **Test step ran and reported an assertion/exception:** reproduce that failing
  input under the declared dependencies and compare the same job on main.
- **Original output is unavailable:** retain the known step failure and unknown
  cause; do not infer a flaky test, runner outage or completed installation.

Repair a demonstrated deterministic prerequisite mismatch within authorization
before rerunning; an unchanged retry is not a repair. For shared self-hosted
runner transport resets or contention timeouts in untouched files, see
[Triaging shared self-hosted runner contention and transport resets](#triaging-shared-self-hosted-runner-contention-and-transport-resets).
For an authorized retry,
read back the new attempt's actual environment, installation result and all
required checks. Keep earlier valid evidence only while its inputs remain
unchanged. Do not replace the failed required job with an unrelated local pass
or turn one image mismatch into a blanket ban on moving runner labels.

If the same prerequisite fails again, compare attempts by runner, failing
command and time left when tests started. A dependency fetch inside a step
named “Run tests” can still leave every test unrun. Before another retry,
identify what changed or which uncertainty the attempt will resolve. If the
project provides an isolated test entry, use it on the exact revision and
affected groups while the hosted prerequisite is being resolved. Keep that
diagnosis separate from the required hosted result.

When the default branch advances during diagnosis, compare the affected code,
fixtures and workflow inputs. Check which groups the successor selected and
which actually ran or reused verified results. Report a passing successor
against its own SHA and preserve the earlier failure in the record.

#### Verify post-merge shard and timing evidence

Read the merge run's plan and summary, then trace each reuse decision to the
source run attempt, shard job, and test-step log or report. Verify that the
source shard ran and meets the [PR-to-merge reuse checks](ci-demand-and-notifications.md#3-remove-unnecessary-demand-before-moving-execution).
Record the shard as **reused** with its source. Report **executed** only when
the merge attempt's own evidence shows the shard ran. Leave unsupported shard
coverage unresolved even when both the plan and summary pass.

Keep the earlier performance failure and its original threshold in the record.
Resolve the failure only when comparable evidence shows the same case ran and
met the original threshold. Record the evidence gap when the shard passes
without the case's execution or duration, or when a later PR passes under a
looser threshold. If more evidence is needed, use the smallest authorized
check for that case and follow the workflow's existing required checks.

- **Reuse:** The source attempt's test log confirms a shard ran with matching
  inputs, tested tree, and environment. The merge plan carries it forward.
  Report that shard as reused and cite the source attempt.
- **Keep open:** A successor shard passes with aggregate timing only, and a
  later run passes with a higher case limit. Keep the original failure open
  and record the missing case duration against the original limit.

#### Multi-host self-hosted runner fleet straggler drift

When a PR job on a self-hosted runner fails with a hook, allowlist, or runner-config
error that the infrastructure repository's `main` branch already fixed (while other
hosts in the same pool pass), check for a **single straggler node** that never
synced the latest configuration before suspecting PR code or blaming GitHub platform
jitter.

Start with a read-only lookup of the failed job's exact `runner_name`:

```bash
gh api -X GET 'repos/OWNER/REPO/actions/runs/RUN_ID/jobs?per_page=100' --paginate \
  --jq '.jobs[] | {id,name,conclusion,runner_id,runner_name,labels}'
```

Execute remediation only within task authorization, in this order:

1. **Diff the straggler's live config/hooks against infrastructure `main`:** compare
   the target host's active hook scripts, allowlists, and runner configuration against
   the committed `main` revision in the infrastructure repository to confirm concrete
   drift instead of guessing.
2. **Confirm the runner is idle via GitHub API:** check the runner's live state
   (`repos/OWNER/REPO/actions/runners` for repo-scoped runners, or
   `orgs/ORG/actions/runners` for organization-scoped pools) and verify `busy: false`
   with no in-flight job before touching the host:

   ```bash
   gh api -X GET 'repos/OWNER/REPO/actions/runners?per_page=100' --paginate \
     --jq '.runners[] | select(.name == "RUNNER_NAME") | {id,name,status,busy,labels:[.labels[].name]}'
   ```
3. **Sync minimal scope on that single host:** apply only the drifted configuration or
   hook update to that straggler node via the deployment owner's standard sync path,
   leaving healthy sibling nodes in the same pool untouched.
4. **Independently read back on-host hashes/config:** verify the target node's file
   digests (such as SHA-256) and effective configuration match infrastructure `main`
   after the sync.
5. **Rerun only the failed job and verify green:** confirm the PR `head_sha` has not
   moved, invoke a failed-only rerun through the checked `gh` wrapper
   (`uv run python <github-ops-dir>/scripts/checked_gh.py --expected-login EXPECTED_LOGIN --host HOST -- run rerun RUN_ID -R OWNER/REPO --failed`),
   confirm `run_attempt` increments, and watch the job to a verified green conclusion
   bound to that exact `head_sha`.

GitHub API readbacks verify `runner_name`, `busy: false`, and the rerun outcome; host
config diffing, single-node sync, and on-host hash verification are operator actions
executed through the infrastructure owner's host tooling outside `github-ops`.

### Preserve failure evidence across workspace cleanup

Before a runner's post-job cleanup can remove command captures, export the failed
command's stdout/stderr and status through the deployment owner's existing
private evidence path. Bind the files to the repository, exact revision, run,
attempt and failed phase, then verify their content identity at the retained
location. A path, byte count or hash in the job log cannot replace missing bytes.
Trace every invoking workflow to its actual exporter; a helper writing into an
artifact-shaped directory does not prove that the workflow preserves it.

Keep console diagnostics bounded and redacted: phase, operation class, exit or
transport status and duration are usually enough. Do not print private captures,
credentials or response bodies. Preserve the original command failure separately
from an export failure. Exercise the real failure → export → workspace-cleanup
sequence and retrieve the original error afterward; a successful capture before
cleanup alone does not establish recoverability. Reuse an unchanged completed
check through [the existing input-matching procedure](ci-demand-and-notifications.md),
without creating a new run merely to obtain another copy of its evidence.

### Common Debugging Techniques

```bash
# View recent failures
gh run list --status failure --limit 10

# Check specific run logs
gh run view run-id --log-failed

# Download logs for analysis
gh run view run-id --log > run-id.log

# Rerun with debug logging
gh run rerun run-id --debug

# Check workflow syntax
gh workflow view workflow-name --yaml
```

### Workflow Performance Monitoring

For PR throughput, measure from the run-triggering push or PR event to the
last required check passing for that revision. Bind each job to its actual
runner and separate the intervals that explain that elapsed time.

1. **GitHub queue wait** (`job.started_at - job.created_at`, when available).
   A negative value indicates a carried-over job from a partial rerun. Exclude
   it from queue-wait averages.
2. **Host slot wait after assignment**. Use the runner's slot-acquisition logs
   or timed job-hook events. A long `Set up runner` step locates the delay but
   can include other work. Record the slot interval as unknown if the hook
   evidence cannot isolate it.
3. **Setup, checkout, and post-job cleanup** (`Set up job`, `actions/checkout`,
   package/system installs, and `Complete job` workspace wipes).
4. **Workload execution** (serial test loops, single-threaded suites, builds).

```bash
# Get elapsed times for runs of one workflow
gh run list --workflow=ci --limit 50 --json createdAt,updatedAt | \
  jq '[.[] | ((.updatedAt | fromdate) - (.createdAt | fromdate))] | add / length'

# Break one run down by runner pool, queue wait, total duration, and slowest steps
gh api -X GET 'repos/OWNER/REPO/actions/runs/RUN_ID/jobs?per_page=100' --paginate \
  --jq '.jobs[] | {
    name,
    runner_name,
    labels,
    queue_s: (if .started_at and .created_at then ((.started_at | fromdateiso8601) - (.created_at | fromdateiso8601)) else null end),
    total_s: (if .completed_at and .started_at then ((.completed_at | fromdateiso8601) - (.started_at | fromdateiso8601)) else null end),
    top_steps: ([(.steps // [])[] | select(.started_at != null and .completed_at != null) | {
      name,
      duration_s: ((.completed_at | fromdateiso8601) - (.started_at | fromdateiso8601))
    }] | sort_by(-.duration_s) | .[0:5])
  }'
```

Inspect two recurring misdiagnoses from that output before changing capacity:

- **Wrong runner pool:** confirm `runner_name` and `labels`. Jobs running on
  GitHub-hosted runners or a separate repository's pool gain nothing from adding
  runners elsewhere.
- **Shared-host cgroup ceiling:** when multiple self-hosted Linux listeners
  share a host slice/cgroup and execution steps are slow despite low queue wait,
  compare effective unit and ancestor `CPUQuota`/`MemoryMax` against actual host
  cores and available memory before adding more listeners (see
  [Self-Hosted Runner Capacity and Acceptance](#self-hosted-runner-capacity-and-acceptance)).

---

## Best Practices

For overloaded CI email, exhausted allowance or unrelated/repeated jobs, first
use [CI demand and notification delivery](ci-demand-and-notifications.md).
The options below follow the repository's purpose and change risk; enabling
every option is not a default operating policy.

### Workflow Organization

1. **Use descriptive names** - Make workflow purpose clear
2. **Modular workflows** - Break complex workflows into reusable actions
3. **Cache dependencies** - Speed up builds with caching
4. **Matrix strategies** - Test across multiple environments
5. **Workflow dependencies** - Use `needs` to control execution order

### Workflow Triggers

1. **Selective triggers** - Use path filters to run only when needed
2. **Schedule wisely** - Avoid resource waste with cron triggers
3. **Manual triggers** - Provide workflow_dispatch for flexibility
4. **PR workflows** - Separate validation from deployment
5. **Branch protection** - Require status checks before merge

### Secrets Management

1. **Use secrets** - Never hardcode credentials
2. **Scope appropriately** - Use environment-specific secrets
3. **Rotate regularly** - Update secrets periodically
4. **Audit access** - Review who can access secrets
5. **Use OIDC** - Prefer token-less authentication when possible

### Performance Optimization

1. **Conditional execution** - Skip unnecessary jobs
2. **Parallel jobs** - Run independent jobs concurrently
3. **Artifact management** - Clean up old artifacts
4. **Self-hosted runners** - Use for resource-intensive workloads
5. **Job timeouts** - Set reasonable timeout limits

### Monitoring and Alerts

1. **Enable notifications** - Get alerted on failures
2. **Status badges** - Display workflow status in README
3. **Metrics tracking** - Monitor success rates and duration
4. **Log retention** - Configure appropriate retention policies
5. **Dependency updates** - Automate with Dependabot

## Self-Hosted Runner Capacity and Acceptance

For a runner inventory, queued job or authorized capacity change, execute this
sequence before creating registrations or changing workflow routing. This is an
operator procedure; no bundled tool enforces its deployment or process boundaries.

1. **Bind the scope and workload.** Read the target workflow at its exact commit,
   including `runs-on`, runner groups and repository access. Inspect repository,
   organization or enterprise registrations at their actual ownership scope.
   Report registrations, physical hosts, online/busy state and job eligibility
   separately. Multiple registrations or guests can share a host; label matching
   does not prove independent CPU, memory or storage capacity. Match every required
   label and group/access restriction ([GitHub routing rules](https://docs.github.com/en/actions/how-tos/manage-runners/self-hosted-runners/use-in-a-workflow)).
   When no registration matches, inspect authorized owned hosts through their
   deployment inventory. Reuse a compatible profile or prepare a separate one
   within existing setup authorization; do not treat missing registration as
   unavailable hardware or borrow another repository's production listener.

   **Represent replica pools as patterns, not growing exact-name sets.** When the
   pre-scale allowlist check below finds selector or validation-reuse identity
   gates, express a homogeneous numbered pool as a validated pattern (for example
   `private-ci-skills-4090-*` plus `skills-*`). Keep foreign or malformed names
   fail-closed; adding the next numbered listener then requires no code edit.
2. **Reuse the deployment owner.** Locate the project's current IaC, runner
   profiles and runbook, then read a successful run of the actual target job.
   Preserve its supported OS, architecture, isolation, resource budget and network
   configuration. A past success establishes that recorded job and runner only;
   recheck current state before using it as available capacity. Keep private host
   identities, paths and credentials in that project, outside this public Skill.
3. **Prepare before registration.** Exercise required downloads, tool versions
   and provider/package mirrors from the actual new runner environment and its
   selected network path. A host-side request does not test a guest's path. Reuse
   verified public binaries or images through the existing runbook, checking
   digests/bytes and required completion markers; do not copy registration state,
   job workspaces, cloud state or personal credentials. Missing downloads remain
   failures; do not fabricate cache markers or add an unverified network fallback.
   On persistent runners, provision system packages and browser OS dependencies
   through the deployment owner before jobs, rather than running system APT
   installation on every check. Keep tool/browser caches outside disposable job
   workspaces and within the approved trust boundary; verify them as the service
   account. A cache marker does not prove the matching executable works.

   Check minutes and hosted artifact/storage budgets separately: changing
   `runs-on` does not remove a workflow's GitHub upload/download dependencies
   ([GitHub billing](https://docs.github.com/en/billing/concepts/product-billing/github-actions)).
   If storage blocks required build handoff or evidence, preserve those outputs
   through an already-authorized deployment-owner store, outside disposable
   workspaces. Bind producer and consumer to repository, run ID/attempt and full SHA,
   verify content hashes and actual downstream tests, and retain the owner's
   retention/access contract. Do not silently drop outputs, ignore upload failures
   or delete historical artifacts to make the migration pass.

   Inventory optional cache backends separately from required artifacts.
   `actions/cache` and BuildKit `type=gha` still call remote cache services on a
   self-hosted runner ([Docker GitHub cache backend](https://docs.docker.com/build/cache/backends/gha/)).
   Compare measured restore/export cost, hit rate and storage/network limits
   with the existing persistent runner cache. Prefer that existing cache when
   its ownership, keying and cleanup contract fit; do not add a second cache
   merely because an action supports it. Preserve cold-cache correctness.
   Only an explicitly optional cache may degrade on cache-only failure, with a
   visible diagnostic; installation, tests, builds and required artifact handoff
   retain their failure behavior. The deployment owner and job logs verify this
   distinction; no bundled tool in this Skill chooses a cache backend.

   Resolve the actual package-store directory as the job's service account after
   setup, and keep the persistent store outside installation directories that
   the selected setup action removes ([pnpm setup installer](https://github.com/pnpm/action-setup/blob/v4/src/install-pnpm/run.ts)).
   Configure the same explicit store location in each consuming job. Accept
   persistence from a later job's positive cache-hit evidence while preserving
   installation and test checks; a configured path or existing directory alone
   is not proof. A cold-cache miss still performs normal installation and checks.

   Resolve each consumer's checkout and working directory from its actual workflow,
   including `actions/checkout`'s relative `path` and nested recovery entries
   ([checkout path input](https://github.com/actions/checkout#usage)). Prepare the
   verified source/dependency cache for those exact locations and the job's service
   identity through the existing deployment owner. A warmed ordinary CI checkout
   does not prove a differently located release or cleanup checkout will reuse it.
   Accept the cache from that consumer's actual job and required revision/object
   availability; keep cold-cache installation and tests correct. Do not overwrite
   another job's active checkout or copy its work-in-progress as a cache seed.

   For jobs running directly on a shared Linux runner host, use per-job service
   containers with free host ports and read the assigned port from
   `job.services.<service>.ports[<container-port>]`;
   fixed host ports can collide across listeners ([GitHub service networking](https://docs.github.com/en/actions/tutorials/use-containerized-services/use-docker-service-containers)).
   Read effective CPU, memory and task limits through the cgroup ancestors, not
   only the listener unit. Parent limits constrain children ([cgroup v2](https://docs.kernel.org/admin-guide/cgroup-v2.html)).
   Budget service and build containers created by a shared Docker daemon separately;
   a listener's limit does not automatically cap those containers. Read back the
   container/builder limits and reconcile their combined demand with the physical
   host budget ([Docker resource constraints](https://docs.docker.com/engine/containers/resource_constraints/)).

   Set test-worker concurrency from the effective CPU allocation, including
   ancestor quota/period and cpuset/affinity bounds, rather than the host's
   advertised core count or a runtime's parallelism default. Shared-parent
   capacity is an upper bound, not an exclusive reservation. Avoid stacking
   competing low-CPU duplicate check containers on the same physical host; prefer
   fewer adequately sized listeners matched to real host cores. Use the existing
   test runner's worker controls and verify the original suite under the real
   service limits before increasing timeouts. Keep assertions and timeout
   failure semantics; a lower worker count cannot excuse a genuine regression.
   The repository executor owns worker settings; read cgroup/runtime observations
   and actual suite results to accept the change.

   **Container concurrency caps:** inside cgroup-limited runner containers
   (`cpus`, `mem_limit`, `pids_limit`), `nproc` often reports host CPUs rather
   than container limits. Cap parallel build/test flags (such as `make -jN` or
   test runner `--maxWorkers`) to container limits from both cgroup `cpu.max`
   and `memory.max` (plus `pids_limit`), never raw `$(nproc)`.

   **Cap native threads inside test workers:** on Linux self-hosted containers
   running multiprocess tests, set `OPENBLAS_NUM_THREADS=1` and `OMP_NUM_THREADS=1`
   in the test job environment before processes start. Apply the equivalent
   single-thread settings for other BLAS libraries in use, such as
   `MKL_NUM_THREADS=1`. Otherwise each process can start its own library thread
   pool and oversubscribe the container's CPUs. Check the effective thread
   limits in the workers and compare tail runtimes under the same container
   limits and job mix. [OpenBLAS runtime variables](https://www.openmathlib.org/OpenBLAS/docs/runtime_variables/)

   **Admit only approved jobs to a low-memory fast lane:** route to the light
   queue only when the exact `(workflow, job)` pair is allowlisted. Use the
   workflow file identity and declared job ID. Send missing or unlisted pairs
   to the ordinary routing policy. A workflow-wide match or a job-name-only
   match can send heavy jobs to containers where they OOM. In the selector's
   unit tests, admit a known lightweight pair and reject a heavy job from the
   same workflow and the same job ID from an unlisted workflow.

   **Avoid straggler poisoning in heterogeneous pools:** GitHub does not strictly
   prefer lower runner IDs when dispatching concurrent jobs across idle runners
   sharing the same `runs-on` label. Mixing slower, memory-constrained, or
   production-loaded hosts into the same label as dedicated fast runners lets a
   single straggler multiply tail wall-clock latency across every parallel matrix
   PR and starve co-resident services. Isolate slower/shared hosts behind a
   distinct overflow label or retire them from heavy check pools rather than
   relying on runner registration order. When retiring a runner profile from
   configuration or GitHub, stop and remove its container/service on the host so
   it does not enter a crash-loop consuming host CPU.

   **Diagnose `Set up runner` slot-lock stalls before blaming GitHub queues:**
   when jobs spend many minutes inside `Set up runner` before checkout on a
   self-hosted host that enforces a local concurrency lock (such as heavy-slot
   locks), check whether active listeners for the same repository on that host
   exceed the host's slot budget. Keep per-host listeners for a given heavy
   repository at or below the host's heavy-slot limit.

   For mixed-architecture pools (for example, Linux ARM64 and X64 runners sharing
   one checks label), pin architecture-specific checksums for downloaded tool
   archives instead of a single-architecture hash, and keep tool/provider cache
   paths partitioned by `${{ runner.os }}-${{ runner.arch }}`. Route heavy
   target-architecture container builds (such as `linux/amd64` images) to a
   dedicated native builder profile with strict job/workflow allowlisting rather
   than slow QEMU emulation on an ARM64 check host. On Linux filesystems mounted
   with `relatime`, avoid asserting full `os.stat()` equality to prove a file was
   untouched because `st_atime` can advance on reads; compare inode, mode, size,
   `st_mtime_ns` and `st_ctime_ns` instead.

   **macOS-to-Linux self-hosted migration traps:**
   - Service units with `UMask=0077` check out files as `0600`; workflows or tests asserting world-readable (`0o444`/`a+r`) static assets need an explicit permission step or compatible umask.
   - `actions/setup-python` builds are dynamically linked against `libpython`; child processes that strip `LD_LIBRARY_PATH` can crash by loading a mismatched system `libpython`. When the minor version matches, pass a statically linked system interpreter (such as `/usr/bin/python3`) to isolated subprocesses.
   - Linux `<6.13` coarse jiffy mtime (~4 ms) can cause same-tick collisions on immediate same-size overwrites in filesystem freshness tests.
   - When migrating a repository whose hosted CI was previously billing-blocked, reproduce failing tests locally on `origin/main` before debugging the runner — merges landed during the outage often carry pre-existing regressions.

   Configure job hooks with the supported `.sh` or `.ps1` entry point: GitHub runs
   Bash with `-e <path>` or PowerShell with `-command ". '<path>'"`. A Python
   shebang is not a supported hook launcher; use an owned shell wrapper invoking
   the intended interpreter. Keep hooks outside job-writable directories, bound
   their synchronous work, and verify execution in the actual job's **Set up runner**
   or **Complete runner** log. A direct script smoke test cannot prove the runner
   invokes it ([GitHub job hooks](https://docs.github.com/en/actions/how-tos/manage-runners/self-hosted-runners/run-scripts)).
4. **Keep checks and production routing separate.** Add capacity only to the
   authorized workload. Preserve a production deployment's single-writer labels,
   credentials and controller when expanding a checks pool. A new registration
   does not authorize relabeling, stopping or restarting an existing listener,
   another session's process or a shared service. Diagnose those read-only unless
   the current task explicitly authorizes the exact affected process and impact.

   **Homogeneous latency pools and lane isolation:** avoid mixing significantly
   slower hosts (such as 2x+ slower VM or WSL2 runners) into the same default
   label pool as fast hosts — GitHub dispatches randomly across matching runners
   and degrades p50/p90 latency. Move slower or specialized hosts to distinct
   labels (such as `*-overflow` or `*-builder`), and keep dedicated
   release/deploy labels isolated from routine PR check labels to prevent
   head-of-line blocking.

   **Pre-scale repository allowlist check:** before starting a newly registered
   replica (such as `-2` or `-3`) for a repository, grep `.github/` and CI
   scripts for hardcoded runner-name or artifact-profile allowlists (for example,
   scope selectors, validation-reuse scripts, or `.github/actionlint.yaml` checking
   exact `RUNNER_NAME`). Land the selector/reuse code and test update first — or
   keep the new listener stopped until merged — so it does not reject live PR runs
   on admission.

   **Repository-to-organization pool blue-green cutover checklist:**
   - **Audit hardcoded runner-label selectors and SLO monitors before switching scope:** grep CI proof-reuse scripts (for example, `TRUSTED_RUNNER_LABEL`), dispatch allowlists, and monitoring scripts for repository-scoped runner endpoints (`repos/OWNER/REPO/actions/runners`) or legacy pool label names. Derive the API scope (`orgs/<org>/actions/runners` vs. `repos/OWNER/REPO/actions/runners`) from the configured pool scope so organization-scoped pools neither trigger false offline alerts nor miss proof reuse.
   - **Migrate warm heavy caches before retiring the legacy pool:** before stopping legacy repository-scoped runners, pre-warm or copy persistent read-only tool and dependency caches (such as Python virtual environments, bare Git object mirrors, and Playwright browser binaries) into the new organization-scoped runner cache volumes so the first wave of PRs does not hit cold-cache timeouts. Never copy `.runner`/`.credentials` registration state or job `_work` workspaces.
   - **Audit OS package installs under hardened systemd units (`NoNewPrivileges=yes`):** workflows moving from permissive containers or host users onto systemd-hardened runners cannot run `sudo apt-get` at job time because `NoNewPrivileges=yes` blocks setuid escalation. Pre-install required OS packages (such as document converters or system libraries) in the host baseline before routing workflows to those runners.
   - **Defer deleting GitHub registrations for offline hosts until they return online:** when retiring legacy registrations across a multi-host fleet, keep an offline host's GitHub registration intact until the host reconnects, then retire its container or systemd unit, unused state volume, and GitHub registration together in one window. Removing the remote registration while an offline host's service remains configured triggers zombie reconnect loops and CPU spin as soon as that host comes back online.
5. **Accept the actual job on the intended runner.** Read the run's exact SHA and
   specific job's runner ID/name, labels, steps and terminal conclusion. Registration,
   `online`, a network probe or another runner's successful job cannot establish
   the target runner's capability. First look for an in-flight or completed
   ordinary job on that exact runner that covers the requested workload. For
   recovery, require it to have started after the runner reconnected. Let a
   matching in-flight job finish. If a suitable ordinary job is unavailable,
   use an existing targeted workflow or canary that covers the same requirement,
   within the task's dispatch authorization. A shared-label
   run may land on any matching runner. Check the actual assignment before
   accepting its result. Report the runner as connected and job acceptance as
   pending if no matching job has finished. For a parallel-capacity claim, also
   verify overlapping actual job execution and host resource budgets.
   On failure, read the failed job/step and that runner's current Worker diagnostics
   before changing configuration. Report pending, offline, busy and failed states
   separately; stop once the requested workload and capacity claim are evidenced.

   **Valid performance comparisons:** when benchmarking runners or capacity
   changes, never compare an early-failing run's wall time against a full green
   run; compare completed successful runs covering the same check scope.

Use these read-only queries with verified repository/run identifiers:

```bash
gh api -X GET 'repos/OWNER/REPO/actions/runners?per_page=100' --paginate \
  --jq '.runners[] | {id,name,status,busy,labels:[.labels[].name]}'
gh run view RUN_ID -R OWNER/REPO --json status,conclusion,headSha,url
gh api -X GET 'repos/OWNER/REPO/actions/runs/RUN_ID/jobs?per_page=100' --paginate \
  --jq '.jobs[] | {id,name,conclusion,runner_id,runner_name,labels,steps}'
```

Expect explicit runner rows and the selected job's identity and result. An empty
result does not establish available capacity; reconcile the scope/access and selector.
Physical-host mapping and resource limits require the project's deployment inventory.

## Self-Hosted Runner Mechanisms (job hooks & background tasks)

Hard facts that bite any task running a **job hook** (`ACTIONS_RUNNER_HOOK_JOB_STARTED` /
`ACTIONS_RUNNER_HOOK_JOB_COMPLETED`) or a **background process** on a self-hosted runner.
All verified on a real macOS + Windows fleet (2026-09-20). These are GitHub platform
behaviors, not fleet-specific config — read this before writing any runner hook / sampler /
long-lived process.

1. **Job hooks receive the default environment variables only — step-scoped ones are not
   injected.** So `GITHUB_RUNNER_NAME` and `GITHUB_TOKEN` are **empty** in the
   job-started/job-completed hook process. The design record says it outright: hooks "will
   have access to the standard default environment variables", and variables that are "step
   specific like `GITHUB_ACTION`" "will not be set" (`actions/runner`
   [ADR 1751](https://github.com/actions/runner/blob/main/docs/adrs/1751-runner-job-hooks.md)).
   Workarounds, both verified on a fleet: read the runner name from the runner-root `.runner`
   file's `agentName` (cross-platform reliable), and pass a token by writing it to
   `$RUNNER_TEMP/<file>` from an `if: always()` step at the end of the job (it runs after all
   steps, before the Complete runner hook), deleting it after reading. **There is also no
   timeout setting for either hook** — a hook that waits forever holds the job's *Set up
   runner* / *Complete runner* step with it, so bound your own work with a watchdog timer and
   per-call timeouts (source: [Running scripts before or after a
   job](https://docs.github.com/actions/hosting-your-own-runners/running-scripts-before-or-after-a-job)).

2. **Windows runners reap background processes via a per-job Job Object.** A background process
   started with `Start-Process` from the job-started hook belongs to the runner's per-job Job
   Object; when the hook returns, the runner tears that Job down and kills the child (observed:
   sampler wrote 1 line then stopped, with an empty log — i.e. killed, not crashed). macOS
   `nohup ... &` detaches from the process group and survives (a sampler ran the full build,
   ~141 samples). Windows has **no nohup equivalent**: `CREATE_BREAKAWAY_FROM_JOB` via P/Invoke
   is unreliable (struct marshalling gave err=123), and `schtasks` doesn't run tasks under a
   headless SSH session. Reliable pattern: put anything that only needs to run *at job end*
   (e.g. a resource snapshot) inside the collector itself (the job-completed hook runs reliably,
   unaffected by the Job Object) rather than depending on a background process surviving the
   whole build.

3. **Windows platform traps.** ① `shell: bash` on a Windows runner resolves to the WSL launcher
   `C:\WINDOWS\system32\bash.EXE`, which eats Windows backslash paths ("No such file") — always
   use `shell: pwsh`, and for cross-platform steps use a `node -e` one-liner or split by
   `runner.os`. ② `CreateProcess` (with `lpApplicationName=null`) does **not** search PATH — a
   bare `powershell.exe` gives err=123 (ERROR_INVALID_NAME); pass a full path (`$PSHOME`). ③
   PowerShell `$ErrorActionPreference='Stop'` turns the first transient error (e.g. a
   `Get-Counter` hiccup) into a terminating error that exits a sampling loop after ~1 iteration —
   use `Continue` + a per-tick try/catch. ④ Building JSON by string-concatenating in PowerShell
   is a quoting minefield (`-replace '"',''''` is a parse error) — construct records with
   `ConvertTo-Json`.

4. **Docker Compose `up -d` can silently skip recreating a drifted runner container (and avoid Go `text/template` delimiter traps in `docker inspect` readbacks).** When
   updating security hardening (`cap_drop: [ALL]`) or proxy environment variables on a
   Docker-hosted runner, Docker Compose can print `Container ... Running` and exit `0` without
   recreating an existing container whose `com.docker.compose.config-hash` label already matches
   despite stale runtime `HostConfig.CapDrop` or `Config.Env`. After confirming the runner is
   isolated and idle, pass `docker compose up -d --force-recreate --no-deps` and independently
   read back the live container by parsing raw JSON (`docker inspect <container> | python3 -c ...`
   or `jq '.[0] | {cap_drop: .HostConfig.CapDrop, env: .Config.Env}'`) rather than concatenating
   multiple fields in a Go `text/template` `--format` string: raw `\t` outside a quoted `{{"\t"}}`
   action prints literal `\t`, space delimiters break when env values contain spaces, and
   hand-written mock `docker` stubs in unit tests hide format-template bugs until real-daemon
   rollout. Always verify the readback against one live container before rolling across a fleet.
   When upgrading a legacy runner to `cap_drop: [ALL]`, also clear any root-owned directories
   left inside `_work/` before running isolated validation so the job-completed hygiene hook does
   not fail with `PermissionError`.

## Purging Public Run History

Deleting workflow runs does NOT remove every publicly visible trace. The anonymous-visible surfaces of a repository are: releases, tags, `actions/runs`, `deployments`, `actions/artifacts`, pull requests (closed PRs and their commit history are permanent), branches, and attestations.

### Back Up Before Deleting (runs are unrecoverable)

```bash
# Full run metadata, then per-run logs + jobs
gh api "repos/OWNER/REPO/actions/runs?per_page=100" --paginate > runs-all.json
gh api "repos/OWNER/REPO/actions/runs/RUN_ID/logs" > RUN_ID.zip
gh api "repos/OWNER/REPO/actions/runs/RUN_ID/jobs?per_page=100" --paginate > RUN_ID-jobs.json
unzip -tq RUN_ID.zip   # verify archive integrity; a non-empty file is not proof
```

### Delete Runs, Then Their Deployment Records

Environment deployment records are an independent state surface: they survive run deletion and stay anonymously visible via `/deployments` and the repo homepage Environments panel. Deletion is two-step (active deployments refuse direct DELETE):

```bash
gh api -X DELETE "repos/OWNER/REPO/actions/runs/RUN_ID"

gh api -X POST "repos/OWNER/REPO/deployments/DEPLOY_ID/statuses" -f state=inactive
gh api -X DELETE "repos/OWNER/REPO/deployments/DEPLOY_ID"
```

### Verify by Readback, Anonymously

Transient API failures (`EOF`, SSL resets) make single exit codes unreliable — retry failures, then treat an unauthenticated readback as the only acceptance evidence:

```bash
curl -s "https://api.github.com/repos/OWNER/REPO/actions/runs?per_page=5" | jq .total_count
curl -s "https://api.github.com/repos/OWNER/REPO/deployments" | jq length
```

Notes: artifacts die with their run; release attestations disappear from the API when their release is deleted (underlying Sigstore transparency-log entries are append-only and cannot be removed); environments themselves are configuration, not history — keep them if workflows reference them.
