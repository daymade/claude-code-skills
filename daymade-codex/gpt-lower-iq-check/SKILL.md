---
name: gpt-lower-iq-check
description: >-
  Diagnoses suspected GPT quality regressions using matched comparisons. Use when
  GPT or Codex seems worse, a model fallback or switch is suspected, or a long
  conversation performs worse than a fresh session. Tests requested-model
  behavior and inherited context separately. 适用于 GPT 降智、疑似换模、长会话表现变差。
---

# gpt-lower-IQ-check

Record three observations independently. Read the model label, reasoning effort
and service tier shown or requested by the client. Record the served model only
when provider evidence ties it to the measured turn. Measure task performance
against a frozen rubric. Treat model self-identification as a generated answer.

## Bind the test

1. Select the comparison that answers the complaint. Use A for suspected fallback
   or a difference between model requests. Use B for a specific conversation that
   seems worse than a fresh session. Run both independently if both questions matter.
2. Verify the authorized account and client/version through their supported
   controls. Read back the requested model, effort and tier for each arm. Bind B
   to the exact original conversation and checkpoint before running. Record
   unavailable values as `unknown`.
3. Use the already-authorized account and existing allowance. Keep credentials
   inside the existing client. Stop if proceeding needs new spend, a new sign-in
   or another account without explicit authorization. Use the existing client or
   account owner to resolve a missing prerequisite and read it back before resuming.
   If a required control remains unverified, report the comparison as inconclusive.
4. Choose a task that could expose the reported failure. Freeze the prompts,
   answer key, format rules, scoring, expected healthy range and meaningful
   difference. Record how abstentions affect scoring. Keep the key and previous
   answers outside the tested sessions. Score answers without arm labels when feasible.

## Plan and count pairs

1. Assign each planned pair an ID and order. Freeze the attempt budget, minimum
   number of valid pairs, required coverage by order and permitted retries. For
   B, require valid pairs in both inherited-first and fresh-first order for a
   comparative verdict. If the original state supports only one pair, report
   that pair as a limited observation.
2. Admit a pair to score comparison only when both arms meet the experiment's
   controls, finish and can be evaluated under the frozen rules. A completed
   wrong answer, format error or `UNKNOWN` can still be scored under those rules.
   Keep both records when either arm is truncated, contaminated or otherwise
   invalid. Exclude the whole pair from paired scoring. If repeating a pair,
   repeat both arms under the planned order and retain the original attempts.
3. Before interpreting scores, check the frozen minimum and order coverage and
   check for invalid attempts concentrated in one arm or order. Treat the score
   comparison as inconclusive when it misses coverage or one-sided failures
   could change the verdict. For example, two perfect pairs and two target-only
   truncations leave target quality inconclusive and show a completion gap.
   Report completed/attempted for each arm, along with valid/planned pairs,
   exclusions by arm and order, and any observed score differences.

## Verify the context available to each arm

- **Isolation in A and B.** Identify channels that can supply prior material:
  project or workspace history, saved memory, cross-chat retrieval, attached
  files and shared instructions. Use the client's supported settings and turn
  records to verify that previous trial prompts, answers and inherited history
  cannot enter a fresh arm. Keep intended common instructions matched. Use a
  session outside shared project history or a mode verified to isolate it,
  provided that effort, tier and other required settings still match. Check
  each arm for extra context. A new transcript and an empty tool log alone
  leave isolation unverified. For example, same-project chats may reference
  each other. [ChatGPT project memory](https://help.openai.com/en/articles/10169521-projects-in-chatgpt)
- **Inheritance in B.** Bind the original conversation, source checkpoint and
  fork parent using the client's supported records. Before scoring, identify
  which prior facts or instructions must carry forward. Verify them in the
  actual test-turn input or a supported turn record that attests to their
  inclusion. A fork receipt or a visible copy of the transcript establishes
  lineage or display. It leaves test-turn inclusion unverified on its own.
- **Compaction in B.** Check the client's turn-level compaction evidence and
  whether it preserves the context under test. Record `unknown` when the host
  does not expose a status. If compaction changed that history, or its effect
  remains unknown and the actual turn evidence cannot verify the needed context,
  mark the comparison inconclusive for the selected checkpoint. Apply the same
  exit when required inheritance or isolation evidence is missing.

## Experiment A — Compare model requests in new sessions

1. Hold the authorized account, client/version, effort and tier fixed. Compare
   the target request with an explicitly selectable older model request or another
   authorized comparable request. If the comparator is unavailable or uses
   different settings or account, report the gap. Label previous healthy runs as
   historical evidence.
2. Send the same closed-book questions with known answers to both arms, one fresh
   isolated session per question and arm. Disable tools and web access with supported
   controls. Give an exact `UNKNOWN` response option. Verify tool use where the
   client exposes it and preserve the raw answer and completion status. Keep
   truncated or contaminated attempts visible outside the clean comparison.
3. Report by requested label. Include attempted, completed and valid counts,
   correct answers, abstentions, format failures and paired score differences.
   Use [optional fingerprinting](references/fingerprinting.md) for a statistical
   resemblance check when it adds evidence.

## Experiment B — Compare inherited context with a fresh session

1. Hold the account, client/version, model, effort, tier and tool/web settings
   fixed. Use a supported temporary fork that protects the original conversation,
   and verify history inheritance at the selected checkpoint. Use the original
   directly only with explicit authorization. Use a verified isolated fresh arm.
   Match other client inputs and permissions.
2. Send the same frozen unfamiliar synthetic task or authorized redacted real
   task to both arms. Repeat in reverse order within the agreed budget. Use a
   new fork from the same pre-probe checkpoint and another isolated fresh session.
3. Record the context evidence, input and cached-input counts where exposed,
   completion, tool events, strict format and rubric subscores. Report unavailable
   measurements as `unknown`. Consider caching, output length and timing
   conditions when comparing latency. Treat an unrelated long chat as a separate test.

Use the [synthetic task and scorecard](references/synthetic-check.md) to rehearse
the decision or prepare a comparable task with a fresh answer key.

## Report the decision

Report a separate verdict for each experiment. Give the tested scope, settings,
completion rates, valid pair counts, failed items and limits. Apply the pair
and context checks before choosing the verdict.

| Verdict | Evidence required |
| --- | --- |
| Performs as expected in the tested conditions | Pair and context checks pass, valid runs meet the frozen expectations, and the observed gap stays below the meaningful difference. |
| Repeated difference under matched conditions | Pair and context checks pass, and the same arm differs by the task's meaningful amount across valid trials and required orders. Report the direction, size and affected rubric items. For A, attribute the observation to the compared requests. For B, tie it to the verified inherited context at the selected checkpoint. |
| Inconclusive | A comparator, inheritance check or required control is missing, or the evidence is insufficient or inconsistent. State what would resolve it. Report low scores in both arms as a shared performance issue when supported. |

Limit a small trial to its sampled tasks and conditions. Leave intermittent and
task-specific issues open. Keep raw replies and session locators in the
authorized evidence location. Publish only general steps, synthetic examples
and public references.
