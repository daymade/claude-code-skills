# Reconcile historical unknown outcomes

`Do not automatically replay` is a retry policy, not a prohibition on
operator-reviewed reconciliation. Keep retry permission, evidence preservation
and active-queue membership as three separate decisions.

Before reconciling, inventory the owning worker's actual event receipts and any
existing receipt archive. Exclude cooldown/timer markers from event counts, and
classify accepted, explicitly rejected, unknown and interrupted outcomes before
selecting a cutoff. Only historical `unknown` or interrupted `attempting`
receipts older than an explicit operator-reviewed cutoff are eligible; new
unknowns, non-rate rejections and `45009` retries keep their active semantics.

Provide a dry-run that lists the exact candidate receipt paths, event IDs,
original statuses and SHA-256 values without writing or sending. Apply under the
same lock as the worker; lock contention must fail explicitly rather than look
successful. Record an append-only ledger containing each original receipt path
and hash, event ID, original status/error type, observation time, reconciliation
time, `delivery_state=historical_unknown_preserved` and `replay_allowed=false`.
Keep the original receipt bytes unchanged, never call the sender, and never
delete outbox items. Fail closed on a missing, changed or symlinked preserved
receipt. Repeating the same reconciliation must be idempotent.

Report active pending/unconfirmed/outstanding counts separately from
`historical_unknown_count`. Historical unknown means `delivery outcome unknown,
preserved for audit`, not delivered or API accepted. Verify both normal operation
and a newly introduced unknown after reconciliation; the new unknown must remain
active. If accepted receipts were moved by an existing retention path, verify
their archived bytes before treating them as missing.
