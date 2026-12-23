---
name: ci-demand-and-notifications
description: >-
  Resolve CI notification overload and Actions allowance exhaustion from repository
  purpose, change risk, execution ownership and verified demand. Read before reducing
  checks, changing notification delivery or migrating jobs to self-hosted runners.
---

# CI demand and notification delivery

The executing agent owns this procedure. It uses the existing GitHub CLI and
repository tools; it does not install a watcher or automatically wake an agent.
An inspection request remains read-only. Apply repairs only within the user's
authorized repository/account scope and the operating contract in SKILL.md.

## 1. Bind the business outcome and the real workload

Use the user's requested result as acceptance: necessary changes remain checked,
irrelevant changes avoid expensive work, failures have an executor, and routine
run results do not require the user to triage an inbox. Do not substitute fewer
red runs, more runner registrations or a larger paid allowance for that result.

Read repository metadata, current project instructions and the branch/SHA from
the actual runs. A repository called a template can also hold an active product
branch. Its name, template flag and default branch alone do not establish use.
Bind the selected actor through SKILL.md, then use read-only queries such as:

```bash
gh repo view OWNER/REPO --json nameWithOwner,isPrivate,defaultBranchRef,description
gh run list -R OWNER/REPO --limit 30 --json databaseId,workflowName,headBranch,headSha,event,status,conclusion,url
gh api -X GET 'repos/OWNER/REPO/contents/.github/workflows?ref=FULL_SHA' --jq '.[]|{name,path}'
```

Expect a fully qualified repository, observed run branches and immutable SHAs,
and workflow paths at that SHA. An empty or failed response is not evidence that
checks are unnecessary. Treat the run list as a sample, not a month-wide count.

Classify purpose from current business records before choosing a policy:

| Actual purpose | Question that determines necessary checks |
|---|---|
| Stored template or frozen reference | What changes before another person instantiates or consumes it? Verify those changes or the next delivery; continuous application deployment needs its own purpose |
| Maintained template/library | Can a supported consumer still install, build and use changed behavior? Check relevant code, dependencies and release inputs |
| Active product | Which changed user behavior, integration or release can regress? Keep the checks that establish those properties |
| Mixed repository | Which branch and paths serve each purpose? Keep product and template responsibilities distinct without renaming or migrating the repository as a side effect |

Removing a release guarantee, required check or scheduled assurance is a policy
change. Do not infer its authorization solely from a request to reduce noise.

## 2. Separate consumption, test failures and failures before execution

Read failed jobs and their check annotations before classifying a run:

```bash
gh api -X GET 'repos/OWNER/REPO/actions/runs/RUN_ID/jobs?per_page=100' --paginate --jq '.jobs[]|{id,name,conclusion,runner_name,labels,steps,check_run_url}'
gh api -X GET 'repos/OWNER/REPO/check-runs/CHECK_ID/annotations?per_page=100' --paginate --jq '.[]|{annotation_level,message}'
```

Budget/payment annotations with no executed steps establish that those tests did
not run. Keep that result distinct from assertion failures, environment/setup
failures, cancellations and jobs still queued. Never call an unexecuted test green
or explain it as a code regression. Preserve unrelated genuine failures.

### Explicit merge after a service-initialization failure

If a service image cannot be pulled before checkout, the application build and tests have
not run. Record the setup failure and any existing local validation with their actual scope.
Read effective repository requirements and the task contract before calling the PR blocked.

An owner's explicit instruction after that disclosure can authorize a task-level merge
exception. It does not satisfy or bypass repository-required checks or approvals. When those
requirements are satisfied or positively absent and the instruction covers this PR, follow
the [normal exact-head merge and readback](pr_operations.md#merging-prs). Reassess the next
action under that instruction rather than repeat the earlier automatic-merge stopping reason.

Keep failed/skipped CI results intact: merged source does not establish test success,
deployment or production acceptance. Shared-service repair retains its own scope and
interruption authorization; a merge request does not grant it. Finish the task-owned branch
and worktree cleanup through `git-safety-net` without changing the repository's release line.

### Account allowance

For an account allowance question, obtain the current billing report for the
actual owner and period. Personal and organization billing are separate scopes:

```bash
gh api -X GET 'users/OWNER/settings/billing/usage' -f year=YYYY -f month=MM
gh api -X GET 'orgs/ORG/settings/billing/usage' -f year=YYYY -f month=MM
```

Read raw `usageItems` fields before aggregating: product, SKU, quantity, unit,
repository, gross amount, discount and net amount. Resolve repository visibility
before attributing allowance consumption. Standard public-repository hosted jobs
and self-hosted execution are free; public usage rows are not private allowance
consumption. Minutes, storage and larger-runner charges differ. A zero net amount
alone does not tell why a discount exists or how much allowance remains. Verify
the plan, SKU rules and account budget before reporting exhaustion or a forecast.
If billing access fails, retain unknown; job annotations still prove the named
run was blocked. See [GitHub billing](https://docs.github.com/en/actions/concepts/billing-and-usage).

On private repositories that use self-hosted runners — or whenever remaining
hosted allowance is unverified — do not treat switching jobs to GitHub-hosted
runners (such as `ubuntu-latest`) as a default unblocking or speedup option.
Inspect live self-hosted runner inventory, concurrency locks, and idle owned
hardware first, and confirm remaining private allowance before adding hosted
jobs.

## 3. Remove unnecessary demand before moving execution

Audit and remove dead demand **before** scaling self-hosted runners: retired workflows still targeting hosted runners, redundant `push` triggers already enforced by `strict: true` PR branch protection, duplicate reusable CI jobs re-run inside every release workflow, sequential targets that execute the same unit-test suite twice (for example, `make verify` and `make test` both running the full suite), and closed one-off incident tests that add runtime without protecting active contracts. Adding workers to a bloated CI hides contention instead of fixing it. Conversely, once per-run work is lean, measure **queue wait time against host idle capacity** — a single self-hosted runner on a mostly idle multi-core host still produces multi-PR head-of-line queues until scaled to match concurrent PR/main demand.

Do not prune unit tests solely because recent CI history shows zero failures (survivor bias): high-value regression guards often pass 100% in CI because they catch defects locally before push or lock invariants earned from past outages. Cut CI cost and false reds in this order before deleting tests:

1. **Gate dangling publish/deploy jobs first.** When a repository deploys locally or through another channel and leaves registry/deploy secrets unset, unconditional publish/deploy jobs fail every default-branch push. Gate them on explicit `workflow_dispatch` (or explicit release tags) while keeping registry/secret validation gates intact.
2. **Remove test-framework and fixture overhead without deleting assertions.** Inspect real step logs for silent stalls and repeated work — for example, Playwright's default `gitCommitInfo` plugin runs `git fetch` on `persist-credentials: false` checkouts and can stall for minutes per browser step unless `captureGitInfo: { commit: false, diff: false }` is set; synthetic media/archive fixtures regenerated per test can be cached in-process by content SHA-256; independent serial test files can be run in isolated parallel workers bounded by host/cgroup capacity.
3. **Add fail-closed path scoping and `concurrency` cancellation** so unrelated edits skip heavy suites and superseded PR runs cancel automatically.
4. **Retire unwired or "brittle" test files only after reading the real code.** Verify test discovery and live-module references before deleting unwired files; an unwired suite covering an active module is a wiring gap, not dead weight. Likewise, before rewriting or deleting tests flagged by static scans as brittle source/documentation literal-grep checks, read the actual test code to confirm whether file reads target repository source/docs or temporary fixture JSON/snapshot/compiled-harness files.

For each expensive job, name the behavior it protects and the inputs that can
change it. Use actual historical diffs for both directions: unrelated business
prose should avoid application builds; application, dependency, CI, test and
runtime/prompt changes should retain the appropriate checks. Markdown can be an
executable prompt or application input; file extension alone is not a safe rule.
When exempting documentation edits from application builds, enumerate verified
human-documentation directory allowlists and keep feature/spec input trees,
non-Markdown assets (`.json`, `.mdx`, `.sh`), and documentation-SSOT checks
fail-closed.

Prefer a repository-owned change selector with a conservative full-check outcome
for unknown paths, missing/truncated diff information or unsupported events.
Selector failure must remain visible and cannot make a required check succeed.
When adding path-filtered domain suites inside a single required check job, verify
three recurring failure modes before merge:

1. **Tool-setup `if:` parity**: every conditional runtime/package-manager step
   (such as `setup-uv`, `setup-node`, `setup-go`, or CLI installers) must enable
   whenever **any** downstream domain step that invokes it is enabled.
2. **Cross-domain and naming blind spots**: replay real file paths across shared
   modules, IaC roots, and kebab-case vs snake-case script/test pairs to ensure
   editing a production file triggers every suite that parses or validates it.
3. **CI self-change full fallback**: edits to the workflow file itself, root
   `Makefile`, or shared quality task definitions should force all domain suites
   to run rather than partially validating a changed selector.
4. **Canonical derivation and fail-closed shared-fixture handling**: derive
   test-module-to-group mappings directly from the canonical step/group table
   rather than hand-maintained substring heuristics, and scan cross-file imports
   or module-name references so edits to shared test fixtures or production
   modules fail closed to the full suite (or full parallel shards).
5. **Expression-injection and `$GITHUB_OUTPUT` hygiene**: never interpolate
   `${{ ... }}` expressions or raw git filenames into `run:` shell commands or
   `$GITHUB_OUTPUT` values. Emit fixed constant enum reason codes, reject
   newlines/shell metacharacters before writing `$GITHUB_OUTPUT`, and pass
   workflow outputs into `run:` blocks strictly via `env:`.

Inspect branch rules and required check names before filtering. Workflow-level
path skips can leave required checks pending; use job selection or an always
reported aggregate where that contract needs a terminal result. Do not weaken
protection to work around a pending check. See [GitHub path filtering and skipped
checks](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#onpushpull_requestpull_request_targetpathspaths-ignore).

Selector-level patterns eliminate recurring overhead without weakening
coverage:

- **Sparse checkout and shallow diffing for selector jobs:** On large repositories — especially
  self-hosted runners whose post-job hook wipes the workspace after each job —
  configure the lightweight selector job with `fetch-depth: 1` and `sparse-checkout` covering only CI
  scripts, workflow files, and selector tests instead of checking out full history (`fetch-depth: 0`)
  and deleting the entire tree on every run. Fetch only the exact comparison base commit (or query the
  GitHub Compare API) when computing changed paths, and when the selector must enumerate
  repository roots (such as packages or skills), read the Git tree directly
  (`git ls-tree -r --name-only HEAD`) rather than walking a full working tree.
- **Zero-hydration blob-only fetches on LFS-heavy repositories:** When a validation job reads only a
  handful of frozen or historical files from an LFS-heavy repository, keep `lfs: false` on checkout
  and fetch historical trees with `git fetch --filter=blob:none --no-tags --depth=1` followed by
  targeted blob retrieval (`git show <commit>:<path>` or `git cat-file --batch`) instead of hydrating
  full commits or LFS objects.
- **Avoid `push` + `pull_request` double-billing on private repositories:** Do not pair an unfiltered
  `on: [push, pull_request]` trigger on feature branches; restrict `push` to protected branches (for
  example, `branches: [main]`) and add per-PR `concurrency` cancellation so each feature-branch push
  runs once on `pull_request` instead of twice.
- **Two-stage rollout for commit- and digest-pinned CI selectors:** When a workflow pins its selector
  script to an immutable commit SHA and content SHA-256 on the default branch, land the updated
  selector script in Stage 1 first, observe a clean run, and bump the pinned ref and digest in a
  Stage 2 PR (a single PR cannot self-pin a merge commit SHA that does not yet exist on `main`).
- **Fail-closed boolean flags for heavy system tools and self-calibration:**
  Emit explicit selector flags (defaulting to `true` on full-check runs, unknown
  paths, or diff errors) to gate expensive system-package installs (such as
  `ffmpeg`, browsers, or document toolchains) and CI self-calibration suites so
  routine docs or unrelated changes skip them while every unconditional security
  and impacted-target check still runs. Keep any runtime setup action (such as
  `setup-uv`, `setup-node`, or `setup-python`) unconditional whenever an
  unconditional step in the same job invokes that runtime, matching
  **Tool-setup `if:` parity** above.
- **Audit ghost Dependabot runs without `.github/dependabot.yml` (`automated-security-fixes`):**
  On multi-repo accounts and organizations, dynamic `dependabot/dependabot-updates`
  runs can generate hundreds of 24-hour-cancelled jobs across dormant repositories
  and upstream forks that have **no** `.github/dependabot.yml` file at all, because
  GitHub's repository-level `automated-security-fixes` setting remains enabled
  independently of version-update configs. Before sweeping, separate active
  first-party repositories from dormant (`0` authored runs) or upstream-fork
  repositories. For authorized noise reduction on dormant/fork targets, inspect
  `GET /repos/OWNER/REPO/automated-security-fixes`, disable via
  `DELETE /repos/OWNER/REPO/automated-security-fixes` (reversible via `PUT`,
  preserving passive vulnerability alerts and all code), and independently `GET`
  read back `enabled: false`. Check separately for `.github/dependabot.yml`,
  since disabling automated security fixes does not stop scheduled version updates.
- **Pair shift-left workflow gates with runtime telemetry to prevent recurrence:**
  Prose CI checklists alone do not stop waste from returning across active multi-repo
  fleets. Enforce high-confidence mechanical invariants at commit time with a
  zero-overhead fast-path, ratchet-mode pre-commit guard (blocking newly introduced
  `push`+`pull_request` double triggers, missing `concurrency`/`timeout-minutes`,
  bare `fetch-depth: 0` without `filter: blob:none`/`tree:0`, unjustified `lfs: true`,
  paid hosted macOS/Windows runners on private repos, and sub-hourly crons while
  keeping unchanged legacy debt advisory and allowing `# <guard>: allow=<rule> (<reason>)`
  opt-outs), and pair it with a lightweight periodic fleet watchdog tracking org
  billing burn pace, chronic 100%-fail workflows, duplicate-SHA storms, and PR P90
  regressions.

Map duplicate workflows by actual commands, fixtures and assertions. Preserve
distinct suites while reusing a build only when its SHA, dependencies, environment
and artifact contents match the consumer. A reusable workflow can retain a safe
standalone manual entry. Do not turn a check-only manual action into a deployment.
PR validation and post-merge validation are not inherently equivalent: the latter
can test an integrated tree. Remove repeated work only with matching input evidence.

Immediately before merging, the executing agent rereads the hosted head/base SHAs,
mergeability, required checks for that exact head, and current protection/review
requirements. The current base is an observation at merge time, not a requirement
to preserve the base SHA recorded when work began. Pin the reviewed head with
`--match-head-commit`; an unknown or unsatisfied merge requirement remains a blocker.

An unrelated base advance alone does not require updating the PR branch, creating
a new head or rerunning CI. Keep the checked candidate when the advance leaves its
relevant validation inputs unchanged and current repository rules permit merging.
Required up-to-date checks, merge queues, review requirements and conflicts still
govern readiness ([GitHub branch protection](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches#require-status-checks-before-merging)).
When the candidate or its tested code, suites, workflow/tool/dependency inputs or
environment actually changes, run the affected normal validation under that policy.

Merge readiness does not establish PR-to-merge validation reuse. A required check
accepted for the exact PR head does not prove the integrated tree was tested.
For reuse, apply the full tree, execution-input and successful-run evidence checks
below; a different integrated tree retains normal checks even if the base advance
did not require updating the PR branch.

For PR-to-merge reuse, have the repository's validation job record its actual
checkout commit and `git rev-parse HEAD^{tree}` after checkout. A PR head SHA or
run metadata alone does not identify the tested tree: the default PR checkout
is the synthetic merge result ([GitHub PR checkout](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#how-the-merge-branch-affects-your-workflow)).
Use the repository-owned selector/evidence reader to match that tree against the
integrated checkout, together with the required suites, workflow/tool/dependency
inputs and environment contract. Record the source run ID/attempt and verify its
terminal success and required jobs; a skipped, failed, cancelled or partial run
cannot supply success for an unexecuted suite. Evidence must come from the
authorized repository/workflow and trust boundary, not arbitrary PR-written data.

For checks whose result depends on a comparison base, such as version
progression or changed-path selection, record the exact base used by the check.
Compare that PR base with the merge push's `before` SHA. Reuse the affected
scope only when the bases match, even if the tested and integrated trees match.
A missing or different base selects normal validation for that scope.

Inspect the complete relevant same-head workflow run listing, including failures,
queued/in-progress runs and reruns, before choosing success evidence. Resolve the
freshest execution from validated run/attempt metadata; run ID or creation time
alone can hide a later rerun. Bind its jobs and log evidence to that exact attempt.
If the latest execution failed, was cancelled or remains unfinished, do not pick
an older green run. Incomplete history, unknown ordering or any unresolved parallel
execution retains normal checks. A newer complete success may supersede an earlier
completed failure when all the other tree, environment and scope proofs match.

On a merge push, reuse only the covered validation scopes. Missing, expired,
ambiguous or unreadable evidence, changed inputs, and direct pushes without a
matching successful validation retain the normal checks. Keep a visible decision
with the source run and reason; do not manufacture fresh test results or hide an
evidence-reader failure. Keep publishing, deployment and release-specific image
builds independently eligible. Before claiming deduplication, observe an actual
matching merge push that avoids heavy validation and a nonmatching case that
still selects it. This Skill supplies the operator procedure; the repository's
CI implementation must enforce the comparison and fallback.

Before requesting additional CI for overlapping parallel PRs, compare their
current changes and confirm which owner and candidate will carry the work.
Use that candidate's verified checks for the required coverage. If coverage or
the handoff is unclear, keep the existing validation. Before retiring redundant
work, follow [parallel PR convergence](pr_operations.md#converging-parallel-prs-and-retiring-remote-branches)
to verify what landed and confirm authority to close or cancel.

Cancel superseded validation within the same relevant branch/PR when its existing
contract permits; preserve release single-writer behavior and do not cancel a
deployment to save minutes. Avoid collapsing unrelated release traffic behind one
global lock: route genuinely read-only operations (checks, plans, inspections) to
a per-run concurrency group so they never block writes or each other, and scope
write locks by target environment (for example, staging vs production). When a
caller workflow invokes a reusable multi-environment release workflow, give the
caller job its own serialization group and lock each inner deployment job on its
matching target-environment group rather than nesting the same concurrency group
across caller and callee (which deadlocks). Use the repository's deployment owner
and the [concurrency contract](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency).

After demand selection, use workflow_operations.md's **Self-Hosted Runner Capacity
and Acceptance** procedure before changing `runs-on`. Registration scope, labels,
architecture, Docker services, memory limits, network and physical-host budgets
must fit the actual job. A runner dedicated to another repository is not shared
capacity. Preserve production listener/process ownership. Prove the intended job
on its intended runner; an online row cannot establish the migration.

No matching registration is a preparation gap, not proof that self-hosted execution
is unavailable. If the user authorized using owned capacity, inspect other authorized
hosts and prepare a compatible repository-scoped profile through the deployment owner.
Continue to an actual check job; stop only at a demonstrated capacity, trust or
authorization boundary, not merely an unmatched label or another repository's runner.

### Eliminate ceremony that inflates CI latency without catching bugs

Before tuning runners, check whether the workflow itself creates avoidable queue
and wall-clock inflation:

- **Skip two-PR selector pin ceremony on private repositories:** when a workflow
  already restricts untrusted forks (`head.repo.full_name == github.repository`),
  load the lane selector from the trusted default branch (`?ref=main`) on
  `pull_request`/`schedule` and from `$GITHUB_SHA` on `push`. A PR still cannot
  alter its own selector before merge, while merged selector updates take effect
  immediately without a second SHA-pin PR.
- **Cancel superseded default-branch `push` runs on high-merge-rate repositories:**
  grouping `push` checks by workflow + ref with `cancel-in-progress: true` (while
  keeping scheduled full safety-net runs isolated per `run_id`) prevents rapid
  back-to-back merges from stacking full matrices onto a finite self-hosted pool.
- **Scope pure CI-selector/harness edits to their contract/unit lane:** edits
  that touch only the lane selector and its unit tests should run the contract/unit
  lane that executes those tests instead of triggering unrelated frontend builds
  and browser E2E shards, while keeping `.github/workflows/*` fail-closed.
- **Bind PR-to-main proof reuse to trusted runner pool labels, not individual
  runner names/IDs:** pinning reuse checks to a single runner name yields near-0%
  reuse on multi-runner pools even when an exact-tree PR run already passed on
  another trusted runner in the same pool.

## 4. Allocate failure handling and human attention

For an agent-owned change, the executing agent reads the exact checks before
declaring delivery. It resolves authorized defects or reports a concrete blocker
with the next executor and recovery condition. Do not hand the user dozens of raw
failure emails as the work queue. For a zero-step spending-limit/billing block or
repo-wide zero-job `startup_failure` before an authorized bypass or policy-permitted
merge, follow
[pre-merge local CI equivalence](workflow_operations.md#pre-merge-local-ci-equivalence-for-zero-step-budget-blocks)
under the repository's existing merge and reporting contract.

Before reducing notification delivery, verify how failure handling remains
available: the active task's executor, an existing maintenance process or an
explicit owner. State any gap. This procedure does not supply unattended coverage
for failures outside an active task. Do not create schedules, send messages or
promise automatic remediation without a separately authorized executor.

Read the selected account's current notification settings. GitHub **Settings →
Notifications → System → Actions** supports GitHub/web and email delivery plus
failure-only filtering. If already failure-only, another failure filter cannot
solve an inbox flooded by failed runs. Under authorized notification repair,
retain the desired GitHub-visible results and change only Actions email delivery;
preserve PR, mentions, issue, security and billing channels. Record the old choice
for rollback and independently reload/read back the saved account setting. Use
the documented UI for this setting, not an invented REST request field. See
[GitHub Actions notifications](https://docs.github.com/en/subscriptions-and-notifications/how-tos/managing-github-actions-notifications).

Escalate a grouped problem when it affects a user/release, requires a product or
spending decision, or exceeds authorized repair. Include impact, affected exact
run/commit, action already taken and the remaining decision. Group repetitions of
the same incident; a new raw failure is not automatically a new human decision.
This is the actionable-alert principle in [Google SRE](https://sre.google/sre-book/monitoring-distributed-systems/).

## 5. Verify the result and stop

At the published SHA, replay known unrelated and risk-bearing diffs through the
actual selector; confirm retained assertions, safe manual entries and release
conditions. Observe actual hosted jobs where available. Compare before/after
heavy-job demand separately from measured billable usage: replayed selection
does not establish future monthly savings. Verify the account's notification
setting separately from future email delivery.

Report changed-and-verified facts, pending runtime evidence and policy decisions
separately. A budget-blocked hosted run remains unverified there even if its local
equivalent passes. Claim unattended handling only after the authorized executor
has demonstrably consumed and handled an actual event. Stop when the requested
batch is verified or a concrete authorization/environment boundary is reached;
do not replace business acceptance with another monitor, dashboard or Skill.
