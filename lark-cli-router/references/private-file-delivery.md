# Deliver a large original file to the user's own Feishu DM

Use this when the user authorizes delivery to their own Feishu/Lark DM and the
original exceeds the IM attachment limit. Confirm the intended recipient and
that a private Drive link satisfies the request. For conditional fallback,
check that the user's stated condition is met.

## Bind the recipient and upload

1. Follow [source account binding](source-account-binding.md). Match the
   approved recipient's recorded open ID against the selected profile's
   `whoami` user identity and verify the approved bot's existing DM
   relationship. Open IDs are app-specific. Keep the profile explicit for
   every call and use the router's normal runtime environment flags.
2. Record the local original's byte length and SHA-256. Read the current
   `schema im.files.create` and embedded `lark-drive/references/lark-drive-upload.md`.
   In CLI 1.0.96, IM file upload is limited to 30 MB and `drive +upload` uses
   automatic chunking above 20 MB. Run `drive +upload --as user --file ./original.mp4`
   from the original's directory, using the actual relative path. Omitting the
   destination uploads to the user's Drive root. Confirm the authorized tenant
   and destination before upload, including any known sharing defaults. Use
   this route only in the user's own Drive.
3. Record the returned file token, version when present, and canonical URL.
   Run `drive files list --as user --params '{"user_id_type":"open_id"}'` after
   inspecting its schema. Match the new file's token, canonical tenant and
   owner open ID to the selected profile.

## Confirm private access before sending

1. Run `drive +permission-get-setting --as user --token "$file_token" --type file`
   and `drive +member-list --as user --token "$file_token" --type file`.
   The personal root and a sole owner entry can coexist with
   `link_share_entity=tenant_readable`. Require `link_share_entity=closed`,
   `external_access_entity=closed`, and only the intended owner in the
   effective audience. Resolve unexpected collaborators or inheritance before
   sending.
2. If link or cross-tenant sharing is enabled, keep the link undistributed.
   Load the embedded `lark-drive/references/lark-drive-permission-guide.md`
   and inspect `schema drive.permission.public.patch`. For the exact new
   file, preview `drive permission.public patch --as user` with
   `--params '{"token":"<file_token>","type":"file"}'`,
   `--data '{"link_share_entity":"closed","external_access":false}'`,
   and `--dry-run`. When the user has explicitly authorized this original for
   themselves alone, apply `--yes` to that exact new file if the preview only
   narrows the default to the approved audience and the CLI confirmation gate
   is satisfied. The existing self-only authorization covers that narrowing.
   Changing an existing file or another party's grant requires authorization
   for that exact change. Read both settings and members again. A denied
   change or uncertain audience stops delivery on this route.

## Send once and verify from the recipient side

1. With the recipient's user identity, run
   `drive +download --as user --url "$file_url" --output ./verified-original.mp4`
   with a unique name in an authorized scratch directory. Compare the
   downloaded byte length and full SHA-256 to the original. This confirms
   owner access after the permission check and verifies the delivered bytes.
2. Preview the approved bot and message using
   `im +messages-send --as bot --user-id "$recipient_open_id" --markdown "$message" --idempotency-key "$delivery_key" --dry-run`.
   Include the exact verified file URL. Send one message and keep the key and
   message ID. If the result is ambiguous, check the existing DM before a
   retry. Reuse the key within the CLI's documented deduplication window and
   stop if you cannot establish a single delivery.
3. Run `im +messages-mget --as user --message-ids "$message_id" --no-reactions`
   with the same profile. Check the expected sender and exact file URL in the
   recipient-facing DM. Re-read the file's link settings and collaborator
   list before reporting private delivery. Return the message deep link when
   available and the intended audience is confirmed. Verify a lock-screen
   banner or phone notification independently on the receiving device before
   reporting it as observed.

If post-send readback shows a chat collaborator, resolve its exact ID and
audience with the current IM guide. Within that chat, search for the exact
file token and compare the message's sender and time with the private DM.
A later share by the owner is a separate action. Preserve it and report the
current audience accurately. If the grant remains unexplained or exceeds
authorization, stop further sharing and report it. Change an existing grant
only under authorization for that exact change.

If a step fails, retain the acquired file or message ID and report where
delivery stopped. Resume from readback before creating another upload or DM.
An alternate channel, derivative file, permission change or cleanup requires
authorization for that action.
