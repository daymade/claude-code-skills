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
4. Freeze the prompts, answer key, format rules, scoring, meaningful difference,
   expected healthy range, settings, order and trial budget. Choose a task at
   which the reported failure could occur. Keep the key and previous answers
   outside the tested sessions. Score responses without arm labels when feasible.

## Experiment A — Compare model requests in new sessions

1. Hold the authorized account, client/version, effort and tier fixed. Compare
   the target request with an explicitly selectable older model request or another
   authorized comparable request. If the comparator is unavailable or uses
   different settings or account, report the gap. Label previous healthy runs as
   historical evidence.
2. Send the same closed-book questions with known answers to both arms, one fresh
   session per question and arm. Disable tools and web access with supported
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
   directly only with explicit authorization. Start the fresh arm without prior
   conversation history. Match other client inputs and permissions.
2. Send the same frozen unfamiliar synthetic task or authorized redacted real
   task to both arms. Repeat in reverse order within the agreed budget. Use a
   new fork from the same pre-probe checkpoint and another fresh session. Treat a
   direct run in the original conversation that cannot be replayed from the same
   state as a single pair.
3. Record history inheritance, compaction, input and cached-input counts where
   exposed, completion, tool events, strict format and rubric subscores. Report
   unavailable measurements as `unknown`. If compaction changes the history
   under test, inheritance is unverified, or controls differ, state the affected
   conclusion and mark the original-context comparison inconclusive. An unrelated
   long conversation answers a different question. Consider caching, output
   length and timing conditions when comparing latency.

Use the [synthetic task and scorecard](references/synthetic-check.md) to rehearse
the decision or prepare a comparable task with a fresh answer key.

## Report the decision

Report a separate verdict for each experiment. Give the tested scope, settings,
valid and attempted counts, failed items and the limits of the observations.

| Verdict | Evidence required |
| --- | --- |
| Performs as expected in the tested conditions | Valid runs meet the frozen expectations, and the observed gap stays below the meaningful difference. |
| Repeated difference under matched conditions | The same arm differs by the task's meaningful amount across valid trials. Report the direction, size and affected rubric items. For A, attribute the observation to the compared requests. For B, tie it to the verified inherited context at the selected checkpoint. |
| Inconclusive | A comparator, inheritance check or required control is missing, or the evidence is insufficient or inconsistent. State what would resolve it. Report low scores in both arms as a shared performance issue when supported. |

Limit a small trial to its sampled tasks and conditions. Leave intermittent and
task-specific issues open. Keep raw replies and session locators in the
authorized evidence location. Publish only general steps, synthetic examples
and public references.
