---
name: source-location-and-activation
description: >-
  Establish canonical source ownership before writing and verify registration, installation
  identity and actual consumption at delivery. Read before source checks and availability claims.
---

# Source location and activation

Read this source-owner procedure before the first write; read its delivery checks
when installation or local availability is in scope. Source-only requests retain
their authorized boundary. Name the current linked worktree root in `--repo`;
the Git common directory establishes its registered identity.

**NEVER edit installed skill copies first.** Treat all of these as installed/runtime copies unless the user explicitly says they are the source:
- `~/.codex/skills/<skill-name>`
- `~/.claude/skills/<skill-name>`
- `~/.agents/skills/<skill-name>`
- `~/.claude/plugins/cache/...`
- `~/.codex/plugins/cache/...`

Editing installed copies first causes changes to be:
- Lost when cache refreshes
- Not synced to source control
- Wasted effort requiring manual re-merge

**ALWAYS verify you're editing the source repository:**
```bash
# WRONG - cache location (read-only copy)
~/.claude/plugins/cache/daymade-skills/my-skill/1.0.0/my-skill/SKILL.md

# WRONG - personal installed copy unless explicitly used as source
~/.codex/skills/my-skill/SKILL.md

# RIGHT - source repository
<repo-root>/my-skill/SKILL.md
```

**Before any creation or edit**, run the source-owner check and say which path is source. This is separate from the private review archive and the runtime installation path:

```bash
uv run --project <skill-creator-dir> --frozen python <skill-creator-dir>/scripts/source_contract.py check-path <skill-dir> \
  --phase create --repo <source-repo> --scope marketplace
```

Stop on `invalid` or `unknown` before writing. An explicit `--repo` cannot override an existing source owner; for exported owner evidence, pass `--inventory <frozen-owner-inventory.json>`. New marketplace members must be registered before delivery; a permitted draft location is not a completed install.

When `source_contract` or a direct `python -m scripts.<module>` call is blocked by
a host PreToolUse hook demanding a concrete package path, read the hook's message
instead of adding shell indirection: static command-string hooks do not expand
`cd "$SC"`, `$(realpath ...)` or other shell variables, and a `~/.claude/skills/<name>`
symlink entry can resolve to a profile path that differs from the physical
package root string the hook expects. Resolve the physical directory once in a
separate read-only `realpath` or `pwd -P` call, then write that **literal absolute
path** directly in the command line (in `cd`, `--project`, or the module path).
Only do this to satisfy a legitimate path check with the verified physical
source — never bypass a hook denial or edit an unregistered copy to get around
`invalid`/`unknown`.

For managed local sources, omit `--repo` only when the source-sync owner's inventory can establish the repository identity. An unavailable inventory is `unknown`, not permission to guess. Inventory source paths must be qualified absolute paths; missing, null or blank paths cannot borrow the caller's current directory. Linked worktrees are checked by their Git common directory. Project-local Skills use `--scope project`; reviewing or installing third-party packages does not make their cache an authored source.

An ordinary independent clone of the same remote is **not** an authoring substitute for a registered managed source: its Git common directory differs, so the owner check correctly rejects it. Use independent clones for read-only inspection; use a registered linked worktree for edits, commits, review binding and publication. A same-repository sparse linked worktree preserves the registered common directory and is preferred when the source checkout contains unrelated WIP.

When the source-sync owner rejects its inventory with `source path is missing`, treat the named repository and path as the recovery target—not as a reason to edit the Skill under audit. Read that repository's current branch, full `HEAD`, full fetched `origin/main`, and bounded `git status` for the missing path. If any installed alias already consumes this checkout, or the audit will support an installation/availability claim, do not materialize a single path: use the `claude-switch-models-setup` source owner's host-scoped published-content adoption procedure so the complete consumed distribution, writer handoff, backup, exact tree identity and atomic no-follow controls apply.

Only a sparse-checkout **audit-only** repair may materialize the exact missing tracked path from an immutable ref, and only when no installed alias consumes the checkout and no installed-content claim will be made. Before writing, prove the path is tracked at that ref, no uncommitted/untracked/ignored replacement or wrong-type object occupies it, every parent is a real in-repository directory, and the writer is identified and has explicitly handed off. Without that handoff, stop; a quiet mtime is not ownership evidence. Back up the bounded pre-write state outside the repository, write through a same-directory temporary regular file with the published mode, fsync and atomic rename, then read back the exact blob/mode. Stop on live WIP, another writer, parent symlink, path escape or any drift; do not switch the shared checkout, delete WIP, or redirect installed links to a temporary worktree. Report the result as audit-only, never as installed-content parity.

For an approved independent Fleet clone, follow the source owner's
[leased-authoring procedure](https://github.com/daymade/claude-code-skills/blob/main/daymade-claude-code/claude-switch-models-setup/references/local-source-sync-architecture.md#leased-fleet-authoring-clones).
Its ordinary online check uses the deployed owner inventory without `--inventory`;
the exported-evidence option above remains for offline evidence checks.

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

If the available-skills list points at `~/.codex/skills`, `~/.claude/skills`, or a plugin cache, do not assume that path is source. Locate the repository-backed source first, edit it, validate it, and only then sync the installed copy when the user needs immediate local runtime use.

**Verify the actual consumed file before claiming availability.** A marketplace's registered source path does not identify its installed cache or prove session loading. Resolve the installed entry, read the content at that resolved location, and run the applicable fresh-host check. For source-backed aliases and ordinary versioned plugin copies, follow the installation and verification procedures in skill-governance’s skill-surface-governance reference. Source ownership, installation identity and current session evidence are separate checks.
