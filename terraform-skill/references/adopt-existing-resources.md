# Adopt Existing Resources Without Recreation

Use this runbook when live resources must come under one Terraform stack without
recreating them. It covers state adoption, not disaster recovery, state migration
between live owners, or permission to apply unrelated drift. Read
[pre-deploy-validation.md](pre-deploy-validation.md) before the saved-plan review
and use the repository's canonical controller for every live mutation.

## 1. Freeze ownership and resource identity

Before importing, identify the existing writer and assign one ongoing owner.
Record the stack/root module, backend, workspace, CI controller, executing
identity, recovery path and downstream consumer. Stop any competing writer
through its authorized ownership process. Do not alternate CLI/console changes
with Terraform or import the same live object into a second active state.

Freeze an import manifest with one row per intended managed resource:

| Terraform address | Provider import ID | Current live identity | Required planned identity |
|---|---|---|---|
| Exact address in this stack | Exact provider-native ID | IDs and binding-relevant values read from the service | Values that must remain identical after adoption |

Include immutable IDs and the fields that prove the binding, not only display
names. For a certificate binding, retain the old/new certificate ID, name,
fingerprint and owning hostname as applicable. Read the complete current live
configuration before planning; preserve unrelated fields and resources.

## 2. Prove the target state is exactly empty

Initialize the intended backend and select the required workspace through the
canonical wrapper. Reject ambient workspace or CLI overrides. Record the backend,
workspace and current state inventory before the first import.

A missing state object is an empty adoption candidate only when Terraform returns
the backend's exact no-state diagnostic. Authorization, network, backend,
serialization and inventory errors are not an empty state. If `terraform state
list` or the serialized state contains any managed or data resource before
adoption, stop and reconcile the owner instead of treating it as a fresh target.

Keep state pulls, plan files and plan JSON in the controller's private evidence
directory. They can contain secrets. Do not paste them into logs, reviews or
artifacts.

## 3. Import one frozen address at a time

Review the manifest, then import each exact address with its exact provider ID:

```bash
terraform import -input=false -no-color \
  'module.example.resource.name' 'provider-specific-import-id'
terraform state show 'module.example.resource.name'
```

Read the imported attributes and compare them with that row's live identity.
Do not generate an unreviewed import loop from a changing service query. After
each import, inventory state again and enforce two separate allowlists:

- managed addresses are exactly the successfully imported rows so far;
- data addresses are only the explicitly declared, expected data sources.

`terraform state list` can contain refreshed data sources, so comparing its raw
output directly with the managed import manifest produces false findings. An
undeclared data source is still an unexpected state entry, not a harmless
exception. Stop on every other address or unexpected identity.

## 4. Inspect the executable adoption plan

Create one saved plan through the canonical controller and inspect its complete
resource actions and before/after identity. Bind the saved-plan digest to the
reviewed source, import manifest, backend/workspace and executing identity.

Plan counts are navigation, not acceptance. A plan such as `0 to add, 1 to
change, 0 to destroy` still needs proof that the one change is the intended
projection of the same imported object. Verify:

- every action address is in the frozen manifest;
- no create, delete or replacement is present unless separately authorized;
- before and planned-after IDs, names, fingerprints and binding references prove
  the same intended object and relationship;
- consequential `after_unknown` binding values are resolved or explicitly
  rejected by the plan verifier;
- unrelated configuration, output and data-source changes are absent.

Reject the plan on an unexplained update, wrong old identity, new object lineage
or unrelated output change. Do not weaken the verifier to make an adoption plan
fit its expected counts.

## 5. Apply the saved plan and verify convergence

Apply that exact saved plan through the authorized controller, checking its
recorded SHA-256 again at apply time. After actual apply success:

1. Run a fresh plan against the same backend/workspace and require zero changes,
   including managed, data and consequential output drift.
2. Read the resource and binding through the service API.
3. Verify the real consumer path. When an API and edge/replica view can converge
   asynchronously, retry only the identified propagation mismatch within a
   bounded deadline; fail other errors immediately.
4. Confirm state ownership, recovery instructions and ongoing CI are recorded.

`desired == live` does not close a partial apply or prove deposed objects are
gone. State, service and consumer evidence must agree before adoption is
complete.

## 6. Recover from partial apply and deposed state

Freeze the failed or ambiguous run's saved plan, digest, logs, state
lineage/serial and live identities. Do not blindly re-import, replay the consumed
plan, destroy resources or treat a nonzero wrapper exit as proof of no mutation.

| Observed state | Required next action |
|---|---|
| Import failed before apply | Retain the successfully imported subset. Reconcile only the failed row after rereading its live identity; do not repeat completed imports. |
| Plan has unexpected active or unrelated drift | Reject it. Reconcile configuration and ownership; do not use adoption to absorb that drift. |
| Apply partially completed or its effects are unknown | Inspect actual state and live resources, identify applied/unapplied/deposed objects, then create a fresh scoped recovery plan under the normal review contract. |
| Only identified deposed cleanup remains | Require active desired resources to be `no-op`, exact old/new identity and lineage to match, and no active, unrelated or output changes. Apply only the reviewed deposed cleanup. Reject duplicate, unrelated or active-resource deletion. |
| Apply succeeded but fresh plan or live verification failed | Keep adoption unaccepted. Diagnose current state and run only the missing scoped verification or authorized recovery; do not replay the original apply. |

## Completion checklist

Report each item separately:

- one owner and one canonical controller;
- exact imported managed-address set and explicitly allowed data-address set;
- saved-plan identity and apply result;
- fresh post-apply zero-change plan;
- service API and real consumer readback;
- deposed/partial-apply disposition and recovery record;
- any schedule, future renewal or other operational boundary still unverified.

Staging success cannot establish production state adoption, production API/edge
convergence, replacement ordering or failure recovery.

## Primary contracts

- HashiCorp: import one existing resource into Terraform state:
  <https://developer.hashicorp.com/terraform/cli/commands/import>
- HashiCorp: inspect state addresses, including their resource modes:
  <https://developer.hashicorp.com/terraform/cli/commands/state/list>
- HashiCorp: saved-plan apply and post-apply verification:
  [pre-deploy-validation.md](pre-deploy-validation.md#5-review-one-executable-plan)
