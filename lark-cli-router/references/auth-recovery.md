# Resume an authorized user login

## Check workflow scopes

For each task-authorized user profile, list the scopes needed for the approved
workflow, including later operations. Compare that list with the app-enabled
scopes from `auth scopes` and the user's granted scopes from `auth status` or an
explicit `auth check` for the required scopes. Use the same explicit `--profile`
for each check. Resolve a missing app scope at the app layer. If the user
already has the required scopes, proceed to target verification without asking
for another login for the workflow.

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
Tell the user to authorize before the displayed deadline; no reply is needed for
the worker to save credentials. Do not run another blocking poll in the foreground.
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
do not paste state contents, device codes or credentials into chat or logs.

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
`refresh_token_issued: false` warns that another login may be needed later.
A missing flag stays `unknown`: `offline_access`,
access-token expiry and refresh-expiry timestamps do not prove issuance.

Every helper result leaves `business_read` required. Return to the selected
version-matched domain guide and perform its narrowest authorized target read
with the same explicit `--profile` and `--as user`. Only that result establishes
usable access to the requested resource. Keep unrelated scope gaps separate;
permission denial stops that target/profile/identity route. When the user confirms consent, resume by
reading the original flow and performing that target read as soon as the bound credentials are verified.
