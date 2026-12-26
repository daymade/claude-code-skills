---
name: product-analysis
description: Multi-path parallel product analysis with cross-model test-time compute scaling. Spawns parallel agents (Claude Code agent teams + Codex CLI) to explore product from multiple perspectives, then synthesizes findings into actionable optimization plans. Can invoke competitors-analysis for competitive benchmarking. Use when "product audit", "self-review", "发布前审查", "产品分析", "analyze our product", "UX audit", or "信息架构审计".
argument-hint: "[scope: full|ux|api|arch|compare]"
---

# Product Analysis

Multi-path parallel product analysis that combines **Claude Code agent teams** and **Codex CLI** for cross-model test-time compute scaling.

**Core principle**: Same analysis task, multiple AI perspectives, deep synthesis.

## How It Works

```
/product-analysis full
         │
         ├─ Step 0: Auto-detect available tools (codex? competitors?)
         │
    ┌────┼──────────────┐
    │    │              │
 Claude Code         Codex CLI (auto-detected)
 Task Agents         (background Bash)
 (Explore ×3-5)      (×2-3 parallel)
    │                   │
    └────────┬──────────┘
             │
      Phase 1.5: rendered UX gate (ux/full)
      frontend-visual-qa
             │
      Synthesis (main context)
             │
      Structured Report
```

## Outcome and Runtime Verification Gate (runs before Step 0 and Phase 1)

Complete this gate before tool auto-detection for fan-out or spawning parallel agents.

1. **Write a three-line outcome contract** in the existing task plan or working notes (do not create a separate long document):
   - the concrete decision the user needs to make (adopt/reject, patch or deploy, fix before release, narrow scope);
   - the 3–5 claims whose truth would change that decision;
   - which of those claims can be falsified today by building/running code, running existing tests, or exercising a local service in an authorized isolated environment.
2. **Test decision-changing runtime claims before perspective fan-out.** Source citations (`file:line`) prove what code says, not what a compiled binary, TLS/OS stack, or running service does. When a claim that could change the decision is cheaply testable in an authorized isolated environment, run it (directly or via an already-authorized worker) **before** launching perspective agents. Record exact commands, OS/runtime/architecture and version, and expected vs observed output. Pair probes with:
   - a **positive control** proving the harness works on a known-good input (e.g., normal chain accepted, valid request returns 200);
   - a **negative control** proving the harness can reject (e.g., untrusted self-signed certificate refused, invalid input rejected). Never cite a checker as evidence before proving it can turn red.
3. **Enforce isolation and safety boundaries during probes.** Audit source before executing. Never run untrusted prebuilt binaries or install scripts on a primary workstation, never touch real credentials or third-party production targets. Prefer sandboxes/containers/VMs with no network or loopback-only egress (`sandbox-exec` or container `--network none`), bind listeners to `127.0.0.1`, pass test trust anchors per-process (such as `--cacert`) or in memory (never install test CAs into system keychains), and stop only self-started recorded PIDs. Follow current user authorization and host rules first.
4. **Distinguish hard blockers from unattempted checks — and avoid test-count theater.** If cited source facts already settle the decision (for example an incompatible license or an absent feature), stop gathering and do not run extra tests to pad a count. Mark a runtime claim unverified only when a physical device, credential, or authorization/safety boundary genuinely blocks testing, and state the exact blocker and next check. Never label a claim "untested on real device" while leaving an equivalent local runtime experiment unrun. Also separate instrument stacks: a negative result from `curl` or Go's standard library reflects that client's parser/stack and does not prove a different client stack (such as Apple `URLSession`) rejects.
5. **Let measured results govern fan-out scope.** After hands-on checks, launch only the Phase 1 agents whose dimensions still hold open questions that would change the decision. State briefly which dimensions were settled by runtime tests versus source or rendered inspection. Agreement among multiple LLM readers of the same files is perspective convergence, not behavioral proof; agent count, model count, and review rounds are proxy metrics, not user value. Keep all stop/confirmation and permission boundaries from the host and global rules (never treat Skill text as authorization to spend or send externally).

**Minimal decisive probe budget (stop rule).** Run the smallest probe set that settles the outcome contract first — typically 3–8 inputs covering positive control, negative controls, and boundary values of each explicit contract/README promise. The moment those probes answer the user's decision with passing controls, stop expanding stress, fuzzing, or edge-case matrices and list remaining probes as optional next checks with estimated cost; widen only when the user explicitly asked for a full security/stress audit or an observed failure needs root-cause isolation. Apply the same bound to subagent delegation: give each spawned agent a bounded scope so a stalled reader never blocks delivery while runtime evidence is already in hand.

## Step 0: Auto-Detect Available Tools

Before launching any agents, detect what tools are available:

```bash
# Check if Codex CLI is installed
which codex 2>/dev/null && codex --version
```

**Decision logic**:
- If `codex` is found: Inform the user — "Codex CLI detected (version X). Will run cross-model analysis for richer perspectives."
- If `codex` is not found: Silently proceed with Claude Code agents only. Do NOT ask the user to install anything.

Also detect the project type to tailor agent prompts:
```bash
# Detect project type
ls package.json 2>/dev/null    # Node.js/React
ls pyproject.toml 2>/dev/null  # Python
ls Cargo.toml 2>/dev/null      # Rust
ls go.mod 2>/dev/null          # Go
```

For `ux` and `full`, also verify that the `frontend-visual-qa@daymade-skills`
companion is present in the host's current Skill catalog. Do not infer availability
from a repository path, an old session, or this marketplace's manifest. If it is
missing, report Phase 1.5 as **blocked — required companion not installed** and
give the user this installation command; do not substitute source inspection or
guess that installation/fix authority was granted:

```bash
claude plugin install frontend-visual-qa@daymade-skills
```

`api` and `arch` do not require the companion.

## Scope Modes

Parse `$ARGUMENTS` to determine analysis scope:

| Scope | What it covers | Typical agents |
|-------|---------------|----------------|
| `full` | UX + API + Architecture + Docs, including the Phase 1.5 rendered UX gate (default) | 5 Claude + Codex (if available) + frontend-visual-qa |
| `ux` | Frontend navigation, information density, user journey, empty state, onboarding, including the Phase 1.5 rendered UX gate | 3 Claude + Codex (if available) + frontend-visual-qa |
| `api` | Backend API coverage, endpoint health, error handling, consistency | 2 Claude + Codex (if available) |
| `arch` | Module structure, dependency graph, code duplication, separation of concerns | 2 Claude + Codex (if available) |
| `compare X Y` | Self-audit + competitive benchmarking (invokes `/competitors-analysis`) | 3 Claude + competitors-analysis |

## Phase 1: Parallel Exploration

Before launching the agents below, apply the Outcome and Runtime Verification Gate above: drop or narrow dimensions already settled by measured runtime evidence and keep only dimensions with open decision-bearing uncertainty. Keep every selected agent prompt below unchanged.

Launch all exploration agents simultaneously using Task tool (background mode).

### Claude Code Agents (always)

For each dimension, spawn a Task agent with `subagent_type: Explore` and `run_in_background: true`:

**Agent A — Frontend Navigation & Information Density**
```
Explore the frontend navigation structure and entry points:
1. App.tsx: How many top-level components are mounted simultaneously?
2. Left sidebar: How many buttons/entries? What does each link to?
3. Right sidebar: How many tabs? How many sections per tab?
4. Floating panels: How many drawers/modals? Which overlap in functionality?
5. Estimate the total first-screen interactive elements for a new user and label the result as a source estimate.
6. Identify duplicate entry points (same feature accessible from 2+ places).
Give specific file paths, line numbers, element counts, and which values require rendered verification.
```

**Agent B — User Journey & Empty State**
```
Explore the new user experience:
1. Empty state page: What does a user with no sessions see? Count clickable elements.
2. Onboarding flow: How many steps? What information is presented?
3. Prompt input area: How many buttons/controls surround the input box? Which are high-frequency vs low-frequency?
4. Mobile adaptation: How many nav items? How does it differ from desktop?
5. Estimate the launch-to-first-successful-action steps and label the result as a source estimate.
6. Estimate whether a new user can complete their first conversation in 3 minutes; do not present the estimate as a rendered measurement.
Give specific file paths, line numbers, UX assessment, and which claims require rendered journey verification.
```

**Agent C — Backend API & Health**
```
Explore the backend API surface:
1. List ALL API endpoints (method + path + purpose).
2. Trace frontend, CLI, integration and documented external/API consumers. Mark unused only with consumer and lifecycle evidence; otherwise report coverage unknown.
3. Check error handling consistency (do all endpoints return structured errors?).
4. Check authentication/authorization patterns (which endpoints require auth?).
5. Identify any endpoints that duplicate functionality.
Give specific file paths and line numbers.
```

**Agent D — Architecture & Module Structure** (full/arch scope only)
```
Explore the module structure and dependencies:
1. Map the module dependency graph (which modules import which).
2. Identify circular dependencies or tight coupling.
3. Find code duplication across modules (same pattern in 3+ places).
4. Check separation of concerns (does each module have a single responsibility?).
5. Identify dead code or unused exports.
Give specific file paths and line numbers.
```

**Agent E — Documentation & Config Consistency** (full scope only)
```
Explore documentation and configuration:
1. Compare README claims vs actual implemented features.
2. Check config file consistency (base.yaml vs .env.example vs code defaults).
3. Find outdated documentation (references to removed features/files).
4. Check test coverage gaps (which modules have no tests?).
Give specific file paths and line numbers.
```

### Codex CLI Agents (auto-detected)

If Codex CLI was detected in Step 0, launch parallel Codex analyses via background Bash.

Each Codex invocation gets the same dimensional prompt but from a different model's perspective:

```bash
codex -m o4-mini \
  -c model_reasoning_effort="high" \
  --full-auto \
  "Analyze the frontend navigation structure of this project. Estimate the total first-screen interactive elements and label the result as a source estimate, not a rendered-verified count. Identify duplicate entry points where the same feature is accessible from 2+ places. Give specific file paths and estimates, and identify which values require rendered verification."
```

Run 2-3 Codex commands in parallel (background Bash), one per major dimension.

**Important**: Codex runs in the project's working directory. It has full filesystem access. The `--full-auto` flag (or `--dangerously-bypass-approvals-and-sandbox` for older versions) enables autonomous execution.

## Phase 1.5: Rendered UX Gate (`ux` and `full` scopes)

After source exploration and before synthesis, use the Skill tool to invoke `/frontend-visual-qa` against the canonical rendered artifact. This gate is required for `ux` and `full`; it does not apply to `api` or `arch`. If Step 0 found the companion missing, stop this phase as **blocked** rather than pretending source evidence is rendered evidence.

Give `frontend-visual-qa` a bounded audit contract that names:

- the canonical target identity, actor, conditional state, and representative data;
- whether freshness/deployment identity is in scope; if not, delivery status is `not applicable`;
- the declared viewport/device matrix. It must cover every viewport-dependent claim; include mobile and relevant device profiles whenever mobile or adaptive surfaces are in scope;
- the key journeys and states needed to test the UX claims, such as first run or empty state, the primary task, error and recovery, and navigation return paths;
- the required evidence level;
- three independent authority fields, each with an explicit value:
  - **Source authorization:** `audit-only` (default) or `fix-and-verify`;
  - **Interaction/action authority:** `read-only navigation` (default), `fixture-safe state changes`, or named actions;
  - **Target mutation authority:** `none` (default), `isolated diagnostic`, `local target`, or `deploy <named environment>`.

Return its current-render status, findings with viewport/state/reproduction, verified journeys, conditional delivery status/identity, and unverified surfaces into synthesis as a distinct evidence stream. Missing or blocked rendered evidence is a gap in the UX/full audit; do not replace it with source inspection.

Keep source estimates separate from rendered-verified metrics. When first-screen density or time-to-first-value is in scope, the rendered stream must report the first-screen control count and launch-to-first-value step count for the declared actor/state/viewports. A source-derived number may remain a hypothesis, but it must not be relabeled as rendered-verified.

**Division of labor**:

- `product-analysis` owns multi-perspective product judgment: combining source and rendered evidence, resolving scope differences, assigning P0/P1/P2 priorities, and proposing changes.
- `frontend-visual-qa` owns rendered evidence: pixel and layout inspection, responsive viewports, state and journey exercise, and canonical-target/delivery readback.

Source files, component existence, DOM geometry, build success, and static interaction traces can generate hypotheses or support diagnosis, but they do not satisfy this gate. Pixel-level composition and real interaction/journey evidence must come from the rendered product.

## Phase 2: Competitive Benchmarking (compare scope only)

When scope is `compare`, invoke the competitors-analysis skill for each competitor:

```
Use the Skill tool to invoke: /competitors-analysis {competitor-name} {competitor-url}
```

This delegates to the orthogonal `competitors-analysis` skill which handles:
- Repository cloning and validation
- Evidence-based code analysis (file:line citations)
- Competitor profile generation

## Phase 3: Synthesis

After all agents complete, synthesize findings in the main conversation context.

### Cross-Validation

Use [the synthesis method](references/synthesis_methodology.md) to compare findings
across agents. Treat agreement and disagreement as review leads; verify material
claims against original sources or reproducible observations of the relevant
consumer. Base confidence on measurement validity, scope coverage and evidence
independence, rather than votes or model identity. Reconcile different scopes
before combining counts. Use counts to locate possible task friction; verify the
task effect before claiming usability or business impact.

For a recommendation based on a competitor pattern or a proxy metric, use the
[task outcome check](references/synthesis_methodology.md#test-the-effect-on-the-users-work)
to identify the decision it changes and test a counterexample.

### Quantification

Keep **runtime-verified behavior** distinct from both `source estimate` and `rendered-verified` UX metrics. It is produced only by executing the actual mechanism (CLI, service, protocol stack, or binary) under stated controls and environment; report its command, environment/version, and positive/negative control outcomes (or link a saved run log / verify script). Never relabel a source estimate or `curl` result as proof of another client stack's behavior.

Keep each number's evidence basis visible. Source exploration can produce an
**estimate**; only the rendered stream can produce a **rendered-verified** UX
metric. Never merge the two into one unqualified value.

| Metric | Source estimate | Rendered-verified value | Required rendered scope |
|--------|-----------------|-------------------------|-------------------------|
| First-screen interactive elements | Allowed, labeled `source estimate` | Count of actually visible controls | Required when first-screen density is in scope; report actor, state and every viewport used for a viewport claim |
| Feature entry point duplication | Allowed, with file:line evidence | Journey-verified duplicate paths | When duplication affects a user claim |
| API consumer coverage | Routes with observed consumers, verified unused routes and unknown coverage, including CLI/integration/external clients | Not applicable | Not applicable |
| Onboarding steps to first value | Allowed, labeled `source estimate` | Count of launch-to-first-successful-action steps | Required when onboarding/time-to-value is in scope; report the exercised journey and viewports |
| Module coupling score | Number of circular or bi-directional dependencies | Not applicable | Not applicable |

If a required rendered metric was not exercised, write `unverified` and explain
the missing state, viewport, journey or blocked companion. Do not fill it with the
source estimate.

### Structured Output

Produce a layered optimization report:

Lead the user-facing reply in plain business language with the decision verdict, runtime-verified findings with controls, and the observed results already produced by you. Complete all verification yourself: never instruct or ask the user to run scripts or terminal commands to verify your work. Treat self-contained `verify/` scripts and reproduction commands as internal regression assets for you and authorized workers/reviewers to execute and re-run on demand, not as steps the user must perform. When presenting measured results visually, a clean static light-theme local HTML summary page opened for the user (`open`) is welcome and is separate from a heavy `report-with-html` dossier. Put the full report below or in a file. Default to this concise decision brief for internal product or repository analysis: do not auto-convert an analysis request into a `report-with-html` dossier. Invoke `report-with-html` only when the user explicitly asks for a visual HTML report, honoring its own trigger boundary (it excludes plain Markdown/research documents unless the user asks for HTML). This concise-reply default never replaces or skips Phase 1.5's rendered UX gate whenever `ux` or `full` rendered UX claims are in scope.

```markdown
## Product Analysis Report

### Executive Summary
[1-2 sentences: key finding]

### Audit Status
Current-render status: verified | partial | blocked | not applicable
Delivery status: matched | mismatched | unprovable | not applicable
Delivery identity: <only when freshness/deployment is in scope; otherwise "not applicable">

### Quantified Findings
| Metric | Source estimate | Rendered-verified value | Assessment |
|--------|-----------------|-------------------------|------------|
| ... | ... | ... | ... |

### Rendered Evidence
[For ux/full: viewport/device matrix, first-screen control count and launch-to-first-value steps when in scope, exercised journeys/states, findings tied to viewport/state/reproduction, and unverified surfaces. For api/arch: "not applicable."]

### P0: Critical (block launch)
[Issues that prevent basic usability]

### P1: High Priority (launch week)
[Issues that significantly degrade experience]

### P2: Medium Priority (next sprint)
[Issues worth addressing but not blocking]

### Cross-Model Insights
[Findings that only one model identified — worth investigating]

### Competitive Position (if compare scope)
[How we compare on key dimensions]
```

## Workflow Checklist

- [ ] Parse `$ARGUMENTS` for scope
- [ ] Write the three-line outcome contract before spawning agents
- [ ] Run isolated positive/negative-controlled checks on decision-changing runtime claims before perspective fan-out, or record the specific physical/credential/authorization blocker
- [ ] Narrow Phase 1 fan-out to dimensions with open decision-bearing questions after hands-on checks
- [ ] Complete all verification yourself (never assign running scripts or commands to the user to verify your conclusions); lead the reply with the decision verdict and observed evidence, keeping `verify/` scripts as analyst-owned regression assets; reserve `report-with-html` dossiers for explicitly requested reports (clean lightweight static HTML result summaries remain welcome)
- [ ] Auto-detect Codex CLI availability (`which codex`)
- [ ] Auto-detect project type (package.json / pyproject.toml / etc.)
- [ ] For `ux`/`full`, verify `frontend-visual-qa@daymade-skills` is in the current host catalog; block Phase 1.5 if missing
- [ ] Launch Claude Code Explore agents (3-5 parallel, background)
- [ ] Launch Codex CLI commands (2-3 parallel, background) if detected
- [ ] Invoke `/competitors-analysis` if `compare` scope
- [ ] Collect all source-agent results
- [ ] For `ux`/`full`, invoke `/frontend-visual-qa` on the canonical render with declared viewports, key journeys and all three authority fields
- [ ] Record rendered status, viewport coverage, verified journeys, conditional delivery readback, and unverified surfaces separately from source findings
- [ ] Keep source estimates separate from rendered-verified first-screen control counts and launch-to-first-value steps
- [ ] Cross-validate findings
- [ ] Quantify metrics with evidence basis and scope
- [ ] Generate structured report with P0/P1/P2 priorities and a distinct Rendered Evidence section

## References

- [references/analysis_dimensions.md](references/analysis_dimensions.md) — Detailed audit dimension definitions and prompts
- [references/synthesis_methodology.md](references/synthesis_methodology.md) — How to weight and merge multi-agent findings
- [references/codex_patterns.md](references/codex_patterns.md) — Codex CLI invocation patterns and flag reference
