# Browser QR Checkout & Recovery SOP

Thin-orchestrator operating procedure for browser-driven balance checks,
mobile QR code generation, expired QR reissue, and post-payment recovery.

Compose with the user's installed browser automation Skill (such as
`ego-browser` or `ego-lite-use`) when present; read that Skill's guide first
for exact browser CLI/API invocations and TaskSpace lifecycle rules.

---

## Step 1 — Verify Browser Profile & TaskSpace

1. Run `profiles()` and `listTaskSpaces()` before creating any browser tab or
   TaskSpace.
2. Bind the exact `profileId` matching `provider.browser_profile` (or
   `preferences.default_browser_profile`). **Never assume `isDefault: true` is
   the user's intended profile.**
3. If no matching profile exists or the choice is ambiguous, stop and ask once
   rather than creating a TaskSpace under the wrong profile.
4. Reuse an existing TaskSpace only when it already belongs to this top-up
   task; otherwise create a dedicated TaskSpace for the session.

---

## Step 2 — Log In Without Leaking Credentials

1. Navigate to `console_url` and check whether the target `account_identifier`
   is already signed in.
2. If login is required, load credentials strictly per `credential_ref.kind`
   (see [provider-schema-and-hooks.md](provider-schema-and-hooks.md)):
   - `markdown_file` / `env_var` / `keychain` / `password_manager_cli`: load
     secret values directly inside script memory and type/fill into the login
     form. Never print credentials to stdout/stderr, never embed them in shell
     arguments visible in `ps`, and never write them into scratch files.
   - `browser_autofill`: focus the login form in the bound profile and let the
     browser populate saved credentials.
   - `manual_handoff` (or whenever CAPTCHA, 2FA, passkey, or SSO blocks login):
     **never bypass anti-bot or auth gates**. Hand the TaskSpace to the user,
     wait for confirmation, then re-read the live page to verify the signed-in
     account matches `account_identifier`.

---

## Step 3 — Read Balance & Compare Payment Channels

1. Record `balance_before` (numeric value + currency) from the live dashboard.
   - For `check-balance` mode: report `balance_before`, close the temporary
     TaskSpace (`finish({ keep: [] })` + `listTaskSpaces()` readback), and stop.
2. For `topup-qr` mode, navigate to `topup_url`.
3. Inspect every available payment channel and fee/rate note before clicking
   checkout (for example, WeChat Pay QR vs. Alipay QR vs. credit/debit card
   surcharges and FX conversion rates).
4. Prefer channels matching `provider.preferred_channel` or
   `preferences.preferred_payment_channels` that support human-scanned QR.
5. **Hard stop on saved cards:** If the only option is charging a saved card
   without QR, stop and request explicit user confirmation unless the user
   explicitly authorized that exact charge in the current turn.

---

## Step 4 — Handle Embedded Checkout Iframes & Capture QR

Many API providers delegate checkout to Stripe or a payment aggregator inside
an embedded iframe:

1. Enter the requested recharge amount and select the QR channel (WeChat Pay /
   Alipay).
2. If checkout opens inside an iframe, switch context into the payment iframe,
   locate and click the `Continue` / `Pay` button inside that frame, and wait
   out any `Processing` or spinner state until the QR `<img>` or `<canvas>` has
   finished rendering with non-zero dimensions.
3. **Strip secrets before logging URLs:** Payment checkout URLs and iframe
   sources frequently contain live session tokens (such as `cs_live_<session>`,
   `?token=`, or `?secret=`). Always strip query parameters and checkout
   session path segments before printing page snapshots or status notes.
4. Capture a clean PNG screenshot of the rendered QR area (either element
   screenshot or full-viewport screenshot with known bounding box `x,y,w,h`).

---

## Step 5 — Crop & Render the Mobile QR Card

Run `scripts/render_qr_card.py` to crop, nearest-neighbor scale for crisp
mobile scanning, guard against secret metadata, and emit an inline visual card:

```bash
python3 <skill-dir>/scripts/render_qr_card.py \
  --screenshot "<raw-screenshot.png>" \
  --output-dir "${ORCA_CHAT_SCRATCH_DIR:-<output-dir>}" \
  --name "<provider-slug>-qr-01" \
  --crop "x,y,w,h" \
  --scale 2 \
  --provider-name "<Display Name>" \
  --account "<account_identifier>" \
  --current-balance "<balance_before>" \
  --credit-amount "<credit-amount>" \
  --payable-amount "<payable-amount>" \
  --fee-note "<fee-comparison-note>" \
  --payment-method "WeChat Pay QR" \
  --emit-orca-html
```

- When `ORCA_CHAT_SCRATCH_DIR` is set (and `qr_output_mode` is `"auto"` or
  `"orca-html"`), pass `--emit-orca-html` and place the returned
  `orca_visual_directive` (`::orca-visual{file="<name>.html" title="..."}`) on
  its own line in the reply, outside any code block.
- When `ORCA_CHAT_SCRATCH_DIR` is unset (or `qr_output_mode` is `"png"`), omit
  `--emit-orca-html` and deliver the cropped PNG path directly.
- **Keep the browser TaskSpace open** so the checkout session stays alive while
  the user scans the QR code, then **STOP** and wait for the user to confirm
  payment or ask for a fresh QR.

---

## Step 6 — Re-Issuing an Expired QR (`reissue-qr`)

QR checkout sessions typically expire within minutes:

1. Navigate **fresh** to `topup_url` to create a brand-new payment order. Do
   not merely re-screenshot the old modal or reload an expired checkout token.
2. Capture the new QR screenshot and invoke `scripts/render_qr_card.py` with
   `--previous-qr "<prior-qr.png>"` and a fresh `--name` (e.g.
   `<provider-slug>-qr-02`).
3. If the new QR has the same SHA-256 as `--previous-qr`, `render_qr_card.py`
   exits `2` (`duplicate_qr_hash`) and refuses to write a stale duplicate.
   Return to `topup_url` and confirm a fresh order ID was created before
   retrying.
4. Deliver the new QR card, keep the TaskSpace open, and **STOP** for human scan.

---

## Step 7 — Confirm Balance Arrival, Teardown & Downstream Recovery (`confirm-and-recover`)

Once the user reports payment is complete:

1. **Verify balance arrival:** Refresh `console_url` (or reload the billing
   dashboard) and read `balance_after`. Confirm `balance_after > balance_before`
   (retry once after a short wait if settlement lags; if balance has not
   increased, report exact before/after readings and billing history status
   without running downstream recovery hooks prematurely).
2. **Close the temporary browser TaskSpace:** Call `finish({ keep: [] })` (or
   the active browser Skill's close primitive), then call `listTaskSpaces()` to
   read back and verify the temporary TaskSpace is actually gone.
3. **Run declarative `post_topup_hook`:**
   - Preview first if the hook has not been checked this session:
     ```bash
     python3 <skill-dir>/scripts/provider_registry.py run-hook --slug <slug> --dry-run
     ```
   - Execute and capture independent readback (`verify_url` / `verify_json_path`):
     ```bash
     python3 <skill-dir>/scripts/provider_registry.py run-hook --slug <slug> --execute
     ```
   - Verify HTTP 2xx and expected readback value.
4. **Optional bounded downstream smoke probe:** Run a live paid API smoke call
   **only** if `preferences.max_autonomous_verification_probe_usd > 0` and the
   estimated single-call cost fits within that cap (or the user explicitly
   authorized the probe in the current turn). Report `balance_before`,
   `balance_after`, TaskSpace cleanup readback, hook verdict, and any probe
   result clearly.
