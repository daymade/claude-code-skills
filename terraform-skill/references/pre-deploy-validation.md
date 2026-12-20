# Pre-Deploy Validation Ladder

Run validation at the earliest phase that can still prevent the failure. Do not collapse syntax,
candidate behavior, plan scope, deployed state, and user-visible outcome into one green check.

## Before approval or mutation: inspect the actual publisher

The release executor reads the canonical publisher and its invoked wrappers before the first
approval request and before the first mutation. Enumerate their actual gates: source/commit pins,
plan freshness, target and environment identity, required validation receipts, credential identity
and required permissions, and authorization inputs. Run every gate that can be exercised read-only
before requesting approval; refresh evidence that can expire before execution. A syntax pass or
generic checklist does not establish that this publisher will accept the candidate.

When the exact required permission cannot be proved without mutation, record it as `unknown` with
the operation and failure/recovery boundary for the authorization decision. Do not change or pause
a production service just to discover a preparation failure. Complete control-plane preparation
and obtain the required authorization before an authorized production pause; an unresolved gate
remains unresolved rather than being described as passed. This ordering is executed by the release
executor through the repository's existing publisher; this reference installs no enforcement.

### Replay the next maintenance cycle through every gate

When adding a managed resource, changing replacement behavior, or editing a plan/apply wrapper,
exercise the next maintenance cycle as well as the first deployment. A certificate upload can
pass its service-specific plan validator while the publisher's shared-resource lifecycle gate
rejects the next `create,delete` replacement. Initial creation never exercises that deletion path.

Read the actual entry and follow its invoked validators, target/environment forwarding and
global lifecycle checks. Use the project's existing offline fixture runner to feed native-shaped
plan JSON through that complete chain, with synthetic certificate/key values and explicit owner
identity. Calling only the new validator or mocking the other gates as successful does not test
the maintenance path. Keep fixture execution outside live backends and cloud writes; where a
gate cannot run offline, report that boundary and its required verification rather than bypass it.

For a project that explicitly authorizes rotation of its currently bound certificate, cover:

| Plan scenario | Required result through the complete publisher gate chain |
|---|---|
| First upload: certificate `create`, existing CDN `update` | Accept only the intended hostname, certificate reference and unchanged non-certificate fields |
| Next rotation: certificate `create,delete`, CDN `update` | Accept only the dedicated maintenance target/environment, create-before-destroy order and exact old certificate currently bound to that CDN |
| Repeat after success: both resources `no-op` | Accept after still checking hostname, ownership, certificate presence and the bound ID |
| Standalone deletion or `delete,create` replacement | Reject |
| Wrong/missing/empty owner, target, environment or required certificate values | Reject |
| An unrelated resource mutation or a different old certificate | Reject |

Keep the negative controls on the normal full-apply and teardown routes: they must not inherit
the maintenance exception. A project-specific rotation exception belongs at the existing lifecycle
boundary, after proof of the complete restricted plan; do not remove shared-resource protection
or permit deletion of every resource of that provider type. Read the actual fixture results and
retain both the scoped-validator and full-chain outcomes. Reuse this evidence while its publisher,
validators and relevant inputs remain unchanged.

## 1. Static configuration

Run the repository's canonical formatter and wrapper. If no wrapper exists:

```bash
terraform fmt -check -recursive
terraform init -backend=false -input=false
terraform validate
```

`terraform validate` checks syntax and internal consistency. It does not consult remote state or
provider APIs and cannot prove environment values, runtime modules, network access, or user behavior.

Use variable validation and resource preconditions for values Terraform knows before mutation.
Postconditions run after a resource operation and do not roll back earlier effects. Terraform `check`
blocks report warnings and continue, so they are observability rather than a destructive-change gate.

### Preserve typed inputs in the saved plan

When a publisher compares frozen approval values with `terraform show -json`, the release executor
checks the saved plan's `variables` values separately from evaluated outputs. A `number` constraint
can produce a numeric output while the original environment input remains a string in `variables`.
This was reproduced with Terraform 1.5.7 and 1.15.8; it is not a claim that `TF_VAR_*` is invalid.

For a type-sensitive comparison, pass the frozen values through a typed `.tfvars.json` file and
the actual publisher's `-var-file` path. Preserve the approved values and verify their types in
the saved plan; do not fix a mismatch by weakening the approval comparison or inventing new values.
Run the following provider-free control with the release's approved Terraform binary
(`TERRAFORM_BIN` may select its absolute path). It prints the real CLI version and checks a numeric
freeze against each saved representation; it does not apply resources or contact a cloud backend.

```bash
python3 - <<'PY'
import json, os, pathlib, subprocess, tempfile

terraform = os.environ.get("TERRAFORM_BIN", "terraform")
env = {k: v for k, v in os.environ.items()
       if not k.startswith(("TF_VAR_", "TF_CLI_ARGS"))
       and k not in ("TF_DATA_DIR", "TF_WORKSPACE")}
env.update(TF_IN_AUTOMATION="1", CHECKPOINT_DISABLE="1")
expected = 2000000600
with tempfile.TemporaryDirectory(prefix="saved plan types ") as directory:
    root = pathlib.Path(directory)
    (root / "main.tf").write_text(
        'variable "deadline" { type = number }\n'
        'output "deadline" { value = var.deadline }\n')
    (root / "frozen.tfvars.json").write_text(json.dumps({"deadline": expected}))

    def run(*args, variables=None):
        return subprocess.check_output([terraform, *args], cwd=root,
            env={**env, **(variables or {})}, text=True, stderr=subprocess.STDOUT)

    print(json.loads(run("version", "-json"))["terraform_version"])
    run("init", "-backend=false", "-input=false", "-no-color")
    for name, args, variables in (
        ("environment", [], {"TF_VAR_deadline": str(expected)}),
        ("typed-file", ["-var-file=frozen.tfvars.json"], {})):
        run("plan", "-input=false", "-no-color", "-out=" + name + ".plan",
            *args, variables=variables)
        plan = json.loads(run("show", "-json", name + ".plan"))
        raw = plan["variables"]["deadline"]["value"]
        output = plan["planned_values"]["outputs"]["deadline"]["value"]
        assert type(output) is int and output == expected
        matches = type(raw) is int and raw == expected
        print(json.dumps({"input": name, "saved_value": raw,
                          "saved_type": type(raw).__name__,
                          "integer_freeze_matches": matches}))
        if name == "typed-file":
            assert matches
PY
```

On the reproduced versions, `environment` reports `saved_type: "str"` and a failed integer
comparison; `typed-file` reports `"int"` and passes. If another version produces two numeric
representations, retain that result rather than diagnosing this mismatch. The local control covers
this numeric representation only. Before publishing, exercise the real wrapper's input construction
and saved-plan comparison too; a direct CLI control does not prove the wrapper forwarded the file.

### Hash certificate DER as raw bytes

Terraform strings contain Unicode characters, not arbitrary bytes. Its
`base64decode()` also interprets decoded bytes as UTF-8 and errors when they are
not valid UTF-8. X.509 DER is binary, so do not decode a base64-encoded leaf and
pass the result through Terraform string functions to compute its SHA-256.
Decode and hash the raw bytes outside that string path, then pass the resulting
hex digest into Terraform as an ordinary value. Keep leaf-only DER distinct from
the fullchain PEM and keep the digest encoding explicit.

```bash
python3 - "$LEAF_PEM" <<'PY'
import hashlib
import subprocess
import sys

der = subprocess.run(
    ["openssl", "x509", "-in", sys.argv[1], "-outform", "DER"],
    check=True,
    stdout=subprocess.PIPE,
).stdout
print(hashlib.sha256(der).hexdigest())
PY
```

Require successful PEM parsing and compare the lowercase digest with the
consumer's independently derived value. A raw-byte hash function that reads a
file directly is also valid when its binary and output-encoding contract is
explicit; do not substitute a base64-encoded SHA-256 value for lowercase hex.

## 2. One environment schema

Define runtime-required keys once in a machine-readable manifest or derive them from the canonical
configuration. Apply the same rules to staging and production:

- Every required key appears exactly once.
- Missing and empty are both failures.
- Any unresolved `${IDENTIFIER}` token in a required effective value is a failure, including a
  placeholder that references a different missing key.
- Optional keys are explicitly classified; they do not share the required list.
- Environment files may change values, never requiredness.
- Caddy/Compose defaults are product defaults only, not a way to hide incomplete deployment input.

Calibrate the checker with one known-good environment and known-bad fixtures for missing, duplicate,
explicit-empty, self-placeholder, and foreign-placeholder values. A validator without a dangerous-input
test has not proved it can fail.

## 3. Render the effective runtime model

Docker Compose interpolation precedence is shell, then `--env-file`, then project `.env`. Prevent an
operator's ambient export from changing a reviewed release. Render the candidate with explicit project,
Compose, and env paths, then inspect the canonical model:

```bash
docker compose \
  --project-directory "$CANDIDATE_ROOT" \
  --env-file "$CANDIDATE_ROOT/environment.env" \
  -f "$CANDIDATE_ROOT/compose.yaml" \
  config --format json > "$CANDIDATE_ROOT/compose.rendered.json"
```

Run this command from a sanitized environment or explicitly reject ambient keys that can override the
candidate. Confirm the rendered service contains the exact immutable image and the complete environment
map. Do not rebuild a hand-selected env list in each deploy writer.

## 4. Run the production validator before live mutation

Use the same parser/module set that production will run. For Caddy, run the exact image digest with the
candidate directory and its full Compose-derived environment:

```bash
set -euo pipefail

GATEWAY_SERVICE=demo-app-gateway
: "${CANDIDATE_ROOT:?candidate root is required}"
: "${EXPECTED_CADDY_IMAGE_DIGEST:?reviewed Caddy image digest is required}"
GATEWAY_ENV_FILE="$CANDIDATE_ROOT/gateway.effective.env"
REQUIRED_ENV_FILE="$CANDIDATE_ROOT/gateway/required-env.keys"
[ -s "$REQUIRED_ENV_FILE" ] \
  || { echo "FATAL: required-key manifest is missing or empty" >&2; exit 1; }

RENDERED_GATEWAY_IMAGE="$(jq -er --arg service "$GATEWAY_SERVICE" '
  .services[$service].image
  | select(type == "string" and length > 0)
' "$CANDIDATE_ROOT/compose.rendered.json")"

printf '%s\n' "$EXPECTED_CADDY_IMAGE_DIGEST" \
  | grep -Eq '@sha256:[0-9a-f]{64}$' \
  || { echo "FATAL: expected Caddy image is not an immutable digest" >&2; exit 1; }

[ "$RENDERED_GATEWAY_IMAGE" = "$EXPECTED_CADDY_IMAGE_DIGEST" ] \
  || { echo "FATAL: rendered gateway image differs from the reviewed digest" >&2; exit 1; }

jq -e --arg service "$GATEWAY_SERVICE" '
  .services[$service].environment
  | type == "object"
    and all(to_entries[];
      (.key | test("^[A-Za-z_][A-Za-z0-9_]*$"))
      and (.value | type == "string")
      and ((.value | contains("\n")) | not)
      and ((.value | test("\\$\\{[A-Za-z_][A-Za-z0-9_]*\\}")) | not)
    )
' "$CANDIDATE_ROOT/compose.rendered.json" >/dev/null \
  || { echo "FATAL: rendered gateway environment contains an invalid key, value, or unresolved placeholder" >&2; exit 1; }

required_count=0
seen_required=' '
while IFS= read -r required_key || [ -n "$required_key" ]; do
  case "$required_key" in
    ''|'#'*) continue ;;
    [A-Za-z_]*)
      case "$required_key" in
        *[!A-Za-z0-9_]*) echo "FATAL: invalid required key: $required_key" >&2; exit 1 ;;
      esac
      ;;
    *) echo "FATAL: invalid required key: $required_key" >&2; exit 1 ;;
  esac
  case "$seen_required" in
    *" $required_key "*) echo "FATAL: duplicate required key: $required_key" >&2; exit 1 ;;
  esac
  seen_required="$seen_required$required_key "
  required_count=$((required_count + 1))

  if ! required_value="$(jq -er --arg service "$GATEWAY_SERVICE" --arg key "$required_key" '
    .services[$service].environment[$key] | select(type == "string")
  ' "$CANDIDATE_ROOT/compose.rendered.json")"; then
    echo "FATAL: required gateway environment key is missing: $required_key" >&2
    exit 1
  fi
  [ -n "$required_value" ] \
    || { echo "FATAL: required gateway environment key is empty: $required_key" >&2; exit 1; }
  if printf '%s\n' "$required_value" | grep -Eq '\$\{[A-Za-z_][A-Za-z0-9_]*\}'; then
    echo "FATAL: required gateway environment key is unresolved: $required_key" >&2
    exit 1
  fi
done < "$REQUIRED_ENV_FILE"
[ "$required_count" -gt 0 ] \
  || { echo "FATAL: required-key manifest contains no keys" >&2; exit 1; }

jq -r --arg service "$GATEWAY_SERVICE" '
  .services[$service].environment
  | to_entries | sort_by(.key)[] | "\(.key)=\(.value)"
' "$CANDIDATE_ROOT/compose.rendered.json" > "$GATEWAY_ENV_FILE"
chmod 600 "$GATEWAY_ENV_FILE"

docker run --rm --pull=never --network none \
  --env-file "$GATEWAY_ENV_FILE" \
  -v "$CANDIDATE_ROOT/gateway:/etc/caddy:ro" \
  "$EXPECTED_CADDY_IMAGE_DIGEST" \
  caddy adapt --config /etc/caddy/Caddyfile --validate
```

`caddy adapt` alone is weaker: `--validate` also loads and provisions the adapted configuration. Keep
network disabled unless validation genuinely requires network access, and document that exception.

Validate before writing the live env/config tree or restarting the service. Promote the same bytes that
passed; avoid overlay extraction that leaves deleted stale files behind. Enumerate every normal and
recovery writer and route all of them through the shared validator.

### Provider-native embedded expressions

Identify the consumer and language of each embedded expression separately from Terraform,
SQL queries, and notification templates. Validate with that consumer's parser or a documented
provider validation interface when available. Translating an expression into Python and replaying
numbers can test intended arithmetic or reject known bad tokens; it does not prove native parsing
or semantic equivalence. For example, SLS evaluate expressions use `&&` and `||`; do not infer
their grammar from Python or apply a token replacement to unrelated expression fields.

If no native pre-deploy validator is available, record that check as unverified rather than
inventing an endpoint or calling local replay a native pass. Keep existing publication and
notification authorization boundaries. After an authorized deployment, inspect a new native
evaluation for the exact deployed rule and expression identity. Missing or failed evaluations,
including parse errors, leave runtime verification incomplete. Configuration equality, an old
successful evaluation, and absence of notifications do not establish that the deployed expression
ran successfully. Follow the provider's documented evaluation-history interface; a successful
evaluation alone still does not prove an intended notification reached its recipient.

## 5. Review one executable plan

Generate a saved plan, inspect it with `terraform show`, and bind it to:

- the exact environment and backend/workspace;
- source and release-artifact identities;
- resource addresses and action scope;
- immutable helper/validator bytes;
- a digest shown to the human reviewer.

Apply that exact plan file. In saved-plan mode, Terraform treats passing the plan as approval and does
not prompt; if production requires a fresh explicit decision, implement it in the wrapper at the last
reversible point. Do not use target names or environment variables as proof of authorization.

If the publisher rejects an expired plan, regenerate it through the normal plan path and inspect
the fresh artifact. Reuse an existing scope authorization only when the authorization mechanism
explicitly permits it and the complete material change remains unchanged: resources, actions,
before/after values, replacement paths, unknown values and consequential output changes, as well
as target/environment/backend, source/artifacts, executing identity and every authorization limit.
Compare the publisher's full authorization-bound evidence, not just counts or a digest. Missing or
unresolved comparison evidence returns to review as `unknown`. A plan-file or hash-bound approval
does not become scope approval; obtain the decision its contract requires for the fresh plan.
Apply the fresh exact bytes accepted by the wrapper. Do not bypass freshness/approval gates or
invent urgency to reuse an approval.

### Diagnose an update with no visible value diff

Keep an unexplained resource action outside a service-only release. Compare the exact resource's
before/after values, unknowns, replacement paths and sensitivity metadata; preserve the distinction
between a missing key, `null` and `false`. Equal `terraform show -json` values and sensitivity
projections do not exclude differences in the native plan's value marks.

Use the repository's version-matched, read-only native-plan inspector when available. Bind its
projection to the exact saved-plan bytes and target environment; a separately supplied JSON file
is not evidence about that plan until the binding is verified. Keep native plans and decoded state
private because they can contain secrets. If native metadata cannot be inspected, retain the action
as unexplained rather than relabeling it a no-op or widening the release allowlist.

Check the configuration source after proving a marks-only difference. In a Terraform 1.5.7
reproduction, a conditional's `null` branch lost a password sensitivity mark; wrapping the whole
conditional preserved it:

```hcl
password = sensitive(var.key_name == "" ? var.password : null)
```

Verify the current Terraform/provider behavior before using this repair. Require a fresh native
plan to show the intended no-op with unchanged business values; do not substitute `ignore_changes`,
a broader target or a repeated refresh-only apply. A successful state refresh does not prove that
the configuration will preserve the mark in the next ordinary plan.

Handle an omitted `resource_changes` separately from an empty array. Accept omission only through
an explicitly supported state-reconciliation entry whose native plan proves refresh-only mode,
the authorized environment/target and zero cloud-resource actions. Keep normal release rejection
for missing or null inventories; do not turn a narrow format compatibility case into a general
permission to apply an uninspectable plan.

## 6. Issue promotion evidence only after live verification

A zero exit from `terraform apply` proves only that Terraform completed its operation. Run required
environment-specific live verifiers next. Record the staging/promotion receipt only after they all pass,
and bind it to the saved-plan digest, exact source/artifact identities, verifier set, and timestamp.

Record apply, live verification, deployed identity, evidence storage and executor cleanup as separate
facts bound to that candidate. Preserve verified application facts when later cleanup fails; keep the
cleanup failure and the workflow's failure visible. Neither a green job nor `terraform apply` alone
can replace the required application proof, and retained proof does not authorize deleting an unknown
executor or bypassing the next environment's isolation requirements.

### Gate the extra no-drift plan on actual apply success

Run the additional fresh-plan/no-drift step only after the operation's apply step
actually succeeded. Do not run a second plan merely because the first saved plan
exists, and do not delete the fresh-plan gate from a real apply. Update the
workflow condition, final result calculation and behavior tests in the same
change; a green step graph with a stale finalizer can still report the wrong
outcome.

| Operation state | Post-apply fresh plan | Overall evidence result |
|---|---|---|
| Read-only verify, healthy not-due or another path with no apply | Skip the extra step; retain the primary operation's own plan and live checks | Verify only the operation that ran. A healthy not-due is not a successful renewal. |
| Changes planned, apply missing, skipped or failed | Do not label a later plan “post-apply” | Keep the release incomplete; inspect actual side effects before recovery. |
| Apply succeeded | Require a fresh plan with zero changes and all required live verifiers | Missing, failed or drifting fresh-plan evidence keeps the release unaccepted. |
| Apply succeeded, then cleanup failed | Preserve the successful apply and fresh-plan/live evidence separately | Retry only safe cleanup; do not repeat the apply for a green wrapper. |

Choose recovery from the independently observed side effects:

| Established state | Recovery through the canonical release entry |
|---|---|
| Application, required live verifiers and identity passed; cleanup failed | Retain the original application proof and retry only safe cleanup. Recheck exact executor identity and in-flight work before deletion; satisfy any required retirement/isolation proof before promotion. Do not rebuild or reapply the unchanged application just to obtain a green workflow. |
| Apply completed; a post-apply verifier failed | Keep the application unaccepted. Read back current identity/configuration and rerun only the missing verification when its bound inputs still match. Do not replay the consumed plan or repeat the completed apply. |
| Apply partially completed, or its effects are unknown | Inspect actual state and live resources, then form a fresh, scoped recovery plan under the normal review/authorization contract. Do not infer that a nonzero wrapper exit means no mutation occurred. |

Check the publisher's existing supported modes and applicable authorization before treating a missing
continuation entry as a blocker. Use a supported retained-executor or other authorized path when it
can complete the original business outcome while preserving required isolation and evidence. Do not
make controller repair a prerequisite when that path exists. Repair a necessary action's blocker only
when no supported path can perform it; continue independent authorized work. Never substitute manual
apply, change plan timestamps or silently ignore failure. Use section 5's fresh-plan contract for an
expired plan that has not been applied.

Before production, freshly read the authoritative remote branch and prove the candidate commit belongs
to it; cached tracking refs are not provenance. After apply, independently read back deployed identity,
service health, and the real user path. Post-deploy checks remain necessary, but they are detection and
recovery evidence, not a substitute for the pre-mutation gate.

## 7. Validate external dependencies at their authority

Keep these checks in the project's canonical pre-deploy wrapper instead of trusting string shape:

- Resolve every hostname the candidate gateway serves and compare it with the environment's intended
  target. When DNS is Terraform-managed, inspect the planned/current provider record IDs too.
- Verify OAuth/OIDC issuer and callback identities against the authoritative application configuration,
  including already-initialized databases that no longer replay first-boot seed files.
- Verify the selected SSH key exists, has suitable permissions, and reaches the attested host identity;
  a path existing locally does not prove it is the key for that host.
- Verify credentials through the provider's read-only identity/status endpoint, then exercise the exact
  permission needed by the plan when that can be done without mutation.

Fail with the concrete mismatch and next action. Do not continue to apply merely to collect a more
expensive version of the same error.

### Restore an existing host without skipping shared dependencies

When a restoration reuses an existing compute resource or replaces its address, trace the selected
execution path through the hostname's owning resource and state. An existing-instance branch can
skip shared reconciliation; a clean compute plan does not prove a DNS record in another state is
current. Inspect that owner's desired target and live record, then reconcile through its authorized
publisher. Do not create a second record or move state ownership to repair an address mismatch.

The restoring agent verifies the normal hostname over TLS from the intended consumer's network,
and exercises SSH with the actual selected `IdentityFile` and `UserKnownHostsFile`. Inspect effective
selection with `ssh -G <same-options> <host>` using the same constructed options as the selected
publisher, without connecting; then run the authorized read-only SSH probe with those settings and
host-key checking intact. Validate the constructed arguments through the actual
SSH parser, including missing and empty paths the selected publisher declares required; preserve
deliberate SSH defaults when its contract permits them.
An IP/`--resolve` probe or another machine's success can isolate a local resolver/proxy failure,
but cannot certify the failing consumer path. Keep malformed SSH options distinct from DNS or
server failures; preserve any unverified path.

Replay this branch in the existing project harness with synthetic old/new addresses
`192.0.2.10` / `192.0.2.20` and `app.example.com`: existing compute + stale separately owned DNS
must report the mismatch; the supported reconciliation must update the owning record without a
duplicate; unchanged target must remain a no-op. Test the actual SSH option construction with
valid, malformed, missing and empty settings. After the normal hostname TLS and SSH probes pass,
resume the original application journey; infrastructure readiness alone does not close acceptance.

### Relocate a running application on existing compute

Decide which surfaces the request changes: compute, public origin, application revision, database
schema/data, and object storage. For a placement-only move, reuse the running image by immutable
identity when the destination supports it. Bind the destination runtime to the intended existing
database and storage, verify schema compatibility, and retain the old deployment and routing for
rollback. Decide which deployment owns scheduled jobs and singleton workers across cutover, and
verify that each shared-state job has just one active owner. An unrelated source upgrade, schema
replay, or data copy needs its own reason.

Before starting a large transfer or activating an ingress, run the smallest distinguishing probe
from the consumer that will execute the step:

| Consumer | Verify with that consumer |
| --- | --- |
| Destination host fetching the artifact | Fetch a bounded byte range from the proposed route, measure it, and estimate the full transfer. Compare a destination-region cache when geography or routing dominates. Keep objects private, content-addressed and immutable, and verify size and digest after the real download. |
| Deployment runner and cloud command agent | Check runner egress and job capacity independently of the target agent's control-plane reachability. Round-trip a nonsecret sample through the actual command envelope, interpreter and agent. A queued invocation alone does not establish delivery. |
| Certificate issuer and shared gateway | Check authoritative DNS and resolution from the certificate host, plus the actual challenge path. Validate the effective gateway configuration and probe existing neighbors. If an unrelated legacy upstream prevents loading the entire configuration, isolate the exact dependency and its owner before any change or reload. |
| Container engine | After rendering Compose, exercise the affected runtime option on the actual engine with a disposable container, isolated from production data and application jobs. A rendered model can be valid while mount options or other runtime arguments fail at container creation. |

After a failure, identify the last verified boundary and inspect the specific stage's native error
and live state. Resume from already-verified outputs when their identities still match. For shared
Compose projects, include stopped containers and their project/service labels in the mutation
inventory. A targeted service command can remove stopped siblings with the same labels.

Record request acceptance, artifact readiness, public deployment and the affected authenticated
user journey on separate timestamps. Start-to-journey elapsed time includes waits and retries.
Report deployment and business verification separately, including untested writes or missing data.
Check media playback with decoded frames and original downloads with exact bytes when those
outcomes are part of the release. A signed URL or a moving playhead does not establish either.

## Primary contracts

- Alibaba Cloud: SLS evaluate-expression operators and evaluation behavior:
  <https://www.alibabacloud.com/help/en/sls/syntax-of-evaluate-expressions>

- HashiCorp: `base64decode` interprets decoded bytes as UTF-8 and rejects arbitrary binary:
  <https://developer.hashicorp.com/terraform/language/functions/base64decode>
- HashiCorp: provisioners are a last resort because their behavior is not predictably modeled:
  <https://developer.hashicorp.com/terraform/language/provisioners>
- HashiCorp: saved-plan apply executes the reviewed plan without another approval prompt:
  <https://developer.hashicorp.com/terraform/cli/commands/apply>
- HashiCorp: validation, preconditions, postconditions, and non-blocking checks run at different phases:
  <https://developer.hashicorp.com/terraform/language/validate>
- Docker: Compose interpolation precedence and effective environment:
  <https://docs.docker.com/compose/how-tos/environment-variables/variable-interpolation/>
- Docker: `docker compose config` renders the actual engine model:
  <https://docs.docker.com/reference/cli/docker/compose/config/>
- Caddy: `caddy adapt --validate` is stronger than adaptation alone:
  <https://caddyserver.com/docs/command-line#caddy-adapt>
