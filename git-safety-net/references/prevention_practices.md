# Prevention Practices — keep a branch tangle from ever stranding work

Each practice below maps to a specific way work actually gets lost. They are cheap habits, not
ceremony; adopt the ones whose failure mode you're exposed to.

## Choose topology from current authority

Before recommending branches, worktrees, or a second checkout, read the current user and project
instructions. Their explicit collaboration and contribution model wins. A generic post-incident
lesson cannot silently replace a user's existing no-worktree decision, a repository's PR-only
flow, or a task registry's single-writer rule.

Default here: keep one maintained checkout and commit before switching. Do **not** turn worktrees
into a standing rule for every concurrent session. When the current authority explicitly approves
a named second checkout and simultaneous writing truly requires it, prefer a linked worktree over
an independent clone because audits can discover it. That exception does not make it independent:
linked worktrees separate working files, `HEAD`, and index, but share refs, stashes, object storage,
config, and hooks; ignored dependencies and local-only assets are not copied.

Name one integrator for the target remote/ref and canonical checkout. Check existing worktree
registrations, branches, PRs and current ownership of overlapping paths. Reuse a viable checkout
and in-scope topic or PR after the writer transfers the window. Serialize short overlapping changes
when that meets the delivery need. Where concurrent writes need separation, a build needs
isolation, or the project requires it, record the reason, immutable base, checkout path, topic ref,
owner and retirement condition for the authorized exception.

## Initialize an authorized sparse worktree

Use `scripts/git_prepare_sparse_worktree.py` from the resolved Git Safety Net
bundle when the current task authorizes a new private sparse linked worktree.
Bind a full immutable commit and explicit tracked files or directories; choose
an unused task branch and a non-existent destination under a persistent parent.
The caller still owns repository coordination, hook setup and publication.

Before choosing `--path`, resolve the active hook configuration with
`git config --show-origin --get core.hooksPath` and read the actual dispatcher
through the repository's setup workflow. When unset, resolve this repository's
default hook directory with `git rev-parse --git-path hooks` instead. Include its required repository-managed
scripts and configuration as explicit `--path` selections: a complete index does
not materialize hook dependencies. Keep external shared hooks with their existing
owner; do not transplant runtime code from another checkout. Verify the preparation
through the normal hooks when committing the authorized change, never by bypassing them.

```bash
python3 "<git-safety-net-dir>/scripts/git_prepare_sparse_worktree.py" init \
  --repo "<source-repo>" --base <full-commit-id> \
  --worktree "<persistent-task-parent>/sparse task" --branch task/topic \
  --path "<owned-directory>" --path "<another-owned-file>"
```

The helper checks for shared `core.worktree` before registration. If refused,
inspect `git config --show-scope --show-origin --get-all core.worktree`.
Preserve any intentional main-directory mapping in the main worktree's
`config.worktree` with `extensions.worktreeConfig` enabled. Verify the existing
entry points before removing the shared value. The helper leaves that mapping
to the repository owner. Git can enable the extension during sparse checkout.

After registration, Git's resolved root must match the new directory before
each write. If it differs, stop and inspect the registration without retrying
checkout or deleting either directory. A matching branch alone is insufficient.

The helper creates the worktree with `--no-checkout`, seeds its **complete**
baseline index with `read-tree`, applies literal sparse paths without a sparse
index, and materializes the selection. It then checks the index against the
baseline and the working files independently. A path-limited checkout alone
can leave an incomplete index and stage every unselected baseline file as a
deletion. Sparse configuration success does not prove files were materialized.

Because `git_prepare_sparse_worktree.py` uses non-cone literal sparse patterns,
ordinary non-dotfile root files (such as `CHANGELOG.md` or `package.json`) are not
materialized automatically the way cone mode does; include every root file you
will edit or that repository hooks read in the initial `--path` list using
repository-relative paths **without** a leading slash (for example,
`--path package.json` — `init` refuses leading `/` paths). By contrast, small
(≤ 256 KiB), non-LFS tracked regular root dotfiles (such as `.gitattributes`,
`.lfsconfig`, `.gitignore`, and repository-root policy/hook dotfiles, excluding
dot-directories like `.github/`, symlinks, and LFS pointers) **are** materialized
automatically by `init` and reported in `root_dotfiles` so Git LFS filter
attributes, ignore rules, and pre-commit policy hooks work identically to a full
checkout without authorizing edits to them (`verify` still refuses any change
outside `--allow-path`). If you later add a single root file manually with
`git sparse-checkout add`, prefix it with a leading slash (for example,
`/CHANGELOG.md`) so Git matches only that root path instead of matching
same-named files in subdirectories, and in `zsh` pipe multi-line path lists
through `xargs` or `--stdin` instead of unquoted `$VAR` expansion (which `zsh`
passes as one newline-joined argument).

For an LFS-bearing repository, a linked worktree shares the registered repository's common Git directory and LFS object storage; an independent clone has a separate store. Prefer the linked worktree when publication or verification requires existing LFS objects. Do not bulk-copy a large `.git/lfs/objects` tree as a setup shortcut: check `df` first and preserve the existing store identity. Missing LFS objects remain an environment gap, not permission to disable smudge or bypass the owning audit.

For a pointer-only LFS repository whose shared `.git/config` keeps `--skip` filters (`filter.lfs.process`, `filter.lfs.smudge`) and `lfs.fetchexclude = *` to avoid bulk media hydration across concurrent sessions, do not edit shared `.git/config` when a single push or publication hook requires standard LFS filter semantics — editing shared config re-enables smudge downloads for every parallel worktree. Instead scope standard LFS filter values strictly to that single Git invocation via environment config overrides (`GIT_CONFIG_COUNT=3 GIT_CONFIG_KEY_0=filter.lfs.process GIT_CONFIG_VALUE_0='git-lfs filter-process' GIT_CONFIG_KEY_1=filter.lfs.smudge GIT_CONFIG_VALUE_1='git-lfs smudge -- %f' GIT_CONFIG_KEY_2=lfs.fetchexclude GIT_CONFIG_VALUE_2='' git -C <worktree> push ...`), leaving shared `.git/config` untouched.

New files authored inside an owned directory are not automatically added to a
literal sparse-checkout definition. Ordinary `git add -- <new-file>` can refuse
them with “matched paths ... outside of your sparse-checkout definition.” For
those exact task-owned new files, use `git add --sparse -- <new-file>`; this
updates the index without widening the working-tree selection. Then run the same
complete-index and scope verification below. Do not disable sparse checkout or
restage unselected baseline paths to work around the refusal.

After staging explicit owned paths, run the read-only scope check before the
repository's normal staged-diff inspection and commit:

```bash
python3 "<git-safety-net-dir>/scripts/git_prepare_sparse_worktree.py" verify \
  --repo "<persistent-task-parent>/sparse task" --base <full-commit-id> \
  --allow-path "<exact-owned-file>"
```

Repeat `--allow-path` for each authorized file or directory. It accepts changes
and deletions inside that literal scope and rejects changes outside it; a parent
directory authorizes all its descendants. Omit it to require a clean baseline.
After committing, pass the new `HEAD` commit SHA (not the pre-commit branch
base) to `--base`: the check refuses a moved HEAD (`HEAD moved from --base`),
missing/empty index or unresolved entries. JSON reports counts and bounded
records per change category. Exit 0 means verified, 1 means refused,
and 2 means an argument, filesystem or Git failure; read the reason in either
failure case.

Initialization refuses an existing destination or branch, preserving staged and
unstaged work. Verification never repairs an index. If initialization fails after
creating a worktree, keep that exact path and failure output for inspection;
do not rerun `read-tree` on it. Preserve any authored files and use a new named
worktree, or enter the recovery procedure matching the observed state. Neither
command removes a worktree, bypasses hooks or supplies deletion authority.
If a later hook reports a missing dependency, preserve the task worktree and
return to repository setup to extend its sparse selection with that exact tracked
dependency. Do not rerun initialization or replace the index to address missing files.

If the sparse worktree will run tests, typecheck or a build, include the tracked
consumer configuration in the initial `--path` set: root test/build config,
package-local setup files, fixture manifests and any tracked files those entrypoints
read. A collection failure caused by a missing config or setup file is an environment
gap, not evidence that the code fails. The repository setup owner extends the existing
selection by unioning the exact tracked paths with
`git sparse-checkout set --no-cone --no-sparse-index --stdin`, preserving the complete
index. Rerun `git_prepare_sparse_worktree.py verify` with only the paths this task is
actually authorized to change; omit `--allow-path` when there is no owned change. Adding
a selected config/dependency does not itself authorize editing it. Confirm each added
dependency exists with `test -f` or an equivalent bounded check, then rerun the same
consumer. Do not rerun `init` or replace the index. Ignored `node_modules` and local-only
assets are not copied by a worktree, so use the repository's normal install/workspace path
and verify the package-level dependency location before treating module resolution as a
defect.

## Shared checkout and concurrent sessions: one writer

**Failure mode:** separate sessions edit different files and assume they are independent, but they
share the checkout's current branch and index. One session can switch the branch under another;
one bare commit snapshots every staged entry, including another session's work or a phantom `D`
left by an index-bypassing commit. File ownership alone cannot close that race.

**Prevention:** one physical checkout has one writer. Parallel agents or sibling sessions may do
read-only investigation, but they do not mutate files, refs, index, stash, or working-tree state.
Writer ownership comes from the repository's existing task/coordination system. If that authority
is unavailable, another writer is active, or foreign dirty paths cannot be attributed, stop the
write path; do not create a branch, stash the tree, or "just stage your files" as a workaround.

When you hold write ownership, keep the stage-to-commit interval bounded and inspect the complete
index, not merely the paths you just added:

```bash
git -C <absolute-repo> branch --show-current
git -C <absolute-repo> add -- <exact-path-1> <exact-path-2>
git -C <absolute-repo> diff --cached --name-status
git -C <absolute-repo> diff --cached --stat
git -C <absolute-repo> commit -m "<message>"
```

Every staged status letter must match the intended change. In particular, an unfamiliar `D` is a
stop signal, not a harmless leftover. Follow the repository's contribution policy for push/PR;
this prevention Skill does not widen push or merge authority.

Prefer a WIP commit and early remote copy to stash juggling. Do not rewrite an existing narrow
stash exception as an absolute prohibition: if the current contract permits it, only the single
writer may use its exact absolute-repository and explicit-file form, such as
`git -C <absolute-repo> stash push [options] -- <exact-file>...`. An unscoped stash remains invalid.

**Finding the actual writer beats guessing a session by name.** A name-based guess gets a false
"not me" from the wrong session while the real writer keeps appending, and the shared file keeps
changing under you either way. Get process evidence first:

```bash
lsof -- <path>                        # or: fuser <path> — PID(s) currently holding the file open
ps -o pid=,ppid=,command= -p <pid>    # this pid + its ppid; rerun on the ppid to climb
```

A PID found this way still needs walking: follow `ps`'s parent chain past any short-lived shell or
write call to the process that actually owns the session, then reach that owner through whatever
session-addressing mechanism the current host provides — never guess an address from a directory,
branch, or task label. A fast writer that opens, writes, and closes per line can leave no open
handle even while the file keeps growing; watch size or `mtime` still advancing before concluding
no one is writing. But the probes share no empty shape, so read them apart. `lsof` exits 1
with empty stdout both when nothing holds the file and when the path is wrong — only stderr
separates them, and a `status error on <path>: No such file or directory` means the path itself is
wrong (fix the path first; a nonexistent path has no size or `mtime` to watch and was never a
writer check at all). `fuser`'s shape is the opposite trap: it exits 0 whether or not anyone holds the file, so its
exit code cannot answer the writer question the way `lsof`'s exit 1 does. It also splits its
answer across streams differently by platform — on macOS the PID goes to stdout while the `path: `
echo goes to stderr, whereas Linux prints `path: <pids>` together on stdout — so "the output is
empty" is not a portable criterion and the probes must not share one. Decide a writer by
whether a PID is present: on macOS that is a non-empty `$(fuser <path>)` (stdout carries the PID,
and nothing when no one holds it); on Linux it is a PID after the colon. Never read the `path: `
echo as a writer — under a `2>&1` capture it lands on stdout and reads as output when there is
none, putting the false positive on the dangerous side. Like `lsof`, a wrong path is not "no
writer": a non-zero exit or a `does not exist` on stderr means the path itself is wrong — fix the
path before reading it for a writer. No process found and the
file has stopped moving: report the gap, do not mutate, and stay read-only rather than inventing a
session to ask — the same stop-the-write-path default as above.

This shared-file writer probe and the clone/worktree occupancy probes in
`references/merge_verification.md` keep the same read-only, stop-on-any-genuine-writer rule;
change the criterion in one, change it in the others.

## Stash-free temporary preservation for a shared checkout

Use this standard path only after the WIP owner has explicitly authorized the temporary
move and returned the checkout to you. It applies when the repository's hard gate blocks
`git stash` and the specific authorized operation genuinely requires a clean worktree. It
is not a bypass for stash/reset/clean gates. Unknown or disputed ownership means stop.
Coordinate parent and child/background writers separately; a parent's release does not
cover a child writer, or vice versa. Do not use this for a UAT sync that already accepts a
dirty worktree. If the authorized operation must move `HEAD` or change the original branch
(for example, fast-forwarding a dirty `main`), stop and use an independent worktree instead;
this recipe only covers operations that preserve the original branch and `HEAD`.

Every success and failure exit must attempt WIP restoration before reporting the result.
Restore only while the original branch/`HEAD` and the recorded clean index still match; if
the operation changed that baseline, retain all artifacts and stop rather than overwriting
the new state. Diff hashes prove patch-stream identity, not worktree byte identity: record
and compare per-file SHA-256 values as well.

The executable canonical path is `scripts/git_preserve_shared_wip.py`. It implements the
restore trap, stage tracking, hidden-index-state rejection, patch preflight, untracked
preservation, and final byte verification; the shell blocks below explain its contract and
must not be replaced with an ad-hoc trap.

```bash
python3 <git-safety-net-root>/scripts/git_preserve_shared_wip.py \
  --repo <absolute-checkout> \
  --backup <new-repo-external-directory> \
  -- <same-HEAD-operation-command> [args...]
```

The wrapper refuses `main`, detached HEAD, intent-to-add, assume-unchanged, skip-worktree,
submodules, clean/smudge filters, and unsupported path types before mutation. It returns
the operation's exit code after successful restoration, or `125` when restoration fails and
the backup must be retained. Regression coverage lives in
`tests/test_git_preserve_shared_wip.py` (success, operation failure, hidden index state,
intent-to-add, staged-new/rename, restore collision, and HEAD move).

### 1. Freeze authority, baselines, and per-file hashes

Hold exclusive writer ownership through restoration. Use a new empty backup directory
outside the repository and every checkout involved; refuse to reuse a non-empty directory.
Run the blocks with `set -e` or stop immediately on any nonzero exit. Before freezing, reject
intent-to-add (`git status --porcelain=v2` shows `1 .A ...`) and any `git ls-files -v` entry
tagged `S` or lowercase; those states can hide physical worktree bytes from `status`/`diff`.
The executable wrapper performs these checks automatically.

```bash
repo=<absolute-checkout>
backup=<new-repo-external-directory>

git -C "$repo" branch --show-current > "$backup/branch.before"
git -C "$repo" rev-parse HEAD > "$backup/head.before"
git -C "$repo" write-tree > "$backup/index-tree.before"
git -C "$repo" ls-files --stage -z | shasum -a 256 | awk '{print $1}' \
  > "$backup/index-sha256.before"
git -C "$repo" status --porcelain=v1 -z --untracked-files=all > "$backup/status.before.z"

git -C "$repo" diff --name-only -z --no-renames > "$backup/unstaged.paths.z"
git -C "$repo" diff --cached --name-only -z --no-renames > "$backup/staged.paths.z"
git -C "$repo" ls-files --others --exclude-standard -z > "$backup/untracked.paths.z"
cat "$backup/unstaged.paths.z" "$backup/staged.paths.z" "$backup/untracked.paths.z" \
  > "$backup/all.paths.z"
```

`--no-renames` keeps both sides of a rename in the hash set. Hash regular-file bytes,
symlink targets, and missing paths explicitly; stop on any other path type.

```bash
digest_path() {
  p=$1
  if [ -L "$p" ]; then
    printf 'symlink:'
    readlink "$p" | shasum -a 256 | awk '{print $1}'
  elif [ -f "$p" ]; then
    printf 'file:'
    shasum -a 256 "$p" | awk '{print $1}'
  elif [ ! -e "$p" ]; then
    printf 'missing:-'
  else
    printf 'unsupported path type: %s\n' "$p" >&2
    return 1
  fi
}

write_manifest() {
  out=$1
  : > "$out"
  while IFS= read -r -d '' p; do
    digest=$(digest_path "$repo/$p") || exit 1
    printf '%s\0%s\n' "$p" "$digest" >> "$out"
  done < "$backup/all.paths.z"
}

write_manifest "$backup/worktree-sha256.before"
```

### 2. Export patches and preflight both directions

Export staged and unstaged binary diffs separately and record their SHA-256 values. Guard
every check and apply with a non-empty test; an empty patch is a valid preserved state and
must be skipped, not passed to `git apply`.

```bash
git -C "$repo" diff --cached --binary --full-index --no-ext-diff --no-textconv --no-color \
  > "$backup/staged.patch"
git -C "$repo" diff --binary --full-index --no-ext-diff --no-textconv --no-color \
  > "$backup/unstaged.patch"
shasum -a 256 "$backup/staged.patch" "$backup/unstaged.patch" > "$backup/SHA256SUMS"

if [ -s "$backup/staged.patch" ]; then
  check_index="$backup/staged-check.index"
  rm -f "$check_index"
  GIT_INDEX_FILE="$check_index" git -C "$repo" read-tree HEAD
  GIT_INDEX_FILE="$check_index" git -C "$repo" apply --check --cached "$backup/staged.patch"
  rm -f "$check_index"
  git -C "$repo" apply --check -R --cached "$backup/staged.patch"
fi
if [ -s "$backup/unstaged.patch" ]; then
  check_index="$backup/unstaged-check.index"
  rm -f "$check_index"
  GIT_INDEX_FILE="$check_index" git -C "$repo" read-tree "$(git -C "$repo" write-tree)"
  GIT_INDEX_FILE="$check_index" git -C "$repo" apply --check --cached "$backup/unstaged.patch"
  rm -f "$check_index"
  git -C "$repo" apply --check -R "$backup/unstaged.patch"
fi
```

The forward staged check uses a temporary index seeded from `HEAD`; the forward unstaged
check uses one seeded from the original index tree. The reverse checks run against the
current dirty index/worktree. A failed preflight leaves the real index and worktree
untouched; keep the artifacts and stop.

### 3. Install the always-restore exit path before mutating

`git_preserve_shared_wip.py` installs its restore path in a Python `finally` block before
**Move untracked files out, then clear tracked WIP**, so operation success, operation failure,
and failure during preservation itself all attempt restoration first. Before mutation it copies
the worktree index and every changed tracked path (file bytes, symlink target, or missing state)
to the external backup. Restoration is snapshot-based and idempotent; it does not blindly replay
patches from an unknown intermediate state. Its executable checks are:

1. Re-read branch and `HEAD` and require the recorded originals. When a clean baseline was
   recorded, require tracked worktree/index cleanliness before restoring over the operation result.
2. Restore changed tracked paths from their byte snapshots and restore the original index file;
   patches remain evidence and preflight inputs, not the recovery mechanism.
3. Attempt untracked restoration independently, even when tracked restoration fails. Never overwrite
   a path created by the operation; retain the backup and report the collision.
4. Re-check the original branch/`HEAD`, original index tree and original index-entry hash.
5. Regenerate the per-file worktree manifest and require byte equality with the pre-operation
   manifest. Regenerate both diffs with the same flags and require SHA-256 and `cmp` equality.
6. Preserve and report both the original preservation/operation error and any restore error. Return
   the operation's exit code only after restoration verifies; return `125` when restoration fails.

The regression suite injects failures before and after staged reversal, before unstaged reversal,
and during tracked restoration; each case must restore the original WIP or retain the backup while
still attempting the independent untracked restore.

### 4. Move untracked files out, then clear tracked WIP

Move only the enumerated untracked regular files and symlinks. Hash before and after each
move and retain the NUL-safe path list for restoration. Stop on unsafe paths, unsupported
file types, hash mismatch, or any path that was not explicitly authorized.

```bash
: > "$backup/untracked.move.log"
while IFS= read -r -d '' p; do
  case "$p" in
    /*|..|../*|*/../*|*/..) printf 'unsafe untracked path: %s\n' "$p" >&2; exit 1 ;;
  esac
  if [ ! -L "$repo/$p" ] && [ ! -f "$repo/$p" ]; then
    printf 'unsupported untracked path type: %s\n' "$p" >&2
    exit 1
  fi
  mkdir -p "$backup/untracked/$(dirname "$p")"
  before=$(digest_path "$repo/$p")
  mv "$repo/$p" "$backup/untracked/$p"
  after=$(digest_path "$backup/untracked/$p")
  test "$before" = "$after"
  printf '%s\0%s\0%s\0' "$p" "$before" "$after" >> "$backup/untracked.move.log"
done < "$backup/untracked.paths.z"
```

Reverse the unstaged patch first, touching only the working tree. Refresh Git's index stat
cache, then reverse the staged patch against both index and working tree. The status refresh
is load-bearing: without it, `git apply --index` can report `does not match index` immediately
after the worktree-only reversal.

```bash
if [ -s "$backup/unstaged.patch" ]; then
  git -C "$repo" apply -R "$backup/unstaged.patch"
fi
git -C "$repo" status --porcelain=v1 --untracked-files=no > /dev/null
if [ -s "$backup/staged.patch" ]; then
  git -C "$repo" apply --check -R --index "$backup/staged.patch"
  git -C "$repo" apply -R --index "$backup/staged.patch"
fi

git -C "$repo" diff --quiet
git -C "$repo" diff --cached --quiet
test -z "$(git -C "$repo" status --porcelain=v1 --untracked-files=all)"

git -C "$repo" write-tree > "$backup/index-tree.clean"
git -C "$repo" ls-files --stage -z | shasum -a 256 | awk '{print $1}' \
  > "$backup/index-sha256.clean"
```

Run only the authorized same-`HEAD` operation now. The exit trap restores WIP on success or
failure. If the operation moves `HEAD`, changes the branch, changes the clean index, or
creates a colliding untracked path, the baseline/no-overwrite gate stops restoration and
preserves the evidence for explicit reconciliation.

### 5. Verify restored bytes, index, and patch streams

After the restore path completes, require all of the following:

```bash
test "$(git -C "$repo" branch --show-current)" = "$(cat "$backup/branch.before")"
test "$(git -C "$repo" rev-parse HEAD)" = "$(cat "$backup/head.before")"
test "$(git -C "$repo" write-tree)" = "$(cat "$backup/index-tree.before")"
test "$(git -C "$repo" ls-files --stage -z | shasum -a 256 | awk '{print $1}')" \
  = "$(cat "$backup/index-sha256.before")"

write_manifest "$backup/worktree-sha256.after"
cmp "$backup/worktree-sha256.before" "$backup/worktree-sha256.after"

git -C "$repo" diff --cached --binary --full-index --no-ext-diff --no-textconv --no-color \
  > "$backup/staged.restored.patch"
git -C "$repo" diff --binary --full-index --no-ext-diff --no-textconv --no-color \
  > "$backup/unstaged.restored.patch"
shasum -a 256 "$backup/staged.restored.patch" "$backup/unstaged.restored.patch"
cmp "$backup/staged.patch" "$backup/staged.restored.patch"
cmp "$backup/unstaged.patch" "$backup/unstaged.restored.patch"
git -C "$repo" status --porcelain=v1 -z --untracked-files=all > "$backup/status.after.z"
cmp "$backup/status.before.z" "$backup/status.after.z"
```

The per-file manifest is the worktree byte proof; diff hashes alone are insufficient. Retire
the backup only after every check passes and cleanup of that exact task-owned artifact is
separately authorized. Ignored files, submodule-private state, and pre-clean-filter physical
bytes are outside this recipe and need separate preservation or proof that the operation
leaves them untouched.

## Exact-SHA handoff and scoped completion

A branch name is a routing label, not a frozen deliverable. The writer can add another commit after
handoff, and linked worktrees share that ref. A later `merge <topic>` may therefore merge bytes the
integrator never reviewed.

Freeze and read back the handoff:

```bash
topic_branch=$(git -C <absolute-repo> branch --show-current)
topic_sha=$(git -C <absolute-repo> rev-parse HEAD)
remote_sha=$(git -C <absolute-repo> ls-remote origin "refs/heads/$topic_branch" | awk 'NR == 1 {print $1}')
test -n "$remote_sha" && test "$topic_sha" = "$remote_sha"
```

Report the absolute checkout path, branch, and `topic_sha`. Immediately before the merge, the
integrator must re-read the intended remote tip and require it to equal `topic_sha`. A direct merge
names the frozen object, not the branch:

```bash
current_remote_sha=$(git -C <absolute-repo> ls-remote origin "refs/heads/$topic_branch" | awk 'NR == 1 {print $1}')
test -n "$current_remote_sha" && test "$current_remote_sha" = "$topic_sha"
git -C <absolute-repo> merge "$topic_sha"
```

For a hosted PR, use the platform's expected-head-SHA precondition when it exists. Otherwise make a
fresh hosted head-SHA readback the immediately preceding step and abort instead of merging if it no
longer equals `topic_sha`. A moved ref means "handoff expired," not "take whatever is newest."

Before handoff, send the current writer and integrator the exact owned and overlapping paths, the
base SHA, the existing commit or PR, and the condition and time for releasing the write window.
For a conflict, compare the index and disk with fresh upstream using the
[dirty-path classification](../SKILL.md#outcome-contract--keep-the-safety-net-subordinate-to-the-users-job).
Ask the actual writer to reconcile overlapping WIP or transfer a bounded window. Keep the contested
checkout read-only while another writer owns it. Advance independent authorized work and resume the
overlap in the agreed order. Track an externally blocked action with an owner, carrier, resumption
signal and recheck time.

Completion requires all of these, never an OR between them:

1. every session-owned tracked and untracked byte is present in the handed-off commit;
2. the exact commit is present on the intended remote, proven by independent readback;
3. every residual path in the checkout is enumerated and attributed;
4. complete any retirement already required by the task's authority through Mode E, or report its
   exact blocker; leave unrelated and excluded resources untouched.

The claim is intentionally scoped. A checkout can remain dirty because an authorized automation
writer or another named owner left unrelated paths. That does not make the session incomplete, but
it forbids claiming the **whole repository** is clean or sweeping the residuals into this commit.
Resolve retirement authority through the [SKILL Outcome contract](../SKILL.md#outcome-contract--keep-the-safety-net-subordinate-to-the-users-job), then apply
[Mode E's evidence gates](../SKILL.md#mode-e--retire-worktrees-stashes-and-branches-safely).
For the final combined result, use the [scoped closeout checks](merge_verification.md#verify-a-scoped-delivery).

## Known automated writers are not session-owned WIP

**Failure mode:** an integration session checks that a scheduled writer is idle, then treats the
next few commands as exclusive. The job starts after the check and writes during stage, merge, or
final verification. A process snapshot is an observation, not a lock.

Do not stop, disable, or reconfigure an authorized job merely to make the generic Git routine easy;
that is a new operations decision. A scheduler that can write anywhere in this physical checkout is
still a writer even when its usual paths are disjoint from the current task. Before any Git mutation,
the project's existing coordination mechanism must prove it quiescent and transfer exclusive writer
ownership through commit and final readback. A process snapshot alone cannot do that. Then:

- read the project's owner contract for the generated paths;
- do not manually edit generated files or co-stage them with an unrelated task;
- when the current task explicitly owns one generated batch and exclusive ownership has transferred,
  stage only its exact paths, complete the Git operation, then re-read the working tree after handing
  ownership back because the next batch may already have arrived;
- if no existing mechanism can prove quiescence and transfer ownership, stay read-only, enumerate
  the residual paths, and report the gap rather than treating disjoint paths or an idle check as
  mutual exclusion;
- treat a new lock, lease, pause, or schedule change as a separately authorized design.

## Parallel / multi-branch work: commit before switching; exceptions follow current authority

**Failure mode:** the classic disaster is `git stash` → switch branch → work → `git stash` again →
rebase → switch back. Each `stash` that gets superseded or dropped orphans a commit; after a busy
session you can have dozens of dangling stash states that `git stash list` no longer shows, one
`gc` from gone. The root cause is always the same — **uncommitted work**: a stash that can be
dropped, or edits a `switch` strands.

**Prevention:** never carry uncommitted work across a branch switch. Commit each line of work to
its own branch *before* moving, and push that branch early — a committed, pushed branch cannot be
stashed away or stranded:

```bash
# instead of `git stash` before switching:
git switch -c <branch-for-this-work>              # a branch for this line of work
git add -- <the paths for THIS work>
git diff --cached --name-status                   # inspect the whole shared index
git diff --cached --stat
git commit -m "wip: ..."
git push -u origin <branch-for-this-work>         # early; re-push as you go
git switch <other-branch>                         # nothing left behind — no stash to drop
```

After sole-writer ownership has transferred to the integrator, bring the frozen work back wherever
it is needed **live in the working tree** by merging the reviewed SHA — not by fishing it out of a
stash or following a movable branch name:

```bash
git switch <target-branch>
git merge "$topic_sha"                            # exact reviewed object, not a movable ref
```

**Deliberately avoided here — shortcuts that cause the loss this skill exists to prevent:**

- **`git stash` + switch juggling** — orphans stashes (the failure mode above). Commit instead; a
  commit on a branch never silently disappears from `git stash list`.
- **Defaulting every concurrent session to `git worktree`** — a second checkout is one more place
  to leave work in and forget, it does **not** copy gitignored dependencies (`node_modules`,
  `.venv`), and it still shares refs/stashes/config/hooks. A shared checkout with one writer and
  disciplined *commit-then-switch* is safer unless current authority explicitly approves the named
  worktree exception described above.
- **`git clone --shared` as temporary isolation** — the clone's refs and object ownership split:
  `.git/objects/info/alternates` borrows objects from the source while the clone owns its refs.
  Git's official documentation warns that source maintenance can prune those borrowed objects and
  corrupt the clone. If a truly independent clone must survive, use `--dissociate` at creation or
  run `git repack -a` before relying on it; if it is temporary, retire it through
  `scripts/git_prepare_clone_retirement.sh` rather than inferring “no local objects = no work.”

The safety comes from **committing early**, not from a second checkout. When every
worktree/ref/tag/stash/dangler enumerated by the full audit is in evidence scope, confirm the state
with `scripts/git_loss_audit.sh`: unlike a raw branch-only log, it also inspects detached
linked-worktree HEADs and uncommitted files. Otherwise use only checkout/ref-scoped evidence and do
not make the full-repository claim.

## Push work-in-progress branches early

**Failure mode:** a commit that exists only on a local branch is the *only* thing a dead disk
actually loses. Everything on a remote is safe.

**Prevention:** the moment a WIP branch has a commit worth keeping, push it:

```bash
git push -u origin <wip-branch>
```

It doesn't need to be a PR — just a remote copy. Re-push as you go, then use
`scripts/git_loss_audit.sh` only when every surface it enumerates is in evidence scope; otherwise
verify the current branch against its exact remote ref and leave the broader state unclaimed.

When pushing is not yet authorized, an **unpushed commit whose worktree sits in a volatile
location** — `/private/tmp`, a temp jobs directory, anything a reboot or cleaner reaps — is the
same loss profile with a shorter fuse. Drop a targeted bundle into a stable repo-external
directory first (additive, needs no push authorization), then rebase/push from a calm position:

```bash
git bundle create <stable-backup-dir>/<branch>-<sha>.bundle origin/main..<branch>
git bundle list-heads <stable-backup-dir>/<branch>-<sha>.bundle   # prove it restores
```

## Confirm the branch before every commit

**Failure mode:** committing a fix onto the wrong feature branch (easy when juggling several, or
when an agent left you somewhere unexpected). The commit is then invisible to the PR it belongs
to, and gets deleted along with the wrong branch during cleanup.

**Prevention:** glance at the branch before committing:

```bash
git branch --show-current      # is this where this change belongs?
```

If you commit to the wrong branch anyway, it's recoverable: `git log` the SHA, then create a
preserving ref with `git branch correct-branch <sha>`. Leave removal from the wrong branch to Mode
E retirement under the authority definition in the SKILL Outcome contract; confirming up front is free.

## Confirm the branch before every checkout/switch on a shared tree

**Failure mode:** the mirror image of the commit case. You hold a minutes-old
`git worktree list` / `git status` snapshot saying the shared checkout is already on `main`,
and run `git checkout main` as a no-op. In between, a parallel session created its fix branch
there — your "no-op" switches the shared tree out from under its uncommitted work. The other
session's edits survive the switch (checkout carries them along), but the tree it was building
on is gone, and it may not notice until its next command fails or lands on the wrong base.

**Prevention:** the snapshot TTL is one tool call, not minutes. Re-read the branch immediately
before any command that moves HEAD (`checkout`, `switch`, `restore`, `reset`):

```bash
git branch --show-current      # re-read NOW; earlier output (even your own) is not evidence
```

If it shows a branch that is not yours, stop and route through the coordination channel
(see "Recover stranded work…" below for the other side of this pairing) — never run the
checkout anyway and never switch it back yourself; either one is a second writer deciding
unilaterally. And prefer commands that never move HEAD when they achieve the goal:
`git fetch`, `git pull --ff-only`, and `git show <ref>:<path>` need no checkout at all.

## Recover stranded work after a parallel session switched the shared tree

**Failure mode:** two agents share one working tree. While you were editing, a *parallel* session
ran `git switch` and moved the shared tree onto **its** feature branch — so your uncommitted changes
now sit on top of that branch, mixed with the other session's own uncommitted edits. You never
switched, so "commit before you switch" never got a chance to fire. A naive `git add -A && git
commit` here buries your work inside the other branch's PR (wrong attribution, wrong review) and can
sweep in their file; committing onto their branch also couples your change to their merge.

**Incident-only recovery:** do not run the sequence below while the other writer is active. First
use the repository's coordination system to quiesce that writer, freeze the observed dirty paths,
and transfer exclusive write ownership. If no such authority exists, stop with the evidence intact;
do not treat checkout plumbing as a concurrency loophole.

Once exclusive ownership is established, carry your uncommitted work onto a branch off the base,
commit only your paths, then put the tree back exactly where the other session left it:

```bash
# 1. See what the hijacked branch is, and prove YOUR files are safe to carry across the switch.
git rev-parse --abbrev-ref HEAD                     # you're on their branch, not main
git log --oneline origin/main..HEAD                 # their extra commits — confirm they're unrelated
git diff --quiet origin/main HEAD -- <your-file>    # exit 0 = your file is byte-identical on both
                                                    #   bases, so your edit carries with NO conflict

# 2. Create your branch off the base; the uncommitted edits ride along (no stash, no worktree).
git checkout origin/main -b fix/your-work

# 3. Commit ONLY your explicit paths — never `git add -A`; the other session's file is still here.
git add <your-path-1> <your-path-2>
git diff --cached --name-only                        # verify: only yours, not their file
git commit -m "…"                                    # freeze/push this SHA; never merge the branch name

# 4. Restore the other session's state before handing write ownership back.
git checkout <their-branch>                           # their uncommitted file carries back untouched
```

**Why this and not the alternatives:** `git stash` to move your edits risks the orphaned-stash loss
this skill exists to prevent; a `git worktree` won't have your gitignored deps. Step 1's `git diff
--quiet` is the load-bearing safety check — it proves your files are identical between the hijacked
branch's tip and the base, which is exactly the condition under which `checkout … -b` carries your
uncommitted edits with no conflict (if it reports a difference, stop and resolve it deliberately
rather than forcing the switch). Step 4 is correctness, not just courtesy: the parallel session
expects to find its own branch checked out with its work intact, exactly as it left it.
Branch deletion is not part of this recovery; it runs through Mode E's evidence gates, with
authority resolved per the authority definition in the SKILL Outcome contract.
After Step 3, return to **Exact-SHA handoff and scoped completion** above: record the commit as
`topic_sha`, push and read back that exact object, use `git merge "$topic_sha"` for a direct merge,
and require the hosted expected-head-SHA gate (or immediately preceding hosted head readback) for a
PR merge. Any branch-tip drift expires the handoff.

## A foreign commit adopted onto your branch (the inverse case)

**Failure mode:** the mirror image of the section above. There, a parallel session moved the shared
tree and *your uncommitted work* ended up on *their* branch. Here *their commit* ends up in *your
branch's history*: you created a topic branch in a shared checkout, a sibling session committed while
`HEAD` was still on it, and that commit is now a parent of yours. Open a PR and it ships their
in-progress work under your name and your review.

**Why the usual checks miss it.** Every branch-level instrument this skill already tells you to run
reports correctly, and reports green:

| Check | What it says | Why it cannot see this |
|---|---|---|
| `git branch --show-current` | your branch | it *is* your branch — that was never the problem |
| `git status` | clean | their work was committed, so it left the working tree |
| `git diff --cached --name-status` | only your paths | their work left the index too, at commit time |

The foreign commit appears only in the branch's **cumulative range against the base you branched
from** — a comparison none of the above makes. This step is read-only and carries no ownership
precondition:

```bash
base=<the base SHA you recorded when you created the branch>
git rev-parse --verify "$base^{commit}"   # must print a SHA, or everything below is meaningless
git log  --oneline "$base"..HEAD          # every commit here must be yours
git diff --name-only "$base" HEAD         # every path here must be yours
```

Two things this check cannot do for you. If `$base` is **empty** — an unset variable, or a command
substitution that failed — `"$base"..HEAD` degenerates to `HEAD..HEAD`: the `git log` prints nothing
and exits 0, which is exactly what "clean" looks like. A non-empty base that does not resolve is a
different and safer case: it aborts with `fatal: Invalid revision range` at exit 128. Both are
caught by the verify line above, but only the empty one is silent, and silence is what gets missed. And **Git cannot tell you
which commits are yours**: a shared checkout gives both sessions the same author and committer
identity, so no `--author` filter separates them. The answer comes from the SHAs you recorded as you
committed, which is the second reason to record as you go. If you cannot say with certainty which
commits are yours, stop and ask rather than proceed — every step below deletes a commit.

**Record the base SHA at branch creation.** `git merge-base origin/main HEAD` recovers it only from
a *cached* remote ref, and refreshing that cache is a fetch — which **Shared checkout and concurrent
sessions: one writer** and Mode C both gate on exclusive ownership. A stale base widens the range,
which is the safe direction for detection but the dangerous one for the rebase that may follow, and
it is precisely the moment you cannot fetch to fix it. Recording one SHA at the start costs nothing
and removes the dependency.

Run the comparison before every push and before opening any PR from a shared checkout. The signal
that reaches you by accident is a repo validator or CI job reporting a wider blast radius than you
worked on — "2 components changed" when you touched 1. Treat that as this failure mode until proven
otherwise.

**Repair is governed by the rules that already exist here — do not shortcut them.** Finding a
foreign commit is itself evidence that another writer was in this checkout, so the first obligation
is the standing one: stop, and use the repository's coordination system to quiesce that writer and
transfer exclusive ownership. If no such authority exists, stop with the evidence intact and report
it. Nothing below is a concurrency loophole.

Once you are the sole writer, the repair is a history rewrite of your own branch — `git rebase
--onto` checks out the branch it rewrites, so it is checkout-relative mutation — and it runs the
existing sequence in order:

1. **Audit before rebase / branch-delete** (below): select and run the applicable evidence path.
   Local-only commits and dirty authorized worktrees must be preserved before the destructive step.
2. **Snapshot before any history rewrite** (below): `git branch backup/pre-rewrite <your-branch>`.
   This ref points at *your* tip and is what makes the rebase reversible. Nothing else does — after
   `git rebase --onto` your pre-rebase tip is reachable through the reflog only (measured: zero refs
   contain it).
3. **Preserve their commit** — a separate obligation needing its own ref, because the backup above
   points at your tip and the rebase drops *their* commit from your branch:
   ```bash
   git branch rescue/foreign-<short-sha> <foreign-sha>
   ```
   If this exits 128 with `a branch named ... already exists`, do not shrug it off and continue:
   confirm the existing ref points at the same object (`git rev-parse rescue/foreign-<short-sha>`)
   before treating this step as done. A same-named ref at a *different* object means someone else's
   repair is already in flight.
4. **Rebase onto the foreign commit's parent — not onto the base.** `git rebase --onto X Y branch`
   replays `Y..branch`, so `--onto "$base" <foreign-sha>` discards **everything before the foreign
   commit, including your own earlier commits**, and reports success with exit 0. That is only
   harmless when the foreign commit happens to be the first commit after the base. The general form
   drops exactly one commit and keeps yours on both sides of it:
   ```bash
   git rebase --onto "<foreign-sha>^" "<foreign-sha>" <your-branch>
   ```
   Measured on a branch whose history was `A(yours) → F(foreign) → C(yours)`: the `--onto "$base"`
   form left only `C` and silently dropped `A`; the form above kept `A` and `C` and dropped only `F`.
   Bounds: it removes **one non-merge commit**. For several foreign commits, or one that is a merge,
   stop and drop them explicitly through an interactive rebase, re-reading this list first.
   The tree must be clean before you start. If it is not, `git rebase` refuses with
   `error: cannot rebase: You have unstaged changes. / Please commit or stash them.` — and note that
   the second half of Git's own suggestion is the unscoped stash this skill forbids. The correct
   response is that you are not the sole writer yet: go back to the ownership step.
   With `rebase.autoStash` enabled the refusal never happens, and that is worse (measured): the
   rebase silently stashes whatever a sibling session left uncommitted, and if it then **stops on a
   conflict**, their files are gone from the working tree while `git stash list` shows **nothing** —
   an autostash is not a stash entry, so the first check anyone runs comes back empty. Their work is
   at `.git/rebase-merge/autostash`, and in the single `Created autostash: <sha>` line already
   printed. `git rebase --abort` restores it, but only if someone knows to look.
5. **Re-run the detection.** The repair is not verified by the rebase's exit code:
   ```bash
   git log  --oneline "$base"..<your-branch>    # every commit yours — and your earlier ones still here
   git diff --name-only "$base" <your-branch>   # every path yours
   ```
   Check for both failures at once: the foreign commit gone, *and* nothing of yours gone with it.
6. **If the branch was already pushed** — which the incident above describes, since the foreign work
   reached a PR — the rewrite makes your local branch diverge and the next `git push` is rejected
   with `Updates were rejected because the tip of your current branch is behind`. Do not resolve that
   here: force-updating a published ref is governed by **Destructive-operation safety (reset /
   force-push / rewrite)** in [recovery_playbook.md](recovery_playbook.md), which requires
   `--force-with-lease` over `--force`. Anyone else who fetched that branch also needs telling.
7. **Retiring either ref is a Mode E action** under Mode C evidence — the same standard this skill
   applies to every other preserving ref it tells you to create, and no weaker. Do not delete
   `rescue/foreign-<short-sha>` on a heuristic. Note that if step 4 was run in the discarding form, *your* own
   commits are anchored only by the preserving refs — `backup/pre-rewrite` from step 2 and, for
   anything before the foreign commit, `rescue/foreign-<short-sha>` from step 3. Neither is
   retirable until step 5 has passed.

**Why the obvious "did their work survive?" probes mislead.** These are worth knowing before you
reach Mode C, because both look authoritative and both were measured returning the wrong answer on
a real commit whose work had definitively shipped:

- **"No ref contains it" does *not* prove the work is unique.** `git for-each-ref --contains <sha>`
  (or `git branch -a --contains <sha>`) reports **zero** refs for a commit that already merged,
  because a **squash or rebase merge re-writes it under a new SHA** — the original object survives
  only as an unreachable dangler while its content sits in the integration branch. Note that you can no
  longer observe that zero once this procedure is under way: the foreign commit is an ancestor of
  your pre-rebase tip, so **both** preserving refs contain it — `backup/pre-rewrite` from step 2 as
  well as `rescue/foreign-<short-sha>` from step 3 — and the count rises by one at each (measured in step
  order). Exclude both, or the reading is about refs you created a minute ago:
  ```bash
  git for-each-ref --contains <sha> --format='%(refname)' | grep -vE '^refs/heads/(rescue|backup)/'
  ```
  Read the *output*, not the exit code: when the filter removes everything, the pipeline exits 1
  with empty stdout — which is the answer "no external ref contains it", not a failure. Under
  `set -e` or `pipefail` that exit aborts the script instead.
- **Hash-equality comparison of whole files against the integration branch does not prove it
  either.** Hashing `git show <sha>:<path>` against `git show origin/main:<path>` reports
  "different" for every file as soon as the branch moves on; any later commit touching the same
  files is enough. Measured: all five files differed while the work was fully present. (This is not
  the superset-style same-file supersession check in Mode E rung 3, which compares content coverage
  rather than equality.)
- **A string the commit added, grepped against the integration branch, does answer** — with the
  control line that makes it an instrument rather than a guess:
  ```bash
  git show origin/main:<path> >/dev/null   # must succeed first: 128 here means the path moved, and
                                           # then BOTH greps below return 0 and the control passes
  git show <sha> -- <path> | grep '^+' | grep -v '^+++'   # read these; pick one distinctive line
  needle='<that phrase WITHOUT its leading + — diff output carries one, and grep -cF is literal>'
  git show origin/main:<path> | grep -cF "$needle"                  # >0 ⇒ the work is in main
  git show origin/main:<path> | grep -cF 'string-that-cannot-exist' # must be 0, or the probe is broken
  ```
  `origin/main` here is a cached ref. Staleness fails safe in this direction — you read 0, keep the
  rescue ref, and over-preserve — but the `>0` half is a positive verdict off a cache, so fetch
  first if you are the sole writer and can, and otherwise treat `>0` as provisional.
  Both leading-`+` and a renamed path produce the same false negative — 0 hits with the control line
  passing — so neither is caught by the control alone; that is what the first line and the `+` note
  are for. If the file was renamed or moved in the integration branch, this probe cannot answer:
  fall through to Mode E's rung 4 function/marker-level probe, which is
  built for exactly the absorbed-into-a-refactor case.
  Treat the result as an explanation of *why* an ancestry check disagreed, not as deletion
  authority: it reads one string in one file, while Mode C's trial merge is the check this skill
  records as right every time. If the work turns out to exist only on your branch, it was never
  yours to drop — keep the rescue ref, tell the other session where it is, and let them re-land it.

## Distinguish live WIP, a stale copy, and a published projection by diff direction

**Failure mode:** auditing a shared tree and treating every uncommitted path as live WIP —
so you either preserve stale copies forever, or (worse) hesitate to clean a path whose
content already shipped and now blocks a pull. The inverse error exists too: assuming an
untracked file is junk when it is actually the only copy of unshipped work.

**Prevention:** classify each uncommitted or untracked path against a freshly fetched base
before any preservation or cleanup decision, and read the diff *direction*:

```bash
git fetch origin
git diff origin/main -- <path>          # tracked: empty output = content already on main
git diff <(git show origin/main:<path>) <path>   # untracked: byte-compare against the base copy
```

- **Empty diff → published projection.** The content already landed (someone shipped it from
  elsewhere). After a byte-level confirmation the local copy is redundant — its removal loses
  nothing, but confirm first, because "looks identical" is not "is identical".
- **Additions relative to the base → live or stranded WIP.** Never classify it yourself:
  route through coordination, and before touching anything, **capture the diff to a
  repo-external file** (`git diff origin/main -- <path> > <backup-dir>/<name>.patch`). If a
  parallel session later switches the tree and destroys the edits, that patch is the only
  verbatim reconstruction source — uncommitted content exists in no ref, no reflog, no fsck.
- **Deletions relative to the base → a stale, older copy.** The tree simply predates the base;
  the "change" vanishes when the checkout advances. Nothing to preserve.

## Audit before rebase / branch-delete

**Failure mode:** deleting a branch or rebasing can orphan commits; if any were local-only, they
head toward gc.

**Prevention:** select the evidence path first (see recovery_playbook.md). With every
worktree/ref/tag/stash/dangler enumerated by the script in scope, run the full at-risk check:

```bash
scripts/git_loss_audit.sh
```

With an excluded worktree, do not run it; use the authorized checkout's scoped status/HEAD/remote
checks. Local-only commits or dirty/unavailable authorized worktrees must be preserved before the
destructive step, and excluded state remains explicitly unaudited.

## Anchor dangling heads before deleting bundle files

**Failure mode:** deleting bundle/backup artifacts can delete the only copy of commits and branch
identities. Measured 2026-10-21: one unplug bundle held head `f80d49d9` that was NOT-IN-MAIN with
zero carrying refs; across 53 bundles, 35 heads were dangling in the object store and 13 existed
*only* inside bundles. `gc.pruneExpire` defaults to 2 weeks and the audit day sat exactly on that
boundary — any `git gc --auto` plus the deletion would have permanently lost 2 small docs commits'
content, 13 commits' entire content, and 47 branch names. A confirmation step worded "confirm it
is archived elsewhere or explicitly abandoned" has no falsifiable criterion and degrades into the
executor's judgement — `cat-file` readability was nearly mistaken for "merged".

**Prevention (pure-additive, fully reversible):** enumerate every head the artifacts
carry, then run the checks below per head and anchor every unreachable one:

```bash
git cat-file -e <sha>                          # object exists in the store
git merge-base --is-ancestor <sha> origin/main # content already in main
git for-each-ref --contains <sha>              # a ref carries it
git update-ref refs/attic/<name> <sha>         # anchor; reversible via `git update-ref -d`
```

An empty `refs/attic/*` namespace means zero naming conflicts; main and worktrees are untouched.
For heads whose objects exist only inside a bundle, fetch from the bundle into `refs/attic/*`
*first* — deleting the bundle deletes the only copy. Anchor the same day when dangling objects sit
near the prune boundary, not "later". Note the squash-merge shape: 33/35 dangling heads were
tree-identical to a main commit, so anchoring preserves branch name + commit identity rather than
content; the remaining few hold unique content and are the ones that make skipping this step
unrecoverable. Every "confirm X before deletion" step in a retirement plan must name its exact
command and expected output.

## Audit every authorized worktree before retirement

**Failure mode:** checking `git status` in the primary checkout and assuming a linked worktree is
also clean. The linked checkout may hold untracked files or a detached commit that no branch names.

**Prevention:** for the selected authorized linked path, follow
[Worktree retirement](merge_verification.md#worktree-retirement--prove-the-checkout-is-disposable-before-removal).
Select recovery material through that procedure's
[Preservation before retirement](merge_verification.md#preservation-before-retirement).

## Snapshot before any history rewrite

**Failure mode:** `rebase`, `reset --hard`, `filter-repo`, and interactive-rebase mistakes abandon
the pre-rewrite commits.

**Prevention:** a throwaway backup branch makes the whole operation reversible:

```bash
git branch backup/pre-rewrite      # points at the current tip; retire later through Mode E
```

If the rewrite goes wrong, `git reset --hard backup/pre-rewrite` restores it exactly.

## Version / lockfile collisions between parallel branches

**Failure mode:** two branches developed in parallel both bump the *same* shared file to the *same*
new value (a package version, a manifest version, a lockfile hash). They merge without a Git
conflict (both wrote the same line), but the second feature now ships under a version number the
first already used — so consumers that pin/refresh by version never see the second change.

**Prevention:** before bumping a shared version, check the base's current value, and bump *above*
whatever is already there:

```bash
git fetch origin --quiet
git show origin/main:<manifest>     # what version is main ALREADY at? bump to strictly higher
```

**Why a version-bump checker can pass on both branches and still let this collision through:**
once the first branch merges, the second branch's diff against the base it *originally* branched
from still looks like a valid strictly-greater bump — its checker run is comparing against a base
that predates the first branch's merge. Git itself does not flag the eventual merge as a conflict
either: both branches wrote the identical new value, so the merge trivially resolves to that same
value with no conflict marker anywhere. The collision only becomes visible to a check that compares
against the *current* base — run **after** the first branch has landed — so a checker result cached
from before that point is not evidence the second branch is still safe to merge. Re-run the version
check against the refreshed base every time a branch resyncs onto it, not just once at PR-open time.

If a collision already merged, fix it by bumping again above the collided value and re-releasing.

## A whole-file gate cannot tell "my bump is too low" from "my branch is behind"

**Failure mode:** the gate above compares *the whole shared file's current state* against the base,
not this branch's diff. So every entry someone else bumped on the base since you branched becomes a
finding against you — your copy of the file still holds the older values, and from the base's point
of view that reads as a rollback. Worse, the message such a gate prints is usually worded for the
*other* cause it was built to catch: a stale-checkout whole-file write that really did undo someone
else's work. Both causes produce the same red, and only one of them is about your change.

Measured on a real repository: a branch that had simply not resynced failed with 8 findings across 4
packages, half of them phrased `version rolled back from '1.12.0' to '1.11.1' since origin/main —
restore the newer version (a whole-file write from a stale baseline is the usual cause)`. Nothing had
been rolled back. A normal three-way merge would not have regressed any of those values.

**Recovery:** resync the branch; do not rebuild it. Merging the base carries its newer values in
with it, and the same gate passes on the next run — verified on that same branch, which went from 8
findings to a clean exit with a conflict-free merge and no edits:

```bash
git fetch origin --quiet
git merge origin/main          # the merge commit brings the base's newer values along
<re-run the gate>              # it now reads a state that includes them
```

**The reflex to avoid:** exporting a patch and recreating the branch in a clean checkout. It does
not address the cause — the new branch is behind too unless you branch from a freshly fetched base —
and it strands the original worktree with no PR pointing at it, which reads as abandoned junk to
whoever audits worktrees later. If you have already done it, retire that worktree through Mode E
rather than leaving it to be guessed at.

## Commit-scope hygiene (don't sweep unrelated staged work)

**Failure mode:** `git add .` or `git commit -a` sweeps unrelated changes (another task's edits,
generated files) into a commit; later that commit gets reverted/reset and takes the unrelated work
with it. On a shared tree the blast radius is wider than your own staging: a bare `git commit`
snapshots the *entire* index, which may hold a parallel session's staged work — or phantom `D`
entries left behind when a commit advanced the branch past the index (`commit-tree` +
`update-ref`), so the files that commit delivered show as staged deletions. Committing then folds
the collaborator's work into your commit, or turns the phantom deletions into real ones — the
delivered files vanish from HEAD while the working tree looks untouched.

**Prevention:** stage explicit paths, then read the *whole* staged set against your intent —
including the lines you did not add:

```bash
git add <the specific paths for THIS change>
git diff --cached --name-status      # FULL staged set == your intent? `D` lines included
```

Read that staged set in a separate tool call before committing.

Use `--name-status` here, not `--name-only`: the status letter is what exposes a phantom `D` for a
file you never deleted. Any entry you don't recognize — a collaborator's staged file, a deletion
you never made — means stop, not commit. And if it was *your* commit that advanced the branch past
the index (plumbing, a temporary `GIT_INDEX_FILE`), re-sync immediately after:
`git restore --staged -- <the paths your commit touched>` until those paths no longer appear in
`git diff --cached` (a parallel session's own staged entries are theirs, not yours to clear).
Leaving the drift in place hands the next bare commit a loaded gun.

### Phantom `D` triage: prove it by reconciliation, then dispose by ownership

When the staged set shows a batch of `D` entries you don't recognize, don't conclude from "I
don't remember deleting these" — prove or disprove the phantom with the reconciliation
checks below:

```bash
git diff --cached --name-status | awk '$1=="D"{print $2}' | sort > /tmp/staged-d.txt
# Candidate culprit commit: walk back from the HEAD tip one commit at a time.
# `<C>^1` is correct for BOTH a squash/ordinary commit (its only parent) and a merge
# commit (its first parent) — plain `git log --name-only` prints NOTHING for merges.
git diff --name-only --diff-filter=A <C>^1 <C> | sort > /tmp/added-by-C.txt
diff /tmp/staged-d.txt /tmp/added-by-C.txt   # empty output == culprit commit found
git show HEAD:<one of the D paths>           # phantom: HEAD holds the full new content
```

It is a phantom only when both hold: ① walking back from the HEAD tip, some commit `<C>`
whose added set is **exactly** the staged-`D` set (the `--stat` mirrors: N deletions staged
vs N additions delivered) — stop at the first exact match; if no recent commit's added set
matches, this is NOT a phantom, treat the `D`s as real and stop; ② every `D` path reads
back as **new content** from HEAD via `git show HEAD:<path>` — the "deletion" exists only
between the lagging index and the advanced HEAD; the working tree never owned those files.

Disposal, by ownership (`git checkout -- .` / `git restore .` are destructive forms and stay
banned even when the math looks lossless):

- **Your own temporary worktree, no longer needed:** the reconciliation above explains the
  phantom; it does not make non-empty status eligible for forced removal. After exclusive
  ownership and preservation, re-sync only the proved phantom paths with
  `git restore --staged -- <proved-paths>` as in § Commit-scope hygiene. If the working-tree
  bytes already match HEAD, this produces empty status without losing content. If files also
  lag, use the existing `git_align_checkout.sh` preview/apply route from SKILL.md's Scripts
  table against the frozen HEAD and an exact clean source; preserve its existing regular-file,
  manifest and zero-skip/readback gates. A symlink/gitlink or unexplained remainder needs its
  existing immutable-entry/owner path; do not force it away. Re-run the full "Worktree retirement"
  flow in merge_verification.md after status is empty: normal removal first, and only its
  clean-submodule exception may justify a single force flag.
- **Your own primary checkout:** follow the
  [guarded checkout recovery procedure](#guarded-checkout-recovery).
- **Someone else's checkout / WIP: do not touch it.** The phantom itself loses no data; the
  only danger is the next bare commit landing on it (the loaded gun above). Hand the
  reconciliation evidence to the owner and coordinate per the global contract's
  "someone else's WIP" flow (`~/.claude/references/irreversible-gates.md`) —
  never "clean up" their index for them.

2026-10-07 case: an infra shared checkout showed 7+11 staged `D` entries; reconciliation
found them name-for-name identical to the files a just-merged PR had *added*, and
every path read back new content from `HEAD` — pure phantom, zero loss. The checkout
belonged to another session, so the disposal was: don't touch, continue in an isolated
worktree, damage no one's WIP.

### `git pull --ff-only` is not atomic: the half-applied fast-forward, and the already-published working-tree copy

These drift shapes can present as "`git status` shows `M` on a file you didn't edit this
session":

1. **Half-applied ff.** A failed fast-forward can leave incoming content in the working
   tree while HEAD still points at the old commit.
   Signature — checkable *after* the fact, without having seen the pull's output:
   `git rev-parse HEAD` still points at the old commit while the already-fetched
   `git rev-parse origin/main` has the new one, and `git diff HEAD -- <file>` shows the
   *incoming* changes as uncommitted modifications. Capture the complete command result
   and exit status; an "Updating A..B" line alone does not prove the ref advanced.
2. **Already-published copy.** You edited a file in a shared checkout, committed it
   elsewhere (worktree / patch), and the PR merged. The checkout still holds your
   pre-merge revision as an uncommitted modification. A later `git pull --ff-only` —
   yours or the owner's — can refuse with "Your local changes would be overwritten".
   Compare the copy with the exact published commit and fresh target: it may match landed
   content, lag behind review fixes, or contain unique work. Matching a published blob
   classifies the bytes; it does not by itself prove that a native fast-forward will
   accept the checkout or that its index is synchronized.

#### Guarded checkout recovery

The executor uses the repository's existing synchronization and ownership contract:

1. Freeze the current branch, full HEAD (`OLD`), freshly verified remote target (`TIP`),
   and the affected index and working-tree state. Resolve path membership and content
   from these immutable commits; a stale status snapshot cannot classify a deletion.
   Coordinate any active writer before changing this checkout.
2. Preserve unique staged, working-tree, untracked and ignored content before alignment.
   Compare each affected path's real index entry and disk state (via blob hash and patch
   equivalence, not `git status` count alone) against `OLD`, `TIP`, retained landed versions,
   and other local/remote branches or open PR heads. Dirty paths disjoint from the `OLD..TIP`
   diff do not block a path-scoped guarded synchronizer; overlapping paths whose entire delta
   is proven already committed on another branch or open PR can be backed up outside the repo
   and aligned after verifying no active writer is mutating them (notifying the peer owner if
   a session is live). An unfamiliar staged entry, unexplained uncommitted delta overlapping
   `OLD..TIP`, or unverified branch drift stops the in-place write path until ownership and
   preservation are resolved.
3. Locate the project's verified guarded synchronization entry and read its actual
   preview/apply and recovery contract. It must check the affected path set before
   writes, preserve unrelated WIP, and reconcile the intended branch, real index and
   working tree together. Run its preview, then its authorized apply. This Skill does
   not ship a universal synchronization command: `git_align_checkout.sh` only
   materializes files; it neither advances HEAD nor updates the real index.
4. Treat a refusal as zero-write only when the owner verifies that preflight stopped
   before any writes. Preserve the original staged/disk versions and reconcile owned
   deltas through that owner before retrying. Once apply starts, a materialization,
   ref compare-and-swap, index repair or readback failure can leave partial changes.
   Keep the existing transaction journal, materialization records and recovery copies;
   inspect their recorded state against current HEAD, real index and disk. Follow that
   owner's recovery/retry contract for the same transaction. Do not assume nothing
   changed, retry an ordinary fast-forward, recreate the transaction or bypass its
   journal. Do not delete incoming or already-published content to make the checkout
   look clean, or replace the owner with raw ref/index writes. If no
   verified entry is available, preserve and coordinate the original checkout, continue
   necessary authorized delivery in an isolated workspace, and report local alignment
   as unfinished. Do not assume a private helper is installed.
5. Independently read the resulting full HEAD, affected index entries and disk content,
   and verify unrelated WIP survived. HEAD already equal to `TIP`, or a synchronizer's
   successful no-op, proves no more than that observed condition; it does not establish
   index/working-tree synchronization. Claim task-scoped closure only when the required
   layers match the intended result, with any retained valid WIP explicitly attributed.

#### No verified guarded synchronizer available

Do not manually fast-forward a dirty canonical checkout with an ad hoc patch/hold transaction.
Ignored files, staged/index state and incoming tracked paths can collide in ways that exit code 0
does not report, so a byte comparison after the merge can detect loss without being able to undo
it. Wait for the WIP owner, or use a verified guarded synchronizer that preserves staged,
unstaged, untracked and ignored content and reconciles HEAD, index and working tree as one
transaction. A stash-free manual recipe is not a sanctioned substitute.

#### Lossless convergence of a dirty unpushed legacy/archive branch under no-discard guards

**Scenario:** A canonical checkout sits on a local, **unpushed** legacy or archive branch that
diverged from `origin/<default>`. Every dirty tracked file has already been 3-way
cryptographically audited (archive base vs. working tree vs. `origin/<default>`), and every
genuine increment has already landed on `origin/<default>` via an isolated PR. Yet in-place
cleanup hits two legitimate safety boundaries simultaneously: a no-discard worktree guard blocks
`git checkout --`, `git reset --hard`, and `git clean`, while a strict fast-forward sync helper
refuses the diverged branch.

**Mandatory preconditions (all required — if any fails, stop and keep the checkout untouched):**

1. **Strictly local and unpushed branch:** The checked-out branch exists only locally and has
   never been pushed or shared with a collaborator (verify `git ls-remote --exit-code origin
   refs/heads/<branch>` returns exit `2` — never treat exit `128` / unreachable remote as absent —
   and `git config --get branch.<name>.merge` is empty). Never use this procedure on a shared,
   pushed, or collaborator branch.
2. **Complete 3-way cryptographic proof with zero `ambiguous_hold` files:** Every dirty tracked
   file is proven (by SHA-256 or patch equivalence against `origin/<default>` and the merged PR
   commits) to be either landed via a merged PR or already superseded on `origin/<default>`, with
   zero `ambiguous_hold` files and zero unexplained staged or untracked deltas.
3. **Verified writer quiescence:** No active writer, scheduled job, or sibling session is
   mutating the checkout.
4. **External backup outside the repository:** Copies of all dirty files and the complete diff
   are stored in a verified backup directory outside the repository.

**Zero-discard convergence procedure:**

1. **Preserve 100% of dirty bytes in local Git history without bypassing any guard:** Stage and
   commit only the audited dirty files onto the **local unpushed archive branch** so zero bytes
   are discarded (`--no-verify` and `--no-gpg-sign` remain forbidden). Re-read
   `git branch --show-current` and `git diff --cached --stat` immediately before committing, and
   do **not** push the archive branch.
2. **Switch to `<default>` and fast-forward strictly from the remote:**
   ```bash
   git switch <default> && git fetch origin && git merge --ff-only origin/<default>
   ```
3. **Independently read back the converged state:** Confirm `git branch --show-current` equals
   `<default>`, `git rev-parse HEAD` equals `git rev-parse origin/<default>`, `git status --short`
   is empty, and any downstream symlinked consumers resolve the converged `<default>` content.

**Anti-pattern warning:** Never use this pattern to sweep unverified dirty files, shared or
pushed branches, or active WIP under the rug. Committing unverified deltas onto an archive branch
without complete 3-way proof merely hides unlanded work instead of converging it.

## Sanitize inherited Git environment variables inside hook-invoked scripts

**Failure mode:** Git exports `GIT_DIR` (and related local repo env vars) into hook subprocesses
(`pre-commit`, `pre-push`, `post-checkout`). When a hook script runs `git -C "$tmpdir" init` or
queries a secondary verification repo, `-C "$tmpdir"` does **not** override an already-set
`GIT_DIR`. Inside a linked worktree, `git init` then rewrites the parent repository's `.git/config`
with `bare = true`, breaking subsequent Git commands across the primary checkout.

**Prevention:** Clear Git's local repository environment variables before calling `git` against any
temporary or secondary repository from a hook or hook-called helper:

```bash
git_isolated() {
  env -u GIT_DIR -u GIT_WORK_TREE -u GIT_INDEX_FILE -u GIT_COMMON_DIR git -C "$tmpdir" "$@"
}
# Or in shell scripts targeting any Git version:
# unset $(git rev-parse --local-env-vars)
```

## Set a wider reflog safety window once

The reflog is your recovery window; widen it once, globally, so a busy repo doesn't age work out:

```bash
git config --global gc.reflogExpire "180 days"
git config --global gc.reflogExpireUnreachable "90 days"
```
