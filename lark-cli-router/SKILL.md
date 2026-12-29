---
name: lark-cli-router
description: >-
  Routes any Feishu/Lark/Doubao operation, including recording lookup by date (按日期找会议录音), through the version-matched lark-cli domain guide embedded
  in the installed CLI, then executes and verifies the task. Use for 飞书/Lark/Doubao docs, drive,
  sheets, Base, wiki, minutes, meetings, calendar, IM, mail, tasks, approval, apps, auth/scope,
  resource URLs or tokens, and lark-cli troubleshooting. This is the single Lark entry point; use
  ima-copilot instead for Tencent IMA.
metadata:
  requires:
    bins: ["lark-cli"]
---

# Lark CLI Router

Use this as the only model-visible Lark entry point. The CLI's embedded `lark-*`
guides are the version-synced source of truth; this router selects and loads them
instead of copying their domain instructions into another static catalog.

## Boundaries

- Tencent IMA is a different product. Route IMA notes or knowledge-base tasks to
  `ima-skill`, not here.
- Do not load all Lark guides. Select the smallest matching guide set for the
  current task.
- Do not bypass `lark-cli` with browser automation, raw `curl`, or guessed API
  contracts while the CLI or one of its embedded guides covers the task.
- An explicitly authorized request for edit access to a known Minute follows
  [the Minutes access-request route](references/auth-recovery.md#request-edit-access-to-a-minute),
  including the scoped native-page branch when the CLI app lacks the request scope.

## Find an existing recording by date

When Feishu is the known source and the request is to find an existing recording
by date, read [recording lookup](references/recording-lookup.md) before searching.
Use its bounded candidate helper with explicit authorized profiles; do not start
ingest, gap audit or ASR for a playback-link lookup. Preserve a supplied minute
token or meeting ID and use the embedded guide's direct lookup instead.

## Deleted documents and Wiki spaces

When investigating a deletion notice, a missing Wiki space, or an empty recycle
bin, read [deletion and recovery](references/deletion-and-recovery.md) before
concluding that the source cannot be recovered. Keep CLI commands in the current
embedded guides; whole-space recovery may require the authorized admin interface.

## Preserve document layout

When updating a document with manual formatting, changing table widths, or
investigating full-width reading, read [document layout](references/document-layout.md)
before planning a write. Keep command syntax in the selected embedded Doc guide.

## External customer collaboration

For Wiki pages shared with a customer or another external collaboration group,
creating an external group, or granting a group access to an audience's parent
page and its descendants, read
[external collaboration](references/external-collaboration.md) before planning
changes. It also covers inspecting and reusing a group the user created manually.
Use the embedded IM, Wiki and Drive guides for the actual commands.

## Group messages

Send a new message for a standalone notice, handoff, or link delivery. Use the
embedded IM guide's reply action when responding to a specific message, after
verifying its message ID and conversation. Follow the host's Feishu send
authorization for the resolved recipient and content.

## Private original-file delivery

When the user authorizes Feishu/Lark delivery of the original file to their own
DM and the IM attachment exceeds the current upload limit, follow
[private large-file delivery](references/private-file-delivery.md). Use the
existing authorized account and verify the Drive audience before sending.

## Workflow

For authorized bulk page- or minute-permission changes (including cross-tenant grants, export/copy settings, or interrupted permission updates),
read [permission-batch recovery](references/permission-batch-recovery.md) after
the selected version's Drive/Wiki guides. It preserves per-target progress and
separates transient failures from authorization, missing-scope and target changes.

### 1. Confirm the runtime

Run `lark-cli --version`. If the binary is absent, fail visibly and report that
`lark-cli` is required; do not invent another transport or confuse the separate
Skill-install command with a CLI-binary installer.

Set `LARK_CLI_NO_PROXY=1` for every invocation in this environment. When stable
machine-readable JSON is needed, also set
`LARKSUITE_CLI_NO_UPDATE_NOTIFIER=1` and
`LARKSUITE_CLI_NO_SKILLS_NOTIFIER=1` so notices do not pollute the result.

For non-interactive or minimal-`PATH` runners (cron, LaunchAgent, automation
precheck hooks), `lark-cli` is a Node-backed CLI (`#!/usr/bin/env node`), so
running it under a stripped `PATH` (for example without the `node` manager bin
directory such as nvm) fails with exit code `127`
(`env: node: No such file or directory`). Wrap non-interactive invocations with
an explicit `PATH` containing the resolved `node` bin directory and verify the
exact wrapper under `env -i HOME="$HOME" ...` before registering a scheduled
job.

For unattended bot failure alerts or self-DMs from scheduled jobs, pass
`--as bot` explicitly (`lark-cli im +messages-send --as bot --user-id <open_id>`)
and supply the target `open_id` via explicit config/env (or, when resolving the
current user's self open ID from `lark-cli auth status --json`, read
`identities.user.openId` rather than top-level `open_id` or `user.open_id`).

If a managed `lark-cli` wrapper fails before reaching the API due to a local
sandbox or runtime timeout (for example a local `git` or source-probe timeout
inside a restricted sandbox), treat it as a runtime/sandbox boundary error rather
than a document write-gate refusal or missing OAuth scope, and re-run through the
authorized runtime environment.

Before the first target-resource read, follow [source account binding](references/source-account-binding.md).
Reuse the source's authorized profile binding or match its URL tenant against
the user's existing account registry; the active organization alone does not
establish the right account. Keep the selected `--profile` and `--as` explicit
through subsequent calls.

### 2. Select the embedded guide

Run `lark-cli skills list --json`. Match the user's intent and any URL path or
token to the returned `name`, `description`, and `metadata.cliHelp`.

Do not derive the CLI domain by stripping `lark-` from the guide name: exceptions
exist, and `metadata.cliHelp` or the guide itself is authoritative.

Select the guide from the live descriptions. A compatibility guide that delegates
to another Skill is for an explicitly requested legacy name; load its canonical
owner for the task. For a multi-domain request, select a workflow guide or a small
ordered set of domain guides from those descriptions.

### 3. Load the selected instructions completely

Read the selected guide before acting:

```bash
lark-cli skills read lark-doc
lark-cli skills read lark-doc/references/lark-doc-fetch.md
```

The first form prints the guide's `SKILL.md`; the second reads a referenced file.
Read every file the selected guide marks required for the current branch.

Embedded reads reject `..`. Rebase a sibling pointer such as
`../lark-whiteboard/references/x.md` to:

```bash
lark-cli skills read lark-whiteboard/references/x.md
```

Always try `lark-cli skills read` first for Markdown and reference files. If it
returns `reference ... not found`, resolve that exact guide-relative path under
`~/.agents/skills/<guide-name>/`. Before the first such fallback for a guide,
confirm with the host's SHA-256 tool that its installed `SKILL.md` is byte-identical
to `lark-cli skills read <guide-name>`; a mismatch must fail visibly and trigger a
bundle refresh. This explicitly keeps `lark-apps/creative-design/` reachable even
though the current binary does not embed it.

Machine resources under `scripts/` or `assets/` are never embedded, so resolve
them directly in the same installed bundle. If a required file is absent, stop
and report that the disk bundle must be installed or refreshed; do not fabricate
a replacement.

### 4. Inspect, execute, and verify

1. Treat `metadata.cliHelp` as a help recipe, not always a literal command. Run its
   concrete commands; resolve any placeholder from the loaded guide first. If the
   field is absent, use the guide's own commands or the selected domain's `--help`.
2. Prefer a matching `+shortcut`; otherwise use a typed resource command.
3. Before a typed call whose parameters are not already explicit in the guide,
   run `lark-cli schema <service.resource.method>`.
4. Use `lark-cli api` only as the documented escape hatch when no shortcut or
   typed command covers the endpoint.
5. Preserve any explicitly supplied `--profile`; never guess a profile or identity.
   Use `lark-cli whoami` when identity is material or ambiguous.
   Before a read through another existing profile, confirm that it belongs to the
   requesting user and that the profile/read is already authorized. Keep
   `--profile` explicit; do not switch the global profile or enumerate unrelated
   accounts. If ownership is unknown, skip that candidate and report the gap.
   Different app-specific openIds alone do not establish different people.
6. For writes, use `--dry-run` when the command supports a useful preview. If a
   high-risk write exits `10`, present the proposed action and wait for explicit
   human confirmation; never append `--yes` automatically.
   For an existing Base view, resolve each relevant entry through the selected
   guides to its native object type, Base token, table ID and view ID. A Wiki
   node can point to a different Base with the same title. Use the resolved IDs
   of the requested view for the write and readback.
   Use existing audience evidence and, when sharing is in question, check the
   target's access and link settings through the version-matched Drive guide.
   Treat an `external` label as a platform classification. Link readability
   describes access to the linked object. Use direct evidence to identify the
   business audience or a separate publication.
   Apply authorized sorting or filtering in place and keep existing access grants
   and link settings. Treat an action that would expand access as a sharing
   change, even on the same object. Leave an unrelated same-title object or an
   out-of-scope sharing change untouched and continue the independently authorized
   view edit. Handle separately authorized sharing changes through their own guide.
   For a user-identity workflow with later operations whose scopes have not
   been verified, use the [scope preflight](references/auth-recovery.md#check-workflow-scopes)
   before the first operation. Use the same preflight before requesting consent.
7. Separate transport completion from business success. Process exit `0` alone
   does not prove the requested result; for JSON output, inspect `ok` and errors
   as well. Outer `ok == true` does not prove each item succeeded. Do not test for
   a top-level `code == 0`; interpret domain results using the loaded guide.
   For an authorized conversation archive that includes linked materials, derive
   the requested set from every captured root and complete thread-reply page,
   including nested auto-expanded replies; load the current `lark-im` message-list,
   thread-list and enrichment references to interpret pagination and reply errors.
   Extract links and attachment identities from that union of raw message content,
   retaining parent relationships; unfinished pages, omitted replies, recalled
   content and denied resources remain explicit gaps and `partial`, while an
   overview-only request keeps its narrower scope.
   For batches, reconcile each requested resource identity with its returned
   item, error and expected result/artifact. Identify missing, duplicate and
   unrequested items; a duplicate never fills a missing request. Count verified
   successes, explicit failures and missing/unknown results against the request
   total, counting each requested identity at most once; report anomalies
   separately, and report `partial` whenever any requested result is not verified.
8. After a write, follow the selected guide's domain-specific verification
   contract. If it defines none, perform the narrowest independent read that proves
   the requested state changed. A guide that explicitly forbids an opportunistic
   second query takes precedence. Report partial results or missing coverage.
   - Do not guess response wrapper field names when scripting readbacks (for
     example, `im +messages-mget` returns `data.messages`, not `data.items`):
     inspect a live JSON sample or `lark-cli schema` before locking parser keys.
   - Before writing to a Base/Bitable table, inspect `+field-list` so scripts
     skip read-only `formula`/computed columns. After batch `+record-upsert`
     writes, allow brief eventual consistency before a unified `+record-list`
     readback rather than failing immediately on a single-row `+record-get`.

On authentication or permission errors, load `lark-shared` and its embedded
`lark-shared/references/lark-shared-identity-and-permissions.md`. Follow its
user/bot and missing-scope branch, and interpret the current CLI's auth status:

```bash
lark-cli --profile "<authorized-profile>" auth status --json
```

For a required, already-authorized login on an existing user profile, read
[auth recovery](references/auth-recovery.md). Its nonblocking worker returns the
authorization link immediately and saves completion without waiting for the
user's reply; it binds the existing account and independently verifies auth.
The selected domain guide's real target read remains required afterward.

When completing an agent-initiated device flow, inspect the exit status and the
granted and missing scopes as well as the success text. If a nonzero exit and
success text coexist, do not restart the flow or declare success from the text
alone. Read `auth status`, then perform the narrowest real read in the selected
business domain with the explicit profile and `--as user`. Keep unrelated
missing scopes visible as separate limitations; follow the domain guide to
decide whether the required read actually works.

Do not classify `needs_refresh` as unusable login. When the status says it will
auto-refresh on the next user API call, an already-authorized ordinary read may
proceed with explicit `--profile` and `--as user`; let the CLI renew normally.
Do not initiate login, new grants/scopes or manual credential writes merely to
handle that state. A ready token still does not prove target read permission.

Scope an actual target read-permission denial to its target/profile/identity and
stop that route. Do not turn authentication failures or that refusal into retry
loops or browser/raw-API fallbacks.
It does not prove that every other already-authorized profile of the requesting
user is denied. Assess another profile only after the ownership/authorization
check above, and verify its own target result rather than assuming access.

### Download and Sheets pitfalls

- **Sheet cell attachments.** `drive +download` can return HTTP 403 for an
  `attachment.fileToken` from a Feishu/Lark Sheet cell. Use the media download
  endpoint with the same authorized profile and identity.

  ```bash
  lark-cli api GET "/open-apis/drive/v1/medias/<file_token>/download" \
    --output "<relative_file>"
  ```

  Use `docs +media-download` where the embedded guide supports the attachment.
- **Reading Sheet cell attachments and hyperlinks.** `sheets +cells-get`
  returns flattened display strings and can hide embedded attachment
  `fileToken` objects and rich-text link targets. When inspecting, preserving,
  or relocating cell attachments or hyperlinks, read the raw structured grid
  via:

  ```bash
  lark-cli api GET '/open-apis/sheets/v2/spreadsheets/<spreadsheet_token>/values/<sheet_id>!<range>' \
    --as user
  ```
- **Writing external Drive files into Sheet cells (`40402/602134071`).**
  `sheets +cells-set` with `type: "attachment"` only accepts attachment tokens
  already associated with that spreadsheet (for example, relocating an existing
  cell attachment to another column). Passing an external Drive `file_token`
  fails with `40402/602134071` (`all file not has relation`). To link an
  external Drive file in a cell, ensure the Drive file carries the intended
  audience permissions and write a clickable `rich_text` link segment
  (`{"type":"link","text":"<filename>","link":"https://<tenant>/file/<file_token>"}`)
  instead.
- **Input and output file paths (built-in allowlist).** Output flags
  (`docs +media-download`, `drive +download`,
  `base +record-download-attachment` `--output`) and input file flags (such as
  `drive +upload --file <path>`, `sheets +cells-set --writes @<file>`,
  `sheets +batch-update --operations @<file>`, and
  `lark-cli api ... --data @<file>`) enforce the same built-in allowlist: paths
  must resolve under the current working directory, the temp root (`/tmp` on
  Unix; the account's temp directory on Windows), or `~/files`. Paths outside
  those roots (for example an external drive or another workspace directory)
  fail with exit code `2` (`unsafe output path` / `unsafe file path` /
  `is outside the built-in allowlist`). Place or stage the file inside an
  allowed root (CWD, `/tmp`, or `~/files`), `cd` into the file's directory and
  pass a relative filename (the built-in denylist still applies), or pipe via
  `-` on flags that support stdin (such as `--writes -` or `--data -`). The raw
  `lark-cli api GET ... --output ...` form can reach the HTTP request with an
  output path outside these roots.
- **No query strings or fragments in `lark-cli api` paths.** Never append
  `?query` or `#fragment` to the `<path>` argument of `lark-cli api` (it exits
  `2` with `path must not contain a query string or fragment`). Pass all query
  parameters via `--params '{"key":"val"}'` instead.
- **Non-JSON `lark-cli api GET` responses without `--output` pollute CWD.**
  When an endpoint returns non-JSON content such as `text/plain` or binary data
  (for example
  `lark-cli api GET /open-apis/minutes/v1/minutes/<minute_token>/transcript --params '{"need_speaker":true}' --as user`)
  and `--output` is omitted, `lark-cli` does not print the body to stdout; it
  silently writes a file such as `download.txt` into the current working
  directory and prints only metadata JSON
  (`{"content_type":"text/plain","saved_path":"<cwd>/download.txt",...}`),
  which can dirty a Git worktree or service runtime directory. Always pass an
  explicit `--output /tmp/<file>` (or a dedicated scratch/output path) for
  non-JSON / binary / `text/plain` `lark-cli api GET` calls and clean up
  temporary files afterward.
- **Sheet metadata.** `sheets +info` is absent (observed in lark-cli 1.0.96). Use
  `sheets +workbook-info` to list worksheets. To query sheet IDs, titles, and
  grid properties through the Sheets v3 API, run the following command.

  ```bash
  lark-cli api GET "/open-apis/sheets/v3/spreadsheets/<spreadsheet_token>/sheets/query"
  ```
- **Docx `docs +update` v2 flags and targeted image placement.** Legacy v1 flags
  `--mode` and `--markdown` are retired in `lark-cli` 1.0.96+; use
  `--command <op> --doc-format markdown --content <payload>` (inspect
  `lark-cli docs +update --help` when uncertain). To place a local image at a
  specific section inside a document, insert it via `docs +media-insert` and then
  move the returned `block_id` with `docs +update --command block_move_after`.
- **Image upload integrity (pointer-only Git LFS trap).** Uploading a non-image
  file such as a ~131-byte Git LFS pointer text file to `docs +media-insert` or
  `docs +media-upload` can still return `ok: true` and show an `<img>` tag in
  `docs +fetch`, while the live document renders a broken "Click to retry" tile
  with `100x100` block dimensions. Before uploading from a pointer-only LFS repo,
  verify real image bytes/dimensions (hydrate to a temp file via
  `git -c filter.lfs.smudge="git-lfs smudge -- %f" -c lfs.fetchexclude= lfs smudge < <file>`
  without modifying `.git/config`), confirm non-degenerate `width`/`height` on
  readback, and verify actual visual rendering in the document viewer. To repair
  an existing broken image block in place without reordering blocks, upload real
  image bytes via `docs +media-upload --parent-type docx_image --parent-node <block_id>`
  and `PATCH /open-apis/docx/v1/documents/<doc_id>/blocks/<block_id>` with
  `replace_image`.
- **Bulk attachment upload QPS throttling.** Concurrent uploads to Base/Drive
  (for example 6+ parallel workers uploading hundreds of cover thumbnails) hit
  tenant QPS rate limits mid-batch. Default bulk attachment uploaders to
  `<= 2` concurrent workers with exponential backoff retries (`>= 4` attempts)
  and reconcile uploaded vs. failed counts explicitly.
- **Base native formulas/links over polling & `lark-cli base` pitfalls.** When
  derived codes, picklists, or period groupings must update live for editors,
  prefer native Base `formula` fields and bidirectional link (`duplex_link`)
  relations (0-second update) over scheduled external polling scripts; reserve
  external sync jobs for cross-Base mirroring and local/third-party enrichment.
  Observed `lark-cli` 1.0.96 Base constraints:
  - Updating a `formula` field via `base +field-update` uses full PUT semantics
    and requires `--yes --i-have-read-guide` (after reading the embedded
    `lark-base-field-formula.md` guide).
  - `base +record-list` caps `--limit` at `200` (larger values fail with exit
    code 2); paginate via `--page-token`.
  - `base +table-create` requires `style: {"type": "plain"}` on `number`
    fields, and `base +record-download-attachment --output` enforces the same
    CWD / `/tmp` / `~/files` allowlist (pass `/tmp` rather than macOS
    `/var/folders/...`).
  - When deduplicating or renumbering records referenced by bidirectional links
    or carrying attachment thumbnails, update surviving `record_id`s in place
    and delete only unreferenced duplicates; delete-and-recreate breaks linked
    references and drops uploaded attachments.
