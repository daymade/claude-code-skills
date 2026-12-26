# Shared daemon maintenance and conversation recovery

Use this for local Codex upgrades and authorized replacements or restarts of
the shared backend. Routine inspection stays read-only. Reuse passed observations while
their inputs remain unchanged; do not restart a busy service to test this guide.
Account adoption remains in [the OAuth guide](oauth-guide.md#existing-native-owner-recovery).

## Select native updating per component

Default ordinary installations and upgrades to OpenAI's official stable
release channel (`latest`). Use a prerelease or a pinned package when explicitly
requested. Keep fault recovery on the existing package and owner unless an
upgrade is separately authorized.

Identify the actual installation owner, release channel, package pin and
native updater eligibility for each requested component. Use the component's
supported installer or updater. For a general local upgrade, follow the
[coordinated upgrade](#upgrade-the-cli-and-shared-app-server-together) to
determine the scope and when to close the operation.

An official signed package can still be explicitly pinned. An enabled preference
alone does not prove automatic updating: inspect channel-selection evidence,
updater support, the native updater's process and latest result when available.
Keep a missing result unverified; do not force an upgrade of a busy backend just
to manufacture a successful automatic-update observation.

For [the inspected 0.171.0-alpha.5 daemon](https://github.com/openai/codex/blob/rust-v0.171.0-alpha.5/codex-rs/app-server-daemon/README.md#managed-packages),
the native updater requires the stable `latest` selection, an enabled preference
and managed-binary support. An explicit release or `--from-cli` package remains
pinned, including official prereleases. This is an installation/channel limit,
not evidence that official Codex lacks automatic updates. Recheck the selected
version's implementation before applying this conclusion to another release.

If native eligibility conflicts with the user's selected channel, explain the
specific tradeoff and preserve that channel until the user chooses otherwise.
Acceptance of interruptions authorizes the covered restart, not a new recurring
poller. Enabling an application's own updates uses its native owner; a separate
scheduled updater requires an explicit request or an accepted fallback proposal.

## Upgrade the CLI and shared App Server together

A general local Codex upgrade covers the ordinary terminal CLI and its shared
App Server in one operation. Read both versions up front and state the target
and any required server restart. For a component-limited request, check whether
the installation owners can change it independently. Report the coupled
effect and get authorization before changing a shared selection outside the
requested scope. A version query stays read-only. Include the desktop app when
requested and use its own release channel and version.

When resuming an interrupted upgrade, read the existing operation receipt and
live versions before selecting or changing packages. Keep the recorded target
and resume only unfinished work. Finish any pending adoption and continuation
checks even if the target version is already running.

1. Choose one exact release for both components. For a request for the latest
   prerelease (often called “Beta”), inspect current non-draft prereleases at
   [OpenAI's Codex releases](https://github.com/openai/codex/releases). Cross-check
   npm's official [Codex dist-tags](https://registry.npmjs.org/-/package/@openai/codex/dist-tags)
   if the package is published there. Resolve the version and platform asset
   from the official release. Check the exact package for the actual installer
   when tags disagree or lag. A tag named `beta` can point to an older build.
2. Through the ordinary login shell, read `codex --version` and
   `codex app-server daemon version`. Compare the CLI, the daemon's selected
   package and its running version with the target. If all match and package
   provenance is established, skip package changes and go to step 4.
   Before any change, trace the CLI entrypoint and reported `managedCodexPath`
   to their package selectors. A retained legacy daemon can share the
   standalone CLI selector.
   If the selection is shared, assess the daemon impact and follow the
   [work preservation procedure](#bind-the-service-and-preserve-affected-work)
   before changing that selection. Preserve the previous package and recovery
   path for each affected component. Prepare compatible verified packages
   using their installation owners and the
   [package assessment](#assess-the-target-package-before-requiring-patches).
3. Adopt the CLI through its installation owner when needed. Apply the same
   exact release to the App Server through its supported lifecycle when needed.
   For an ordinary stable upgrade, use the native stable daemon update route
   where the selected build supports it. Verify the selected and running
   release after the operation.
   If a shared selector has already adopted the package, restart only when
   necessary for the running daemon to adopt it. When the selected release
   supports `daemon update --from-cli` and the invoking package passes the
   App Server's layout requirements, that route pins the
   package and restarts a running daemon. For an authorized detached update,
   pass `--yes` if the selected release requires it for noninteractive use.
   For an in-service App Server, follow
   the [work preservation and restart procedure](#bind-the-service-and-preserve-affected-work).

   For a Unix standalone CLI resolved from `~/.codex/packages/standalone/`,
   use the exact-release installer for a prerelease. In
   [0.174.0-alpha.9](https://github.com/openai/codex/blob/rust-v0.174.0-alpha.9/codex-rs/tui/src/update_action.rs#L51-L56),
   bare `codex update` invokes the unversioned installer with the stable
   default (`CODEX_RELEASE=latest`). Recheck that behavior for the target
   release. If standalone comes first on `PATH`, running
   `npm install -g @openai/codex@alpha` under nvm/npm leaves the ordinary
   standalone CLI selected.

   1. Download `install.sh` from the exact official release and verify it
      against its published release asset SHA-256. Choose the archive owner
      before downloading the platform package. For a local-only installation,
      check that the installer verifies the archive against the release's
      `codex-package_SHA256SUMS` and let it fetch the package once.
      If the managed fleet has a verified archive cache and a staging procedure,
      load it before local installation. Reuse the same archive for the standalone
      release and the fleet. Check the exact installer's completeness predicate
      and its support for adopting a complete staged release. In the ordinary
      login shell, run
      `CODEX_NON_INTERACTIVE=1 sh ./install.sh --release <exact-version>`.
      When staging a release, verify that the installer adopted it without
      fetching the archive again. Re-resolve `codex` and verify its version,
      binary signature and required package companions.

      A staged archive still leaves the installer's release metadata request.
      Keep the official installer's default metadata source order. If it fails,
      probe the exact release metadata URL from the target with strict TLS
      through its approved egress. Distinguish a proxy connection failure from
      a GitHub API response with exhausted rate limits. Use a verified
      task-scoped proxy when needed and resume from the existing staged package.
      Record public metadata requests separately from platform archive bytes.
   2. From that verified CLI, run
      `codex app-server daemon update --from-cli --yes` after the package
      layout and work-preservation checks above. The command copies and
      pins the package and restarts the running App Server.

4. Complete local adoption only when the ordinary CLI, the daemon's selected
   package and the running backend all read back the target. Verify package
   provenance and process identity as described in
   [adoption verification](#verify-adoption-then-each-requested-continuation).
   If the daemon was intentionally stopped, verify its selected package and
   report that the running version has yet to be checked. If the operation
   cannot converge, use a supported recovery path when safe and report the
   observed versions and remaining gap.
   Verify the local client through the running App Server and complete the
   [fleet parity check](#verify-managed-fleet-parity) before closing the upgrade.
   If the CLI and daemon have independent selectors, the verified CLI is on the
   target release, and the fleet preflight passes, authorized worker work can
   proceed while the App Server waits for an idle window. Before restarting,
   apply the [work-preservation check](#bind-the-service-and-preserve-affected-work)
   to any fleet job launched from the service.

## Verify managed fleet parity

Before propagating a default, compare the user's requested model family
with the effective `config/read` from a fresh App Server in the intended
home. A running conversation can have its own model. For a request such as
“latest in this family”, use the current account's `model/list` and release
evidence. Check the selected model's supported reasoning efforts too.
Do not carry an unsupported effort over from another model.

If the saved default changes again, correlate the configuration modification
time with model-selection events (for example `codex_tui::app::model_defaults`
on builds that log it). A terminal selection can persist both settings.
Check for an explicit newer user choice before restoring anything. For an
authorized correction, back up the user config, then use the installed
server's `config/batchWrite` with the user layer's `expectedVersion` to
change only the intended keys. On conflict, read the new layer before deciding.
Verify the effective pair in a new process before sync and at final readback.
For a one-off choice, use `codex -m <model>` at launch.

If the operator manages remote Codex workers alongside this controller, reuse
current evidence only if it verifies both the target CLI version and model parity
with the controller for every online authorized worker. If either check is
unverified, use the operator's configured, authorized fleet rollout procedure or
skill to sync those workers while preserving OAuth credentials and active login
state. After rollout, verify each online authorized worker's CLI version and
model against the controller. Keep confirmed-offline workers in the fleet report
as pending. Report fleet work as incomplete if the required procedure is
unavailable or either parity check remains unverified.

## Bind the service and preserve affected work

1. Resolve the ordinary CLI through its owning shell. Inspect that exact
   executable's `app-server daemon version`, `update --help` and `restart --help`.
   Bind the selected `CODEX_HOME`, control endpoint, daemon PID/birth, actual
   executable/hash and selected package. CLI and backend versions can differ.
   An explicit managed launcher may select a third package; do not silently
   replace it or infer its adoption from the ordinary entry.
2. Discover the affected sessions through the current host's native tools.
   Preserve SID, cwd, latest turn, pending input, in-flight command handles and
   work/recovery locations. Check discovery pagination and truncation; report
   uncovered sessions instead of claiming the inventory is complete.
   For an idle-window upgrade, bind the native session inventory to the exact
   server, including active threads outside the recent-thread view. Use native
   thread status to decide when the window opens. An active ephemeral thread
   stays active when the server does not expose its turn history. Record that
   detail as unavailable and keep waiting. Re-observe the same owner before
   restarting if pagination or a status read fails.
3. Confirm the current user's authorization covers this exact service and
   possible task interruption. For an official upgrade whose interruption the
   user accepts, notify affected writers and retain available recovery locations;
   do not wait for every root, child or Goal to become idle or acknowledge a
   global checkpoint. Client reconnection and server recovery are separate
   mechanisms: inspect the selected versions' behavior, then verify the actual
   result rather than assuming either universal recovery or inevitable loss.
4. If interruption is forbidden or not covered by existing authorization,
   coordinate a bounded window through the host's native messaging and installed
   coordination protocol. A concrete unrecoverable external write or explicit
   user exclusion still stops its dependent action; an active turn, child or
   peer request to wait alone does not override the user's accepted interruption.
   Preserve work and keep services and publishers outside the selected backend
   untouched. Do not independently kill their processes or reset/pause Goals.
   Custom enhanced-generation migrations retain their owner's drain and snapshot
   contract; do not import that contract into ordinary official upgrades.
5. Retain the previous complete package and its supported recovery command.
   Keep credentials, hooks, config and conversation history in their existing
   owner. Preserve an operation record with source/target identities and output
   paths before changing the backend.

## Classify reconnect failures at the local boundary

Bind each affected and comparison client separately to its actual runtime,
`CODEX_HOME`, control endpoint, executable version and App Server PID with
process birth identity. Use the existing [session identity gate](oauth-guide.md#check-existing-sessions-separately)
when attributing a session. A second client on a different daemon or an embedded
server can succeed while the original local service is unavailable. Several
clients reporting the same timeout may share one failed local daemon.

| Evidence on the affected path | Next step |
|---|---|
| The exact old PID and birth identity are gone or the PID was reused, the original socket returns `ECONNREFUSED`, and no replacement owner is serving it | Confirm the managed service is stopped and recovery is intended. Use the authorized native start below. |
| The same process is alive but its bound socket target is missing or refuses connections | Diagnose the live owner and endpoint. For a missing temporary socket target, use the [dangling socket procedure](#fault-driven-restart-dangling-privatetmp-control-socket). |
| The client completed its local handshake and the affected attempt records failure at the upstream transport or model endpoint | Follow [model-request diagnostics](model-request-diagnostics.md). |
| Client binding, process identity, endpoint or failure stage is unverified | Keep the cause unknown and continue read-only evidence collection. |

Record the last confirmed healthy event, first observed failure and client
timeout as separate timestamps. A client timeout dates the end of that attempt.
Attribute exit timing or cause only to evidence for the original process, such
as an exit status, signal, crash report or lifecycle event. Keep the trigger
unknown when that evidence is absent.

For a confirmed stopped service, check the selected version's native lifecycle
and recheck the owner and stop intent. If recovery is authorized and supported,
run the idempotent `codex app-server daemon start` once through the same owning
entry and `CODEX_HOME`. Read back the managed process and a successful handshake
on the original endpoint. Then require a complete model response and a successful
terminal turn event on that endpoint (for example `turn/completed` with completed
status). Preserve original tabs and sessions. Use
[Ghostty's tab acceptance](https://github.com/daymade/claude-code-skills/blob/main/ghostty-use/references/restore_mechanics.md#verify-codex-reconnect-in-an-open-tab)
to verify original window continuity separately.

Check startup and reconnect in the actual client build. In
[0.181.0-alpha.18 startup](https://github.com/openai/codex/blob/rust-v0.181.0-alpha.18/codex-rs/tui/src/startup_orchestration.rs),
an eligible fresh TUI can start a local daemon. Its
[open-session reconnect](https://github.com/openai/codex/blob/rust-v0.181.0-alpha.18/codex-rs/tui/src/app/reconnect.rs)
retries the existing endpoint. A successful new TUI leaves the recovery of
existing tabs to be checked.

**Automatic recovery admission.** In an isolated test of this lifecycle, an
outside check found the old owner gone. A manual `stop` then cleared the record,
and the subsequent `start` brought the service back. Serializing individual
lifecycle commands still leaves that outside check exposed to a race. Before
automating recovery, require native validation of the expected owner and stop
intent under the same lifecycle lock, or a separately authorized single owner
that serializes stop and recovery decisions. Recheck support in the deployed
version. Keep observation read-only while that condition is unmet.

## Fault recovery: workspace routing discovery timeout

When client bootstrap reports
`account/read failed: workspace routing discovery timed out (code -32603)`,
classify it as a potentially transient startup failure, not proof that the shared
daemon is broken. Capture the actual stderr and bind the affected SID, cwd and
unique runtime through the [existing-session evidence recipe](oauth-guide.md#check-existing-sessions-separately).

Through the ordinary owning shell, read `codex app-server daemon version` and
compare the CLI, selected managed package and running backend versions. A
successful response establishes control-plane readback only; it does not prove
model-request health or that every client route is usable. Without an independent
restart trigger, do not restart a responsive busy backend merely to see whether
this error disappears.

For an authorized Ghostty batch restore, load `ghostty-use` and follow its
[serialized original-shell retry and delayed full-set reconciliation](https://github.com/daymade/claude-code-skills/blob/main/ghostty-use/references/restore_mechanics.md#diagnose-empty-shell-tabs-after-new-window-restore).
Outside Ghostty, use a bounded retry only through the existing authorized client
owner while preserving the original SID and cwd. If the same timeout persists,
stop retrying and diagnose the actual transport, routing and daemon state before
choosing a lifecycle action. Keep the deterministic `-32600` lineage refusal on
its separate continuation route.

A live batch restore once recovered from this error through serialized retries
while daemon version readback stayed responsive, without a daemon restart. That
observation supports this bounded path; it neither establishes launch concurrency
as the root cause nor guarantees that every `-32603` is transient.

## Fault-driven restart: fd exhaustion

When Codex hooks or child spawns fail with `Too many open files` while the
system itself is nowhere near its limit (`sysctl kern.num_files` vs
`kern.maxfiles`), suspect the shared daemon leaking descriptors. Count the
daemon's own fds (`lsof -n -w -p <pid>`): a leaked daemon carries thousands,
dominated by PIPE entries plus IPv4 rows to the proxy TUN fake-IP range
(198.18.0.0/16 here) that are never reaped.

Before restarting again, distinguish the leak from a reconnection burst. Every
client reconnects at once after a daemon replacement, so fd counts spike for
minutes and then decay; sample `lsof` at two or three instants. Monotonic
growth over hours that never recovers is the leak; a peak that decays toward
the live-client count is not.

Restart route: run the host kill-gate origin check, SIGTERM, then read back.
A draining daemon can stall on dead proxy connections — if the fd count barely
moves for minutes, send a second SIGTERM; it exits promptly. Bring the backend
back with `codex app-server daemon start`, then read back the new PID and fd
baseline (observed ≈100–200 on 0.171.0-alpha.5 with few live clients). When
the trigger recurs, record it as
a product bug for upstream instead of adding a restart schedule.

## Fault-driven restart: dangling `/private/tmp` control socket

On macOS, periodic `/tmp` cleanup can unlink the control socket file under
`/private/tmp/codex-daemon-<uid>/<hash>` while the shared daemon process stays
alive with an unlinked file descriptor. The stable symlink
`~/.codex/app-server-control/app-server-control.sock` then points to a missing
path (`ENOENT`), causing control-plane clients to report the shared owner as
unavailable even though the daemon PID is still running.

Verify read-only before restarting: `readlink ~/.codex/app-server-control/app-server-control.sock`
and confirm the target path does not exist while `lsof -n -w -p <pid>` shows
the daemon still running. Recover cleanly with `codex app-server daemon restart`,
then read back that the symlink target exists and responds normally.

## Execute through the supported lifecycle

### Assess the target package before requiring patches

Before downloading or moving a large release package, check for an already verified
official artifact near the producer and consumer. Cross-machine copies follow
[tunnel-doctor's transfer preflight](https://github.com/daymade/claude-code-skills/blob/main/tunnel-doctor/references/transfer-path-preflight.md)
before payload transfer; retain live progress and verify the complete archive's
release identity, size and checksum at the consumer. A slow transfer does not by
itself prove DERP or WAN use.

Load the separate `tunnel-doctor` Skill to resolve its bundled helper. If it is
absent, use the Skill installation workflow or the linked manual evidence path;
do not assume another plugin's cache is a sibling of this suite.

When reusing a staged package, check the selected installer's full completeness
predicate, including launcher aliases as well as `bin/codex` and companion tools.
A correct executable alone can still cause the installer to redownload an incomplete
layout. Preserve the previous complete package and use the official adoption path.

Record the invoking client's version/provenance separately from the running
App Server's executable and package provenance. An official backend can serve
a locally patched client; neither component's version or signature establishes
the other's identity. A version mismatch is a compatibility question, not by
itself an upgrade failure.

Judge package provenance from its actual executable, official signature and
complete package manifest, not its directory name. The official installer can
copy signed release bytes into a `local-<digest>-<target>` directory for
`update --from-cli`; that name does not establish a custom build. A standalone
CLI package may omit companions needed by the daemon: verify the complete
official package closure before using it as the update source.

For the requested release channel, inspect the target official package and the
controller's actual compatibility checks against the capabilities the user needs.
Existing support pinned to an older version proves an adapter coverage gap;
it does not prove that the new official backend lacks the required APIs.
Separate same-owner browser OAuth from optional per-request account admission
and preserved-recovery extensions. Verify each requested capability before
requiring a custom build or proposing a port. Missing custom lifecycle flags
alone do not establish that every supported official upgrade route is unsafe;
apply the affected-work and recovery checks in this guide to the chosen route.

Scope each local patch to its demonstrated defect. A patch keeping ordinary
MCP OAuth File-mode logout away from Keyring does not establish a prerequisite
for primary-account switching or quota inspection. Retain it when that storage
contract is required and the target upstream still fails it; otherwise assess
the official package without importing that patch as an Account Manager need.
Do not change the user's release-channel preference as a side effect of this
assessment. Keep an untested target's compatibility explicitly unverified.

For the inspected 0.165/0.166 and 0.169.0-alpha.3 CLI, these commands have different effects:

| Command | Effect |
|---|---|
| `codex app-server daemon update` | Select the official production package, remove a local package pin and restore the production update route; a running backend may restart. |
| `codex app-server daemon update --from-cli` | Copy and pin the invoking complete package, whether official signed release or local build, and restart the backend. Verify provenance separately. |
| `codex app-server daemon restart` | Restart the selected backend; this alone does not return a patched package to official bytes. |

Recheck help and implementation when versions differ. A graceful shutdown can
force termination after its grace period; the command does not prove a busy
backend recovered successfully. Use the authorized official lifecycle for its
accepted interruption; never hand-edit the `current` package link, independently
kill other sessions, or change account/home to make the operation pass.

Run the chosen command once through the bound entry and context. Persist
stdout, stderr and terminal exit status outside the backend being replaced.
When the caller itself uses that backend, use a task-owned detached process
whose receipt survives disconnection. On POSIX, launch the receipt-writing
worker through Python `subprocess.Popen` with `start_new_session=True`,
`stdin=subprocess.DEVNULL` and stdout/stderr directed to a task-owned file.
Preserve the authorized shell, arguments, environment and working directory.
Have the worker record its PID and start time before invoking the lifecycle command,
then record the exit status and version readback. Confirm the worker's start
receipt before treating dispatch as started. Keep the previous package and
recovery command reachable from the same receipt directory. Authorization for
the lifecycle command is required before launching the worker.
On timeout, disconnect or missing result, reconcile this same operation,
selection and process before retrying. Do not launch a second update to find
out whether the first one succeeded.

When the user asks to wait for in-flight work, check which other upgrade jobs
are children of the server being replaced. Finish and verify those jobs before
the restart, or launch them independently from the start. Re-check server
identity and active sessions just before the lifecycle call. Preserve the
initiating turn's handoff too. The official lifecycle can interrupt that turn
after the shutdown grace period, even when the other sessions have finished.

## Verify adoption, then each requested continuation

Read back the selected package, provenance/hash, actual replacement process and
backend version through the original endpoint. Check the ordinary login-shell
entry separately. Distinguish official release bytes from the production update
route: an explicitly selected official prerelease can remain pinned by
`--from-cli`. Verify production selection/updater state only when returning to
that route is requested; do not remove a prerelease pin merely to make this check
pass. Equal version text can hide different local bytes. Retained source branches
do not activate them.

When an account controller pins the daemon's executable or PID/birth, prepare
its supported replacement binding and reload the actual consumer after the new
owner is available. Verify the original session-bound candidates and account;
writing configuration alone does not establish controller adoption. A controller
version allowlist gap is not proof that the official native API needs a patch.

For each session whose continuation is claimed, inspect its original SID/cwd
and turn boundary. Require a new message or completed tool execution after the
replacement; `active`, a loaded thread or an unchanged SID alone is not enough.
If the host already restored that same conversation into the current context,
continue from it and reconcile current state before repeating a write. Do not
send another "continue" to a running, completed or user-paused task.

When automatic recovery is missing, keep it unverified and use the separately
authorized [original-session continuation route](oauth-guide.md#continue-the-bound-original-sessions).
Do not edit rollout/database records or create replacement Goals. Check Goal
status separately: a recovered turn does not establish that a previously
blocked Goal regained automatic continuation.

Keep exact operation receipts and retained source branches in the operator's
private archive; this guide carries the reusable procedure.
