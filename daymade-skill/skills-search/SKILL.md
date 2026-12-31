---
name: skills-search
description: >-
  Runtime Tool-Search-Tool for local cold/hot Skills and configured local repositories
  before searching CCPM. Use BEFORE improvising whenever a task needs an external service,
  platform workflow, media/doc tool, or domain SOP not covered by preloaded Skills/Routers,
  and when discovering, inspecting, or managing Skills/plugins.
allowed-tools: Bash, Read
---

# Skills Search — Agent Behavioral Directives

## Runtime cold-library search (Agent-Native Lookup)

When the host preloads only a compact Hot Set + Routers, all remaining ~260
standalone cold Skills stay on disk in `~/.agents/skills/` (plus configured extra
local repos). **Let the Agent itself inspect the compact catalog semantically**
instead of relying solely on keyword matching:

- **MCP (`local-skills-search`)**:
  1. `list_skill_categories()` → inspect 9 compact domain categories (~220 tokens).
  2. `browse_skill_category(category)` → read bounded one-line summaries and choose by intent (for ambiguous cross-domain intents, delegate `browse_skill_category("all", confirm_full_scan=true)` to a fast isolated subagent so main context stays clean).
  3. `search_local_skills(query)` → fast shortcut when an exact service/tool name is known.
  4. `get_local_skill(name, query=...)` → load bounded `SKILL.md` (default 16K chars/page with `offset` pagination) + `scripts/` / `references/` and record telemetry.
- **Zero-dependency CLI fallback** (see [runtime tool search](references/runtime-tool-search.md)):

```bash
python3 <skill-dir>/scripts/runtime_search.py categories --raw
python3 <skill-dir>/scripts/runtime_search.py browse <category> --raw
python3 <skill-dir>/scripts/runtime_search.py get '<matched-skill-name>' --query '<short-intent>' --raw
```

## Local repositories first (immutable Git source audit)

For capability discovery or experience reuse, read
[local repository search](references/local-repository-search.md) and execute its
helper. Resolve the Skill directory from this loaded bundle, not an installed
path guessed from memory.

```bash
uv run --script <skill-dir>/scripts/local_sources.py list
uv run --script <skill-dir>/scripts/local_sources.py search '<capability>' --tier owned
```

For an inventory of repositories someone maintains, follow
[verify repository maintenance](references/local-repository-search.md#verify-repository-maintenance)
before attributing or counting sources.

For a task in a Git project, add `--project '<current-task-repository-root>'` to
that search. This includes committed `.claude/skills` and `.agents/skills` at
`HEAD` alongside every owned catalog; use the reference's explicit ref/root
options for a different project layout. Inspect the project coverage even when a
marketplace candidate matches. Omit this option when no project scope applies.

Search **every enabled repository in the owned tier** before choosing a candidate.
Read the returned `coverage`, examined counts and exact commit. A missing source,
bad configuration or interrupted scan is incomplete coverage, not "no Skill".
The default installation directory is an inventory, not the user's complete
source catalog. Configure all repositories the user named; do not stop after a
hit in the first one or silently infer paths for another machine.

Use progressive disclosure: catalog name/description → selected `SKILL.md` at
its returned commit → only the relevant linked reference/script. Metadata scores
rank candidates; read the capability, inputs, ownership and verification before
deciding it fits. Update a suitable existing Skill; create a new Skill when none
fits, rather than stuffing the workflow into an unrelated owner.

If this layer cannot resolve the remaining task, search configured `trusted`
repositories, then use the existing CCPM search below. Record why expansion was
needed; do not send private paths, repository names or contents to the registry.
Do not use an external hit to hide a failed local scan.

## CCPM preparation (only when needed)

For external registry discovery or an explicitly requested install/update/manage
operation, check `command -v ccpm`. If unavailable, `npx @daymade/ccpm` is the
existing CLI fallback. Local lookup needs neither CCPM nor registry credentials.
Use `npx @daymade/ccpm setup` only when the user requests ecosystem setup: it
also configures integrations and is not a prerequisite for an offline search.
Source verification on `https://ccpm.dev` (the JSON and Markdown endpoints below)
needs only `curl` and no login or CCPM CLI.

## Core Behavior

Execute the selected local helper or `ccpm` command yourself through the shell.
Do not ask the user to copy-paste a command you can run within the task's authorization.

If `ccpm` is not globally installed, use `npx @daymade/ccpm` as a drop-in replacement for `ccpm` commands below (for installs, prefer the exact `sourceStatus.projectInstallCommand` string).

## Intent Mapping

Match the user's intent to the correct action:

| User Intent | Action |
|-------------|--------|
| "find skills for X" / "search X skills" / reuse before writing a Skill | Owned repositories → configured trusted repositories → `ccpm search <query>` if still needed |
| "what skills are popular" / "top skills" | `ccpm popular` |
| "what's new" / "latest skills" | `ccpm recent` |
| "install X" / "add X skill" | Check existing local copies, then follow [CCPM install and source check](#ccpm-install-and-source-check) (read `sourceStatus` before any install) |
| "what does X do" / "tell me about X" | Read the local candidate first; `ccpm info <skill-name>` for registry candidates |
| "what skills do I have" / "list skills" | `ccpm list` |
| "remove X" / "uninstall X" | `ccpm uninstall <skill-name>` |
| "update X" / "update all skills" | `ccpm update [name] [--all]` |
| "I need help with PDF/Excel/..." | Local discovery first; expand to `ccpm search <topic>` if needed, then inspect fit before suggesting installation |

## Execution Rules

1. **Always execute directly** — run the selected local helper or `ccpm` command, never ask the user to run it manually.
2. **Summarize results** — after executing, present the output in a clear, readable format.
3. **Choose from the result** — a local Skill may already be installed. Verify that separately; do not reinstall merely because it was found. If installation is needed, retain the existing opt-in installation flow. After install, remind the user to restart Claude Code.
4. **Handle errors gracefully** — if `ccpm` is not found, fall back to `npx @daymade/ccpm`. If the registry is unreachable, say so clearly.
5. **Namespaced skills** — support `@namespace/name` format: `@` names a namespace, which can differ from the displayed publisher. The public CCPM scoped namespace is `ccpm-system` (e.g., `@ccpm-system/bilibili-source`); `@daymade` is not a catalog namespace. Never guess a namespace — resolve it from `catalog.json`, `pkg`, or the package's `.md` page.

## CCPM install and source check

`ccpm search` and `ccpm info` read registration metadata only: they do not print
`sourceStatus`, `ccpm search` can list bare names for scoped or suite entries, and
CCPM 0.2.4 ends both with a bare `ccpm install ...` hint that omits
`--project`. Treat those commands as candidate lookup only, never as install
authorization. Confirm candidates with CCPM's public read-only source evidence
(no login needed; `https://ccpm.dev/llms.txt` lists the current endpoints):

```bash
# Single entry JSON -> read .sourceStatus (and top-level currentUpstreamOption for upstream alternatives)
# Omit &namespace=... only for an unscoped global entry (namespace=null); scoped names require it
curl -sS "https://ccpm.dev/_edge/pkg?name=<name>&namespace=<namespace>"
curl -sS "https://ccpm.dev/_edge/pkg?name=<name>"

# Same entry as Markdown -> Source and installation, upstream reference, other registrations
curl -sS "https://ccpm.dev/@<namespace>/<name>.md"
curl -sS "https://ccpm.dev/<name>.md"

# Task/keyword discovery with real namespaces and sourceStatus in one pass
# (with jq; without jq, fetch catalog.json and filter its .skills by name/description locally)
curl -sS https://ccpm.dev/_edge/catalog.json | jq '.skills[] | select(.name + " " + .description | test("<keyword>"; "i")) | {namespace, name, version, kind: .sourceStatus.kind, projectInstallCommand: .sourceStatus.projectInstallCommand}'
```

- A bare `pkg?name=<name>` or `/<name>.md` lookup queries only the unscoped (`namespace: null`) registration. On HTTP 404 (JSON `{"error":"Skill not found"}` or Markdown `# Skill Not Found`), do not conclude CCPM lacks the skill: look it up in `catalog.json` or try `namespace=ccpm-system` / `/@ccpm-system/<name>.md`. Also read `otherRegistrations` or the `.md` page's `Other registrations with this name` for sibling registrations, and verify each one's own `sourceStatus` rather than assuming they share it.
- Send only generic capability words to external registry endpoints — never private local paths, private repository names, or file contents.

Then branch on the entry's `sourceStatus`:

1. **Non-empty `sourceStatus.projectInstallCommand`** (verified `standalone` entries with `version.kind` `matches`):
   - Run this exact returned command verbatim (typically `npx @daymade/ccpm install <name> --project` or `npx @daymade/ccpm install @ccpm-system/<name> --project`). Keep `--project` so files land in `<project>/.claude/skills/`, not user-level `~/.claude/skills/`.
   - Before running, check `.claude/skills/` and `~/.claude/skills/` for an existing folder of that skill name: CCPM 0.2.4 can report success while reusing a stale same-name directory, and a personal `~/.claude/skills` copy takes precedence over the project copy. Inspect an existing copy instead of blindly reinstalling or `--force`-ing over it.
   - Treat `sourceStatus` as a pinned snapshot when `evidenceMode` is `build-snapshot`: note `checkedAt` and open the pinned `sourceUrl` to review `SKILL.md` and bundled scripts; check `comparisonUrl` to see whether the branch moved after that check.
   - Run from the project root within the task's authorization, then verify the installed `SKILL.md` under `.claude/skills/` and compare it against `sourceUrl`.
2. **Empty/null `projectInstallCommand` (`missing`, `suite`, or version-mismatched `standalone`)**:
   - **Do not fall back to `ccpm install` on the bare or old scoped name.** A `missing` entry's registered source path no longer exists (often moved into a suite or a monorepo subdirectory), a `suite` entry is not a standalone package, and a version-mismatched registration has not matched its declared source version.
   - Read the entry's `.md` `## Source and installation` (`Next step`, and `Checked source` / `Marketplace declaration` where present) and `https://ccpm.dev/help#check-source`, then by `sourceStatus.kind`:
     - **`missing` (`path-missing`)**: tell the user the historical standalone source path is missing, then read the `.md` page and the JSON's top-level `currentUpstreamOption` together with `Other registrations with this name`:
       - **`## Current upstream option` or `## Dated upstream reference`** (whichever the page presents — current option vs dated evidence snapshot): when the option is non-withdrawn and provides suite commands, or `currentUpstreamOption.installCommands` is non-null in JSON (`marketplaceAddCommand` and `pluginInstallCommand`), use those two `claude plugin marketplace add ...` and `claude plugin install ...` commands directly as the verified suite option. Check `Member directory` (`suite.memberDirectory` in JSON) for the actual suite folder — `documented-migration` entries can point to a renamed target member. Explicitly tell the user this installs a plugin suite, not the standalone package. If no install commands are given, use the section's `Suite`, `Publisher's suite installation guide`, and `Suite member source` links.
       - **`## Withdrawn upstream`** (`currentUpstreamOption.kind` `withdrawn`, `installCommands: null`): withdrawn entries never provide install commands — never give or run an install command for the withdrawn package; report the withdrawal and offer to keep any working local copy or find another skill.
     - **`suite` (`suite-root` / `suite-member`)**: follow the `Checked source` and `Marketplace declaration` links to the owning suite's plugin install guide (`claude plugin marketplace add ...` then `claude plugin install <plugin>@<marketplace-name>`; for `daymade-skill` in `daymade/claude-code-skills`, `claude plugin install daymade-skill@daymade-skills`).
     - **`standalone` with `version.kind` `differs` (`Source version differs`)**: the checked source declares a different version from the registration. Open `sourceStatus.sourceUrl` and `sourceStatus.version.declarationUrl`, explain the mismatch, and offer source-verified options (such as the repository's plugin marketplace at a pinned ref) rather than installing the unconfirmed package.
   - Present these verified options and let the user choose before installing a multi-skill suite or changing scope; never silently substitute a plugin suite for a requested single skill.

## Command Reference

### Search
```bash
ccpm search <query> [--limit <n>] [--tags <t1,t2>] [--author <name>] [--smart]
```

### Discovery
```bash
ccpm popular [--limit <n>]       # Most downloaded
ccpm recent [--limit <n>]        # Recently published/updated
```

### Install & Manage
```bash
# Prefer sourceStatus.projectInstallCommand verbatim; it carries --project.
# Bare `ccpm install <name>` installs user-level (~/.claude/skills) and can reuse
# a stale same-name folder — never run it without verified sourceStatus + intent.
ccpm install <name> --project    # Install to current project (.claude/skills/) only
ccpm install <name> --force      # Force reinstall (only after inspecting existing copies)
ccpm list                        # List installed skills
ccpm info <skill-name>           # Registry metadata only; does not print sourceStatus
ccpm update [name]               # Update a skill
ccpm update --all                # Update all skills
ccpm uninstall <skill-name>      # Remove a skill
```

## Post-Install Reminder

After any successful install, always tell the user:

> Skill installed successfully. Please restart Claude Code (or start a new conversation) for the skill to become available.

For a `--project` install, also confirm the skill's `SKILL.md` exists under `.claude/skills/`; if a same-named personal skill exists in `~/.claude/skills/` (or a managed skill is present), it takes precedence over the project copy, so check `/skills` in the fresh session to confirm which copy is active.

## MCP Server Alternative

For Claude Desktop users who want native tool integration (no Bash needed), the same functionality is available as an MCP server:

```json
{
  "mcpServers": {
    "skill-search": {
      "command": "npx",
      "args": ["-y", "skills-search-mcp"]
    }
  }
}
```

The `skills-search-mcp` server wraps the external `ccpm` CLI. It does not search this Skill's
configured local repositories; local discovery remains with `local-skills-search` / the bundled helper.

## Troubleshooting

### "ccpm: command not found"
Use `npx @daymade/ccpm` instead, or install globally: `npm install -g @daymade/ccpm`.

### Skill not available after install
Restart Claude Code — skills are loaded at startup.

### Permission errors
Check write permissions to `~/.claude/skills/`. Try installing with `--project` for project-level scope.
