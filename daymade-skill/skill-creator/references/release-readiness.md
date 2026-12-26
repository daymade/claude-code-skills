# Local release readiness

Use this when preparing a candidate for independent review and Git publication.

## Select the publication contract before attesting

Verify the destination's current visibility and read its repository-owned review
and push contract before choosing an archive location or checker. Unknown
visibility remains unresolved; do not assume either public isolation or a private
same-repository allowance.

- **Public distribution:** keep private review evidence in an externally committed
  private archive and use the helper procedure below. Never ship the archive with
  the public Skill.
- **Private repository with a same-repository archive contract:** keep the review
  in its permitted location and follow that repository's own candidate binding,
  archive-commit and publication gate. Keep the archive out of the distributed
  package. Do not require the public helper to attest this layout.
- **Private repository using an external archive:** the helper below can bind that
  external evidence when it matches the repository's publication contract.

The executor selects and reads back the applicable gate. `release_readiness.py`
supports external archives only: both attest and verify reject an archive sharing
the published repository's Git common directory, regardless of visibility.
Choosing a private repository's own gate does not relax or bypass that helper.
Report which gate actually passed; a same-repository release is not a successful
helper attestation. If no applicable gate is defined, resolve the publication
contract before pushing rather than inventing a readiness claim.

<a id="integrate-current-main-before-binding-review"></a>

## Separate source review from current publication admission

Resolve the named remote's current main branch through GitHub Operations'
[publication preflight](https://github.com/daymade/claude-code-skills/blob/main/github-ops/references/pr_operations.md#coordinate-publication-before-expensive-checks).
Apply the repository's update/check policy before freezing the candidate. Integrate
when that policy, a conflict or changed validation inputs require it; preserve
parallel work.

Independent review and its receipt bind the exact source commit. For a PR from
a non-default branch, the repository's publication gates may admit that same
commit through a real three-way merge projection against one fresh full base.
An unrelated base advance with a clean projection preserves the reviewed head;
it does not require integration, a new binding or another CI run. A conflict,
an actual version-counter collision or changed source requires reconciliation
and a binding for the resulting exact candidate. Review only the changed delta
and reuse unaffected evidence.

When assigning parallel work for a public Skill release, cover the paths
typically required by the repository's version-progression checker in the
workers' `owned_paths`: the Skill directory, `.claude-plugin/marketplace.json`,
and root `CHANGELOG.md` when the checker requires a changelog entry.

### Case: two releases share a plugin version

The release executor checks the owning plugin, not just the edited Skill name,
before freezing review. Two different Skill directories can share one registered
plugin version; their releases can collide in the manifest even when their
reference files do not overlap. Inspect the current base and open changes for
that plugin, its shared manifest/CHANGELOG and validation dependencies. Coordinate
the order with any actual writer through the existing publication preflight;
an empty coordination registry is not an exclusive publication window.

For example, if another release of the same suite lands first, derive the next
version from that immutable base and preserve its changelog entry. Freeze and
review the resulting candidate. If reconciliation occurs after review, inspect
the actual distribution and dependency delta before choosing normal review or
the opt-in rebind procedure. An unchanged edited reference alone is insufficient:
a sibling Skill or shared validation input may have changed. Reuse unaffected
behavior evidence; do not rerun it merely to obtain a newer timestamp or treat it
as evidence for the changed delta. Finish through the existing version, review,
CI and exact-head merge gates. This early conflict check is executor procedure;
the release helper does not discover or reserve other writers' work.

After integration changes a move/deletion candidate, repeat inbound-reference verification
on the entire final tree, including consumers outside the original diff. Follow
[Docs Cleaner's reference-maintenance procedure](https://github.com/daymade/claude-code-skills/blob/main/daymade-docs/docs-cleaner/SKILL.md#updating-references-to-a-file-you-moved-or-deleted)
before binding review; retain its checks for forms outside the repository's checker.

If a stale marketplace guard blocks the change, integrate main first. Rebuild any
remaining manifest conflict from that immutable base plus only the owned changes;
assert the base values and preserve the trailing newline. On a contended shared
checkout where `git merge` (ort) refuses staged files, merge in a temporary
worktree, copy the merged file back so staged content equals the merge
result byte-for-byte, then `git merge --ff-only <merge-sha>` — a
fast-forward accepts staged content that equals the target; ort never does.
Preserve other writers' changes throughout this recovery. Stage and commit as
separate commands under the repository's commit contract.

Resolve the selected candidate with `git rev-parse HEAD`, then run the repository's
version checks in the selected publication frame before binding evidence. After
attestation, run the release gate against that same frame.
Use their declared PR-projection mode only for that admission route; CI event
snapshots, default-branch updates and tags retain their existing snapshot policy.

Read the merged CHANGELOG and confirm its entries remain under the intended
heading; a union merge preserves lines, not their placement. Review this candidate,
commit its permitted archive and attest only after the checks pass. If main moves
again, repeat the owning preflight. When reconciliation changes the candidate,
bind the resulting exact commit anew. Reuse earlier behavior evidence only for
content proved unchanged; review the changed delta.
For an unchanged complete distribution, use the opt-in rebind procedure below
instead of editing the original independent review.

## GitHub says dirty; git says clean

The release executor first follows GitHub Operations'
[fresh-base verification](https://github.com/daymade/claude-code-skills/blob/main/github-ops/references/pr_operations.md#fresh-base-verification).
A PR-reported base or cached `origin/main` can be stale; `dirty` alone does not
distinguish a real conflict from delayed mergeability state. Diagnose only after
reading the actual base branch and comparing the exact candidate with it.

When the owning preflight requires integration, complete it before binding evidence.
Reuse unchanged evidence only within its proved scope; the opt-in rebind below
still requires the complete distribution and dependency closure to match. Changed
shared files can invalidate reuse even when the Skill directory is identical.
Wait for checks and merge through GitHub Operations'
[merge preflight](https://github.com/daymade/claude-code-skills/blob/main/github-ops/references/pr_operations.md#merging-prs),
including its `gh pr checks --watch` exit-status check. Do not replace that owner
with a separate poller or bypass checks to shorten a concurrent release cycle.

## External-archive helper and dispatcher

This marketplace's existing pre-push dispatcher separates shipped content from
review-required content. An ordinary regular-file `.md` addition, edit or deletion
needs no release receipt. Any accompanying non-Markdown file, executable/symlink or
file-type/mode change, or malformed/unknown change keeps the exact-candidate review
requirement for that Skill root; a Markdown file cannot hide a mixed code change.
Both branch and tag pushes use the same classification; annotated tags bind to their
target commit. Tags pointing to a commit already reachable from current main
introduce no new Skill content and need no new receipt. Root documentation and
excluded test/eval-only changes do not need a release receipt. A documentation-only
candidate also needs no new receipt after integrating an unrelated main advance:
the remaining two-point delta is still documentation-only. Branch pushes retain the
version guard; the shared PII guard still receives the original update set. CI does
not have access to the private archive and does not run this local evidence check.
This exemption does not replace semantic verification, sanitization or required CI.

A historical receipt or tag does not establish that a candidate can merge into
today's base; a projected PR merge does not replace an actual snapshot's checks.

Before attesting a public release, check that the private review records the
[public-distribution axes](independent-review-protocol.md#public-distribution-axes)
against this exact candidate and the public files declared for that pass. Use the
shared `scripts/packaging_policy.py` for the distributed dependency set. Source dispositions and
dependency observations belong in the review; a `passed` metadata field alone
does not establish them.

## Exact-head release preflight

Complete this checklist before the first public push of a reviewed candidate. It
binds the source review, private evidence and repository hook inputs to one
immutable frame. Local installation is a separate post-publication gate and is
required only when local availability is part of the authorized delivery.

| Check | Required evidence | Stop condition |
|---|---|---|
| Candidate and base | Full candidate SHA, full fetched base SHA, clean or declared WIP state | Base moved into a version collision or conflict |
| Version progression | Repository checker passes for the exact index/commit and projected merge | Any regression, missing bump or stale suite version |
| Review block | For each review-required root, private review contains the [multiline JSON comment](#commit-the-current-review-first) with the exact candidate and every such shipped Skill root. Declare the zero-extra-dependency [rebind scope](#rebind-an-unchanged-distribution-after-main-integration) in the standard template; add the complete actual dependency scope before the first attestation when extra dependencies exist. Ordinary documentation-only roots need no block. | Missing, malformed, stale or narrowed required block |
| Review source | When required, the review path is committed and unchanged at the recorded review commit; a temporary review worktree is clean | Dirty, replaced, uncommitted or ambiguous review path |
| Receipt binding | When required, `release_readiness.py attest` succeeds for the exact candidate and review commit | Missing required receipt, wrong scope or candidate changed after attestation |
| Sparse hook closure | Materialize every repository-managed pre-commit/pre-push dependency before invoking hooks | Missing module, validator or helper; never bypass the hook |
| Publication audit | PII/sanitization and repository-required checks pass for the exact pushed range | New blocking finding, missing required scanner or unavailable evidence |
| LFS audit context | For an LFS-bearing repository, the publication worktree uses the registered source's LFS storage and the exact base evidence is prepared there | Independent clone has an empty/different LFS store, required objects are absent, or `GIT_LFS_SKIP_SMUDGE` would be needed to make the audit run |

For an LFS-bearing repository, prefer a sparse linked worktree of the registered source over an ordinary independent clone for publication. Linked worktrees share the repository's LFS object storage; clones do not. Do not bulk-copy `.git/lfs/objects`, disable smudge with `GIT_LFS_SKIP_SMUDGE`, or treat an empty clone store as acceptable audit evidence. Check free space before any explicit object materialization.

When the normal push reports `rebuild-required` with `base_evidence_unavailable` or `archive_manifest_unavailable`, follow the installed guard's recovery instructions and its exact-base preparation SOP. For an existing branch with a stale archive manifest, the guard may direct you to prepare the verified destination default commit first and the exact remote branch commit second. Run preparation from the registered publication worktree, then retry the same normal push:

```bash
python3 <git-pii-guard>/prepare-base.py --repo <registered-publication-worktree> --ref <full-base-oid>
```

A completed `base-prepared:` receipt may exit nonzero for inherited findings; inspect it and let the normal push compare inherited versus new findings. Missing objects, unsupported LFS environment, disk exhaustion or an incomplete preparation are not permission to bypass the audit.

For this marketplace's sparse publication worktree, the hook closure currently
includes `$REPO_ROOT/scripts/git-mainline-guard.mjs`,
`$REPO_ROOT/scripts/ci/check_version_progression.py`,
`$REPO_ROOT/scripts/ci/git_projection.py`, and
`$REPO_ROOT/scripts/ci/check_skill_release.py`, plus the repository's `.githooks`
dispatcher and the Skill Creator scripts used by the release checker. Treat this
list as a current observation, not a substitute for reading the live hook imports.

Before validating a Skill in a multi-skill suite plugin, materialize the edited
Skill and hook closure, then use `git sparse-checkout add` to include each sibling
Skill directory its tests import or load. Missing siblings can cause false test
failures when tests resolve them by relative path.

In a sparse linked worktree:

- Before `git add`, include the new Skill directory with
  `git sparse-checkout add <new-skill-dir>` in cone mode or
  `git sparse-checkout add /<new-skill-dir>` in non-cone mode.
- Before running `quick_validate.py` on an edited Skill, hydrate its complete
  directory so relative reference checks can resolve their targets.
- Run repository marketplace manifest checks against the committed tree to include
  unhydrated sibling plugins. Use `--target-ref HEAD` when supported, or run the
  checker in a fully populated checkout of the same commit.

### Preflight the local installation target

When the authorized result includes local availability, check the actual
consumer entry before preparing the release candidate. For a source-backed
entry, resolve it to the canonical checkout using
[`source_contract`](source-location-and-activation.md), then record the
checkout serving the entry and its state. Use that checkout, not the release
worktree, for these read-only commands:

```bash
python3 "<skill-creator>/scripts/source_contract.py" audit "<canonical Skill directory>" \
  --repo "<canonical checkout>" --install-path "<actual installed entry>"
git --no-optional-locks -C "<checkout serving the installed entry>" symbolic-ref --quiet --short HEAD
git --no-optional-locks -C "<checkout serving the installed entry>" rev-parse HEAD
git --no-optional-locks -C "<checkout serving the installed entry>" status --porcelain=v1 --untracked-files=all
```

A symbolic-ref exit of 1 with a readable HEAD indicates a detached checkout. A feature
branch or changes in the adoption scope require an ownership check before
planning local adoption, even if the release worktree is clean. Use the source
owner's adoption route for shared work. For a versioned cache, record the
actual active cache path and version and use its owner's normal update path.
An unresolved local handoff can remain pending while independently authorized
publication proceeds. Repeat the consumer check after publication.

### Post-publication local adoption

Run this gate only after the reviewed candidate is reachable at the published ref
and the user authorized local availability. A source-only or package-only release
stops at publication; it must not modify activation state merely to satisfy a
pre-push checklist.

When local adoption is authorized, invoke `skill-governance` and the
`claude-switch-models-setup` source owner. Require separate readback of:

- the complete distribution for the authorized host scope against the published
  commit — whole owning plugin for Claude, suite or multi-host delivery; individual
  Skill bundle for an explicitly Codex-only direct link — including bidirectional
  paths, modes, types, blob identities and symlink targets;
- the actual installed file or source-backed alias;
- the requested fresh-host catalog under the existing host policy;
- task behavior only when it is part of the delivery.

A valid link or visible catalog entry with stale or unknown consumed bytes is not
complete. Preserve host disables and unrelated WIP, and report publication,
installed-content, discovery and behavior as separate observations.

When the private archive's maintained checkout has unrelated WIP, create a clean
sparse review worktree at the exact review commit and use that as `--review-repo`.
Unrelated archive WIP does not invalidate the helper's path check; the clean
temporary worktree is an operator policy that keeps the evidence source
unambiguous. Keep that worktree while any schema-1 or schema-2 receipt can reopen
it. `rebind` does not release the original `review_repo` path: the verifier still
opens the original receipt's archive. Retire the temporary checkout only after all
dependent receipts are retired, or after the existing review-locator migration
below has preserved every dependent proof. Re-attest after any candidate, version
or review-evidence change.

Choose a durable location and survive a dirty shared archive checkout:

- **Never place the review worktree in `/tmp` or a disposable session scratch
  directory.** Once that path is deleted or cleaned, `review_repo` no longer
  resolves and every later `verify` / `rebind` against the receipt fails even
  though the review once passed. Use a persistent local directory for a linked
  worktree of the private archive on a dedicated `review/...` branch.
- **Do not commit the review file on a shared archive `main` checkout that has
  another writer's WIP or is behind `origin/main`.** Committing there advances
  or entangles someone else's `HEAD`, and `pull` would touch their WIP. Instead
  commit the review file in that dedicated persistent review worktree and push
  its dedicated branch to the archive's private remote under the same
  `review/...` name as a backup against local branch deletion and `git gc`
  (pushing to `main` or opening a PR is not required). Both `attest` and
  `verify` check local commits and current `HEAD` blobs, not remote reachability.
- **Preflight archive worktree checkout prerequisites.** If the archive
  repository uses Git LFS with `lfs.required=true` and its `lfs.storage` points
  to an unmounted volume, `git worktree add` fails during checkout (non-zero
  exit) and can leave behind an empty local branch pointing at the base ref.
  Before deleting such a leftover branch, prove its SHA equals the intended
  base commit, it has zero unique commits, and `git worktree list` does not
  reference it; otherwise leave it alone and switch to a private archive
  whose checkout works in the current environment.

## Commit the current review first

Finalize and commit the candidate, including any manifest version bump and
CHANGELOG entry required for public release. Capture its full 40-character
commit SHA with `git rev-parse HEAD`.
Before requesting review, generate the draft for that SHA and the selected review
base with `review-template`.

```bash
python3 <skill-creator-path>/scripts/release_readiness.py review-template \
  --repo <source-worktree> --candidate <candidate-full-sha> \
  --base <base-revision> --skill-path <skill-root> \
  --rebind-dependency daymade-skill/skill-creator/scripts/packaging_policy.py \
  --output <new-private-review-path>
```

Repeat `--skill-path` for each review-required root; each value is repository-relative
(e.g. `ghostty-use`), never absolute — an absolute path fails `attest` with
`unsafe repository-relative path` even though the review evidence itself is fine. The standard procedure passes
`--rebind-dependency daymade-skill/skill-creator/scripts/packaging_policy.py` to declare
zero additional repository dependencies beyond the packaging-policy owner that the
distribution already binds. When actual additional dependencies exist, repeat
`--rebind-dependency` for each one in the
[rebind scope](#rebind-an-unchanged-distribution-after-main-integration) (omitting
unconsumed release bookkeeping) instead of using the zero-extra declaration. Supply
`--reviewer` to replace the reviewer placeholder, or omit `--output` to print the draft.
Have the [independent reviewer](independent-review-protocol.md) verify the exact
candidate and the completeness of the draft's dependency declaration in the same pass.

Record the verbatim reviewer prompt, findings, dispositions and limits, with author
checks in their own section. Preserve the template's single multiline
`<!-- skill-release-review` JSON comment block with each delimiter on its own line.
A single-line comment yields `0 parseable block(s)`. Set `"result": "passed"` only
after the review passes. Record `failed` if it fails. `attest` accepts only `passed`.

The helper checks more than the opener: it requires `review_repo` to resolve
to the worktree root (`git rev-parse --show-toplevel`), `review_path` to be a
regular non-symlink `100644` Markdown file whose blob at `review_commit` equals
its blob at current `HEAD` and the on-disk file's `hash-object --no-filters`,
and `git status --porcelain` for that path to be empty. The body must contain
**exactly one** `<!-- skill-release-review` opener — do not paste a second
literal opener into a prose example or reviewer transcript quote inside the
file (use inline code naming the marker without `<!--` instead), or the
parser fails with `0` or `>1` parseable blocks.

Commit the review file in the private archive's permitted directory and inspect the
commit's exit status. When the task edits both the public Skill and its private
archive, land the review through the archive's normal workflow and use that landed
commit for attestation. If committing and landing are combined, classify the result
using that tool's exit-code contract: a nonzero result can report completed landing
with a concurrent-state notice. Independently verify
the exact archive path is committed at current HEAD, unchanged on disk, and bound
to the reviewed candidate before proceeding. A failed or unverified commit stops
publication; do not recreate a commit merely because landing reported a notice.
After readback, use the archive commit's full SHA as `--review-commit`. Keep
private archive content out of the public Skill repository.

```bash
python3 <skill-creator-path>/scripts/release_readiness.py attest \
  --repo <source-worktree> --candidate <reviewed-full-sha> \
  --skill-path <skill-root> \
  --review-repo <private-knowledge-worktree> \
  --review-commit <archive-full-sha> --review-path <review-relative-path>
```

Repeat `--skill-path` for multiple roots. The receipt is local under Git's common
metadata directory, shared by linked worktrees. Verification requires the archive
blob to remain committed at its current HEAD and unchanged on disk; unrelated
archive commits are allowed. A missing, dirty, replaced, stale or non-passed review
blocks push. A new candidate commit needs a new review binding. A nonzero or
ambiguous result pauses dependent mutations until its documented meaning and
the required readback establish readiness; do not batch unchecked mutations.
Push the public branch after attestation and the required publication checks pass.

**Review timing vs. post-review edits:** freeze the PR body draft and include
it in the reviewer input before dispatch so public-copy findings are handled
inside the first pass. After a review returns non-blocking wording findings,
distinguish metadata-only edits from tree edits: editing only the GitHub PR
title/body does **not** change the `candidate` commit SHA, so the existing
exact-head review and receipt stay valid (record the change and disposition in
the review record). Editing **any tracked file in the tree** — even only root
`CHANGELOG.md` — produces a new commit SHA that no longer matches the review
JSON's `candidate` field, so `attest` with the old review will fail: integrate
and `rebind` only if the complete distribution and dependency closure are
unchanged per this document, otherwise bind a review to the new exact head.

If you update the review Markdown itself after attestation to record such a
disposition, committing it changes `HEAD`'s blob for that path — re-run
`attest` for the **same** `candidate` with the new `--review-commit` (no new
candidate review needed) so `review_commit` and `HEAD` blobs match again.

## Retire a temporary review checkout

Before removing a review worktree, inspect the affected source repository's local
release receipts for its exact `review_repo` path. Prefer the private archive's
maintained checkout for the durable binding; a receipt pointing at a temporary
checkout keeps that checkout in use even after publication. Keep private receipt
paths and review content out of the public distribution. A review report's
historical mention of a source checkout is not itself a machine binding; classify
it separately from an actual receipt `review_repo` or another live consumer.

If the maintained archive cannot safely converge, a clean existing review
worktree that already contains the exact review commits may instead be moved to
a durable archive path with `git worktree move`. This is relocation, not deletion
or a substitute for publication. Before moving, freeze its HEAD, branch, clean
status, review blobs and receipt bytes, and resolve scheduler, process and known
consumer occupancy. After moving, prove old-path absence and new-path identity,
then use that retained checkout for the same attestation below. Do not manufacture
a fresh archive with missing refs or rewrite the review to match a different HEAD.

A locator-only migration is **not a new review**. Reuse the original committed
review metadata and candidate binding; never create a fresh reviewer, rewrite the
review's candidate, or treat the migration as evidence that the changed Skill was
independently reviewed again. The terminal closeout is zero task-owned temporary
review worktrees and zero live receipts pointing to them. Renaming a temporary
checkout `durable` does not remove its consumers and is not a closeout state.

1. Record each affected receipt's candidate, exact Skill scope, review commit,
   path and blob, plus its current verification outcome. Separate a currently
   valid binding from an already stale or missing historical review. A pre-existing
   failure is not a relocation failure or evidence that the review never passed.
   Include derived schema-2 receipts naming an affected `original_candidate`:
   they pin `original_receipt_sha256`, which changes even for a locator-only edit.
   If a required dependent cannot retain its verification through the owning
   workflow, stop before rewriting the original receipt and retain the checkout.
   Do not patch dependent digests to manufacture a passing relocation.
2. Land useful review changes in the maintained private archive through its normal
   publication flow. Preserve the original review commits when receipts refer to
   them; a squash replacement alone does not retain their identities. Read back
   each recorded commit/path/blob from the retained repository. For a currently
   valid binding, also require its current HEAD and working file to match that
   blob and remain clean, as required by `evidence()` in `release_readiness.py`.
3. For a currently valid binding, rerun the existing `attest` command with the
   retained checkout as `--review-repo`, keeping the original candidate, Skill
   scope, review commit and path. Independently run `verify` and compare the
   resulting receipt: only the repository locator may change. Stop on changed
   identity/content or a new verification failure; retain the temporary checkout.
4. Keep obsolete records as historical evidence, not fresh release approvals.
   When relocating their local receipt locator, back up the exact old record,
   compare before writing to avoid overwriting a concurrent edit, and preserve
   every other field. Compare verification outcomes before and after and confirm
   the original commit/path/blob remains readable. Do not rewrite the historical
   review to make it match today's HEAD or report an unchanged stale result as a
   successful current validation. Report those limits separately.
5. Confirm no affected consumer still needs the temporary path, then resolve the
   installed Git Safety Net or its verified source and follow its
   [worktree retirement procedure](https://github.com/daymade/claude-code-skills/blob/main/git-safety-net/references/merge_verification.md#worktree-retirement--prove-the-checkout-is-disposable-before-removal).
   That separate owner is not bundled with standalone Skill Creator; if its
   required procedure/tools are unavailable, retain the checkout.
   Check the current binding again from the retained checkout after removal.
   Unavailable required evidence or an unresolved live consumer keeps retirement
   pending; an unrelated obsolete record does not require reviving its release.

## Rebind an unchanged distribution after main integration

The release executor may use `rebind` only when the original committed review
declares its complete additional repository dependency scope. The standard template
command includes the zero-extra-dependency declaration
`--rebind-dependency daymade-skill/skill-creator/scripts/packaging_policy.py`;
have the independent reviewer check its completeness before the original attestation.
When actual additional dependencies exist, name those complete roots with repeated
`--rebind-dependency` flags instead of retaining the zero-extra declaration. Name whole
cross-plugin dependency roots, not only the one helper called in a sample.
Missing, empty, null, duplicate or malformed declarations cannot enable reuse.
Legacy reviews without this declaration retain normal `attest`/`verify`; obtain
a normal reviewed binding before using rebind rather than retrofitting an old
review with an unreviewed dependency claim.

The helper automatically binds every shipped file of each **whole registered
plugin**, including sibling Skills and plugin-level helpers; the exact selected
plugin catalog objects; shared repository files; the packaging-policy source;
and every declared dependency's complete tracked tree. Skill files use the
shared packaging policy. Shared/dependency files are compared without exclusions.
Only `CHANGELOG.md` and unrelated catalog entries are outside the shared-file
comparison. File modes and Git blob identities must match. Internal symlinks bind
their complete tracked targets; escaping, dangling or cyclic links and submodules
block reuse. Missing roots, changed policy/dependencies/plugin metadata and changed source
identity block reuse. This route requires local marketplace sources and the
packaging-policy owner at the path shown above.

Dependency discovery and review quality remain human/agent review judgments:
the helper cannot infer complete dynamic dependencies or verify an external
service. An incomplete or unknown dependency closure requires normal review.
The machine check prevents a later caller from narrowing or expanding the
original exact Skill/dependency scope; it does not certify the original
declaration's semantic completeness.

Fetch current `origin/main` and integrate it with `git merge origin/main` so the
original reviewed commit remains an ancestor of the candidate. A rebase or rewrite
that drops that ancestry requires a new review. Then run:

```bash
python3 <skill-creator-path>/scripts/release_readiness.py rebind \
  --repo <source-worktree> --candidate <new-full-sha> \
  --from-candidate <original-reviewed-full-sha> \
  --base <fetched-main-full-sha> --skill-path <same-skill-root>
python3 <skill-creator-path>/scripts/release_readiness.py verify \
  --repo <source-worktree> --candidate <new-full-sha> \
  --skill-path <same-skill-root>
```

Repeat every original `--skill-path`; changed or omitted scope fails.
When distribution equivalence fails, use the changed paths printed by the helper
to scope the next normal review and reuse evidence for unaffected inputs.
Rebind writes a schema-2 local receipt and leaves both the original receipt and
committed review untouched. The verifier reopens the original archive, checks its
current committed clean path, original receipt digest, source identity, complete
distribution equality and the recorded base's commit identity and ancestry.
It recomputes this historical proof without substituting today's main. A changed
original receipt or invalid recorded base blocks verification; later unrelated
main advances leave that proof intact. Creating a rebind still requires current
fetched-main integration. Repeated identical rebind is
idempotent; existing different evidence is never overwritten.

The exact-head publication checker consumes the new receipt. Version progression,
privacy/security and repository publication checks still run through their
existing owners. A rebind is evidence reuse, not a new independent review or a
claim that changed content passed. Normal schema-1 writer/reader behavior remains
supported. Old readers reject schema 2; update the release-checking consumer
before relying on rebind. The helper does not fetch, commit an archive, push or
merge on the operator's behalf. Stop after the actual publication gate passes;
run a normal review when equivalence is rejected.

## Other attestation routes

For a spelling-only or pure formatting change, the existing review exemption can
be declared with `--review-not-required typo-only` or `format-only` and a nonblank
`--reason`, instead of the three archive arguments. This is an attributable author
classification, not a semantic validator. The gate cannot establish review quality,
reviewer independence, private visibility or whether the exemption is truthful;
those remain the review and operator contracts. Do not use an exemption to bypass
a substantive change or move the private artifact into a distributed repository.

For another repository using this external-archive helper, its push dispatcher
must call the matching verifier for its exact candidate and affected Skill roots.
Merely installing this Skill does not install a global hook. Until that integration
exists, invoke its compatible checker explicitly and inspect the result before
push. A repository-owned same-repository archive gate remains under that
repository's contract; this helper does not implement it.
