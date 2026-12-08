---
name: github-repo-rescue
description: >-
  Rescues deleted, wiped, or takedown-threatened GitHub repos from verified forks
  into offline Git bundles and independent private non-fork backups with all
  branches, tags, and submodules. Use for 抢救仓库, 从 Fork 备份, 上游删库,
  私有非 fork 归档, or rescue repo from forks. Not for local Git recovery
  (git-safety-net) or routine GitHub CRUD (github-ops).
---

# GitHub Repo Rescue

Preserve complete pre-deletion Git history when an upstream GitHub repository is
wiped, archived without code, DMCA-threatened, or at risk of disappearing. Deliver
two independent layers: a verified offline archive (bare mirror, `.bundle`, and
`manifest.json`) and an independent **private, non-fork** hosted copy with Actions
disabled before import.

## Scope and handoffs

- **Use this Skill** when an upstream repository has been cleared, archived,
  taken down, or threatened and you must authenticate history across forks,
  preserve submodules/LFS/tags/branches, and publish a clean private copy.
- **Hand off local dirty worktrees, unpushed commits, or checkout retirement** to
  `git-safety-net`.
- **Hand off generic GitHub mutations, identity checks (`checked_gh.py`), and
  durable local placement rules** to `github-ops` (see
  `github-ops/references/repository_operations.md` and
  `github-ops/references/multi_account_repository_sync.md`).
- **Never** push rescued upstream code to an existing **public fork**, bypass Git
  hooks (`--no-verify`), delete or overwrite a remote repository without explicit
  user confirmation, or dump third-party rescues flat into a shared workspace root.

## Prerequisites and first-use checks

Verify tools and active GitHub identity before network mutations:

```bash
git --version
gh auth status --hostname github.com
gh api --hostname github.com user --jq '.login'
```

- Keep all commands inside the verified account and host. Never print tokens.
- If a destructive step requires deleting an existing public fork, check the
  `Token scopes` line in `gh auth status` first: routine tokens omit `delete_repo`.
  See [workflow and edge cases](references/workflow-and-edge-cases.md#3-handle-existing-owner-repositories-safely)
  before requesting scope changes or UI deletion.

## 7-step rescue workflow

Resolve `<skill-dir>` to the directory containing this `SKILL.md` and run the
bundled stdlib helper `scripts/rescue_helper.py` by absolute path.

### Step 1: Audit upstream and existing owner assets

Inspect three surfaces before cloning anything:

1. **Upstream live state**: `gh repo view UPSTREAM/REPO --json nameWithOwner,defaultBranchRef,isArchived,pushedAt,url`
   and `git ls-remote https://github.com/UPSTREAM/REPO.git`.
2. **Owner's existing GitHub repo** (if `OWNER/REPO` already exists):
   `gh repo view OWNER/REPO --json nameWithOwner,visibility,isPrivate,isFork,parent,defaultBranchRef,stargazerCount,forkCount`
   and `git ls-remote git@github.com:OWNER/REPO.git`.
3. **Existing local clones**: check whether the user already has a local checkout
   with unpushed work or custom commits (record paths and HEAD SHAs; do not move
   or overwrite them without approval).

Classify any existing `OWNER/REPO` immediately:
- **Independent private non-fork with custom commits** → keep its existing `main`
  untouched; import rescued upstream branches under `upstream/*` plus tags.
- **Public fork (`isPrivate: false, isFork: true`)** → **stop before hosted writes**.
  GitHub forbids converting a public fork directly to private, and an upstream
  DMCA takedown can remove the entire public fork network. Complete Steps 2–4
  offline first (including capturing any custom commits on that fork), then ask
  the user to choose between replacing the public fork with an independent private
  repo or creating a separate private archive repo.

### Step 2: Select a pristine fork by provenance, never by stars alone

Rank candidate forks with the bundled helper:

```bash
python3 "<skill-dir>/scripts/rescue_helper.py" rank-forks \
  --upstream UPSTREAM/REPO --limit 25 --max-branch-probes 12
```

Selection criteria (in order):
1. **Upstream commit recognition**: `gh api repos/UPSTREAM/REPO/commits/<sha>`
   often still resolves original commits even after upstream wiped its default
   branch. Prefer a fork whose `head_sha` is directly recognized on upstream.
2. **Multi-fork consensus**: when upstream returns 404, require identical
   `head_sha` across multiple independent forks.
3. **Zero third-party edits + full ref coverage**: prefer the fork with zero
   commits ahead of consensus and the highest preserved branch and tag counts.

### Step 3: Mirror complete refs, upstream notice, owner commits, and audit dependencies

Clone into a fresh task-owned temporary or external archive directory (never an
existing checkout, and respect local storage placement rules for large repos):

```bash
git clone --mirror "https://github.com/FORK_OWNER/REPO.git" "<archive-dir>/REPO.git"
```

Preserve extra context inside the same bare mirror before bundling:
- If upstream still hosts an announcement/deprecation branch, fetch it under
  `refs/heads/upstream-notice` (or `upstream-announcement` / `upstream-deprecated`).
- If `OWNER/REPO` has custom commits, fetch them under `refs/heads/owner-main`
  so custom work survives inside the offline bundle too.

Audit submodules and Git LFS on the rescued tip:

```bash
python3 "<skill-dir>/scripts/rescue_helper.py" audit-submodules \
  --repo "<archive-dir>/REPO.git" --ref main \
  --sibling-repo "<archive-dir>/SUBMODULE_REPO.git"
```

- Every `160000` gitlink commit in `.gitmodules` must either still be accessible
  upstream or be verified inside a rescued sibling repository. Flag any missing
  submodule SHA or `filter=lfs` path before declaring complete recovery.

### Step 4: Create and verify the offline bundle and manifest

Create a standalone `.bundle` and verify object integrity, hash, and fresh-clone
recoverability before touching GitHub:

```bash
git -C "<archive-dir>/REPO.git" bundle create "<archive-dir>/REPO-rescue-YYYY-MM-DD.bundle" --all
python3 "<skill-dir>/scripts/rescue_helper.py" verify-archive \
  --mirror "<archive-dir>/REPO.git" \
  --bundle "<archive-dir>/REPO-rescue-YYYY-MM-DD.bundle" \
  --expected-branch main \
  --expected-sha "<VERIFIED_40_HEX_SHA>" \
  --write-manifest "<archive-dir>/manifest.json"
```

Record upstream status, selected fork provenance, branch/tag SHAs, submodule
verification, and bundle SHA-256 in `manifest.json`. See
[workflow and edge cases](references/workflow-and-edge-cases.md#4-manifest-schema-and-offline-recovery)
for required manifest fields.

### Step 5: Prepare the independent private non-fork GitHub destination

1. For a brand-new private copy (after explicit owner/visibility confirmation):
   create an empty **private** repo via `github-ops`'s `checked_gh.py`, then read
   back `isPrivate: true` and `isFork: false` before any push.
2. **Disable GitHub Actions before pushing** (upstream workflows commonly trigger
   on `push` or `tags: ['v*']`):
   ```bash
   gh api -X PUT repos/OWNER/REPO/actions/permissions -F enabled=false
   gh api repos/OWNER/REPO/actions/permissions --jq '.enabled'
   ```
   Require `false` before pushing.
3. If an existing public fork must be replaced, confirm offline bundle recovery
   first, hand off deletion via Settings Danger Zone when `delete_repo` is absent
   from `gh auth status`, independently verify the old slug is absent from
   `gh repo list OWNER`, and only then recreate as `--private`.

### Step 6: Push without bypassing hooks

Create a non-bare working copy cloned from `<archive-dir>/REPO.git` (avoid pushing
directly from bare repos when local `pre-push` hooks expect a working tree):

- Push explicit non-forcing refspecs (never `git push --mirror` over an existing
  customized repo).
- Preserve existing owner `main` when diverged; publish rescued upstream branches
  under `upstream/*` plus tags, or publish rescued branches directly to a brand-new
  empty private repo and place preserved owner commits on `owner/custom-YYYYMMDD`.
- **Never use `--no-verify`.** If a local secret/PII pre-push hook treats an
  unregistered personal private checkout as public and flags upstream open-source
  history, verify `isPrivate: true` and owner-only collaborators live first, then
  register that verified personal private checkout through the host's documented
  tier policy instead of bypassing the hook or redacting upstream history.

### Step 7: Independent remote readback and durable placement

Verify the hosted destination independently of the local push receipt:

1. `git ls-remote git@github.com:OWNER/REPO.git` — confirm every pushed branch
   and tag SHA matches the exact 40-character target, and existing owner `main`
   (if preserved) is unchanged.
2. `gh repo view OWNER/REPO --json nameWithOwner,visibility,isPrivate,isFork,defaultBranchRef`
   and `gh api repos/OWNER/REPO/actions/permissions` — confirm `PRIVATE`,
   `isFork: false`, and `enabled: false`.
3. `gh run list -R OWNER/REPO --limit 5` — confirm zero `.github/workflows/`
   runs triggered (note that GitHub's built-in dynamic `Graph Update` dependency
   graph run is not a repository workflow).
4. **Fast full-graph remote clone check** (avoids slow multi-hundred-MB blob
   re-downloads while still verifying the entire commit graph, file tree, tags,
   and submodule gitlinks):
   ```bash
   git clone --quiet --filter=blob:none --no-checkout \
     --branch <TARGET_BRANCH> git@github.com:OWNER/REPO.git "<temp-verify-dir>"
   git -C "<temp-verify-dir>" rev-parse HEAD
   git -C "<temp-verify-dir>" rev-list --count HEAD
   git -C "<temp-verify-dir>" ls-tree -r --name-only HEAD | wc -l
   git -C "<temp-verify-dir>" tag -l | wc -l
   ```
   Remove `<temp-verify-dir>` afterward.
5. Update `manifest.json` with pushed refs and remote readback results. Keep the
   rescue directory distinct from durable workspace checkouts until the user
   decides where (or whether) to place long-term clones.

## Acceptance checklist

Report completion only when every applicable item has direct readback evidence:
- Selected fork SHA verified via upstream commit API or multi-fork consensus, with
  provenance recorded in `manifest.json`.
- Submodule gitlinks and Git LFS dependencies audited; any unresolved external
  object explicitly reported.
- Offline bare mirror passed `git fsck --full`; `.bundle` passed `git bundle verify`
  and isolated fresh-clone verification; SHA-256 recorded.
- Hosted destination verified `PRIVATE`, `isFork: false`, Actions `enabled: false`,
  all target refs matched via `git ls-remote` and `--filter=blob:none` remote
  clone check, and zero existing owner commits overwritten.
- Any pending destructive replacement (e.g., public fork deletion) or durable local
  placement decision surfaced clearly instead of guessed.
