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
two independent layers: a verified offline archive (bare mirror, standalone
`.bundle`, and `manifest.json`) and an independent **private, non-fork** hosted
copy with Actions disabled before import.

## Scope and handoffs

- **Use this Skill** when an upstream repository has been cleared, archived,
  taken down, or threatened and you must authenticate history across forks,
  preserve submodules/LFS/tags/branches, and publish a clean private copy.
- **Hand off local dirty worktrees, unpushed commits, or checkout retirement** to
  `git-safety-net` (when installed).
- **Hand off generic GitHub mutations and durable local placement conventions**
  to `github-ops` (when installed; see `github-ops/references/repository_operations.md`
  and `github-ops/references/multi_account_repository_sync.md`). All commands
  below also work standalone with standard `git` and `gh` CLI.
- **Never** push rescued upstream code to an existing **public fork**, bypass Git
  hooks (`--no-verify`), delete or overwrite a remote repository without explicit
  user confirmation, or dump third-party rescues flat into a shared workspace root.

## Prerequisites and first-use checks

Verify tools, active GitHub identity, and configured Git transport (`ssh` vs `https`):

```bash
git --version
gh auth status --hostname github.com
gh api --hostname github.com user --jq '.login'
```

- Set `<REMOTE_URL>` from the verified transport: `git@github.com:OWNER/REPO.git`
  for SSH or `https://github.com/OWNER/REPO.git` for HTTPS (`gh auth setup-git`).
- Never print tokens. If replacing an existing public fork, check `Token scopes`
  in `gh auth status` first: routine tokens omit `delete_repo`. See
  [workflow and edge cases](references/workflow-and-edge-cases.md#3-handle-existing-owner-repositories-safely).

## 7-step rescue workflow

Resolve `<skill-dir>` to the directory containing this `SKILL.md` and run the
bundled stdlib helper `scripts/rescue_helper.py` by absolute path.

### Step 1: Audit upstream and existing owner assets

Inspect three surfaces before cloning anything:

1. **Upstream live state**:
   ```bash
   gh repo view UPSTREAM/REPO --json nameWithOwner,defaultBranchRef,isArchived,pushedAt,url
   git ls-remote "https://github.com/UPSTREAM/REPO.git"
   ```
2. **Owner's existing GitHub repo** (if `OWNER/REPO` already exists):
   ```bash
   gh repo view OWNER/REPO --json nameWithOwner,visibility,isPrivate,isFork,parent,defaultBranchRef,stargazerCount,forkCount
   git ls-remote "<REMOTE_URL>"
   ```
3. **Existing local clones**: record any existing local checkout paths and HEAD
   SHAs (do not move, overwrite, or delete them without approval).

Classify any existing `OWNER/REPO` immediately:
- **Independent private non-fork with custom commits** → keep its existing `main`
  untouched; import rescued upstream branches under `upstream/*` plus tags.
- **Public fork (`isPrivate: false, isFork: true`)** → **stop before hosted writes**.
  GitHub forbids converting a public fork directly to private, and an upstream
  DMCA takedown can remove the entire public fork network. Complete Steps 2–4
  offline first (including capturing any custom commits on that fork), then ask
  the user to choose between replacing the public fork with an independent private
  repo or creating a separate private archive repo.

### Step 2: Select a pristine fork by consensus and ancestry, never by stars alone

Sample both newest and starred forks (`--sort mixed`, default) with the bundled
helper:

```bash
python3 "<skill-dir>/scripts/rescue_helper.py" rank-forks \
  --upstream UPSTREAM/REPO --limit 25 --max-branch-probes 12 --sort mixed
```

Selection criteria (in order):
1. **Multi-fork consensus + recency**: prefer a `head_sha` shared identically by
   multiple independent forks (`consensus_count >= 2`) with the newest pre-takedown
   commit date and zero third-party commits ahead of consensus.
2. **GitHub CFOR caveat**: `GET repos/UPSTREAM/REPO/commits/<sha>` returning HTTP
   200 (`in_upstream_object_network: true`) proves **shared fork-network
   membership only** (GitHub Cross-Fork Object Reference), **not** that upstream
   published that commit — third-party fork commits also return HTTP 200. Verify
   commit author/committer identity and pairwise ancestry against consensus before
   accepting any unique (`consensus_count == 1`) fork.
3. **Full ref coverage among same-SHA peers**: among forks sharing the verified
   `head_sha`, pick the one preserving the most branches and release tags.

### Step 3: Mirror complete refs, upstream notice, owner commits, and audit dependencies

Clone into a fresh task-owned temporary or external archive directory:

```bash
git clone --mirror "https://github.com/FORK_OWNER/REPO.git" "<archive-dir>/REPO.git"
```

Capture surviving extra refs inside the same bare mirror before bundling (use
explicit non-conflicting target branch names):

```bash
# Optional: preserve upstream announcement/deprecation branch if upstream is still readable
git -C "<archive-dir>/REPO.git" fetch "https://github.com/UPSTREAM/REPO.git" \
  "refs/heads/<UPSTREAM_NOTICE_BRANCH>:refs/heads/upstream-notice"

# Optional: preserve existing owner custom commits before replacing or updating OWNER/REPO
git -C "<archive-dir>/REPO.git" fetch "<REMOTE_URL>" \
  "refs/heads/<OWNER_BRANCH>:refs/heads/owner-main"
```

Discover submodules and Git LFS on the rescued `<DEFAULT_BRANCH>` (first pass
without `--sibling-repo`):

```bash
python3 "<skill-dir>/scripts/rescue_helper.py" audit-submodules \
  --repo "<archive-dir>/REPO.git" --ref "<DEFAULT_BRANCH>"
```

If any `160000` gitlink references a companion repo that is also at risk, rescue
that sibling repo too and verify exact commit resolution with `--require-resolved`:

```bash
python3 "<skill-dir>/scripts/rescue_helper.py" audit-submodules \
  --repo "<archive-dir>/REPO.git" --ref "<DEFAULT_BRANCH>" \
  --sibling-repo "<archive-dir>/SUBMODULE_REPO.git" --require-resolved
```

Flag any unresolved submodule SHA or `filter=lfs` path before declaring full
offline recoverability.

### Step 4: Create and verify the standalone offline bundle and manifest

Create a standalone `.bundle` and run full verification (bare-mirror `git fsck
--full`, standalone `git bundle verify` inside a fresh empty bare repo, full
mirror-vs-bundle ref parity, SHA-256 hashing, isolated fresh-clone check, and
atomic merge into `schema_version: 1` `manifest.json` — written **only** on pass):

```bash
git -C "<archive-dir>/REPO.git" bundle create "<archive-dir>/REPO-rescue-YYYY-MM-DD.bundle" --all
python3 "<skill-dir>/scripts/rescue_helper.py" verify-archive \
  --mirror "<archive-dir>/REPO.git" \
  --bundle "<archive-dir>/REPO-rescue-YYYY-MM-DD.bundle" \
  --expected-branch "<DEFAULT_BRANCH>" \
  --expected-sha "<VERIFIED_40_HEX_SHA>" \
  --repo-key "<REPO_KEY>" \
  --timeout 300 \
  --write-manifest "<archive-dir>/manifest.json"
```

Record upstream status, selected fork provenance, submodule status, and hosted
backup fields inside `repositories.<REPO_KEY>` in `manifest.json`. See
[workflow and edge cases](references/workflow-and-edge-cases.md#4-manifest-schema-and-offline-recovery).

### Step 5: Prepare the independent private non-fork GitHub destination

1. **Create an empty private repo** (after explicit owner/visibility confirmation;
   use `github-ops/scripts/checked_gh.py --expected-login OWNER --host github.com --`
   when `github-ops` is installed, or run `gh` directly after Step 0 identity check):
   ```bash
   gh repo create OWNER/REPO --private --description "Private preservation mirror of UPSTREAM/REPO"
   gh repo view OWNER/REPO --json nameWithOwner,visibility,isPrivate,isFork,url
   ```
   Require `isPrivate: true` and `isFork: false` before any push.
2. **Disable GitHub Actions before pushing** (prevents upstream `push` or
   `tags: ['v*']` workflows from firing):
   ```bash
   gh api -X PUT repos/OWNER/REPO/actions/permissions -F enabled=false
   gh api repos/OWNER/REPO/actions/permissions --jq '.enabled'
   ```
   Require `false` before pushing.
3. If an existing public fork must be replaced, verify offline bundle recovery
   first, hand off deletion via Settings Danger Zone when `delete_repo` is absent
   from `gh auth status`, independently verify `OWNER/REPO` is absent from
   `gh repo list OWNER --limit 1000 --json nameWithOwner`, and then recreate as
   `--private`.

### Step 6: Push explicit refspecs without bypassing hooks

Clone a non-bare working copy from `<archive-dir>/REPO.git` so local `pre-push`
hooks see a standard working tree, and rename the local mirror remote before
adding `origin`:

```bash
git clone --branch "<DEFAULT_BRANCH>" "<archive-dir>/REPO.git" "<archive-dir>/REPO-work"
git -C "<archive-dir>/REPO-work" remote rename origin rescue-mirror
git -C "<archive-dir>/REPO-work" remote add origin "<REMOTE_URL>"
```

- **Brand-new empty private repo**: push explicit non-forcing refspecs from
  `refs/remotes/rescue-mirror/*` plus tags (never `git push --mirror`):
  ```bash
  git -C "<archive-dir>/REPO-work" push origin \
    "refs/remotes/rescue-mirror/<DEFAULT_BRANCH>:refs/heads/<DEFAULT_BRANCH>" \
    "refs/remotes/rescue-mirror/<OTHER_BRANCH>:refs/heads/<OTHER_BRANCH>" \
    "refs/remotes/rescue-mirror/owner-main:refs/heads/owner/custom-YYYYMMDD"
  git -C "<archive-dir>/REPO-work" push origin --tags
  ```
- **Existing customized private repo**: keep existing owner `main` untouched; push
  rescued upstream branches to `refs/heads/upstream/<BRANCH>` plus `--tags`.
- **Never use `--no-verify`.** If a host `pre-push` secret/PII hook treats an
  unregistered personal private checkout as public and flags third-party upstream
  history, verify live `isPrivate: true` and owner-only collaborators first, then
  register `<archive-dir>/REPO-work` via the host's documented private-tier hook
  policy **only after** the private destination exists.

### Step 7: Independent remote readback and durable placement

Verify the hosted destination independently of the push output:

1. `git ls-remote "<REMOTE_URL>"` — verify every branch and tag SHA matches the
   exact 40-hex target, and preserved owner `main` (if any) is unchanged.
2. `gh repo view OWNER/REPO --json nameWithOwner,visibility,isPrivate,isFork,defaultBranchRef`
   and `gh api repos/OWNER/REPO/actions/permissions` — confirm `PRIVATE`,
   `isFork: false`, and `enabled: false`.
3. `gh run list -R OWNER/REPO --limit 5` — confirm zero `.github/workflows/`
   runs triggered (distinguish GitHub's built-in dynamic `Graph Update` dependency
   graph run from repository workflows).
4. **Fast full-graph remote clone check** (verifies full remote commit graph,
   file tree, tags, and submodule gitlinks without re-downloading large blobs):
   ```bash
   git clone --quiet --filter=blob:none --no-checkout \
     --branch "<TARGET_BRANCH>" "<REMOTE_URL>" "<temp-verify-dir>"
   git -C "<temp-verify-dir>" rev-parse HEAD
   git -C "<temp-verify-dir>" rev-list --count HEAD
   git -C "<temp-verify-dir>" ls-tree -r --name-only HEAD | wc -l
   git -C "<temp-verify-dir>" tag -l | wc -l
   ```
   Remove `<temp-verify-dir>` afterward.
5. Update `hosted_backup` in `manifest.json`. Keep the rescue archive distinct
   from durable workspace checkouts until the user decides long-term placement.

## Acceptance checklist

Report completion only when every applicable item has direct readback evidence:
- Selected fork SHA verified by multi-fork consensus, recency/ancestry, and author
  checks (never relying on stars or CFOR HTTP 200 alone), with provenance recorded.
- Submodule gitlinks (`--require-resolved` when companion repos are rescued) and
  Git LFS attributes audited; any unresolved external object explicitly reported.
- Offline bare mirror passed `git fsck --full`; standalone `.bundle` passed
  empty-repo `git bundle verify`, mirror-vs-bundle ref parity, and isolated fresh
  clone; SHA-256 recorded in `manifest.json`.
- Hosted destination verified `PRIVATE`, `isFork: false`, Actions `enabled: false`,
  all target refs matched via `git ls-remote` and `--filter=blob:none` remote
  clone check, and zero existing owner commits overwritten.
- Any pending destructive public-fork deletion or durable local placement choice
  surfaced clearly instead of guessed.
