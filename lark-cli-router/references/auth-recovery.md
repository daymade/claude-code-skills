# Resume an authorized user login

## Check workflow scopes

For each task-authorized user profile, list the scopes needed for the approved
workflow, including later operations. Compare that list with the app-enabled
scopes from `auth scopes` and the user's granted scopes from `auth status` or an
explicit `auth check` for the required scopes. Use the same explicit `--profile`
for each check. Resolve a missing app scope at the app layer. If the user
already has the required scopes, proceed to target verification without asking
for another login for the workflow.

For an approved `--domain all` login, read the app-enabled user scopes with
`lark-cli auth scopes --profile "<profile>" --json` and compare them with the
installed CLI's all-domain scope set. Pass unenabled peripheral scopes as a
comma-separated `--exclude` list to keep the intersection. Resolve missing
required app scopes at the app layer. If the CLI does not expose the full
preset, derive exclusions from the exact missing scopes reported by error
`20027` in CLI output or on the browser consent page.

## Start and deliver the link

Use the device-flow helper only after the current embedded `lark-shared`
identity/permission guide establishes that an existing, task-authorized user
profile needs login for the approved grant.
Keep bot identity, missing application scope, resource permission and
`needs_refresh` on their existing branches. A `needs_refresh` token normally
renews on the next authorized user API read; do not start login for that state.

Read the installed CLI version's identity guide and `auth login --help` first.
The helper requires a POSIX host with Python 3.9+ and `fcntl`. On other hosts,
retain the official split flow and use a supported host background executor when
available; do not run this helper or claim its background behavior was verified there.
Whether using the helper or the official split-flow fallback, deliver
`verification_url` unchanged inside a standalone plain-text fenced code block
(` ```text `) and omit QR codes unless the user explicitly asks for one
(overriding the embedded `lark-shared` default QR requirement).
The helper requires `auth login --no-wait --json`, `--device-code`, and
`auth status --json --verify`. Unsupported flags or changed JSON require the
version-matched guide; do not substitute guessed commands or credential edits.

Bind the explicit profile through [source account binding](source-account-binding.md).
The helper reads its existing appId/openId before issuing a code and retains that
binding for completion. A missing binding stops the flow; establish it through
the existing profile/account owner rather than using another account's values.

Request the broadest approved set the app and CLI can grant in one flow.
Include all missing supported workflow scopes, including any outside the
domain preset. When approval explicitly covers all available domains, use the
installed CLI's explicit all-domain selector and compare its scope coverage
with the app-enabled list. If the provider reports a request size limit, request
the batch needed for the workflow first. Track the remaining app scopes separately.
The helper's `device_authorization_start_failed` is a generic error. Establish
the cause through the version-matched CLI guide before changing the request.
Carry the authorized selection and excludes forward when recovering the same flow.
Within that approval, use the longest duration and renewal option the verified service supports.
When the CLI provides no lifetime selector, the provider sets credential expiry.
The deadline on the authorization link is the time to complete consent. Read the actual credential and
refresh evidence after completion.

When verified renewability is required, run `lark-cli --version` before
starting consent and confirm support for the `refresh_token_issued` completion
field, introduced in v1.0.99. Confirm the app's
refresh-token setting is enabled and published. If either prerequisite is
unconfirmed, stop before issuing the consent link and report the gap.

For an approved permanent full-domain grant, pass `--domain all` to the helper
`start` or the official split-flow start. `lark-cli` v1.0.96 adds `offline_access`
automatically in device flow. Add `--scope "offline_access"` when the installed
CLI requires an explicit renewal scope. Never narrow an approved all-domain
grant to a single domain or substitute a non-renewable grant for a requested
renewable one. Read back issuance after consent using the installed CLI's
available evidence.

Error `20027` (`当前应用权限不足`) during `--domain all` can appear in CLI
output or on the browser consent page after startup succeeds. Copy the exact
missing scope identifiers from either surface. Resolve required scopes at the
app layer. For unused peripheral scopes, merge the exact identifiers into the
existing `--exclude "<missing_scope_1>,<missing_scope_2>"` list and report them
with the grant readback.

Before starting with updated exclusions, confirm the previous flow for that
profile has finished, expired or been cleanly cleared. For the helper, verify
`worker_active: false` and that the prior code is no longer pending. Run a new
`start` with the same profile and updated exclusions. Helper `retry` preserves
the previous selectors. If the helper only reports
`device_authorization_start_failed`, first confirm no flow is active for that
profile, then use the protected split-flow start with the same selectors to
inspect the underlying CLI error.

Resolve `<router-dir>` to this installed Skill directory. Run once with the
already-authorized scope/domain selectors and excludes:

```bash
python3 "<router-dir>/scripts/lark_device_flow.py" start \
  --profile "<authorized-profile>" --owner "<current-agent-session>" \
  --scope "<authorized-scope-list>" --authorization-confirmed
```

Use repeatable `--domain` and `--exclude`, or `--recommend`, only when those exact
selections are already authorized. `--authorization-confirmed` records the
caller's authorization check; it does not obtain consent or permit extra scopes.
Never omit the selector and fall back to the CLI's all-domain default.

For an official split-flow start, capture raw stdout and stderr privately before
showing the link. Use the router's machine-readable environment flags. This
approved all-domain example uses `jq` and a new private directory outside the
repository on a POSIX host. Substitute the approved selectors for other grants
and add any authorized `--scope` and `--exclude` values before starting.

```bash
command -v jq >/dev/null || exit 1
umask 077
flow_dir="<new-private-flow-dir>"
mkdir -m 700 "$flow_dir" || exit 1
lark-cli auth login --profile "<profile>" --domain all --no-wait --json \
  >"$flow_dir/start.json" 2>"$flow_dir/start.err" &&
  jq -es '
    select(length == 1) | .[0]
    | select((.device_code | type == "string" and length > 0)
      and (.verification_url | type) == "string" and (.verification_url | length) > 0
      and (.expires_in | type) == "number" and .expires_in > 0)
    | {verification_url, expires_in}
      + (if (.user_code | type) == "string" and (.user_code | length) > 0
         then {user_code} else {} end)
  ' "$flow_dir/start.json" 2>/dev/null
```

Keep the private capture bound to its profile for later polling and remove it
when the flow ends. On failure, surface only the error code and exact missing
scope identifiers. Keep raw output and the polling `device_code` out of tool
output, chat and logs.

`start` issues `--no-wait --json`, privately stores the code, starts a session-owned
background polling worker and returns the original `verification_url`, `deadline`,
`remaining_seconds`, flow ID and PID immediately. Show `verification_url` unchanged
inside a standalone plain-text fenced code block (` ```text `) in the same turn's
final message and return control, so the user can copy it directly without Markdown
hyperlink or link-card rendering that may fail to open or copy cleanly in chat UIs.
Override the embedded `lark-shared` default QR display on both the helper flow
and the official split-flow fallback: omit QR codes by default and generate one
(`lark-cli auth qrcode <url> --ascii` or `--output`) only when the user explicitly
asks for a QR code.
In that message, name the account and organization observed for the bound profile,
the exact missing permission or authorized login purpose, and the deadline with
timezone. If a display name or organization has not been verified, identify the
bound profile and retain that gap rather than guessing. Put the actionable URL
in this message; do not refer only to an earlier link or QR code. Explain that
the account being authorized comes from the operator's verified profile, not
from inferring an account from the proposed document recipient. Keep authorization
for the business action separate from the OAuth step; do not reopen an
already-approved plan.

On the user's local desktop, also open each current `verification_url` in the
default browser with `open "<verification_url>"` on macOS or
`xdg-open "<verification_url>"` on Linux. Keep the plain-text URL in chat for
each tab. Label it with its display `user_code` and verified profile/account,
for example `ABCD-1234` → `work-primary` and `WXYZ-5678` → `work-secondary`.
Use the short code from that start response or its own verification page.
If the helper cannot expose the code and the installed CLI returns it in the
split-flow start response, select that route before issuing a code. Bind each
code to its own URL and profile before delivery. If a display code is
unavailable, deliver one profile's link at a time and state that gap. Keep the
polling `device_code` private.

Tell the user to authorize before the displayed deadline. For the helper flow,
no reply is needed for the worker to save credentials. For the official split
flow, ask the user to confirm consent so you can complete the flow in a later
turn. Do not run another blocking poll in the foreground.
Starting the identical active flow returns its existing link; a different active
selection for that profile is a conflict, not permission to invalidate its code.
When reusing an existing active flow (`worker_active: true`), report `remaining_seconds`
alongside the deadline with timezone rather than terminating the existing worker;
if little time remains (for example under 5 minutes), explicitly tell the user that
a fresh link can be issued with `retry` once the previous flow expires and releases
its worker lock (`worker_active: false`) if they miss the window.

## Observe or continue

```bash
python3 "<router-dir>/scripts/lark_device_flow.py" status --flow-id "<flow-id>"
python3 "<router-dir>/scripts/lark_device_flow.py" continue \
  --flow-id "<flow-id>" --owner "<current-agent-session>"
```

State defaults to `~/.local/state/lark-cli-router/device-flows/`; an explicit
`--state-dir` must remain outside the update-owned Skill bundle. The directory is
private, and state/lock files use mode 0600. Retain the flow ID with the task;
do not paste state contents, polling `device_code` values or credentials into
chat or logs.

`status` exposes deadline, PID and outcome without raw CLI output or tokens. An
inherited lock covers both the worker and its polling child. If the worker is
lost while its child is still polling, continuation leaves that existing attempt
running. Once no poll is active, `continue` verifies current auth state first;
it reuses an unexpired code only when recovery is still necessary. It never
creates a new grant. The helper is a local background process, with no service
or launchd registration; reboot, host child cleanup or lost network can interrupt it.

`expired` requires a fresh link. Before running `retry`, confirm the previous
worker has released its lock (`worker_active: false`, e.g., `expired`); if `retry`
fails with `previous_worker_still_active`, wait briefly and re-check `status`
instead of terminating the old worker. Use explicit `retry --flow-id "<flow-id>"
--owner "<current-agent-session>" --authorization-confirmed` only within the
same authorization; it retains the original selectors and excludes. Confirm the
`retry` response contains a fresh `verification_url` before delivering it. Never
reuse an expired URL/code. `denied` stops; do not retry a refusal automatically.

## Verify the account, then the business result

`credentials_saved` records the CLI's explicit flag or its documented
`authorization_complete` event after credential/profile storage. It remains
`unknown` when a lost worker leaves only a later auth observation. Independently,
the helper runs `auth status --json --verify` and matches both appId and openId
before reporting `auth_verified`. `wrong_identity` stops all business actions and
new helper attempts that would adopt the other account. Resolve the selected
profile through its account owner and official CLI. An explicit `retry` can then
proceed only if the profile again matches the flow's original appId/openId. Do not
edit raw credentials or silently adopt the newly logged-in account.

Read `poll_exit_code`, `missing_scopes` and the verified status together. A
nonzero exit can coexist with saved credentials and missing scopes. Read the
actual grant before deciding whether another consent attempt is needed. Once the
verified profile has the required scopes, resume the workflow. Continue with
the remaining scopes only while the full grant is an explicit deliverable.
Base any additional approved batch on that profile's actual grant readback.
After consent, run `lark-cli auth status --profile "<profile>" --json --verify`
to confirm the bound identity and granted scopes.

When the CLI completion output or helper `status` reports
`refresh_token_issued`, require `true` to verify issuance. If it reports
`false`, warn that access will require a new login after the access token
expires. If the field is absent, as in v1.0.96, or the helper reports `unknown`,
record issuance as `unknown` and keep renewability unverified. Continue an
ordinary workflow once its identity and required scopes are verified. Browser
completion, `offline_access`, and token expiry timestamps alone do not prove
issuance.

Every helper result leaves `business_read` required. Return to the selected
version-matched domain guide and perform its narrowest authorized target read
with the same explicit `--profile` and `--as user`. Only that result establishes
usable access to the requested resource. Keep unrelated scope gaps separate;
permission denial stops that target/profile/identity route. When the user confirms consent, resume by
reading the original flow and performing that target read as soon as the bound credentials are verified.

## Request edit access to a Minute

Use this route when the user explicitly asks to submit edit-access requests.
Bind the requester using [source account binding](source-account-binding.md).
Read the operator's authorization or account registry named by the local
instructions, even when the user provides a profile or opens this route
directly. Follow its Minute edit-request policy if one is recorded. The eligible
set is the intersection of the current authorized targets and any standing
tenant restriction. If the declared policy cannot be read, keep submissions
blocked until the policy is resolved.

For each target, read Minute metadata for the exact token and compare the
full hostname of `data.minute.url` against that scope. Skip targets with
out-of-scope or unverified ownership. A shared link, a working reader profile
or the requester's active organization does not establish the owning tenant.
Apply this filter before either submission route and on resume.

For in-scope Minutes, use the current Drive guide or
`lark-cli schema drive.permission.members.auth` to check `type=minutes`,
`action=edit` as the requester. A successful `data.auth_result=true` closes
the item as already editable. A successful `false` identifies an item
eligible for a request. A failed or missing read leaves the effective
permission unknown.

Read the installed guide with
`lark-cli skills read lark-meeting/references/lark-minutes-apply-permission.md`.
Use `minutes +apply-permission` as the requester. Check
`minutes:permission:apply` at both the app and user layers. When the app has
the scope and the user needs a grant, follow the authorized login recovery
above. When the app lacks the scope, use the original Minute's native
**Share → Request Edit Permission** entry if available to the same signed-in
requester. Verify the displayed account, organization, Minute, requested role,
and owner before confirming. The owner still decides whether to grant access.
If the entry is unavailable or the platform denies the request, report the
exact blocker for that item.

Record a successful CLI response or native “Request sent” confirmation as
submitted. Recheck effective edit access with the same requester to establish
whether permission has taken effect. If submission was uncertain, reconcile
the request state before retrying. A `false` edit check alone leaves the
submission outcome unknown. Preserve per-item results in a partial batch.
