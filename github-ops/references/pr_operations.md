# Pull Request Operations Reference

All writes follow the target, authorization, impact-preview, and independent-readback contract
in [operating and checked-invocation contract](../SKILL.md#universal-operating-contract).


## Creating Pull Requests

### Basic PR Creation

When preparing a sparse checkout or `--no-checkout` worktree, the publishing
agent must materialize the tracked configuration used by the repository's checks
before editing, committing, or interpreting their findings. Pin the recovery ref
to a full commit SHA. In a fresh `--no-checkout` worktree, first confirm that its
index and selected files were initialized from that ref; setting sparse patterns
alone does not prove the checkout is populated. Inspect the ref's tracked files
and active hook/checker entry points to determine their actual input roots,
policy files and referenced dependencies, including any ref-policy export used
instead of working-tree configuration. A path omitted by sparse checkout is not
evidence that the repository declares no policy.

Compare the required tracked inputs with the materialized files. Preserve the
existing sparse selection and any in-progress edits; extend it with Git's
`sparse-checkout add` in its current cone/non-cone mode, or use the repository's
existing preparation tool. Read back each recovered file and verify its bytes
against the pinned ref. If a required input is missing, differs unexpectedly, or
its dependencies cannot be determined, stop preparation at that gap. Restore
omitted files from the same ref; reconcile intentional policy changes through
their existing owner before resuming. Do not invent a declaration, add individual
exceptions, change exposure settings, or disable a hook to clear the findings.
Once configuration is complete, rerun the original checks on the same payload;
diagnose any remaining finding through the check owner's normal procedure.

Prepare the local branch under the repository's Git safety rules. Before the first
push, read the repository's publication policy and run the checked helper's
read-only route preflight against the explicit repository and existing base:

```bash
python3 "<github-ops-dir>/scripts/checked_gh.py" --expected-login EXPECTED_LOGIN \
  --publication-preflight OWNER/REPO --base main
```

The JSON binds the current CLI actor, live visibility, complete paginated active
rules and the base's legacy protection to one credential. Both policy sources
must be readable; missing keys, null required fields, errors (including 403/404),
or an unclassified rule cannot establish a direct route. An explicitly null
`branchProtectionRule` is absence only inside a successfully resolved base ref.
The [active-rule endpoint](https://docs.github.com/en/rest/repos/rules#get-rules-for-a-branch)
includes applicable repository and organization rules; legacy protection is read
separately through [BranchProtectionRule](https://docs.github.com/en/graphql/reference/branches#branchprotectionrule).

To rely on the helper's route, require exit 0 and `status=ready`. Use `route=pull_request` for a feature
branch/PR or `route=direct` only under the task's existing authorization and after
all remaining repository checks. `direct` means no PR gate was found; it does not
approve the commit, verify the Git SSH actor, or waive checks/reviews. Private
visibility does not select the direct route. `blocked`/`unknown` exits 2 and
requires read-only inspection; do not infer bypass privileges from an admin actor.
Re-run after a target, actor or policy change. A PR-required base uses an authorized feature
branch/PR; do not discover that rule by attempting a direct base push. A dry-run
push does not exercise server-side protection. Unknown policy or a rejected push
requires inspection and readback before any retry, not a bypass.

**When a rules lookup is unavailable**, inspect the failing read with the
same actor, repository and base. A 403 explicitly reporting a plan restriction
on a private repository describes that endpoint. It does not establish that
Git transport or PR creation was denied. Keep the helper result `unknown`
and direct base pushes off the table. Do not change credentials, billing or
visibility to diagnose it.

If this is the only missing read, check the API actor and Git transport
identity, repository visibility and push permission, the live base SHA and
protection flag, and the resolved base ref's legacy protection. Where the
task and repository policy independently authorize an ordinary feature PR,
use the candidate checks below, publish only the new branch and verify its
tip. Keep every review, CI and guarded merge requirement. An unexplained
403/404, conflicting evidence, a denied write or a policy requiring a ready
preflight still blocks this path. Neither admin access nor `protected: false`
alone suffices.

```bash
git checkout -b feature/new-feature
# Make, review, test, and commit the authorized changes.
gh repo view OWNER/REPO --json nameWithOwner,visibility,isPrivate,stargazerCount,forkCount,url
```

Before publishing, [check the candidate merge tree](#preflight-the-candidate-merge-tree)
and complete the repository's required release evidence. Retain the exact
`head_sha` that passed preflight and recheck the intended branch tip and live base
against those preflight inputs before pushing. Repeat affected checks if either
has moved. Send the pinned SHA even when the local branch still matches.
When the user's existing Git publishing tools provide `push-and-verify.sh`,
resolve its approved absolute path and check its header for the push interface.
It is an optional separately maintained tool, not bundled in this Skill. Pass
the preflight SHA as its source and require independent remote equality:

```bash
<absolute-push-and-verify-helper> <absolute-repo> origin \
  "${head_sha:?use the preflight commit}:refs/heads/feature/new-feature"
```

If no approved helper is available, use native Git with the same pinned source
and checked readback. Brace shell variables in refspecs so Zsh cannot interpret
the colon as a variable modifier:

```bash
git -C "<absolute-repo>" push origin "${head_sha:?use the preflight commit}:refs/heads/feature/new-feature" || exit 1
remote_line=$(git -C "<absolute-repo>" ls-remote --exit-code origin refs/heads/feature/new-feature) || exit 1
read -r remote_sha remote_ref <<< "$remote_line"
test "$remote_sha" = "$head_sha" &&
  test "$remote_ref" = refs/heads/feature/new-feature || exit 1
```

Require the helper's positive `MATCH`/all-refs-verified result, or the native
sequence's successful exact comparison, before creating the PR. A failed query,
empty output or push receipt alone leaves publication unverified.
If the branch needs upstream tracking, configure it after verified publication
with `git -C "<absolute-repo>" branch --set-upstream-to=origin/feature/new-feature feature/new-feature`.

```bash
# Create a PR against an explicit repository, base, and head
gh pr create -R OWNER/REPO \
  --title "Describe the user-visible change" \
  --body-file pr-description.md \
  --base main \
  --head feature/new-feature

# Create a draft when the change is not ready for review
gh pr create -R OWNER/REPO \
  --title "Describe the work in progress" \
  --body-file pr-description.md \
  --base main \
  --head feature/new-feature \
  --draft
```

### Preflight the candidate merge tree

Before the first branch push or PR creation, pin the live target base as
`base_sha` and resolve the intended branch to `head_sha` using
`git rev-parse --verify 'feature/new-feature^{commit}'`. Use full commit IDs
through preflight and publication. Read the repository's applicable push and PR
workflows at the policy refs they use. Match their event, paths, checkout,
comparison range and configuration. Run locally applicable checks on the input
each job would consume. A check on the current working tree or branch tip alone
can miss new findings in a synthetic PR merge.

For a workflow that checks `git diff --check HEAD^ HEAD` on a synthetic PR
merge, the local check for an ordinary clean two-parent merge is:

```bash
merge_tree=$(git merge-tree --write-tree "$base_sha" "$head_sha") || exit 1
git diff --check "$base_sha" "$merge_tree"
```

Resolve any conflict before relying on a candidate tree. If a job needs the
merged files or commit ancestry, use an isolated checkout with the equivalent
tree and parents. Hosted-only checks still run on the published PR. Recheck
affected inputs when head, base, workflow or merge method changes.

If a byte-exact source artifact fails a check intended for authored content, read
the repository's retention rules. When archival in immutable Git history is
already authorized for those bytes and that audience, link the full commit and
path and record the file's SHA-256 in the authored content. Verify the blob at
that ref against the original. When reachability depends on branch ancestry,
select a permitted merge method that retains the archive commit as an ancestor.
If repository policy requires a tracked original or the permitted methods cannot
retain it, use the repository's approved archive and publish only after verifying
retrieval there. Follow the normal hosted checks and merge gates.

After merging, read back the live base. Verify the archival commit's ancestry
when required, and independently retrieve the original and verify its SHA-256
after retiring the branch. A link or an object found only in the publishing
checkout doesn't establish availability for readers.

### PR Title Convention

PR title formats are repository policy, not a GitHub-wide convention. Before creating a PR,
inspect `CONTRIBUTING.md`, the PR template, title-check workflow, or accepted recent PRs. Do not
invent a ticket prefix or a bypass marker. After creation, read back the new PR's repository,
base/head SHAs, title, body, and URL.

### Public publication text

Before publishing to a public repository, the acting agent freezes the candidate SHA,
owned source paths, PR title/body, changed changelog entries and new commit messages.
Include all these surfaces in the repository's existing publication checks and review.
Use the owning sanitization workflow for content decisions; this reference binds the
inputs and hosted result. A clean source-file scan leaves PR text and commit messages
unchecked unless they were also supplied. Do not add a separate reviewer for metadata.

Include each candidate commit's author and committer name/email in that same private
publication evidence. Inspect the committed Git object before pushing; a private or
empty profile email does not hide the email stored in a Git commit. Compare these fields
with the approved Git identity, and separately with a known prior public commit when
distinguishing new exposure from existing public metadata. Keep a missing baseline or
unread field unknown. Preserve configured identities and history unless changing them
is explicitly authorized; an audit finding alone does not authorize either change.
Private repositories also require the first-push email-protection preflight in
[repository operations](repository_operations.md#apply-email-protection-preflight-to-private-repositories-too);
repository visibility does not relax it.

Create or edit the PR from the reviewed text, then use a fresh read to compare its exact
title/body and head SHA with that reviewed input:

```bash
gh pr view NUMBER -R OWNER/REPO \
  --json number,title,body,headRefOid,baseRefOid,url
```

Read each newly pushed commit's message through the commit API and compare it with the
reviewed input. After landing, read the PR's merge commit and its hosted message:

```bash
gh pr view NUMBER -R OWNER/REPO --json state,mergeCommit,url
gh api repos/OWNER/REPO/commits/MERGE_SHA \
  --jq '{sha,message:.commit.message,author:{name:.commit.author.name,email:.commit.author.email},committer:{name:.commit.committer.name,email:.commit.committer.email}}' \
  > '<private-commit-evidence.json>'
```

Apply this projection to every original pushed candidate SHA as well as the actual
merge SHA. Read the captured fields privately, verify both roles, and compare them
with the frozen identity evidence; squash/rebase or a hosted merge can change metadata.
Report the inspected scope and whether a field is newly exposed without repeating
private identity values in a public PR, changelog or audit summary.

Set `MERGE_SHA` from that fresh PR read. Compare the published message with the intended
landing text, and read the frozen source paths and changelog from that exact fetched
commit. Squash/rebase can change both commit identity and message. Missing reads or
mismatches leave publication unverified. These checks are executed by the acting agent;
the source scanner alone does not enforce coverage of hosted text.

A correction to current files or PR text does not remove earlier Git objects or PR body
revisions. For a body revision, follow [PR body edit-history cleanup](#pr-body-edit-history-cleanup).
Use `github-sensitive-data-cleanup` for the finding's wider exposure scope and any separately
authorized Git rewrite; deleting a PR revision does not authorize rewriting Git refs.

---

## Viewing Pull Requests

### Listing PRs

```bash
# List all PRs
gh pr list

# List PRs with custom filters
gh pr list --state open --limit 50
gh pr list --author username
gh pr list --label bug

# List PRs as JSON for parsing
gh pr list --json number,title,state,author
```

### Viewing Specific PRs

```bash
# View specific PR details
gh pr view 123

# View PR in browser
gh pr view 123 --web

# View PR diff
gh pr diff 123

# View PR checks/status
gh pr checks 123

# View PR with comments
gh pr view 123 --comments

# Get PR info as JSON for parsing
gh pr view 123 --json number,title,state,author,reviews
```

---

## Managing Pull Requests

### Editing PRs

```bash
# Edit PR title/body
gh pr edit 123 -R OWNER/REPO --title "New title" --body "New description"

# Add reviewers
gh pr edit 123 -R OWNER/REPO --add-reviewer username1,username2

# Add labels
gh pr edit 123 -R OWNER/REPO --add-label "bug,priority-high"

# Remove labels
gh pr edit 123 -R OWNER/REPO --remove-label "wip"
```

### PR body edit-history cleanup

Use this when a named PR's current body has been corrected but an earlier body revision
still exposes sensitive content. The acting agent owns the object selection and readback;
source scans and the checked `gh` wrapper do not perform or enforce this UI deletion.

1. **Freeze the exact revisions and retained content.** Bind host, repository and PR number.
   Read the current title/body and body edit history, including revision IDs, deletion status
   and content. Select by ID plus content, never by list position or timestamp alone. Save
   the original evidence privately outside the distributed repository; preserve the current
   title/body and every non-target revision for comparison. Correct remaining sensitive
   current text through the authorized ordinary-edit workflow before freezing that baseline.

   This read-only Bash example queries one PR. Replace `OWNER`, `REPO`, the number and the
   private output path with the bound task values:

   ```bash
   gh api --hostname github.com graphql -f owner=OWNER -f repo=REPO -F number=123 \
     -f query='query($owner: String!, $repo: String!, $number: Int!, $cursor: String) {
       repository(owner: $owner, name: $repo) {
         pullRequest(number: $number) {
           id title body
           userContentEdits(first: 100, after: $cursor) {
             pageInfo { hasNextPage endCursor }
             nodes { id deletedAt diff }
           }
         }
       }
     }' > '<private-evidence-file>'
   ```

   If `hasNextPage` is true, repeat with `-f cursor='<endCursor>'` and a distinct evidence
   file until the named history is complete. A failed query, missing PR or unsupported field
   leaves API coverage unknown; inspect the actual history UI instead of inferring no history.

2. **Prepare the irreversible-action preview before confirmation.** Show the exact revision
   IDs, what their content exposes, what stays, and the recovery limit. A private text backup
   preserves the words and metadata, but cannot restore the deleted GitHub revision. Obtain
   authorization for that exact set and consequence; reuse an existing matching approval.
   Do not infer approval to delete the PR, other revisions, branches or Git history.

3. **Recheck and delete once through the supported interface.** Verify the actual browser
   account under the operating contract; CLI identity does not bind a browser. Reread each
   target's ID/content/status immediately before acting. If already deleted, skip it; if the
   content, target or retained baseline changed, reconcile before deleting. Follow GitHub's
   documented UI: **edited → selected revision → Options → Delete revision from history → OK**.
   Match the selected revision to the saved ID, using the UI's revision link/form target when
   available. If it cannot be mapped reliably, stop rather than choosing by order. Do not
   construct a deletion API from read-only fields; use an API only after verifying its current
   supported request contract. After a timeout, read the target before any retry.

4. **Verify removal and preservation independently.** Fetch fresh history and the current
   title/body, then compare with the private baseline. Require positive evidence that each
   approved revision's content is unavailable and all non-target revisions are unchanged.
   A deleted node can return nonempty `diff: "deleted"` with a populated `deletedAt`; do not
   require an empty diff or accept a missing/error response as proof. Check the refreshed UI's
   deleted marker when API evidence is unavailable or ambiguous. Changed retained content or
   incomplete history leaves the result partial, not complete. Report this revision-content
   result separately from old Git objects, caches and forks. When auditing whether associated
   GitHub Actions runs on the PR's old head or merge commits also exposed sensitive text,
   inspect their artifacts (`repos/OWNER/REPO/actions/runs/<id>/artifacts`) and read-only logs
   (`gh run view <id> --log`) before proposing irreversible run deletion; zero matches across
   the full logs and zero artifacts close the CI surface without deleting historical audit trails.

GitHub retains who edited and when after revision-content deletion. See the
[official edit-history procedure](https://docs.github.com/en/communities/moderating-comments-and-conversations/tracking-changes-in-a-comment)
for permissions and the current interface. This workflow covers PR body revisions; do not
assume the same query or object identifiers cover issue, review or commit comments.

### Coordinate publication before expensive checks

Use this when concurrent sessions target the same base, especially when they share
a registry or changelog. The publishing agent owns the sequence; communication
does not lock the repository or freeze another writer.

1. Fetch the current base and read its full SHA before freezing the candidate or
   starting expensive checks. Compare the owned path set and known open changes.
   Integrate an already-known base update first, preserving additive registry and
   changelog changes; an isolated worktree prevents shared-HEAD changes, not base drift.
2. With active peer publishers, request a bounded publication window through the
   available coordination channel: identify the repository, intended base, shared
   paths and completion condition. Proceed within an agreed window when possible.
   Silence grants no exclusive ownership; without agreement, keep work isolated,
   reread the base and account for another integration/check cycle. Never stop a
   peer's process or discard their work to obtain the window.
3. Run the repository's required checks against the final candidate. A rebase or
   conflict resolution changes their input. Reuse evidence only under the
   [CI input-matching procedure](ci-demand-and-notifications.md#3-remove-unnecessary-demand-before-moving-execution),
   which distinguishes the actual tested checkout tree from a PR head SHA.
   Coordination alone cannot establish test equivalence or reduce required checks.
4. Immediately before landing, follow [fresh-base verification](#fresh-base-verification)
   and reread the hosted head, mergeability and check results. Use the exact head
   match in the merge command below. If the base moved, reconcile under the
   repository's update/check policy before claiming readiness.
   Read back the landed commit and owned paths, then release the agreed window.

When both branches add entries to the same changelog or project log, use the fetched base's entries and keep the candidate's distinct additions. Inspect the three-way diff for unrelated deletions or rewrites. Compare the final reviewed files and validation inputs against the previously reviewed candidate and follow the repository's exact-release binding rules. When the affected inputs are unchanged, reuse their evidence and review the integration delta. Apply the repository's normal checks for any changed inputs.

After landing, sync the shared checkout through its supported workflow. If it stops on an uncommitted log entry, preserve that entry and reconcile it against the landed log before resuming the supported sync. Verify that the working copy retains the uncommitted entry and the tracking branch contains the PR. Keep the uncommitted entry outside the PR.

Check repository capability before choosing automatic merge:

```bash
gh api -X GET repos/OWNER/REPO --jq '{allow_auto_merge,default_branch}'
```

An absent or failed response leaves capability unknown. If automatic merge is
disabled, use the authorized normal merge path after checks and exact-head
verification; do not change repository settings or repeatedly retry `--auto`.
The acting agent and repository protection enforce this sequence's executable
checks. A peer window remains a coordination agreement, not a mechanical mutex.

### Fresh-base verification

The publishing agent performs this read before merging or diagnosing a conflict.
A PR's `baseRefOid` / `base.sha` and a cached `origin/<base>` do not independently
prove the base branch's current tip. Read the exact branch from the named remote,
fetch it, and require the fetched commit to match that observation. With `REPO`,
`REMOTE` and `BASE` bound to the authorized repository, remote and PR base branch:

```bash
base_ref="refs/heads/${BASE}"
remote_base=$(git -C "$REPO" ls-remote --exit-code "$REMOTE" "$base_ref") || exit 1
read -r base_sha observed_ref <<< "$remote_base"
test "$observed_ref" = "$base_ref" || exit 1
git -C "$REPO" fetch --no-tags "$REMOTE" \
  "+${base_ref}:refs/remotes/${REMOTE}/${BASE}" || exit 1
fetched_base=$(git -C "$REPO" rev-parse --verify \
  "refs/remotes/${REMOTE}/${BASE}^{commit}") || exit 1
test "$fetched_base" = "$base_sha" || {
  printf 'Base moved during verification; reconcile before merging.\n' >&2
  exit 1
}
printf 'Verified base %s at %s\n' "$base_ref" "$base_sha"
```

Compare this commit with the base used for integration/checks and the PR-reported
base. A changed tip requires reconciliation and the repository's check policy;
a failed or empty read leaves freshness unknown. Do not call either case a
mergeability-cache problem or retry a merge through another API.

Only after freshness is established, compare the exact candidate with this base
using `git merge-tree --write-tree <candidate> <verified-base>`. A conflict is a
real integration issue. When local and hosted results disagree, follow
[the merge-semantics diagnostic](https://github.com/daymade/claude-code-skills/blob/main/github-review-pr/SKILL.md#when-local-and-hosted-merge-results-disagree)
before attributing the discrepancy to a cache; local attributes and drivers can
change merge semantics. Preserve required checks and wait for confirmed mergeability.
Except for the single bounded recomputation permitted by
[Independently green candidate with stale hosted mergeability](#independently-green-candidate-with-stale-hosted-mergeability),
do not close/reopen the PR or push an empty commit merely to refresh that state.
A later base/head change invalidates this observation; repeat the preflight against
the new objects. These are executor checks, not a server-side lock on the base branch.

### Independently green candidate with stale hosted mergeability

A narrow exception exists when all of the following are independently true: the
remote base was refreshed twice and stayed fixed; the exact PR head did not
change; `git merge-tree --write-tree <head> <verified-base>` exits `0` with a
tree; every required check is bound to that exact head and passed; and the
landing preflight still reports `DIRTY`/`CONFLICTING` from the hosted API. In
that case, record the pre-reopen API state and perform at most one close/reopen
solely to force GitHub to recompute mergeability. Re-read the exact head, base,
checks and mergeability afterward. If it remains dirty, stop and use the
merge-semantics diagnostic; do not bounce the API, push an empty commit, or
treat the local tree as permission to bypass a real conflict. This exception
does not relax exact-head, required-check, review or branch-protection gates.

### Landing preflight

Use the checked helper when one machine-readable observation of landing
readiness is needed. This is a read-only preflight, not a merge, rebase, branch
update, CI rerun or authorization:

```bash
python3 "<github-ops-dir>/scripts/checked_gh.py" \
  --expected-login EXPECTED_LOGIN --host HOST \
  --landing-preflight OWNER/REPO#NUMBER \
  --head FULL_REVIEWED_SHA --base main --local-repo REPO \
  --remote origin --proxy-source auto --deadline-seconds 240
```

`--base` and `--head` are required in this mode; `--remote` defaults to `origin`,
`--proxy-source` to `auto`, and the deadline to 240 seconds (hard maximum). The
mode is mutually exclusive with `--publication-preflight`,
`--ack-merge-bypass`, and a trailing `gh` command. It performs, in order:
`ls-remote` → fetch the explicit base into `refs/remotes/<remote>/<base>` →
`rev-parse` → a second `ls-remote`; a PR read bound to the exact repository,
number, URL, open/non-draft state, base and head; `git merge-tree --write-tree`
without touching HEAD or the worktree; commit-scoped check-runs and statuses for
the exact reviewed head; and a final PR mergeability read. Check rows are bound
by their own `head_sha` or commit-status URL, so an A→B→A PR-head window cannot transfer B's
check evidence to A; any mismatched row is `unknown/checks_head_mismatch`.
The receipt records `checks_provenance=commit_scoped`. `skipping` is never a
pass.

Classify a `blocked/checks_skipping` receipt before choosing recovery:

1. Run the [publication preflight](#basic-pr-creation) to read the effective
   rulesets and legacy branch protection for the exact base. Separately,
   `gh pr checks --required` reporting "no required checks reported" means no
   declared required checks; it is an empty result, not a pass or a failure.
2. Inspect the skipped rows bound to the exact head and each workflow's event
   and path selectors. Distinguish a suite legitimately skipped as unaffected
   from a required check that matched this change but did not run to success.
3. Continue through the ordinary merge gates only when no effective required
   check was skipped, every applicable required check passed, and the exact
   head/base and other merge preconditions remain valid. Otherwise keep landing
   blocked and resolve the actual required check through its owner.

Do not relax the helper's conservative `skipping` classification, use `--admin`,
or rerun unrelated suites merely to manufacture a green result. The evidence
above may establish that skipped rows were not required; it never establishes
that a genuinely required skipped check passed.

GitHub groups each page of check runs under `check_runs` and returns each page
of commit statuses as an array. Inconsistent check-run counts or repeated
check-run IDs report `unknown/checks_incomplete`. For commit statuses, the
receipt counts all retrieved rows in `sources` and classifies the newest row
for each case-insensitive context.

If both sources return zero rows, the receipt
reports `unknown/checks_missing`. Run the [publication preflight](#basic-pr-creation)
to read active rules and legacy branch protection before deciding whether
required checks are absent or still expected.

Git child processes set `GIT_NO_REPLACE_OBJECTS=1`, so repository `refs/replace/*`
cannot silently change the local merge-tree object graph. Local Git version,
attributes/drivers, partial or shallow state can still differ from GitHub's
merge semantics. When local and hosted results disagree, follow the
[merge-semantics diagnostic](https://github.com/daymade/claude-code-skills/blob/main/github-review-pr/SKILL.md#when-local-and-hosted-merge-results-disagree);
Except for the single bounded recomputation permitted by
[Independently green candidate with stale hosted mergeability](#independently-green-candidate-with-stale-hosted-mergeability),
do not close/reopen the PR or push a refresh commit merely to force agreement.

stdout is exactly one schema-version-2 JSON receipt. Exit `0` means `ready`, `2`
means `unknown` (including input, proxy and transport), `3` means `blocked`, and
`4` means `pending`; argparse errors in this mode also emit an `unknown` receipt.
Ordinary reads retry at most three times (20s timeout, 2s/5s backoff); check
reads use 30s timeout and 30s/60s backoff. HTTP 403/429, malformed JSON and a
merge-tree conflict are not retried. The deadline stops new calls while keeping
already observed evidence.

`--proxy-source auto|environment` uses only an explicitly present
`HTTPS_PROXY` or `ALL_PROXY` (case-insensitive) and records
`transport.source=environment` without an endpoint. With neither variable it
returns `unknown/proxy_missing`; it never assumes direct access.
`--proxy-source none` explicitly selects direct access and removes every proxy
variable from child environments. Tokens, proxy URLs, raw HTTP bodies and raw
child stderr are not printed.

A `ready` receipt freezes nothing and grants no merge authority. Re-read the
live PR and continue through the guarded
[merge entry](#merging-prs) with the same full `--match-head-commit`; any base,
head, check or mergeability change invalidates the receipt.

### Merging PRs

For a batch that changes the same files, follow
[Integrating approved PRs with overlapping changes](#integrating-approved-prs-with-overlapping-changes).

For missing checks or a fork run awaiting approval, first follow
[the run-state diagnosis](workflow_operations.md#resolve-missing-checks-and-fork-approval).
When a required or path-matched check fails with zero steps or zero jobs due to a
spending-limit/budget block or repo-wide `startup_failure` and an authorized bypass or
policy-permitted merge applies, complete
[pre-merge local CI equivalence](workflow_operations.md#pre-merge-local-ci-equivalence-for-zero-step-budget-blocks)
for every path-matched workflow at the exact head **before** merging rather than backfilling
afterward.
For a disclosed service-initialization failure followed by an explicit instruction
to merge, follow the [task-level exception case](ci-demand-and-notifications.md#explicit-merge-after-a-service-initialization-failure).
Before a squash merge, follow the existing
[reviewed-head and commit-message procedure](https://github.com/daymade/claude-code-skills/blob/main/github-review-pr/references/remediation_and_landing.md#merge-with-the-reviewed-head-guard).

For public squash merges, check hosted authorship before choosing the write interface.
The topic commit can use a private alias while the new squash commit uses a different
[web commit address](https://docs.github.com/en/account-and-profile/how-tos/email-preferences/setting-your-commit-email-address).
For your own single-author PR, if the account's confirmed noreply address is required,
use a supported author selection such as [`--author-email`](https://cli.github.com/manual/gh_pr_merge)
on the guarded direct merge below. Keep the reviewed head binding. Never substitute
your identity for another contributor. If the method cannot honor the requirement,
stop before merging. Do not retry with a default address or change account settings.

Read back the author, committer and any attribution trailers on the **landed commit**.
Report unexpected exposure privately without echoing the address. Matching file trees
do not establish matching authorship. A metadata correction that rewrites published
history needs separate authorization.

Before merging, observe the checks required by the task/repository at the exact
candidate. Use `gh pr checks NUMBER -R OWNER/REPO --required --watch --interval 15`
and inspect its exit status. See [real-time monitoring](workflow_operations.md#real-time-monitoring)
to watch all checks. Perform [fresh-base verification](#fresh-base-verification)
and reread the exact PR head and mergeability. Read the repository's current merge-method
policy before choosing `--merge`, `--squash`, or `--rebase`; a locally clean
three-way merge does not imply that GitHub permits merge commits. Repository-level
`mergeCommitAllowed`, `squashMergeAllowed` and `rebaseMergeAllowed` values are not
sufficient: the target branch's `pull_request.parameters.allowed_merge_methods` can
impose a narrower list. Read the repository settings, active rulesets and the effective
target-branch rule through the [branch protection owner](branch_protection.md),
and select a method permitted by their intersection. If the chosen strategy is
rejected, diagnose the repository policy and reviewed-head contract
instead of switching API or forcing a different strategy. `--auto` follows the
requirements actually configured on GitHub. If none
block the merge, it can merge immediately while other CI is still queued. It is
not a replacement for this check or a way to satisfy a stricter task contract.

```bash
# Merge PR (various strategies)
gh pr merge 123 -R OWNER/REPO --merge --match-head-commit "$HEAD_SHA"
gh pr merge 123 -R OWNER/REPO --squash --match-head-commit "$HEAD_SHA"
gh pr merge 123 -R OWNER/REPO --rebase --match-head-commit "$HEAD_SHA"

# Request server auto-merge only under its verified configured requirements
gh pr merge 123 -R OWNER/REPO --auto --squash --match-head-commit "$HEAD_SHA"
```

Capture `HEAD_SHA` from a fresh `gh pr view` immediately before merging. Afterward, read the PR
state again and verify the accepted behavior on the fetched base; a changed squash/rebase commit
identity is not evidence of loss. When merging locally from the PR head branch in a linked
worktree (without `-R`, which disables local cleanup in `gh`) while another worktree already
checks out the base branch, omit `--delete-branch` (or pass `--delete-branch=false` in
interactive use so `gh` does not prompt for deletion): GitHub can merge the PR while `gh` still
exits non-zero trying to check out the base branch locally (`fatal: '<base>' is already used by
worktree at ...`), aborting chained verification commands. Defer cleanup with
`--delete-branch=false` (or by omitting `--delete-branch` non-interactively) whenever cleanup
should run separately: verify the merged state first, confirm whether `refs/heads/<branch>`
still exists on the verified head remote (repositories with auto-delete enabled usually remove
it automatically unless branch rules or fork permissions prevent deletion), delete any remaining
remote branch via the
[exact-tip leased deletion procedure](#4-retire-remote-branches-only-against-an-exact-saved-tip),
and retire the linked worktree and local branch separately.

Execute these mutations through `scripts/checked_gh.py` as directed by the Skill
entry. The helper binds one explicit PR/repository and complete reviewed head,
checks fresh effective approval and merge state, and then invokes `gh pr merge`.
It rejects raw REST `PUT .../pulls/NUMBER/merge` and GraphQL `mergePullRequest`
writes; normal API reads and unrelated mutations remain supported. A rejected
merge is not permission to change API, retarget the PR or create a refresh commit.

When the base branch enforces `strict: true` required status checks and `mergeStateStatus` is
`BEHIND`, GitHub can reject even an authorized `--admin` merge with a missing required-check
error. Instead of pushing a manual refresh commit or disturbing a shared local worktree, update
the PR branch server-side (via `checked_gh.py` for the mutation), wait for required checks on
the new head, and re-read `HEAD_SHA` before merging:

```bash
gh pr update-branch NUMBER -R OWNER/REPO
gh pr checks NUMBER -R OWNER/REPO --required --watch --interval 15
HEAD_SHA=$(gh pr view NUMBER -R OWNER/REPO --json headRefOid --jq .headRefOid)
```

For `Base branch was modified. Review and try the merge again.`, use this same workflow as the
error index: read back the PR and live base, update the branch server-side, then merge only the
new precise head after its required checks. Do not retry the old head or treat the error as bypass
authorization.

Use the helper's fixed rejection code and safe next step. The
[checked-invocation implementation](../scripts/checked_gh.py) owns the reason
catalogue, refusal conditions and output redaction; do not maintain a second
code-to-message table here. Resolve the reported cause through read-only
inspection before a new invocation. Read the original check results before
attributing a blocked merge to CI. A diagnostic does not authorize retry, bypass,
a different actor or a different channel.

Treat an individual `APPROVED` review as evidence, not proof that GitHub counted
all required approvals. Diagnose effective `reviewDecision`, dismissal events and
the live base before repairing a branch. Keep an unexplained rejection unknown.

For a separately authorized bypass, first verify the grant applies to this PR,
actor, remaining requirements and exact head; a grant for the operator's own PR
does not cover a collaborator's PR. Verify required CI and other non-bypassed
gates independently. Use `--admin` only with the helper's explicit target-bound
acknowledgement, placed before `--`:

```bash
python3 "<github-ops-dir>/scripts/checked_gh.py" --expected-login EXPECTED_LOGIN \
  --ack-merge-bypass "OWNER/REPO#NUMBER@FULL_REVIEWED_SHA" -- \
  pr merge NUMBER -R OWNER/REPO --squash --admin \
  --match-head-commit FULL_REVIEWED_SHA
```

The acknowledgement records intent; it grants no permission or independent-review
attestation. The helper still checks target/head, open/non-draft state, known
mergeability and reported required CI. A failed, pending, malformed or unavailable
required-check response stops bypass. An empty result or explicit no-checks
message additionally requires positive absence in both active rulesets and legacy
branch protection; a missing response or a legacy API 404 proves neither. Reconcile
the check evidence or obtain the ordinary effective approval rather than changing
API. Auto-merge and cancellation remain explicit `gh`
operations; do not combine auto-merge with bypass or infer scheduling authority
from an ordinary merge request. Keep an authorized `--admin` merge as a single,
isolated command rather than chaining it with local cleanup (`git branch -D`,
`git worktree remove`, or multi-step scripts), because compound scripts carrying
`--admin` can trip host pre-tool safety gates. Note also that under a
`REVIEW_REQUIRED` ruleset where the actor is a bypass actor, GitHub computes
`mergeStateStatus` asynchronously right after a push (`UNKNOWN` → `BLOCKED`);
an ordinary merge that slips through while `UNKNOWN` does not mean the ruleset
changed, and once `BLOCKED` is computed `gh pr merge` requires `--admin`.

When reporting protection compliance after a merge, inspect the rule suite for
the exact landed SHA, in addition to checking merged state and landed content:

```bash
gh api -X GET 'repos/OWNER/REPO/rulesets/rule-suites?ref=refs%2Fheads%2Fmain&time_period=day&per_page=100'
gh api 'repos/OWNER/REPO/rulesets/rule-suites/SUITE_ID'
```

Match `after_sha` to the landing commit and read `result` plus active
`rule_evaluations`. `bypass` is not `pass`, even when the merge command succeeded
without `--admin`. Missing, delayed or inaccessible evidence leaves compliance
unverified; do not retry the mutation to obtain a cleaner receipt. If there is no
matching suite in the first page, paginate the bounded query; do not interpret an
empty page as a pass. This readback is an executor step, not an atomic server lock.

#### OAuth `workflow` scope when merging `.github/workflows/**` PRs

Merging a PR that creates or modifies files under `.github/workflows/**` with an
OAuth-backed `gh` token fails with a `422`/refusal (`refusing to allow an OAuth
App to create or update workflow ... without workflow scope`) when the active
token lacks the `workflow` scope. Check `gh auth status` scopes before merging
workflow-touching PRs. If the required scope is missing, do not silently treat a
one-off browser merge as fixing the CLI; with explicit user authorization,
refresh only the minimal needed scopes (for example `gh auth refresh -s workflow`,
adding `admin:org` only when managing organization runners or settings) and
verify the refreshed scope set via `gh auth status` before retrying the CLI
operation.

#### Recovering missing PR checks after a GitHub incident

During a GitHub Webhooks or Actions incident, a manual `workflow_dispatch` run
can show `completed/success` in the Commit Checks API while the PR's
`statusCheckRollup` is empty (zero checks), and self-hosted runner guards may
reject non-default-branch `workflow_dispatch` runs outright. A repository ruleset enforcing
`required_status_checks` can reject even `gh pr merge --admin` with
`N of N required status checks are expected` unless the actor is on the ruleset's
bypass list. See [GitHub's required-check event rules](https://docs.github.com/en/pull-requests/how-tos/merge-and-close-pull-requests/troubleshooting-required-status-checks#checks-from-some-workflow-jobs-are-not-evaluated).

Keep the ruleset in force. Inspect a recent PR in the same repository. An open
PR can serve as the probe. Use the [Actions run query](workflow_operations.md#resolve-missing-checks-and-fork-approval)
to find runs created after the disruption and gauge webhook lag from `created_at`.
Match the run's `head_sha` to the probe PR's head and its `event` to the required
workflow's configured trigger (`pull_request` or an applicable `push`).

Once that trigger is producing runs again, re-trigger `pull_request` checks on the
affected PR without force-pushing:

- **Same-SHA reopen (preferred when the branch is already current with `origin/main` or an exact-head review should stay valid):** close and reopen the PR (`gh pr close NUMBER -R OWNER/REPO` followed by `gh pr reopen NUMBER -R OWNER/REPO`) when the required workflow listens to default `pull_request` events (`opened`, `synchronize`, `reopened`). A close/reopen performed *before* the disruption clears can also be silently dropped and leave `statusCheckRollup: []`; treat an empty reopen during an active disruption as unresolved rather than a failure of same-SHA reopen, wait until a probe run confirms triggers have resumed, and then re-run same-SHA close/reopen instead of force-pushing or bypassing the ruleset. Under a webhook backlog, a delayed `opened` run may appear shortly before the `reopened` event cancels and supersedes it via `concurrency.cancel-in-progress`; wait for the latest active run on that exact SHA rather than treating the canceled earlier run as a test failure.
- **Fresh commit (when `reopened` is not in the workflow's `types` filter or base integration is needed):** push a clean new commit to the affected PR branch without force (for example, integrate the latest `origin/main` if that creates a commit and the branch allows merge commits).

Wait for the configured required checks on the affected PR's exact head, then run
the guarded [landing preflight](#landing-preflight) on that exact SHA before
merging through the normal protected path.

### PR Lifecycle Management

```bash
# Close PR without merging
gh pr close 123 -R OWNER/REPO

# Reopen closed PR
gh pr reopen 123 -R OWNER/REPO

# Checkout PR locally for testing
gh pr checkout 123
```

---

## PR Comments and Reviews

### Adding Comments

```bash
# Add comment to PR
gh pr comment 123 -R OWNER/REPO --body "Your comment here"

# Add comment from file
gh pr comment 123 -R OWNER/REPO --body-file comment.txt
```

### Reviewing PRs

```bash
# Add review comment
gh pr review 123 -R OWNER/REPO --comment --body "Review comments"

# Approve PR
gh pr review 123 -R OWNER/REPO --approve

# Approve with comment
gh pr review 123 -R OWNER/REPO --approve --body "LGTM! Great work."

# Request changes
gh pr review 123 -R OWNER/REPO --request-changes --body "Please fix X"
```

---

## Advanced PR Operations

### Converging parallel PRs and retiring remote branches

Use this workflow when several sessions or branches target the same base, a squash merge rewrites
the commit identity, or the user wants the remote to end with one maintained branch.

The acting agent runs these commands. GitHub's APIs decide hosted state and Git decides object/tree
identity; whether two implementations are business-equivalent remains an evidence-backed judgment,
not an automated gate.

#### 1. Read authority, not a stale local name

Record the current PR base/head SHAs and the hosted branch list. `gh pr view` and `gh pr list` use
GraphQL; an `EOF` or GraphQL error proves only that query path failed. Fall back to REST instead of
guessing that the PR/branch is absent:

```bash
gh api repos/{owner}/{repo}/pulls/{number} \
  --jq '{state,merged,base_sha:.base.sha,head_sha:.head.sha,merge_commit_sha}'
gh api 'repos/{owner}/{repo}/branches?per_page=100' --paginate \
  --jq '.[].name'
```

Refresh `origin/main` before any local content comparison. Keep the GitHub branch list and local
remote-tracking refs separate: the first is server authority; the second is a cache.

For stacked PRs, record both repository/ref pairs and their full SHAs. A PR
depends on another when its base names the other's head in the same repository.
Compare each head with its own frozen base using the three-dot diff. This isolates
the child's contribution from work inherited from the parent. Account for
branches without PRs separately.

If one replacement PR lands the stack, verify each contribution on the
maintained branch before closing anything. Process superseded children before
their parents, regardless of PR number. Before retiring any head, recheck open
PRs that use it as a base, including PRs outside the cleanup set. Keep the base
if a dependent remains. Stop on a changed head, unexpected retarget or unresolved
dependency and rebuild the affected comparisons. Read back each closure and
distinguish it from a merge.

#### 2. Verify what landed after squash/rebase

Squash merge creates a new commit on the base branch, so head-SHA equality is the wrong test. When
the base did not otherwise advance, candidate and merged-main tree equality proves byte-identical
landing:

```bash
git rev-parse '<candidate>^{tree}' 'origin/main^{tree}'
```

If main also received unrelated work, whole-tree inequality is expected. Compare the PR's frozen
owned path set, or ask `git-safety-net` to run its trial-merge containment check. Never infer loss
from a new squash SHA or from the branch still showing commits "ahead."

#### 3. When another PR lands first, compare outcomes before resolving conflicts

A late sibling PR can make your still-open PR `dirty` even when it already delivered the same
business behavior. Compare immutable head trees, implementation blobs, and the named acceptance
tests:

- **Equivalent or main is a strict superset:** close your PR as superseded and retire its head
  branch under the ownership, authorization and exact-tip checks below. Do not resolve conflicts
  merely so "your" PR also merges.
- **One unique behavior remains:** transplant only that bounded delta onto the fresh base, test it,
  and update/open one PR. Do not merge the stale whole branch and reintroduce old registry/docs.
- **Evidence differs:** keep both refs and ask for the real product decision; PR identity does not
  decide which behavior is correct.

Shared registry/changelog conflicts are normally additive. Preserve both authors' entries and
prove the only base-relative change left is yours; never accept all of `ours` or `theirs`.

#### 4. Retire remote branches only against an exact saved tip

Bind the PR's `head.repo.full_name`, `head.ref` and `head.sha` independently of
its base repository. A fork head belongs to that fork; a same-named branch in
the base is a different deletion target. Separate permission to close a PR,
permission to update its head, and authorization/capability to delete that ref.
`maintainer_can_modify=true` can permit scoped PR edits despite a general fork
Read role; neither that grant nor the role proves deletion capability. Do not
attempt deletion merely to probe permission.

For an owned or explicitly authorized head with verified deletion capability,
close an unmerged PR and retire its head in the same authorized operation. For
an external author's branch without established deletion authority/capability,
complete the authorized PR closure, retain the branch and report its exact
repository/ref/tip and the missing condition. Say “deletion capability unverified”
when only a general role is known; reserve “permission denied” for an actual
authoritative denial. Do not change fork permissions to complete cleanup.

The local/ref backup and dirty-WIP gates belong to `git-safety-net`. Once it has produced and
re-verified a bundle, bind `head_remote` to the named remote for the verified head
repository (use `origin` only when that identity matches). Query each remote
deletion target immediately before deleting it:

```bash
bundle_recorded_sha='RECORDED_SHA_FROM_VERIFIED_BUNDLE'
expected_sha=$(gh api repos/{head_owner}/{head_repo}/git/ref/heads/{branch/path} --jq '.object.sha') || exit 1
test "$expected_sha" = "$bundle_recorded_sha" || {
  printf 'Remote branch moved after preservation; rebuild the audit and backup.\n' >&2
  exit 1
}
git push \
  --force-with-lease="refs/heads/{branch/path}:$expected_sha" \
  "$head_remote" \
  ":refs/heads/{branch/path}" || exit 1
gh api 'repos/{head_owner}/{head_repo}/branches?per_page=100' --paginate --jq '.[].name' || exit 1
# Interpret the query status before using its output.
query_status=0
git ls-remote --exit-code "$head_remote" "refs/heads/{branch/path}" || query_status=$?
case "$query_status" in
  2) printf 'ABSENT: approved remote branch is no longer present.\n' ;;
  0) printf 'Branch still exists; retirement is incomplete.\n' >&2; exit 1 ;;
  *) printf 'UNKNOWN: remote query failed; retirement is unverified.\n' >&2; exit 1 ;;
esac
git remote prune "$head_remote"
```

Set `bundle_recorded_sha` from the verified preservation receipt. The explicit expected-SHA lease
closes the race between the last GET and the deletion push: if a parallel writer moves the branch,
Git rejects the deletion. Never use an unspecified `--force-with-lease` or unconditional
`--delete` for this path. After deletion, require an independent successful absence query before pruning local
remote-tracking refs. Empty output without a checked query status cannot establish absence.
Verify the local refs separately; hosted absence does not prove local convergence.

When the user's existing Git publishing tools provide `push-and-verify.sh`, resolve
that approved helper and verify its help/header supports explicit leases. The
leased deletion form keeps the same exact-tip precheck and independently requires
`ABSENT` after the push:

```bash
<absolute-push-and-verify-helper> <repo> "$head_remote" \
  "--force-with-lease=refs/heads/{branch/path}:$expected_sha" \
  --delete "{branch/path}"
```

Supply one complete 40-hex expected SHA per branch; a remote-only SHA is valid.
An absent branch is complete only after an authoritative `ABSENT` readback;
failed or unknown probes remain failures. If this helper is unavailable or its
interface lacks leases, use the native Git sequence above. Plain legacy
`--delete` is not the exact-tip retirement form.

#### 5. Read back merge-adjacent cleanup and strict protection

- **A merged PR can still leave its head branch behind.** When a local branch is checked out
  in a linked worktree, `gh pr merge --delete-branch` can report a local deletion failure after
  the merge succeeded; the hosted branch can also remain (for example when the
  GraphQL merge succeeds but the follow-up REST branch deletion hits an `HTTP 403`
  rate limit). Read the PR state and remote ref independently before retrying
  anything (using Git `fetch` / `ls-remote` when REST is rate-limited). Retire a
  surviving hosted branch through the
  [exact-tip workflow above](#4-retire-remote-branches-only-against-an-exact-saved-tip),
  preserving its current tip first. A failed query remains unknown; local worktree retirement
  stays with `git-safety-net`.

- **When `gh api rate_limit` already shows REST `core` exhausted while `graphql` quota remains**,
  read check-runs/annotations via `gh api graphql` and omit `--delete-branch` upfront on
  `gh pr merge` before retiring the ref over SSH Git (see
  [Separate REST vs GraphQL Quotas](api_reference.md#separate-rest-vs-graphql-quotas)).

- **On a fast-moving public base, repeated `update-branch` can cost more than it preserves.**
  If a publication/PII guard compares the candidate tree with the old hosted PR head,
  integrating newer `main` can make already-public base content look newly introduced
  and block the push. After the reviewed change is unchanged, prefer closing the stale
  PR and opening one single commit on a stable fetched `main`; a new remote ref is then
  compared with the verified default branch. Keep the old head until the replacement
  PR exists, and do not add per-finding PII exceptions for content inherited from `main`.

- **A strict require-up-to-date ruleset can leave the next PR behind after another lands.**
  Read the current base and head, then integrate the new base under the repository's history
  policy. Use a history-preserving merge when permitted. Rebase only when the repository
  requires it and the exact history rewrite is already authorized; preserve the old head
  first and push with an explicit `--force-with-lease=refs/heads/<branch>:<saved-full-sha>`.
  A moved remote head requires a fresh preservation audit, not an implicit lease or a force
  retry. Wait for checks on the updated candidate and reverify the exact hosted head/base
  before merging. Follow the publication coordination and CI input-matching procedure above
  when deciding whether earlier evidence is reusable. `MERGEABLE` alone does not satisfy
  required up-to-date checks. Do not use `--admin` or another protection bypass without
  separate authorization.

#### 6. Terminal state

Report the GitHub outcome only when the PR is merged/closed as intended, required checks passed,
the hosted branch set matches the user's target, and the fetched base contains the accepted
behavior. Local one-main state and WIP byte preservation are separate `git-safety-net` postconditions.

### Checking PR Status

```bash
# Check CI/CD status
gh pr checks 123

# Watch PR checks until they finish (still inspect buckets on exit 0; see below and best_practices.md)
gh pr checks 123 --watch --fail-fast

# Get checks as JSON
gh pr checks 123 --json name,state,bucket,workflow
```

Even when `gh pr checks --watch` exits `0`, confirm the actual check buckets with `gh pr checks NUMBER -R OWNER/REPO --json name,state,bucket,workflow` before treating the PR as green: `gh` counts `cancel` separately from `fail`, so a watch with canceled checks and no failed or pending checks can still exit `0`.

Do not treat every non-zero exit from `gh pr checks --watch` as a CI failure. Separate three cases first:

- **Not registered yet (`no checks reported` right after `git push`):** GitHub can take several seconds to create workflow runs for a new head. Wait briefly, confirm the expected `headSha`, and re-check or re-attach `--watch`.
- **Transient watch/API interruption (e.g., `HTTP 499`, `502`/`503`, or connection reset):** The watch client disconnected while checks may still be running. Read current buckets with `gh pr checks NUMBER -R OWNER/REPO --json name,state,bucket,workflow` and re-attach `--watch`, or use the exact-head PR check polling loop in [real-time monitoring](workflow_operations.md#real-time-monitoring) (which covers all PR check contexts and returns an explicit non-zero unresolved result on timeout).
- **Actual check failure or cancellation (`bucket` is `fail` or `cancel`):** Distinguish failed checks (`fail`) from canceled checks (`cancel`) and inspect the corresponding run or job logs before retrying or merging.

### PR Metadata Operations

```bash
# Add assignees
gh pr edit 123 -R OWNER/REPO --add-assignee username

# Add to project
gh pr edit 123 -R OWNER/REPO --add-project "Project Name"

# Set milestone
gh pr edit 123 -R OWNER/REPO --milestone "v2.0"

# Mark as draft
gh pr ready 123 -R OWNER/REPO --undo

# Mark as ready for review
gh pr ready 123 -R OWNER/REPO
```

---

## Output Formatting

### JSON Output for Scripting

```bash
# Get PR data as JSON
gh pr view 123 --json number,title,state,author,reviews,comments

# List PRs with specific fields
gh pr list --json number,title,author,updatedAt

# Process with jq
gh pr list --json number,title | jq '.[] | select(.title | contains("bug"))'
```

### Template Output

```bash
# Custom format with Go templates
gh pr list --template '{{range .}}#{{.number}}: {{.title}} (@{{.author.login}}){{"\n"}}{{end}}'
```

---

## Bulk Operations

### Operating on Multiple PRs

Freeze and preview the exact objects before any bulk write. Do not pipe a changing live query
directly into `xargs`.

```bash
# Freeze and display candidates
targets=$(gh pr list -R OWNER/REPO --label "wip" \
  --json number,title,headRefOid,url)
printf '%s\n' "$targets" | jq .

# After the exact set and consequence are authorized, close one at a time and read back
printf '%s\n' "$targets" | jq -r '.[].number' | while read -r pr; do
  gh pr close "$pr" -R OWNER/REPO
  gh pr view "$pr" -R OWNER/REPO --json number,state,url
done

# Bulk metadata updates use the same frozen-set pattern
printf '%s\n' "$targets" | jq -r '.[].number' | while read -r pr; do
  gh pr edit "$pr" -R OWNER/REPO --add-label "needs-review"
  gh pr view "$pr" -R OWNER/REPO --json number,labels,url
done
```

Do not bulk-approve by author or label alone. Review each frozen head SHA and its checks; approval
is an externally visible attestation about that exact revision.

### Integrating approved PRs with overlapping changes

Serialize landing when several PRs change a shared ledger, index, or generated
file. After each landing, refresh the live base and re-evaluate the remaining
projections. If shared conflicts call for one integration PR, use it only when
the repository permits merge commits and the authorized scope covers the batch.

1. Freeze the live base and the exact head of each original PR. Evaluate each
   separately under the repository's review and check rules. Apply the
   [original decision and hold checks](https://github.com/daymade/claude-code-skills/blob/main/github-review-pr/references/remediation_and_landing.md#revalidate-before-every-write)
   before selecting inputs. Record the included and held heads.
2. Build the integration branch from the verified base. Preserve the original
   head commits as ancestors when the original PRs need a merged record. Resolve
   shared files under their owning format or instructions. For an append-only
   ledger, use its stable keys to keep existing records and add distinct entries.
   Resolve changes to the same record from the owning evidence. Check that the
   candidate contains all included heads and introduces none of the held heads,
   including ancestry brought in by another input.
3. Run the normal publication, review, and hosted checks for the exact integration
   candidate. Before landing, re-read the base, each included head, and the latest
   decisions. Recheck the affected projections and checks if an input changed.
   Land with the normal reviewed-head merge procedure using a merge commit to
   retain the original ancestors. Read back the landed tree, each original PR
   state, and each included head's ancestry from the live base branch. GitHub can
   mark an original PR merged through
   [indirect merge](https://docs.github.com/en/pull-requests/reference/pull-request-merges#indirect-merges)
   even if that PR's branch protection requirements were unmet. Enforce those
   requirements before including the head.

---

## Best Practices

### Creating Effective PRs

1. **Use descriptive titles** - Include ticket reference and clear description
2. **Write meaningful descriptions** - Explain what, why, and how
3. **Keep PRs focused** - One feature/fix per PR
4. **Request specific reviewers** - Tag people with relevant expertise
5. **Link related issues** - Use "Closes #123" in description
6. **Pre-check whitespace before committing (`git diff --cached --check`)** - Repositories with per-commit whitespace CI checks inspect every commit in the PR range individually; appending a follow-up fixup commit will still fail on the earlier dirty commit. If an already-pushed PR fails a per-commit style check and rewriting pushed history is disallowed, supersede it with a clean single-commit branch cut from the base branch and close the old PR cleanly.

### Review Workflow

1. **Review promptly** - Don't let PRs sit for days
2. **Be constructive** - Focus on code quality, not personal style
3. **Test locally** - Use `gh pr checkout 123` to test changes
4. **Approve clearly** - Use explicit approval, not just comments
5. **Follow up** - Check that your feedback was addressed

### Automation Tips

1. **Use templates** - Create PR description templates
2. **Auto-assign** - Set up CODEOWNERS for automatic reviewers
3. **Branch protection** - Require reviews before merging
4. **CI/CD integration** - Ensure checks pass before merge
5. **Auto-merge** - Use `--auto` only when repository capability and its merge policy permit it
