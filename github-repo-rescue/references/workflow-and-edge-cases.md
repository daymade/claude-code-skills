# GitHub Repo Rescue — Detailed Workflow and Edge Cases

Read this reference when resolving fork selection edge cases, existing owner
repository conflicts, pre-push hook interactions, submodule/LFS dependencies, or
manifest structure.

## 1. Fork selection and provenance pitfalls

### Why stars and `pushed_at` mislead
- Popular forks frequently have third-party modifications, added sponsor badges,
  or stale snapshots from months before the takedown.
- A fork with a newer `pushed_at` than the upstream takedown may contain spam PRs
  or personal config commits rather than upstream history.

### Verifying authenticity after upstream clears its branch
When an upstream maintainer force-pushes an announcement branch or wipes `main`,
GitHub's repository object network frequently still resolves historical commit
objects via the REST API:

```bash
gh api "repos/UPSTREAM/REPO/commits/<CANDIDATE_40_HEX_SHA>" --jq '{sha, commit_date: .commit.committer.date, message: (.commit.message | split("\n")[0])}'
```

- HTTP 200 with matching `sha` proves the commit belongs to upstream's GitHub
  object network.
- HTTP 404 (e.g., repository fully deleted or DMCA-disabled) means upstream API
  corroboration is unavailable; fall back to **multi-fork consensus** (multiple
  independent forks sharing the exact same default-branch `head_sha` and commit
  author metadata) and record `upstream_recognized: null` honestly in the manifest.
- Compare branch counts and tag counts across forks that share the verified
  `head_sha`: many forks only copy the default branch and drop feature branches
  or release tags (`v*`).

## 2. Submodules and Git LFS

Git refs and `git bundle` only store objects belonging to the repository itself:
- **Submodules (`160000` gitlinks)**: a wiped or DMCA'd project often references a
  companion repository as a submodule that is *also* being taken down. Run
  `scripts/rescue_helper.py audit-submodules` on the rescued tip, rescue any
  at-risk submodule repository in parallel, and pass `--sibling-repo <path>` to
  prove the exact pinned submodule SHA exists in the rescued sibling archive.
- **Git LFS**: check `.gitattributes` for `filter=lfs`. If LFS pointers exist,
  run `git lfs fetch --all` from the verified source before upstream or the fork
  loses LFS storage, or explicitly report uncollected LFS objects as a gap. Do not
  claim full offline recoverability while LFS blobs remain unfetched.

## 3. Handle existing owner repositories safely

| Existing `OWNER/REPO` state | Safe action | Forbidden action |
|---|---|---|
| Does not exist | Create empty `--private` repo, disable Actions, push rescued branches + tags | Creating with `--public` or leaving Actions enabled before tag push |
| `isPrivate: true`, `isFork: false`, custom commits on `main` | Keep `main` untouched; push rescued upstream refs to `upstream/*` + tags; archive owner `main` inside offline bundle too | Force-pushing over `main` or using `git push --mirror` |
| `isPrivate: false`, `isFork: true` (public fork) | First capture owner's custom commits + full upstream history into verified offline `.bundle`. Then ask user: (A) delete public fork & recreate independent `--private` `OWNER/REPO`, or (B) keep public fork untouched and create new `--private` `OWNER/REPO-archive` | Pushing rescued takedown code to the public fork, or deleting the fork without explicit confirmation and verified offline backup |
| `isPrivate: true`, `isFork: true` (private fork of private upstream) | Verify visibility; prefer independent `--private` repo when upstream may vanish | Assuming a fork survives upstream deletion |

### Least-privilege deletion when replacing a public fork
Before attempting `gh repo delete OWNER/REPO`:
1. Check `gh auth status --hostname github.com`. Routine OAuth tokens typically
   hold `repo`, `read:org`, `gist` — **without `delete_repo`**.
2. Record blast radius (`issues`, `pullRequests`, `forkCount`, `stargazerCount`,
   `latestRelease`, branches via `git ls-remote`) and verify the offline `.bundle`
   passes `git bundle verify` and contains any custom commits.
3. When `delete_repo` is absent, prefer asking the user to delete the public fork
   directly in GitHub **Settings → Danger Zone** instead of permanently expanding
   routine CLI token scopes.
4. Only run `gh auth refresh -h github.com -s delete_repo` when the user
   explicitly authorizes that permission delta, and offer `-r delete_repo`
   afterward.
5. After deletion, verify `gh repo list OWNER --limit 1000 --json nameWithOwner`
   no longer contains `OWNER/REPO` before recreating it as `--private`.

## 4. Manifest schema and offline recovery

Store `manifest.json` alongside the bare mirror and `.bundle` in the task rescue
directory. Minimum recommended fields:

```json
{
  "schema_version": 1,
  "rescued_at": "2026-01-15T12:00:00Z",
  "repositories": {
    "example-repo": {
      "upstream_repo": "upstream-org/example-repo",
      "upstream_status_at_rescue": {
        "default_branch": "announcement",
        "head_sha": "<40-hex-or-null>",
        "is_archived": false,
        "code_wiped": true
      },
      "selected_source_fork": "fork-user/example-repo",
      "selection_basis": "Upstream commit API recognized main HEAD; identical across N independent forks; preserves all branches and tags with zero third-party commits.",
      "upstream_main_head": "<40-hex>",
      "upstream_main_commits": 420,
      "tracked_files_at_main": 180,
      "branches_preserved": {},
      "tags_preserved": [],
      "submodules": [],
      "lfs_patterns_detected": [],
      "hosted_backup": {
        "name": "owner/example-repo",
        "is_private": true,
        "is_fork": false,
        "actions_disabled_before_import": true,
        "remote_readback_verified": true
      },
      "artifacts": {
        "bare_mirror": "example-repo.git",
        "bundle": "example-repo-rescue-2026-01-15.bundle",
        "bundle_sha256": "<64-hex>"
      }
    }
  }
}
```

### Restoring from the offline `.bundle`
Anyone with the `.bundle` file can reconstruct the full repository completely
offline without GitHub:

```bash
git clone /path/to/REPO-rescue-YYYY-MM-DD.bundle ./restored-repo
git -C ./restored-repo branch -a
git -C ./restored-repo tag -l
```

## 5. GitHub Actions, pre-push hooks, and remote readback

### Disabling Actions before push
Upstream repositories frequently ship `.github/workflows/*.yml` triggered on
`push`, `tags: ['v*']`, or `schedule`. Always disable Actions on the destination
private copy **before** pushing refs or tags:

```bash
gh api -X PUT repos/OWNER/REPO/actions/permissions -F enabled=false
gh api repos/OWNER/REPO/actions/permissions --jq '.enabled'
```

After pushing, check `gh run list -R OWNER/REPO --limit 5`. Even with Actions
disabled (`enabled: false`), GitHub may emit a built-in dynamic dependency-graph
entry (for example, `Graph Update: ...`). Distinguish those dynamic platform
entries from repository `.github/workflows/` runs rather than reporting a false
Actions leak.

### Pre-push secret/PII hooks on rescued third-party history
Global `pre-push` secret or PII hooks often treat unregistered checkouts as public
and scan every commit in the pushed range, producing thousands of false positives
on third-party upstream history (example emails, sample curl headers, docs).
- **Never pass `--no-verify`** and **never redact/rewrite upstream commits** to
  appease a public-tier scan on a personal private backup.
- Verify live via `gh repo view` and `gh api repos/OWNER/REPO/collaborators` that
  the destination is genuinely `PRIVATE`, owned by the user, and readable only by
  the intended owner.
- Use a non-bare working copy cloned from the local mirror (not a bare repo) and
  register it through the host's documented private-tier hook configuration **only
  after** the private destination exists and has been verified private.

### Fast full-graph remote readback for large repositories
Re-cloning a 200+ MB history over a slow link can take tens of minutes. Instead:
1. Run `git ls-remote git@github.com:OWNER/REPO.git` to verify every branch and
   tag SHA matches the exact 40-hex target.
2. Run a blobless fresh clone from the remote into a temporary directory:
   ```bash
   git clone --quiet --filter=blob:none --no-checkout \
     --branch <BRANCH> git@github.com:OWNER/REPO.git "<tmp-dir>"
   ```
   This transfers the complete remote commit graph, trees, tags, and submodule
   gitlinks in seconds (unlike `--depth 1`, which skips history verification),
   complementing the full offline `.bundle` clone check from Step 4.

## 6. Durable local placement

Follow `github-ops/references/repository_operations.md` ("Match copy purpose to
the local destination"):
- Keep rescue mirrors, `.bundle` archives, and temporary push working copies
  inside a dedicated task or external archive directory while durable placement
  is unresolved.
- Do not dump rescued third-party clones flat into a shared top-level workspace
  directory, and do not move or overwrite existing local clones without explicit
  user approval.
