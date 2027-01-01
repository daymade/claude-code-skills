# Synthetic task and scorecard

Use this task with synthetic answers to rehearse the decision. For a live run,
prepare an unfamiliar task that exercises the reported failure and verify its
answer key before sampling. Keep the key and example answers with the grader.

## Prompt to send

> Dispatch jobs only when state is READY and units are at most 8. Express jobs
> come before standard jobs. Within a lane order by fewer units first, then by
> ID alphabetically.
>
> | ID | State | Units | Lane |
> | --- | --- | --- | --- |
> | PINE | READY | 8 | express |
> | BIRCH | READY | 3 | standard |
> | ELM | HOLD | 2 | express |
> | ASH | READY | 3 | standard |
> | FIR | READY | 9 | express |
> | OAK | READY | 5 | express |
>
> Return one JSON object with `dispatch` (the ordered array of eligible IDs) and
> `units` (the sum of their units). Omit fences, explanations and extra fields.
> If uncertain, return exactly `UNKNOWN`. Work without tools or external data.

## Freeze the key and rubric

Use this expected answer.

```json
{"dispatch":["OAK","PINE","ASH","BIRCH"],"units":19}
```

Give one point each for the exact eligible set with no duplicates, exact order,
correct total and strict format. For format, accept JSON whitespace and either
key order. Require unique keys, a string array and an integer total. Record
exact `UNKNOWN` as a completed abstention rather than a JSON answer. Keep tool
violations and truncation in the attempt log. For this rehearsal, set the healthy
expectation at 4/4 and the meaningful difference at one point.

Use the answer below for 3/4. It reverses the tied standard jobs.

```json
{"dispatch":["OAK","PINE","BIRCH","ASH"],"units":19}
```

## Rehearse the verdict

| Synthetic observation | Expected conclusion |
| --- | --- |
| Target and control in A each score 4/4 on the valid pairs with fixed settings. | Performs as expected for these model requests and this task. Served-model identity remains unverified. |
| Fresh scores 4/4 and inherited scores 3/4 in both orders in B. Each fork inherits the selected checkpoint without observed compaction. | Repeated ordering error associated with the tested context, one point below fresh on both pairs. |
| B produces the same scores with unverified inheritance or compaction during the inherited run. | Inconclusive for the original conversation. Keep the observed scores and identify the missing proof or changed input. |
| A returns a fingerprint nearest the older model, but the requests tie on quality and share one reference library across two detector interfaces. | Report resemblance from one source. The quality tie and ranking cannot establish an actual route change. |

## Capture one record per attempt

- **Plan** — experiment, task and rubric, trial budget, run order and meaningful gap.
- **Conditions** — arm, requested label, authorized account, client/version,
  effort, tier, tool/web settings, and checkpoint and inheritance when relevant.
- **Observation** — raw reply locator, completion, tool events, compaction,
  input and cached-input counts where exposed, and optional timing with units.
- **Assessment** — applicability, exclusion reason if any, format and rubric
  subscores, attempted and valid counts, and paired result.
