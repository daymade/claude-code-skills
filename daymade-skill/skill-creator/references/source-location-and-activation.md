---
name: source-location-and-activation
description: >-
  Locate the intended Skill authoring path and diagnose source ownership.
  Verify registration, installed identity and consumption at delivery.
---

# Source location and activation

## Locate the authoring path

Identify the intended target from the task, checkout and repository layout.
Resolve symlinks and prefer the repository-backed source. Treat these locations
as installed projections by default:
- `~/.codex/skills/<skill-name>`
- `~/.claude/skills/<skill-name>`
- `~/.agents/skills/<skill-name>`
- `~/.claude/plugins/cache/...`
- `~/.codex/plugins/cache/...`

Editing installed copies first causes changes to be:
- Lost when cache refreshes
- Not synced to source control
- Wasted effort requiring manual re-merge

Use the repository path, such as `<repo-root>/my-skill/SKILL.md`, for a
repository-source edit. Use an installed location as an authoring target only
when the task identifies that location as the intended source.

When the source-owner check would help locate or explain the source, run it
against the intended target. Keep that path distinct from any review archive
or runtime installation path:

```bash
uv run --project <skill-creator-dir> --frozen python <skill-creator-dir>/scripts/source_contract.py check-path <skill-dir> \
  --phase create --repo <source-repo> --scope marketplace
```

Continue the authorized edit at the intended target if the diagnosis is
`valid`, `invalid` or `unknown`, or if the helper fails or is unavailable.
Record any missing entries, owner mismatch or helper error when observed.
Keep unverified ownership unknown. Recover inventory when needed for
registration or installation verification.

Name the current linked worktree root in `--repo`. Its Git common directory
preserves the registered repository identity. Use a sparse linked worktree when
you need that identity without disturbing unrelated work in the source checkout.
An independent clone has its own Git common directory. Record that distinction
when it is the intended target.
Use `--scope project` for project-local Skills. For frozen diagnostic evidence,
pass `--inventory <frozen-owner-inventory.json>`. Qualify inventory paths with
absolute paths. Record a missing or blank path as unknown without substituting
the current directory. A repository argument identifies the candidate checkout
and the checker still evaluates ownership.

When a host PreToolUse hook requests a concrete package path for a diagnostic
command, resolve the physical package directory with `realpath` or `pwd -P` in
a separate read-only call. Supply that literal path, since command-string hooks
may not expand shell variables or command substitution. If an actual write is
rejected by the host, record the tool and failure and leave host enforcement in
place.

## Recover inventory for registration or installation checks

When repairing inventory for registration or installation after `source path is missing`, use the named repository and path as the recovery target. Read that repository's current branch, full `HEAD`, full fetched `origin/main`, and bounded `git status` for the missing path. If any installed alias already consumes this checkout, or the audit will support an installation/availability claim, do not materialize a single path: use the `claude-switch-models-setup` source owner's host-scoped published-content adoption procedure so the complete consumed distribution, writer handoff, backup, exact tree identity and atomic no-follow controls apply.

Only a sparse-checkout **audit-only** repair may materialize the exact missing tracked path from an immutable ref, and only when no installed alias consumes the checkout and no installed-content claim will be made. Before writing, prove the path is tracked at that ref, no uncommitted/untracked/ignored replacement or wrong-type object occupies it, every parent is a real in-repository directory, and the writer is identified and has explicitly handed off. Without that handoff, stop; a quiet mtime is not ownership evidence. Back up the bounded pre-write state outside the repository, write through a same-directory temporary regular file with the published mode, fsync and atomic rename, then read back the exact blob/mode. Stop on live WIP, another writer, parent symlink, path escape or any drift; do not switch the shared checkout, delete WIP, or redirect installed links to a temporary worktree. Report the result as audit-only, never as installed-content parity.

For managed registration or release from an approved independent Fleet clone,
follow the source owner's
[leased-authoring procedure](https://github.com/daymade/claude-code-skills/blob/main/daymade-claude-code/claude-switch-models-setup/references/local-source-sync-architecture.md#leased-fleet-authoring-clones).
Use the deployed inventory for online checks or the frozen inventory option for
offline verification.

## Verify release and installation

Verify exact source registration before delivering a marketplace member. Verify
the installed identity and actual consumption when local availability is in scope.

**Before releasing an affected executable entry**, run a minimal safe command through
its declared distribution form, such as a source-backed symlink or installed package;
include a path containing spaces when that form is supported. Check both the exit
status and the expected, meaningful output: exit 0 with empty output is not success
when the command promises help, JSON or another result. Running only the source path
does not test entry-point detection or path resolution through the installed form.
Use a temporary representative entry before publication when the actual installation
cannot yet contain the candidate; do not claim that probe proves installation.

For local stdio MCP servers or executable entries that invoke external CLIs under a
GUI host (which typically spawns with a minimal `PATH` such as `/usr/bin:/bin`), also
run the configured command and arguments under a stripped environment, then exercise
a real protocol handshake plus one bounded read-only tool or probe call. Passing only
in an interactive login shell misses `exit 127` failures when tools installed in
`~/.local/bin` or Homebrew paths are absent from the host's minimal `PATH`.

Build the probe from the actual configured command rather than copying a fixed
environment. In Bash, store the configured executable and each argument in the `argv`
array. For a Node/npx entry, set `NODE_DIR` to the selected Node installation's `bin`
directory. When the current macOS discovery implementation requires session-scoped
`TMPDIR`, use:

```bash
# argv contains the configured command and arguments; preserve the real TMPDIR.
env -i HOME="$HOME" TMPDIR="${TMPDIR:?set to the real session value}" \
  PATH="/usr/bin:/bin:/usr/sbin:/sbin:$NODE_DIR" \
  "${argv[@]}"
```

The `TMPDIR` guard fails instead of silently selecting another discovery context.
Inspect the current discovery implementation or official documentation and preserve
only the session inputs it actually requires; do not invent a `TMPDIR` requirement
for every server. A stripped-probe failure does not prove the real GUI client or
desktop application is broken. Do not print credentials or tokens from discovery files.

An absolute Node path is not enough when `npx` subsequently launches a package
binary or another child process that resolves `node` through `PATH`; this is why the
example includes the selected Node directory. Keep configuration readback, process
startup, MCP `initialize`, `tools/list`, and the read-only business call as separate
observations.

After release and synchronization, run the applicable task smoke through the actual
installed entry when local use is in scope. Keep source, distribution-form, installed
identity and business-result evidence distinct. Reuse unchanged evidence; this recipe
does not require a new test suite, browser or live login for an instruction-only Skill.

**Post-merge verification when the shared local source checkout is occupied:** If the
PR has already merged to `origin/main` but the primary local source checkout (which
host skill symlinks target) is actively held by another branch or live uncommitted
work, do not switch branches, pull over live work, or redirect shared host symlinks.
Instead, materialize a temporary isolated checkout at the exact merged commit SHA,
create a temporary consumer symlink directory pointing at the merged skill directory,
run readback plus applicable validation and tests through that symlinked consumer path,
and remove the temporary checkout and symlinks afterward. Report two separate facts:
(1) the isolated consumer-symlink verification result at the exact merged commit, and
(2) the untouched live host installation state (current branch, `HEAD`, and whether it
already includes the merged commit).

**Multi-root symlink safety:** On hosts that mirror or auto-sync multiple local skill
roots (such as `~/.agents/skills/<name>` and `~/.claude/skills/<name>`), check whether a
target symlink already exists (`test -L`) or replace in place with `ln -sfn` instead of
running plain `ln -s <source> <existing-symlink-dir>`. Plain `ln -s` against an existing
symlinked directory follows the link and creates a self-referential untracked symlink
inside the source repository. Always verify `git status --porcelain=v1 --untracked-files=all`
on the source checkout after syncing local links.

**Multi-root sync parity:** When a standalone or project-bundled Skill is installed as
copied directories or per-host entries across multiple active agent hosts on the same
machine (for example `~/.agents/skills/<name>`, `~/.claude/skills/<name>`, and
`~/.codex/skills/<name>`), enumerate every host root where `<name>` already exists and
update plus verify byte-parity across all of them in the same rollout. Syncing only one
host root silently leaves sibling hosts executing stale instructions or scripts.

At delivery, run the read-only check against the requested Skill name and declared source owner, not merely whatever happens to appear in a catalog:

```bash
uv run --project <skill-creator-dir> --frozen python <skill-creator-dir>/scripts/source_contract.py audit <skill-dir> \
  --repo <source-repo> --scope marketplace --install-path <installed-skill-entry>
```

This checks source containment, exact registration and source-backed installation identity. It never proves a current session loaded the Skill. Pass the original user outcome and separate source/install paths to `skill-reviewer`'s delivery contract; a runnable Skill, green tests and catalog visibility cannot substitute for ownership validation. Keep the contract private when it contains local paths. Missing runtime observations remain `unknown`.

For a catalog entry in `~/.codex/skills`, `~/.claude/skills`, or a plugin cache,
trace the installed path to the intended authoring source. Sync the verified
release when the user requests immediate local availability.

**Verify the actual consumed file before claiming availability.** A marketplace's registered source path does not identify its installed cache or prove session loading. Resolve the installed entry, read the content at that resolved location, and run the applicable fresh-host check. For source-backed aliases and ordinary versioned plugin copies, follow the installation and verification procedures in skill-governance’s skill-surface-governance reference. Source ownership, installation identity and current session evidence are separate checks.
