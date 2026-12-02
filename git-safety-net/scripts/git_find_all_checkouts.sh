#!/usr/bin/env bash
# git_find_all_checkouts.sh — find matching checkouts within the requested or default
# roots and depth, including independent clones that `git worktree list` cannot see.
#
# WHY THIS EXISTS (the blind spot that makes every other audit incomplete):
#   `git worktree list` only knows LINKED worktrees — checkouts made with `git worktree add`,
#   whose `.git` is a gitlink *file* pointing back to this repository. An INDEPENDENT CLONE
#   (a second `git clone` of the same remote, or a copied directory) has its own complete
#   `.git` directory and no back-reference, so it appears in NONE of the usual instruments:
#   not `git worktree list`, not `git branch -a`, not `git fsck`, not `git stash list`,
#   not `git log --not --remotes` — all of those only ever see the repository they run in.
#
#   So an audit that enumerates checkouts via `git worktree list` will confidently report
#   "nothing at risk" while unpushed commits and uncommitted files sit in a sibling clone.
#   Untracked files are the worst case: no bundle, no `git archive`, and no `format-patch`
#   can reach a file git was never told about, so the only copy is the one on disk.
#
# THE SECOND AXIS — FRESHNESS:
#   `unpushed` counts commits reachable from HEAD but absent from all cached remote-tracking
#   refs. Linked worktrees share those refs. The newest FETCH_HEAD mtime across the common
#   Git directory and its linked-worktree admin directories indicates fetch age.
#   A stale cache can undercount after a remote rewind or deletion and overcount after a
#   remote advance. Verify fresh remote authority before clearing any retirement target.
#
# NON-DESTRUCTIVE: runs only `find` plus read-only Git queries. Repository-provided
# fsmonitor commands are disabled and optional index refreshes are suppressed before
# inspecting discovered checkouts. It never fetches, writes refs, stages, or touches a
# file. Safe to run in a dirty tree and alongside other agents.
# Status counts exclude submodules. Inspect initialized submodules separately if in scope.
#
# USAGE:
#   scripts/git_find_all_checkouts.sh [search-root ...]
#
#   With no arguments it searches the parent and grandparent of this repository — where
#   sibling clones actually accumulate (`~/workspace/js/repo` plus `~/workspace/repo-hotfix`).
#   Pass explicit roots to widen or narrow the sweep. The default DEPTH=4 counts the
#   checkout's .git entry. Set an integer from 1 to 1000. For nested task trees, run DEPTH=12
#   with the task root as an explicit argument. Set STALE_AFTER=<s> to change when a
#   checkout's cached remote refs are called stale (default 3600 seconds).
#
# EXIT: 0 when no at-risk match was reported in the attempted scope. 1 when another matching
# checkout was marked at risk because of changes, untracked files, commits absent from cached
# remote-tracking refs, or unknown status or reachability. 2 for invalid depth or unusable
# source repository.

set -uo pipefail

DEPTH="${DEPTH-4}"
STALE_AFTER="${STALE_AFTER:-3600}"

if [[ ! "$DEPTH" =~ ^[1-9][0-9]{0,3}$ ]] || (( DEPTH > 1000 )); then
  printf 'ERROR: DEPTH must be a positive integer from 1 to 1000 (got %q).\n' "$DEPTH" >&2
  exit 2
fi

safe_git() {
  GIT_OPTIONAL_LOCKS=0 git --no-optional-locks --no-pager \
    -c core.fsmonitor=false \
    -c core.untrackedCache=false \
    -c status.submoduleSummary=false \
    "$@"
}

canonical_dir() {
  (cd "$1" 2>/dev/null && pwd -P)
}

# BSD (macOS) and GNU stat disagree on the mtime flag, and they disagree destructively:
# to GNU, `-f` means --file-system, so `stat -f %m` does not simply fail there. It dumps
# filesystem info to stdout *and then* exits nonzero, so a plain `A || B` fallback returns
# that dump concatenated with B's answer — a multi-line string that blows up the arithmetic
# downstream. Validate that what came back is actually an integer, on every branch.
file_mtime() {
  local mtime
  mtime="$(stat -f %m "$1" 2>/dev/null)"
  case "$mtime" in ''|*[!0-9]*) mtime="$(stat -c %Y "$1" 2>/dev/null)" ;; esac
  case "$mtime" in ''|*[!0-9]*) return 1 ;; esac
  printf '%s\n' "$mtime"
}

# How long ago this checkout's repository last heard from its remote. FETCH_HEAD's mtime
# is the right signal: git rewrites it on every fetch even when nothing changed, whereas
# a remote-tracking reflog only gains an entry when the remote actually moved — so a
# reflog-based age reads "old" after a fetch that found no news, which is the opposite
# of what we need. Remote-tracking refs are common, but FETCH_HEAD itself is not: a fetch from
# the primary checkout writes <common>/FETCH_HEAD, while a fetch from a linked checkout can
# write <common>/worktrees/<name>/FETCH_HEAD. Use the newest receipt in that common-dir group
# so every linked checkout reports the freshness of the same shared ref cache. Prints seconds;
# returns 1 when the repository has never fetched.
fetch_age_seconds() {
  local common_dir fetch_head mtime latest_mtime now
  common_dir="$(safe_git -C "$1" rev-parse --git-common-dir 2>/dev/null)" || return 1
  case "$common_dir" in /*) ;; *) common_dir="$1/$common_dir" ;; esac
  latest_mtime=""
  for fetch_head in "$common_dir/FETCH_HEAD" "$common_dir"/worktrees/*/FETCH_HEAD; do
    [ -f "$fetch_head" ] || continue
    mtime="$(file_mtime "$fetch_head")" || continue
    if [ -z "$latest_mtime" ] || [ "$mtime" -gt "$latest_mtime" ]; then
      latest_mtime="$mtime"
    fi
  done
  [ -n "$latest_mtime" ] || return 1
  now="$(date +%s)"
  if [ "$latest_mtime" -gt "$now" ]; then
    echo 0
  else
    echo $(( now - latest_mtime ))
  fi
}

human_age() {
  if   [ "$1" -lt 3600 ]  ; then echo "$(( $1 / 60 ))m ago"
  elif [ "$1" -lt 86400 ] ; then echo "$(( $1 / 3600 ))h ago"
  else                           echo "$(( $1 / 86400 ))d ago"
  fi
}

safe_git rev-parse --git-dir >/dev/null 2>&1 || {
  echo "not inside a Git repository" >&2
  exit 2
}

SELF_ROOT_RAW="$(safe_git rev-parse --show-toplevel)"
SELF_ROOT="$(canonical_dir "$SELF_ROOT_RAW")" || {
  echo "cannot resolve this repository's working tree" >&2
  exit 2
}

# Normalize a remote URL so the SSH and HTTPS forms of the same repository compare equal:
#   git@github.com:owner/repo.git  ->  github.com/owner/repo
#   https://github.com/owner/repo  ->  github.com/owner/repo
normalize_remote() {
  printf '%s' "${1:-}" | sed -E 's#^[a-z+]+://##; s#^[^@/]+@##; s#:#/#; s#\.git/?$##; s#/+$##'
}

SELF_REMOTE_RAW="$(safe_git remote get-url origin 2>/dev/null | head -1 || true)"
SELF_REMOTE="$(normalize_remote "$SELF_REMOTE_RAW")"

# Identity fallback: any shared commit, never the directory name. A shallow clone
# cannot see the repository's true root, but it still carries at least its shallow
# boundary and HEAD. Checking the candidate's reachable commits against this
# repository therefore works for full, shallow, detached, and differently named
# copies without trusting a mutable path label.
shares_commit_with_self() {
  local checkout="$1"
  local oid
  while IFS= read -r oid; do
    [ -n "$oid" ] || continue
    if safe_git -C "$SELF_ROOT" cat-file -e "${oid}^{commit}" 2>/dev/null; then
      return 0
    fi
  done < <(safe_git -C "$checkout" rev-list --all HEAD 2>/dev/null)
  return 1
}

SELF_HEAD="$(safe_git rev-parse --verify HEAD 2>/dev/null | head -1 || true)"

if [ -n "$SELF_REMOTE" ]; then
  MATCH_MODE="remote"
  IDENTITY="$SELF_REMOTE"
elif [ -n "$SELF_HEAD" ]; then
  MATCH_MODE="history"
  IDENTITY="history shared with ${SELF_HEAD}"
  echo "note: no 'origin' remote here — identifying sibling checkouts by shared commit history instead."
else
  echo "cannot identify this repository: it has no 'origin' remote and no commits yet." >&2
  exit 2
fi

if [ "$#" -gt 0 ]; then
  ROOTS=("$@")
else
  ROOTS=("$(dirname "$SELF_ROOT")" "$(dirname "$(dirname "$SELF_ROOT")")")
fi

echo "Searching for matching checkouts of: ${IDENTITY}"
echo "Search roots (depth ${DEPTH}): ${ROOTS[*]}"
echo "Status counts exclude submodules."
echo

# Collect candidate .git entries. A .git DIRECTORY is a full repository (clone); a .git FILE
# is a gitlink — either a linked worktree or a submodule. Both are real checkouts that can
# hold uncommitted work, so both are reported.
CANDIDATES=()
for root in "${ROOTS[@]}"; do
  [ -d "$root" ] || continue
  while IFS= read -r gitpath; do
    [ -n "$gitpath" ] && CANDIDATES+=("$gitpath")
  done < <(
    find "$root" -maxdepth "$DEPTH" \
      \( -type d \( -name node_modules -o -name .venv -o -name vendor -o -name .terraform \) \) -prune -o \
      -name '.git' \( -type d -o -type f \) -print -prune 2>/dev/null
  )
done

AT_RISK=0
FOUND=0
FOUND_SELF=0
STALE_SEEN=0
SEEN=""

# Bash 3.2 treats an empty array as unset when nounset is enabled.
for gitpath in ${CANDIDATES[@]+"${CANDIDATES[@]}"}; do
  checkout_raw="$(dirname "$gitpath")"
  checkout="$(canonical_dir "$checkout_raw")" || continue

  # De-duplicate: two search roots commonly overlap.
  case "$SEEN" in *"|$checkout|"*) continue ;; esac
  SEEN="$SEEN|$checkout|"

  if [ "$MATCH_MODE" = "remote" ]; then
    other_remote="$(normalize_remote "$(safe_git -C "$checkout" remote get-url origin 2>/dev/null | head -1 || true)")"
    if [ -n "$other_remote" ]; then
      [ "$other_remote" = "$SELF_REMOTE" ] || continue
    else
      # A copied checkout may deliberately or accidentally lose its origin. It is
      # still related when it shares any commit, even if it is shallow and cannot
      # see the true root. That is exactly the hidden work this scanner targets.
      shares_commit_with_self "$checkout" || continue
    fi
  else
    shares_commit_with_self "$checkout" || continue
  fi

  FOUND=$((FOUND + 1))

  if [ -d "$checkout/.git" ]; then
    kind="independent clone"
  elif grep -q 'worktrees/' "$checkout/.git" 2>/dev/null; then
    kind="linked worktree"
  else
    kind="gitlink (submodule?)"
  fi

  alternates_path="$(safe_git -C "$checkout" rev-parse --git-path objects/info/alternates 2>/dev/null || true)"
  case "$alternates_path" in
    /*) ;;
    '') ;;
    *) alternates_path="$checkout/$alternates_path" ;;
  esac
  if [ -n "$alternates_path" ] && [ -s "$alternates_path" ]; then
    object_store="borrowed via alternates"
  else
    object_store="owned by this repository"
  fi

  branch="$(safe_git -C "$checkout" rev-parse --abbrev-ref HEAD 2>/dev/null | head -1)"
  head_sha="$(safe_git -C "$checkout" rev-parse --short HEAD 2>/dev/null | head -1)"
  if status_output="$(safe_git -C "$checkout" status --porcelain=v1 --untracked-files=all --ignore-submodules=all 2>/dev/null)"; then
    modified="$(printf '%s' "$status_output" | grep -cv '^??' || true)"
    untracked="$(printf '%s' "$status_output" | grep -c '^??' || true)"
  else
    modified='unknown'
    untracked='unknown'
  fi
  # Measure HEAD against all cached remote-tracking refs, including for detached
  # HEADs and branches without an upstream.
  unpushed="$(safe_git -C "$checkout" rev-list --count HEAD --not --remotes 2>/dev/null | head -1)"
  [ -n "$branch" ] || branch='?'
  [ -n "$head_sha" ] || head_sha='?'
  [ -n "$unpushed" ] || unpushed='unknown'

  # Fetch age is advisory. Even a recent receipt does not establish hosted reachability.
  if fetch_age="$(fetch_age_seconds "$checkout")"; then
    freshness="last fetched $(human_age "$fetch_age")"
    if [ "$fetch_age" -gt "$STALE_AFTER" ]; then
      freshness="${freshness}   <-- STALE"
      STALE_SEEN=$((STALE_SEEN + 1))
    fi
  else
    freshness="never fetched in this repository"
    STALE_SEEN=$((STALE_SEEN + 1))
  fi

  if [ "$checkout" = "$SELF_ROOT" ]; then
    FOUND_SELF=1
    marker="  (this repository)"
  else
    marker=""
    if [ "$modified" = 'unknown' ] || [ "$untracked" = 'unknown' ] \
       || [ "$unpushed" = 'unknown' ] \
       || [ "${modified:-0}" -gt 0 ] || [ "${untracked:-0}" -gt 0 ] \
       || [ "${unpushed:-0}" -gt 0 ]; then
      AT_RISK=$((AT_RISK + 1))
      marker="  <-- AT RISK"
    fi
  fi

  echo "${checkout}${marker}"
  echo "    kind:      ${kind}"
  echo "    objects:   ${object_store}"
  echo "    branch:    ${branch} @ ${head_sha}"
  echo "    modified:  ${modified}   untracked: ${untracked}   unpushed: ${unpushed} (vs cached refs)"
  echo "    remote:    ${freshness}"
  if [ "$checkout" != "$SELF_ROOT" ] && [ "$untracked" != 'unknown' ] && [ "$untracked" -gt 0 ]; then
    echo "    NOTE: untracked files are unreachable by bundle/archive/format-patch."
    echo "          Copy them out directly — that disk copy is the only copy."
  fi
  if [ "$object_store" = "borrowed via alternates" ] && [ "$checkout" != "$SELF_ROOT" ]; then
    echo "    NOTE: preserve this clone's refs before retirement; its objects live elsewhere."
  fi
  echo
done

echo "------------------------------------------------------------"
echo "Checkouts found: ${FOUND}    At-risk (excluding this one): ${AT_RISK}"

if [ "$FOUND" -gt 0 ]; then
  printf '\n%s\n%s\n%s\n' \
    'FRESHNESS: all unpushed counts use cached remote-tracking refs. A stale cache can miss commits' \
    'after a remote rewind or deletion and overcount after a remote advance. Verify fresh remote' \
    'authority before clearing a retirement target or deciding what to ship.'
  if [ "$STALE_SEEN" -gt 0 ]; then
    echo "Some matches have old or missing fetch receipts."
  fi
fi

if [ "$AT_RISK" -gt 0 ]; then
  printf '\n%s\n%s\n' \
    "Resolve any unknown inspection results and account for each match's work before retirement." \
    'Follow "Preservation before retirement" in references/merge_verification.md for authorized targets.'
  exit 1
fi

echo "No at-risk match was reported in the attempted scope."
if [ "$FOUND" -eq 0 ]; then
  echo "No matching checkout was found within the attempted roots and depth."
elif [ "$FOUND" -eq 1 ] && [ "$FOUND_SELF" -eq 1 ]; then
  echo "Only the current checkout matched within the requested roots and depth."
elif [ "$FOUND_SELF" -eq 0 ]; then
  echo "Note: the current checkout was not found within the attempted roots and depth."
fi
exit 0
