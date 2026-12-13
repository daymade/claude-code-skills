# CLAUDE.md

## Repository Overview

This repository is a Claude Code skills marketplace.

**Essential Skill**: `skill-creator` is the most important skill in this marketplace - it's a meta-skill that enables users to create their own skills. Always recommend it first for users interested in extending Claude Code.

## Skills Architecture

### Progressive Disclosure Pattern

Skills use progressive loading:
1. **Metadata** (name + description in YAML frontmatter) - Advertised according to the host's discovery policy and catalog budget; verify the fresh host rather than assuming every description is present
2. **SKILL.md body** - Loaded when skill triggers
3. **Bundled resources** - Loaded as needed by Claude

## Development Commands

### Installation Scripts

**In Claude Code (in-app):**
```text
/plugin marketplace add daymade/claude-code-skills
```

Then:
1. Select **Browse and install plugins**
2. Select **daymade/claude-code-skills**
3. Select **daymade-skill**
4. Select **Install now**

**From your terminal (CLI):**
```bash
# Generate installation commands (macOS/Linux)
bash -o pipefail -c 'curl -fsSL https://raw.githubusercontent.com/daymade/claude-code-skills/main/scripts/install.sh | bash'

# Generate installation commands (Windows PowerShell)
iwr -useb https://raw.githubusercontent.com/daymade/claude-code-skills/main/scripts/install.ps1 | iex

# Manual installation
claude plugin marketplace add https://github.com/daymade/claude-code-skills
# Marketplace name: daymade-skills (from marketplace.json)
claude plugin install daymade-skill@daymade-skills
```

[Run the generated commands in your terminal](README.md#generate-installation-commands) after using either helper script.

### Skill Validation and Packaging

For applications already served by daudio, use the
[shared-service access route](daymade-audio/audio-router/references/shared-service-access.md).

For StepFun speech controls, literal-text/directive ambiguity, cloning or streaming changes, read
[`stepfun-tts`'s native API reference](daymade-audio/stepfun-tts/references/api_reference.md).
Verify both the standalone CLI and the actual flat `llmreg.wrapper_for` loader;
ordinary package imports alone do not establish consumer compatibility.

Use [skill-creator](daymade-skill/skill-creator/SKILL.md) before creating or
changing a skill. Before selecting evidence or reporting completion, follow its
[required-acceptance owner](daymade-skill/skill-creator/references/change-verification.md#fix-required-acceptance-before-selecting-evidence).
For executable handoffs, including instruction-only cross-owner workflows, bind its
[intended-consumer boundary](daymade-skill/skill-creator/references/change-verification.md#bind-the-intended-consumer-before-verification)
and follow its [first-use route](daymade-skill/skill-creator/references/first-use-and-resume.md).
Use its selected workflow for regression review, validation, initialization, and packaging.
For a self-contained executable delivery, follow its
[shipping-set acceptance](daymade-skill/skill-creator/references/publishing-and-packaging.md#self-contained-executable-acceptance).
For capability extraction or reuse across business callers, follow its
[ownership decision](daymade-skill/skill-creator/references/authoring-and-reuse.md#the-extend-vs-create-check--runs-before-any-specialized-branch).

Operational or code-bearing Skill edits complete directly affected document alignment
before the first candidate freeze; follow skill-creator's Edit workflow.
For reusable Skill discovery within a project, follow
[local repository search](daymade-skill/skills-search/references/local-repository-search.md).
When splitting or renumbering an instruction owner, use the
[reference-and-self-application check](daymade-skill/skill-creator/references/existing-skill-migration.md#reference-and-self-application-check).
For meeting transcripts, participant-note reconciliation or minute-draft merges,
enter [meeting-minutes-taker](daymade-audio/meeting-minutes-taker/SKILL.md#quick-start).
When data-visualization delivery-gate text changes, use the
[repository generator](scripts/sync_delivery_gates.py) and
[CI validation step](.github/workflows/ci.yml) to refresh its shipped resource;
do not edit the generated resource independently.
For project instruction-entry maintenance, enter
[claude-md-progressive-disclosurer](daymade-claude-code/claude-md-progressive-disclosurer/SKILL.md).
Its verification reference owns dual-entry reconciliation and native-host readback;
keep the detailed procedure there.
For a valid check that emits warnings, follow its
[warning interpretation](daymade-skill/skill-creator/references/knowledge-skill-grounding.md#interpret-validation-warnings).
For original audio/video or original-speed upload requests, start with
[media routing](daymade-audio/asr-transcribe-to-text/SKILL.md#route-before-asr-the-transcript-is-the-result-not-the-run).
For ASR input preparation, local/remote ASR selection, speed comparison and
speech-content acceptance, enter
[asr-transcribe-to-text](daymade-audio/asr-transcribe-to-text/SKILL.md) and its
[execution SOP](daymade-audio/asr-transcribe-to-text/references/execution_location_and_comparison.md).
For Scrapling browser-cache diagnosis, follow
[the troubleshooting owner](scrapling-skill/references/troubleshooting.md#2-browser-backed-fetchers-not-ready).
For competitor source-carrier/edition binding, claims, citations and existing-product learning, enter
[competitors-analysis](competitors-analysis/SKILL.md) and its
[citation readback checklist](competitors-analysis/references/analysis_checklist.md#citation-readback-and-counterevidence).
For changes since a prior analysis, load its
[Update classification](competitors-analysis/references/analysis_checklist.md#a-newly-discovered-path-is-not-necessarily-a-new-feature).
For user-selected competitor-analysis collection destinations, load the
[collection destination route](competitors-analysis/references/collection_destination.md).
For running an original application demo, follow that Skill's
[original-app demo recipe](competitors-analysis/references/original-app-demo.md).
For QA plans and acceptance of changed persistence, CLI or runtime boundaries, enter
[qa-expert](qa-expert/SKILL.md) and select the affected contract from its current
test-case routes; keep the recipe inventory in that owner.

For choosing or reviewing a library, framework, storage, data format, model,
build-vs-buy or architecture — including 用哪个 / 选什么框架 / 要不要自建 / A 还是 B /
这个方案行不行 — enter [tech-selection](daymade-claude-code/tech-selection/SKILL.md).
Follow its full or lightweight route and linked execution owners.
For observability collector choices, use its [measurement and business-decision guidance](daymade-claude-code/tech-selection/SKILL.md#step-2--probe-for-evidence).
Before delegation, follow its [public orchestration route](daymade-claude-code/tech-selection/references/delegation-contract.md#agent-orchestration)
within the current user/host contract.

For research asset discovery, follow [deep-research's catalog contract](deep-research/references/research-asset-contract.md#start-before-external-retrieval);
keep discovery observations separate from final result checks.
For source captures, dates and claim records, use its [capture procedure](deep-research/references/research-asset-contract.md#capture-sources-and-claims-during-the-run);
lane question IDs follow the [provider-run contract](deep-research/references/provider-run-contract.md#task-file-studyjson).

For research-driven evolution of a specified existing Skill, start at
[skill-evolver](skill-evolver/SKILL.md) and follow its public stage routes; use
local private adapters only when available.
Before presenting an improvement diagnosis, follow its
[mechanism decision step](skill-evolver/SKILL.md#decide-every-important-mechanism).
For verification of changed state side effects, artifact reuse or prerequisite
handling, read `skill-evolver/references/behavior-replay-cases.md`.

For product-audit confidence, API consumer coverage, priority, and recommendations
based on competitors or proxy metrics, use [product analysis synthesis](product-analysis/references/synthesis_methodology.md).

For evidence-based improvement of an existing application, enter
[app-evolver](app-evolver/SKILL.md). For released-artifact or runtime evidence,
load its [Skill composition route](app-evolver/references/skill-composition.md);
keep specialist selection and handoff boundaries in that owner.
For publication value and delivery-scope acceptance, use its
[publication case](app-evolver/references/implementation-and-acceptance.md#synthetic-pair-a-publications-first-useful-result).
For integrating an approved workspace into an existing application, use its
[application-integration case](app-evolver/references/implementation-and-acceptance.md#synthetic-pair-an-approved-workspace-inside-the-existing-application).
Before collecting Mobbin screens or flows or selecting an adaptation, follow its
[Mobbin evidence recipe](app-evolver/references/mobbin-evidence.md).
For domain-role extraction or scattered policy, use its
[consumer-adoption recipe](app-evolver/references/implementation-and-acceptance.md#extract-a-domain-role-through-its-consumers).
When the user corrects premises, research focus or scope, return first to its
[task binding](app-evolver/SKILL.md#1-bind-the-application-and-unfinished-result).
For next-increment selection after that reconciliation or a completed repair batch, use its
[increment-selection contract](app-evolver/references/evidence-and-fit.md#make-the-disposition-operational).
When feedback questions navigation, information hierarchy or interface coherence, use its
[structure comparison](app-evolver/references/evidence-and-fit.md#reconsider-interface-structure).
For a distinctive redesign around reference-bound source content, use its
[whole-task design example](app-evolver/references/evidence-and-fit.md#example-carry-a-review-slip-through-the-whole-task).
For discovery-task changes, follow its [task-pivot and return-context cases](app-evolver/references/implementation-and-acceptance.md#task-pivots-and-return-context).
For work becoming eligible after prerequisites arrive, use its
[lifecycle acceptance](app-evolver/references/implementation-and-acceptance.md#protect-the-lifecycle).

For permission-sensitive fixtures, use Skill Creator's
[execution-context verification recipe](daymade-skill/skill-creator/references/stateful-script-verification.md#execution-identity-and-permission-fixtures).
For recovery and cache tests, or for fixture isolation and triage, including background sync,
follow the [stateful fixture setup and verification procedure](daymade-skill/skill-creator/references/stateful-script-verification.md#establish-recovery-test-prerequisites).
For resumable writes to human-edited state, use its
[interrupted-write controls](daymade-skill/skill-creator/references/stateful-script-verification.md#interrupted-writes-and-later-human-changes).
For frozen helpers or separate interpreters, use its
[installed-consumer checks](daymade-skill/skill-creator/references/stateful-script-verification.md#installed-consumer-projection);
optional Python imports follow the [repository-runner controls](daymade-skill/skill-creator/references/stateful-script-verification.md#optional-dependencies-and-the-repository-test-entry).

For its audit, release or source-contract commands from another working directory,
or Agent-facing materialization from any directory, use the
[fixed command entry](daymade-skill/skill-creator/references/fixed-command-entry.md).
For security scans, use its [absolute owner-script recipe](daymade-skill/skill-creator/references/publishing-and-packaging.md#step-6-security-review).
Before installing or changing scanner dependencies, follow
[runtime prerequisites](daymade-skill/skill-creator/references/prerequisites.md#locked-python-runtime-required)
and [SDK maintenance](daymade-skill/skill-creator/references/prerequisites.md#scanner-sdk-maintenance).

Before a command that may exceed the response budget, enter the standalone
[large-output capture recipe](references/bounded-io.md#large-command-output).
For a large file or saved tool response, use its
[complete-file reading workflow](references/bounded-io.md#complete-file-reads).
For Codex Code Mode source reads or provisional loading receipts, enter its
[Code Mode receipt procedure](references/bounded-io.md#codex-code-mode-receipt).
Keep invocation, selection and incomplete-read semantics in those owners.

For plugin/Skill naming, source registration or release labels, use
[source location and activation](daymade-skill/skill-creator/references/source-location-and-activation.md)
and [delivery identity](daymade-skill/skill-creator/references/delivery-identity.md).

For a Chinese illustrated recipient guide from a manufacturer PDF, enter
[docs-router](daymade-docs/docs-router/SKILL.md) and its
[manual workflow](daymade-docs/pdf-creator/references/illustrated-manual.md).
For relative-image resource paths or Markdown → PDF rendering, read
[PDF Creator's ordinary entry](daymade-docs/pdf-creator/SKILL.md).

For Word creation, existing Word/WPS → PDF, DOCX review or version comparison, enter
[docs-router](daymade-docs/docs-router/SKILL.md) and load its selected child before acting.
For printable ID/passport photos, use the same router's
[identity-copy procedure](daymade-docs/photo-to-scanned-pdf/references/identity-document-copies.md).
DOCX delivery follows docx-creator's
[native acceptance procedure](daymade-docs/docx-creator/references/verification_protocol.md#step-3a--check-the-actual-file-in-microsoft-word-when-the-native-route-is-usable),
including refused/unavailable checks and reviewable handoff. DOCX comparison follows
[the input-identity and coverage procedure](daymade-docs/read-docx-review/references/full-comparison.md);
keep sending evidence, revision-view selection and comparison limits with that owner.

For Word questionnaires or generated list labels, follow
[DOCX numbering](daymade-docs/doc-to-markdown/references/docx-numbering.md)
for conversion and independent source comparison.

For PDF → Markdown manuals or question banks, enter
[docs-router](daymade-docs/docs-router/SKILL.md) and follow
[PDF acceptance](daymade-docs/doc-to-markdown/references/pdf-acceptance.md).
Keep that procedure authoritative for conversion and recipient acceptance.

For saved HTML batches, follow [the conversion owner](daymade-docs/doc-to-markdown/references/html-conversion.md#gate-a-batch-through-the-existing-recipe)
and its actual-reader pilot before expansion. Keep conversion evidence and reader
observations separate; this file does not define another batch recipe.

For tunnel/proxy-path failures or slow throughput, enter
[tunnel-doctor](tunnel-doctor/SKILL.md) first. For unresolved protocol, streaming or
throughput investigations, use [debugging-network-issues](debugging-network-issues/SKILL.md).
For Tailscale online/DERP with ordinary SSH/TCP timeout, use
[DERP userspace recovery](tunnel-doctor/SKILL.md#step-2b-1-tailscale-onlinederp-but-ordinary-ssh-tcp-times-out);
its Step 6 DERP-userspace acceptance branch is the authority for that recovery.
For a self-hosted checkout stall, use [GitHub Actions route diagnosis](tunnel-doctor/SKILL.md#github-api-and-actions-under-tun).
For a container healthcheck or internal RPC failure while the host probe succeeds,
use tunnel-doctor's [container consumer path](tunnel-doctor/SKILL.md#2g-4-deploy-scripts-and-container-healthchecks-probe-localhost-through-proxy).
For named Peer Relay trials or network speed claims, use
[business-path acceptance](tunnel-doctor/references/tailscale_peer_relay_acceptance.md).
For shared OpenSSH `ControlMaster` head-of-line freezes during Tailscale path flapping, resolved-IP `ssh -G` matching, and non-disruptive `ssh -O stop` rotation, use [ControlMaster path-flap freeze](tunnel-doctor/references/controlmaster_path_flap_freeze.md).
For content-encoding-dependent HTTP failures, use its
[same-byte compression comparison](debugging-network-issues/references/compressed-request-comparison.md).
For macOS system proxy exceptions, start with the
[read-only settings comparison](tunnel-doctor/references/proxy_conflict_reference.md#check-a-macos-proxy-exception-without-changing-settings).
Shadowrocket module activation, saved rule order, upstream UDP/53 look-alike bisection, native bare-IP DoH (`dns-direct-system = false`), and `rule.db` `general` bplist UID-aliasing caveats follow the
[proxy-conflict procedure](tunnel-doctor/references/proxy_conflict_reference.md).
For overseas `DIRECT` domains failing with router DNS timeout plus `<1 ms` TCP connect / TLS reset under `--interface <phys-if>` while domestic `DIRECT` and host-proxied traffic still work, check the upstream LAN router transparent-proxy collision look-alike in [Step 2J](tunnel-doctor/SKILL.md#step-2j-fix-tun-direct-split-brain-domain-connections-die-real-ip-connections-work).
Before a disruptive VPN change, read [network-change recovery](tunnel-doctor/references/network_change_recovery.md).
For Shadowrocket rapid toggle loops or Network Extension startup assertions, read its
[Network Extension recovery section](tunnel-doctor/references/network_change_recovery.md#network-extension-state-and-stale-listener-recovery).
When a watchdog is suspected, a scheduled job stops completing, or a running
LaunchAgent misses initial HTTP readiness or times out, use
[macos-watchdog troubleshooting](daymade-macos/macos-watchdog/SKILL.md#troubleshooting-quick-map).
For a scheduled release job, including a shared job with an active batch, follow the [periodic deployment replay](daymade-macos/macos-watchdog/references/event-driven-observers.md#periodic-deployment-replay).
When independent watchdog faults overlap and notifications repeat, use [incident cooldown and recovery](daymade-macos/macos-watchdog/references/alert-discipline.md#channel-isolation-and-fingerprint-stability).
For an interrupted batch collector, follow [interrupted-batch recovery](daymade-macos/macos-watchdog/references/interrupted-batches.md). For a panic-guarded collector with no historical reports, follow the [conditional cold-start baseline contract](daymade-macos/macos-watchdog/references/quiet-watchdog-patterns.md#pattern-10-an-empty-cold-start-baseline-is-conditional-not-disabled-protection). For intermittent network evidence, use the [collection and recovery acceptance SOP](debugging-network-issues/references/intermittent-evidence-collection.md). For scheduled Wi-Fi capture whose association or channel state may change, follow [per-unit listener-state recovery](debugging-network-issues/references/packet-capture-recipes.md#re-establish-listener-state-for-every-capture-unit).
For unresolved tunnel packet-loss
localization, read the [capture procedure](debugging-network-issues/references/packet-capture-recipes.md#four-boundary-tunnel-captures).
For same-provider node failures with a working subscription, enter
[provider account checks](tunnel-doctor/references/provider_account_suspension.md).
For automatic WeCom integration,
enter `setup-notifications-via-wecom`; its receipt contract owns accepted/rejected/unknown
handling, while the worker owns event identity and delivery state.

For Terraform publication, linked releases, shared-route replacement, approval, first mutation,
expired plans, saved-plan input-type mismatches, frozen approval-input verification,
environment isolation, contract-selected validation environments, catalog-derived schema
recovery or initialization-cache changes, enter
[`terraform-skill`](terraform-skill/SKILL.md). Certificate rotation or another recurring
maintenance change uses its [publisher and maintenance-cycle validation](terraform-skill/references/pre-deploy-validation.md#replay-the-next-maintenance-cycle-through-every-gate).

For Deep Research or Kimi financial-research changes, enter the owning
[`deep-research`](deep-research/SKILL.md) or [`kimi-use`](kimi-use/SKILL.md) Skill.
Their linked references own the input handoff, download/export, run, source-archive, mode, and billing procedures;
the bundled CLIs own executable argument and validation behavior. Keep this file
as the route rather than a second copy of those procedures.

For customer-approved report forms, follow
[skill-creator's report-template contract](daymade-skill/skill-creator/references/authoring-and-reuse.md#show-the-result-not-just-the-work).

For installing or verifying Sol Orchestrator, start at its
[host check](sol-orchestrator/SKILL.md#check-the-host-first).

For Codex login, account switching, credential recovery or session recovery after login changes,
quota-query ownership or quota-driven continuation, enter
[local-codex authentication](daymade-codex/local-codex/SKILL.md#authentication-chatgpt-oauth).
For existing unmanaged/legacy Ghostty Codex windows around a manual account switch, enter
[ghostty-use's switch workflow](ghostty-use/SKILL.md#codex-account-switch). Minions
`native_runtime` rows instead use the owning Account Manager, not that manual route.

For rebuilding a paper form from an image, scan or screenshot as an editable
XLSX with a printable layout, enter
[excel-automation](daymade-docs/excel-automation/SKILL.md).

For growth analysis from sales or support conversations, enter
[product-growth](product-growth/SKILL.md) and follow its
[customer-conversation evidence recipe](product-growth/references/customer-conversations.md).

For reopening or hosting existing HTML, enter
[existing HTML restoration](report-with-html/references/local-http-preview.md#existing-html-restoration).
For missing page files or attachments, follow
[page and attachment recovery](daymade-claude-code/read-claude-code-history/references/page-and-attachment-recovery.md).

For HTML report creation or updates, enter
[report-with-html's Define success workflow](report-with-html/SKILL.md#workflow)
for reader/use, live-cockpit vs static-report boundary, evidence precision, delivery location and investigation acceptance.
Its [technical comparison reading order](report-with-html/references/visualization-patterns.md)
owns concrete plans, cost boundaries and next-verification choices; do not turn a research
shortlist into purchase or deployment approval.
For filtered evidence inspection, follow its
[interactive-analysis recipe](report-with-html/references/interactive-analysis.md).
Before updating an accepted report's facts or content, follow its
[incremental maintenance recipe](report-with-html/references/long-lived-report-maintenance.md#63-已验收报告的有界增量更新).
For transcript speaker-label updates, later reconciliation and consumer readback,
follow its [maintenance contract](report-with-html/references/long-lived-report-maintenance.md).
For a hierarchical course/archive reader,
use the [archive reader procedure](report-with-html/references/archive-reader.md).
For bookmark and annotation source readers, follow
[reading-surface disclosure](report-with-html/references/reading-surface-disclosure.md).

For citation previews and in-place source inspection, enter
[report-with-html's interaction owner](report-with-html/references/interaction-components.md)
and [frontend-visual-qa's source-inspection route](frontend-visual-qa/references/journey-and-page-contracts.md#cited-source-inspection).
For lightbox keyboard behavior, use the [shipped component](report-with-html/assets/components/lightbox-gallery.html);
for masked screenshots, use the [delivery gate](report-with-html/scripts/delivery_gate.py)
through the report workflow above.

For HTML report images and explanatory diagrams, enter
[report-with-html](report-with-html/SKILL.md); its
[visual evidence workflow](report-with-html/references/visual-evidence.md) owns selection,
source verification, placement and review. Keep report-specific assets with the report.

Treat [packaging_policy.py](daymade-skill/skill-creator/scripts/packaging_policy.py)
as the canonical inclusion policy for packaged content, security attestation and
source audits. Version progression and shipped-change review use their owning
gates under **Updating Existing Skills** below. Preserve the recorded policy
when verifying an existing baseline; consult
[source snapshot archives](daymade-skill/skill-creator/references/source-snapshot-archives.md)
before archiving or restoring it.

For remote bulk SSH copies or questions about the transfer gate's scope,
use [tunnel-doctor's transfer preflight](tunnel-doctor/references/transfer-path-preflight.md).

For hook creation, consolidation, Skill-entry enforcement, registration or recovery, load
[`daymade-claude-code:claude-code-hooks`](daymade-claude-code/claude-code-hooks/SKILL.md)
and follow its Build order and installer-owned recovery contract. Follow that
Skill's loop and reminder contract; keep current thresholds in the
owning implementation.
For an owner crash, historical replay timeout or recovery that remains pending,
use the Skill's [recovery failure triage](daymade-claude-code/claude-code-hooks/references/recovery-failure-triage.md).
For recurring tool blocks caused by failed inspection, use the Skill's
[inspection failure triage](daymade-claude-code/claude-code-hooks/references/effect-and-cost-audit.md#triage-repeated-inspection-failures).
For an existing hook's usefulness, repeated work, verdict reuse or latency, follow the
[effect and cost audit](daymade-claude-code/claude-code-hooks/references/effect-and-cost-audit.md).
For shared selection, source refresh, deadlines, status or rollback changes, load
the Skill's [lifecycle regression template](daymade-claude-code/claude-code-hooks/references/shared-engine-lifecycle.md).
For native user-message delivery and effect, use
[reminder auditing](daymade-claude-code/claude-code-hooks/references/effect-and-cost-audit.md#audit-a-reminders-delivery-and-effect).
For hook-injected context or ordinary-interface notification visibility, use
[notification visibility](daymade-claude-code/claude-code-hooks/references/hook_pitfalls.md#66-hook-emission-and-model-context-records-do-not-prove-that-a-notification-is-visible-in-the-ordinary-interface).
For current-version/partial-structure SQLite upgrades, use
[schema migration checks](daymade-claude-code/claude-code-hooks/references/hook_pitfalls.md#59-adding-a-column-without-bumping-the-schema-version-makes-the-migration-never-run--and-every-writer-fails-open-at-once).
Before accepting persisted evidence that releases a hook block, read
[release-evidence failure handling](daymade-claude-code/claude-code-hooks/references/hook_pitfalls.md#68-invalid-release-evidence-can-escape-into-an-outer-fail-open-handler).
For Git inspections whose stdout must not hide a nonzero exit, or dispatcher-owned
environment state, read [hook_pitfalls.md #69/#70](daymade-claude-code/claude-code-hooks/references/hook_pitfalls.md).
For raw-JSON fast-path filters or PATH-preceding OS command wrappers, read
[hook_pitfalls.md #71/#72](daymade-claude-code/claude-code-hooks/references/hook_pitfalls.md).
For duplicate hook firing across a compatibility-alias Skill rename, read
[hook_pitfalls.md #74](daymade-claude-code/claude-code-hooks/references/hook_pitfalls.md#74-renaming-a-hook-bearing-plugin-while-keeping-a-compatibility-alias-plugin-fires-the-same-hook-twice).
To verify which hook a consolidated dispatcher actually runs, read [hook_pitfalls.md #78](daymade-claude-code/claude-code-hooks/references/hook_pitfalls.md#78-a-consolidated-dispatcher-hides-the-hook-target-from-top-level-settings).
When porting Claude write or Stop hooks to Codex (`apply_patch` / rollout JSONL), read [hook_pitfalls.md #79](daymade-claude-code/claude-code-hooks/references/hook_pitfalls.md#79-porting-a-claude-hook-matcher-and-transcript-parser-verbatim-to-codex-leaves-a-trusted-dead-hook).
For cross-host shared-module repin and synthetic probe schemas, fail-open wrapper regression tests, or baseline-aware repository parity gates, read [hook_pitfalls.md #85](daymade-claude-code/claude-code-hooks/references/hook_pitfalls.md#85-cross-host-shared-module-repin-omissions-and-synthetic-probe-schema-mismatches) and [hook_pitfalls.md #88](daymade-claude-code/claude-code-hooks/references/hook_pitfalls.md#88-fail-open-adapters-swallowing-helper-return-shape-drift-and-whole-file-invariant-gates-breaking-on-inherited-drift).

Python entry points registered as synchronous Claude Code/Codex lifecycle hooks or
background services (LaunchAgents included) must call a fixed direct interpreter
**owned by the installer that writes it**. Do not register a Python entry point through a
package manager, generic interpreter dispatcher, or `.py` shebang lookup: a
shared environment/cache lock can stall every prompt or tool boundary, and a
bare `python3` resolves under launchd's minimal PATH to the Developer Tools
stub, which is old enough to reject syntax the script was written in. The
opposite error costs the same: resolving `sys.executable` bakes in a versioned
path another product owns, so the job dies silently when that product upgrades.
Own the literal path, the way `SYSTEM_GIT` is owned. Explicit maintenance,
retrieval, validation, and test commands may still use their declared `uv`
project; the runtime boundary is the rule. The concrete prior-work wrapper and
profile-converger registration live in their respective Skills rather than
being copied here. An owning installer may support an already authorized
launcher; that does not make a package-manager dispatcher the default for
Python hooks.

For persistent Python service installation, environment reuse or startup, follow
[macos-watchdog's persistent runtime procedure](daymade-macos/macos-watchdog/SKILL.md#persistent-python-runtime).

### Rendered UI delivery acceptance

For acceptance of rendered UI and visible behavior, enter
[frontend-visual-qa](frontend-visual-qa/SKILL.md) and follow its current entry route.
For reader consolidation, nested message actions, or changes to large-list
navigation, follow [Refactor Preservation](frontend-visual-qa/references/journey-and-page-contracts.md#refactor-preservation).
For publication-wide clutter or AI Slop despite passing local checks, including
controls, deks and expanded summaries, use its
[publication journey calibration](frontend-visual-qa/references/publication-journey-cases.md).
For the pre-release ancillary-copy gate or density/layout comparisons, follow
[information necessity](frontend-visual-qa/references/history-derived-checklist.md#information-necessity-before-layout).
For loading speed, including a slow or blank first open, test the reported browser URL and follow the
[cache and timing comparison](frontend-visual-qa/references/browser-driving-and-observation-traps.md#separate-freshness-checks-from-performance-comparisons).
For build reuse across source refs, a target redeployed during acceptance, or competing
current/old pickup URLs, load its
[delivery verification procedure](frontend-visual-qa/references/delivery-verification.md).
For changed asynchronous loading or saving, or nested zoomable workspaces, use its
[journey and state matrix](frontend-visual-qa/references/journey-and-page-contracts.md#journey-and-state-matrix).
For concurrent reads on the same endpoint, follow the
[parallel response check](frontend-visual-qa/references/browser-driving-and-observation-traps.md#bind-parallel-responses-to-the-action).
For downloads that move from an embedded browser to a system browser, follow the
[native handoff check](frontend-visual-qa/references/media-playback-and-output.md#embedded-to-system-browser-downloads).
For a layout jump or lost selection during a view switch, use the
[pending-response transition check](frontend-visual-qa/references/browser-driving-and-observation-traps.md#check-layout-and-selection-during-a-pending-response).
For continuous zoom and level-of-detail changes on the same map, use its
[continuous-map recipe](frontend-visual-qa/references/journey-and-page-contracts.md#continuous-zoomable-maps).
For same-page map scope switches, use its
[scope-switch journey](frontend-visual-qa/references/journey-and-page-contracts.md#same-page-scope-switches).
For collection readiness, exact report reading or retained drafts and return state, use its
[collection and context checks](frontend-visual-qa/references/journey-and-page-contracts.md#collection-readiness-and-retained-context).
For save or confirmation controls replaced by a result, follow its
[action-target transition check](frontend-visual-qa/references/journey-and-page-contracts.md#action-targets-after-confirmation).
For copied object links, selection through multiple entries, or repeated
journey positions, follow [navigation and occurrence preservation](frontend-visual-qa/references/journey-and-page-contracts.md#navigation-and-occurrence-preservation).
For measured wheel sensitivity, follow the [received-input recipe](frontend-visual-qa/references/browser-driving-and-observation-traps.md#wheel-requests-are-not-browser-received-wheel-events).
Before drawing page relationships or a click-through journey, use
[the topology/visit distinction](data-visualization-discipline/references/visual-form-selection.md#关系拓扑与有序旅程).
For live status, attention filters, retention intent or excluded-record recovery, follow its
[cross-view attention journey](frontend-visual-qa/references/journey-and-page-contracts.md#operational-attention-across-views).
For audits of asset-ledger hierarchy, row selection or issue resolution, follow its
[operational asset review](frontend-visual-qa/references/journey-and-page-contracts.md#operational-asset-review-select-understand-resolve).
For shared controls or help mounted outside the workspace's style scope, use its
[scoped-style and portal checks](frontend-visual-qa/references/journey-and-page-contracts.md#scoped-styles-and-portal-content).
For embedded-reader sizing, surrounding navigation, overlays, zoom, reading/return,
focus, filtered selection or changes to how the list identifies the reader's record, use its
[reader journey](frontend-visual-qa/references/journey-and-page-contracts.md#embedded-readers-and-semantic-zoom).
For long-document outlines, active-section cues or source sidebars, follow its
[reading-position recipe](frontend-visual-qa/references/journey-and-page-contracts.md#long-document-reading-positions).
For timed course text with an original-video player, use
[course video reading](frontend-visual-qa/references/course-video-reading.md).
For browser visibility, hidden-page polling (query eligibility, scheduling opportunities or product cancellation), selected read modes, request/capture timing or long JSONL input problems, load its
[browser-driving and observation traps](frontend-visual-qa/references/browser-driving-and-observation-traps.md);
keep adapter requirements and invocation examples in that reference.
For timed-out screenshots or blank hidden-window captures, follow its
[background capture diagnosis](frontend-visual-qa/references/browser-driving-and-observation-traps.md#background-screenshot-failure-does-not-establish-a-page-failure).
For remote packaged Electron apps over SSH or non-English macOS locale checks, follow its
[remote Electron CDP and macOS locale verification](frontend-visual-qa/references/journey-and-page-contracts.md#remote-electron-cdp-and-macos-locale-verification).
For changed contribution views or multi-item reads, use that same journey contract
for source-derived coverage and partial-result recovery; keep the detailed recipe
with the Skill.
For long-running upload or AI-backed search modals and summary/facet-to-list count
parity, follow its
[upload/AI modal and facet parity contract](frontend-visual-qa/references/journey-and-page-contracts.md#long-running-uploadai-modals-and-facet-to-list-parity).
Before laying out spatial, role or port-constrained relationship diagrams,
or designing monitoring, availability or certificate matrices, enter
[data-visualization-discipline](data-visualization-discipline/SKILL.md).
Observation and risk semantics follow its data-validation route.
For historical observation windows, incomplete observations, unknown counts or confirmed zero, use its
[operational-state matrix](data-visualization-discipline/references/operational-state-matrix.md).
When maintaining UI-journey or operational-state regression cases, use
[frontend-visual-qa evals](frontend-visual-qa/evals/evals.json) and
[data-visualization-discipline evals](data-visualization-discipline/evals/evals.json).

For oversized images or figure readability in a Markdown note or transcript, use
[frontend-visual-qa's actual-reader handoff](frontend-visual-qa/references/markdown-reader-handoff.md).
It owns reader-specific sizing and the representative pilot; keep display values
and verification details there.

### Visible permission and Keychain dialogs

For a visible permission dialog or Keychain access failure, enter
[macos-permissions' observation and classification route](daymade-macos/macos-permissions/SKILL.md#observe-and-classify-the-reported-problem-first).
For an authorized desktop view, use
[capture-screen's full-screen observation route](daymade-macos/capture-screen/SKILL.md#observe-an-unidentified-dialog-or-the-full-desktop).
For already-authorized Keychain recovery, follow
[authorized credential-owner recovery](daymade-macos/macos-permissions/references/keychain-dialog-recovery.md#recover-through-an-authorized-credential-owner).
For application-specific recurring prompts, follow
[the credential-backend boundary](daymade-macos/macos-permissions/references/keychain-dialog-recovery.md#distinguish-application-credential-storage-from-permission-repair).
For an enabled permission switch that fails after replacing a signed app, enter
[signed-app replacement diagnosis](daymade-macos/macos-permissions/references/tcc-mechanics.md#signed-app-replacement-with-an-enabled-but-ineffective-grant).
Keep detailed diagnosis and cancellation procedures with those Skills.

### Background protected-data access

For a background protected-data read failure, start at
[macos-permissions' reproduction step](daymade-macos/macos-permissions/SKILL.md#reproduce-the-reported-denial-first).
Before interpreting preflight logs or grant rows, read its
[correlation procedure](daymade-macos/macos-permissions/references/tcc-mechanics.md#correlate-preflight-and-grant-evidence).
For a non-interactive `launchd` daemon hanging silently on an external-volume path or symlink, follow
[non-interactive launchd removable-volume hang](daymade-macos/macos-permissions/references/tcc-mechanics.md#non-interactive-launchd-removable-volume-hang).
For an established Full Disk Access repair, use its
[automated repair SOP](daymade-macos/macos-permissions/references/automated-full-disk-access.md).
After a permission grant or reset, follow `macos-permissions`'s
[request lifecycle](daymade-macos/macos-permissions/SKILL.md#after-a-grant-or-reset).

Treat `daymade-skill/skill-creator` as a locked uv project. Run its bundled Python tools from that directory with `uv run --frozen`; the project-local `.venv` is isolated from caller projects while uv's shared cache supplies the pinned packages. Do not reintroduce per-call `--with` overlays for dependencies already in its `pyproject.toml`.

From the repository root, enter the locked tool project once and validate the
selected skill (replace `<skill-path>` with its absolute path):

```bash
cd daymade-skill/skill-creator
uv run --frozen python -m scripts.quick_validate <skill-path> --audience public
```

### Review and evaluation input preparation

Before dispatching source evaluation cases, follow
[source-case input preparation](daymade-skill/skill-creator/references/eval_pipeline_schemas.md#source-case-input-preparation).

For Skill eval grading, aggregation or previous-iteration review, follow
[the eval schemas](daymade-skill/skill-creator/references/eval_pipeline_schemas.md)
and [the viewer workflow](daymade-skill/skill-creator/references/paired-evaluation.md#step-4-grade-aggregate-and-launch-the-viewer).
Keep assertion identity, missing-data semantics and viewer startup instructions in those owners.

When review, replay, evaluation, build or preview needs an isolated input copy or task-output closeout, follow
[the materialization SOP](daymade-skill/skill-creator/references/materialization-budget.md)
from the locked skill-creator project above. Its
[CLI](daymade-skill/skill-creator/scripts/materialize.py) owns argument parsing,
accounting, retry eligibility and cleanup behavior. For disk diagnosis, cleanup
recovery, or capacity checks before necessary backup/copy/extraction, use
[macos-cleaner](daymade-macos/macos-cleaner/SKILL.md) and its
[necessary-copy capacity preflight](daymade-macos/macos-cleaner/references/safety_rules.md#necessary-copy-capacity-preflight).
For classifying generated dependencies, build outputs, retired Apps or releases, use
[generated-payload plans](daymade-macos/macos-cleaner/references/generated-payload-plans.md).
For exact-file allocation or an already collected inventory, use the
[read-only diagnosis CLI](daymade-macos/macos-cleaner/references/storage-diagnosis.md).
When changing measurement, run the SOP's targeted regression suite before shipping.
For an already-copied directory moving to an external disk, enter
[macos-cleaner's relocation SOP](daymade-macos/macos-cleaner/references/external-cold-archives.md#verify-an-already-copied-directory-lightly).
For Docker container and volume retirement, use the
[Docker verification procedure](daymade-macos/macos-cleaner/references/docker_analysis.md#step-2c-double-check-verification-protocol).
For OrbStack image discovery and physical-release diagnosis, use
[OrbStack analysis](daymade-macos/macos-cleaner/references/docker_analysis.md#step-2b-orbstack-specific-analysis).
For Docker build-cache eviction, enter the
[exact-record BuildKit procedure](daymade-macos/macos-cleaner/references/docker_analysis.md#exact-record-buildkit-eviction).
For uv cache diagnosis or retirement, enter
[macos-cleaner](daymade-macos/macos-cleaner/SKILL.md) and its
[uv target semantics](daymade-macos/macos-cleaner/references/cleanup_targets.md#uv-cache-retirement).
For Cargo or manual CI cleanup, read its
[artifact selection rules](daymade-macos/macos-cleaner/references/cleanup_targets.md#cargo-and-manual-ci-outputs).
When free space falls during cleanup, or copy semantics are used to estimate
reclaim, follow [growth attribution and target allocation](daymade-macos/macos-cleaner/references/growth_attribution.md#target-allocation-and-mixed-free-space-windows).
For a disk still filling, start with [the active writer](daymade-macos/macos-cleaner/references/growth_attribution.md#6-disk-full-emergencies-still-enter-through-here).

### Automated Test Suites (CI)

For third-party model speed, protocol, concurrency or answer collection, enter
[llm-eval-harness](llm-eval-harness/SKILL.md). When a streaming tool-call defect
report needs the original response, follow [Paired wire evidence](llm-eval-harness/references/vendor_evidence_protocol.md#paired-wire-evidence).
For machine results, consumed inputs,
retained answers, output-directory reuse or interrupted runs, read its
[machine-result contract](llm-eval-harness/references/machine-results.md).
For endpoint throttling or exhausted quota, follow its
[concurrency failure guidance](llm-eval-harness/SKILL.md#dimension-2--concurrency--stability).
Process exit alone does not establish the measured result.

A `tests/` directory under a Skill does **not** automatically run in CI.
Use [CI operations](references/ci-operations.md) for suite admission sources,
required-check readback, runner setup, test failures and temporary-Git cleanup.

For CI demand, notification overload, exhausted allowance, PR-to-merge validation
reuse or overlapping PR checks,
enter [github-ops' CI demand workflow](github-ops/references/ci-demand-and-notifications.md).
For missing PR checks, zero-job `startup_failure`, or fork runs awaiting approval, follow
[the run-state diagnosis](github-ops/references/workflow_operations.md#resolve-missing-checks-and-fork-approval).
For self-hosted CI, see [queued jobs](github-ops/references/workflow_operations.md#monitoring-runs)
and [failed steps](github-ops/references/workflow_operations.md#triaging-shared-self-hosted-runner-contention-and-transport-resets).
For zero-step spending-limit/billing blocks or repo-wide zero-job `startup_failure` before
an authorized bypass or policy-permitted merge, follow
[pre-merge local CI equivalence](github-ops/references/workflow_operations.md#pre-merge-local-ci-equivalence-for-zero-step-budget-blocks).
For self-hosted routing, resource limits, checkout-dependent cache resolution or cache persistence, follow its
[runner acceptance](github-ops/references/workflow_operations.md#self-hosted-runner-capacity-and-acceptance).
For failed jobs whose workspace is cleaned, follow its
[failure-evidence lifecycle](github-ops/references/workflow_operations.md#preserve-failure-evidence-across-workspace-cleanup).
Keep demand selection, validation-reuse and capacity acceptance in those owners.

For application native automatic updates, automatic observers or recovery jobs,
enter [ordinary-entry and lifecycle acceptance](daymade-macos/macos-watchdog/SKILL.md#bind-the-ordinary-entry-before-choosing-a-mechanism).

Before selecting file-event or periodic triggers, follow
[macos-watchdog's trigger and acceptance workflow](daymade-macos/macos-watchdog/references/event-driven-observers.md).
For loaded plist scheduling and configuration, use its
[native readback](daymade-macos/macos-watchdog/references/native-job-readback.md).
For stopping or persistently disabling a job, follow its
[stop semantics](daymade-macos/macos-watchdog/SKILL.md#stop-semantics-the-deprecated-trap).
Before replacing an existing launchd job, enter its
[authorized unload and replacement procedure](daymade-macos/macos-watchdog/references/event-driven-observers.md#wait-for-an-authorized-unload-before-replacement).
Before deploying or integrating a periodic observer, or choosing or changing its cadence, follow
[macos-watchdog's observation contract](daymade-macos/macos-watchdog/references/probe-cost.md).
When separate jobs produce and consume timed evidence, use its
[producer–consumer cadence contract](daymade-macos/macos-watchdog/references/probe-cost.md#bind-producer-and-consumer-to-one-cadence-contract)
to derive freshness budgets and validate real rotations against a genuine-gap control.
Before choosing an observer's failure-notification threshold, follow
[observation-failure timing](daymade-macos/macos-watchdog/references/alert-discipline.md#observation-failure-timing).
When a local job emitted a notification but its banner or card is not visible, follow
[local notification diagnosis](daymade-macos/macos-watchdog/references/alert-discipline.md#local-notifications-are-not-visible).
For named macOS load/runaway alerts, follow
[macos-load-doctor's intervention and diagnosis-completion contract](daymade-macos/macos-load-doctor/SKILL.md#5-act-within-the-boundary).
For process inventories or Activity Monitor questions, follow its
[business-task reporting procedure](daymade-macos/macos-load-doctor/references/incident-playbook.md#writing-the-report).
For idle Node/Vite previews, enter its
[watcher and exact-instance procedure](daymade-macos/macos-load-doctor/references/dev-server-watchers.md).
For memory pressure or suspected child-process leaks, enter that Skill's
[triage](daymade-macos/macos-load-doctor/SKILL.md#triage-read-do-in-order) and
[memory evidence](daymade-macos/macos-load-doctor/SKILL.md#memory-evidence) before attributing the cause.
For a confirmed hot preservation or verification script, use
[measurement controls](daymade-macos/macos-load-doctor/references/incident-playbook.md#measurement-controls).
For repeated work inside or across scheduled jobs, use the
[duplicate-work procedure](daymade-macos/macos-load-doctor/references/incident-playbook.md#duplicate-scheduled-work).
The observation contract above owns delayed-sampling acceptance; keep its tests
and the diagnostic stop conditions in those Skills.
For changed operating defaults or thresholds in an already-required review,
or behavior-replay dispatch and coverage claims, use
[skill-creator's independent-review protocol](daymade-skill/skill-creator/references/independent-review-protocol.md).
For metadata-keyed digest reuse in that review, use
[file identity and cached content proofs](daymade-skill/skill-creator/references/independent-review-protocol.md#file-identity-and-cached-content-proofs).
Keep decision criteria and verification details in those owners.

### Acoustic diagnostics

For waveform, speech-cut, tail level or voiceover timing and pitch, enter
[audio-router's acoustic workflow](daymade-audio/audio-router/references/acoustic-diagnostics.md).

### Transcript Correction

For refreshing an adopted audit dataset, generating offline review HTML, or
migrating browser-local review reports, enter [ASR audit export](daymade-audio/asr-transcribe-to-text/SKILL.md#offline-audit-export).

For local audio listening, speaker decisions, word edits and recovery of saved
judgments, use [Listening Desk](daymade-audio/asr-transcribe-to-text/references/review_workbench.md).
Its saving, recovery and verification sections govern the browser and local
service; keep the operating procedure there rather than in review artifacts.

For explicit single-task speaker-inference requests, including telephone
self-introductions, forms of address and quoted names, load
[scoped speaker inference](daymade-audio/transcript-fixer/references/scoped_speaker_inference.md).

Use [transcript-fixer](daymade-audio/transcript-fixer/SKILL.md) for transcript
correction. Its Native workflow owns evidence selection, selective human escalation,
and correction/finalization order;
for Stage 1 JSON or an already-promoted input, use its
[result contract](daymade-audio/transcript-fixer/SKILL.md#stage-1-result-contract);
for frontmatter edits, reruns or reversals, enter
[metadata provenance](daymade-audio/transcript-fixer/references/native_metadata_provenance.md).
[Native review packets](daymade-audio/transcript-fixer/references/native_review_packets.md)
owns split, batch, and resumed review instructions; first-pass and cold reviewers
use its [occurrence-specific evidence](daymade-audio/transcript-fixer/references/native_review_packets.md#occurrence-specific-evidence).
Keep CLI parameters and
validation behavior in
[native_review.py](daymade-audio/transcript-fixer/scripts/native_review.py), and
queue anchor behavior in
[review_queue.py](daymade-audio/transcript-fixer/scripts/core/review_queue.py).
For a failed queue operation, enter
[pending execution state](daymade-audio/transcript-fixer/references/review_queue_dashboard.md#pending-execution-state)
before choosing the continuation route.
For same-line repeats or a legacy row needing an explicit slot, follow
[occurrence anchoring](daymade-audio/transcript-fixer/references/review_queue_dashboard.md#same-line-occurrence-anchoring).
For Stage 1 domain trust, overlapping variants or deferred short-name expansions, follow
[variant matching](daymade-audio/transcript-fixer/references/dictionary_identity_and_context.md#stage-1-variant-matching).
For company slots or human adjudication of a short match inside a longer name, follow
[minimum occurrence checks](daymade-audio/transcript-fixer/references/dictionary_identity_and_context.md#minimum-occurrence-checks-for-name-candidates).
For finite written wording evidence, follow
[written wording evidence](daymade-audio/transcript-fixer/references/review_queue_dashboard.md#written-evidence-for-ordinary-wording).
For correction commands, use the [CLI reference](daymade-audio/transcript-fixer/references/script_parameters.md#fix_transcriptionpy).
For preview, trap scans and term probes, use [Preview and evidence commands](daymade-audio/transcript-fixer/references/script_parameters.md#preview-and-evidence-commands).
For domain-context location, configuration-directory selection or homophone-veto
authoring, enter the [Domain Context Guide](daymade-audio/transcript-fixer/references/domain_context_guide.md).
For project-bound queue appends or domain-only metadata repair, enter
[queue domain admission and repair](daymade-audio/transcript-fixer/references/queue_domain_repair.md).
For remaining pending rows or a received occurrence-specific human verdict on an
already reviewed file, enter [pending continuation](daymade-audio/transcript-fixer/references/pending-continuation.md).
For source-audio export, identity and timeline pairing, follow
[the audio setup SOP](daymade-audio/transcript-fixer/references/review_queue_dashboard.md#source-audio-and-timeline-pairing)
and its [audio helper](daymade-audio/transcript-fixer/scripts/fetch_minute_audio.py).
For verified local or already authorized SSH clip sources, enter
[source clips](daymade-audio/transcript-fixer/references/source_clips.md).
For batch audio checks, follow
[queue-level clip cross-check](daymade-audio/transcript-fixer/references/advanced_correction_evidence.md#batch-pending-adjudication--queue-level-clip-cross-check).
[verify_queue_audio.py](daymade-audio/transcript-fixer/scripts/verify_queue_audio.py)
owns executable anchor, duration and attachment validation; keep its CLI and
adjudication details in that SOP.
For an existing MLX file-output recognizer, use the
[audio engine CLI contract](daymade-audio/transcript-fixer/references/script_parameters.md#verify_queue_audiopy)
and resolve the runner from `asr-transcribe-to-text`; do not use progress stdout
as recognition text.
When changing these paths, update their owning instructions together; keep
review coverage, unresolved verdicts, and repository publication distinct.
For local correction tests and repository CI ownership, follow the
[testing strategy](daymade-audio/transcript-fixer/references/architecture.md#testing-strategy);
keep maintainer-only repository resources distinct from installed Skill paths.
Context-veto CLI regressions live in
[test_trap_demotion.py](daymade-audio/transcript-fixer/scripts/tests/test_trap_demotion.py).

### Feishu User Login Recovery

For a Feishu user workflow with unverified scopes for later operations, or
before requesting consent, enter [workflow scope preflight](lark-cli-router/references/auth-recovery.md#check-workflow-scopes).
When the version-matched identity guide requires restoring an authorized user
login, or the user has just completed consent and the original read needs to
resume, enter [authorization recovery](lark-cli-router/references/auth-recovery.md).
For authorized bulk page- or minute-permission updates, cross-tenant grants,
export/copy settings, or interrupted permission batches, enter
[permission-batch recovery](lark-cli-router/references/permission-batch-recovery.md)
after the version-matched Drive/Wiki guides.

### Feishu Recording Lookup

To find an existing Feishu recording by date, enter
[lark-cli-router's recording lookup](lark-cli-router/SKILL.md#find-an-existing-recording-by-date).

### Feishu Document Layout

For updates that preserve manual formatting or change table/page width, enter
[lark-cli-router's layout workflow](lark-cli-router/SKILL.md#preserve-document-layout).

### Feishu Deleted Content

For deleted documents or Wiki spaces, missing-space responses, or an empty
recycle bin, enter [lark-cli-router's deletion and recovery route](lark-cli-router/SKILL.md#deleted-documents-and-wiki-spaces).

### Feishu Group Messages

For a group handoff or a reply to a specific message, follow
[lark-cli-router's group-message workflow](lark-cli-router/SKILL.md#group-messages).

### Feishu Private File Delivery

When an original exceeds the Feishu IM attachment limit and the user has
authorized delivery to their own DM, follow [private large-file delivery](lark-cli-router/references/private-file-delivery.md).

### Feishu External Collaboration

For external customer groups paired with Wiki pages, enter
[lark-cli-router's external collaboration workflow](lark-cli-router/SKILL.md#external-customer-collaboration).

### Feishu Document Capture

For faithful Feishu document reads, resource archives and destination handoffs,
enter [feishu-doc-scraper](feishu-doc-scraper/SKILL.md) and follow its task router.
Body-capture commands and failure recovery belong to its
[API capture procedure](feishu-doc-scraper/references/lark-cli-api-extraction.md#step-3-fetch-the-body-programmatically);
change and exercise that recipe rather than maintaining another copy in the entry.
Wiki Base/Sheets capture uses
[table capture](feishu-doc-scraper/references/table-capture.md).

### Prior Work Retrieval Boundary

For an explicit prior-work, reuse or history request, follow the
[Prior Work operating contract](daymade-claude-code/prior-work-retrieval/SKILL.md).
For follow-ups after a completed retrieval or a request to reuse current
execution results, use its
[receipt reuse and rearm procedure](daymade-claude-code/prior-work-retrieval/SKILL.md#3-retrieve-across-declared-carriers).
Requests to repeat a previously successful method or reuse/improve an older rendered artifact enter its
[candidate verification](daymade-claude-code/prior-work-retrieval/SKILL.md#4-verify-candidates-at-authority).

For CLI/hook manifest selection or continuation in an already-running host, read
[the manifest-selection contract](daymade-claude-code/prior-work-retrieval/SKILL.md#2-validate-the-explicit-source-manifest).

For failures while completing a retrieval, enter
[receipt completion and freshness](daymade-claude-code/prior-work-retrieval/SKILL.md#5-complete-the-reuse-receipt).

For an existing hook integration, a reminder that mistakenly arms retrieval, or
a blocked read-only discovery command, use its
[companion-hook procedure](daymade-claude-code/prior-work-retrieval/SKILL.md#companion-hooks)
and [discovery boundaries](daymade-claude-code/prior-work-retrieval/SKILL.md#boundaries).
For a stale required-source receipt, check the
[active retrieval and continuation procedure](daymade-claude-code/prior-work-retrieval/SKILL.md#maintainer-verification).

### Local Conversation History Boundary

For missing Codex terminals, use
[terminal-session recovery](daymade-claude-code/read-codex-history/references/terminal-session-recovery.md)
to establish the original terminal owner and identify the missing sessions.
For an authorized reopening, follow that procedure's destination handoff.

For reconciliation of an already-resumed native Goal, read
[native Goal reconciliation](daymade-claude-code/continue-codex-work/references/native-goal-reconciliation.md)
directly, binding the current host thread without external-takeover preparation;
use `continue-codex-work`'s full entry and verified history receipt for external task takeover.

For in-flight CI during task takeover, follow
[current-operation reconciliation](daymade-claude-code/continue-codex-work/SKILL.md#step-3-reconcile-with-current-reality).

For input appended after an operation's current-thread request, use [read-codex-history's bounded input cursor](daymade-claude-code/read-codex-history/SKILL.md#bounded-current-thread-direct-input-cursor). That owner defines source binding and read failures; the consuming operation owns human authorization. Keep executable commands and source details in the Skill.

For conversation-backup health checks or recent unfinished-request inventories, follow
[`local-conversation-history`](daymade-claude-code/local-conversation-history/SKILL.md).
For scheduled history refresh, repeat-read investigations, or index recovery, use
[build and refresh](daymade-claude-code/read-claude-code-history/references/hybrid_history_recall.md#build-and-refresh).

For the latest Codex conversation about a topic across continuations, enter
[latest-topic discovery](daymade-claude-code/read-codex-history/SKILL.md#latest-topic-across-continuations).
For an unknown or cross-provider scope, start at the
[history router](daymade-claude-code/local-conversation-history/SKILL.md).

For remembered facts or a repeated search request, use that router's evidence
selection contract. The provider readers own original-record retrieval;
[`read-codex-history`](daymade-claude-code/read-codex-history/SKILL.md#original-tool-and-record-evidence)
owns complete Codex tool evidence, and
[`hybrid history recall`](daymade-claude-code/read-claude-code-history/references/hybrid_history_recall.md#query)
owns indexed role/phrase filters. Keep commands and source-attribution rules in
those owners rather than copying them here.

For suspected batch or controller termination, enter
[suspected termination evidence](daymade-claude-code/read-codex-history/SKILL.md#suspected-termination-evidence).

For original Claude tool calls/results from a known Session, including a named
Workflow subagent, use
[read-claude-code-history's narrow evidence entry](daymade-claude-code/read-claude-code-history/SKILL.md#original-tool-callresult-evidence).
Keep selectors, pairing, source scope and incomplete-output handling in that owner.

For a Claude/Kimi session briefing, saved-export reuse or expansion of folded runtime Skill bodies, enter
[Exact Session evidence](daymade-claude-code/read-claude-code-history/SKILL.md#exact-session-evidence).
Capture, bounded reading and snapshot freshness follow that reader's
[file-backed reading and reuse procedure](daymade-claude-code/read-claude-code-history/references/large-session-briefing.md).

For Claude history discovery without a known Session, use
[read-claude-code-history's indexed search entry](daymade-claude-code/read-claude-code-history/SKILL.md#indexed-content-search).
Keep executable examples and coverage requirements in that owner.

For Antigravity (`agy`) history and exact-session evidence, use
[Antigravity (agy)](daymade-claude-code/read-claude-code-history/SKILL.md#antigravity-agy).
To carry forward an Antigravity conversation in the current agent, use
[Take over Antigravity work](daymade-claude-code/local-conversation-history/references/antigravity-takeover.md).
When changing the takeover boundary or reader handoff, run the
[isolated takeover replay](daymade-claude-code/local-conversation-history/evals/README.md).

For Codex session inventory, launch-source interpretation or task clustering, use
[Recent inventory](daymade-claude-code/read-codex-history/SKILL.md#recent-inventory).
Edit shared reader code in `daymade-claude-code/_conversation_core/`, then run
`python3 daymade-claude-code/sync_core.py sync` and `check` before shipping;
bundled `scripts/_core/` copies are generated projections.
For Claude task-ending and cwd interpretation, enter `read-claude-code-history`
and its [local runtime and cwd contract](daymade-claude-code/read-claude-code-history/references/session_file_format.md#local-runtime-and-working-directory-evidence).
Use its [session-ending workflow](daymade-claude-code/read-claude-code-history/references/workflow_examples.md#inspect-session-endings)
for candidate selection and commands; keep the detailed rules in those owners.

### Local Agent Messaging

For local transport selection or accepted/consumed delivery interpretation, enter
[agent-message](agent-message/SKILL.md) (supersedes `peer-message`), starting with
[current-host tool discovery](agent-message/references/local-coordination.md#先发现完整工具面再选通信通道).
For independent work starts, scope changes or Fork handoff, use the
[work-entry procedure](agent-message/references/local-coordination.md#开工范围变化和退出).
For independent-session preflight and request lifecycle, follow the
[local coordination workflow](agent-message/references/local-coordination.md#原生跨会话通信).
For a native payload limit or a rejected preparation, use its
[complete-envelope preflight and recovery](agent-message/references/local-coordination.md#完整信封限制与失败收口).
Keep native-guard installation, recovery and actual-host acceptance in that workflow;
do not duplicate its parameters here. Reply lookup, transport and discovery
details belong in [the transport and receiver-evidence SOP](agent-message/references/protocol-and-discovery.md).
Enter that SOP when diagnosing delayed Codex coordination or comparing live and queued receipts.
Before a diagnostic pause, marker-only reply or no-tools request to a running session, enter
[diagnostic coordination](agent-message/references/coordination-and-learning-loop.md#诊断消息与执行隔离).
Before asking about mutable ownership or a publication window, use the
[fresh-state preflight](agent-message/references/coordination-and-learning-loop.md#51-发现别人的在制品先核实再问等一个有界窗口).
For an inbound coordination envelope, a native reply, original-input capture or a receive-integrity error, follow
[receive, reply and closure](agent-message/references/local-coordination.md#收件回信和关闭).
For a known inbound script or native coordination envelope ID in Codex, use the
[original-envelope receive recipe](agent-message/references/local-coordination.md#从-codex-入站原件接收).
If that cache does not cover the known inbound, use its
[original host-event recovery](agent-message/references/local-coordination.md#入站缓存缺失时读取原始宿主事件).
For oversized discovery responses or complete-title export, use its
[discovery-output contract](agent-message/references/protocol-and-discovery.md#发现输出的范围).
Current product availability, provenance, and inbound-control mechanics belong in
`agent-message/references/official-feature.md`; reply addressing, payload structure,
delivery-status language, what to do when you find another session's in-flight work on a
shared resource, and the verification contracts that decide what a peer assertion or a
peer denial is worth belong in
`agent-message/references/coordination-and-learning-loop.md`. Keep implementation, CLI help,
tests, and those owners aligned; README and changelog entries should point to
them instead of restating volatile protocol facts.

### Ghostty Terminal Sessions

For terminal snapshots, recovery, or finding restored tabs the user cannot see, start with
the [`ghostty-use` decision tree](ghostty-use/SKILL.md#entry-decision-tree).

After a crash or reboot, [select the archive](ghostty-use/references/restore_mechanics.md#choose-the-recovery-archive-after-an-interruption)
before following the [restore protocol](ghostty-use/references/restore_mechanics.md#the-working-protocol).
Use [Kimi for Ghostty observation](ghostty-use/SKILL.md#ghostty-interaction-channel)
and verify [history readiness](ghostty-use/references/restore_mechanics.md#verify-history-readiness-after-process-reconciliation)
before reporting restored conversations as ready to read.
For delayed startup exits, reused TTYs, or changed tab titles/order, use the restore protocol's
[empty-shell diagnosis](ghostty-use/references/restore_mechanics.md#diagnose-empty-shell-tabs-after-new-window-restore)
and [live session identity](ghostty-use/references/session_liveness.md) routes.

For one-shot helper exits or attribution of an exited terminal, enter
[helper terminals and original sessions](ghostty-use/SKILL.md#one-shot-helper-terminals-and-original-sessions).

### Codex Startup and Entry Identity

Before a Codex startup diagnosis or a build/resume/recovery claim, follow
[entry identity](daymade-codex/local-codex/references/entry-identity.md).
That SOP owns the shell/executable binding and the limits of identity evidence.

For Codex model-request failures, including `400 Bad Request`, enter
[model-request diagnostics](daymade-codex/local-codex/references/model-request-diagnostics.md).

For `-c` suppression of MCP servers and external plugins in headless `codex exec` or `codex exec resume`, follow [local-codex headless overrides](daymade-codex/local-codex/SKILL.md#suppress-mcp-servers-and-external-plugins-in-headless-runs).
For safe direct `~/.codex/` config reads, follow [local-codex safety notes](daymade-codex/local-codex/SKILL.md#safety-notes).

For a local Codex upgrade or a cached standalone install blocked on release metadata, enter the
[coordinated CLI and App Server procedure](daymade-codex/local-codex/references/shared-daemon-maintenance.md#upgrade-the-cli-and-shared-app-server-together).
For native updater eligibility or an authorized shared backend restart, enter
[shared daemon maintenance](daymade-codex/local-codex/references/shared-daemon-maintenance.md).

### Codex Quota and Account Checks

For selected-site Cookie copying between local profiles of the same macOS Chrome,
enter [cookie-copy](cookie-copy/SKILL.md). For its quota-query caller, follow
[Tibo's Cookie Copy handoff](tibo-reset-codex/references/browser-session-migration.md).

For stopping a Tibo monitor or ending reset tracking, enter the
[host lifecycle route](tibo-reset-codex/SKILL.md#停用监控先走宿主操作).

For Codex reset announcements or account quota questions, enter
[tibo-reset-codex](tibo-reset-codex/SKILL.md). Follow its
[account usage SOP](tibo-reset-codex/references/account-usage.md) before authentication,
per-account queries, saving a live reading, adjacent-reset attribution or browser restoration.
For unused quota, reset gains or avoidable waste, follow
[waste and added capacity](tibo-reset-codex/references/account-usage.md#浪费与新增容量).
For spending banked resets before renewal or a plan downgrade, enter
[renewal planning](tibo-reset-codex/references/account-usage.md#续费前使用备用重置).
Treat
[query_usage.py](tibo-reset-codex/scripts/query_usage.py) as the executable authority
for query parameters, supported response fields and exit behavior;
[reset_attribution.py](tibo-reset-codex/scripts/reset_attribution.py) owns mechanical
claim/evidence attribution and `claim_gate`. For local
snapshot reconstruction, [scan_rollouts.py](tibo-reset-codex/scripts/scan_rollouts.py)
owns candidate output. An unfulfilled
reset promise or missing execution signal enters the Skill's
[monitoring and stop contract](tibo-reset-codex/SKILL.md#监测轮从信息到可行动信号) and
[output contract](tibo-reset-codex/SKILL.md#输出合同先给结论再交代边界).
For a missed reset notification, enter its
[notification-chain diagnosis](tibo-reset-codex/SKILL.md#已有监测与通知链诊断).
Before interpreting tracker timestamps, Yes/No labels or mixed X reply results,
follow [signal readings](tibo-reset-codex/references/signal-readings.md).
For recurring community queries, follow
[community increments](tibo-reset-codex/references/forecast-feedback.md#社区增量读取);
when preparing the next monitor invocation, follow
[handoff carry-forward](tibo-reset-codex/references/forecast-feedback.md#交接结转).
[Next-reset forecast](tibo-reset-codex/references/next-reset-forecast.md) owns
date judgments. Before paged journal reads, original lookup, handoff correction,
or recording, reviewing or withdrawing a forecast, load
[forecast feedback](tibo-reset-codex/references/forecast-feedback.md), with
[forecast_log.py](tibo-reset-codex/scripts/forecast_log.py) as the executable
authority for CLI and local journal layout. Keep detailed commands and changing
account or forecast state out of this file.

For Google Antigravity quota reset announcements, teasers, or Gemini vs. 3P pool
scope checks, enter [varun-reset-antigravity](varun-reset-antigravity/SKILL.md).
Treat [query_antigravity_usage.py](varun-reset-antigravity/scripts/query_antigravity_usage.py),
[reset_attribution.py](varun-reset-antigravity/scripts/reset_attribution.py), and
[forecast_log.py](varun-reset-antigravity/scripts/forecast_log.py) as the executable
authorities for live dual-pool readings, mechanical claim gating, and the local
forecast/finding ledger; follow [quota mechanics and attribution](varun-reset-antigravity/references/quota-mechanics-and-attribution.md)
and [forecast feedback](varun-reset-antigravity/references/forecast-feedback.md) for
pool attribution and append-only ledger rules. Keep detailed commands and changing
account or forecast state out of this file.

### Subscription Quota Calibration

For Antigravity or Codex subscription dollar calibration and lockout forensics, enter [ai-quota-calibrator](ai-quota-calibrator/SKILL.md) and use [calibrate_quota.py](ai-quota-calibrator/scripts/calibrate_quota.py) as the executable authority.
Use [window alignment](ai-quota-calibrator/references/methodology.md#7-window-alignment--mixed-model-hours) to distinguish a rolling-window opening from prior-window expiry or unlock.

### WeCom Send Boundary

WeCom sender skills must read an explicit target class. `self` may send to the
user's own delivery channel without authorization; `others` requires the exact
label and message at a human confirmation gate. Unknown target identity fails
fast. Automatic self delivery also requires the config-bound sender path and
digest; a matching basename is not identity. A pending item is not a delivery
receipt, and an automatic outbox path gets one non-retrying HTTP attempt.
Reviewed historical unknown/interrupted receipt reconciliation enters the
[notification reconciliation contract](setup-notifications-via-wecom/references/historical-unknown-reconciliation.md).

### Testing Skills Locally

For provider-pin changes or headless Claude permission/result failures, follow
[headless profile verification](daymade-claude-code/claude-switch-models-setup/references/headless-verification.md).

For affected executable entries before release and after source synchronization,
follow [source location and activation](daymade-skill/skill-creator/references/source-location-and-activation.md).

For installed-Skill and fresh-host acceptance, enter
[skill-governance](daymade-skill/skill-governance/SKILL.md).

For maintainer source-backed activation, source-watcher deployment, or authorized plugin-to-personal
Skill conversion, follow
[Local Source Sync Architecture](daymade-claude-code/claude-switch-models-setup/references/local-source-sync-architecture.md).
For published-content adoption into a live canonical checkout with WIP, use its
[adoption procedure](daymade-claude-code/claude-switch-models-setup/references/local-source-sync-architecture.md#adopt-published-content-into-a-canonical-checkout-with-wip); ordinary dry-run/apply does not replace host-scoped identity, writer handoff, backup/atomic-write or pre-apply drift controls. If HEAD must advance, use the guarded reconciliation route instead.
For shared-helper or required-launch preparation changes, use its
[fixture verification route](daymade-claude-code/claude-switch-models-setup/references/local-source-sync-architecture.md#verification-checklist).
Intentional same-name source variants follow that owner's
[explicit source preferences](daymade-claude-code/claude-switch-models-setup/references/local-source-sync-architecture.md#explicit-source-preferences).
For Skill authoring in an approved independent Fleet clone, follow the
[leased-authoring owner procedure](daymade-claude-code/claude-switch-models-setup/references/local-source-sync-architecture.md#leased-fleet-authoring-clones).

For requested local availability, follow
[source-backed activation and consumed-bundle readback](daymade-skill/skill-governance/references/skill-surface-governance.md#5-reconcile-source-backed-activation)
and the [fresh-host delivery gate](daymade-skill/skill-governance/references/skill-surface-governance.md#14-verify-a-newly-registered-skill).
When renaming a Skill while keeping a compatibility shim, follow
[marketplace-dev's compatibility-shim checklist](daymade-claude-code/marketplace-dev/references/suite_consolidation_workflow.md#renaming-a-skill-while-keeping-a-compatibility-shim)
for source, README, and cross-repo drift, then reconcile multi-host hook deduplication via
[skill-governance §8](daymade-skill/skill-governance/references/skill-surface-governance.md#reconcile-a-compatibility-alias-skill-rename).
Before upgrading a profile launcher or source-sync daemon linked to a pinned
plugin copy, follow the
[pin-update workflow](daymade-claude-code/claude-switch-models-setup/references/troubleshooting.md#advance-the-pin).
For a named-target availability verdict, use the
[target-verdict procedure](daymade-skill/skill-governance/references/skill-surface-governance.md#named-target-verdict).

The syncer's managed marketplace identities, conventional checkout candidates,
and generated watch paths are owned by `sync-local-skill-sources.py`; derive them
from its constants/functions and `--print-watch-paths` output instead of copying
their current members or counts into instructions or references.

For Claude Code context-window setting changes, keep the executable configuration and
[context request probe](daymade-claude-code/claude-switch-models-setup/references/context-window-config.md)
aligned. That reference owns the request fields and probe commands.

For Codex context inspection, threshold-only changes or full expansion, follow
[the Codex context workflow](daymade-codex/codex-1m-context-window-setup/SKILL.md#route-the-request).

In Claude Code, use `/plugin ...` slash commands. In your terminal, use `claude plugin ...`.

### Source Location Guard for Skill Creation and Edits

Load [skill-creator](daymade-skill/skill-creator/SKILL.md) and follow its canonical
source preflight before the first write. Its shared source-contract checker owns
repository identity, marketplace registration and project-local placement; use
[skill-governance](daymade-skill/skill-governance/SKILL.md) for installation and
fresh-host readback. Keep source, installed entry and private review archive distinct.
A registered marketplace source does not prove the installed copy or current host advanced;
follow the consumed-file checks in that governance reference before claiming activation.

After committing, run `scripts/ci/validate_changed_skills.sh origin/main`; it checks
the committed diff. A repository-level plugin validation does not replace per-Skill
validation.

### Repository Environment Repair

For repository startup failures or dependency/environment repairs, enter
[auto-repo-setup](auto-repo-setup/SKILL.md) and select its Environment repair workflow.
Keep runtime identification, update steps and consumer verification in that owner.

### Git Operations

For document-ingestion reviews and authorized small maintainer repairs, enter
[github-review-pr](github-review-pr/SKILL.md) and its
[small-repair workflow](github-review-pr/references/remediation_and_landing.md#expose-an-authorized-small-repair).
Before selecting an environment for an authorized repair, follow its
[carrier and source-owner selection](github-review-pr/SKILL.md#2-fetch-the-exact-objects-without-touching-the-users-worktree).
For cross-runtime staged-content validation or isolated task-copy setup, enter
[auto-repo-setup's Git safety reference](auto-repo-setup/references/git_safety.md).
Before choosing a task checkout's storage location, follow its
[isolated checkout preparation](auto-repo-setup/references/git_safety.md#isolated-checkout-preparation).
For a new authorized sparse worktree or an index/scope check, enter
[sparse preparation](git-safety-net/references/prevention_practices.md#initialize-an-authorized-sparse-worktree).

For already-authorized delivery in a shared checkout, enter
[auto-repo-setup's scoped delivery route](auto-repo-setup/references/git_safety.md#authorized-shared-checkout-delivery).
For staged-set inspection, deletions or entries outside this task, follow
[commit-scope hygiene](git-safety-net/references/prevention_practices.md#commit-scope-hygiene-dont-sweep-unrelated-staged-work).

For inbound coordination during delivery or closeout, use
[agent-message's receiving route](agent-message/SKILL.md#收到-peer-消息先分流再核前提).

For first-push route selection, branch publication or PR creation, enter
[publication preparation](github-ops/references/pr_operations.md#basic-pr-creation).
Before sending the candidate, follow
[candidate merge-tree preflight](github-ops/references/pr_operations.md#preflight-the-candidate-merge-tree).

For repository recovery, a divergent local `main`, or convergence under concurrent work, enter
[git-safety-net's Outcome contract](git-safety-net/SKILL.md#outcome-contract--keep-the-safety-net-subordinate-to-the-users-job).
For branch or ref retirement, follow
[Preservation before retirement](git-safety-net/references/merge_verification.md#preservation-before-retirement).
For unmerged historical branches or dirty worktrees, require per-item disposition under
[Mode E](git-safety-net/SKILL.md#mode-e--retire-worktrees-stashes-and-branches-safely)
instead of packing unresolved work into a catch-all offline backup.
Follow its **Evidence rebind before apply** procedure if evidence or source identity
drifts before an authorized recovery-artifact deletion.
For live or scheduled runtime WIP, follow
[staged runtime WIP landing](git-safety-net/references/merge_verification.md#production-runtime-wip--land-in-batches-before-touching-the-runtime-original);
for offsite backup claims, follow
[Offsite backup acceptance](git-safety-net/references/recovery_playbook.md#offsite-backup-acceptance).
For consolidating completed-task evidence, enter
[task evidence closeout](daymade-macos/macos-cleaner/references/task-evidence-closeout.md).
For stash export or independent recovery, follow the
[stash recovery procedure](git-safety-net/references/recovery_playbook.md#export-and-recover-selected-stashes).
For convergence closeout, follow
[content delivery and resource verification](git-safety-net/references/merge_verification.md#5-prove-the-user-visible-terminal-state).
When work survives only in a backup, use the
[recovery-copy and report-delivery procedure](git-safety-net/references/merge_verification.md#6-retire-task-owned-temporary-recovery-artifacts).
For a failed fast-forward, a partly synchronized checkout, or a shared-checkout sync blocked by dirty or diverged state, use its
[guarded checkout recovery procedure](git-safety-net/references/prevention_practices.md#guarded-checkout-recovery).
For local snapshot failures involving an index lock or commit-hook refusal, use its
[snapshot recovery procedure](git-safety-net/references/recovery_playbook.md#blocked-local-snapshots).
For missing LFS media or unexpected cache growth, start with the
[read-only LFS audit](git-safety-net/references/recovery_playbook.md#a-missing-working-tree-file-may-be-an-unmaterialized-lfs-object)
before inspecting the worktree. For disk attribution, cache cleanup or recovery, follow the
[Git LFS object cache procedure](daymade-macos/macos-cleaner/references/cleanup_targets.md#git-lfs-object-caches-gitlfsobjects).
After archiving a hydrated LFS working copy, use [pointer-only retirement](git-safety-net/references/recovery_playbook.md#retire-a-hydrated-lfs-copy-to-pointers) before replacing local files.
For Tibo's application retry and acceptance, follow
[the forecast journal owner](tibo-reset-codex/references/forecast-feedback.md#快照诊断与显式恢复).
For inherited upload restrictions, source paths hidden by ignore rules, or selected/delegated
classification batches, read its
[convergence authority and source-inventory procedure](git-safety-net/references/merge_verification.md#1-freeze-the-outcome-and-the-first-ref-snapshot).

For GitHub-hosted state — PRs, issues, Actions, repository or organization settings, permissions,
and API/UI mutations — enter [github-ops](github-ops/SKILL.md).
Before cloning repositories or making source-preservation or rescue copies, follow its
[copy-purpose destination route](github-ops/references/repository_operations.md#match-copy-purpose-to-the-local-destination).
For repository copies across GitHub accounts, use its
[multi-account copy and sync procedure](github-ops/references/multi_account_repository_sync.md).
For reauthentication during an authorized operation, use its
[named-write authentication procedure](github-ops/SKILL.md#8-authenticate-only-for-the-named-write).
For upstream contributions and desktop E2E acceptance, enter
[github-contributor](github-contributor/SKILL.md) and its
[quality/E2E workflow](github-contributor/references/phase3_quality_gates_and_e2e.md).
For an explicitly requested independent evaluation of your own contribution,
follow the contributor entry's route to [github-review-pr](github-review-pr/SKILL.md).
For behavioral changes and review-led repairs, the review Skill's
[impact procedure](github-review-pr/references/behavioral-impact-review.md) owns
consumer tracing, preservation evidence and finding closure.
Before expensive checks on a concurrently edited base, when release logs conflict,
or when local entries block post-merge synchronization, follow
[publication coordination](github-ops/references/pr_operations.md#coordinate-publication-before-expensive-checks).
Before diagnosing conflicts or differing local and hosted merge results, use its
[fresh-base verification](github-ops/references/pr_operations.md#fresh-base-verification).
When the same verified objects still yield different local and hosted results, use
[the merge-semantics diagnostic](github-review-pr/SKILL.md#when-local-and-hosted-merge-results-disagree).
When individual approvals disagree with effective merge requirements, use
[the landing diagnosis](github-review-pr/references/remediation_and_landing.md#merge-with-the-reviewed-head-guard).
For archive/ingestion repair publication, enter
[the repair and publication preflight](github-review-pr/references/remediation_and_landing.md#prepare-an-isolated-repair-environment).
To check whether the reviewed PR head can land, use the
[read-only landing preflight](github-ops/references/pr_operations.md#landing-preflight).
For direct, queued or separately authorized bypass merges, disclosed CI setup failures,
refusal diagnosis and landed-rule readback,
follow the [checked-merge workflow](github-ops/references/pr_operations.md#merging-prs).
For hosted-state writes through `gh`, follow its
[identity, host and target binding](github-ops/SKILL.md#2-bind-identity-host-and-target)
before using an operation recipe. For historical account or connector attribution,
use the [identity-source contract](tibo-reset-codex/references/account-usage.md#区分身份来源与观察时刻).

For closing an unmerged PR, retiring its head, merge-adjacent cleanup failures
or a strict up-to-date refusal, follow
[the branch retirement workflow](github-ops/references/pr_operations.md#converging-parallel-prs-and-retiring-remote-branches).
For sensitive publication residuals, first enter `github-sensitive-data-cleanup`'s
[surface selection](github-sensitive-data-cleanup/SKILL.md#step-05-bind-each-exposed-surface);
approved PR body revision removal follows `github-ops`'s
[edit-history cleanup](github-ops/references/pr_operations.md#pr-body-edit-history-cleanup).
Keep detailed procedures and completion limits in those owners.

### Local `main` Is a Read-Only Mirror

Squash-merged PRs rewrite commits under new SHAs, so every direct commit to
local `main` guarantees divergence the moment its PR merges. These rules keep
`main` clean:

Before pushing shipped Skill changes, follow
[skill release readiness](daymade-skill/skill-creator/references/release-readiness.md).
The existing pre-push entry checks committed current-review evidence for the exact head.
For releases that include local availability, follow the
[installation target preflight](daymade-skill/skill-creator/references/release-readiness.md#preflight-the-local-installation-target)
and [local adoption](daymade-skill/skill-creator/references/release-readiness.md#post-publication-local-adoption).

`.githooks/pre-commit` and `.githooks/pre-push` dispatch to
`scripts/git-mainline-guard.mjs`, which rejects direct local-main work and stale
marketplace manifests or reused plugin versions against current main. The
shared PII delegate's runtime, deadline and recovery procedure live in
[repository PII dispatch](references/ci-operations.md#repository-pii-dispatch).
The public PII stage is fail-closed: missing guard/runtime, repository-controlled
runtime paths or incomplete worktree evidence block the push. Activate this
repository **from the canonical primary main checkout** with
`git config core.hooksPath "$(pwd -P)/.githooks"`. The absolute path matters:
`core.hooksPath` is shared by linked worktrees, so a relative path would let a
stale feature worktree select its own stale dispatcher. CI and the GitHub main
ruleset independently enforce version progression on PRs; private review
evidence is checked locally by pre-push, as defined in the linked release SOP.
When initializing a sparse linked worktree (`git_prepare_sparse_worktree.py init`)
in this repository, include the hook-closure paths (`scripts`, `.githooks`, and
`daymade-skill/skill-creator`, plus `CHANGELOG.md` and `.claude-plugin/marketplace.json`
when bumping plugins) so native `pre-commit` and `pre-push` hooks execute without
missing-module errors.

Push through the remote name so the repository guard can refresh current main.
For per-invocation HTTPS transport without changing shared remote configuration,
follow [the named-remote transport SOP](references/git-publication-transport.md).

1. **Never commit directly to local `main`.** All work starts on a feature
   branch (`git checkout -b <topic>`), ships via PR, and lands by squash merge.
2. **After every merge, read the current branch before updating the checkout.**
   If already on `main`, pull with `--ff-only` without another checkout. If the
   shared checkout is on another session's branch, coordinate before moving it.
   A failed pull is not proof of local-main commits: inspect its error and compare
   the local and remote refs to distinguish divergence, changed files, and a
   failed remote read. Do not merge or force-push `main` to bypass a refusal.
3. **If switching your own feature checkout to `main` is refused** ("local
   changes would be overwritten"): this is not
   automatically the divergence case above. Check whether local `main` is
   merely **stale** (nobody committed to it, it just never got its ref
   updated after a previous merge) before assuming divergence — `git diff
   HEAD origin/main -- <the-file>` from your feature branch; empty output
   means your branch's committed content already matches `origin/main`
   exactly, and the checkout conflict is purely local `main`'s ref being
   behind. Fix without touching the working tree or any other session's
   uncommitted changes: `git fetch origin main:main` (updates the ref
   directly, no checkout needed), then retry `git checkout main`. Only fall
   through to the divergence procedure below if the diff is non-empty.

4. **Treat `pull --ff-only` as a whole transaction, not a per-file one.** It
   refuses when *any* file it would update carries local modifications — and
   that file may belong to another session and be untouched by your branch.
   One peer's uncommitted file therefore blocks the update of every other file
   in the same pull, which is how a shared checkout stays behind `origin/main`
   while every signal you checked still looks fine. Before assuming
   divergence, list what the pull would touch and check each path:
   `git diff --name-only main origin/main`, then
   `git status --porcelain=v1 -- <that-path>`. When the blocking file is not
   yours and is still being written, leave it alone and report the baseline
   SHA, who was asked, and that the ff is still outstanding — do not stash,
   `checkout --`, or `restore` it.

For an already-authorized task with declared scoped tools, use the scoped delivery
route above before treating another writer's unrelated changes as a reason to
leave the task waiting. This does not permit overwriting that writer's files or
claiming the whole checkout is current.

For named linked-worktree retirement, including a materialized Git LFS file, follow the
[worktree retirement procedure](git-safety-net/references/merge_verification.md#worktree-retirement--prove-the-checkout-is-disposable-before-removal)
for preparation, recovery and current-state verification.
If local Skill release receipts reference the review checkout being retired, first use
[review archive relocation](daymade-skill/skill-creator/references/release-readiness.md#retire-a-temporary-review-checkout),
then resume the worktree retirement procedure.
When current content differs from an older published review, use the
[historical publication example](git-safety-net/references/merge_verification.md#worked-example--old-review-content-landed-through-another-ref)
before deciding supersession.
Resolving conflicts toward upstream can erase the very delta being checked;
an empty result after that resolution does not prove it shipped.

## Skill Writing Requirements

### Writing Style

Use **imperative/infinitive form** (verb-first instructions) throughout all skill content:
- ✅ "Extract files from a repomix file using the bundled script"
- ❌ "You should extract files from a repomix file"

### YAML Frontmatter Requirements

Every SKILL.md must include:
```yaml
---
name: skill-name
description: Clear description with activation triggers. This skill should be used when...
---
```

### Privacy and Path Guidelines (Enforced by Pre-commit Hook)

Skills for public distribution must NOT contain:
- Absolute paths to user directories (`/home/username/`, `/Users/username/`)
- Personal usernames, company names, product names
- Phone numbers, personal email addresses
- OneDrive paths or environment-specific absolute paths
- Use relative paths within skill bundle or standard placeholders (`<workspace>/`, `<user_id>`)

**Defense layers:**
1. **CLAUDE.md rules** (this section) — Claude avoids generating sensitive content
2. **Global PII Guard pre-commit hook** (`~/scripts/git-pii-guard/pre-commit`) — blocks staged PII/secrets and generated/local artifact paths
3. **Global PII Guard pre-push hook** (`~/scripts/git-pii-guard/pre-push`) — scans commits about to be pushed, catching bad local history before it hits GitHub
4. **gitleaks** (`.gitleaks.toml`) — deep scan with custom rules for this repo
5. **AI semantic read-through** — Before publishing, review skill contents, Git branch names, commit messages, and PR titles and descriptions using the [sanitization checklist](./daymade-skill/skill-creator/references/sanitization_checklist.md#checklist-before-completion).

Most repositories enable PII Guard via `~/scripts/git-pii-guard/manage.sh enable <repo-path>`. This repository instead points `core.hooksPath` at the canonical primary checkout's absolute `.githooks` directory: its versioned dispatchers run the repository mainline guard and then require an external shared PII guard and publication runtime. Missing dependencies block the push; they do not degrade to a mainline-only success.
For repo-specific additions:
- `.pii-patterns` — extra content regexes
- `.pii-path-patterns` — extra forbidden path regexes
- `.pii-allowpaths` — explicit path allowlist exceptions
- `.pre-commit-config.yaml` — optional repo-local runner that wires `pre-commit` framework to the same path/content rules for contributors who prefer managed hooks
If it fires, fix the issue — do NOT use `--no-verify` to bypass.

### Content Organization

- Size SKILL.md by information density, not a line-count target
- Move detailed documentation to `references/` files
- Avoid duplication between SKILL.md and references
- Keep `tunnel-doctor` environment-neutral: it may teach discovery and presence checks, but exact private node labels, billing identities, endpoints, credentials, and current chain state remain in the owning private configuration/Skill and must not be copied into this public repository.
- For kimi-cu desktop input and recovery, enter [desktop automation](kimi-use/references/kimi-cu-desktop-automation.md). For discovery that succeeds but actual desktop reads fail, enter [window and AX recovery](kimi-use/references/kimi-cu-desktop-automation.md#窗口与-ax-树恢复); for macOS display-sleep screen lock (`ax_error: -25201`) and lock-screen background browser URL handoff, enter [lock-screen AX recovery](kimi-use/references/kimi-cu-desktop-automation.md#锁屏态-ax-失效-25201与无前台接管边界). For mailbox operations, enter [scoped cleanup and readback](kimi-use/references/kimi-cu-desktop-automation.md#批量清理邮件). For Kimi.app mode and driver setup, enter [driving Kimi.app](kimi-use/references/driving-kimi-app.md). Network-path diagnosis remains with [tunnel-doctor](tunnel-doctor/SKILL.md).
- Scripts must be executable with proper shebangs
- All bundled resources must be referenced in SKILL.md

## Marketplace Configuration

For marketplace metadata changes, use the [repository checker](scripts/ci/check_marketplace.py) and its [regression cases](scripts/ci/test_check_marketplace.py); the executable check sequence is in [CI](.github/workflows/ci.yml).
For pure-stdlib active skill scripts (without `requires-python` >= 3.10 in `pyproject.toml` or PEP 723 metadata), maintain macOS `/usr/bin/python3` (3.9) compatibility (`from __future__ import annotations`, no runtime `isinstance(..., X | Y)`, no `match`/`case`) verified by [check_python39_stdlib_compat.py](scripts/ci/check_python39_stdlib_compat.py) and [test_check_python39_stdlib_compat.py](scripts/ci/test_check_python39_stdlib_compat.py) in [CI](.github/workflows/ci.yml); pre-existing exceptions live only in `LEGACY_ALLOWLIST` inside that checker (shrink-only).

The marketplace is configured in `.claude-plugin/marketplace.json`:
- Contains plugin entries: single-skill plugins point `source` directly at the skill directory (no `skills` field); any plugin entry with a non-empty `skills` array is a suite and uses those relative paths for multi-skill routing
- **All suite plugins are suite-only.** Derive the current suite set from non-empty `plugins[].skills`; do not maintain another name list here. Users install the suite and invoke members as `<suite>:<skill>`. When adding a member, update only the suite entry's `skills` array — do NOT create a parallel standalone plugin entry.

### Versioning Architecture

1. **Marketplace Version** (`.claude-plugin/marketplace.json` → `metadata.version`)
   - Tracks the marketplace catalog as a whole
   - Bump when: Adding/removing skills, adding/removing suite plugins, major marketplace restructuring
   - Semantic versioning: MAJOR.MINOR.PATCH

2. [Plugin release identity](daymade-skill/skill-creator/references/publishing-and-packaging.md#step-8-update-marketplace)

### ⚠️ Updating Existing Skills (MANDATORY)

Use [skill-creator](daymade-skill/skill-creator/SKILL.md) to classify the change and
[packaging_policy.py](daymade-skill/skill-creator/scripts/packaging_policy.py) to
decide which changed files ship. Do not infer a separate member version from its directory.

For pre-commit release progression, use the existing
[version checker](scripts/ci/check_version_progression.py) through the
[mainline guard](scripts/git-mainline-guard.mjs). That checker owns registered-plugin
mapping and version-increment eligibility; package exclusion alone is not a version
exemption. Select shipped-change review eligibility through
[release readiness](daymade-skill/skill-creator/references/release-readiness.md).

**Read the baseline version from an immutable ref, never from the working tree.**
A shared checkout's `marketplace.json` may already carry another session's staged
or saved version bump; that working copy cannot establish the baseline.

Diagnose CI version comparisons through the
[workflow's event-pair contract](.github/workflows/ci.yml). For source review,
branch merge admission or snapshot/tag publication, follow
[release readiness](daymade-skill/skill-creator/references/release-readiness.md).

First-ship quick reference (all enforced mechanically, in this order): `main` is a
read-only runtime mirror — commit on a feature branch and land via PR; a content
change needs a `marketplace.json` version bump plus a `CHANGELOG.md` entry naming
the plugin and the shipped version (the guard prints an example format; arrow
endpoints are validated when present, not required); `push`
needs a release receipt for the exact head from `release_readiness.py attest`,
whose `--skill-path` values are repository-relative.

## Available Skills

Current plugin names, versions, sources, and suite membership are defined only
in `.claude-plugin/marketplace.json`. Use README.md / README.zh-CN.md for the
human-readable capability guide; do not maintain another numbered Skill snapshot
in this model-loaded file.

## YouTube Downloader SOP (Internal)

See [youtube-downloader/references/internal-sop.md](./youtube-downloader/references/internal-sop.md) for yt-dlp troubleshooting steps (PO tokens, proxy, cookies, etc.).

## Python Development

All Python scripts in this repository:
- Use Python 3.10+ syntax
- Include shebang: `#!/usr/bin/env python3`
- Are executable (chmod +x)
- Have no external dependencies or document them clearly
- Follow PEP 8 style guidelines

## Quality Standards

For public first-use instructions, follow [QUICKSTART.md](QUICKSTART.md) or
[QUICKSTART.zh-CN.md](QUICKSTART.zh-CN.md). For reporter environment fields, use
the [bug report template](.github/ISSUE_TEMPLATE/bug_report.md) rather than copying
a Skill list or assuming the reporter's host.

For a blocked packaging attempt, follow the
[packaging recovery procedure](daymade-skill/skill-creator/references/publishing-and-packaging.md#step-7-packaging-a-skill).

For changes to scripts, importable API contracts, configuration, or operating procedures, use
[docs-cleaner](daymade-docs/docs-cleaner/SKILL.md) for scoped documentation delivery:
resolve implementation intent and authorization before updating the owning SOP,
and validate the delivered command examples. Keep detailed governance in that Skill.
For tracked path moves or deletions, follow the
[final-tree reference check](references/ci-operations.md#deleted-target-markdown-links).
For outbound link-check diagnostics, follow its
[reader-host interpretation](daymade-docs/docs-cleaner/SKILL.md#updating-references-to-a-file-you-moved-or-deleted).
After moving a procedure or renaming an anchor, use its
[delivery-entry replay](daymade-docs/docs-cleaner/references/delivery-entry-replay.md)
against the consuming instruction-file entry.
When a changed workflow affects stable rules or entry routes, update this file's
rules and indices; retain implementation values and detailed procedures in their SSOT.

Before submitting or modifying skills:
- Valid YAML frontmatter with required fields
- Description includes clear activation triggers
- All referenced files exist
- Scripts are executable and tested
- No absolute paths or user-specific information
- Comprehensive documentation
- No TODOs or placeholders

## Adding a New Skill to Marketplace

Follow [Adding a New Skill to Marketplace](references/new-skill-guide.md) for
registration, README updates, documentation alignment, validation, and publication.
Apply **Quality Standards** above to this file's affected stable rules and routes.
Use the existing suite identity when adding a member; do not introduce a parallel
standalone plugin.
The local-availability gate under **Testing Skills Locally** applies when local
use is part of the requested delivery.

## Chinese User Support

For Chinese users having API access issues, recommend [CC-Switch](https://github.com/farion1231/cc-switch):
- Manages Claude Code API provider configurations
- Supports DeepSeek, Qwen, GLM, and other Chinese AI providers
- Tests endpoint response times to find fastest provider
- Cross-platform (Windows, macOS, Linux)

See README.md section "🇨🇳 中文用户指南" for details.

## Handling Third-Party Marketplace Promotion Requests

Decline all third-party marketplace promotion requests. For policy, response template, and precedents, see [references/promotion-policy.md](./references/promotion-policy.md).

## External Contributor PRs (Curation Policy)

Use [CONTRIBUTING.md](./CONTRIBUTING.md) for contribution eligibility and
maintainer bookkeeping. Require user authorization for each external PR write
and follow [the operation-specific gates](github-review-pr/references/remediation_and_landing.md#interpret-authorization-narrowly).
In personal-maintainer mode, apply
[the landing authority rules](github-review-pr/references/personal_maintainer_context.md#resolve-landing-authority).

## Best Practices Reference

Always consult Anthropic's skill authoring best practices before creating or updating skills:
https://docs.claude.com/en/docs/agents-and-tools/agent-skills/best-practices.md

An application's project-level health-check Skill owns its concrete audit facets; keep project
hostnames, variable lists and rollout commands with that owner.

## Plugin and Skill Architecture

For full architecture documentation (core concepts, installation flow, data flow, common misconceptions, best practices), see [references/plugin-architecture.md](./references/plugin-architecture.md).

## Plugin and Skill Troubleshooting

For systematic debugging steps (common errors, debugging process, pitfalls, real-world examples), see [references/plugin-troubleshooting.md](./references/plugin-troubleshooting.md).

For maintainer source/install/catalog drift, use **Testing Skills Locally** above.
Identify the failing layer before updating a marketplace or reinstalling a plugin.

## Cloudflare mail operations

For Pages custom-hostname failures or signed delegation moves, enter [Cloudflare Troubleshooting](cloudflare-troubleshooting/SKILL.md) and its [custom-domain procedure](cloudflare-troubleshooting/references/pages-custom-domain.md). For a failure confined to one recently moved hostname, [Tunnel Doctor](tunnel-doctor/SKILL.md) selects its local-path comparison; keep mutation authority and recovery with the selected owner.

For domain forwarding diagnosis, use [Email Routing](cloudflare-troubleshooting/references/email-routing.md) through the owning Cloudflare Skill. Keep its endpoint sequence and delivery evidence contract in that reference.
