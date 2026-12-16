---
name: evidence-first-skill-design
description: >-
  Six-gate, domain-agnostic workflow for designing and shipping high-signal,
  anti-proxy-metric, zero-bloat Skills across any domain (engineering, ops,
  finance, legal, growth, media, research). Read before drafting a new domain
  Skill or substantially redesigning an existing one, and run its 30-second
  Pre-Ship Anti-Trap Checklist before merging.
---

# Evidence-First Skill Design (6 Anti-Trap Gates)

> Build Skills from empirical outcome ground truth and fail-closed deterministic gates, never from stale summaries, proxy-metric theater, or prose walls.

Apply this loop whenever authoring a **new domain/workflow Skill** or executing a **broad redesign** (Tier 3). Skip for routine typo/factual doc edits (Tier 1) or narrow single-rule repairs. Each gate links to its owning deep-dive reference instead of repeating procedures.

## Gate 1 — Prior-Art & Composition Verdict First

Before creating any file or drafting prose, search three layers in order:

1. **Internal & installed Skills** by capability vocabulary across all roots and local repos (not by guessed names).
2. **Curated knowledge & internal SOPs** (project docs, runbooks, vetted bookmarks/notes).
3. **External SOTA & established domain methods** (canonical literature, mature CLIs/MCPs, reference implementations).

Record an explicit one-line **Composition Verdict** before drafting:

| Verdict | When to choose | Hard boundary |
|---|---|---|
| **Adopt** | An existing owner already solves the job | Reuse unmodified; add no wrapper |
| **Thin Orchestrator** | Specialized Skills/tools already own the sub-tasks | Compose via explicit handoffs; never re-implement their internals |
| **Targeted Upgrade** | One existing owner lacks a bounded rule or check | Patch that owner without widening its trigger surface |
| **Create New** | Distinct lifecycle, trigger family, or domain workflow with no clean owner | Justify why none of the above fit |

**Anti-trap:** Never bloat an already-heavy Skill with an unrelated workflow, and never rebuild an existing owner's engine inside a new bundle. See [extend-vs-create and prior art](authoring-and-reuse.md#the-extend-vs-create-check--runs-before-any-specialized-branch).

## Gate 2 — Empirical Ground-Truth & Failure Archaeology Before Prose

Never write a Skill from stale summaries, gut feel, or self-reported rubrics. Before drafting rules:

1. **Recompute raw outcome data** directly from primary records (logs, ledgers, telemetry, closed deals, production incidents, verified ground-truth tables).
2. **Audit primary failure & correction logs** (rejected outputs, review diffs, escalations, post-mortems) to find what actually breaks in practice.
3. **Separate the Real Outcome North Star from Proxy-Metric Theater:**
   - **Real Outcome North Star:** What the end consumer or business actually wins on (e.g., defect-free deploys, resolved tickets, qualified conversions, compliant filings, reproducible findings).
   - **Proxy-Metric Theater:** Local scores that look rigorous while failing the outcome (0-warning lint passes, checklist completeness, high self-score rubrics, word-count compliance, polished structure without real-world lift).
4. **Lock Invariant Core vs. Surface Variables** using counterfactual reasoning (*"if we remove or swap X, does the real outcome collapse?"*):
   - **Invariant Core:** Causal constraints that must hold across every valid output.
   - **Surface Variables:** Safe levers for adaptation, A/B experimentation, or scaling without disturbing the invariant core.

**Anti-trap:** Encoding proxy metrics as mandatory rules while leaving the causal core unstated produces neat, compliant outputs that fail real consumers.

## Gate 3 — Pre-Code Cross-Rule Conflict Resolution

Before writing `SKILL.md` or gate scripts, cross-check every pair of candidate rules against every declared execution mode to catch contradictions on paper.

Common cross-domain conflict shapes:
- Strict novelty/diff/diversity thresholds colliding with faithful baseline reproduction or compliance-template modes.
- Hard brevity or latency caps colliding with mandatory full-evidence audit modes.
- Blanket read-only safety bans colliding with explicit authorized remediation modes.

**Resolution rule:** Resolve conflicts via **explicit mode routing** — named modes, per-mode threshold tables, mode-scoped declarative rule keys, and an explicit `--mode` CLI flag on validators. Never ship a blanket global rule patched with a contradictory prose footnote.

**Anti-trap:** Unresolved rule collisions force operators to pass `--force` or skip the gate on legitimate runs, disabling protection everywhere.

## Gate 4 — Thin Prose + Deterministic Gate Scripts

Keep a new domain `SKILL.md` lean (**~80–150 lines**): entry routing, invariant core, mode table, stop conditions, and action-time pointers to `references/` and `scripts/`.

Apply the **Prose-vs-Code Split**:
- **Prose & `references/`:** Domain mental models, counterfactual tradeoffs, judgment calls, and escalation criteria.
- **Deterministic stdlib `scripts/`:** Recurring mechanical checks — schema validation, diff/similarity bounds, banned-claim or forbidden-pattern scans, required-field/clause counts, and mode-scope enforcement — emitting structured diagnostics and fail-closed non-zero exit codes.

**Anti-trap:** Stacking louder prose warnings (*"CRITICAL: NEVER forget X"*) for rules that models repeatedly drop under completion pressure instead of converting them into deterministic code gates.

## Gate 5 — Independent Bidirectional Adversarial Probe

For every new gate/validator script or Tier-3 new Skill, run an independent adversarial review (fresh context outside the author's assumptions) exercising **both** directions:

1. **False-Positive Arm (Realistic Healthy Domain Inputs):** Feed authentic messy domain inputs — ordinary dates or ratios (e.g., `12/20` tripping a naive `N/20` score regex), legitimate technical jargon, quoted counter-examples, and valid boundary values. False alarms outrank false negatives because they train operators to bypass the gate.
2. **False-Negative Arm (Sneaky Bypasses):** Feed adversarial evasions that appear compliant while breaking the invariant — empty/whitespace fields passing truthy checks, whitespace/punctuation padding defeating naive diff checks, missing required blocks skipped by optional loops, or single-clause compliance on a multi-clause rule.

Fix every confirmed finding and freeze both arms as permanent regression unit tests in `tests/`. See [check calibration](change-verification.md#calibrate-checks-before-writing-or-trusting-them) and [guard and validator review axes](independent-review-protocol.md#guard-and-validator-changes).

## Gate 6 — Mandatory Real-Task Dogfooding Before Shipping

Synthetic toy fixtures prove syntax, never domain fitness. Before merging or declaring a new or rewritten Skill done:

1. **Execute end-to-end on ≥1 real target task** using authentic inputs (not author-crafted toy samples).
2. **Run every bundled script and gate on the real produced artifact**, confirming exit `0` and non-zero examined-item counts.
3. **Judge the real consumer-facing output directly against Gate 2's Real Outcome North Star**, not merely against the Skill's own checklist.
4. **Fold every real-run friction, missing CLI flag, false alarm, or output defect** back into the Skill and its regression tests before closeout.

**Anti-trap:** 100% green synthetic tests routinely hide missing real-world fields, regex false positives on real prose, and proxy-metric artifacts that fail real consumers.

## Pre-Ship Anti-Trap Checklist (30-Second DO-CONFIRM)

Stop before merging a new or redesigned Skill and verify all six falsifiable items:

| # | Gate | Falsifiable Yes/No Check | Required Proof |
|---|---|---|---|
| 1 | Composition Verdict | Did we sweep internal skills, curated SOPs, and external SOTA, and record an `Adopt / Thin Orchestrator / Targeted Upgrade / Create New` verdict? | One-line verdict naming searched owners and why no existing owner was bloated or duplicated |
| 2 | Ground Truth | Are the Real Outcome North Star, rejected Proxy Metrics, and Invariant Core derived from recomputed primary data and failure logs (not summaries/gut feel)? | Cited primary dataset/failure log + explicit Invariant Core vs. Surface Variables table |
| 3 | Rule Conflicts | Were all candidate rule pairs checked across every declared mode, with conflicts resolved by explicit mode routing rather than blanket rules? | Mode table / per-mode validator scope showing zero unresolved contradictions |
| 4 | Prose vs. Code | Is `SKILL.md` lean (~80–150 lines for new domain Skills) with recurring mechanical checks enforced by deterministic stdlib gate scripts? | `wc -l SKILL.md` + runnable gate script(s) exiting non-zero on violations |
| 5 | Adversarial Probe | Did an independent pass test every new gate/validator against **both** realistic healthy inputs (FP) and sneaky bypasses (FN), with every finding locked in tests? | Passing bidirectional regression test suite covering both healthy controls and attack bypasses |
| 6 | Real Dogfooding | Did the Skill run end-to-end on ≥1 real task, with all gates exiting `0` on the real artifact and output judged against the North Star? | Real-task artifact path, gate exit `0` + examined count, and North Star inspection verdict |

## Related References

- [Authoring and reuse](authoring-and-reuse.md): extend-vs-create sweep, prior-art channels, progressive disclosure.
- [Change verification](change-verification.md): verification depth tiers, check calibration, vacuity/mutation testing.
- [Independent review protocol](independent-review-protocol.md): fresh-context adversarial review and guard axes.
- [Context inversion and persistent local state](context-inversion-and-state.md): keeping domain methodology self-contained and portable across workspaces.
- [Skill development methodology](skill-development-methodology.md): full phase narrative and historical failure casebook.
