# Browser QR Checkout & Recovery SOP

Thin-orchestrator operating procedure for browser-driven balance checks,
QR-only mobile checkout, order-bound expired QR reissue, and receipt-verified
post-payment recovery.

Compose with the user's installed browser automation Skill (such as
`ego-browser` or `ego-lite-use`) when present; read that Skill's guide first
for exact browser CLI/API invocations and TaskSpace lifecycle rules.

**Cold-start fallback (when no dedicated browser Skill is installed):** Use the
host's authorized interactive browser/MCP tool if available; otherwise instruct
the user to open `console_url` / `topup_url` directly, supply the observed
opening balance / QR screenshot, and run the deterministic registry, receipt,
renderer, and hook helpers locally. Never fabricate live browser readings.

---

## Step 1 — Verify Browser Profile & TaskSpace

1. Run `profiles()` and `listTaskSpaces()` before creating any tab or TaskSpace.
2. Bind `resolved_browser_profile` returned by `provider_registry.py resolve`
   (precedence: `credential_ref.browser_profile` > `provider.browser_profile` >
   `preferences.default_browser_profile`). **Never assume `isDefault: true` is
   the user's intended profile.**
3. If `resolved_browser_profile` is `null` or does not exist in `profiles()`,
   stop and ask once rather than opening a TaskSpace under the wrong profile.
4. Load supplemental `extra_doc_paths` only when provider-specific billing UI
   quirks or invoice notes are needed; they never block readiness.

---

## Step 2 — Log In Without Leaking Credentials

1. Navigate to `console_url` and check whether `account_identifier` is already
   signed in.
2. If login is required, follow `credential_ref.kind`
   (see [provider-schema-and-hooks.md](provider-schema-and-hooks.md)):
   - `markdown_file`: read `path` inside browser-script memory, select the
     `section_hint` Markdown heading subsection when the file holds multiple
     accounts, extract via `email_pattern` / `password_pattern`, and fill form
     inputs directly. Never echo credentials or write temp files.
   - `browser_autofill`: open `origin_hint` in `resolved_browser_profile` so
     the browser populates saved credentials (preferred whenever available).
   - `env_var` / `keychain` / `password_manager_cli`: resolve strictly inside
     in-memory script execution; never pass secrets in visible shell args.
   - `manual_handoff` (or whenever CAPTCHA, 2FA, passkey, SSO, or tool-log
     isolation blocks secret-free login): **never bypass anti-bot or auth
     gates**. Hand the TaskSpace to the user, wait for confirmation, then
     re-read the live page to confirm the signed-in account matches
     `account_identifier`.

---

## Step 3 — Read Opening Balance & Compare Channels

1. Record `opening_balance` (exact numeric value + currency) from the live
   dashboard.
   - For `check-balance` mode: report `opening_balance`, close the temporary
     TaskSpace (`finish({ keep: [] })` + `listTaskSpaces()` readback), and stop.
2. For `topup-qr` mode, navigate to `topup_url`.
3. Inspect every available payment channel and fee/FX note before starting
   checkout (WeChat Pay QR, Alipay QR, card surcharges, currency conversion).
4. **Unified QR-only payment rule (no exceptions):** This Skill prepares
   QR-based / human-confirmed checkout ONLY and **never** clicks final payment
   confirmation on a saved bank/credit card. If the provider only supports
   saved cards with no scannable QR / hosted-checkout handoff, **STOP** and
   hand the open browser TaskSpace to the user to complete payment manually.

---

## Step 4 — Verify QR-Only Action in Embedded Checkout & Capture QR

Many API providers embed Stripe or a payment aggregator inside an iframe:

1. Enter the requested recharge amount (`expected_credit`) and select the
   scannable QR channel (WeChat Pay / Alipay).
2. **Verify before clicking `Continue` / `Pay`:** Confirm explicit on-page
   evidence inside the checkout frame that clicking the button only creates or
   displays a scannable QR code (for example, QR payment method actively
   selected + text such as `"You will be shown a QR code"` or a QR generation
   step). Never click an ambiguous `Pay` button when a saved card is selected.
3. Wait out any `Processing` spinner until the QR `<img>` / `<canvas>` renders
   with non-zero dimensions, and record the **provider order ID / invoice ID**
   (or non-secret order creation evidence).
4. **Strip secrets before logging URLs:** Remove query strings, URL userinfo,
   and checkout session path segments (`cs_live_<session>`, `?token=`,
   `?secret=`) before printing any URL or snapshot note.
5. Capture a clean PNG screenshot of the rendered QR region.

---

## Step 5 — Render Mobile QR Card & Persist Order Receipt

1. Run `scripts/render_qr_card.py` to enforce pre-decode resource caps (32 MiB
   input, 64M pixels from `IHDR`, bounded zlib), decode and crop via a single
   canonical pure-stdlib PNG pipeline with pixel-exact nearest-neighbor scaling,
   strip ancillary PNG text chunks, verify Orca's 8 MB image and 512 KB HTML
   budgets, preflight target paths (no symlinks or directories), and publish
   with backup-preserving rollback (if HTML publish fails, restores prior PNG
   and reports `rollback_succeeded: true`; if restore itself also fails,
   preserves the prior PNG backup at `preserved_backup_path` and exits `2`
   with `publish_rollback_incomplete` and `rollback_succeeded: false`):
   ```bash
   python3 <skill-dir>/scripts/render_qr_card.py \
     --screenshot "<raw-screenshot.png>" \
     --output-dir "${ORCA_CHAT_SCRATCH_DIR:-<output-dir>}" \
     --name "<provider-slug>-qr-01" \
     --crop "x,y,w,h" \
     --scale 2 \
     --provider-name "<Display Name>" \
     --account "<account_identifier>" --mask-account \
     --current-balance "<opening_balance>" \
     --credit-amount "<expected_credit>" \
     --payable-amount "<payable-amount>" \
     --fee-note "<fee-comparison-note>" \
     --payment-method "WeChat Pay QR" \
     --emit-orca-html
   ```
   - **Shareable card hygiene:** Pass `--mask-account` (renders e.g.
     `u***r@example.com`) or omit `--account` whenever the QR card might be
     shared or viewed in a chat transcript.
   - When `ORCA_CHAT_SCRATCH_DIR` is set (and `qr_output_mode` is `"auto"` or
     `"orca-html"`), pass `--emit-orca-html` and put the returned
     `orca_visual_directive` on its own line outside any code block; otherwise
     omit `--emit-orca-html` and deliver the PNG path.
2. **Persist the non-secret order receipt immediately** using the `qr_png_path`
   and `pixel_sha256` returned above so recovery works even in a brand-new
   session:
   ```bash
   python3 <skill-dir>/scripts/provider_registry.py save-receipt \
     --slug "<slug>" --account "<account_identifier>" --currency "<currency>" \
     --opening-balance "<opening_balance>" --expected-credit "<expected_credit>" \
     --order-id "<order-id>" --order-evidence "<non-secret-order-summary>" \
     --qr-path "<qr_png_path>" --qr-pixel-sha256 "<pixel_sha256>" \
     --phase awaiting_payment
   ```
3. **Keep the browser TaskSpace open** and **STOP** for human QR scan.

---

## Step 6 — Re-Issuing an Expired QR (`reissue-qr`)

1. Run `provider_registry.py resolve --provider <slug> --mode reissue-qr` first
   to confirm a matching prior receipt (`prior_receipt`) exists. If `resolve`
   exits `3` with `receipt_status == "missing_prior_receipt"` (or
   `identity_mismatch`), **STOP**: either locate and persist the prior order's
   receipt via `save-receipt` (with prior order/QR evidence), or switch to
   `--mode topup-qr` if the user wants a brand-new standalone order with no
   prior receipt.
2. Navigate **fresh** to `topup_url` and generate a brand-new payment order.
   **Primary freshness proof:** confirm a new provider order ID / checkout
   order record (`new_order_id != prior_order_id`; never reuse an expired
   modal).
3. Run `scripts/render_qr_card.py` with a new `--name` (up to 80 chars, e.g.
   `<slug>-qr-02`).
   - When `resolve` reports `prior_qr_available: true` (`receipt.qr_path`
     exists locally), pass `--previous-qr "<prior-qr.png>"`. The renderer
     decodes and crops standard PNGs exclusively through its single canonical
     pure-stdlib pipeline (guaranteeing identical `pixel_sha256` regardless of
     `PATH`) and exits `2` (`duplicate_qr_pixels`) if visual QR pixels are
     unchanged — even when PNG metadata or compression differ.
   - When the prior receipt has `order_id` / `order_evidence` without a saved
     `qr_path` (or the earlier PNG is unavailable, `prior_qr_available: false`),
     the verified new provider order ID (`new_order_id != prior_order_id`)
     remains the primary freshness proof: omit `--previous-qr` and record an
     explicit note in the new receipt's `--order-evidence` (never fabricate a
     dummy `--previous-qr`).
4. Update the persisted receipt (`save-receipt` with the new `order_id`,
   `qr_path`, and `qr_pixel_sha256`), deliver the new card, keep the TaskSpace
   open, and **STOP** for human scan.

---

## Step 7 — Verify Settlement, Teardown & Recovery (`confirm-and-recover`)

1. **Resolve with active receipt & follow `next_action`:** Run
   `provider_registry.py resolve --provider <slug> --mode confirm-and-recover`
   to load `receipts/<slug>.json` (capturing `receipt_id` and `order_id`) and
   verify its `account_identifier` and `currency` match the registered profile.
   - If `receipt_status` is `"missing"` or `"identity_mismatch"` (exit `3`),
     **STOP** and reconcile with the user; if recovering a legitimate order
     whose receipt was not saved earlier, persist an initial `awaiting_payment`
     receipt with `save-receipt` (including `--order-id` or `--order-evidence`)
     before continuing.
   - Inspect `receipt_phase` and `next_action` returned by `resolve`:
     - `hook_dispatching`, `hook_executed`, or `hook_uncertain`
       (`next_action == "verify_only"`): **skip `verify-settlement` and
       `run-hook --execute`** (never repeat POST) and go directly to Step 7.4
       `--verify-only`!
     - `hook_dispatching` / `hook_uncertain` with
       `next_action == "manual_reconciliation"` (no `verify_url`): **STOP** and
       ask the user to verify the gateway state.
     - `verified` / `complete`: skip directly to Step 7.5 closeout.
2. **Verify exact order-bound settlement (`receipt_phase == "awaiting_payment"`):**
   Refresh `console_url` and billing/order history, confirm the specific bound
   order (`order_id`) is paid, read live `closing_balance` AND observed billing
   currency, and run:
   ```bash
   python3 <skill-dir>/scripts/provider_registry.py verify-settlement \
     --slug "<slug>" \
     --expected-receipt-id "<receipt_id>" \
     --expected-order-id "<order_id>" \
     --currency "<observed-currency>" \
     --closing-balance "<closing_balance>" \
     --order-paid-confirmed --mark-confirmed
   ```
   - `verify-settlement` binds the attestation to `--expected-receipt-id` and/or
     `--expected-order-id` (exit `3` `receipt_order_mismatch` if another order
     replaced the receipt, leaving the replacement untouched), verifies live
     `--currency` against `receipt.currency` (required when the profile has no
     currency configured), checks `closing - opening >= expected_credit`, and
     requires `--order-paid-confirmed` when `--mark-confirmed` is set. On exit
     `3` (`reconciliation_needed`), **STOP** and report the exact mismatch or
     shortfall — do **not** run downstream recovery hooks.
3. **Close temporary browser TaskSpace:** Call `finish({ keep: [] })` (or the
   active browser tool's close primitive), then call `listTaskSpaces()` to read
   back and verify closure.
4. **Execute or verify declarative `post_topup_hook`:**
   - Preview first if unchecked this session: `run-hook --slug <slug> --dry-run`
     (fails closed with exit `2` if auth cannot be resolved).
   - When `receipt_phase == "balance_confirmed"`: run
     `run-hook --slug <slug> --execute`. Under an exclusive OS file lock, it
     persists `phase = "hook_dispatching"` BEFORE sending POST, transitions to
     `hook_executed` after POST 2xx (before calling `verify_url`), `hook_uncertain`
     on HTTP 5xx or uncertain post-send transport errors (exit `3`), and
     `verified` when readback passes (exit `0`).
   - When `run-hook --execute` returns **exit `4`** (`write_succeeded: true`,
     receipt at `hook_executed` or `hook_dispatching`) or **exit `3`**
     (`hook_uncertain` / `hook_reconciliation_needed`), or when a fresh session
     sees `next_action == "verify_only"`: do **not** re-run `--execute` (it
     fails closed to prevent duplicate writes); wait briefly and run
     `run-hook --slug <slug> --verify-only`, checking BOTH `endpoint_verified:
     true` AND `order_recovery_confirmed: true` (if `status ==
     "endpoint_verified_only"`, the endpoint responded healthy but no matching
     order receipt was advanced — stop and reconcile).
5. **Optional bounded smoke probe & closeout:** Run a paid API smoke probe ONLY
   if `max_autonomous_verification_probe_usd > 0` and the single-call cost fits
   within that cap (or explicitly authorized in the current turn). Clear the
   completed receipt (`clear-receipt --slug <slug> --confirm`) and report exact
   before/after balances, `receipt_id`, `order_id`, TaskSpace readback, and
   hook verification verdict.
