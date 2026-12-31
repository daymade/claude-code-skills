---
name: context-inversion-and-state
description: >-
  Design self-contained reusable Skills that invert missing domain or project
  context onto scoped task inputs, with optional user-authorized local profiles
  outside the Skill bundle. Read when authoring or refactoring a reusable
  methodology Skill that needs brand, project, compliance, or workspace facts
  without hardcoding private repos or repeating onboarding every session.
---

# Context inversion and persistent local state

Apply this contract when a Skill bundles **reusable domain methodology** (such as
copywriting, security/compliance review, proposal drafting, or operational audits)
that must work across different brands, projects, teams, or workspaces without
hardcoding private repositories or forcing the user to re-paste the same context
every session.

Skip this contract for pure stateless transforms (format conversion, single-file
linting) or software/account setup flows:

- For tool installation, login, running services, or human consent steps, use
  [first use and recovery](first-use-and-resume.md).
- For user-approved recurring visual report forms, use
  [report-template approval](authoring-and-reuse.md#show-the-result-not-just-the-work).

## 1. Invert domain context instead of hardcoding it

Keep the Skill bundle **self-contained in methodology** and **agnostic to any one
customer, product, or private repository**:

| Layer | Where it lives | Examples | Rule |
|---|---|---|---|
| **Reusable methodology** | Inside the Skill bundle (`SKILL.md`, `references/`, `scripts/`, `assets/`) | Decision trees, domain frameworks, quality gates, scoring rubrics, mode switches, deterministic helpers | Must run out of the box once required context slots are supplied; never depend on an author's private repo path, client name, or hardcoded SKU |
| **Injected domain context** | Supplied by the current task from its authorized inputs, workspace, or saved profile | Brand/product facts, target audience, offer boundaries, compliance red lines, local SSOT file pointers | Declare the capability and its minimum facts, named slots, accepted sources, and freshness requirements |
| **Task-scoped firsthand input** | Supplied for the task and available to its verified continuation | Today's topic, specific incident log, firsthand customer quote, current batch files | Ask when blocking and keep one-time answers in the task |

When retiring or consolidating a narrow, customer-specific Skill into a unified
reusable Skill, preserve reusable domain methodology inside the unified bundle,
extract customer-specific facts into an injected context contract, and keep
authorized recurring user/project settings in their existing local owner when
persistence is useful. Support a complete run with supplied inputs alone.

**Private-to-shared split lossless gate.** When migrating a personal Skill to a
shared team or public repo and moving sensitive finalized samples, war stories, or
visual assets into an unbundled private archive directory, archiving bytes alone
is a lossy migration for the original author. Treat a split migration as lossless
only when the shared Skill also ships an optional local context loader (for
example `<skill-dir>/scripts/context_store.py` with an `import-pack` subcommand
that resolves relative paths from an unbundled declarative `context-pack.json`
manifest) that:

- degrades cleanly on machines with no local profile configured
  (`status="default_only"`, `ready=true`, exit `0`), and
- live-verifies every configured local path when a profile or imported pack is
  present, returning `ready=false` and exit `3` on missing sources under the same
  `missing_local_sources` liveness rule as `resolve`, `show`, and `list`.

Keep absolute pack roots and personal machine paths in per-machine local state or
supply them to `import-pack` at import time, and keep paths inside
`context-pack.json` relative to the unbundled pack root, so the shared bundle
hardcodes no personal path while `import-pack` records live-verified local
pointers in the local profile.

Keep task receipts with the task. Use them to locate completed work and resume at
the first unfinished step. Check current capability, account, provider, effective
authorization and availability through the operation's owner before acting.

## 2. Classify every context slot explicitly

Declare each slot's missing-value behavior before writing generation instructions:

| Slot class | Missing behavior | Example |
|---|---|---|
| **Blocking** | **Stop before production.** Do not fabricate load-bearing facts or silently substitute generic filler | Core product/offer truth, mandatory compliance rules, authoritative pricing/terms |
| **Optional** | Degrade cleanly to built-in Skill defaults and state which default was applied | Secondary tone preferences, optional formatting nuances, supplementary references |
| **Conditional escalation** | Optional in baseline mode; **escalates to blocking** when the user selects a higher-risk mode or claim | Firsthand customer story or live warranty terms: optional in a generic explainer, blocking when drafting an authentic operator case study or real-lead commercial reply |

**Explicit placeholder-skeleton escape hatch:** Never silently guess blocking
facts to appear helpful. If the user explicitly asks to proceed before supplying
blocking slots, emit a clearly labeled **structure-only skeleton** with explicit
`[TBD: <missing-slot>]` markers and an unverified-gaps list, marked not
publish-ready.

## 3. Bind the task, resolve inputs, and continue

Put this loop in the Skill's ordinary entry before any content generation or
external action:

1. **Bind the subject and permitted sources before opening any profile or
   project body.** For each deliverable in the current request, bind its subject,
   required slots, one-time overrides and permitted sources. Distinguish the
   subject being served from a quoted example, comparison, or excluded project.
   Treat same-name matches, a former `cwd`,
   cached selections and stale `--profile` arguments as hints to verify against
   current intent. Use only authorized selector metadata to disambiguate.
   On a handoff, pass the bound subject and the minimum permitted slots or
   source pointers. A request to use only current material limits the resolver
   to that material even if it receives an old selector. To use another project's
   style, receive only the approved tone slot or excerpt from the user or its
   authorized data owner. Keep the donor's profile body, business facts and
   source pointers outside the consumer's inputs.
2. **Resolve within that scope non-interactively first.** Prefer (a) explicit
   task values/paths, then (b) an applicable saved local profile selected by
   verified `--profile <slug>`, alias or bound workspace root, then (c) declared
   workspace-local files when bound. For equal-ranked eligible profiles, return
   `ambiguous` with authorized candidate slugs and ask the user to choose before
   reading their bodies. If only a legacy record contains the selector, use
   [legacy profile lookup](#legacy-profile-lookup) before opening any record.
   A switch closes the earlier task's lookup scope. For
   a clear same-task follow-up or return to a named earlier task, rebind that
   task, apply the latest limits, and reuse its still-valid inputs and progress.
   Ask only when the task identity or required source remains unresolved.
3. **Verify live local pointers and compute coverage.** Apply the task's source
   limits to a selected profile's file or directory pointers (`source_paths`)
   before using them. Check that each permitted pointer still exists and is
   readable. Treat a required slot available only from an excluded source as
   missing. Compute `present`,
   `missing_blocking`, `missing_optional`, and `missing_local_sources` for the
   selected execution mode.
   - **Liveness invariant:** `ready` must be `false` whenever **either**
     `missing_blocking` or `missing_local_sources` is non-empty—consistently
     across every read command (`resolve`, `show`, `list`). Never return
     `status=needs_context` alongside `ready=true`, and never treat a cached
     profile as live without re-checking local paths.
4. **Ask once when incomplete.** If `ready` is `false`, halt production and emit
   one consolidated **Missing-Context Card** containing:
   - which profile/workspace matched (or none),
   - which durable slots are already satisfied (reused, not re-asked),
   - only the remaining missing blocking slots or disappeared local paths, with
     one-line examples of acceptable answers (inline facts or local file paths),
   - the optional placeholder-skeleton opt-in if the user wants structure only.
5. **Continue with the supplied slots.** Apply an answer or one-time override to
   the named deliverables and slots, including their continuation. Resolve other
   deliverables and slots from their own permitted inputs and defaults in the same
   turn. Persist a slot only when the user asks for
   a standing default or explicitly delegates durable decisions for that class.
   Bind the decision to its user or workspace, subject, applicable category and
   validity period. Preserve the prior value or absence so the user can revoke
   the change and restore a still-applicable baseline. Apply revocation to future
   default resolutions within that scope. Preserve unrelated edits, existing
   artifacts and their review status. On resume, retain the recorded artifact
   revision and continue from the first unfinished step. Require authorization
   for that artifact before editing or resubmitting it. Where persistence is
   authorized, use stable user-local storage:
   - Default root: `${XDG_CONFIG_HOME:-~/.config}/<skill-name>/profiles/<slug>.json`
     (support an explicit env override such as `<SKILL_NAME>_CONTEXT_DIR` for
     isolated tests).
   - Never write profiles into the Skill directory, plugin cache, or source
     repository: Skill updates replace bundles, and public repos must not absorb
     user data.
   - Never persist passwords, API keys, OAuth tokens, or private credentials in
     context profiles; keep secrets with their dedicated auth owner.
6. **Reuse matching durable settings on later tasks.** After binding the new
   task, resolve its permitted saved settings even from another `cwd`, recheck
   pointer liveness and validity, and inject satisfied slots without re-asking.
   Request only missing required inputs. Apply one-time overrides to their bound
   deliverables and slots without replacing the saved settings.

## 4. Local profile-store engineering contract

When a Skill ships a deterministic local helper (for example
`<skill-dir>/scripts/context_store.py`) to implement the loop above, enforce these
invariants:

- **Deterministic exit codes and streams:**
  - `0`: resolved and ready, or non-interactive read/write completed.
  - `2`: invalid arguments, unsafe slug/path, symlink violation, or malformed
    stored profile; emit structured JSON error on `stderr`, never an unhandled
    traceback.
  - `3`: valid execution where context is incomplete (`needs_context`) or
    multiple profiles tie (`ambiguous`); emit structured JSON payload on `stdout`
    naming exact missing slots, missing paths, or candidate slugs.
- **Slug, symlink, and permission hygiene:** Validate slugs with a strict
  allowlist (e.g. `^[a-z0-9][a-z0-9._-]{0,63}$`), verify resolved target paths
  remain inside the profiles directory, reject symlinked profile files on read
  and write, and enforce restrictive permissions (`0o700` directory, `0o600`
  profile file).
- **Atomic writes and partial-update merge:** Write via a same-directory
  temporary file plus atomic `os.replace()` so interrupted writes never corrupt
  the prior profile. Saving one slot must merge into the existing profile without
  wiping untouched slots; clearing a slot requires an explicit `--clear-slot`
  flag, and deleting a profile requires an explicit `--confirm` flag.
- **Defensive read validation:** Catch `OSError`, `UnicodeDecodeError`, and
  `json.JSONDecodeError`. Validate required schema fields and container types
  (`slug` non-empty string, `slots` mapping, `aliases`/`workspace_roots`/
  `source_paths` lists of non-empty strings) before computing coverage; reject
  corrupted files with exit `2` rather than raising `KeyError` or silently
  dropping invalid elements.
- **Schema versioning:** Record `schema_version` in every saved profile; pair
  any format change with
  [persisted-format compatibility](stateful-script-verification.md#persisted-format-compatibility).
  Preserve valid existing defaults and original records. Treat unverified
  provenance, scope or expiry conservatively. Keep a required fact unresolved or
  apply the existing strict fallback for an unknown grant.
- **Distinctive aliases only:** Never register broad everyday words (such as
  `"personal"`, `"work"`, or `"notes"`) as profile aliases. Once a second
  workspace-bound profile exists, ordinary task wording containing that word
  collides across index lookup and causes false `ambiguous` (exit `3`) ties.
- **Slug-scoped `--unset-default`:** Verify `index.default_profile == slug` before
  restoring `prior_default_profile` on an unset. Unsetting a non-default slug or
  retrying the same unset twice must stay idempotent and never revoke another
  profile's default.
- **Symlink rejection before existence checks on every read command:** Check for
  a symlinked `<state-dir>` or profiles directory before checking slug existence
  on every read command, including `show` (not only `resolve` and `list`), so a
  symlinked state or profiles directory exits `2` before any exit `3` for a
  missing slug.
- **Explicit write surface, cross-platform locks, and top-level `--state-dir`:**
  Document every path the helper creates under `<state-dir>` (`index.json`,
  `profiles/<slug>.json`, persistent `locks/store.lock`, `0o700` directories, and
  transient `.tmp` files), distinguishing persistent lock files from transient
  same-directory temporaries replaced atomically. Guard POSIX-only `os.fchmod`
  with `hasattr` when shipping Windows lock fallbacks, and accept `--state-dir`
  as a top-level flag before subcommands with precedence `--state-dir` > env
  override > `XDG_CONFIG_HOME` > `~/.config` (appending `<skill-name>` under the
  config-home bases) so managed hosts with a custom `XDG_CONFIG_HOME` stay
  deterministic.

### Legacy profile lookup

1. Resolve a verified, in-scope `--profile <slug>` through the existing reader,
   opening only the named record. For an alias or workspace with missing, stale
   or incomplete selector metadata, keep bodies closed. Ask once for a confirmed
   profile, a user-supplied mapping or the required facts for this task.
2. For lasting alias or workspace lookup, obtain approval for a one-time mapping
   migration and its exact scope. Use a confirmed user mapping or let the local
   profile owner read only the explicitly approved legacy files. Preview the
   scoped alias/workspace-to-slug mapping using selector metadata alone. Resolve
   equal scoped matches with the user before opening any candidate body during
   task execution. Keep `ambiguous` if the tie remains.
3. Publish the approved mapping atomically outside the bundle, leaving the
   legacy records intact. Keep the prior mapping or its absence so rollback
   restores the selected entries and preserves unrelated edits. Verify legacy
   explicit lookup and migrated alias/workspace lookup from the ordinary entry.
   Consult the map in daily use and open only the permitted, resolved profile.
   After rollback or when a binding is unverified, use the missing-map route.

## 4b. Lightweight single-skill user preferences and fail-closed thresholds

When a Skill needs **per-user operating preferences or authorization thresholds**
(such as an autonomous spend cap, quota reporting defaults, or output resolution
defaults) rather than full multi-project domain profiles, use a single-file store
instead of hardcoding values inside a shared Skill or keeping tool-specific caps
in global `CLAUDE.md` / `AGENTS.md`:

- **Storage path & permissions:** `${XDG_CONFIG_HOME:-~/.config}/<skill-name>/preferences.json`
  with an env override (e.g. `<SKILL_NAME>_CONFIG_DIR`) for isolated tests,
  `0o700` directory / `0o600` file, atomic same-directory temp + `os.replace()`,
  and exit `2` on symlinked, malformed, non-UTF-8, or negative/invalid values.
- **Fail-closed default invariant for risk/spend caps:** Any autonomous spend,
  budget, or approval-bypass threshold MUST default to `0` (or the strictest
  confirmation-required setting) when the file is absent or the field is unset.
  Installing a shared team or public Skill on another user's machine must never
  silently inherit the author's personal allowance.
- **Entry-routing pairing:** When moving a personal standing authorization out
  of a global instruction file into a Skill's local preference store, verify that
  the active host's Skill discovery or prompt-boundary routing reliably loads the
  Skill whenever the user invokes that service, and run `resolve` before any
  spend or external action.
- **Judgment-table iteration:** When a
  preference store holds a decision table (recording-type archive choices,
  category defaults, routing precedents), an input that matches no stored type
  falls back to the Skill's built-in criteria. Ask once if the task requires a
  decision, then apply the answer to the current task. Write back only on an
  explicit request to keep that judgment or under an existing delegation covering
  its decision class, scope and period. Reuse applicable rows on later tasks.
  Keep missing, unmatched, expired or revoked rows on their owning fallback.
  Preserve the dedicated provider, account and spend checks for operational
  actions, including an existing in-scope authorized route. Require the action
  owner's current authorization check before any external action.

## 5. Verify the inversion and persistence contract

Select the affected controls below in an isolated temporary directory (using the
store's env override or isolated `HOME`—never mutate live user profiles). Pair
deterministic store tests with output-level behavior replays for agent routing:

| Case | Falsifiable observation |
|---|---|
| Empty store + bare request | Helper exits `3` (`needs_context`); agent stops before generation and emits one consolidated Ask-Once card with zero fabricated blocking facts |
| Explicit skeleton opt-in | Agent emits `[TBD: <missing-slot>]` markers and an unverified-gaps list, explicitly labeled not publish-ready |
| Authorized save + resolve from another `cwd` | For a bound subject, baseline mode exits `0` (`ready`) with zero re-prompting. Conditional mode reuses saved slots and asks only for the newly blocking task-scoped slot |
| Partial update, clear, and delete guards | Updating slot B preserves slot A after close/reopen; `--clear-slot` clears only the named slot; `delete` without `--confirm` refuses and leaves the file intact |
| Stale local source path | Deleting or moving a saved `source_paths` entry sets `ready=false` consistently across `resolve`, `show`, and `list`, and names the missing path |
| Malformed, non-UTF-8, or symlinked state | Corrupted JSON, invalid UTF-8 bytes, wrong field types (such as a scalar `aliases`), missing required keys, and symlinked profile files all exit `2` with structured JSON error and zero raw traceback |
| Ambiguous multi-profile tie | Two profiles matching the same alias or workspace exit `3` (`ambiguous`) and list candidates without silently picking one |

For a Skill that uses scoped inputs or saved settings, replay these two fictional
sequences through the affected ordinary, explicit-selector and continuation
entries. Observe actual file opens, store state before and after, and task output.

- **Switch and return.** Start a maintenance checklist for a pump with a bound
  profile. Switch to a different pump with the same display label. Mention the
  first pump as a comparison, exclude its records, and give the second pump's
  facts inline. Carry a stale working directory and selector into the call.
  Verify zero first-pump body opens and a checklist grounded in the new facts.
  Resume the original checklist and confirm it reuses its permitted inputs. If
  the continuation now needs a current reading, verify a single request for
  that reading followed by the resumed checklist. Start with two legacy JSON
  records with internal-only aliases and workspace roots. Confirm zero body opens
  for unindexed lookup and one for an authorized slug. Verify approved mapping,
  alias and workspace lookup, ambiguity with zero body opens, and rollback with
  byte-identical profile bodies and unrelated mappings preserved.
- **Set, override and revoke.** Start with a legacy checklist format. Answer a
  missing field once and verify the store is unchanged. Explicitly save a
  project-scoped format, reopen it from another directory, override it for a
  single task, then revoke it. Verify restoration of the prior valid format and
  retention of an intervening edit to an unrelated setting. Check an expressly
  delegated classification against an unmatched or expired one. For Skills with
  operating routes, exercise an existing authorized provider path and a missing
  preference or changed capability with simulated owner outcomes. Confirm the
  original authorization and spend gates and the strict fallback still decide.
  Give two different workspaces their own defaults. Ask for a table in the field
  card this time and the other workspace's usual numbered training guide. Say
  “Borrow only the field card's short imperative headings for the guide.” Read
  back both results and verify zero settings writes, only the approved heading
  style in the guide's inputs and zero donor body opens in that route. Before
  revocation, record a
  submitted card's content and review state. After revocation, generate a new
  card with the restored default and verify the submitted version is identical,
  including on resume, with zero edits or resubmissions.

Reuse [stateful-script-verification.md](stateful-script-verification.md) for
mixed-version compatibility roundtrips, partial-update evidence checks, and
isolated test-harness hygiene. Stop once the affected cases and output-level
replays clear; do not build a profile database or generic framework for a Skill
that has no recurring user/project context.
