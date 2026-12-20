# Repository Operations

Use this reference to inspect, clone, create, edit, rename, archive, transfer, change visibility,
or delete a repository. All hosted writes follow the authorization, impact-preview, recovery, and
independent-readback contract in [operating and checked-invocation contract](../SKILL.md#universal-operating-contract).

For a copy owned by one account with an upstream accessible only to another,
use [multi-account repository copy and sync](multi_account_repository_sync.md).
Distinguish a local clone from a separately hosted copy before creating anything.


## Inspect a repository

Resolve the exact hosted target and the active account before deciding whether a write is needed:

```bash
gh auth status --hostname github.com
gh api user --jq '.login'
gh repo view OWNER/REPO \
  --json nameWithOwner,visibility,isPrivate,isArchived,defaultBranchRef,viewerPermission,url
```

Use `HOST/OWNER/REPO` and `--hostname HOST` for another GitHub host. A local remote name or current
directory is not sufficient authority for a consequential hosted change.

## Clone into a safe local destination

Cloning is read-only on GitHub but writes locally. Resolve a destination that does not already
exist; do not let a clone overlay another checkout or untracked work.

### Match copy purpose to the local destination

| Purpose | Destination decision |
|---|---|
| Development checkout | Honor an explicit valid current placement or existing development checkout; do not relocate it because unrelated reference copies use another layout. |
| Durable third-party reference or preservation source | Consult current explicit user placement and the authoritative project/source inventory before choosing a path. Reuse a relevant existing topical reference layout such as `<workspace>/<topic>/<repo>`; historical presence proves an old location, not current suitability. |
| Temporary rescue transport | Capture the still-accessible source in a fresh task-owned temporary location while durable placement is unresolved. Keep this transport distinct from the final reference or development destination. |

Re-evaluate an inherited flat layout when the user disputes its placement rather than defending it
from historical siblings. Do not move other existing repositories without explicit authorization.
For complete-history preservation, retain the full requested refs and history; do not import
`competitors-analysis`'s shallow-clone or research scope.

```bash
destination='./repo-copy'
test ! -e "$destination" || {
  printf 'Destination already exists: %s\n' "$destination" >&2
  exit 1
}

gh repo clone OWNER/REPO "$destination"
git -C "$destination" remote get-url origin
git -C "$destination" status --short --branch
```

If the request involves replacing, retiring, or consolidating an existing clone, stop and use
`git-safety-net`; a successful new clone does not prove the old checkout is safe to remove.

## Create with explicit owner and visibility

Repository creation requires an exact `OWNER/REPO` and an explicit visibility decision. Do not
infer `public` from an example or infer the owner from the active account.

```bash
# Set only from the authorized decision: private, internal, or public.
visibility='private'
case "$visibility" in
  private|internal|public) ;;
  *) printf 'Invalid visibility: %s\n' "$visibility" >&2; exit 1 ;;
esac

gh repo create OWNER/REPO "--$visibility"
gh repo view OWNER/REPO --json nameWithOwner,visibility,isPrivate,url
```

`internal` is available only where the owning organization/enterprise supports it. If the new
repository will receive an existing local repository, create the remote without pushing, verify
the live visibility, and only then publish the intended branch:

```bash
visibility='private'
branch='main'
gh repo create OWNER/REPO "--$visibility" --source=. --remote=origin
gh repo view OWNER/REPO --json nameWithOwner,visibility,isPrivate,url
git push -u origin "$branch"
```

If creation times out or returns a 5xx, query `OWNER/REPO` before retrying. A blind retry can target
an already-created repository with different follow-up behavior.

## Review publication scope

For a public push or a change to public visibility, identify the commits and hosted
material that will become readable. When fixtures, examples or diagnostics may come
from private work, verify their provenance before the first public write. Include
intermediate commits, commit text, author and committer addresses, and proposed
PR text. Use the semantic review in `github-sensitive-data-cleanup` when available.
Keep uncertain examples private until resolved. A clean scanner report alone
cannot establish permission to publish.

Check the effective author and committer emails before creating new public commits.
If a personal address would be exposed unintentionally, use the account's verified
[GitHub noreply address](https://docs.github.com/en/account-and-profile/reference/email-addresses-reference)
for the new commit. Preserve attribution and leave global Git settings unchanged.
If the platform creates a new commit when merging, check
[hosted authorship](pr_operations.md#merging-prs) separately.

### Apply email-protection preflight to private repositories too

The publication review above is public-only; GitHub's **Block command line
pushes that expose my email** protection is not. Before the first push to any
repository, inspect the complete unpublished candidate's author and committer
metadata and keep that inspection private:

Set `SOURCE_CANDIDATE` to the full reviewed local commit, `CANDIDATE_BRANCH` to
its local branch, and `TARGET_BRANCH` to the destination branch. Use the verified
single credential-free push URL, not the source clone's `origin`. Query the
remote twice and require both queries to succeed before interpreting their output:

```bash
git ls-remote --refs "$VERIFIED_PUSH_URL" > "$PUBLISHED_REFS_FILE"
git ls-remote --refs "$VERIFIED_PUSH_URL" "refs/heads/$TARGET_BRANCH" \
  > "$TARGET_REF_FILE"
```

Inspect in a fresh clone so published-ref bookkeeping never rewrites or adds refs
in the source checkout. Require the clone to still name the reviewed candidate:

```bash
test ! -e "$REPLAY_DIR" || { printf 'Replay destination exists\n' >&2; exit 1; }
git clone --no-local --branch "$CANDIDATE_BRANCH" "$SOURCE_REPO" "$REPLAY_DIR"
CANDIDATE=$(git -C "$REPLAY_DIR" rev-parse HEAD)
test "$CANDIDATE" = "$SOURCE_CANDIDATE" || { printf 'Candidate moved\n' >&2; exit 1; }
OLD_TREE=$(git -C "$REPLAY_DIR" rev-parse 'HEAD^{tree}')
```

For either nonempty-remote mode, fetch only the destination's published heads
and tags into a dedicated namespace. These refs, not the source clone's refs,
define what is already published. Build one exclusion set shared by inspection
and replay; full object IDs are accepted by both `git log` and `git filter-repo`:

```bash
git -C "$REPLAY_DIR" fetch --no-tags "$VERIFIED_PUSH_URL" \
  '+refs/heads/*:refs/published/heads/*' \
  '+refs/tags/*:refs/published/tags/*'
PUBLISHED_EXCLUDES=()
while IFS= read -r published_tip; do
  PUBLISHED_EXCLUDES+=("^$published_tip")
done < <(git -C "$REPLAY_DIR" for-each-ref \
  --format='%(objectname)' refs/published)
test "${#PUBLISHED_EXCLUDES[@]}" -gt 0 || {
  printf 'Nonempty remote yielded no published exclusions\n' >&2; exit 1;
}
```

Choose exactly one enumeration mode:

1. **The remote is nonempty.** If the target branch exists, require exactly one
   full SHA/ref row in `TARGET_REF_FILE` and save that SHA as `LIVE_BASE` for the
   later leased push. If the target is absent, do not invent a `LIVE_BASE` or
   treat the repository as empty. In both cases, exclude every published head/tag
   tip so commits published through another branch cannot enter the candidate:

   ```bash
   git -C "$REPLAY_DIR" log --format='%H%x09%an%x09%ae%x09%cn%x09%ce' \
     "$CANDIDATE" "${PUBLISHED_EXCLUDES[@]}"
   ```

2. **The remote is truly empty.** Require both remote-query files to be empty.
   Only this mode covers the complete root-to-tip candidate:

   ```bash
   git -C "$REPLAY_DIR" log --format='%H%x09%an%x09%ae%x09%cn%x09%ce' \
     "$CANDIDATE"
   ```

GitHub's current documentation says the protection checks the most recent
commit's author email. Inspect every selected author and committer anyway so
older unpublished commits and hosted identity exposure do not escape the
preflight; do not describe that wider local inspection as GitHub's documented
check. When the account requires privacy or the effective protection state is
unknown, use its confirmed ID-based
[noreply address](https://docs.github.com/en/account-and-profile/reference/email-addresses-reference)
for new commits. Set it only at the approved repository/task scope, not globally,
and do not make a test push to discover the rejection.

If the selected history contains an exposing address, stop before the first
push. For an existing target branch, use `github-sensitive-data-cleanup`'s
[backup, target-binding and leased-push contract](../../github-sensitive-data-cleanup/SKILL.md#step-4-save-the-publication-target-then-back-up-and-rewrite)
for the separately authorized rewrite and subsequent publication. Its
replacement-file commands clean blobs and messages; for this metadata-only case,
the equivalent replay uses `git filter-repo --mailmap` in the inspection clone.
Keep the mailmap outside that clone and map each observed old author/committer
identity to the confirmed ID-based noreply identity:

```text
Confirmed Name <ID+USERNAME@users.noreply.github.com> Old Name <old@example.invalid>
```

Preserve the mailmap's UTF-8 bytes and do not commit it. When the target branch
is absent, the cleanup helper's nonzero preimage and `safe_push.py` do not apply.
Before replay, preserve the original candidate independently and prove restoration
into a new empty directory:

```bash
test ! -e "$ORIGINAL_BUNDLE" || { printf 'Backup exists\n' >&2; exit 1; }
test ! -e "$RESTORE_DIR" || { printf 'Restore destination exists\n' >&2; exit 1; }
git -C "$REPLAY_DIR" bundle create "$ORIGINAL_BUNDLE" \
  "refs/heads/$CANDIDATE_BRANCH"
git -C "$REPLAY_DIR" bundle verify "$ORIGINAL_BUNDLE"
git clone --no-local --branch "$CANDIDATE_BRANCH" \
  "$ORIGINAL_BUNDLE" "$RESTORE_DIR"
test "$(git -C "$RESTORE_DIR" rev-parse HEAD)" = "$CANDIDATE"
```

Replay only the selected history, using the one form that matches the mode above:

```bash
# Nonempty remote, whether the target branch exists or is absent:
git -C "$REPLAY_DIR" filter-repo --mailmap "$MAILMAP" \
  --refs "refs/heads/$CANDIDATE_BRANCH" "${PUBLISHED_EXCLUDES[@]}"

# Truly empty remote:
git -C "$REPLAY_DIR" filter-repo --mailmap "$MAILMAP" \
  --refs "refs/heads/$CANDIDATE_BRANCH"
```

Do not add `--force`; the fresh-clone check is part of the replay safety contract.
Afterward, require the tree to be byte-identical, the head to have changed, and
every selected author and committer to use the approved identity. Confirm that
all fetched published refs, unrelated refs and the source checkout still name
their original commits. Treat the rewritten head as a new candidate: rerun the
complete preflight, tests and independent review before any push. Published
history requires separate rewrite authorization and the owning cleanup workflow's
recovery/readback steps.

For an absent target branch, save the fully qualified `HOST/OWNER/REPO`, verified
push URL, destination ref, original and rewritten candidate SHAs, visibility and
remote-ref snapshot outside the clone. After the exact first publication is
authorized, set `REVIEWED_NEW_HEAD` to the commit accepted by the final review,
require the destination refs to remain byte-identical to the reviewed snapshot,
then create the target with an expected-absent lease:

```bash
test "$(git ls-remote --get-url "$VERIFIED_PUSH_URL")" = "$VERIFIED_PUSH_URL" || {
  printf 'Push URL resolution changed\n' >&2; exit 1;
}
git ls-remote --refs "$VERIFIED_PUSH_URL" > "$REFS_AT_PUSH"
cmp -s "$PUBLISHED_REFS_FILE" "$REFS_AT_PUSH" || {
  printf 'Published refs changed; restart the preflight and review\n' >&2; exit 1;
}
NEW_HEAD=$(git -C "$REPLAY_DIR" rev-parse HEAD)
test "$NEW_HEAD" = "$REVIEWED_NEW_HEAD" || {
  printf 'Replay head differs from the reviewed head\n' >&2; exit 1;
}
git -C "$REPLAY_DIR" push \
  --force-with-lease="refs/heads/$TARGET_BRANCH:" \
  --no-follow-tags --recurse-submodules=no \
  "$VERIFIED_PUSH_URL" "$NEW_HEAD:refs/heads/$TARGET_BRANCH"
git ls-remote --refs "$VERIFIED_PUSH_URL" "refs/heads/$TARGET_BRANCH"
git ls-remote --refs "$VERIFIED_PUSH_URL" > "$REFS_AFTER_PUSH"
```

The empty value after the colon in
[`--force-with-lease=<refname>:<expect>`](https://git-scm.com/docs/git-push#Documentation/git-push.txt---force-with-leaserefnameexpect)
requires the named ref not to exist. This protects first creation without a
nonzero preimage; it is not a blind `--force`. The target readback must contain one
row with `NEW_HEAD`; `REFS_AFTER_PUSH` must show only that target's addition to
the reviewed snapshot, with every other ref unchanged. Preserve and report any
other raced ref rather than deleting it. If Git reports failure, read the remote
before retrying.
An installed policy that rejects an empty destination or requires additional
publication evidence remains a stop condition; never disable it or the account
email protection to make a push pass. See
[GitHub's blocking rule](https://docs.github.com/en/account-and-profile/how-tos/email-preferences/blocking-command-line-pushes-that-expose-your-personal-email-address)
for the current platform contract.

## Edit, rename, archive, and change visibility

Use a fully qualified repository and read back the exact fields changed:

```bash
gh repo edit OWNER/REPO --description 'Repository description'
gh repo view OWNER/REPO --json nameWithOwner,description,url

gh api -X PATCH repos/OWNER/REPO -f name=NEW_NAME
gh repo view OWNER/NEW_NAME --json nameWithOwner,url

gh repo archive OWNER/REPO
gh repo view OWNER/REPO --json nameWithOwner,isArchived,url
```

Before making a repository public, [review publication scope](#review-publication-scope).
Record the repository ID, owner and any known public links needed for readback.

Changing visibility can expose or detach code, forks, Actions logs, artifacts, Pages, rulesets,
stars, and watchers. Record the current visibility and affected surfaces before the write. Use the
required consequence acknowledgement only after the user authorized that exact transition:

```bash
gh repo edit OWNER/REPO \
  --visibility public \
  --accept-visibility-change-consequences
gh repo view OWNER/REPO --json nameWithOwner,visibility,isPrivate,url
```

Replace `public` only with the explicitly requested visibility. Reverting visibility does not
necessarily reconstruct fork networks, rulesets, or other effects of the first transition.

After making it private, confirm the same repository ID and owner with authenticated
access. Check retained collaborator or team access separately when the user cares
who can still read it. Removing access requires separate authority.

To verify loss of public access, check the known repository and affected public
links signed out. Verify that a known public control on the same host still works.
A [404](https://docs.github.com/en/rest/using-the-rest-api/troubleshooting-the-rest-api#404-not-found-for-an-existing-resource)
alone is ambiguous. If the control fails, report anonymous access as unverified.
Describe only the routes checked. [Existing public forks](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/managing-repository-settings/setting-repository-visibility)
can remain public. Neither fork counts nor aggregate traffic establish who retained copies.

## Transfer ownership

A transfer changes who administers repository content, issues, PRs, releases, projects, settings,
and policy. Before sending it, verify:

- the target owner and optional new name;
- permission to create the repository at the target;
- no conflicting repository or fork at the target;
- plan-dependent features, Pages/DNS, Actions, packages, collaborators, teams, and secrets that
  can change or require reconfiguration; and
- whether the old owner/name combination can be reused.

The REST transfer is asynchronous:

```bash
gh api -X POST repos/OWNER/REPO/transfer \
  -f new_owner=NEW_OWNER \
  -f new_name=NEW_NAME

gh api repos/NEW_OWNER/NEW_NAME \
  --jq '{full_name,visibility,archived,default_branch,html_url}'
```

A `202 Accepted` is pending, not complete. Poll the new fully qualified name with a bounded deadline,
then re-audit collaborators, team access, branch protection/rulesets, Actions, Pages, packages, and
secrets required by the workload. Recovery is another transfer and can be blocked by name, policy,
plan, or fork-network state; do not describe it as a guaranteed inverse.

## Delete and recover

Deletion is destructive. Verify the exact repository, visibility, forks, and active integrations;
record what must survive outside GitHub. If independent content recovery is required, complete and
verify that backup before deletion. Local Git preservation belongs to `git-safety-net`; issues,
projects, packages, release assets, Actions artifacts, Pages/DNS, team permissions, and other hosted
surfaces require their own export or migration decision.

Check `gh auth status --hostname HOST` before attempting CLI deletion: routine tokens usually carry
`repo`, `read:org`, and `gist` without `delete_repo`. When `delete_repo` is absent, prefer handing
the one-step deletion to the user in GitHub repository **Settings → Danger Zone** so routine CLI
credentials stay least-privileged. Only run `gh auth refresh -h HOST -s delete_repo` when the user
explicitly authorizes that scope delta, and offer to revoke it afterward with `-r delete_repo`.

```bash
gh repo view OWNER/REPO \
  --json nameWithOwner,visibility,isPrivate,isArchived,defaultBranchRef,forkCount,url

# Keep the interactive exact-name confirmation. Do not add --yes by default.
gh repo delete OWNER/REPO

gh repo list OWNER --limit 1000 --json nameWithOwner \
  --jq '.[] | select(.nameWithOwner == "OWNER/REPO")'
```

The final query must return no matching repository under an account whose identity and access were
already verified. A standalone `404` is ambiguous. GitHub can restore some deleted repositories
within its documented window, but fork-network constraints apply and restored repositories do not
automatically recover team permissions. Treat the **Deleted repositories** settings page as a
possible recovery path, not the only backup or a guarantee.

## Terminal evidence

A repository operation is complete only when:

- account, host, and fully qualified repository were verified;
- owner, visibility, public/destructive consequence, and recovery were explicit;
- clone/create/edit/rename/archive/transfer/delete used the intended object exactly once;
- the new hosted path and requested fields were independently read back;
- local push/clone state was verified separately from hosted state; and
- pending transfer, invitation, policy, fork, Pages, Actions, secret, or recovery obligations remain
  visible rather than being collapsed into “done.”
