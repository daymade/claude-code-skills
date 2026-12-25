# Merge Verification — prove content is merged without being fooled by counts

## Why commit counts lie (the squash-merge illusion)

When a PR is **squash-merged**, main gets one new commit whose *content* equals the branch, but
whose *sha* is new — the branch's original commits are not ancestors of main. So:

```bash
git rev-list --count origin/main..stale-branch   # → 173  ("173 commits ahead!")
```

…is a lie about merge status. Those 173 commits are the branch's own history; their content is
already on main. **Never conclude "unmerged" (or "safe to keep this branch") from a count.**
The same applies to rebased branches: rebasing rewrites shas, so the pre-rebase commits look
"unmerged" while their content landed long ago.

The only trustworthy question is: **is the branch's content already contained in the base?**

## Squash containment after the branch ref is deleted

The trial-merge recipe needs the branch ref. Once `--delete-branch` removed it, two
surviving SHAs still prove containment: the PR head SHA (PR page, `gh pr view --json headRefOid`,
or the reflog) and the squash commit on main. GitHub builds the squash commit from the PR
head's tree, so when the base tip at merge time equals the head's parent, the two trees are
identical:

```bash
git rev-parse <pr-head-sha>^{tree} <squash-sha>^{tree}   # equal trees ⇒ content identical
```

Equal tree hashes are a stronger equality than file-by-file comparison: one hash covers the
whole tree including modes and deletions. If the trees differ, the base moved between review
and merge (or a UI conflict resolution edited content): compare the trial-merge result tree
against the **squash commit's** tree — equal ⇒ contained; never against the base tip, which
lacks the branch content by construction. `scripts/git_verify_branch_merged.sh
--merge-commit <squash-sha>` implements exactly this rung, and `git merge-tree` accepts
raw SHAs without refs.

## The sound content check (a trial merge, not a heuristic)

`scripts/git_verify_branch_merged.sh <branch> [base]` answers that question with Git's own merge
machinery instead of per-file guesses. It rejects the base ref itself as a deletion target, then
runs these checks in order:

1. **Ancestor** — the branch is literally in the base's history:
   ```bash
   git merge-base --is-ancestor origin/<branch> origin/main && echo "MERGED (ancestor)"
   ```

2. **Content-contained** — do a trial 3-way merge of the branch *into* the base, without checkout, and
   ask whether it changes anything. If merging the branch produces the base's exact tree, the
   branch adds nothing the base lacks — which is precisely the squash/rebase case where the count
   says "ahead" but the content is already upstream.

This is **sound**, not a heuristic, because it *is* Git's merge: a revert, an edit, or a new file
the base lacks would change the merged tree and fail the equality — so it can never be silently
mistaken for "merged." (`git merge-tree --write-tree` needs git ≥ 2.38; on older git the script
cannot prove containment and falls back to reporting NEEDS REVIEW rather than guessing.)

Everything else is **UNMERGED / NEEDS REVIEW**. To show what to review, list the branch's own
contribution (three-dot = what it changed since diverging), display-safe for Unicode/space paths:

```bash
git -c core.quotePath=false diff --no-renames --name-status origin/main...origin/<branch> --
```

`--no-renames` decomposes a rename into add+delete (so a renamed-and-edited file can't hide); the
`--` guarantees a branch named like a path (e.g. `docs`) is never parsed as a pathspec.

Three-dot is correct **here** — the question is "what did this branch contribute", and hiding the
base's parallel work is the point. It is the wrong form for "what does the base lack"; see
[Pick the diff FORM](#pick-the-diff-form-from-the-question-youre-asking-two-dot-vs-three-dot).

### Run a trial merge without writing to the repository

Reserve this recipe for inspecting a trial result tree before scratch cleanup. For a routine
verdict on frozen commits, use the [bundled helper](#per-branch-verdict-procedure).

Plain `git merge-tree --write-tree` can create trees and blobs in the live `.git/objects`,
even when the merge conflicts. Use an empty temporary object directory for a read-only audit
or while another writer or pack operation is active. Git writes new objects to
`GIT_OBJECT_DIRECTORY` and reads existing objects through `GIT_ALTERNATE_OBJECT_DIRECTORIES`.
Resolve the absolute object directory before replacing it. `--git-path objects` handles linked
worktrees (whose objects live under the common Git directory) and existing object-store overrides.
Disable optional locks and lazy fetching to leave the live object store and index untouched. The
empty transport allowlist also blocks a lazy fetch on older Git versions.

From the target checkout root, set `BASE_SHA` and `BRANCH_SHA` to the frozen full commit IDs
and run in Bash. Use a `TMPDIR` outside the worktree, common Git directory, and every object
store. Git enumerates alternates from `GIT_ALTERNATE_OBJECT_DIRECTORIES` relative to the
checkout root and from each `info/alternates` file relative to its object directory. The
bundled verifier also checks environment entries relative to the invocation directory when
called from a subdirectory, and resolves relative `TMPDIR` there. The recipe rejects a
protected scratch parent before creating it and preserves the merge status through cleanup.

```bash
(
  canonical_dir() (
    unset CDPATH
    case "$1" in
      /*) cd -P -- "$1" ;;
      *) cd -P -- "./$1" ;;
    esac && printf '%s/' "${PWD%/}"
  )
  scratch_is_within() {
    local directory="${SCRATCH_PARENT%/}"
    while :; do
      [ "${directory:-/}" -ef "$1" ] && return 0
      [ -n "$directory" ] || return 1
      directory="${directory%/*}"
    done
  }
  SCRATCH_CANDIDATE="${TMPDIR:-/tmp}"
  unset TMPDIR
  if ! WORKTREE_ROOT=$(git rev-parse --show-toplevel) ||
     ! WORKTREE_ROOT=$(canonical_dir "$WORKTREE_ROOT") ||
     ! COMMON_GIT_DIR=$(git rev-parse --git-common-dir) ||
     ! COMMON_GIT_DIR=$(canonical_dir "$COMMON_GIT_DIR") ||
     ! SOURCE_OBJECTS=$(git rev-parse --git-path objects) ||
     ! SOURCE_OBJECTS=$(canonical_dir "$SOURCE_OBJECTS") ||
     ! SCRATCH_PARENT=$(canonical_dir "$SCRATCH_CANDIDATE"); then
    echo "ERROR: cannot resolve trial-merge source or TMPDIR." >&2
    exit 2
  fi
  for PROTECTED_DIR in "$WORKTREE_ROOT" "$COMMON_GIT_DIR" "$SOURCE_OBJECTS"; do
    if scratch_is_within "$PROTECTED_DIR"; then
      echo "ERROR: TMPDIR must be outside the worktree, common Git directory, and object store." >&2
      exit 2
    fi
  done
  if [ -n "${GIT_ALTERNATE_OBJECT_DIRECTORIES:-}" ] || [ -r "${SOURCE_OBJECTS}info/alternates" ]; then
    if ! inventory=$(GIT_OPTIONAL_LOCKS=0 GIT_NO_LAZY_FETCH=1 GIT_ALLOW_PROTOCOL='' \
      git count-objects -v); then
      echo "ERROR: cannot enumerate alternate object stores for the TMPDIR check." >&2
      exit 2
    fi
    printf '%s\n' "$inventory" | while IFS= read -r line; do
      case "$line" in
        'alternate: '*) alternate="${line#alternate: }" ;;
        *) continue ;;
      esac
      if [[ "$alternate" == \"*\" ]]; then
        alternate="${alternate:1:${#alternate}-2}"
        # Decode Git's C quoting and preserve literal percent signs.
        # shellcheck disable=SC2059
        printf -v alternate "${alternate//%/%%}"
      fi
      if scratch_is_within "$alternate"; then
        echo "ERROR: TMPDIR must be outside alternate object stores ('$alternate')." >&2
        exit 2
      fi
    done || exit 2
  fi
  TMP_OBJ=$(mktemp -d "${SCRATCH_PARENT}git-trial-objects.XXXXXXXX") || exit 2
  export TMPDIR="$SCRATCH_PARENT"
  merge_status=0
  trap '
    merge_status=$?
    rm -rf -- "$TMP_OBJ" >&2 ||
      printf "warning: could not remove trial-merge object directory %s\n" "$TMP_OBJ" >&2 || :
    exit "$merge_status"
  ' EXIT
  SOURCE_OBJECTS=${SOURCE_OBJECTS%/}
  SOURCE_OBJECTS=${SOURCE_OBJECTS//\\/\\\\}
  SOURCE_OBJECTS=${SOURCE_OBJECTS//\"/\\\"}
  TRIAL_ALTERNATES="\"$SOURCE_OBJECTS\"${GIT_ALTERNATE_OBJECT_DIRECTORIES:+:$GIT_ALTERNATE_OBJECT_DIRECTORIES}"
  trial_git() {
    GIT_OBJECT_DIRECTORY="$TMP_OBJ" GIT_ALTERNATE_OBJECT_DIRECTORIES="$TRIAL_ALTERNATES" \
    GIT_OPTIONAL_LOCKS=0 GIT_NO_LAZY_FETCH=1 GIT_ALLOW_PROTOCOL='' \
      git --no-optional-locks -c maintenance.auto=false "$@"
  }
  BASE_TREE=$(trial_git rev-parse --verify "${BASE_SHA}^{tree}") || exit 2
  if MERGE_OUTPUT=$(trial_git merge-tree --write-tree "$BASE_SHA" "$BRANCH_SHA"); then
    printf '%s\n' "$MERGE_OUTPUT"
    RESULT_TREE="${MERGE_OUTPUT%%$'\n'*}"
    if [ "$RESULT_TREE" != "$BASE_TREE" ]; then
      CHANGED_PATHS=$(trial_git diff --no-renames --name-status "$BASE_TREE" "$RESULT_TREE" --) || exit 2
      printf '%s\n' 'Base-to-result changed paths:'
      printf '%s\n' "$CHANGED_PATHS"
    fi
  else
    merge_status=$?
    printf '%s\n' "$MERGE_OUTPUT"
    exit "$merge_status"
  fi
)
```

Git exit `1` means a conflict. Exit codes above `1` mean a failed probe or inspection.
For a clean changed tree, the recipe captures base-to-result paths before deleting the temporary
objects. Add any other tree reads inside the isolated
environment before cleanup. Use trusted repository configuration because custom merge drivers
can have their own side effects. If objects become unavailable, recheck the snapshot before retrying.

## Per-branch verdict procedure

For routine comparisons of frozen commits, set `SKILL_DIR` to the loaded bundle's absolute
path and run the helper from the target checkout. It isolates trial objects and skips the
remote-tracking refresh:

```bash
"$SKILL_DIR"/scripts/git_verify_branch_merged.sh --no-fetch "$BRANCH_SHA" --base "$BASE_SHA"
```

Read the verdict alongside the exit code:

- **MERGED (ancestor)** — in the base's history. Content containment is proven; deletion still
  requires an authorized Mode E target — authority per the authority definition in the SKILL
  Outcome contract — plus current ref equality and the preservation gate.
- **MERGED (content contained)** — a trial merge into the base changes nothing; the "commits
  ahead" count is a squash/rebase artifact. This proves content containment, not deletion authority.
- **LANDED AT MERGE** — with `--merge-commit`, exit `0` proves containment at the historical
  merge commit. The verdict reports the current-base shape. Follow
  [the historical rung](#the-historical-merge-commit-rung--proving-containment-when-base-moved-past-a-landed-change)
  to obtain the merge commit and interpret the result.
- **UNMERGED / NEEDS REVIEW** — exit `1`. The current-base trial merge would change the base,
  conflicted (Git exit `1`), or returned `probe-error (exit N)` (Git exit above `1`). Review the
  listed contribution before deleting. A failed probe leaves current-base containment unknown.

For a long-lived automation branch, distinguish **ref synchronization** from **content
synchronization**. After its PR lands, the branch tip can differ from main only by the merge
commit while both resolve to the same tree. Verify `git diff --quiet <branch-tip> <main-tip>`
(exit `0`) and compare the operational files or blobs that the automation actually consumes.
Equal trees prove there is no content gap; do not force-push the branch merely to make its
SHA equal the merge commit. A nonzero tree diff, a different consumed blob, or an unmerged
open PR remains a real synchronization gap and follows the normal review/landing path.

## Pick the diff FORM from the question you're asking (two-dot vs three-dot)

`git diff base...ref` and `git diff base ref` answer **different questions**, and reaching for the
wrong one produces a confidently wrong "nothing is missing." Both are content-level, so the usual
"don't judge by counts" instinct does not catch the mistake.

| Question | Form | Why |
|---|---|---|
| "What did this branch *change* since it diverged?" (reviewing a PR's contribution) | **three-dot** `base...ref` | Diffs from the **merge base** to `ref` — deliberately hides everything `base` did in parallel, which is what makes a PR diff readable. |
| "What does `base` **lack** that `ref` has?" (auditing a retired/archived ref for lost work) | **two-dot** `base ref` | Compares the two trees **as they are now**. This is the loss question. |

Three-dot is wrong for the loss question because a file that existed at the merge base and was
later deleted from `base` is *not* part of "what the branch changed" — so it never appears, even
though `base` genuinely lacks it today. Real incident: auditing three archive tags with
`git diff origin/main...<tag> --diff-filter=A` reported **1** file missing from main; the same
audit with the two-dot form reported **5** (the extras included a real 107-line script). The
three-dot answer was not a rounding error — it was a different question, answered correctly.

```bash
# "What would I lose by deleting this ref?" — always two-dot:
git diff <base> <ref> --name-only --diff-filter=A     # files ONLY on <ref>
git diff <base> <ref> --stat | tail -1                # aggregate direction
```

Read the aggregate direction as triage, not verdict: **base-only lines ≫ ref-only lines** is the
fingerprint of "base evolved past this ref" (safe); it does not by itself clear the ref-only lines,
which still need the supersession ladder below. In that same audit the archive tags showed ~58,000
base-only vs ~3,700 ref-only lines — overwhelmingly superseded, yet the ~3,700 still hid the one
file worth investigating.

## Why safety-biased: a false "merged" loses work, a false "unmerged" only costs a look

The two error directions are not symmetric. A false **UNMERGED** wastes a second look; a false
**MERGED** tells you to delete a branch whose work then vanishes. So the check is deliberately
biased: it only says "safe to delete" when it can *prove* containment, and it reports everything
it cannot prove as NEEDS REVIEW. One real consequence: if a branch was squash-merged **and** the
base later edited the same lines, the trial merge no longer reproduces the base tree exactly, so
the script says NEEDS REVIEW rather than MERGED. That over-reporting is the correct trade — you
look, confirm the lines are redundant, and delete; you never lose work to a confident wrong "yes."

## The historical-merge-commit rung — proving containment when base moved past a landed change

The sound content check above answers "is the branch contained in base *right now*". That is
usually the right question — but it has one blind spot: once base has changed **the same lines
again** after a squash-merge landed the branch, a fresh trial merge of the branch into the
*current* base conflicts instead of reproducing base's tree, even though the branch's content
genuinely landed. An edit elsewhere — another file, or other lines of the same file — does not
trigger this; the trial merge still proves containment. The blind spot is routine wherever many
branches touch one shared line: a version field the next release bumps again, a changelog block
every change prepends to. The squash-merge illusion and this one look alike (a real squash-merged
branch reading as something other than cleanly MERGED) but need different fixes: the squash
illusion is fixed by checking content instead of commit count (above); this one is fixed by
checking content **at the right point in time**.

"Landed once" and "still there now" are different questions, and the trial merge against the
current base can only ever answer the second one. When it cannot prove containment, do not fall
straight to the unsound hints below (`git cherry`, a blob search) — first ask whether a *sound*
answer to the *first* question is available: does a hosting platform's record say this branch's
content was already merged, and if so, at which commit?

**The check**, implemented by `scripts/git_verify_branch_merged.sh --merge-commit <sha>` for one
branch and by `scripts/git_classify_refs.sh --base <sha> --pr-map <json>` for a whole batch:

1. Require the candidate merge commit `M` to be an ancestor of base. Refuse otherwise — an `M`
   that never reached base at all cannot be used as a "landed at" baseline; it could be from a
   line of history that was reverted, or one that never merged into this base to begin with.
2. Trial-merge the branch into `M` (not into base). If the result reproduces `M`'s own tree
   exactly, the branch's content was fully present at that historical merge — sound, for the same
   reason the base trial merge is sound: it is Git's own merge, so anything the branch still adds
   on top of `M` would change the result and fail the equality.

**The boundary, and why it must be stated in every verdict this rung produces:** this proves
containment **at that merge commit**, never that the **current** base still has it. Base may have
reverted, overwritten, or otherwise dropped the content since `M`. If the next action depends on
whether base has it *right now*, this rung is not sufficient by itself — the current-base trial
merge is still the authority for that question, and a NEEDS-REVIEW verdict from it, alongside a
LANDED-AT-MERGE verdict from this rung, is not automatically a contradiction — but it is not
automatically a loss either. Which one it is depends on the *shape* of the current-base
NEEDS-REVIEW result. A conflict is routine when base moved the same lines forward again. A
clean merge that would still change base is the actual fingerprint of lost content. The single-branch
verifier can still return `LANDED AT MERGE` with exit `0` if the historical probe proves containment
after a current-base `probe-error (exit N)`. In that case current-base containment remains unknown. See
"Landed, then lost" (below) for how to read that shape before concluding anything.

**Where `M` comes from:** this rung never queries a hosting platform itself — both scripts stay
offline. The caller supplies `M` after independently confirming, through the hosting platform's
own API/CLI, that the branch's tip equals a specific pull request's recorded head and that pull
request's state is `MERGED`; `M` is that pull request's own merge-commit SHA. Most hosting
platforms keep a merged pull request's head ref addressable long after its source branch is
deleted, which is why this rung stays usable even once the original branch is long gone — `M`
itself, once it is an ancestor of base, never becomes unreachable from local history either.
If the branch itself needs recovering — not just verifying — rather than only its merge-commit
SHA, `recovery_playbook.md`'s Ladder step 4 has the concrete `refs/pull/<N>/head` commands.

On GitHub, do that confirmation by PR number, not by branch name: `gh pr list --head <branch>` has
returned an empty result for a branch whose pull request was already `MERGED` — checked again by
number moments later, it showed `MERGED` (measured), and a branch-deletion decision built on the
empty result would have been wrong. Use `gh pr view <number> --json headRefOid,state,mergeCommit`,
or the REST equivalent `gh api repos/<owner>/<repo>/pulls/<number>`, for the check. When the PR
number itself is not yet known, REST search still beats `pr list`:
`gh api "repos/<owner>/<repo>/pulls?state=all&head=<owner>:<branch>"`.

**`--pr-map` pagination truncation in high-PR-count repos:** when building `--pr-map` with
`gh pr list --state all --limit <N>`, any merged PR older than `<N>` drops out of the map and
shows up as a false `NEEDS-REVIEW-CONFLICT` row in `git_classify_refs.sh`. For every ref still
classified `NEEDS-REVIEW-CONFLICT` after a batch pass, run the targeted REST lookup above and
`git log --oneline origin/main -- <touched-file>` — which also surfaces silently closed PRs
whose changes landed under a newer same-title replacement PR — before treating the ref as
unmerged.

## Landed, then lost — investigating content that provably merged but is missing from the current base

**Identify the signal first: one pair of verdicts covers both a routine case and a loss, and only
the *shape* of the current-base result tells them apart.** A branch whose merge is independently
confirmed (its tip equals the PR's recorded head, and the PR's state is `MERGED`) reports LANDED
with `--merge-commit <that PR's merge commit>` but NEEDS REVIEW against the *current* base. Read
how the current-base trial merge failed:

- **It conflicts** — base went on to change the same lines (the next version bump, a rewritten
  entry). Nothing is missing; this is the routine case the historical-merge-commit rung exists for.
- **It merges cleanly but would change base** — the branch's lines can be re-applied without
  conflict, which means base no longer has them and put nothing else in their place. Something on
  base's own history, after the merge commit, wrote the content back out. This is the fingerprint
  of a **candidate regression**, not of unmerged work.

Treating the second shape as "still unmerged" and re-landing the branch risks silently reverting
whatever base did afterward (the same double-apply hazard SKILL.md's troubleshooting section
already warns about for a mis-timed rescue); the right response is to find and understand the
regression, not to re-ship.

**Find it in order of how targeted the loss is:**

1. **Walk base's own history for the regression, first-parent, comparing one tracked value per
   commit.** Useful whenever the lost content is (or is summarized by) an orderable or
   presence/absence field in a shared manifest — a version number, a counter, an entry that should
   only ever be added to:
   ```bash
   git log --first-parent --reverse --format='%H' <base> -- <path-to-manifest>
   ```
   Walk that commit list and, at each one, read the tracked field's value
   (`git show <commit>:<path-to-manifest>`); a commit where the value goes *down*, or a
   previously-present entry disappears, instead of holding or advancing, is the regression point —
   the commit that did the reverting, and worth reading in full (`git show <commit>`) for *why*.
2. **Diff the merge commit's own copy of the shared file against the current base, line by line:**
   ```bash
   git diff <merge-commit> <base> -- <path>
   ```
   Read the `-` lines (present at merge time, absent from base now) as candidate losses, then run
   each one through this document's existing Supersession triage ladder (rungs 1-4, above) before
   concluding anything is actually lost — a line that a *later, intentional* change legitimately
   replaced is not a regression, it is ordinary iteration, and the ladder is what tells the two
   apart.

**One boundary that keeps this from becoming a noisy repo-wide hunt:** a generic "were any
recently-added lines deleted anywhere in base's history" sweep is not useful at repository scale —
ordinary development constantly deletes lines it just added (refactors, typo fixes, superseded
drafts), so an unscoped version of this check would flag most of a healthy history. It only becomes
decidable evidence once narrowed two ways: to **one specific file** already known to be shared
across the branches/PRs in question, and **excluding commits that are themselves ordinary PR
merges** — a PR merge legitimately adding or removing lines in that file is the normal mechanism,
not a loss, and counting it as one would flag every healthy merge alongside the real regression.

**Cause and prevention, each in one line:** the common cause is a shared checkout that sat for a
long time on an already-merged branch, from which someone later builds a "restore" or "sync back"
commit out of that stale working copy — silently reintroducing the pre-merge state as new,
seemingly ordinary commits on base. The prevention is to confirm a shared checkout's *branch and
HEAD* are current (`git branch --show-current`, `git log -1`) before trusting its working copy as a
commit source, not merely that its `git status` is clean — a clean-but-stale checkout looks
identical to a current one until you check which commit it is actually sitting on.

## Manual-only investigation hints (do NOT auto-decide on these)

These help a **human** investigate a NEEDS-REVIEW branch, but must never drive an automated
"safe to delete" verdict — each has a false-positive mode that can hide real unmerged work:

- `git log origin/main --oneline --find-object="$blob" -- <path>` — did this exact blob ever
  appear at this path in the base's history? A hit *suggests* the base passed through this content.
  **Unsound for auto-decisions:** it also matches a revert (the base *used* to have it but doesn't
  now — the revert is still unmerged work), so a match does not prove "currently contained."
- `git cherry origin/main origin/<branch>` — marks each branch commit `-` (patch already upstream)
  or `+` (not). Useful for cherry-picked/rebased commits, but a squash-merge combines commits into
  one new patch-id, so cherry shows the originals as `+` even though their content is merged.
- Superset tells (base file is larger and contains the branch's distinctive symbols) — a hint the
  base evolved past the branch, to be **confirmed by eye**, not trusted blindly.
- Patch-id set comparison — for each of the branch's unique commits compute
  `git show <sha> | git patch-id --stable`, then look for that id among the base's
  (`git log --format=%H -<N> <base> | while read h; do git show "$h" | git patch-id --stable; done | sort -u`).
  Measured 2026-09-22 in scratch repos, one-commit and two-commit branches, five landing shapes:

  | landing shape | `git cherry <base> <branch>` | this comparison |
  |---|---|---|
  | one-commit squash | `-` | MATCH |
  | two-commit squash | `+ +` | both miss |
  | merge, no squash | *(empty — head is an ancestor)* | *(no unique commits to test)* |
  | cherry-pick | `-` | MATCH |
  | rebase onto base | *(empty — ancestor)* | *(no unique commits to test)* |

  **It has no discriminating power beyond `git cherry`: in all five shapes the two agree, and no shape
  was found where they disagree.** Its only real difference is granularity — a per-commit MATCH/miss
  list instead of an aggregate `+`/`-`. What matters most is the row nobody wants: **a two-commit
  squash makes both instruments miss**, because the squash emits one new patch whose id equals neither
  original. That is GitHub's default PR merge, so this is the shape you are usually asking about, and a
  miss there is *not* evidence of "not contained". Escalate instead of concluding — containment is
  established by § The historical-merge-commit rung above
  (`git_verify_branch_merged.sh --merge-commit`), which states that claim explicitly. Know its two
  preconditions before relying on it: the merge commit `M` must be obtained independently from the
  hosting API (nothing in this skill can derive it), and the rung proves containment **at `M`** — it
  does not prove the content is still in today's base if the base moved again after `M`.
  **Unsound for auto-decisions:** it sees only the window you scan, so a squash older than `-<N>`
  reads as unmerged; the window includes merge commits, whose patch-id is a *combined* diff matching
  no single parent's patch (a trivial merge produces no patch-id line at all); and "contained" says
  nothing about *which* version of the content survived.

When a hint and the trial merge disagree, trust the trial merge; it is the sound one. **What no hint
in this list can do is *establish* containment.** `git cherry` and the patch-id comparison both go
blind on a two-commit squash — the default PR merge, and exactly the shape you are usually asking
about — so a hint's "contained" is never the last word, and its "miss" is a signal to escalate rather
than a verdict. Escalate to § The historical-merge-commit rung above
(`git_verify_branch_merged.sh --merge-commit`), the one that states a containment claim — subject to
its two preconditions, spelled out there.

## Supersession triage — "is this leftover a live WIP or a superseded draft?" (Mode E's method)

Retiring old stashes/backup-branches asks a *different* question than "is this branch merged":
the leftover is often an **early draft of work that later landed in a better form**, so a trial
merge can't clear it (its old lines genuinely differ from the base's evolved lines), yet
restoring it would be a regression, not a recovery. Judge supersession by escalating evidence:

1. **`git cherry <base> <branch>`** — patch-content equivalence. Handles rebases/rewords; every
   `-` is proven-on-base. Only the `+` commits proceed to the next rungs. (For a squash-merged
   backup branch, expect all `+` — that's the squash artifact, not evidence of unmerged work;
   compare *statistics per file* next.)
2. **Same-file superset comparison** — for each file the leftover touches, extract both versions
   and compare shape and content:

   ```bash
   git cat-file -p <leftover-ref>:<path> | wc -l     # vs
   git cat-file -p <base>:<path> | wc -l
   diff <(git show <leftover-ref>:<path>) <(git show <base>:<path>) | grep '^<' | head
   ```

   The `^<` lines are what the leftover has that the base lacks. If they are only *older
   signatures* of things the base now does better (e.g. the same function without a parameter
   the base later added), the leftover is a superseded draft. Real case: a stash the author
   had labeled "unfinished development — handle later" held a 1128-line renderer; the base's
   was 1151 lines — every function present *plus* a later-added `base_url` image-rendering
   parameter. The scary label was stale; the stash was an early draft of already-landed work.

   **Pre-rebase local tips of merged PRs:** when a PR was rebased and pushed from another checkout
   before merging (so `git_classify_refs.sh --pr-map` cannot match the stale local tip's
   `headRefOid`, even though the PR is `MERGED` and upstream tracking shows `: gone`), a raw
   `git diff <merge-commit> <local-tip>` mixes the branch's real delta with unrelated base commits
   that landed before the rebase. Instead, extract only the lines the branch itself introduced
   against its own fork point (`git -c core.quotePath=false diff -U0 "$(git merge-base <base> <local-tip>)" <local-tip> -- <path>`)
   and verify every substantive added hunk is present in `<merge-commit>` (treating manifest or
   changelog version bumps bumped during rebase separately) before retiring the stale local ref.

   **Dirty linked worktrees whose uncommitted edits already landed:** when a linked worktree has
   modified tracked files (`M`), do not stop at comparing its committed `HEAD` against `origin/main`.
   Compare its live working tree (`git -C <worktree> diff origin/main -- <path>`) and check every
   uncommitted added line (`git -C <worktree> diff -U0 -- <path>`) against `origin/main:<path>`.
   Uncommitted polish copied into another checkout or PR before merging still appears dirty locally
   even when every dirty line is already present (or superseded by newer prose) on `origin/main`.
3. **Distinctive-marker candidate search** — grep the base for the leftover's unique additions (new
   function names, constants, error strings) only to locate candidate current code; search repo-wide,
   not just the original path. Then compare every affected hunk and behavior with the current base
   and its current consumers. All markers present, a longer new file, an identical function name,
   no currently configured caller, or a historical merge alone does not prove that the effective
   current change is delivered.

   - **Synthetic negative:** the base still defines `validate_record`, but the leftover's
     required-column rejection and timestamp hardening are absent from its body and every helper.
     The name and other markers match, yet those two behaviors remain live and block supersession.
   - **Synthetic positive:** a refactor moves every validation/hardening hunk into a shared helper;
     hunk-level comparison accounts for each behavior, current behavior checks pass, and every
     current consumer replacing the leftover's path still reaches the equivalent helper. This
     complete behavior-plus-consumer comparison can prove supersession. If no current consumer can
     be identified, that comparison remains unresolved rather than becoming evidence of delivery.

   Real case: a backup branch's hardening (a required-columns check + a `COALESCE` timestamp
   fix) had been absorbed verbatim into a new shared `_core/` module the refactor created;
   the original file was gone but every marker line lived on at the new path. The relocation found
   the candidate; comparing those hunks and the replacement consumers supplied the supersession
   evidence.

4. **Ask the base why it removed this — grep for the leftover's own name/path.** Rungs 1–3 all ask
   "is this content somewhere on the base?" and go quiet when the honest answer is *no*. But "the
   base does not have it" has two opposite causes, and only one is a loss:

   ```bash
   git grep -n "<basename-of-the-missing-file>" <base>     # who mentions it now?
   git log <base> --oneline --diff-filter=D -- <path>      # which commit removed it?
   ```

   A replacement usually **documents the supersession in prose**, and that prose is stronger
   evidence than any marker probe because it states intent rather than resemblance. Real case: a
   107-line `fix-marketplace-paths.py` existed on three archive tags and nowhere on the base — by
   rungs 1–3 a textbook "unique work, rescue it." Grepping the base for its filename surfaced its
   successor saying, in comments: *"replaces the old fix-marketplace-paths.py"*, *"made this worse,
   not better"*, and *"CAUSED the corruption by rewriting the shared file."* The script had been
   **deliberately excised because it was harmful** — the corruption it claimed to fix was its own.
   Restoring it would have reintroduced a known bug while looking like a careful rescue.

   Two removal causes, opposite verdicts:

   | The base's history says | Verdict |
   |---|---|
   | A later commit removed it, and something on the base names it as replaced / harmful / merged-in | **Superseded — do not restore.** Restoring reverts a deliberate decision. |
   | Nothing on the base mentions it; it vanished in a bulk rewrite (`filter-repo`, mass revert, history cleanup) with no successor | **Candidate loss — escalate.** Collateral damage looks identical to intentional removal in the tree; only the surrounding evidence separates them. |

   Also classify what the missing file *is* before escalating: **generated artifacts are not
   work.** Scan markers, lockfiles, and build outputs (anything carrying a timestamp + content
   hash of its own inputs) legitimately differ or vanish between refs and are regenerated on
   demand — three of the "missing" files in that same audit were `.security-scan-passed` markers,
   and their skills were all present on the base, one of them simply moved to another suite
   directory. Check for a **relocation** (`git ls-tree -r <base> --name-only | grep <basename>`)
   before concluding a path's absence means the thing is gone.

**The label on the leftover is not evidence.** Stash messages and branch names describe intent
*at creation time* ("unfinished", "backup", "wip") — they never get updated when the work later
lands through another path. Judge by content against the current base, never by how urgent the
name sounds. The same applies in reverse to *size*: a substantial-looking file the base lacks
(rung 4's 107-line script) reads as "obviously valuable" and is exactly the shape of leftover
most likely to be restored on instinct.

Same safety bias as everywhere else in this skill: prove supersession per item, or keep the item.

### Worked example — old review content landed through another ref

A leftover single-parent commit changes only `reviews/check.md`. Its parent is already an
ancestor of the maintained base. The file at its tip is byte-identical, with the same Git mode,
to the file at a separately verified published commit. The current base has since revised that
file's release-binding metadata. A current-base trial merge that returns NEEDS REVIEW does not
settle whether this older review should be restored; apply rung 2 to the complete unique delta:

```bash
# Synthetic names: replace each with a verified full commit SHA; REPO is the target repository.
OLD='<leftover-tip>'
PUBLISHED='<verified-published-commit>'
BASE='<fresh-maintained-base>'
PATH_IN_REPO=reviews/check.md
git -C "$REPO" rev-list --parents -n 1 "$OLD"       # require exactly one parent
git -C "$REPO" merge-base --is-ancestor "$OLD^" "$BASE"
git -C "$REPO" merge-base --is-ancestor "$PUBLISHED" "$BASE"
git -C "$REPO" diff --raw --no-abbrev "$OLD^" "$OLD" --
git -C "$REPO" ls-tree "$OLD" -- "$PATH_IN_REPO"
git -C "$REPO" ls-tree "$PUBLISHED" -- "$PATH_IN_REPO"
git -C "$REPO" diff "$PUBLISHED" "$BASE" -- "$PATH_IN_REPO"
```

Inspect every raw-diff entry: this example applies only when the entire unique delta is the
named file. Equal `ls-tree` entries prove historical path, mode, and blob equality. Then read
the current-file diff and the authoritative reason for its revision. If the review remains and
only its obsolete binding was intentionally replaced, restoring the old binding would regress
the maintained record. If the review was removed, its substantive findings changed without an
explained successor, or any unique delta remains unaccounted for, keep the ref for further triage.
Historical equality alone never proves current completeness or intent.

This is manual supersession evidence, not a MERGED verdict or permission to delete. A published
commit belonging to another ref must not be presented as this leftover's PR merge commit.
Retirement still follows Mode E: explicit authority for the exact target, the
[Preservation before retirement](#preservation-before-retirement) decision (skipping unnecessary
offline archive exports once content is proven delivered/superseded), current ref equality and
occupancy checks, plus the worktree checks below when applicable.

## Converging many branches to one main through single-writer windows

Use this READ-DO sequence when the outcome is not one deletion but a repository-wide convergence:
keep every unique behavior, preserve current WIP, and leave exactly one maintained `main`. A branch
list is a moving snapshot while other sessions are alive, so the start-of-task audit cannot double
as the deletion gate. Another active writer makes this sequence read-only: do not fetch, create
objects, update refs, export bundles, push/open PRs, or delete until the repository's existing
coordination proves quiescence and transfers exclusive writer ownership. A
[trial merge isolated to a temporary object directory](#run-a-trial-merge-without-writing-to-the-repository)
can still check frozen commit IDs. Hold writer ownership
through commit and final readback. If it is lost, stop and restart from a fresh authority snapshot.

The executing agent owns only the explicitly authorized slice of this sequence, not every object
the inventory reveals. `--verify-current` mechanically decides only whether exact ref tips stayed
unchanged; it grants no ownership. Unique-behavior and supersession judgments still require the
content evidence below and have no automatic enforcement.

**When another writer is active and exclusive ownership cannot be obtained, the "stay read-only"
rule above is about the SHARED checkout — it does not blanket-forbid every action everywhere, and
this paragraph narrows it without weakening it.** Split what "another writer is active" actually
threatens. Mutating the shared checkout's `HEAD`, index, or working tree stays fully off-limits
regardless of technique, because nothing can guarantee a concurrent `switch`/`add`/`commit` in that
same checkout does not race yours — this part of the rule is unchanged. A separate class of action
carries its own compare-and-swap guard and needs no shared-checkout ownership at all, because it
runs from your OWN independent worktree or clone and only succeeds if the state it names has not
moved since you read it:

- exporting a bundle from your own worktree (touches nothing shared);
- deleting a remote branch with an expected-tip guard —
  `git push --force-with-lease=<ref>:<expected-sha> origin --delete <branch>` — which refuses
  instead of racing when the remote tip is not the SHA you expected;
- opening a pull request from a linked worktree or your own clone (never touches the shared
  checkout's files);
- a hosted merge that names an expected-head-SHA precondition, which refuses rather than merging
  the wrong tip.

None of these authorize touching the shared checkout, and the CAS guard on each one is only as
good as how fresh the state it compares against is: re-read the current ref/tip **immediately**
before every one of these actions, not from an earlier snapshot — `--force-with-lease` protects
against a mover between your read and your push only when the SHA you pass came from your most
recent read, and an expected-head-SHA merge precondition is worthless if the "expected" value
itself is already stale.

### 1. Freeze the outcome and the first ref snapshot

Before interpreting the inventory, partition objects as follows:

- **change-authorized:** exact checkout/ref/PR targets this task may mutate;
- **inspect-only:** objects the evidence question genuinely requires reading but not changing;
- **excluded collaborator resources:** active or user-excluded worktrees/refs/PRs that this task
  may acknowledge by identity but must not inspect internally, back up, publish, merge, unlock,
  remove, or count as its own unfinished cleanup.

Generic phrases such as "take over", "continue", or "finish this" do not move an object between
sets. The user must name the additional object or otherwise make the expansion unambiguous.

For a discovery scope that includes independent task clones, run
`DEPTH=12 <skill-dir>/scripts/git_find_all_checkouts.sh /path/to/task-root`. Depth defaults to 4
and accepts integers from 1 to 1000. It counts the `.git` entry, so a checkout eight levels
below the search root needs at least depth 9. For deeper layouts, choose a nearer explicit root
or raise `DEPTH` within the supported range. State the roots and depth when reporting coverage.

Use read-only status when an audit is authorized to inspect a sibling worktree that is excluded
from retirement. Plain `git status` can refresh the index stat cache and change its mtime,
creating a false active-writer signal.

```bash
GIT_OPTIONAL_LOCKS=0 git --no-optional-locks \
  -c core.fsmonitor=false -c core.untrackedCache=false \
  -C "$WORKTREE" status --porcelain=v1 --untracked-files=all --ignore-submodules=none
```

Before using an inherited restriction to withhold an otherwise authorized action, the executor
reads its original user statement and adjacent exchange through the history owner. Bind the
restriction to its object, action, destination and review/expiry condition, with a source coordinate.
Local commit, repository push, shared-document upload and sending to a recipient are separate
actions: a restriction on one does not automatically cover the others. A handover's "the user
explicitly said" is not independent evidence. An ambiguous or unavailable source stays unknown
for the affected action; continue independently authorized work, and use a later explicit user
correction when it resolves the scope. Missing prohibition is not permission. This semantic
judgment is performed by the executor; no automatic scope detector is claimed.

Before spawning reviewers or interpreting refs, the sole writer performs one authority refresh,
including any required fetch, then freezes the exact local and remote-tracking refs and queries the
hosting service for its current branch list and PR heads. Keep the two inventories separate:
remote-tracking refs are a Git cache; the hosting API is authority for branches that exist on the
server. Record every exact tip SHA and give reviewers those immutable SHAs. If another writer is
active and ownership cannot transfer, hosting/API and existing immutable-object reads may inventory
what is already known, but the inability to refresh authority is a reported gap, not permission to
fetch concurrently.

For a selected or delegated classification batch and its subsequent closeout, the task owner freezes
the named canonical repository's common directory and every original ref/OID pair alongside that
snapshot. Keep intentionally retained refs as explicit original rows rather than dropping them from
the inventory. Pass the identity and manifest to the reviewer; the receiver must not rebuild the
expected identity or target list from its own cwd. Freeze the original manifest bytes' SHA-256 at
this same preparation, and never reconstruct a smaller final subset and call it the original.
Two independent clones may share the same remote and base but hold different local refs.

```bash
# REPO is the already authorized canonical checkout; TASK_DIR is its existing external scratch.
(
COMMON_DIR=$(git -C "$REPO" rev-parse --path-format=absolute --git-common-dir) || exit 2
BASE=$(git -C "$REPO" rev-parse --verify 'origin/main^{commit}') || exit 2
# Replace this explicit list with the selected, inspect-authorized refs; a missing ref is an error.
for ref in refs/heads/feature-a refs/heads/feature-b; do
  oid=$(git -C "$REPO" rev-parse --verify "$ref") || exit 2
  printf '%s\t%s\n' "$ref" "$oid" || exit 2
done > "$TASK_DIR/targets.tsv" || exit 2
test -s "$TASK_DIR/targets.tsv" || exit 2
python3 -c 'import hashlib, pathlib, sys; print(hashlib.sha256(pathlib.Path(sys.argv[1]).read_bytes()).hexdigest())' \
  "$TASK_DIR/targets.tsv" > "$TASK_DIR/targets.tsv.sha256" || exit 2
(cd "$REPO" && bash "$SKILL_DIR/scripts/git_classify_refs.sh" --base "$BASE" \
  --expected-common-dir "$COMMON_DIR" --target-manifest "$TASK_DIR/targets.tsv")
)
```

The task owner runs this recipe with absolute input paths. Its checked prerequisites stop the
subshell before classification when repository/base resolution or manifest/hash creation fails;
an old manifest or hash must not become a successful substitute. The `.sha256` file binds the exact
first frozen bytes: closeout passes that recorded value rather than recomputing a hash from a later
manifest. If new evidence requires a different inventory, restart preparation and preserve the prior
evidence instead of silently replacing the original. Trial merges can write unreferenced
Git objects, so this is not a repository-read-only probe: refs, index and working files stay
unchanged, but existing sole-writer coordination still applies.

Bound mode requires both options and nonempty two-column TSV with
full refnames and 40-hex OIDs; it cannot be combined with `--all-namespaces`. Missing, moved or
invalid targets return 2 instead of disappearing from the inventory; classification errors return 1.
Exit 0 means the selected objects were classified, including any `NEEDS-REVIEW` rows. Read
`expected`, `examined`, `needs-review`, `errors` and `scope_complete`; `classification_only=true`
never closes keeper adoption, worktree/ref retirement or the terminal-state checks below. There is
no mechanism here that judges an arbitrary agent's completion claim. Re-freeze before deletion.

Classify each change-authorized non-main ref by content. Use the trial-merge verdict first. For
NEEDS REVIEW refs, walk the supersession ladder above and open distinctive code/tests at authority.
`git cherry` may surface candidates, but every `+` after a squash merge is still only a hypothesis.
Merge or adapt the smallest unique behavior; never merge an old whole branch merely because it has
many `+` commits or a compelling name. Report inspect-only and excluded refs separately without
turning their existence into an action item.

Build the source contribution inventory from immutable refs, not the survivor's `git status`:
use `git diff --raw --no-abbrev -z <merge-base> <source-ref>` to select changed paths, then compare
their complete entries and behavior with the maintained survivor through the trial merge and
supersession checks above. The path list selects evidence; it does not prove containment.
A source-tracked build script or asset can be absent from the survivor while its physical copy is
ignored and ordinary status is clean. Include those paths explicitly when already authorized to
land them; otherwise retain the unresolved source ref. Do not retire it on a clean-status verdict.

### 2. Build keeper commits after exclusive ownership transfers

When another session or scheduler is actively changing files, do not switch, use the real index,
create objects with an alternate index, update refs, or publish a PR. Wait for the existing
coordination mechanism to quiesce that writer and transfer exclusive ownership. Once transferred,
build from the freshly fetched frozen base with Mode D's sole-writer alternate-index technique.
Preserve each candidate as an exact `(mode, object ID, path)` tuple from an immutable commit;
copying only blob bytes can silently strip executable (`100755`), symlink (`120000`), or gitlink
(`160000`) behavior. An owned temporary regular file may be hashed only after its intended
`100644`/`100755` mode is verified explicitly; symlinks and submodules must use the immutable-entry
route. Never hash a shared-worktree path attributed to someone else's WIP. Run the candidate's
deterministic tests and the exact hook/security gates that a normal commit would have run before
opening the PR, and retain exclusive ownership through push and final readback.

After a squash merge, do not compare commit SHAs: GitHub creates a new base-branch commit. If the
base did not otherwise move, equal tree IDs prove byte-identical landing. If it did move, compare
the owned path set or re-run the trial merge so unrelated base work does not manufacture a failure.
GitHub-side duplicate/superseded PR handling belongs to the `github-ops` skill.

**For a convergence PR specifically — one whose whole job is absorbing several old branches'
content into a single keeper commit — prefer a merge commit over a squash for landing it.** A
squash replaces every absorbed branch's own commits with one new-SHA commit, breaking ordinary
ancestry for each of them (the effect this document's opening section describes at branch scale, now
multiplied across every branch the convergence absorbed). A real merge commit keeps each absorbed
branch's original commits as ancestors of base: the hosting platform can then auto-detect and mark
each absorbed branch's own pull request (if it had one) as merged, and plain `git branch -d` — no
content check, no `-D`, no supersession ladder — succeeds for every one of them by ordinary
ancestry. The squash-vs-merge choice for the convergence PR's own content is unaffected; this is
specifically about *how the absorption itself lands*.

**Plumbing batch merge when the primary checkout has unrelated live dirty paths:** when merging a
batch of purely additive, conflict-free archive/review branches onto `main` while the primary
checkout holds unrelated dirty data files or cold-storage symlinks that must not be disturbed,
chain `git merge-tree --write-tree --merge-base` in the object store and construct one multi-parent
`git commit-tree` with `origin/main` plus each branch tip as parents. Before pushing, assert that
(a) `git -c core.quotePath=false diff --name-status origin/main "$MERGE_SHA"` contains only the
expected additive paths inside the disjoint target subtree, and (b) every absorbed branch tip
satisfies `git merge-base --is-ancestor <tip> "$MERGE_SHA"`. Push directly via
`git push origin "${MERGE_SHA}:refs/heads/main"` (letting pre-push hooks run), then update the
primary checkout with `git fetch origin main && git merge --ff-only origin/main`. If `--ff-only`
exits nonzero because a concurrent session committed on local `main` in the meantime, stop and
inspect `git log --oneline --left-right HEAD...origin/main` instead of resetting or rebasing out
from under that active writer.

### 3. Preserve refs and dirty WIP through different channels

This section creates refs, objects, external backups, or hosted state **only as a short-lived
rollback guard around an active convergence/rewrite step** (for example, saving a colliding
untracked file across a fast-forward and restoring it immediately after, or exporting a specific
ref whose exact pre-squash commit identity the user asked to keep). **Never use this section to
bundle multiple unreviewed branches or dirty worktrees into a single catch-all offline archive so
you can delete the live Git objects** — complete per-item content disposition (`LAND` /
`SUPERSEDED` / `DISCARD` / `KEEP`) first. Run it only while the
exclusive writer window from Step 1 remains valid. If another writer resumes, stop before the next
mutation; the frozen evidence remains useful, but it does not authorize continuing.

Freeze each authorized ref and full tip SHA independently of any backup. Apply
[the preservation decision](#preservation-before-retirement) to select the retained carrier or
required export. When an export is required, create and verify a repository-external bundle:

```bash
SKILL_ROOT="<absolute-loaded-git-safety-net-directory>"
"$SKILL_ROOT/scripts/git_export_before_drop.sh" \
  --branch "<authorized-ref-1>" --branch "<authorized-ref-2>" \
  --out "<external-backup-dir>"
"$SKILL_ROOT/scripts/git_export_before_drop.sh" --verify-current "<external-backup-dir>/branches.bundle"
```

For a linked worktree requiring export, select its branch. For a detached HEAD requiring export,
create one collision-checked recovery ref pointing at the recorded HEAD, then export that ref:

```bash
git update-ref refs/recovery/<worktree-id> <recorded-head> 0000000000000000000000000000000000000000
"$SKILL_ROOT/scripts/git_export_before_drop.sh" \
  --branch "refs/recovery/<worktree-id>" --out "<external-backup-dir>"
```

This pin is part of preserving the named retirement target; it does not authorize pinning other
danglers. Use `--all-refs` only for an explicitly authorized full-ref-topology operation. The
repository-wide loss audit is valid only when every worktree/ref/tag/stash/dangler it enumerates is
inside evidence scope, and the all-refs export only when every ref it captures is change-authorized.
Otherwise use the authorized checkout/ref's own status/HEAD/upstream checks plus targeted exports,
and make only a scoped-cleanup claim.

Bundles cannot preserve untracked bytes. Freeze an explicit dirty-path manifest, save tracked
changes as a binary diff, copy or tar the exact dirty/untracked paths outside the repository, then
extract to a fresh verification directory and byte-compare every declared path. Do not use stash,
a temporary clone, or a worktree as the backup mechanism.

For stashes already authorized as retirement targets, use the exporter's `--stash` / `--all-stashes`
route and its generated recovery script. **[recovery_playbook.md](recovery_playbook.md)** § Ladder
step 2 names the exact original-index, original-worktree, and original-untracked artifacts and
recovered layout. Never apply the original-index and tracked-worktree patches successively to one
index. This export is recovery preservation, not delivery evidence.

If the new base now tracks a path that was untracked WIP at the first snapshot, it will collide
with checkout materialization. Move that exact path to the verified external backup, update the
clean base, then restore the saved bytes; it should naturally become a tracked modification. Never
drop it because "main now has a file with that name."

If another writer is active, leave the real HEAD/index/worktree, object store, refs, and hosted
branches unchanged and postpone both local convergence and PR publication. When the existing
coordination restores an exclusive window, restart at Step 1, update only paths proven clean, or
restore the complete verified WIP set after materializing the new base.

### 4. Re-freeze immediately before deletion

While retaining exclusive writer ownership, fetch again, re-query hosting branches/PRs, and
re-enumerate local refs. Compare each tip with the frozen ref manifest and, when present, the verified
bundle heads. Recheck each exemption according to its class: the retained remote carrier still
contains each exact-object exempted commit, the verified `origin/main` base is at or ahead of the
audited SHA for each content-contained / hunk-verified `SUPERSEDED` item (no bundle created), and
explicit permanent-discard approval is on record for each audited `DISCARD` item.
A new branch, changed tip, lost carrier, or late PR inside the change-authorized set is new evidence:
stop and reclassify; rebuild a recovery export only when the new threatened state needs one. A newly discovered collaborator object
does not silently join that set; record it as inspect-only or excluded and rebuild only if the next
authorized destructive action could reach it. This is not an optional "final check"; it is the only
check that covers work created after the first audit.

Delete only refs whose current SHA still equals the verified snapshot. For remote branch deletion,
query the exact hosted ref one last time; then delete it through the normal push/API route and prune
stale local remote-tracking refs.

Before pruning, compare the authorized local tracking refs with a fresh hosted
branch list. For each ref whose hosted branch is absent, check whether its tip
or reflog reaches commits that the surviving refs will no longer reach. Pin
those commits under recovery refs before pruning. Recheck the hosted absence
and frozen local ref/OID pairs immediately before removal. Reclassify a
reappeared branch or changed tip, then verify that the pruned refs are gone and
the preserved commits are still reachable.

### 5. Prove the user-visible terminal state

If every local/hosted branch, associated PR head, and linked worktree path in the convergence set is
explicitly change-authorized, the task is complete only when all are independently true. Before any
terminal claim, reconcile every original inventory row and frozen path to an explicit outcome:
content delivered and current-consumer behavior verified, intentionally superseded through the
ladder, explicitly user-approved permanent discard after per-item content audit, intentionally
caller-retained, inspect-only/excluded and untouched, or unresolved. A
preserved export is recovery evidence, not delivery; every unresolved item remains unfinished.

- for local one-main, the primary checkout is attached to `main` and the entire current
  `refs/heads/` set contains only `main` at the intended commit;
- when hosted one-main is also in scope, the configured remote advertises only
  `refs/heads/main` at that same commit;
- every worktree designated for retirement is absent from both registration and disk. For a
  worktree designated for retention, verify its agreed path, HEAD and preserved content;
- the index has no staged residue from the convergence;
- every pre-existing WIP path still byte-matches its frozen source/backup, even if Git now reports
  a different tracked/untracked classification;
- when a recovery bundle or artifact was created, it still verifies and lists the retired exact tips
  until separately authorized artifact retirement completes.

After establishing the semantic and publication evidence above, bind the requested resource readback
to the first frozen manifest and its preparation-time hash:

```bash
# Repeat --absent-worktree per authorized path.
SKILL_ROOT="<absolute-loaded-git-safety-net-directory>"
EXPECTED_MANIFEST_SHA256=$(< "$TASK_DIR/targets.tsv.sha256")
"$SKILL_ROOT/scripts/git_verify_closeout.py" \
  --repo "$REPO" \
  --expected-common-dir "$COMMON_DIR" \
  --target-manifest "$TASK_DIR/targets.tsv" \
  --expected-manifest-sha256 "$EXPECTED_MANIFEST_SHA256" \
  --absent-worktree "<authorized-retired-worktree-path>"
```

Add `--keep-ref <full-ref>` only for an original-manifest ref intentionally retained by the current
outcome. It reports `caller_retained` plus original/current identity; it is not semantic-delivery
proof and grants no authority over another person's active WIP. Add `--absent-path <path>` only for
an exact artifact whose removal was separately authorized and is expected to have happened. When
the caller owns whole-primary closeout, `--expected-main <full-sha>` checks the primary's attached
`HEAD` and `refs/heads/main`, not floating `origin/main`; add `--require-clean` only when a clean
primary, including untracked files, is part of that authorized outcome.

For a local one-main outcome add `--only-main --expected-main <full-sha>` to the manifest
invocation. It also detects a branch another writer added after the inventory was frozen.
If the user included hosted branches, add `--hosted-remote <configured-name>` to the same
invocation. This queries the remote's advertised heads at closeout time. If a new branch
appears, resolve its ownership and content under the original authorization, then read back
the final state.

Exit 0 means every requested resource postcondition holds, exit 1 reports observed unresolved,
drift, presence, dirtiness, or mismatch, and exit 2 reports invalid input, Git failure, or unknown
state. Treat Git diagnostics as unknown even when Git exits 0. Rely on the helper's per-command
filesystem-monitor override to avoid invoking repository callbacks. Every JSON result retains
`resource_postconditions_only=true` and
`business_content_delivery=not_assessed`. The helper does not prove that the initial inventory was
complete, semantic/business delivery, or deletion authority. Hosted verification covers the
advertised branches of the named remote at the time of the query. The helper rejects a
manifest whose bytes differ from the first recorded hash; never supply a new hash for a reduced
final subset and call that subset the original.

Tags, stashes, and dangling commits do not block a branch/worktree convergence claim unless the
Outcome contract separately names them as retirement targets; preserve or report them under their
own scope.

When collaborator resources are inspect-only or excluded, do not claim repository-wide one-main
convergence. Report **scoped completion** instead: the authorized refs/PRs are merged or retired,
the maintained main identities agree, and every excluded branch/worktree/PR is listed as untouched.
Those exclusions are not blockers and must not be deleted to make a count reach one. Counts and
checksums support these claims; they do not replace them.

### Verify a scoped delivery

Use the original task inventory and reconcile any task-created additions, such as the publication
branch, before the first retirement. Bind exact refs and tips in the frozen manifest and list the
worktree paths, task-owned staged or unstaged changes, and scratch paths that require disposition.

1. **Content.** Read the intended upstream's current commit and verify that the accepted change
   survived there. Use the [current-base containment procedure](#per-branch-verdict-procedure) or
   the bound `git_classify_refs.sh` run for a frozen set. Confirm the running consumer when the
   task includes usage or activation.
2. **Canonical checkout.** Verify the expected branch and commit with `--expected-main <full-sha>`
   when the requested checkout is the primary on `main`. For another canonical checkout or mainline,
   independently read its symbolic HEAD, HEAD SHA and exact local ref. Compare its real index and disk
   with that same commit for the task's materialized paths. Check
   `git --no-optional-locks status --porcelain=v1 --untracked-files=all -- <task-paths>` for
   remaining staged, unstaged and untracked entries, then reconcile known ignored paths from the
   inventory. Use `--require-clean` only for a requested clean primary. When alignment is pending,
   use the project's fast-forward or [guarded checkout recovery](prevention_practices.md#guarded-checkout-recovery)
   workflow after writer coordination and repeat these reads.
3. **Task resources.** Run the verifier above on the frozen task-ref set with each required
   `--absent-worktree` and `--absent-path`. Inspect the examined counts and each postcondition.
   For a named hosted branch, query its exact full ref on the verified remote separately.
   `git ls-remote --exit-code --heads <remote> <full-ref>` exits 2 for no matching ref. Use
   `--only-main` only for the expressly authorized repository-wide outcome. When no task ref was
   created or selected, record that from the inventory and check the named paths and checkout
   directly. The verifier's manifest is intentionally nonempty.

If upstream contains the change but local `main` is behind, a task worktree remains registered, or
a task file is still unstaged, the result is **in progress**. Reconcile the canonical checkout,
finish the file disposition, or retire the exact checkout after preservation, according to the
failing check. Call an in-scope action **waiting** only when progress depends on a specific external
event. Record its actual owner, tracking carrier, signal and next follow-up time, and resume from
that signal. A waiting task still has an unmet condition.

Call it **complete** once every requested check holds and every in-scope exception has its agreed
disposition. For retained or concurrent work outside the task, record its exact path or ref and who
owns it, using coordination evidence. Leave it in place. For example, a landed fix whose temporary
branch and worktree are absent can close while a teammate's unrelated worktree remains active, if
the requested canonical state also passes and that worktree is outside the retirement scope.

### 6. Retire task-owned temporary recovery artifacts

Treat recovery-artifact retirement as a separate destructive phase after convergence, never as an
implied final line of the initial "one main" request. A verified bundle, diff, copied file, or
metadata archive is a temporary safety net only after the underlying payload is independently
accounted for; before that, it may be the sole surviving copy of the work.

Classify every exact artifact path recorded by this task before proposing cleanup:

| Payload status | Terminal action |
|---|---|
| Every ref, diff, copied byte, and metadata item is on the maintained survivor or proven intentionally superseded | Eligible for separately authorized retirement after stating that deletion removes this recovery route |
| Any content exists only in the backup | Keep its only recovery copy. Check separately whether the user requested delivery and where they can use the content. |
| Any content is unresolved, or one artifact mixes cleared and unresolved payloads | Keep the whole artifact; do not let the cleared entries authorize deletion of the unresolved ones |

For example, a retired branch may contain a useful study, an obsolete roadmap and a prototype.
When the user asked to deliver valuable work on `main`, compare each item with the current project.
Publish the missing study and its supporting evidence through the project's research index. Follow
the link on the published `main` and open the report. Keep today's roadmap in force. If the product
already supports the prototype's workflow, identify the live entry and the check that demonstrates
it before marking the prototype superseded. An inventory-only request ends with those findings
and the recovery location.

Use the same evidence that cleared the source: trial-merge or the supersession ladder for refs;
blob/path comparison for committed content; byte hashes or symlink targets for copied dirty and
ignored paths; and the clone-retirement receipt for clone metadata. Re-run `git bundle verify` and
`git bundle list-heads` before retiring a bundle, then map every listed identity to its content
proof. Recoverability alone is not delivery evidence.

Obtain deletion authority for the exact files or one exact task-exclusive backup directory. Show
the paths, their classification, and the lost recovery route. Do not infer this authority from age,
inactivity, successful convergence, or authorization to delete the original refs/worktrees/clones.
Do not sweep a machine-wide backup root, delete a parent that may contain another task's material,
or create a persistent registry of recovery artifacts. If an exact directory was not freshly
created for this task or its inventory does not match this task's recorded artifacts, authorize and
retire individual paths instead.

A Trash/quarantine move keeps the artifact at a new path; verify the old path is absent and the new
path is readable, but report that recovery material remains. Claim artifact retirement only after
an explicitly authorized permanent removal. Then perform a separate filesystem readback for every
exact path, including the dangling-symlink case:

```bash
: "${ARTIFACT_PATH:?set one exact authorized artifact path}"
if [ -e "$ARTIFACT_PATH" ] || [ -L "$ARTIFACT_PATH" ]; then
  printf 'STILL_PRESENT %s\n' "$ARTIFACT_PATH" >&2
  exit 1
fi
printf 'ABSENT %s\n' "$ARTIFACT_PATH"
```

Choose the terminal claim from the user's current authorized outcome rather than treating these as
interchangeable states. **Retain recovery:** applies only to a pre-existing or explicitly
user-requested recovery artifact once every original item already has an explicit delivery,
supersession, discard, or live-retention outcome and the retained paths are named — never create a
single catch-all offline backup of unreviewed branches or dirty worktrees and claim "Retain
recovery" as closeout. **No leftovers in the authorized set:** that recovery set's continued presence is not a
lawful terminal state. Every original retirement target must be delivered, proven intentionally
superseded, or explicitly user-approved as permanent `DISCARD` after per-item content audit; no unresolved or backup-only payload may remain, and every separately authorized
temporary artifact must be retired and independently proven absent. Name maintained or
caller-retained refs explicitly instead of counting them as delivered. Inspect-only or excluded
active collaborator WIP stays untouched and separately reported; neither outcome expands authority
over it.

### Worked example — prove preservation after closing a batch of PRs

When asked whether a reconciliation lost work, start with the PR heads recorded
before the operation and the current maintained branch from the remote. Read the
original remote refs again and prove the reconciliation commits are ancestors of
the current main. Use the original head and its frozen merge base to derive each
PR's added paths. Check that union on main, including mode and blob IDs.

In an archive reconciliation, two image paths may intentionally keep newer
versions. Record those differences by path, resolve the old variants from the
original refs, and verify both sets of LFS payloads against their SHA-256 and
size. For links or historical filenames that must continue to work, check the
exact referenced paths. Follow the same owned-path, trial-merge, or supersession
checks above for modified or removed content.

Report source reachability and delivery on main as separate observations. A Git
blob match for an LFS pointer establishes the recorded object identity. An
actual byte check establishes whether the object is available and intact.
Document which payloads were checked. Investigate unexplained differences
before retiring a recovery ref.

## Production runtime WIP — land in batches before touching the runtime original

Use this sequence when a live service or scheduled job's checkout contains WIP and the authorized
outcome requires its unique content on `origin/main` before runtime cleanup. A runtime path is a
writer even when no process holds a file between runs. Reuse the project's existing coordination to
quiesce it and transfer exclusive ownership before any shared-checkout mutation. Without that
ownership, continue read-only classification and work in an independent tree; leave the runtime
original untouched.

1. **Classify against `origin/main`.** Freeze the runtime path, branch, full `HEAD`, tracked,
   untracked and ignored inventories, scheduler identity, and an exact path/type/hash manifest.
   Refresh the base only inside the authorized writer window; an offline cached base must be labeled
   provisional. Classify each path as an already-landed projection, unique WIP, stale older copy,
   or unresolved. Use current-base content and the supersession ladder, not filenames, age, or a
   dirty-status label. Ignored runtime output is not disposable merely because Git omits it.
2. **Copy into an independent task tree; do not move the runtime original.** Create the task tree
   from the frozen base and copy only the authorized unique payload, preserving relative paths,
   regular-file modes, symlink targets and other supported entry types. Verify source and copy
   against the manifest. Keep the runtime service and its files in place. Do not use stash,
   checkout, reset, clean, or a shared-index commit as transport.
3. **Review and merge the smallest complete behavior.** In the task tree, inspect the exact diff,
   run the affected tests and normal hooks, stage only the owned paths, and publish through the
   repository's normal review flow. Merge the exact reviewed SHA. Verify the fresh `origin/main`
   and current consumer contain every payload; a merged PR or preserved patch alone is not landing
   evidence.
4. **Only after landing, verify writer quiescence and the owning guarded synchronizer before touching runtime originals.**
   Recheck writer quiescence and file hashes against the Step 1 manifest, and confirm the owning
   guarded synchronizer is present and supports the target transition before mutating the runtime
   checkout (if unavailable, stop with runtime files untouched and report the gap). When cleanup is
   separately authorized, preserve the landed runtime payloads in a non-overwriting external hold
   (preserving structure and metadata) and verify hold hashes against Step 1's manifest: move
   colliding untracked files to hold and prove old-path absence, while handling tracked modified
   files according to the guarded synchronizer's contract (copying to hold rather than leaving
   unmanaged unstaged deletions if the synchronizer rejects missing tracked paths). If any payload
   is unresolved, leave it in the runtime tree and continue only independent authorized batches.
   Moving or copying to hold is retention, not deletion.
5. **Reconcile tracked runtime files to the verified target commit through the owning guarded synchronizer.**
   State the exact target commit up front: advance branch/`HEAD` to freshly verified `origin/main`
   when the runtime should move onto the landed commit, or reconcile to the frozen pre-existing
   `HEAD` only when the checkout is intentionally pinned. The project's synchronizer must reconcile
   branch/`HEAD`, real index, and working tree as one transaction. `git_align_checkout.sh` can
   materialize only working-tree files already proven reproducible; it does not advance `HEAD`,
   repair the real index, or authorize cleanup. Never substitute `git reset --hard`, `git clean`,
   or a broad restore. Independently read back `HEAD`, affected index entries, and disk bytes, and
   prove unrelated WIP and the hold survived.

Completion requires every original runtime path to be landed, intentionally superseded, or
explicitly retained; the runtime original must remain unchanged through the review-and-merge step;
hold copies and surviving unrelated WIP must match Step 1's frozen WIP manifest; and the resulting
`HEAD`, affected index entries, and reconciled tracked files must match the verified target commit.
Retain the hold until its separate retirement authority and content-level postconditions are
satisfied.

## Independent clone retirement — preserve refs, metadata, and borrowed objects

An independent clone is not a linked worktree. Git has no registry connecting it to the checkout
you intend to keep, so `git worktree list`, the survivor's branch inventory, and the survivor's
loss audit cannot prove that deleting it is safe. A clean `git status` covers only one layer; the
clone can still be the sole owner of a ref name, reflog-only commit, stash, ignored file, hook, or
repository-local configuration.

`git clone --shared` adds one more asymmetry: the clone starts with no objects of its own and reads
the source through `.git/objects/info/alternates`. Git's official `git-clone` documentation calls
this potentially dangerous because source-side maintenance can prune borrowed objects and corrupt
the clone; `git repack -a` is the documented way to break that dependency when the clone will be
kept. For retirement, an empty local object directory is therefore **not** evidence that the clone
contains nothing — its refs remain unique state even while their objects live elsewhere.

Apply the [checkout retirement hazard checks](#checkout-retirement-hazards), then use this
READ-DO sequence for one explicitly authorized clone:

1. **Name the survivor, clone, and external evidence directory.** The directory must be a fresh absolute
   path outside both repositories; reusing an existing directory can mix two audits while looking
   valid. Confirm the clone has a `.git` directory. A `.git` file is a linked worktree and belongs
   to the worktree-retirement procedure below.
2. **Prove existing preservation before creating payload:**

   ```bash
   scripts/git_prepare_clone_retirement.sh \
     --clone <absolute-clone> \
     --survivor <absolute-kept-checkout> \
     --out <new-external-evidence-dir>
   ```

   The helper is intentionally non-destructive. It refuses tracked/untracked changes, ignored
   physical files, stashes, reflog commits with no current ref, shallow history, every clone-only
   unreachable object reported by `git fsck`, partial/promisor clones, any attached linked worktree,
   local submodule repositories, and known clone-private Git LFS/annex object stores that require
   their own audit. The promisor check happens before object traversal and the helper exports
   `GIT_NO_LAZY_FETCH=1`, so bundle creation cannot silently hydrate missing objects into the clone
   it promised not to mutate. A repository using another extension-managed object store must name
   and audit that store separately; a core Git bundle cannot prove those bytes exist elsewhere. The
   helper also refuses tracked content filters, repository-local `include.path` / `includeIf`
   config, and local `core.hooksPath` overrides rather than pretending their external processes or
   closure were archived. Every Git call disables repository `core.fsmonitor`, untracked-cache
   refresh, and optional locks. Index flags that can hide working bytes also stop preparation.
   The default survivor proof additionally refuses unknown operation/metadata state.

   The default branch requires every object visible in the clone, including borrowed and
   unreachable objects, to remain reachable from the survivor's current refs. Mere object
   existence and content-only squash containment do not pass. The survivor must have complete,
   intact history and an independent object store outside the retiring clone: alternate object
   stores, symlinked object paths and partial/shallow survivors stop this branch. A linked survivor
   may use its retained common directory outside the clone. The helper freezes exact clone HEAD,
   refs, symbolic-ref topology, reflog identities, survivor identity/refs and metadata manifests.
   It writes no history bundle. Matching metadata stays in the survivor; only differing
   config/hooks/info, reflog and other supported metadata roots enter `repo-metadata.tar`, bound
   to a SHA-256 digest. An equivalent clone/survivor pair reports `PAYLOAD none` and creates no tar.
   Its `READY_TO_RETIRE ... objects=<count>` reports the positively examined object count.

   `SURVIVOR_INCOMPLETE` leaves the evidence directory absent. Preserve only the missing work
   through the existing targeted-ref/file procedure, then prepare again. A clone-only ref name
   whose objects are already retained needs only its recovery manifest. Never turn a gap into an
   automatic full-history export. When the authorized recovery requirement actually needs a
   self-contained export, explicitly add `--full-backup`. That compatibility branch still creates
   `all-refs.bundle` without revision exclusions, verifies it, checks every advertised ref/HEAD,
   and preserves config/hooks/info as before. Its bundle has no restore prerequisites; the
   regression suite verifies it from an empty bare repository. Previously prepared full-backup
   directories remain readable by `--verify-current`.

   Both success signals prove preservation only at that instant. Neither supplies deletion
   authority. Keep the evidence directory through removal and its postconditions; it is the
   recovery consumer's ref/topology/metadata map, not another copy of repository history.

   Recover the default branch from the retained survivor's exact objects: initialize a recovery
   repository with an unborn branch name outside the frozen ref set, then fetch every
   `<OID> <ref>` in `refs.manifest` from that survivor. Restore the recorded `head.oid` and
   symbolic HEAD target (or detached HEAD) from the manifests. Restore matching metadata from the
   retained survivor and overlay the metadata roots listed in `metadata-roots.manifest` from the
   optional archive. Inspect config
   paths before activation; old clone paths are not automatically valid at a new location.
   A full-backup recovery instead fetches those objects from `all-refs.bundle`.
   Neither source recreates symbolic-ref topology. Replay each `<name> <target>` line with
   `git symbolic-ref <name> <target>`, then read every target back. A bundle-only restore that turns
   `refs/remotes/origin/HEAD` or another symbolic alias into a direct ref is not complete.
3. **Verify retirement authority under the SKILL Outcome contract.** Do not extend a narrower
   cleanup request or another clone's approval to this target or consequence. Use the consequence
   already authorized for that exact clone. When exact removal is covered and preservation passes,
   do not create another quarantine copy or bundle merely for entering this procedure. Otherwise
   prefer a recoverable OS Trash/quarantine move; permanent deletion remains a separately
   authorized consequence. Neither mode of this helper moves or deletes anything.
4. **Freeze the exact action target, then run process occupancy as a separate probe.** For a move,
   resolve one absolute, unique quarantine/OS Trash destination, prove it does not exist, and select
   a no-clobber move form now. For authorized removal, freeze the exact clone path and consequence.
   Do not target the clone's parent unless a separate inventory proves
   that parent contains nothing else. Then finish every preliminary Git command.
   On macOS, run `set -o pipefail` in the probing shell, then bound diagnostic
   output with `/usr/sbin/lsof +D <absolute-clone> | /usr/bin/head -40`; use the
   platform-native equivalent elsewhere. On macOS, exit 1 with both stdout and
   stderr empty is the no-occupant result; the same status with a diagnostic is
   a failure. Any reported row, truncation, `lsof` failure or unknown result
   stops retirement: the bound limits display, not the idle criterion. A process result gathered in parallel with another Git probe can be the
   auditor observing its own sibling process, so it cannot authorize a move. Any genuine writer or
   unknown occupant stops the retirement. This occupancy probe, the worktree-retirement probe
   below, and the shared-file writer probe in `references/prevention_practices.md` all stop on a
   genuine writer or unknown occupant; change the criterion in one, change it in the others.
5. **Re-freeze, then make the authorized action the next operation:**

   ```bash
   scripts/git_prepare_clone_retirement.sh --verify-current <external-evidence-dir>
   ```

   It fails if refs, reflog identities, metadata bytes/types/modes, physical state, linked-worktree
   or submodule inventory, symbolic-ref topology, unreachable objects, promisor/extension-store
   state or source/survivor identity changed. The default branch additionally rechecks the
   survivor's frozen refs/metadata, its independence and the complete object-coverage proof;
   full backups recheck bundle bytes and heads. Prepare fresh evidence after a failure; do not
   edit the receipt. After successful final verification, remove exactly the authorized clone or
   move it to the frozen destination with the selected no-clobber form. Do not recheck the
   destination first; a move itself must refuse a race-created destination. The selected action
   must be the next operation: another probe would reopen the race the final verification closes.
   No unlocked filesystem sequence can remove
   the last verify-exit-to-move interval; if a writer or automation may still start in that interval,
   stop instead of claiming safety. Treat postconditions—not `mv`'s exit code—as authority: the old
   path must be absent; a move also requires the quarantine path to contain the clone's `.git`
   directory. Do not target the clone's parent unless a separate inventory proves that parent
   contains nothing else.
   Keep the external evidence/required recovery set through readback. Retire payload later only
   through § Retire task-owned temporary recovery artifacts; removal alone does not clear it.
6. **Verify the user-visible result.** The survivor's HEAD/index/worktree must be unchanged; the
   old active path is absent; a moved clone is readable at its new path. For survivor-backed
   preservation, resolve every frozen identity through the retained refs again, check the recorded
   matching metadata and any unique metadata archive. For full backups, rerun `git bundle verify`
   and compare `git bundle list-heads` with the frozen identities. Keep `symrefs.manifest`
   available for topology replay. Report this as scoped clone retirement,
   not as proof that no other checkout exists anywhere.

If the clone must remain active instead of being retired, stop this procedure. For a shared clone,
use the official dissociation path (`git repack -a`) and verify it no longer depends on alternates;
that is a different outcome from clone retirement and should not be smuggled into cleanup.

## Preservation before retirement

Use this decision for named branch/worktree retirement, including the convergence procedure above.
**Never create a single/blanket offline backup archive (`git bundle` + diff + untracked dump) to
retire unreviewed branches or dirty worktrees without per-item disposition.** First audit every
unresolved branch and dirty worktree against fresh `origin/main` into `LAND`, `SUPERSEDED`,
`DISCARD`, or `KEEP` (leave unresolved/active items in place as real Git objects rather than
parking them in an offline graveyard). Apply the preceding clone procedure's complete survivor proof to independent clones; branch-tip
ancestry alone cannot exempt their metadata, reflogs or unreachable objects. Submodule repositories,
stashes and unique uncommitted bytes retain their own preservation procedures.

1. Refresh the exact remote main, resolve it locally and verify its hosted SHA with a separate
   remote query before freezing the authorized ref (or detached HEAD), its full 40-hex tip and
   retained carrier. To use remote main as the exact-object carrier, require
   `git merge-base --is-ancestor <tip> <verified-main-sha>` to exit 0.
   Check command errors separately from a genuine non-ancestor result.
2. When that exact commit remains reachable through the retained remote main, or every change has
   already been proven content-contained / hunk-verified superseded on `origin/main` (and the user
   does not specifically require retaining pre-squash commit OIDs), and the checkout's
   tracked, untracked and ignored inventories contain no unique bytes threatened by removal, skip
   any offline history bundle. Record the refs, SHAs, and per-item content verdicts in the task
   manifest instead. Keep exact-object vs. content-only containment distinct: squash/content-only
   containment does not preserve the pre-squash commit SHA, so create a targeted export only if the
   user explicitly needs that historical SHA preserved.
3. Otherwise — only for a genuinely threatened single-target rollback guard around an active
   destructive step, or an explicit user-requested export of a named item — preserve the unique
   state through its existing recovery procedure. Prefer an existing
   durable carrier before choosing a history export. A content-contained squash tip whose exact
   identity is explicitly required needs a durable ref or verified export; do not
   infer that the replacement commit preserves every original object. Preserve unique ignored/dirty
   bytes separately only when needed for an authorized single-target step, never to sweep-delete
   unreviewed dirty worktrees into an offline graveyard.
4. `git_export_before_drop.sh --branch <ref>` includes all reachable ancestors, even for a tiny
   branch diff. Before a required export, inspect the selected revision/object set and its size
   (for example `git rev-list --disk-usage --objects <full-ref>`; this is an estimate of selected
   stored objects, not the final bundle size), destination reserve and restore dependencies. Do not
   call `--branch` incremental. An explicitly selected incremental bundle requires its prerequisite
   objects at restore time; verify that recovery before relying on it. Do not silently change the
   existing helper's self-contained export contract.
5. Immediately before deletion, require the current authorized tip to equal the frozen SHA and
   independently recheck its pre-removal precondition by disposition class: (a) for an exact-object
   carrier exemption, recheck the retained remote carrier still contains `<tip>`; (b) for a
   content-contained / hunk-verified `SUPERSEDED` item with no bundle, recheck `origin/main` still
   resolves at or ahead of the audited SHA without regression; (c) for an audited `DISCARD` item,
   confirm the per-item content summary and explicit user permanent-discard approval are recorded.
   A moved ref, lost carrier, or reverted base reopens classification; the absence of a bundle does
   not remove this final gate. After removal, verify the matching postcondition: the commit still
   resolves through its retained carrier or required recovery artifact for (a), the audited
   `origin/main` base still resolves at or ahead of the audited SHA (pre-squash OID intentionally
   waived) for (b), or the retired ref is absent for (c).
6. When the retained carrier is an annotated archive tag, independently read back both remote
   identities before deleting the branch: `refs/tags/<tag>` must equal the local annotated tag
   object, and `refs/tags/<tag>^{}` must equal the frozen branch tip. A read with both exact patterns,
   `git ls-remote --exit-code <remote> refs/tags/<tag> 'refs/tags/<tag>^{}'`, returns these rows
   for an annotated tag; preserve command failure and missing rows as unsatisfied evidence. Comparing only the
   peeled commit also accepts a lightweight tag and does not prove that the agreed annotated
   archive object was retained. After branch deletion, verify that the branch is absent and both
   tag identities still resolve.

### Checkout retirement hazards

- **Shared worktree admin directory.** Read the candidate checkout's `.git` file and resolve its
  `gitdir:` target. Read `<admin>/gitdir` and resolve its back-pointer to the registered checkout's
  `.git` file. Resolve relative paths against the directory containing each pointer. If a copied
  or orphaned checkout points to the same `.git/worktrees/<name>` as an active linked worktree,
  never run `git worktree remove` on the orphan. That would remove the active worktree's admin
  metadata. Leave the shared admin directory intact and resolve ownership before touching either path.
- **Child worktrees and external symlinks.** Run `git worktree list --porcelain` on an independent
  clone before retiring it. Retire authorized child worktrees before the parent clone and check
  dependent `gitdir` and `objects/info/alternates` paths. Keep the parent while a retained checkout
  still depends on it. Enumerate symlinks without following them,
  starting with `find "$TARGET" -maxdepth 3 -type l` and extending the scan if cleanup reaches
  deeper. Resolve links such as `node_modules` or build directories. After preservation, unlink
  authorized external links by their link paths before recursive cleanup, leaving their targets intact.
- **Temporary path drift.** OS temp cleaners can remove or partially empty a checkout under `/tmp`
  or `/private/tmp` between audit and retirement. Immediately before retirement, recheck existence,
  the resolved Git directory, HEAD and [read-only status](#1-freeze-the-outcome-and-the-first-ref-snapshot)
  as part of the final verification. If a path vanished or changed, refresh the evidence before
  acting. Keep long-lived working copies and isolation worktrees in persistent directories.

## Worktree retirement — prove the checkout is disposable before removal

A linked worktree is both a checkout and a ref boundary. A clean branch elsewhere does not prove
the worktree itself has no uncommitted files, and a detached worktree HEAD is absent from ordinary
`--branches` checks. Apply the [checkout retirement hazard checks](#checkout-retirement-hazards)
before this sequence:

1. **Inventory and identify the primary checkout:** run `git worktree list --porcelain`. Keep the
   first/primary checkout; select only the exact linked path the user intends to retire. Record
   the kept checkout's HEAD and existing index/worktree state for unchanged-state readback; do not
   clean or normalize unrelated WIP there. A Git
   worktree lock prevents pruning, moving, and deletion; it is not an ownership lease or deletion
   authority. If its reason says the worktree is active, or the user assigns it to another worker,
   stop before inspecting its contents and do not unlock it as a workaround. A checkout that a
   scheduled job runs from is also in use, although it looks idle: no process holds it between runs,
   and its files stop changing once it is pinned. Before retiring, search the scheduler definitions
   for its absolute path (launchd plists in `~/Library/LaunchAgents`, `crontab -l`, systemd units).
   Use **bidirectional ancestor-prefix matching** rather than exact string or single-parent `dirname`
   equality: a plist often pins a parent task root (such as `~/.local/share/<task-dir>/`) while linked
   worktrees live two or three directories deeper (for example `.../<subtask>/artifacts/source`), so
   a match holds whenever a scheduled path is an ancestor prefix of the worktree path or vice versa.
   Exclude generic container roots (`$HOME`, `~/.local`, `~/.local/share`, `~/.local/state`,
   `~/workspace`, `/tmp`, `/Volumes`) from matching as scheduler ancestor prefixes so a job pointing
   under a shared parent directory does not falsely lock unrelated worktrees.
   Also trace one hop through wrapper scripts: a launchd plist or cron entry often runs a driver
   script whose body — not the plist itself — pins the linked worktree path (for example
   `MIRROR_REPO="$HOME/workspace/.../<worktree>"`). Search the scripts referenced in scheduler
   `ProgramArguments`/cron commands (and the user's automation script directory) for the worktree
   basename and branch name before concluding an idle worktree is unreferenced.
   Real case: a detached "deploy" worktree with no open handles and no file change in ten days was
   the working copy of a LaunchAgent that ran every 30 minutes.
   When batch-retiring a large set of verified-landed local branches (`ANCESTOR` / `LANDED-AT-MERGE`
   with no `clean-changes:` regression / `MERGED-CONTENT`), separate zero-checkout refs (`pure`
   branches with no linked worktree, `prunable` worktrees whose directory is already gone, and
   verified-clean ephemeral `/private/tmp/` worktrees) from persistent task-directory or dirty
   worktrees: retire the first tier safely while keeping persistent/scheduler-rooted and dirty
   worktrees for individual review.
   Check known consumers outside the checkout too: task manifests, artifact indexes or local
   release receipts can store its absolute path, including files in another repository's Git
   metadata. Search the exact path only in the task's known consumer stores; do not infer global
   non-use from a clean status, no open handles or a scan of tracked files alone. Resolve each
   live reference through its owning workflow before freezing retirement evidence. For Skill
   release receipts, resolve the installed Skill Creator or its verified source and use
   [the archive relocation procedure](https://github.com/daymade/claude-code-skills/blob/main/daymade-skill/skill-creator/references/release-readiness.md#retire-a-temporary-review-checkout).
   It is a separate owner, not a bundled tool; unavailable required relocation keeps the
   checkout pending rather than authorizing ad-hoc receipt repairs.
   Distinguish an already obsolete record from a live dependency: preserve its original evidence
   and report its existing validation limit without inventing a new release approval. Recheck
   relocated consumers after removal; unknown required consumer coverage stops that retirement.

   Apply these additional guards before batch-retiring clean `ANCESTOR` worktrees or
   fast-forwarding a shared primary checkout:
   - **Fresh 0-commit concurrent worktrees (false-positive `ANCESTOR`):** a worktree just
     created from `origin/main` by another active session has zero commits ahead and zero dirty
     files, so `merge-base --is-ancestor` reports `ANCESTOR`. Skip any worktree whose directory
     or `.git` pointer file `mtime` falls within a recent activity window (for example, 4 hours)
     unless its exact PR/task is verified closed and retired.
   - **Externally managed and runtime worktrees:** exclude host-application worktree stores
     (such as `~/.codex/worktrees/`), live service/runtime producer checkouts, and external
     archive mounts (`/Volumes/...`) even when clean and `ANCESTOR`, so cleanup never corrupts
     external tool registries or live runtimes.
   - **Non-destructive `main` alignment on a shared primary checkout:** when the primary
     checkout is on a stale `main` with mixed dirty files (for example when local symlinks
     consume it), split tracked files that satisfy both `git diff --quiet origin/main -- <path>`
     and `git diff --cached --quiet -- <path>` as landed residues before
     `git merge --ff-only origin/main`, and preserve genuinely unlanded
     hunks via patch export → fast-forward → `git apply` with before/after SHA-256 verification.
     When another live session has the primary checkout on a feature branch, update the
     non-checked-out `main` ref non-invasively via `git fetch origin main:main` without moving
     `HEAD` or touching the working tree.
2. **Inspect tracked and untracked state in the linked checkout itself:** run
   `git -C <worktree-path> status --porcelain=v1 --untracked-files=all --ignore-submodules=none`.
   The output must be empty. Do not substitute the primary checkout's status. Before declaring a
   non-empty status genuinely dirty or reaching for `--force`, classify verified false-dirty
   patterns separately from real WIP: (a) pure ` D`/`D ` deletions in an authorized sparse checkout
   where zero modified, untracked, or non-disposable ignored entries exist, and (b) transient SQLite
   `-shm`/`-wal` sidecar files adjacent to a tracked test fixture database when `lsof` reports no
   open handles and no other dirty paths exist. Only after proving every non-clean line falls
   strictly into these verified classes — and completing Step 3's ignored-file inventory — is a
   targeted `git worktree remove --force` appropriate. Enumerate the
   gitlinks and `git submodule status --recursive`; inspect each initialized nested checkout with
   the same status command. Record each module's HEAD, gitlink SHA, resolved Git/common directory,
   local refs, symbolic refs, reflogs, and local object inventory. An uninitialized gitlink is not
   automatically an initialized repository: verify its directory and any retained module Git
   store separately. A failed inventory or unknown module path stops retirement.
3. **Inventory ignored physical files separately:** run
   `git -C <worktree-path> status --porcelain=v1 --ignored --untracked-files=all` and inspect every
   `!!` path. A normal clean status ignores this layer. So does `git worktree remove` itself —
   measured: it does not stop for an ignored file or warn about it, it deletes the file along with
   the directory. Bundle/archive/format-patch cannot reach this layer either. Freeze the complete
   ignored inventory before removal: expand ignored directories to leaf entries and record every
   relative path and entry type, including items classified as disposable. Compare the inventory
   with the actual `!!` listing and expanded directories. For every regular leaf, record
   `git hash-object --no-filters -- <path>`; use the [batch example](#batch-regular-file-hashes-without-dropping-manifest-entries)
   for a large regular-file set. For every symlink, record its `readlink` output. Stop on
   an unsupported special-file type. An entry is disposable on one of two grounds only: the primary
   checkout has the same relative path with byte-identical content (the same `git hash-object`
   output), or a named tool rebuilds it from tracked inputs alone (dependency caches, bytecode,
   virtualenvs, provider plugins). Check whether generated directories contain per-build files
   that the named tool cannot reproduce. Copy everything else — different content, no matching path in the
   primary checkout, or otherwise user-authored or uncertain — outside the worktree first with `cp -p`,
   preserving its relative path under the backup; hash, never read or print, a path that may hold a
   credential. Run the same hash/readlink check on each source and backup copy and require equality.
   Use `git check-ignore -v <path>` when the ignore rule itself is unclear. Apply this inventory,
   preservation and equality check inside every initialized submodule too; the superproject's
   ignored listing does not inventory the module's private files.
4. **Record the exact identity:** copy `git -C <worktree-path> rev-parse HEAD` and
   `git -C <worktree-path> branch --show-current`. An empty branch means detached HEAD, not "no
   work". Confirm the recorded HEAD resolves as a commit; when a branch is present, require that
   branch to resolve to the same SHA. Step 6 selects the carrier for this exact identity.
5. **Prove containment against a fresh base:** after the authorized fetch in the maintained
   repository, pin the fetched base as a full commit ID in `BASE_SHA` and use the full commit
   ID from step 4 as `RECORDED_HEAD`. Run
   `"$SKILL_DIR"/scripts/git_verify_branch_merged.sh --no-fetch "$RECORDED_HEAD" --base "$BASE_SHA"`
   from the maintained checkout. An ancestor/content-contained verdict proves the committed
   state is on the base. NEEDS REVIEW
   requires manual supersession triage or preserving the commit under a branch/ref.
   Finish preliminary ownership, scheduler and occupancy checks and any metadata-changing
   preparation before step 6 freezes its checkpoint. Do not fetch,
   move the carrier or change metadata afterward. If a required refresh or an external writer
   changes the frozen state, reclassify and prepare new evidence instead of weakening verification.
6. **Preserve threatened state:** apply [Preservation before retirement](#preservation-before-retirement).
   Retain the exact ref-to-SHA manifest even when no bundle is needed. For a supported linked
   worktree, select a fully qualified retained ref outside the retiring branch, then use the
   [helper reference](worktree-retirement-helper.md) for preparation, interrupted resume,
   rebase-withdrawal declarations and dependency-cache handling.

   If `prepare` refuses a materialized LFS file tracked by the linked superproject, use the
   [shared LFS proof](worktree-retirement-helper.md#materialized-files-in-the-shared-lfs-store)
   for that payload and continue with the manual preservation checks in this step.

   If an existing verified ref covers the history, use it as `retained_ref` and omit creation.
   After a squash, main's replacement commit does not retain the original commit identities;
   within the exact task's preservation/removal authority, create a task recovery ref:

   ```bash
   primary="<absolute-kept-checkout>"
   target="<exact-linked-worktree>"
   target_head=$(git -C "$target" rev-parse --verify 'HEAD^{commit}') || exit 1
   retained_ref="refs/recovery/worktree-retirement/<unique-task-id>"
   git -C "$primary" update-ref "$retained_ref" "$target_head" "" || exit 1
   ```

   The empty old value requires a new ref; a collision stops this recipe. Keep the ref through
   removal and recovery readback. Creating it does not prove content delivery, authorize other
   targets, or authorize retiring the recovery ref itself.
   When a separate export is required, select the named branch or create one collision-checked
   `refs/recovery/<worktree-id>` at the detached HEAD, then verify its export.
   Do not pin unrelated danglers or use `--all-refs` unless
   separately authorized. Keep unique ignored-file copies from step 3 outside the worktree—the
   bundle does not contain them.
   For every local submodule repository threatened by removal, obtain preservation authority for
   that exact repository and preserve it independently. A superproject bundle records a gitlink,
   not the module's objects. Freeze its HEAD, refs/symbolic targets, reflogs and all physically
   owned loose/packed objects, including reflog-only and unreachable objects, plus their required
   dependency closure. With alternates, `cat-file --batch-all-objects` also enumerates the borrowed
   store; do not treat unrelated borrowed objects as threatened module-owned payload.
   [The resumable helper](worktree-retirement-helper.md) prepares and verifies complete metadata
   plus one self-contained object carrier for supported module layouts, reusing completed stages
   after interruption. The manual alternative is a module HEAD/ref bundle plus an external copy
   of complete resolved Git/common metadata and object stores. Scope preservation to the exact
   threatened, authorized module repositories, not unrelated primary-checkout files or the
   superproject's entire common directory. A ref bundle alone omits unreachable objects and
   reflog records. Verify copied paths, entry types, modes and hashes, then read back
   every frozen ref, reflog and object from the independent copy. An archived `core.worktree` or
   `commondir` pointer may still refer to the old location: record the original mapping and use
   explicit backup-local Git/work-tree paths for the recovery probe. Do not call the copy verified
   if it still depends on the source. Unresolved alternates, partial/promisor or extension object
   stores, shared module stores, unsupported file types, or incomplete recovery evidence stop
   retirement; do not deinitialize a module or delete its Git directory to evade this gate.
7. **Obtain deletion authority per the authority definition in the SKILL Outcome contract, then
   try normal removal:** run
   the tracked/untracked status check again. Then re-run the exact ignored-inventory command from
   step 3, expand directories the same way, and rebuild the ignored manifest. Its path set, entry
   types, regular-file hashes, and symlink targets must exactly equal the frozen step 3 manifest;
   any added or missing path, type change, content change, or link-target change aborts removal.
   Also require every preserved source and backup copy to match that manifest, and recheck all
   module identities, refs, reflogs, object inventories and backups from steps 2/6. When preparation
   produced a checkpoint, run its `verify-current --out <evidence-directory>`. When preservation
   used the shared LFS proof, rerun it against the same target and retained ref. Finish the Git
   probes before running the platform's process-occupancy probe against the exact target and any
   module Git stores removal threatens. On macOS, run `set -o pipefail` in the
   probing shell, then bound diagnostic output with
   `/usr/sbin/lsof +D <absolute-target> | /usr/bin/head -40`. On macOS, exit 1
   with both stdout and stderr empty is the no-occupant result; the same status
   with a diagnostic is a failure. Any reported row, truncation, `lsof` failure
   or unknown result stops removal: the bound limits display, not the idle criterion. Inspect its rows and diagnostics; any genuine process user or unknown result
   stops removal. Do not mistake a concurrent probe's own Git process for a user: run probes
   sequentially. Reconfirm no lock, scheduler use, or ownership conflict. Make
   `git -C <kept-checkout> worktree remove <absolute-worktree-path>` the next operation—no
   intervening command may reopen the race. If it refuses specifically because of submodules,
   follow the clean-submodule exception below. Every other refusal stops this procedure. Never use
   `rm -rf` or force to make a dirty/uninspectable worktree disappear.
8. **Verify the postconditions independently:** re-run `git worktree list --porcelain`, prove the
   exact path no longer exists, resolve the kept local branch if one exists, and re-run the
   recorded-HEAD containment check (or locate that HEAD in the verified bundle). These observations
   distinguish "checkout removed, history preserved" from a partial cleanup. Re-hash every copied
   ignored file at its backup-relative path and compare it with the pre-removal manifest; merely
   seeing a destination file is not an integrity check. Independently re-open each module backup,
   verify its bundle and frozen refs/reflogs/objects, and verify every copied module-private file.
   When preparation used the helper, run `verify-recovery --out <evidence-directory>` as well.
   Separately prove the kept checkout's recorded HEAD and index/worktree state are unchanged.
9. **Retire its branch separately:** prefer `git branch -d <branch>`. Worktree-removal authority
   does not authorize branch deletion. `git branch -d` judges containment against the branch's
   configured upstream, or the current `HEAD` when no upstream is configured; it does not
   necessarily test the freshly fetched maintained base. A shared checkout left on another branch
   can therefore refuse a branch whose content is already on `origin/main`. Do not answer that
   refusal with `-D`. Instead, after obtaining branch-deletion authority, fetch and resolve the
   maintained base to a full SHA, prove containment against that exact base (an ancestor check is
   sufficient; otherwise use the existing content-level trial merge and require that merging the
   branch adds no tree delta to the base), and immediately re-read the target branch. If it still
   equals the frozen full SHA and no worktree holds it, delete with compare-and-delete:
   `git update-ref -d refs/heads/<branch> <full-sha>`. A moved ref, failed proof or missing deletion
   authority stops the operation. This is a baseline-corrected alternative to the refusal, not a
   force-delete shortcut. If Git refuses after a
   proven squash/supersession case, require the [Supersession triage](#supersession-triage--is-this-leftover-a-live-wip-or-a-superseded-draft-mode-es-method) content proof, the
   [Preservation before retirement](#preservation-before-retirement) decision (creating a targeted
   export only when exact pre-squash identity is explicitly needed), and explicit deletion authority
   before `-D`. A worktree removal does not itself prove a remote branch may be deleted.

The recovery artifacts created in step 6 may later follow § Retire task-owned temporary recovery
artifacts. A copied ignored path that exists only in that backup keeps the artifact ineligible.

### Release a non-main branch while keeping its worktree at the same path

Use this when the owner explicitly wants to keep a particular linked worktree, including
its evidence or unfinished edits, at its original path and permits detaching its non-main
branch. Record the path, reason for retention, owner and what depends on the directory.
The procedure ends with a registered worktree at the same commit. Retiring its former branch
requires the separate branch disposition and recovery checks.

1. Match the canonical absolute path to its record in `git worktree list --porcelain -z`.
   From that path, resolve `--show-toplevel`, `--absolute-git-dir` and
   `--path-format=absolute --git-common-dir` with `git rev-parse`. Match the linked
   administrative directory and its `gitdir` backlink to the target, and the common directory
   to the kept checkout. Freeze the full symbolic `HEAD` (`refs/heads/…`) and commit OID.
   Verify the branch resolves to that OID and a durable recovery ref resolves to the same
   commit, or restore and resolve it in an independent repository from the retained bundle.
   Preserve unique working and staged bytes separately wherever recovery must cover them.
2. Obtain an exclusive window for the target worktree, its branch and recovery carrier through
   the final readback. Apply retirement steps 1, 2 and 7 to ownership, scheduler definitions,
   processes and locks. Stop if a live consumer needs the branch binding, a writer can resume,
   the worktree or index is locked, or Git shows a pending merge, rebase, cherry-pick, revert,
   bisect or sequencer operation. A momentary empty process list cannot ensure exclusivity.
3. Outside the checkout, save the following independent byte snapshots before and after the
   change. Run read probes with `git -C "$wt" --no-optional-locks -c core.fsmonitor=false`.
   Abort on any command error, even when its output file exists.

   | Snapshot | Source |
   |---|---|
   | Raw index | Copy the file resolved by `rev-parse --path-format=absolute --git-path index`. Record presence, path and bytes of any shared index from `rev-parse --path-format=absolute --shared-index-path`. |
   | Staged patch | `diff --cached --binary --no-ext-diff --no-textconv --ignore-submodules=none "$oid" --` |
   | Unstaged patch | `diff --binary --no-ext-diff --no-textconv --ignore-submodules=none --` |
   | Plain status | `status --porcelain=v1 -z --untracked-files=all --ignore-submodules=none` |
   | Untracked and ignored names, separately | `ls-files --others --exclude-standard -z` and `ls-files --others --ignored --exclude-standard -z` |

   NUL-delimited lists establish which names were present. For a content-preservation claim,
   also compare the retained files' byte hashes, modes and symlink targets, including any
   nested repository state needed for replay. Record the primary checkout's branch, OID and
   independent snapshots so changes there remain visible.
4. Use the frozen `wt`, `ref` and `oid` below. Inside the exclusive window recheck the
   registered identity, branch, OID and recovery carrier. The first command verifies the
   symbolic target and requires Git support for `symref-verify`. The second replaces only
   this worktree's `HEAD` and compares its old OID. Another branch can name the same OID,
   which is why the exclusive window must cover both calls.

   ```bash
   printf 'symref-verify HEAD %s\n' "$ref" | git -C "$wt" update-ref --no-deref --stdin &&
     git -C "$wt" update-ref --no-deref -m 'retain checkout at recorded commit' HEAD "$oid" "$oid"
   ```

5. Independently verify that `git -C "$wt" symbolic-ref --quiet HEAD` exits **1**, that
   the target's `HEAD`, its former branch and the recovery carrier still identify the frozen
   commit, and that its original registered path now shows `detached`. Compare every snapshot
   byte-for-byte, along with the primary checkout's original identity and state. Report the
   retained path, detached OID and separate disposition of its former branch. A resumed editor
   needs to establish a branch before continuing branch-based work.
6. If a postcheck fails, stop branch retirement, keep both sets of snapshots and keep the
   original branch, carrier and files. If identity and exclusivity still hold, the target
   still has a detached `HEAD` at the exact OID, and the branch remains at that OID, restore
   the original binding in one guarded transaction.

   ```bash
   printf 'verify %s %s\nsymref-update HEAD %s oid %s\n' "$ref" "$oid" "$ref" "$oid" |
     git -C "$wt" update-ref --no-deref --stdin
   ```

   Recheck the symbolic target, OID and all snapshots after restoring the binding. Preserve
   and report any remaining file or index differences for the owner. If a writer appeared or
   the guarded transaction refused, retain the observed state for recovery. A reset or checkout
   could overwrite the original working or staged bytes.

**Scheduled read-only mirror worktrees:** When a scheduled job depends only on a linked
worktree's directory path (for example, running `git fetch origin main && git merge --ff-only origin/main`
before executing a script from that tree) and the requested outcome is to leave only local
`main` with no extra local branches, confirm the job is idle and references no branch name,
detach the clean mirror worktree in place, and retire its redundant tracking branch.
`git merge --ff-only origin/main` continues to fast-forward a detached `HEAD` cleanly as long
as `HEAD` stays an ancestor of `origin/main` (before an imminent history rewrite, keep the
detached mirror at a pre-rewrite ancestor rather than advancing it to a tip about to be replaced).

### Archive a retained worktree without deleting it

If an unmerged or dirty worktree cannot reach empty status under the current
no-discard rules and its preservation commit is refused by the owning repository,
do not force removal or hide the changes. When the authorized outcome permits
retention but requires eliminating a temporary location, move the exact worktree
to a durable task archive:

```bash
git -C <kept-checkout> worktree move <absolute-old-path> <absolute-new-archive-path>
```

Resolve scheduler and process occupancy, known consumers and destination absence
before the move. Preserve external WIP patches/copies where required, but do not
treat preservation alone as deletion eligibility. Afterward require old-path
absence and new-path HEAD, branch, complete tracked/untracked status and WIP
hashes to match the frozen source; separately prove the kept checkout did not
change. The worktree still exists and is reported **archived**, not removed or
merged.

An explicitly retained branch may be renamed `archive/<task>` after immediately
confirming the moved worktree's current branch. This communicates retention; it
does not establish content containment or authorize deletion of the old remote
branch. Do not use archiving to bypass receipt migration, an ownership conflict,
or a requested destructive decision.

### Batch regular-file hashes without dropping manifest entries

Use this read-only Python 3.10+ example for the regular-file subset of the complete
ignored inventory. Pass the authorized checkout root, its frozen relative paths
and the absolute path of the installed Git binary already checked with
`git --version`. Keep symlinks and their `readlink` targets in the full manifest;
do not pass symlinks, directories or special files to this function.

```python
import stat
import subprocess
from pathlib import Path, PurePosixPath


def hash_regular_files(root, paths, git_binary):
    root = Path(root).resolve(strict=True)
    paths = tuple(paths)
    if not Path(git_binary).is_absolute() or len(set(paths)) != len(paths):
        raise ValueError("Require an absolute Git binary and unique paths")

    def stamp(rel):
        parts = PurePosixPath(rel)
        if not parts.parts or parts.is_absolute() or ".." in parts.parts or str(parts) != rel:
            raise ValueError("Require normalized relative paths")
        entry = root / rel
        if entry.resolve(strict=True) != entry:
            raise ValueError("Keep symlinks outside the regular-file batch")
        info = entry.lstat()
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("Require a regular file")
        return (info.st_dev, info.st_ino, info.st_mode, info.st_size,
                info.st_mtime_ns, info.st_ctime_ns)

    result = {}
    for offset in range(0, len(paths), 16):
        batch = paths[offset:offset + 16]
        before = [stamp(rel) for rel in batch]
        run = subprocess.run(
            [git_binary, "-C", str(root), "hash-object", "--no-filters", "--", *batch],
            check=True, capture_output=True, text=True,
        )
        hashes = run.stdout.splitlines()
        if len(hashes) != len(batch) or any(
            len(value) not in (40, 64) or any(c not in "0123456789abcdef" for c in value)
            for value in hashes
        ):
            raise RuntimeError("Incomplete or invalid hash output")
        if before != [stamp(rel) for rel in batch]:
            raise RuntimeError("File identity or metadata changed during hashing")
        result.update(zip(batch, hashes))
    return result
```

Preserve every returned path/hash pair in the existing manifest; require its key
set to equal the supplied regular-file set, not just a sample or total. An empty
mapping proves no inventory completeness by itself. Run the same recipe at each
source/backup root in the same Git object format, then compare corresponding
paths. Argument vectors preserve spaces, Unicode and newlines without shell
splitting; command errors abort the batch without returning a partial manifest.

Keep the original retirement gates: classify every physical leaf, preserve unique
bytes, check symlink targets, then re-freeze the full inventory immediately before
removal. Metadata checks do not lock files or make hashing atomic; detected change
requires a new manifest, and a possible writer still blocks retirement. Use batches
to reduce Git process launches, not to claim a measured speedup or permission to
delete anything.

### Clean-submodule exception — one force flag after a specific normal refusal

The [official `git worktree remove` contract](https://git-scm.com/docs/git-worktree#_commands)
allows force for submodule worktrees. The executing operator must read `git --version` and the
installed `git help worktree` removal contract, and retain the actual normal command's exit code
and stderr. A gitlink alone is not a reason to force: normal removal can succeed when its module
is uninitialized. This is a READ-DO branch for the exact already-authorized linked target, not a
general cleanup shortcut; the Skill has no automatic enforcement of its evidence gates.

Use `git -C <kept-checkout> worktree remove --force <absolute-worktree-path>` with **one** force
flag only when the installed Git contract permits it, the normal command refused specifically
because the target contains submodules, and all preceding gates passed. Immediately before that
retry, repeat steps 2/3/4/6/7's state, backup and occupancy comparisons and require the target and
every initialized module to have empty tracked/untracked status. Preserve the kept checkout's
recorded HEAD and existing index/worktree bytes; unrelated WIP there is not a removal target and
must not be normalized. Activity that can change the exact frozen target, refs or stores blocks
retirement; unrelated primary-checkout state alone does not. The exact target path, HEAD, module
mappings and inventories must still match the frozen evidence;
containment and recovery copies must still verify. An ignored item without a proved reproducible
source or verified external copy is incomplete preservation, even when Git calls the checkout clean.
The force removal must be the next operation, followed by step 8's independent readback and proof
that the kept checkout's recorded state is unchanged.

Target/module dirtiness, changed frozen evidence, or unknown, locked, occupied, excluded or
incompletely preserved target/store state stops this branch. A new refusal is a finding to explain,
not permission to escalate. Never add a second
`--force`, unlock the target, change file permissions, deinitialize modules, or fall back to `rm`
to bypass it. Preservation alone does not make a dirty worktree eligible; reconcile through the
existing explicit-path workflow and re-establish empty status before returning here.

## Adversarial multi-agent verification (for a whole repo of branches)

Use this procedure for a high-stakes repository-wide containment verdict when delegation is
authorized. Apply the [reviewer preflight](#rules-for-the-verification-agents) before dispatch.

1. **Partition** the branches across N agents (e.g. large feature-adding branches, small fix
   branches, local-only-history branches, plus one agent that independently reviews the supplied
   scoped loss inventory and re-derives the "should this old branch be merged?" verdict from content).
2. **Frame each agent adversarially.** Ask reviewers to look for unique content using the supplied
   trial-merge report and immutable objects. Include the structured verdict requirements below.
3. **Counter-review every finding yourself.** An agent's "UNMERGED" is a *hypothesis*: re-run the
   trial merge as the sole writer, or inspect the specific immutable files before believing it
   (agents produce false positives too). An agent's "all merged" is only as good as its method — spot-check that it judged by
   content, not counts.
4. **Converge.** Land confirmed missing work and resolve open findings before declaring full
   containment.

This is inline orchestration (the skill spawns the agents), so `git-safety-net` must run inline —
a subagent cannot spawn subagents.

## Rules for the verification agents

**Preflight:** Have the coordinated sole writer refresh authority once, freeze the exact input
OIDs, and run the batch classifier, which writes to the shared object store. Give every read-only
reviewer those immutable OIDs, the classification report, and the following rules:

- **Read-only, always.** Use only `merge-base`, `diff`, `log`, `show`, `cat-file`, `rev-list`,
  `rev-parse`, `ls-tree`, `for-each-ref`, `branch -r --contains`,
  `git count-objects -v` for the isolated trial-merge recipe's alternate-store inventory, and
  [`merge-tree --write-tree` with isolated objects and no fetch](#run-a-trial-merge-without-writing-to-the-repository).
  **Never** `fetch`, `checkout`, `switch`, `reset`, `rebase`, `commit`, `push`, `update-ref`, or `gc`.
- **Explicit frozen SHAs first.** Use the supplied immutable object IDs for conclusions. Named refs
  (`origin/main`, `origin/<branch>`) may be displayed for attribution but are not merge authority.
- **Judge by content via the supplied trial-merge evidence, not by counts** — restate the
  check and its evidence source in the prompt.
- **Return a structured verdict per branch.** Record the current-base result and any historical
  verdict. For a clean changed tree, include actual base-to-result changed paths from the isolated
  store before scratch cleanup. For a conflict or `probe-error`, report that shape (and the exit
  code for a probe error) and include the three-dot branch contribution (`git diff --no-renames
  --name-status <base>...<branch> --`), labeled as branch contribution rather than base-to-result
  paths; if the three-dot diff fails, report it explicitly as unavailable.
