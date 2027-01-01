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

For A, plan four pairs with at least two valid pairs and both orders covered.
For B, plan one pair in each order and require both to be valid. Use no retries
in these examples. Treat the arm's completed/attempted count as its completion
rate, and keep it separate from its scores on valid pairs.

| Synthetic observation | Expected conclusion |
| --- | --- |
| Target and control in A each score 4/4 on all four pairs with fixed settings and verified isolation. | Performs as expected for these requests and this task. Each arm completes 4/4 attempts. Served-model identity remains unverified. |
| In A, one pair of each order scores 4/4 in both arms. The target truncates on the two other pairs. | Score comparison inconclusive despite two valid pairs with both orders covered. Target completes 2/4 attempts (50%). Control completes 4/4 (100%). |
| Fresh scores 4/4 and inherited scores 3/4 in both orders in B. Test-turn records verify that each fork received the required checkpoint history and the fresh arms were isolated. Compaction checks establish that the history under test was preserved. | Repeated ordering error associated with the tested context, one point below fresh on both pairs. |
| Only the fresh-first pair in B is valid. The inherited-first pair loses one response. | Inconclusive because the required order is missing. Keep both attempt records for that pair. |
| B shows the same score gap in both orders. The fork UI displays history, but the test-turn input and compaction status are unknown. | Inconclusive for the original conversation. Identify the missing test-turn evidence and retain the score observations. |
| Test arms share a project with cross-chat retrieval, or compaction changed the history under test and the intended checkpoint cannot be verified in the turn. | Inconclusive for the affected comparison. Identify the context channel or changed history. |
| A returns a fingerprint nearest the older model, but the requests tie on quality and share one reference library across two detector interfaces. | Report resemblance from one source. The quality tie and ranking cannot establish an actual route change. |

## Capture one record per attempt

- **Plan** — experiment, pair ID, task and rubric, attempt budget, minimum valid
  pair count, run order, required order coverage and meaningful gap.
- **Conditions** — arm, requested label, authorized account, client/version,
  effort, tier, tool/web settings, and checkpoint and inheritance when relevant.
- **Observation** — raw reply locator, completion, tool events, inheritance and
  isolation evidence, compaction, input and cached-input counts where exposed,
  and optional timing with units.
- **Assessment** — pair eligibility, exclusion reason if any, format and rubric
  subscores, completion rates by arm, valid/planned pair count and paired result.
