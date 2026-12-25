---
name: git-safety-net
description: >-
  Find and recover lost Git work, including unpushed or wrong-branch commits, dirty worktrees,
  duplicate clones, stashes and dangling commits. Use to verify merge or safe branch/worktree/clone
  removal, coordinate parallel work onto main, or leave one clean main (误删分支 / 还有没有丢的东西).
  For GitHub PR operations, use github-ops.
---

# Git Safety Net

Prevent losing work in a tangle of branches/stashes/rebases, and recover it forensically
when something already went sideways. The commands here are all **non-destructive or additive**
until a step is explicitly labeled destructive — recovery must never make the loss worse.

## Start, coordinate, and close out a Git delivery

Use these decisions for Git delivery or convergence. Resolve which targets and actions the
[Outcome contract](#outcome-contract--keep-the-safety-net-subordinate-to-the-users-job) authorizes.

1. **Before writing, name one integrator and the target mainline.** Record the target remote and
   ref, canonical checkout, and which local and retirement outcomes the task requires. Check existing
   worktrees, branch tips, open PRs, and the actual writers of the checkout and overlapping paths.
   Agree on one writer per physical checkout and reuse a safe existing checkout, topic, or PR.
   Open a named worktree only when concurrent writes cannot safely share or serialize, a build needs
   isolation, or the project requires it, and current authority allows it. Record why, the exact
   base SHA, and when that worktree and its branch can retire. The integrator owns landing and
   readback. Use [Mode D](#mode-d--prevent-the-disaster) for this choice.
2. **During the work, exchange the existing snapshot and take the next safe step.** Share the
   exact checkout, paths, branch/PR, base and head SHAs, and when exclusive write ownership transfers.
   If edits collide, check the actual writer and fresh upstream. Classify the index and disk
   separately as already landed, demonstrably superseded, or WIP. Contact the writer and agree a
   handoff or sequence. Continue authorized independent work, then integrate through the project's
   normal merge path. Preserve unknown and collaborator WIP pending attribution. Use the
   [exact-SHA handoff](references/prevention_practices.md#exact-sha-handoff-and-scoped-completion).
3. **At closeout, the integrator verifies all required results.** Prove the intended content is on
   current upstream, the canonical checkout is aligned at the layers the task requires, and each
   task-owned ref, worktree, and remaining staged or unstaged path has its agreed disposition.
   Use [Mode E](#mode-e--retire-worktrees-stashes-and-branches-safely) and its
   [scoped closeout checks](references/merge_verification.md#verify-a-scoped-delivery).
   An unmet in-scope check keeps the task open. For a genuine external dependency, record the
   responsible owner, where it is tracked, the observable signal, and when you will resume or
   recheck. Follow through when it arrives. Record disjoint collaborator work with its owner and
   disposition.

## Outcome contract — keep the safety net subordinate to the user's job

Before Mode B/E or any command that writes a ref or backup, state the following in the conversation
(do not create another file):

- **Outcome:** the user-visible end state, in the user's words.
- **Current phase:** what is authorized now. "Later" work is not authorized in this phase.
- **Authorized targets:** named objects this phase may inspect, plus the subset it may change.
- **Stop condition:** observable facts that end the task.

Then enforce these boundaries:

- **Evidence scope is not action scope.** A read-only audit may discover another clone, ref,
   repository, or dangling object. That discovery may widen the report; it does not authorize
   preserving, uploading, merging, deleting, or otherwise changing the newly found object.
- **Authorization is object-specific, not repository-wide by implication.** "Take over",
   "continue", or "finish the cleanup" applies only to the checkout/ref/PR the user identified.
   A collaborator-owned worktree, branch, or PR discovered later stays report-only until the user
   names it as a change target. If the user says to leave it alone, record that exclusion and do
   not inspect its working-tree contents, back it up, merge it, unlock/remove it, or mutate its refs.
- **Resolve authority from the current request and applicable standing user instructions.**
   Authority for any action under this Skill is the current request read together with the standing
   user instructions that apply to this task (for example, a standing instruction that a task ends
   with checks, commit, publication, readback, and retiring that task's own temporary
   branches/worktrees). Later user restrictions still control. Splitting the work into phases alone
   does not revoke authority the task already carries: when the task already includes retiring its exact temporary resources, complete Mode E
   within that same task — a new task or fresh confirmation solely for entering retirement is a
   re-ask, not a gate. Mode E's evidence, preservation, and readback gates still apply in full.
   A merge alone still does not authorize extra targets, and targets the task's authority does not
   name stay report-only until separately authorized.
- **Preserve the smallest set threatened by the next authorized destructive action.** If the
   current phase is only commit/push/verify and no deletion, reset, gc, history rewrite, or
   worktree removal is authorized, do not create an all-refs bundle or pin every dangler.
- **Classify an artifact before choosing its transport.** Durable project source follows the
   repository's normal Git/LFS policy. A temporary recovery artifact (bundle, working-tree diff,
   snapshot, transport chunk) belongs in a repository-external backup directory. Do not stage,
   commit, push, or route it through Git LFS merely to make the backup remote; Git LFS is for
   durable versioned project binaries, not a fallback transport for temporary recovery material.
- **Never use a single/blanket offline backup as a cleanup or closeout path.** Never propose,
   offer as a menu option, or execute packing multiple unreviewed branches, dirty worktrees,
   diffs, and untracked files into one offline archive (`git bundle` + `.diff` + copied files)
   so you can delete the live Git branches/worktrees. That converts inspectable Git state into
   an unsearchable offline graveyard and shifts the triage mess onto the user instead of
   finishing the job. Audit every unresolved branch and dirty worktree item-by-item against the
   fresh base and assign a [Mode E outcome](#mode-e-outcomes). Reserve external exports strictly
   for short-lived, single-target rollback safety around an active destructive operation (or an explicit user
   export request for a named item). No bundled script enforces this prohibition automatically;
   the executing agent and independent reviewer must verify it on every Mode B/E plan and closeout.
- **Classify dirty tracked paths before calling an authorized sync or convergence blocked.**
   Compare each modified path in a shared checkout or on a stale merged branch against freshly
   fetched `origin/main` or the verified target upstream. Compare staged index OIDs and modes
   separately from unstaged working-tree entries without changing either layer. Check path, type,
   and mode alongside content. For working-tree regular files, hash raw bytes with
   `git hash-object --no-filters <path>` and preserve filter or LFS mismatches as WIP. For symlinks,
   compare the link target from `readlink` with the target stored in the Git blob.
   Classify each change as (a) byte-identical to the target upstream, (b) an exact historical blob
   proven stale and superseded by that upstream, or (c) unmerged WIP. Matching a historical blob
   via `git log --raw --no-abbrev <upstream> -- <path>` proves content identity only. Require
   separate evidence of supersession. Treat a deliberate local revert or any uncertainty as WIP.
   Before mutating the working tree, probe WIP text mergeability with
   `git merge-file -p <local> <base> <upstream>` using the corresponding pre-change base and
   capture stdout in memory. Only exit status `0` is a clean text merge. Treat every nonzero
   status as unresolved. After syncing, verify untouched WIP byte-for-byte and confirm that
   cleanly merged WIP contains both the upstream update and the local delta.
- **Keep preservation and retirement as separate phases.** A verified recovery artifact proves
   recoverability; it does not prove the business code landed. Keep an already-existing or
   operation-scoped artifact through its destructive action and content-level postconditions.
   Retire an exact task-owned temporary artifact only when every payload is landed or proven
   superseded and the artifact itself has explicit cleanup authorization. Keep pre-existing
   backup-only, unresolved, and mixed artifacts intact until audited item-by-item — never create
   a new catch-all offline archive to close out unresolved work.
   Verify the single-operation rollback backup against the threatened state before mutation.
   When cleanup is authorized for a lossless sync or switch, delete that backup and its
   task-owned `backups/` directory immediately after post-sync or verified recovery readback
   accounts for all affected refs, index entries, and working-tree content, including colliding
   untracked and ignored files. Complete the authorized sync in the same operation.
- **Treat a new storage or execution surface as a scope change.** A second repository, new
   remote, cloud upload, Git LFS, or full-history export requires re-planning and explicit authority
   when the stated outcome actually depends on it. Do not solve a transport problem the user did
   not ask to create.
- **Prove completion in the user's world.** A remote containing the intended commit, preserved
   WIP, and the requested branch/worktree state are outcomes. Bundle counts, checksums, upload
   receipts, and audit breadth are supporting evidence, never substitutes for that outcome. Stop
   when the contract is satisfied; record unrelated findings separately without acting on them.

Before withholding otherwise authorized commits or pushes because a handover says
"do not upload", verify the original restriction's object, action and destination.
Use [the convergence authority check](references/merge_verification.md#1-freeze-the-outcome-and-the-first-ref-snapshot);
an assistant-authored restriction is a lookup lead, not a new user decision.

## Entry router — pick the mode from what the user is worried about

| The user says / needs… | Go to |
|---|---|
| Local snapshots are blocked by an `index.lock` or commit-hook refusal | [Blocked local snapshots](references/recovery_playbook.md#blocked-local-snapshots) — preserve the lock and staged state; diagnose both layers before an authorized recovery |
| Cleanup finds `MERGE_HEAD`, manual conflict edits, or a refused merge abort | [Preserve an interrupted merge](references/recovery_playbook.md#preserve-an-interrupted-merge) before changing the index or worktree |
| `"fatal: this operation must be run in a work tree"` / unexpected `core.bare = true` on a normal checkout | [Accidental `core.bare = true`](references/recovery_playbook.md#accidental-corebare--true-after-a-linked-worktree-git-hook) — confirm non-bare layout, reset `core.bare false`, and sanitize hook `GIT_DIR` inheritance |
| "I think I lost a commit / branch / stash", "recover the deleted X", "git reflog" | **Mode A — Recover** |
| Missing LFS media or unexpected LFS cache growth | [Read-only LFS audit](references/recovery_playbook.md#a-missing-working-tree-file-may-be-an-unmaterialized-lfs-object) before general worktree checks |
| "did I lose anything?", "what worktrees/stashes/branches remain?", after a messy session | **Mode B — Audit & preserve** |
| "is everything merged?", "what's still not on main?", before deleting old branches | **Mode C — Verify merged** |
| "do we need another worktree?", "finish this PR and sync main", overlapping writers or post-merge leftovers | [Start, coordinate, and close out a Git delivery](#start-coordinate-and-close-out-a-git-delivery) |
| "so this never happens again", starting parallel/multi-branch work | **Mode D — Prevent** |
| "clean up worktrees/stashes/branches", "converge everything onto main", "only keep one main branch" | **Mode E — Retire safely** |
| "cannot switch to main", "`'main'` is already used by worktree" | **Troubleshooting** § Primary checkout cannot switch to `main` — inspect ownership/lock first, then detach only an authorized clean idle holder |
| "an audit already said it's clean, but is anything *else* lost?", "check again" | **Mode B, starting at Step 0** — a repeat request usually means the first pass had the wrong scope, not that it looked carelessly |

When in doubt, run the **smallest read-only probe that selects a mode**. Use Mode B Step 0's
checkout discovery only when the outcome is an exhaustive loss audit or the target checkout is
unknown. A named repository/branch/worktree task stays named; findings outside that target are
report-only until the user expands the authorized targets.

## Load-bearing rules (internalize these; the modes apply them)

1. **Get the EVIDENCE SCOPE right before you trust any verdict, without silently expanding the
   work scope: every instrument here only sees the repository it runs in.** `git worktree list`,
   `git branch -a`, `git fsck`, `git stash list`,
   `git log --not --remotes` — all of them are structurally blind to an **independent clone** of
   the same repository elsewhere on the machine. A linked worktree (`git worktree add`) has a
   gitlink *file* pointing home, so it shows up; a second `git clone` has its own complete `.git`
   and no back-reference. For an exhaustive audit or an unknown target, use Mode B Step 0 to
   search the relevant roots and depth. Otherwise, audit the named target.
   **Scope has a second axis: TIME.** Remote-tracking refs are local snapshots. A stale cache
   can undercount unpushed work after a remote rewind or deletion, and overcount it after the
   remote advances. Check fresh remote authority before clearing retirement or re-shipping work.
   Refresh shared remote-tracking refs only in the authorized writer window.
   **Scope has a third axis: the REF SET itself moves.** A branch inventory and a verified bundle
   prove what existed at one instant; they do not authorize deletion five minutes later. Immediately
   before deleting, re-enumerate local refs and hosting-service branches, then require every target
   ref to still equal its frozen manifest SHA (and bundle head when export was required).
   A new branch, a moved tip, or a new parallel
   PR reopens classification and the preservation decision; rebuild a required recovery export,
   revalidate the retained carrier for an exact-object exemption, or re-verify the audited
   `origin/main` base for a hunk-verified `SUPERSEDED` exemption (or confirm explicit
   permanent-discard approval for `DISCARD`). Do not delete against a stale inventory.
   **Scope has a fourth axis: OWNERSHIP.** Repository visibility does not make every visible object
   part of this task. Partition discovered refs/worktrees/PRs into change-authorized, inspect-only,
   and explicitly excluded sets before acting; compute cleanup success over the authorized set.
2. **Run `git_loss_audit.sh` for the authoritative "what would be lost" check *within a
   checkout*.** It compares the current HEAD, every linked-worktree HEAD, local branches, tags,
   and every other commit-holding local ref against every remote, then inspects each worktree for
   tracked/untracked changes plus stashes, reflog-only and dangling commits. Reflog-only work
   includes every linked-worktree HEAD log; it stays advisory but prevents a zero-risk verdict.
   Failed content scans or Git
   diagnostics make the audit incomplete (exit 1); they never establish a clean result.
   Non-commit refs are listed for manual object-preservation review and suppress the zero-risk
   verdict without raising the commit-risk exit code. The shorter
   `git log HEAD --branches --tags --not --remotes` misses a detached
   HEAD in a different worktree, commits pinned only by non-branch/tag refs, and all uncommitted
   files. Ahead/behind counts do **not** answer
   this. Run it in the named checkout, and in additional Step 0 checkouts only after each is
   explicitly change-authorized. Run this repository-wide script only when every surface it
   enumerates—linked worktrees, local refs/tags, reflogs, stashes, and dangling commits—is inside the
   declared evidence scope. It has no exclusion flags. Otherwise limit the claim to the authorized
   checkout/ref and use its own `status`, `HEAD`, upstream/remote identity, and `git log HEAD --not
   --remotes` as scoped evidence; report the other surfaces as not audited.
3. **`git reflog` is the first move for "I lost a commit," not `fsck`.** Reflog records every
   HEAD position (commits, checkouts, resets, rebases) for ~90 days and the lost commit is
   usually in its top few lines. `git fsck` is the deeper net for commits reflog can't reach.
4. **Preserve before an authorized destructive step — and know which backup tool can actually reach
   the work (never as a catch-all archive substitute for auditing).**
   Pin at-risk/dangling commits somewhere garbage collection can't reach them *before* deleting an
   unlanded ref, running `gc`, or force-pushing, and keep exports scoped to the single threatened
   operation rather than dumping multiple unreviewed branches or dirty worktrees into an offline
   backup folder. Cleanup is reversible only while a ref (or the reflog
   window) still points at the work. **Critical asymmetry: `bundle`, `archive`, and `format-patch`
   can only reach objects git already knows about.** An untracked file that was never `git add`ed
   and never `stash -u`ed is invisible to those formats — the copy on disk is the only copy, so
   preserving it means literally copying the file out. Backing up "the repository" and believing
   untracked work came along is how a clean-looking backup silently omits the only thing at risk.
   When the backup is a branch pushed into an already-existing repository rather than this one's
   own remote, verify shared history before the push (Mode B Step 2) — a similar name proves
   nothing.
5. **Verify "merged" by CONTENT, never by commit count — and know that most content checks are
   also unsound.** After a squash-merge, `main..branch` shows the branch's original commits as
   "unmerged" even though their content is on main — often 100+ phantom commits. But swapping
   counts for the *nearest* content check is not enough: in one audit, successive
   "surely this is content-level now" instruments each returned a wrong answer — `git cherry`
   (squash rewrites patch-ids → false UNMERGED), a **three-dot** `diff base...ref` used to ask
   "what does base lack" (three-dot answers a different question and **under-reported missing
   files**), and a file-level existence check (a file present on base can still be missing
   the ref's lines). Only the trial merge (`git merge-tree`, what `git_verify_branch_merged.sh`
   runs) was right every time. Diff-form and rung-by-rung reliability: **[references/merge_verification.md](references/merge_verification.md)**.
6. **For a high-stakes exhaustive "is everything merged?" call that will authorize deletion,
   verify adversarially.** One independent reviewer is the default. Use multiple reviewers only
   when distinct repositories or evidence axes cannot be covered by one pass and the user has
   authorized that fan-out. Make one pass try to falsify the declared evidence scope (rule 1), but
   keep any newly found target report-only under the Outcome contract.

## Mode A — Recover lost work

A commit/branch/stash that "disappeared" is almost always still in the object store for ~90 days —
why that is true, and what ends it, is **[references/recovery_playbook.md](references/recovery_playbook.md)** § Mental model: nothing is gone
until gc runs. The ladder there is indexed by symptom, so go straight to your rung —
§ Ladder step 1 — `git reflog` (where most recoveries end),
§ Ladder step 2 — dropped stashes,
§ Ladder step 3 — detached-HEAD work,
§ Ladder step 4 — `git fsck` for true orphans. The 30-second version:

```bash
git reflog --date=iso | head -40          # find the lost HEAD position (most recoveries are here)
git show <sha>                            # CONFIRM it's the right commit before acting
git switch -c rescue/<name> <sha>         # recover onto a NEW branch — never reset onto live work
```

If reflog doesn't show it, fall through by symptom rather than reaching for `fsck` first: a
dropped stash has its own recovery route (**[references/recovery_playbook.md](references/recovery_playbook.md)** § Ladder step 2), work
abandoned on a detached HEAD has another (§ Ladder step 3), and only a true orphan — from a rebase, say —
needs `git fsck --dangling` (§ Ladder step 4).

## Mode B — Audit what's at risk, then preserve it

For missing LFS media or suspicious LFS cache objects, start with the
[read-only LFS audit](references/recovery_playbook.md#a-missing-working-tree-file-may-be-an-unmaterialized-lfs-object) before the general worktree audit.
When a verified external original exists and the local hydrated copy should be
retired, follow [pointer-only retirement](references/recovery_playbook.md#retire-a-hydrated-lfs-copy-to-pointers).

**Step 0 — establish the evidence scope (rule 1).** What "at risk" covers, and the checkout kinds
that hide it, are **[references/recovery_playbook.md](references/recovery_playbook.md)** § The authoritative "is anything at risk" check and
§ Linked worktrees and detached worktree HEADs.
Run checkout discovery only when
the Outcome contract calls for an exhaustive audit or the target checkout is unknown. For a named
target, record that checkout and continue to Step 1 without turning an unrelated clone into work.
Choose and report the search roots and depth. Include locations where independent clones may
exist, and report any unscanned or inaccessible locations that affect the requested coverage.

```bash
scripts/git_find_all_checkouts.sh              # defaults to this repo's parent + grandparent
```

For deeply nested task trees, use the
[scoped depth escalation](references/merge_verification.md#1-freeze-the-outcome-and-the-first-ref-snapshot).

It matches sibling checkouts by normalized remote URL (so the SSH and HTTPS forms of one
repository compare equal), falling back to **any shared commit history** whenever either the current
or a candidate checkout has no `origin`. That history check works for shallow clones that cannot
see the repository's true root. It never matches by directory name, because an independent clone
is usually named differently from the original (`repo` vs `repo-hotfix`), which is exactly when
name matching fails. It canonicalizes path aliases before identifying the current checkout,
disables repository-provided fsmonitor commands while inspecting candidates, and measures HEAD
reachability against cached remote-tracking refs, including for branches without an upstream.
Status counts exclude submodules. Exit `1` means another matching checkout was marked at risk,
including for unknown status or reachability. Exit `0` means no at-risk match was reported in the
attempted scope. Require fresh remote authority before using discovery to clear retirement.
For an inspect-only checkout, stop at discovery: Step 1 fetches and changes its remote-tracking
refs. Run Step 1 only after that checkout is change-authorized; apply Step 2 only to authorized
items. A "nothing at risk" claim covers only the checkouts actually audited.

### Maintainer verification

Run the isolated regression suite after changing checkout discovery:

```bash
uv run python -m unittest discover -s tests -p 'test_*.py'
```

**Step 1 — audit (non-destructive).** What, if anything, is at risk of loss right now:

When every worktree/ref/tag/reflog/stash/dangler the script enumerates is inside the declared evidence
scope:

```bash
scripts/git_loss_audit.sh          # defaults to remote "origin"; pass a remote name to override
```

When any surface listed above is excluded, skip that script and collect only checkout/ref-scoped
evidence:

```bash
git status --porcelain=v1 --untracked-files=all
git rev-parse HEAD
git log --oneline HEAD --not --remotes
git ls-remote --exit-code <remote> refs/heads/<branch>   # 0 present · 2 absent · 128 probe failed
```

Both the `--exit-code` and the fully-qualified `refs/heads/` prefix are load-bearing here, not
style: a bare `git ls-remote <remote> <branch>` reports an unreachable remote and an absent ref
*identically* (each prints nothing), and a bare branch name also matches a same-named tag. The trap
is measured in both directions under **Troubleshooting** § "A 'did that branch get deleted?' probe
says it still exists".

For the full audit, expected output is every worktree with branch/detached state and cleanliness,
plus counts of
**local-only commits**, **dirty/unavailable worktrees**, **stashes**, **reflog-only commits**, and
**dangling commits**, with non-commit refs listed for manual review.
Exit is 1 when commits exist on no remote, a worktree is dirty/uninspectable, or a content scan is
incomplete. Stashes, reflog-only/dangling commits and non-commit refs remain advisory but prevent
the zero-risk verdict. Exit 0 is therefore not permission to delete reported work: triage or
preserve every reported item. Do not claim cleanup is
safe until the named worktree is clean and its HEAD is proven contained or deliberately preserved.
The scoped path proves only the authorized checkout/ref; it says nothing about excluded worktrees,
other local refs, reflogs, stashes, or danglers, which must remain listed as not audited.

**Step 2 — preserve only what the next authorized destructive action threatens (additive,
gc-proof).** A finding alone does not need a backup. If deletion, gc, or history rewriting can make
a reported commit unreachable, preserve that exact commit before the action. Use the whole-set
helper only when every reported dangler is actually in the authorized target set:

For reflog-only work, use the targeted pin in the linked preservation procedure; this whole-set
helper does not enumerate reflog-only commits.

```bash
scripts/git_preserve_danglers.sh --patch-dir ~/git-danglers   # pin + export patches
```

Why pinning survives `gc`, and the targeted single-ref form when the whole set is not in scope:
**[references/recovery_playbook.md](references/recovery_playbook.md)** § Preserve: pin authorized danglers so gc can never take them.

This pins every dangling commit under `refs/dangling-backup/<sha>` (garbage collection can never
reach a referenced commit) without cluttering `git branch`, and optionally writes a `.patch` per
non-stash commit. For a *specific* important commit, also give it the full treatment — local
branch **and** a pushed remote branch **and** a `git format-patch` file — so a single disk or a
single `git gc` can't take it. Details + why triple-backup: **[references/recovery_playbook.md](references/recovery_playbook.md)**
§ Triple-backup a critical commit.

**Before pushing that preservation branch into an already-existing repository, verify shared
history first — a similar name is not evidence of the right repository.** Fetch the candidate
repository's default branch (`git fetch <candidate-url> <default-branch>`) and run
`git merge-base <that-default-branch> <ref>`; a local
`merge-base` exiting 1, or the hosting service's own compare view reporting no common ancestor,
means the two share no history and the target is a different project. Push the branch back to this
work's own remote first; if none exists, create a new repository; if neither applies or the correct
home is unclear, ask the user — but never push anyway because the name matched. Keep the merge-base
check as the test whenever the right home is not obvious: only a repository that already shares
this work's history can host the branch without being a different project. Real incident: a
deployment source's backup branch was pushed to an unrelated private repository chosen by name
resemblance alone. If a push already landed and a
later readback finds no common ancestor, treat the branch as misplaced: move its content to the
correct home, then delete it from the wrong one, rather than leaving it there as "already backed
up somewhere."

**Untracked files need a different tool — plain copying (rule 4).** Use this narrow copy/bundle
recipe **only** for one named checkout during an emergency recovery, a short-lived rollback guard
before an active destructive rewrite, or an explicit user export request — **never** to dump
multiple unreviewed dirty worktrees or unmerged branches into a single offline archive so you can
sweep-delete them. Assign each item a [Mode E outcome](#mode-e-outcomes). Put
`<backup>` outside the target repository and every checkout being retired. Everything above moves
*git objects*; a file git was never told about is not one. Preserve those explicitly, and keep the
channels separate so a later reader knows what each restores:

```bash
git -C <checkout> status --porcelain | grep '^??'                     # what is untracked
cp <each-untracked-path> <backup>/                                    # the ONLY copy — plain cp
git -C <checkout> diff > <backup>/uncommitted.diff                    # tracked-but-uncommitted
git -C <checkout> bundle create <backup>/history.bundle origin/main..HEAD   # unpushed commits
git bundle verify <backup>/history.bundle                             # prove it restores
```

Write a one-paragraph `README` beside them saying which single checkout/branch it guards, why the
export was required, and what follow-up retires it. Never leave an undocumented multi-branch dump
behind as "cleanup." When the backup must be offsite, follow
[Offsite backup acceptance](references/recovery_playbook.md#offsite-backup-acceptance); a second
directory on the same volume is only another local copy.

## Mode C — Verify everything is merged (without being fooled by counts)

The trap: a stale branch shows "173 commits ahead of main" yet every line is already on main
(squash-merge artifact) — the mechanism is **[references/merge_verification.md](references/merge_verification.md)** § Why commit counts lie.
Never conclude "unmerged" from counts. Per-branch content check (procedure and output reading:
§ Per-branch verdict procedure):

```bash
scripts/git_verify_branch_merged.sh <branch> [<base>]   # base defaults to origin/main
```

The script fetches by default. Because fetch moves remote-tracking refs, run it only after
coordination has quiesced every checkout writer and transferred exclusive ownership. During a
read-only audit, pass frozen commit IDs with `--no-fetch "$BRANCH_SHA" --base "$BASE_SHA"`.
A verdict against cached commits needs fresh authority before retirement.
If the fetch fails after ownership transfer, the script falls back to cached refs and says so
**on stderr only**.
Treat that line as a blocker, not a footnote: rerun once the network is back before acting on the
verdict. Comparing by hand (`git diff origin/main <branch>`, `git log origin/main..<branch>`) has
no such safety net at all — the sole writer must refresh authority first, and two-dot vs three-dot
answers different questions (**[references/merge_verification.md](references/merge_verification.md)** § Pick the diff FORM from the question
you're asking). Signals that may inform a human but must never auto-decide are fenced off in
§ Manual-only investigation hints.

Use the [per-branch verdict procedure](references/merge_verification.md#per-branch-verdict-procedure)
to distinguish current-base `MERGED`, historical `LANDED AT MERGE`, and `UNMERGED / NEEDS REVIEW`.
Apply the separate [retirement gate](references/merge_verification.md#preservation-before-retirement)
before removing any ref or checkout. For a frozen batch, use `scripts/git_classify_refs.sh --base
<sha> [--pr-map <json>]`. For a delegated review, follow the
[reviewer procedure](references/merge_verification.md#adversarial-multi-agent-verification-for-a-whole-repo-of-branches).

## Mode D — Prevent the disaster

Make the [start and coordination decisions](#start-coordinate-and-close-out-a-git-delivery)
before selecting a worktree or changing a shared checkout.

The habits that keep a branch tangle from ever stranding work:
**[references/prevention_practices.md](references/prevention_practices.md)**. Each bullet below carries the `§` name of its full
treatment there — follow the one that matches your situation rather than reading the whole file.
The load-bearing few:

- **Read the current collaboration contract before prescribing topology.** An explicit user or
  project decision about shared checkouts, worktrees, branches, or contribution flow outranks this
  generic guidance. Do not turn one messy audit into a permanent "one worktree per session" rule.
  (§ Choose topology from current authority.)
- **One physical checkout gets one writer; parallel agents and sessions stay read-only.** A topic
  branch inside the same checkout does not isolate the shared working files, current branch, or
  index. Writer ownership comes from the repository's task/coordination contract, not a guessed
  file list. If ownership is unclear or another writer is active, do not mutate the checkout.
  (§ Shared checkout and concurrent sessions: one writer — also governs the "parallel session"
  bullets below and covers finding an unidentified writer by process evidence rather
  than a guessed name.)
- **Commit before switching, push WIP early, and use the stash-free path when stash is
  blocked.** Prefer a remote-backed commit over stash juggling, but preserve a higher-authority
  narrow stash exception; never use an unscoped stash to make a dirty checkout look ready. Only
  after the WIP owner explicitly authorizes and returns the checkout, use
  [Stash-free temporary preservation](references/prevention_practices.md#stash-free-temporary-preservation-for-a-shared-checkout)
  when the specific same-`HEAD` operation truly needs a clean worktree: use the executable
  `scripts/git_preserve_shared_wip.py` wrapper, unknown ownership stops, and per-file SHA-256
  plus diff bytes must match.
  (§ Parallel / multi-branch work; § Push work-in-progress branches early.)
- **Failed fast-forward or partially synchronized checkout:** follow
  [Guarded checkout recovery](references/prevention_practices.md#guarded-checkout-recovery).
  Without a verified guarded synchronizer, wait for the WIP owner; do not substitute an ad hoc
  patch/hold fast-forward. If stuck on a strictly local, unpushed legacy/archive branch whose
  dirty files are already 3-way proven landed or superseded on `origin/<default>`, follow
  [Lossless convergence under no-discard guards](references/prevention_practices.md#lossless-convergence-of-a-dirty-unpushed-legacyarchive-branch-under-no-discard-guards).
- **Worktrees are explicitly authorized, named exceptions — not the standing default.** They
  isolate working files, `HEAD`, and index but still share refs, stashes, object storage, config,
  and hooks, and do not copy ignored dependencies. When approved, a linked worktree is safer than
  an invisible independent clone but remains a separately audited retirement target.
  (§ Audit every authorized worktree before retirement.)
- **For an authorized sparse worktree, initialize and verify the complete index** through
  [Initialize an authorized sparse worktree](references/prevention_practices.md#initialize-an-authorized-sparse-worktree)
  before editing and after staging; a path-limited checkout does not seed the baseline.
- **Handoff and merge by exact commit, then finish with an AND gate.** Record branch, local `HEAD`,
  and fresh remote tip; require them to equal the handoff SHA. Direct merges name that SHA, not the
  branch. Hosted merges use an expected-head-SHA precondition when available, or an immediately
  preceding hosted head readback that must still equal the handoff SHA. Every session-owned byte
  must be in that remote-backed commit, and every residual path must be enumerated and attributed.
- **A process snapshot is not a lock, and a merge is not cleanup authority.** Any scheduler that
  can write this checkout counts as a writer even when its paths are disjoint. Before Git mutation,
  the project's existing coordination must prove it quiescent and transfer exclusive ownership;
  without that mechanism, stay read-only and report the gap. Do not stop, reconfigure, or invent a
  lease for automation under this generic Skill. Retire refs or checkouts only through Mode E
  evidence, with authority resolved per the authority definition in the Outcome contract above.
  (§ Known automated writers are not session-owned WIP.)
- **Confirm the current branch before committing** (`git branch --show-current`) — a fix committed
  onto the wrong feature branch is invisible to its real PR and easy to lose on cleanup.
  (§ Confirm the branch before every commit — including why removal from the wrong branch waits
  for Mode E.)
- **Never race another writer with checkout-relative mutation.** If another writer is active, stop
  until the repository's coordination system transfers exclusive write ownership. After transfer,
  name the exact ref and object when repairing or advancing state; do not rely on whichever branch
  happens to be checked out. `reset --hard`, `merge`, and `rebase` all act on *whatever is checked
  out at the instant they run*. Use checkout-independent forms for ref repair when they match the
  authorized outcome:
  ```bash
  git branch -f <branch> <target>          # instead of: switch <branch> && reset --hard <target>
  git fetch origin <branch>:<branch>       # fast-forward a branch you are not on
  git push origin <sha>:refs/heads/<branch>
  ```
  Real incident: a `reset --hard origin/main` issued while another session still owned the checkout
  landed on that session's feature branch and moved it back two commits. The correct first action is
  to stop and transfer ownership; once transferred, an explicitly targeted ref repair avoids making
  checkout position part of the operation.
- **If a parallel session previously switched the shared tree and stranded your uncommitted work,**
  do not mutate it until that session is quiescent and exclusive ownership has transferred. Then
  follow the incident-only relocation procedure in § Recover stranded work after a parallel session
  switched the shared tree: prove your files match
  across bases, commit only explicit paths, and restore the prior branch before handing ownership
  back. Branch deletion remains a Mode E action, with authority resolved per the authority
  definition in the Outcome contract above; a merge or handoff does not itself authorize it.
- **The inverse case: another session's *commit* lands on your branch, and every check you already
  run stays green.** In a shared checkout, a commit a sibling session makes while `HEAD` sits on
  your branch becomes a parent of yours and ships inside your PR. `git branch --show-current` names
  your branch, the tree is clean, and `git diff --cached --name-status` shows exactly your paths —
  all true, all blind, because their work left the index the moment they committed. It appears only
  in the branch's cumulative range against the base you branched from. Detection is read-only, so
  run it before every push and before opening any PR:
  ```bash
  base=<the base SHA you recorded when you created the branch>
  git rev-parse --verify "$base^{commit}"   # must print a SHA — see below before trusting the rest
  git log  --oneline "$base"..HEAD     # every commit here must be yours
  git diff --name-only "$base" HEAD    # every path here must be yours
  ```
  **The verify line is load-bearing.** An **empty** `$base` turns `"$base"..HEAD` into `HEAD..HEAD`:
  no output at exit 0, indistinguishable from "no foreign commits". That silent case is the one the
  guard exists for; § A foreign commit adopted onto your branch has it and the louder one measured.
  And **"yours" is not derivable from Git**: in a shared checkout both sessions write the same
  author and committer, so no flag separates them. It comes from the SHAs you recorded as you
  committed. If you cannot say which commits are yours, stop and ask — the repair deletes a commit,
  so a guess here is the loss this skill exists to prevent.
  Record that base SHA when you branch — deriving it later reads a cached remote ref, and the fetch
  that would refresh it is itself ownership-gated § A foreign commit adopted onto your branch.
  **A foreign commit in that range is evidence another writer was in this checkout, so repair is
  not yours to start.** Stop; the ownership rules above apply unchanged. Once ownership has
  transferred, repair is a history rewrite of *your* branch — `git rebase --onto` checks out the
  branch it rewrites — so it runs the existing sequence rather than a shortcut: the applicable Mode B
  evidence path, then `git branch backup/pre-rewrite <your-branch>` (**Snapshot before any history rewrite**
  — this is what makes the rebase reversible), then `git branch rescue/foreign-<short-sha> <foreign-sha>`
  (this preserves *their* work, a separate obligation and a different ref), then
  `git rebase --onto "<foreign-sha>^" "<foreign-sha>" <your-branch>` — **onto the foreign commit's
  parent, never onto the base**, because `--onto "$base"` discards everything before the foreign
  commit, your own earlier commits included, and exits 0. Then re-run the detection above: the
  rebase's exit code does not tell you whether it took something of yours with it. Retiring either
  ref afterwards requires Mode C/E deletion-grade evidence, not a guess. Full procedure,
  and why the "did their work survive?" probes return the wrong answer, in **A foreign
  commit adopted onto your branch** in
  [references/prevention_practices.md](references/prevention_practices.md). Real incident: a
  sibling session committed while `HEAD` sat on a freshly created branch; the PR carried that
  session's in-progress work, and the only signal was a repo validator reporting two changed
  components when the author had touched one.
- **If a parallel session is *actively* writing the shared tree, all repository mutation stops.**
  Do not `switch`, `add`, `reset`, create commits with a temporary index, update refs, or push. Use
  the repository's coordination system to quiesce that writer and transfer exclusive ownership; if
  none exists, report the gap and preserve the current evidence. Once you are the sole writer, an
  object-store-only commit can keep attributable foreign WIP out of the shared index and working
  tree. Freeze every candidate as the exact Git entry tuple `(mode, object ID, path)` — bytes alone
  are insufficient because `100755`, `120000`, and `160000` carry executable, symlink, and gitlink
  behavior. The safest source is an immutable candidate commit:
  ```bash
  candidate_ref=<immutable-candidate-commit-oid>
  candidate_path=path/to/file
  candidate_entry=$(git ls-tree "$candidate_ref" -- "$candidate_path")
  candidate_mode=$(printf '%s\n' "$candidate_entry" | awk 'NR == 1 { print $1 }')
  candidate_oid=$(printf '%s\n' "$candidate_entry" | awk 'NR == 1 { print $3 }')
  test -n "$candidate_mode" && test -n "$candidate_oid" || exit 1

  candidate_index=$(mktemp /tmp/git_safety_candidate_index.XXXXXX)
  export GIT_INDEX_FILE="$candidate_index"   # the tree's real index is untouched
  git read-tree origin/main           # start from the pushed base, not the dirty tree
  git update-index --add --cacheinfo "$candidate_mode,$candidate_oid,$candidate_path"
  tree=$(git write-tree)
  commit=$(git commit-tree "$tree" -p origin/main -m "…")   # HEAD does not move
  unset GIT_INDEX_FILE
  rm "$candidate_index"
  git push origin "$commit":refs/heads/<branch>             # open the PR from here
  ```
  For an owned temporary **regular file** that is not yet in an immutable commit, derive its intended
  mode explicitly (`100755` when executable, otherwise `100644`) and hash its bytes; fail instead of
  applying that route to a symlink or submodule. For those entry types, first freeze an immutable
  candidate commit and copy its mode/object tuple as above. Never source an entry from a shared path
  that another session is editing. The sequence reads and writes only the object store and a
  throwaway index, so `git status` in the shared tree is byte-for-byte unchanged. It is a
  sole-writer preservation technique, not permission to mutate while someone else owns the repo.
  `commit-tree`
  does not run the normal `git commit` hook path: execute the repository's exact pre-commit/security
  gates against the candidate before push, and still let pre-push run. Use it only after ownership
  transfer, when preserved foreign WIP makes checkout switching or shared-index staging unsuitable.
- **A bare `git commit` snapshots the *whole* index, not just what you staged — and a commit that
  bypassed the index leaves a trap in it.** Moving the **current** branch without updating the
  shared index advances HEAD while the index stays on its old baseline — via `commit-tree` +
  `update-ref` on that branch, or a `git commit` through a temporary `GIT_INDEX_FILE`. (The
  sole-writer push-to-another-branch path above moves no *local* ref, so it leaves no drift.) Every
  file the new commit introduced then shows as a *staged deletion* (`git status` prints `D `
  lines plus matching `??` untracked entries). `git commit -- <path>` neither creates nor repairs
  this drift — it only updates its own paths. The drift detonates on anyone's next bare
  `git commit`: that commit snapshots the entire index, turning the phantom deletions real —
  delivered files vanish from HEAD while the working tree looks untouched. Real incident:
  a 24-file delivered directory sat in that window after a temporary-index commit; one bare commit
  by a parallel session would have deleted it from the branch tip, and the only sign anywhere was
  `D ` lines in `git status`. **Whoever advanced the branch past the index
  re-syncs immediately** — `git diff --cached --name-status`, then `git restore --staged --
  <the paths the commit touched>` until those paths no longer appear in the diff (a parallel
  session's own staged entries are theirs, not yours to clear). **And before any bare commit on a
  shared tree, read that same diff as your blast radius** — every entry, `D` lines included, must
  be one you intended; an entry you don't recognize means stop, not commit.
  (§ Commit-scope hygiene.)
- **Before any rebase or branch-delete, run the applicable Mode B evidence path.** Use the full
  loss audit only when every worktree/ref/tag/reflog/stash/dangler it enumerates is in evidence scope;
  otherwise use the authorized checkout/ref's scoped checks and limit the safety claim accordingly.
- **Before bumping a shared version/lockfile, check the base's current value** so two parallel
  branches don't both claim the same bump (a silent collision that blocks the later change from
  shipping). (§ Version / lockfile collisions between parallel branches.)

## Mode E — Retire worktrees, stashes, and branches safely

The opposite worry from Mode A: not "I lost something" but "these leftovers are piling up —
which can I destroy?" Deleting is trivial; **proving each item is superseded is the work**.
Start from the [Outcome contract](#outcome-contract--keep-the-safety-net-subordinate-to-the-users-job), including its authority definition.
For an exhaustive audit or unknown target, run checkout discovery;
for one named worktree/branch, stay in its owning repository. Run `git_loss_audit.sh` only when all
worktrees/refs/tags/reflogs/stashes/danglers it enumerates are inside evidence scope; treat inspect-only
objects as report-only, keep explicitly excluded collaborator resources out of both the retirement
plan and its terminal counts, then retire only the named targets. If any enumerated surface is
excluded, do not run the full loss audit or an `--all-refs` export; use checkout/ref-scoped checks
and targeted exports instead. Preserve the original authorized outcome when a batch finishes:
give every original inventory item an explicit outcome, and leave unreviewed refs and unlanded
keeper changes unfinished even after its worktrees or backup have been handled. Preservation alone
is not delivery; apply [the terminal-state proof](references/merge_verification.md#5-prove-the-user-visible-terminal-state)
before claiming either a retained-recovery or no-leftovers outcome.
For a named delivery, run the [scoped closeout checks](references/merge_verification.md#verify-a-scoped-delivery)
even if its PR has already merged.

### Mode E outcomes

Before retiring any unmerged branch, detached non-ancestor HEAD, or dirty worktree, audit its actual diff
and untracked files against fresh `origin/main` and assign an outcome from this list:

1. **Land (`LAND`)** — carries valuable fixes, docs, or tests the current base genuinely lacks →
   adopt/merge through the normal commit/PR/check flow, verify landed on `origin/main`, then
   retire as proven merged.
2. **Proven superseded (`SUPERSEDED`)** — every hunk/file is proven by Step 1's ladder below to
   already be delivered or deliberately replaced on `origin/main` → retire directly with the
   per-item proof; do **not** create an offline archive graveyard for already-delivered content.
3. **Explicitly discard (`DISCARD`)** — verified dead scratch, obsolete diagnostic output, or a
   deliberately abandoned draft with zero unlanded value → show the exact per-item content summary
   and obtain explicit user approval to discard permanently (no zombie offline backup).
4. **Keep in place (`KEEP`)** — active session work, open PR, or an unresolved product/direction
   decision → leave it in place as a live, inspectable Git ref/worktree and report the concrete
   decision needed. Never sweep unresolved work into a blanket offline backup folder merely to
   make `git branch` or `git worktree list` shorter.

**Step 1 — classify each leftover: live WIP, or superseded draft?** Evidence ladder, strongest first:

1. **Fresh authority plus trial merge** — refresh authority, then run the
   [frozen-commit verifier](references/merge_verification.md#per-branch-verdict-procedure).
   Use an ancestor/content-contained verdict at the retirement gate. If it returns NEEDS REVIEW,
   continue down this ladder; do not convert uncertainty to
   MERGED with a weaker heuristic. For many leftovers against one frozen base,
   `scripts/git_classify_refs.sh` runs this exact rung in one offline pass. For a selected or
   delegated batch, use its `--expected-common-dir` and `--target-manifest` binding from
   [the frozen-snapshot recipe](references/merge_verification.md#1-freeze-the-outcome-and-the-first-ref-snapshot).
   Read the actual coverage and unresolved rows, not just exit 0: this is a classification report,
   not proof that keeper content reached main or that authorized cleanup finished.
2. **`git cherry <base> <branch>` is a hint, not a verdict.** A `-` proves that one patch-id is
   upstream; a `+` does not prove missing work because squash merges deliberately create a new
   patch-id. Never rescue or delete a whole branch from this output alone.
3. **Same-file supersession check** — for a stash or `+` commit touching files that were later
   reworked on the base: extract its version of the file and compare with the base's current
   version (`git show <ref>:<path> | wc -l` vs `git show <base>:<path> | wc -l`, then spot-diff).
   If the base's version is a **superset** (has everything the leftover has, plus later work),
   the leftover is a superseded draft. Real case: a stash labeled "unfinished dev" held a 1128-line
   renderer; main's version was 1151 lines — the same functions *plus* a later feature parameter.
   Restoring that stash would have been a regression, not a recovery.
4. **Function/marker-level candidate search** — grep the base for the leftover's distinctive
   additions (`def new_helper`, a constant, an error string) only to locate candidate current code.
   Then compare every affected hunk and behavior with the current base and its current consumers.
   All markers present, a longer new file, an identical function name, no currently configured
   caller, or a historical merge alone does not prove that the effective current change is
   delivered. A complete hunk/behavior and current-consumer comparison can still prove legitimate
   supersession through a refactor; otherwise the affected behavior stays live.

Anything you cannot prove superseded stays alive (same safety bias as Mode C: a false "superseded"
loses work; a false "still live" costs a branch name). One warning that changes verdicts: **the
leftover's label is not evidence** — a stash named "unfinished development" can be a fully-landed
early draft; judge content against the current base, never the name. Worked examples of the
rungs (including the squash-artifact and absorbed-into-refactor cases):
**[references/merge_verification.md](references/merge_verification.md)** § Supersession triage.

**Step 2 — after per-item disposition and deletion authority exist, finish preparation, then
freeze and preserve only what deletion actually threatens:**

Apply [the preservation decision](references/merge_verification.md#preservation-before-retirement)
before choosing an export. Items already proven `MERGED (ancestor)`, `MERGED (content contained)`,
or `SUPERSEDED` on fresh `origin/main` do not need a new offline backup archive; never use
`git_export_before_drop.sh` to pack unreviewed branches or dirty worktrees into a catch-all offline
archive in place of auditing and landing/disposing them. For linked worktrees, follow the complete
[worktree retirement procedure](references/merge_verification.md#worktree-retirement--prove-the-checkout-is-disposable-before-removal),
including retained carriers, rebase withdrawals, dependency caches, submodules and interrupted preparation.

```bash
# Only when the preservation decision requires a recovery export.
SKILL_ROOT="<absolute-loaded-git-safety-net-directory>"
"$SKILL_ROOT/scripts/git_export_before_drop.sh" --branch "<branch>" --out "<external-backup-dir>"
# Pin only an authorized dangling SHA; leave unrelated danglers report-only.
git update-ref refs/dangling-backup/<sha> <sha>
# Full ref topology: only when every captured ref is explicitly authorized.
"$SKILL_ROOT/scripts/git_export_before_drop.sh" --all-refs --out "<external-backup-dir>"
"$SKILL_ROOT/scripts/git_export_before_drop.sh" --verify-current "<external-backup-dir>/all-refs.bundle"
```

The targeted `update-ref` reaches only the authorized dangling commit. If every reported dangler is
in scope, the whole-set `git_preserve_danglers.sh` may replace it. Prefer repeated `--branch` options
when those named refs need export. `--branch` still includes every reachable ancestor; it is not an
incremental bundle or a size limit. Inspect the selected object scope and destination capacity before
exporting. `--all-refs` captures branches, tags, stashes, hidden backup
refs, and linked-worktree HEAD refs, so it is valid only when that whole captured set is authorized;
add `--all-stashes` only when stashes are also deletion targets. `--verify-current` is the final
compare-and-swap gate: it exits 1 if any recorded ref moved or disappeared. Without a bundle, compare
against the frozen ref manifest instead. Keep backups outside the repository; never turn
one branch into a repo export.

**Evidence rebind before apply — rebuild every derived binding after drift.** If the current
main/base, remote PR heads, an upstream evidence input, or source identity changes after review,
stop before the destructive apply. Preserve the old review as historical evidence; never edit it
into a fresh PASS or replace only a top-level `current_main`. The executing agent owns this sequence;
no bundled helper can infer the task-specific evidence graph.

1. Read the actual base and upstream input hashes recorded by every evidence file. When the old
   review's base disagrees, the actual evidence inputs win. Freeze the current head and provide a
   complete diff covering the earliest affected evidence baseline through that head; when no single
   ancestor range covers every affected input, provide each necessary range or restart the full review.
   Never substitute only old-review-base→new-head or old-head→new-head for that missing interval.
2. Refresh remote authority and rebuild every evidence row from the immutable base, snapshot,
   current-head and current-main trees. Compare path, kind, mode and OID plus every derived
   disposition; report the examined-row count and all mismatches instead of checking only known
   changed rows. Review the complete delta, reprove affected semantic conclusions, and reuse an
   unaffected conclusion only while all of its declared inputs still match.
3. Recompute the dependency chain in order: upstream evidence links → evidence hashes → manifest
   hash → the apply/readback tools' expected manifest. Run a non-deleting preflight before any
   `unlink()` or other deletion and fail closed on every mismatch. Bind fresh independent review to
   the exact current head, actual evidence base and fresh timestamp; this review supplies no deletion
   authority by itself.
4. Calibrate the preflight against a known-healthy frozen fixture and mutations of an upstream input
   hash, one current-main row, source identity and the manifest binding. Require the expected nonzero
   examined count and a separate red result for every mutation; a green run that examined zero rows
   or survived a mutation proves nothing.
5. Treat every source-identity mismatch, including `st_dev`, as FAIL rather than an automatic
   exemption. Re-freeze only after re-reading the authorized realpath, expected entry type, SHA-256,
   inode, `mtime_ns`, link count, byte size and mode. Preserve the old values and keep an unexplained
   device change `unknown`; have the fresh reviewer verify the new freeze. If the path, content or
   entry type changed, reopen its content disposition instead of performing an identity-only rebind.

For a multi-branch "only one main" cleanup while other sessions may still commit or open PRs, read
**[references/merge_verification.md](references/merge_verification.md)** § Converging many branches
to one main through single-writer windows before Step 3. While another writer is active, that route
is read-only: fetch, object/ref creation, bundle export, push/PR, and deletion wait for existing
coordination to prove quiescence and transfer exclusive ownership through final readback. The
reference adds the moving-ref inventory, dirty-WIP preservation, immutable-candidate, duplicate-PR,
and final branch-count gates that a single-branch retirement does not need.

### Mixed WIP convergence

Use this recipe only
after [Mode E](#mode-e--retire-worktrees-stashes-and-branches-safely) authority and per-path
evidence are satisfied:

1. Pin current `HEAD` (`OLD`) and a fresh `origin/main` SHA (`TIP`). Inventory
   tracked/untracked paths with `git status --porcelain=v1 --untracked-files=all` and
   ignored paths with `git ls-files --others --ignored --exclude-standard -z`. Do not
   declare "blocked by collaborator WIP" from dirty line count or a diverged local `main`
   alone: classify both **working-tree and index** blobs (`git hash-object` /
   `git rev-parse <ref>:<path>`) against `TIP`, recent ancestor commits, and other
   local/remote branches or open PR heads into `landed residue`, `superseded source`,
   `disjoint from OLD..TIP`, `already committed on another branch/PR`, `runtime logs`,
   `rebuildable dependency`, or `unknown` (truly uncommitted novel delta overlapping
   `OLD..TIP`). Check whether any diverged local `main` commit is already superseded by a
   merged PR on `origin/main`. Back up only bytes not already recoverable from a ref or
   history (or keep a small patch backup when reconciling paths committed on another
   branch/PR); do not create a blanket stash or bundle.

   If a batch of staged paths looks older than `OLD`, use this worktree's
   `git reflog show HEAD` to find and pin former checkout tips. Compare each
   stage-0 mode and blob (`git ls-files --stage -- <path>`) with the entry at a
   pinned tip (`git ls-tree <sha> -- <path>`), and check the disk copy separately.
   A match gives provenance. Confirm the older change was superseded and rule
   out an intentional revert or active edit before treating it as residue.
   A sync result of `OLD == TIP` leaves the index and disk unchecked. If the
   affected files supply local checks, verify the running checks from this
   checkout after alignment.
2. Identify overlapping source proven landed, superseded, or committed elsewhere before
   selecting paths for reconciliation. Leave disjoint dirty paths untouched and notify active
   owners. Unknown overlapping paths block reconciliation. Remove only logs proven reproducible.
3. Resolve the exact external `sync-main-to-origin.sh`, read its source/usage, and verify the
   `<repo> <pinned-origin/main>` interface plus plan/exit contract before running it; stop if the
   helper is absent or differs. It is not bundled here. For content-only checkout alignment, use
   [git_align_checkout.sh](scripts/git_align_checkout.sh) under its own contract, not as a substitute
   for ref synchronization. If the helper refuses a path, use the repository's documented
   recovery procedure before replacing any index entry or disk file.
4. Verify local `main` equals a freshly read remote SHA,
   `git status --porcelain=v1 --untracked-files=all` is empty — or, when Step 2 preserved
   disjoint collaborator dirty paths, contains only those explicitly attributed disjoint
   paths with zero remaining overlapping, residue, or unclassified entries — and the ignored
   inventory has no unclassified path. Explicitly record any retained ignored dependency as
   rebuildable and outside the residue set; otherwise it blocks completion.
5. Retire only task-owned temporary resources through the
   [worktree retirement helper](references/worktree-retirement-helper.md); retain unknown or
   collaborator-owned resources.

**Step 3 — destroy, in the safe order:**

- Stashes: drop from the **highest index down** (`drop stash@{2}` before `stash@{1}`) — indices
  shift as you drop, and top-down keeps every number meaning what your backup filenames say.
- Linked worktrees: complete [Worktree retirement](references/merge_verification.md#worktree-retirement--prove-the-checkout-is-disposable-before-removal).
- Local branches: prefer `git branch -d` (refuses unmerged); use `-D` only for items that either
  (a) Step 1 proved merged/superseded (with a targeted rollback export only when the preservation
  decision requires preserving an exact unlanded object) and the user authorized deleting, or
  (b) Mode E's per-item content audit classified as `DISCARD` and the user explicitly approved
  permanently discarding after reviewing the exact per-item content summary — never use `-D`
  against unreviewed branches parked in an offline backup archive. **A squash-merge is the usual
  reason `-d` refuses a branch whose content is fully merged**: `-d` judges by commit ancestry, and
  the squash replaced the branch's commits with one new-SHA commit, so ancestry is broken even
  though every line landed. That is not license to reach for `-D` reflexively — it means fall back
  to Step 1's *content* check (`git cherry`, superset diff) and only `-D` once that proves
  containment. **`-d` also judges "merged" relative to the checkout's CURRENT `HEAD` (or the
  branch's configured upstream), not relative to the base you have in mind** — a checkout sitting
  on a stale branch makes `-d` refuse a branch that genuinely is an ancestor of the intended base,
  which reads exactly like the squash case above but has a different fix: don't reach for `-D`,
  confirm ancestry directly against the intended base with
  `git merge-base --is-ancestor <tip> <base>` and switch/target correctly instead. Delete remote
  branches only after re-verifying the exact remote and repository visibility/ownership.
- **Before `-D`, check one thing neither containment nor ancestry covers: no open PR may have this
  branch as head.** A branch with zero unique content can still be an open PR's head, and deleting
  it takes that PR's head with it — `refs/pull/<N>/head` usually still serves the objects, but that
  is recovery by luck, not by design (the ladder is in
  [references/recovery_playbook.md](references/recovery_playbook.md) § Ladder step 4). On
  GitHub, confirm **by PR number, not by branch name**: `gh pr list --head <branch>` has returned an
  empty result for a branch whose pull request already existed, and "a branch-deletion decision built
  on the empty result would have been wrong" (measured — the record lives in
  [references/merge_verification.md](references/merge_verification.md) § The historical-merge-commit
  rung, under "On GitHub, do that confirmation by PR number"). Use
  `gh pr view <number> --json headRefOid,state,mergeCommit`, or the REST equivalent
  `gh api repos/<owner>/<repo>/pulls/<number>`; when the number is not yet known, REST search still
  beats `pr list`:
  `gh api "repos/<owner>/<repo>/pulls?state=all&head=<owner>:<branch>"`. On a non-GitHub remote, use
  the platform's own PR lookup — a branch-name grep is not a substitute. Do it **immediately before**
  the delete, never from an inventory taken earlier: refs move, and "a PR opened after your inventory"
  is exactly the case this catches. Measured 2026-09-22 — a peer relayed "that branch maps to a closed
  PR, safe to delete" into a dispatch prompt, and the executing agent's own pre-delete recheck found
  it was the head of a *newly opened* PR.
- **After deleting a remote branch, read the result back through an exit code, not through output.**
  Two shapes mislead here, in opposite directions. A repository configured to delete branches on
  merge already removed it at merge time, so a later `git push <remote> --delete <branch>` exits
  **1** with `remote ref does not exist` — the end state you wanted, reported as an error. And the
  obvious readback is the one that breaks: `git ls-remote <remote> <branch>` printing nothing is not
  proof the branch is gone, because an unreachable remote prints nothing either. Use
  `git ls-remote --exit-code <remote> refs/heads/<branch>` and read the code — 0 present, 2 absent,
  128 the probe itself failed, where 128 means the branch's fate is *unknown* and nothing may be
  retired on that reading. Both traps are measured in both directions under **Troubleshooting** §
  "A 'did that branch get deleted?' probe says it still exists", which also covers why the ref must
  be fully qualified.
- **Independent clones need ref-complete preparation before retirement.** A clean worktree says
  nothing about clone-only refs, reflog history, ignored bytes, stashes, hooks/config, or an
  `objects/info/alternates` dependency created by `git clone --shared`. Run
  `scripts/git_prepare_clone_retirement.sh --clone <absolute-clone> --survivor <absolute-kept-checkout> --out <new-external-evidence-dir>`;
  it refuses those hidden loss states, every clone-only unreachable Git object, partial/promisor
  clones, attached linked worktrees, local submodule repositories, known Git LFS/annex object stores,
  tracked content filters, and unresolved repository metadata or dependency state. By default it
  proves that every clone object remains reachable from the independent survivor's durable refs,
  freezes both carriers, and retains only metadata not already present there. An equivalent
  survivor needs no new payload. Incomplete coverage stops preparation: preserve only the unique
  work first; select `--full-backup` only when a self-contained recovery export is actually needed.
  Finish every preliminary Git probe, freeze the exact authorized removal path (and absent
  no-clobber destination when moving), run process occupancy by itself, then run
  `--verify-current <evidence-dir>` as the final probe with the authorized removal or move as the
  **next operation**. This order keeps `lsof` from observing a sibling Git process without opening
  a larger post-verification gap. Prove
  old-path absence and the selected retained carrier; a move also requires new-path presence.
  A preparation receipt supplies no deletion authority and does not require a new quarantine copy
  when existing authority already covers exact removal. Full READ-DO sequence and `--shared` boundary:
  **[references/merge_verification.md](references/merge_verification.md)** § Independent clone retirement.
  The shared-file writer probe in `references/prevention_practices.md` and the clone/worktree
  occupancy probes in `references/merge_verification.md` share the same read-only,
  stop-on-any-genuine-writer rule; change the criterion in one, change it in the others.

**Step 4 — after the delete, re-check by content, not by filename.** When a cleanup (or a batch of
squash-merges) is already done and the question becomes "did any of it drop work?", the naming-based
check that felt sufficient — `comm` over `git ls-tree` filenames, "every file is still on main" — is
not enough: identical filenames say nothing about identical *content*. A file the deleted branch and
the survivor both have can still differ line-for-line. Re-verify at blob level, and read the diff in
the right direction:

```bash
git diff <survivor-ref> <deleted-or-merged-tip>    # survivor first, the gone thing second
```

Lines marked `-` are on the survivor but not the tip → the survivor is a **superset** (safe: it has
everything the tip had, and more). Lines marked `+` are on the tip but not the survivor → **candidate
loss** — run each through Step 1's ladder: is that symbol on the survivor under a different shape (a
rename or refactor, not a deletion)? A diff that is mostly `-` with a few `+` is the fingerprint of
"the survivor moved on and the deleted branch was an older version" — a merge that succeeded, not
work lost. Apply the same test to any preserved backup: byte-identical or survivor-superset is safe;
a line the survivor genuinely lacks anywhere is the one to escalate.

**Recovery, if you regret it:** follow
[Export and recover selected stashes](references/recovery_playbook.md#export-and-recover-selected-stashes)
for the generated recovery command, runtime prerequisites, stored-byte limits, artifact layout,
and independent reconstruction. Use the same recovery playbook for bundle restoration.

Use `scripts/git_verify_closeout.py` with the first frozen manifest. For a one-main outcome,
also enumerate current local heads with `--only-main --expected-main <full-sha>`; when the
outcome includes a hosting service, add `--hosted-remote <configured-name>`. Follow
[Prove the user-visible terminal state](references/merge_verification.md#5-prove-the-user-visible-terminal-state)
for content delivery, retained worktrees and recovery evidence.

**Step 5 — close the temporary recovery-artifact lifecycle only when it is separately
authorized.** First finish Step 4 and prove the maintained survivor contains or intentionally
supersedes every payload. Then follow
**[references/merge_verification.md](references/merge_verification.md)** § Retire task-owned
temporary recovery artifacts. A general request to converge onto one main branch does not
authorize deleting the external backup. Keep any artifact that remains the only copy of work,
contains an unresolved payload, mixes cleared and unresolved payloads, or was not created or
explicitly adopted by this task. After an authorized retirement, independently prove every exact
artifact path is absent; the deletion command's receipt is not the postcondition.

### Production runtime WIP — land in batches before touching the runtime original

Use [the staged-landing reference](references/merge_verification.md#production-runtime-wip--land-in-batches-before-touching-the-runtime-original)
when a live or scheduled runtime checkout holds WIP that must reach `origin/main` before cleanup.
The required order is **classify against `origin/main` → copy into an independent task tree →
review and merge → verify writer quiescence & owning guarded synchronizer → move runtime originals
to hold → reconcile tracked runtime files to the verified target commit**. Never move, reset,
clean, or retire the runtime original before its unique content has landed and been verified, and
never mutate tracked runtime files unless writer quiescence and the project's guarded synchronizer
are verified available; otherwise preserve and report the gap instead of improvising an in-place
transaction.

## Scripts (execute these; they are non-destructive unless noted)

Every `scripts/...` path below is relative to this Skill's bundle root, not a command promised on
`PATH` or in the target repository. Resolve the loaded Skill directory and invoke the bundled path;
never tell a user to run bare `git_verify_branch_merged.sh` unless `command -v` actually finds it.

| Script | Does | Mutates? |
|---|---|---|
| `scripts/git_find_all_checkouts.sh [root ...]` | Find matching checkouts within the requested or default roots and depth. Report status excluding submodules, HEAD reachability against cached remote-tracking refs, fetch age, and borrowed object stores. See [Mode B](#mode-b--audit-whats-at-risk-then-preserve-it) for exit codes and freshness. | Nothing (read-only, no fetch) |
| `scripts/git_hosted_vs_cached.sh [remote]` | Ask the hosting service directly (`git ls-remote --heads`) and diff it against this checkout's cached `refs/remotes/<remote>/*`: same / different-SHA / hosted-only / cached-only (prune candidate). A failed `ls-remote` exits 3 and never presents the cache as hosted truth | Nothing (read-only, no fetch — the one authoritative query is `ls-remote`, not `fetch`) |
| `scripts/git_loss_audit.sh [remote]` | Refresh one remote, then report every worktree, local ref/tag, reflog-only commit, stash, and dangler; no exclusions, so the whole evidence surface must be in scope | Remote-tracking refs only |
| `scripts/git_preserve_danglers.sh [--patch-dir DIR]` | Pin every dangling commit to `refs/dangling-backup/`, optional patches; whole-set only | Adds refs only (never deletes/gc) |
| `scripts/git_verify_branch_merged.sh <branch> [base] [--no-fetch] [--base REF] [--merge-commit SHA]` | Check one branch for current or historical containment. See the [per-branch verdict procedure](references/merge_verification.md#per-branch-verdict-procedure) for output and follow-up. | Refreshes remote-tracking refs unless `--no-fetch`. Trial objects live in a temporary directory. |
| `scripts/git_classify_refs.sh --base SHA [--pr-map JSON] [--all-namespaces]` | Batch content classification; bind a selected set with `--expected-common-dir PATH --target-manifest TSV` to reject another clone or missing/moved tips and report full OIDs plus coverage. Classification success does not establish convergence. `--pr-map` retains the historical-merge rung. | Trial merges can write unreferenced Git objects; no fetch or changes to refs, index or working files; no ownership or deletion authority |
| `scripts/git_align_checkout.sh --preview --target SHA` / `--apply --target SHA --source-worktree PATH --backup-manifest FILE` | Preview or materialize a checkout's content up to a target commit without a throwaway snapshot branch and without moving HEAD; `--apply` only overwrites a path once its current content is proven reproducible (target's own history, or a manifest sha256) | `--preview`: nothing. `--apply`: working-tree files only for paths it proves safe — never the real index, never HEAD, never a delete |
| `scripts/git_export_before_drop.sh [export options]` | Export authorized refs or stashes; follow [the recovery procedure](references/recovery_playbook.md#export-and-recover-selected-stashes) for dependencies, artifacts and restoration | Writes backup files only (never drops/deletes) |
| `scripts/git_stash_tree_archive.py --repo PATH --tree TREE_OID --output FILE` | Internal verified frozen-tree tar exporter; use through the parent exporter under [the recovery procedure](references/recovery_playbook.md#export-and-recover-selected-stashes) | Writes only the selected backup tar |
| `scripts/git_export_before_drop.sh --verify-current BUNDLE` | Fail if any bundled ref moved or disappeared since export | Nothing (read-only) |
| `scripts/git_verify_closeout.py --repo PATH --expected-common-dir PATH --target-manifest TSV --expected-manifest-sha256 SHA256 [postcondition options]` | Reconcile original refs and selected paths/worktrees. With `--only-main --expected-main SHA`, also check the entire current local branch set. Add `--hosted-remote NAME` to verify the live branch set advertised by that remote. Add `--require-clean` for a clean primary checkout. | Read-only. Contacts the configured remote only when requested. |
| `scripts/git_prepare_clone_retirement.sh --clone PATH --survivor PATH --out DIR [--full-backup]` | Default: prove every clone object retained by an independent survivor's refs, record exact recovery identities and copy only unique metadata. Refuse gaps rather than silently creating a full bundle; `--full-backup` explicitly retains the self-contained export branch. Run `--verify-current DIR` after standalone occupancy and immediately before the authorized removal/move. | Writes only the new external evidence directory and any necessary metadata/export; disables lazy fetch/fsmonitor; never moves/deletes or changes refs |
| `scripts/git_prepare_worktree_retirement.py` | Use within [Worktree retirement](references/merge_verification.md#worktree-retirement--prove-the-checkout-is-disposable-before-removal) for supported layouts. | Writes only external evidence; never changes source refs or removes a worktree |
| `scripts/git_prepare_sparse_worktree.py init` / `verify` | Use [sparse initialization](references/prevention_practices.md#initialize-an-authorized-sparse-worktree) for a new authorized worktree and read-only baseline/scope verification after staging. | `init`: adds only a new task branch/worktree, seeds its full index, selected files, and small non-LFS root config/policy dotfiles; refuses existing targets. `verify`: read-only, never repairs an index |

The sparse helper accepts an explicit repository root; run the other helpers from the repository root.
They use read-only enumeration/configuration commands such as
`find`, `config`, `symbolic-ref`, `submodule status`, `status`, `cat-file`, `rev-list`, `rev-parse`,
`fsck`, `for-each-ref`, and `remote get-url`; plus scoped `fetch`, `archive`, `bundle create/verify`,
metadata hashing/archive, and (preserve only) `update-ref` where each script's table row says so.
Any helper that fetches, writes backup state, adds refs, or writes to the repository's object
store runs only after existing coordination transfers exclusive writer ownership. None of the
helpers authorizes `checkout`, `reset`, `push`, `stash drop`, `branch -d`, or `gc`.

## Troubleshooting

- **An audit came back clean but the user still thinks something is missing** — believe them and
  suspect **scope, not thoroughness**. The in-repo instruments were probably all correct about the
  one directory they could see. Run Step 0 (`git_find_all_checkouts.sh`) before re-running anything
  you already ran; repeating a correctly-executed check in the wrong scope returns the same clean
  answer with more confidence behind it, which is worse than the first pass.
- **`git_find_all_checkouts.sh` finds nothing, but you're fairly sure another copy exists** — three
  likely causes, in order: (1) the copy lives outside the default roots (pass an explicit root such
  as `~`, and raise `DEPTH`); (2) it sits under a pruned path — the sweep skips `node_modules`,
  `.venv`, `vendor`, `.terraform`; (3) its `origin` points somewhere else entirely (a fork, or a
  path remote), so remote matching rejects it — check with `git -C <suspect> remote -v` and compare
  root commits by hand: `git rev-list --max-parents=0 HEAD`. A copy made by `cp -r` before the repo
  had any remote will only match on root commit.
- **`git_loss_audit.sh` reports dangling commits that look like old stashes** — expected after
  stash-heavy work. They're reflog-reachable now; pin one authorized SHA with targeted `update-ref`,
  or use `git_preserve_danglers.sh` only when every reported dangler is in scope, then inspect with
  `git show <sha>` at leisure.
- **A branch shows huge "commits ahead" but you suspect it's merged** — trust
  `git_verify_branch_merged.sh` (content), not the count. See Mode C.
- **A recovery artifact becomes unexpectedly large, or an upload/LFS transfer stalls** — stop
  retrying and re-run the Outcome contract. This is a scope/placement signal, not a transport
  puzzle. If no authorized imminent deletion threatens the data, the backup was premature. If the
  backup is necessary, keep and verify it in the external backup directory; remote transport is a
  separate decision, not an automatic fallback.
- **`git fetch` in a script hangs behind a proxy / offline** — report any offline result against
  its exact cached inputs. Treat hosted reachability as unknown until fresh authority is available
  before clearing retirement or acting on a merge or supersession verdict.
- **Your work looks unmerged, but the repository moved while you were working** — check the clock
  before you rescue anything: `git_find_all_checkouts.sh` prints when each checkout last fetched,
  and `git log --oneline <cached-base>..origin/main` after a fresh fetch shows what arrived
  meanwhile. A long session is the risk window — the base you compared against at the start can be
  many hours old by the end. Symptom to recognise: a change you know you committed appears absent
  upstream, so you prepare to re-ship it. Fetch first, then compare by content; if it did land,
  check whether anyone improved it before re-applying your version over theirs.
- **A push or merge command lost its receipt (timeout, TLS error, EOF) and the remote ref has
  moved** — a moved ref is not proof *your* write landed. On a repo with concurrent sessions the new
  tip can be someone else's merge, and retrying on that assumption either double-applies your change
  or reports success for work that never shipped. Settle it by content — with two cautions first.
  Refreshing remote-tracking refs is a fetch, which Mode C gates on exclusive ownership — which
  cuts both ways. **Once you are the sole writer, fetch before you read**: rule 1 above applies to
  this question specifically, because a stale `origin/<branch>` makes work the remote already has
  read as unique, which is the double-apply this entry opened with. **On a contended checkout you
  may not fetch**, and a verdict read off a cached ref is not a verdict — report it as unavailable.
  And
  `git merge-base --is-ancestor <your-sha> origin/<branch>` answers only where the merge preserved
  your commit — a squash or rebase merge re-writes it, so exit 1 there means "not this object", not
  "not landed", and acting on it produces exactly the double-apply this entry warns about (measured
  in one repository on one day: one merged PR's commit was an ancestor, another's was not, and both
  had landed). It has a third exit code too: **128** when `<your-sha>` is not a commit this
  repository has — which is what you get for a hosted merge that created its own object, and it is
  not the same answer as 1. The probe that survives either merge strategy is content, with its
  control line:
  ```bash
  git show origin/<branch>:<path> | grep -cF '<a string only your version contains>'
  git show origin/<branch>:<path> | grep -cF 'string-that-cannot-exist'  # must be 0, or the probe is broken
  ```
  Real incident: three merge attempts failed at the network layer while `origin/main` advanced
  twice — once for this author's merge, once for a parallel session's.
- **A "did that branch get deleted?" probe says it still exists** — check the shape of the probe
  before believing it, because `git ls-remote <remote> <ref> > f` followed by `[ -s f ]` is wrong in
  **both** directions and which one you get depends on a redirection detail. Measured against an
  unreachable remote: bare `> f` leaves the file at **0 bytes** (Git writes the failure to stderr),
  so the test reports "already gone" for a branch whose fate is unknown — and you stop preserving
  it. Merge the streams (`> f 2>&1`, `&> f`) and the same failure writes 155 bytes, so the test
  reports "still there" for a branch that is long gone. Use the exit code the command has for
  exactly this: `git ls-remote --exit-code <remote> refs/heads/<branch>` returns **0** when the ref
  matched, **2** when it did not, and anything else (**128** for an unreachable remote) means the
  probe itself failed — outcomes the file-size test collapses incorrectly, differently each time.
  On 128 the branch's fate is unknown, which is not the same as gone: keep whatever preserves it,
  retire nothing on this reading, and either retry once the remote is reachable or hand the question
  to a human. An unreachable remote is a reason to wait, never a reason to clean up.
  Pass the **fully-qualified** ref: `ls-remote` matches on the tail of the name across all
  namespaces, so a bare branch name also matches a same-named tag and returns 0 for a branch that
  was deleted (measured — a common shape after a release tags its branch name). Same trap in the working tree: `[ -e <path> ]` cannot tell a tracked-and-clean
  file from an untracked collision. Ask Git instead — `git cat-file -e <branch>:<path>`, where 0 means the
  branch has it. Do not read non-zero as "it does not": 128 also covers a mistyped branch name and a
  path that traverses a tracked symlink, and Git distinguishes them only in the stderr text — so
  read that text rather than the code alone, or you have rebuilt the very defect this entry opened
  with.
- **You're on a detached HEAD after checking out a commit** — that commit is safe as long as you
  `git switch -c <branch> HEAD` (or the reflog remembers it for ~90 days). Don't leave important
  new work on a detached HEAD across a `gc`. Recovering work already abandoned there:
  **[references/recovery_playbook.md](references/recovery_playbook.md)** § Ladder step 3 — detached-HEAD work. If ~90 days is too short
  for how this repo is used, widen it once: that reference's § Widen the safety window (config),
  and **[references/prevention_practices.md](references/prevention_practices.md)** § Set a wider reflog safety
  window once.
- **Only one worktree remains after cleanup** — `git worktree list` always includes the primary
  repository checkout. Do not delete it merely to make the count zero; the goal is one maintained
  checkout, not no checkout.
- **Primary checkout cannot switch to `main` because another linked worktree holds it**
  (`fatal: 'main' is already used by worktree at <path>`) — do not kill another session's process
  or unlock/remove a locked worktree just to reclaim the branch ref. Start with
  `git worktree list --porcelain` to inspect the holding path, branch, and any `locked <reason>`.
  Run this check before resetting, staging, or temporarily moving any working-tree files to
  prepare the switch to `main`. Confirm no other linked worktree holds `refs/heads/main` before
  touching those files. A subsequent refusal from `git switch main` or `git checkout main` can
  leave the checkout partly rolled back if file preparation happened first.
  Apply the Outcome contract and
  **[references/merge_verification.md](references/merge_verification.md)** § Worktree retirement
  (steps 1, 2 & 7: lock reason, scheduler definitions, externally managed/runtime worktree
  exclusions, `git -C <path> status --porcelain=v1 --untracked-files=all --ignore-submodules=none`,
  and directory occupancy via `set -o pipefail` followed by
  `/usr/sbin/lsof +D <path> | /usr/bin/head -40` / platform equivalent) before touching `<path>`:
  on macOS, exit 1 with both stdout and stderr empty is the no-occupant result;
  any reported row/diagnostic, truncation, other failure or unknown result stops the operation;
  the bounded display alone is not an idle verdict.
  if `<path>` is collaborator-owned/excluded, carries an active lock reason, is dirty, has an
  active writer, or backs a scheduled/externally managed job, stop and coordinate with its owner.
  Only when `<path>` is **change-authorized, clean, and verified idle**, release the branch ref
  in place with `git -C <path> switch --detach HEAD` — this preserves all commits, working files,
  the directory, any lock, and running processes, while leaving `<path>` on a **detached `HEAD`**
  (disclose this to the owner/user, since a resuming session there will need to switch back to a
  branch before `git pull` or committing). Before running `git switch main` and
  `git pull --ff-only` in the primary checkout, confirm primary's own `git branch --show-current`
  and cleanliness so you do not switch primary off active WIP. When the requested outcome
  explicitly retains a linked evidence or WIP directory at its original path while releasing
  a **non-main** branch, follow the [in-place retention procedure](references/merge_verification.md#release-a-non-main-branch-while-keeping-its-worktree-at-the-same-path).
- **`refs/dangling-backup/*` refs are cluttering things later** — once you've confirmed (Mode C)
  their content is on a remote, delete them with `git for-each-ref --format='%(refname)'
  refs/dangling-backup/ | xargs -n1 git update-ref -d`. Only after you've verified.
- **Your branch diverged from its upstream, but the unique local commits look familiar** — run
  `git cherry <upstream> <branch>`. All `-` lines means every local-only commit is patch-identical
  to one already upstream (`git cherry` compares patch-ids, so the SHAs need not match). The
  typical cause: you committed on a branch whose remote-tracking ref was stale, and the same change
  was later re-made and pushed. When every line is `-`, fast-forward the branch to the upstream —
  the duplicate objects stay recoverable in the object store. Any `+` line is real local-only work;
  treat it as an ordinary divergence instead (and remember the Step 1 caution cuts the other way:
  after a squash merge a `+` does not prove missing work, so read `git cherry` as a hint, not a
  verdict — all-`-` is the only reading that licenses the fast-forward).
- **Git reports hundreds of tracked files as ` D` but the files exist on disk** — suspect a
  **symlinked directory prefix** first: with `core.protectSymlinks` (default on) git refuses to
  traverse symlinked prefixes, so every entry under a symlinked directory shows as a worktree
  deletion while plain reads through the link work fine. Lstat the exact bytes of one reported
  path (`os.lstat`) to confirm the file is present, then `ls -la` the parent chain to find the
  symlink; index entries under it may also carry zeroed stat data from index-level surgery that
  bypassed the link. Closeout = make HEAD/index honestly describe the disk: commit the symlink
  itself as a `120000` entry (after `update-index --force-remove` of the children from a
  `-z` ls-files list) so phantom deletions disappear and history keeps every blob; or restore a
  real directory from the cold copy and re-stat. Don't mass-`git rm` disk content you haven't
  verified as preserved (count + sample byte-compare against the cold copy first).

## Next step

After recovery/audit, if the repo also needs routine setup, safe commit/push, conflict handling,
or handoff hygiene, that's the `auto-repo-setup` skill's job (invoke `/auto-repo-setup`) — this
skill is the forensic/recovery layer, that one is the routine-workflow layer.
