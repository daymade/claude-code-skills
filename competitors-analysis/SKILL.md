---
name: competitors-analysis
description: >-
  Clones and audits competitor repositories into evidence-based intelligence with file:line
  citations. Use to track competitors, add a competitor repo, review competitor code, compare
  capabilities, build a competitor landscape, or check for code updates: 竞品分析 / 竞品 / competitor scan
  / analyze competitor / compare with X / latest competitor code. Not for market research without
  code (use deep-research).
context: fork
agent: general-purpose
argument-hint: "[competitor-url-or-search-query] [optional-product-name]"
---

# Competitors Analysis

Build competitor intelligence that can be shared, re-run, and audited later. This
skill has two layers:

1. **Repository evidence**: clone or update the competitor code under the durable
   competitors workspace, then cite facts from actual files and commits.
2. **Landscape synthesis**: explain which product choices the evidence changes,
   including trade-offs and what would overturn the judgment. Keep positioning,
   pricing, strengths and gaps as supporting evidence.

This skill intentionally subsumes lightweight "competitor scan" workflows. A scan
is useful for the landscape table, but it is not enough for technical conclusions.

## Resolve the analysis target (read this first)

The executing agent resolves two separate inputs: the **code source to analyze**
and the **our-product context used for comparison**. A repository URL identifies
the first; a separately typed product name is not required to profile it.

1. Honor the current request's explicit product/market and exclusions first.
   If the caller requests a standalone profile, do not add an our-product comparison.
2. Otherwise, read the current project's `AGENTS.md` / `CLAUDE.md` and follow its
   product-contract or research entry to confirm the product and analysis scope.
   The caller's current project is valid context for this invocation. A directory
   basename alone is not enough; record the authoritative file used to identify it.
   A delegated caller should pass the project path and relevant entry when available.
3. A supplied repository URL without a confirmed our-product context selects a
   standalone **Profile**. Continue repository analysis; omit comparison and
   opportunities specific to our product. A missing customer segment does not
   block code facts or sourced positioning from the repository's own docs.
4. For **Discover** or **Landscape**, use the explicit request or confirmed
   current project to establish the scope. If comparison context remains unknown,
   complete any supplied repository profiles and report the exact missing context
   to the caller. An interactive host may ask only for the unresolved comparison
   input; a noninteractive fork reports it without blocking independent profiles.

**Stop only when neither an analysis target nor an actionable current-project
scope is available.** Report that missing input to the caller. Do not invent a
task, browse `$COMPETITORS_BASE` to choose an unrelated product, or start discovery
from a self-generated market. A fork receiving neither a task request nor
caller-bound project scope must stop; its inability to ask is not a reason to
reject a supplied repository URL.

## Entry Router

Resolve scope above before selecting a mode. A bare repository URL selects
Profile, using the confirmed current project for comparison when available.
Known competitors are optional for a scoped Discover request.

Use the user's wording and historical qualifiers to choose the path. A request
to recap earlier work selects the inventory route before keyword-based discovery:

| User intent | Mode | What to do |
|---|---|---|
| "recap competitors already studied", "回顾已分析的竞品", historical cumulative list | Landscape inventory | Follow [historical inventory](references/landscape_synthesis.md#inventory-prior-analysis-when-requested); reconcile existing records without requiring new profiles or synthesis |
| "find competitors", "竞品有哪些", broad market query for new discovery | Discover | Search GitHub and web sources, shortlist candidates, clone only relevant repositories |
| "add competitor <url>" | Ingest | Clone the repository, record remote + commit, then produce a first profile |
| A repository URL or supplied code package, "analyze competitor", "review this repo" | Profile | Bind the source, read code, write a cited technical profile; compare with the confirmed current product when applicable |
| "compare", "landscape", "opportunities" | Landscape | Ensure each competitor has a profile, then synthesize gaps and opportunities |
| "latest code", "有没有更新" | Update | Pull/fetch existing competitors and report changed commits before analysis |

Before saving source profiles, resolve the user's selected destination. When the
request explicitly selects a team collection, read
[collection destination routing](references/collection_destination.md) and use
its existing producer/review entry. Keep project-specific adoption judgments in
the existing project research entry. Without that selection, retain the current
project-backed learning and durable source layout below.

## Durable Source Layout

Use a durable workspace, not `/tmp`. The default base is:

```bash
COMPETITORS_BASE="${COMPETITORS_BASE:-$HOME/workspace/competitors}"
```

Directory convention:

```text
$COMPETITORS_BASE/
└── {product-slug}/
    ├── {owner-repo}/
    └── ...
```

Use `owner-repo` for GitHub repositories so forks and similarly named projects do
not collide. Derive `product-slug` from the explicitly named or authoritatively
confirmed current product. If neither applies, use `standalone` for a supplied
repository URL; this is a storage namespace, not an invented market.
Reuse the matching product directory and clone after checking its remote.
Do not browse other product directories to manufacture the analysis scope.

## Preflight

Bind the requested edition to the supplied source before comparing capabilities.
For Git, record the remote and immutable analyzed commit. For an archive or app
bundle, record its origin (or `unknown`), exact package/member path, content digest,
and evidenced edition/version (or `unknown`). Keep separately distributed editions
separate; mark each requested edition as found or unresolved. A digest identifies
bytes, not the requested edition, latest release, or completeness of the collection.
Reuse the bound local package; do not clone a substitute repository or copy an
archive merely to satisfy the Git storage convention. Consult prior analysis only
when the request calls for history or reuse.

Apply the following commands to Git sources only.
Before a fetch, clone or other repository write, resolve the caller's configured
`COMPETITORS_BASE` and its actual filesystem target. Honor an explicit external
volume; an unavailable target is a storage gap, not permission to create a second
internal copy.

When the user or current evidence identifies an active copy/migration, coordinate
with its existing owner before writing either tree. Continue analysis from verified
objects with `git --no-optional-locks --no-lazy-fetch ... show` / `cat-file`; retain missing-object
and freshness gaps while other profiles proceed. Resume updates after the owner's
handoff, without taking over copying, deletion or path switching.

An interrupted fetch can change `FETCH_HEAD`, refs or object packs despite a
failure exit. If it overlaps a migration, inspect the affected paths and give the
owner the exact delta for synchronization and readback. Do not infer zero writes
from the exit status or independently delete partial objects.

For first ingestion or an explicit freshness/update request, establish these
facts from commands, not memory:

```bash
repo="$COMPETITORS_BASE/{product-slug}/{owner-repo}"
test -d "$repo/.git"
git -C "$repo" remote -v
git -C "$repo" fetch --all --prune
git -C "$repo" log -1 --format='%H%x09%cI%x09%s'
```

For synthesis or continuation, reuse verified profiles and their pinned commits.
Confirm the matching remote and required objects locally; do not fetch or repeat
unchanged checks merely because the context was compressed. Refresh only for
requested freshness, changed inputs, missing evidence, or an unresolved concern.
Record the analyzed commit rather than describing it as current upstream.

If the repository is missing, clone it first. Prefer SSH for GitHub when possible:

```bash
mkdir -p "$COMPETITORS_BASE/{product-slug}"
git clone --depth 1 <git-ssh-url> "$COMPETITORS_BASE/{product-slug}/{owner-repo}"
```

If SSH fails for a public repository, report the failure and retry with the
repository's HTTPS URL only when that keeps the work moving.

## Discovery Workflow

For Discover or an open-ended Landscape, start from the workflow and business
problem being replaced. Treat caller-named products as seeds; examine relevant
alternatives with different ways of organizing the same work. For agent
coordination, these might include persistent personal/team assistants, task
platforms, native parent/subagent teams or messaging/task primitives. Select only
categories that could change the user's choice; do not turn them into a mandatory
market-wide checklist. Preserve the explicit scope of a standalone Profile or
closed comparison.

Use `gh search repos` for GitHub repository discovery. Search multiple query
phrases; do not trust one keyword.

```bash
gh search repos "product keywords" \
  --limit 30 \
  --archived=false \
  --json fullName,url,description,stargazersCount,forksCount,openIssuesCount,language,pushedAt,updatedAt,defaultBranch
```

For each candidate, record:

| Field | Source |
|---|---|
| Repository name and URL | `gh search repos` / `gh repo view` |
| Description | GitHub API or README line citation after clone |
| Activity | `pushedAt`, latest commit, release notes if present |
| Stars/forks/issues | GitHub API with retrieval date |
| Why it is relevant | user's product scope + repository evidence |

Clone only candidates that are relevant to the user's product or analysis goal.
For broad markets, first present a shortlist with evidence and then analyze the
strongest set.

## Repository Fact Gathering

Before making mechanism-level claims or our-product gap judgments, read
[`references/mechanism_evidence.md`](references/mechanism_evidence.md). Follow its
entry-path, lifecycle and evidence-depth checks while reading the bound source;
apply its execution boundary before running competitor code. A standalone Profile
continues without an our-product baseline.

Read files in this order and capture exact sources:

1. Project metadata: `package.json`, `pyproject.toml`, `Cargo.toml`, `go.mod`, or
   equivalent.
2. README and docs: positioning, screenshots, installation, pricing links.
3. Entry points: `main`, `bin`, `scripts`, `src/`, `app/`, `packages/`.
4. Core implementation: renderer, parser, storage, export, sync, auth, API, or
   domain-specific modules.
5. Tests and fixtures: they often reveal supported data structures and edge cases.
6. Releases/changelog: current direction and recent changes.

Use `nl -ba <file>` or an editor with line numbers before citing. Every technical
claim about implementation needs `file:line` evidence.

### Exercise decision-changing runtime claims before finalizing conclusions

`file:line` proves what the code says; it does not prove what the compiled binary, TLS/OS stack, or running service does. Keep the four observation depths from [mechanism_evidence](references/mechanism_evidence.md) separate in `Analysis Boundary` and `Core Implementation Findings`, and apply these rules:

- **Exercise testable, decision-changing runtime claims.** When a claim central to the product's promise or to the user's decision ("bypasses certificate validation on client X", "rejects unauthenticated requests by default", "never overwrites existing files") is both decision-changing and cheaply testable in an authorized isolated environment today, run the original code (bound to the exact commit) or a minimal isolated probe before delivering conclusions. Record exact commands, OS/runtime/architecture and commit, expected vs observed output, a **positive control** (known-good input succeeds) and a **negative control** (forbidden or untrusted input is rejected). Apply [original-app-demo](references/original-app-demo.md) for full application journeys and `daymade-evidence-discipline` for instrument calibration.
- **Ship a rerunnable proof, not just a narrative of having tested.** Bundle executed commands and probe/fixture code into a self-contained `verify/` script or exact reproducible steps that use fresh temp directories, clean up only self-started PIDs, and exit nonzero on unexpected results. Run it yourself from a clean directory at least once, and run a negative calibration (e.g., an intentionally wrong `--expect-*` flag) once to prove the verifier turns red. These scripts and commands are internal regression assets for you, reviewers, or authorized workers to execute — never tell the user to run them in order to accept or verify your findings. Do not add this overhead when no runtime claim was load-bearing.
- **Keep test volume proportional; never confuse `待验证` with unattempted.** Do not run tests to inflate a count: if cited source facts already decide a defer/reject judgment (such as a missing license), stop per [mechanism_evidence](references/mechanism_evidence.md). Reserve `待验证` for claims blocked by physical hardware, missing credentials, or explicit authorization/safety boundaries, name that specific blocker and the exact condition needed to test, and never park a locally runnable claim under `待验证` just because running it was inconvenient.
- **Name the client TLS/runtime stack.** A negative result from one client (`curl`, Go `crypto/tls`) can come from that client's parser rather than the target mechanism. Bind each runtime verdict to the tested stack and environment; never generalize `curl -k` behavior to Apple `URLSession` or vice versa, and never pass `curl -k` off as proof of a client bypass (label `-k` explicitly when used to isolate proxy forwarding).
- **Enforce sandbox hygiene.** Audit source before executing. Never run untrusted prebuilt binaries or install scripts on a primary workstation, never touch real credentials (including credentials visible in screenshots or posts) or third-party production targets, and never write test CAs into system keychains (use per-process `--cacert` or in-memory trust anchors). Prefer sandboxes/containers with no network or loopback-only egress, bind listeners to loopback and verify the bind address behaviorally (timeout is not proof of refusal — distinguish `ECONNREFUSED` from timeout under load), and check after cleanup that no self-started process or temp directory remains.

- **Minimal decisive probe budget (stop rule).** Run the smallest probe set that answers the user's decision first — typically 3–8 inputs covering positive control, negative controls, and boundary values of each explicit README/contract promise. Once those probes settle the decision with passing controls, stop expanding stress, fuzzing, or edge-case matrices and list remaining probes as optional next checks with estimated cost; widen only when the user explicitly asked for a full security/stress audit or an observed failure needs root-cause isolation. Keep the `verify/` script focused on that decisive matrix so rerunning it stays fast.

## Landscape Workflow

Before synthesizing existing profiles, read
[`references/landscape_synthesis.md`](references/landscape_synthesis.md). Follow
its evidence → causal explanation → product choice → counterexample/falsifier
chain and its project-document continuation contract. A capability matrix or a
list of features to borrow does not satisfy Landscape. A supported conclusion
that no change is warranted is valid; do not manufacture a new direction.
Before closing a project-backed comparison, follow its material-opportunity
disposition contract. When checking an existing JSON decision projection, load
[`references/opportunity_disposition.md`](references/opportunity_disposition.md)
and use `scripts/reconcile_opportunities.py`; its structural result does not
establish semantic coverage. Standalone source profiles need no adoption table.

## Report Structure

For a single competitor, use `references/profile_template.md`. Record the current
project's authoritative scope source when used. Without our-product context,
omit its comparison section and keep opportunity judgments repository-specific.

For a landscape summary, use this structure. For Update, apply the
[change-classification procedure](references/analysis_checklist.md#a-newly-discovered-path-is-not-necessarily-a-new-feature)
when filling the change table.

```markdown
# {Product} Competitor Landscape

## Decisions Changed By The Evidence
For each material judgment: cited observations, causal explanation (inference),
concrete choice and its cost, alternative explanation/counterexample, and the
observation that would overturn it. State scope and unresolved assumptions.

## Current Understanding And Next Check
Link the existing project research entry; retain accepted/rejected judgments,
their evidence versions and failure conditions, and the next decision-bearing check.

## Source Register
| Competitor / edition | Carrier | Local source / member | Git remote + commit or package origin + digest | Retrieved / freshness |
|---|---|---|---|---|

## Changes Since The Prior Analysis (for Update)
| Competitor / edition | Change type | Earlier and current evidence | Consequence for the judgment |
|---|---|---|---|

## Positioning
| Competitor | User segment | Primary promise | Source |
|---|---|---|---|

## Product And Technical Comparison
| Dimension | Competitor A | Source | Competitor B | Source | Our product | Source |
|---|---|---|---|---|---|---|

## Strengths
| Competitor | Strength | Evidence | Why it matters |
|---|---|---|---|

## Weaknesses And Gaps
| Competitor | Gap | Evidence | Opportunity |
|---|---|---|---|

## Opportunities
| Opportunity | Evidence base | Product implication | Confidence |
|---|---|---|---|

## Risks And Assumptions
| Item | What is known | What still needs verification | Next check |
|---|---|---|---|
```

## Evidence Rules

### Required

| Claim type | Required evidence |
|---|---|
| Dependency/framework/version | Config file line citation |
| Feature support | README/docs line citation plus code citation when technical |
| Exercised runtime behavior ("works", "bypasses", "rejects", "never overwrites") | `file:line` citation plus, whenever decision-changing and testable today in an authorized isolated environment, tested command(s) + OS/runtime/commit + observed output + positive and negative control results linked to a run log or self-contained `verify/` script |
| Parser/export/storage behavior | Code line citation |
| Pricing/cloud-hosted claim | Official page citation with retrieval date |
| Popularity/activity | GitHub API/page citation with retrieval date |
| Opportunity judgment | Cited observations, explicit confidence, labeled inference and scope, choice/trade-off, counterexample or alternative explanation, and falsifying check |

### Forbidden

Do not present unsupported technical claims as repository facts. Strategic
inference is allowed when labeled and supported by the Landscape chain; words
such as “可能 / likely” do not by themselves make a claim valid or invalid.
Check what the sentence claims and its evidence, rather than banning a word:

| Pattern | Why |
|---|---|
| Inferred implementation presented as observed code behavior | Judgment cannot fill a missing code fact |
| "未公开", "未披露" | Pretends to know disclosure status |
| "architecture, inferred from UI" | Technical architecture must come from code |
| Unsourced numbers | Cannot be audited later |

When an implementation or market fact is unavailable, write `待验证` and state
the exact next check that would verify it. Do not promote an unresolved assumption
into a requirement, claimed competitive advantage, or implementation authorization.

## Output Quality Bar

Before finishing, run the checks in `references/analysis_checklist.md`:
- The user-facing reply opens with a **60-second decision summary**: verdict (adopt / do not deploy as-is / use for defense only / patch-and-retest), what is runtime-verified versus source-only, top risks (license, supply-chain, scope), and the observed results of checks you have already executed. Never hand the user commands to run as a verification step. Save the full profile using `profile_template.md` in the durable project research entry; do not make the reader cross the full template to find the verdict.
- Every `待验证` item names a concrete physical, credential, or authorization/safety blocker and the exact next check; none are claims that were runnable locally today.
- Do not escalate a repository Profile into a `report-with-html` dossier or multi-round blind-review loop unless the user explicitly asks for a visual HTML report. `report-with-html` excludes plain Markdown/research reports by its own trigger boundary. Read "end-to-end deliverable" and "don't make me do manual work" as: download, bind exact source, patch and test in isolation **yourself**, deliver working patched artifacts and demonstrated results (observed run outputs, screenshots/recordings, or a clean static light-theme HTML summary opened for the user via `open`) plus a concise judgment-first reply — never a script the user must run to verify you, and never an automatic trigger for heavy HTML gates.

- Git clones exist under `$COMPETITORS_BASE/{product-slug}/`; supplied packages retain their bound location.
- Source register identifies the carrier and requested edition; Git remote/commit or package/member/digest is recorded, with freshness and unresolved editions explicit.
- Each technical claim has a file:line citation.
- Market facts have a source and retrieval date.
- Landscape judgments explain a concrete choice, its trade-off and falsifier; facts and inference remain separate.
- For project-backed analysis, new understanding is saved in the existing project research entry before a stage ends or context handoff; unchanged evidence is reused on continuation.
- For an explicitly selected team collection, follow [collection destination routing](references/collection_destination.md): verify the producer/review result or report the exact unresolved handoff; retain project judgments and stable source links.
- The final answer names gaps, opportunities, and risks without pretending they
  are code facts.

## Script

Use `scripts/update-competitors.sh` as the starting point for durable competitor
repository management:

```bash
COMPETITORS_BASE="$HOME/workspace/competitors" \
PRODUCT_NAME="{product-slug}" \
./scripts/update-competitors.sh status

./scripts/update-competitors.sh discover "claude code viewer"
./scripts/update-competitors.sh clone-url https://github.com/org/repo
./scripts/update-competitors.sh pull
```

The script is a template. For a long-running product, copy it into that product's
own repo or operations directory and fill the persistent competitor list.

## Relationship To Product Analysis

`product-analysis` may invoke this skill for compare mode. Keep this skill focused
on competitor discovery, repository evidence, and competitive synthesis. Do not
turn it into a general product audit orchestrator.
