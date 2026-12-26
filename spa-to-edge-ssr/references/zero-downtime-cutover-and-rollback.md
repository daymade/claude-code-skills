# Zero-Downtime Cutover & Two-Step Rollback (Mechanic 7)

How to verify, benchmark, and cut over a public domain from static SPA hosting (Lovable, Netlify, Vercel, S3/CloudFront, GitHub Pages, or Cloudflare Pages) to Cloudflare Workers + Native Static Assets with zero DB/Auth disruption, integrity-checked paginated DNS backups, stateful failure recovery, and a verified two-step rollback path.

---

## 1. Keep DB and Auth Untouched

- Do **not** migrate your database, auth provider, RLS policies, OAuth callback URLs, or write mutations during the frontend delivery cutover.
- Only replace the **edge HTTP serving layer** for public HTML, static assets, and read-only public JSON/Markdown endpoints.
- Keep existing auth callback URLs (`https://example.com/auth/callback`) passing through `BYPASS` + `Cache-Control: private, no-store` to the hydrated SPA shell so existing user logins keep working seamlessly.

---

## 2. Isolated Preview Deployment (`*.workers.dev`) & Dual-Gate Release

1. Deploy the Worker + Static Assets to an isolated preview hostname (`https://<worker-preview>.workers.dev`) BEFORE modifying any production DNS or custom domain binding.
2. Point canonical generation (`PUBLIC_ORIGIN=https://example.com`) at the intended public origin while testing on preview so you can verify exact canonical tags before cutover.
3. Clear **both Gate A and Gate B** before touching production DNS:

### Gate A — Automated HTTP/HTML Gate (`verify_edge_delivery.py`)
```bash
python3 scripts/verify_edge_delivery.py \
  --url https://preview.example.workers.dev \
  --baseline https://example.com \
  --route /packages/sample-widget \
  --missing-route /nonexistent-edge-check \
  --bypass-route /auth \
  --expect-text "Sample Widget" \
  --expect-canonical "https://example.com/packages/sample-widget" \
  --check-markdown \
  --revalidate-path /_edge/revalidate \
  --check-assets \
  --warm-probe \
  --mode gate --json
```
- Confirm `exit 0`, `failedCount: 0`, `truncated: false`, `decompressionErrors: []`, and non-zero `examinedCount`.
- By default, `POST /_edge/revalidate` returning `503` (secret unconfigured) **fails Gate A**. Pass `--allow-unconfigured-revalidate` only during early pre-secret previews; never cut over to production while revalidation returns `503`.

### Gate B — Real Browser & Live Revalidation Gate (Required!)
Pure HTTP/HTML inspection **cannot** prove button interactivity, real clipboard writes, or live cache invalidation. Before production cutover, verify all three in a real browser / authorized preview environment:
1. **No-app-bundle interactive CTA test:** Open the preview detail page in a real browser with external app bundles (`/assets/*.js` or `/static/js/*.js`) blocked; click/submit the primary CTA and verify it truly executes (real clipboard write, form submission, or navigation — not disabled markup and not `curl`).
2. **Real browser waterfall & hydration parity:** With JS enabled, inspect the real browser Network waterfall on cold load and on an in-site click to a second detail page; verify zero `"Loading..."` spinner flash, zero duplicate core DB fetch on hydration, and fast same-origin edge read API navigation.
3. **Authenticated live revalidation loop:** In the authorized preview/staging environment, run a real `HIT → authenticated POST 200 → MISS → HIT` cycle and confirm updated content is served (respecting single-PoP scope and multi-PoP convergence bounds in [edge-ssr-architecture.md](edge-ssr-architecture.md#4-fail-closed-on-demand-revalidation)).

---

## 3. Honest Real-Network Benchmarking Protocol

**Banned proxy-metric patterns (never cite these as proof of speedup):**
- Synthetic loopback proxy latencies (for example, local `--entry-delay-ms` harnesses pretending to measure real-world network savings).
- Mislabeled **total body read time** reported as **TTFB** (always separate time-to-headers `ttfb_ms` from `total_ms` and `body_ms`).
- Reporting a `HIT → HIT` repeat probe (`observed_cold_to_warm: false`) as Cold MISS vs Warm HIT, or cherry-picking Warm HIT numbers while hiding Cold MISS upstream latency.

**Required side-by-side report:**
Measure BOTH the current production origin (`--baseline`) and the preview/new origin (`--url`) over the **same real network**, reporting:
1. **Cold Edge MISS** (against a freshly purged or uncached slug with `Cache-Status: MISS`): `ttfb_ms`, `total_ms`, and `Server-Timing` breakdown (`origin` vs `edge`).
2. **Warm Edge HIT / STALE** (repeat request confirming `observed_cold_to_warm: true`): `ttfb_ms`, `total_ms`, and `Server-Timing`.
3. **Real browser First Contentful Paint, primary CTA usability, and in-site navigation latency** (old cross-origin DB fetch vs. new same-origin edge read API).

---

## 4. Least-Privilege Scoped API Token (Never Global API Key in CI)

Create a dedicated Cloudflare API Token scoped strictly to the target account and zone — **never** put a Global API Key in GitHub Actions or deployment scripts.

| Permission scope | Permission | Access | Why needed |
|---|---|---|---|
| Account | Workers Scripts | Edit | Deploy Worker + Static Assets bundles |
| Account | Account Settings | Read | Verify account metadata during Wrangler deploy |
| Zone (`example.com` only) | Workers Routes / Custom Domains | Edit | Attach/inspect Custom Domain binding |
| Zone (`example.com` only) | DNS | Edit | Cut over conflicting DNS record (or keep DNS read-only in CI and perform one-time DNS cutover interactively) |

Keep `REVALIDATE_SECRET` in Workers Secrets (`wrangler secret put REVALIDATE_SECRET`), separate from the deploy API Token.

---

## 5. Custom Domain Cutover (`error 100117`), Verified Backup & Stateful Recovery

Cloudflare rejects Workers Custom Domain attachment (`PUT /accounts/${CF_ACCOUNT_ID}/workers/domains`) with **`error 100117`** whenever **any** externally managed conflicting DNS record (`A`, `AAAA`, `CNAME`, etc. — not only apex `A`) already occupies the target hostname.

### Reusable Strict API Helper (No `-L`, Rejects HTTP 302 + Checks `.success == true`)

Never rely on `curl -f` alone: `curl -f` exits `0` on HTTP `302` redirects! Always capture the status code without `-L`, require `^2[0-9]{2}$`, AND require `.success == true`:

```bash
cf_api_call() {
  local method="$1" url="$2" payload="${3:-}"
  local raw body code
  if [[ -n "$payload" ]]; then
    raw=$(curl -sS --max-time 30 -w $'\n%{http_code}' -X "$method" "$url" \
      -H "Authorization: Bearer ${CF_API_TOKEN}" \
      -H "Content-Type: application/json" \
      --data "$payload") || return 1
  else
    raw=$(curl -sS --max-time 30 -w $'\n%{http_code}' -X "$method" "$url" \
      -H "Authorization: Bearer ${CF_API_TOKEN}") || return 1
  fi
  code="${raw##*$'\n'}"
  body="${raw%$'\n'*}"
  if [[ ! "$code" =~ ^2[0-9]{2}$ ]]; then
    printf 'ERROR: %s %s returned HTTP %s (expected 2xx): %s\n' "$method" "$url" "$code" "$body" >&2
    return 1
  fi
  if ! printf '%s' "$body" | jq -e '.success == true' >/dev/null 2>&1; then
    printf 'ERROR: %s %s returned non-success JSON: %s\n' "$method" "$url" "$body" >&2
    return 1
  fi
  printf '%s\n' "$body"
}
```

### Safe Cutover Procedure

1. **Paginated full DNS backup with hard completeness, unique-ID, and target-record assertions:**
   - Reject missing/malformed `result_info.total_pages` (must be integer `>= 1`) or `result_info.total_count` (must be integer `>= 0`).
   - Require every record to have a non-empty unique `id` and verify `len(unique_ids) == total_count`.
   - Preserve full record objects (including type-specific writable fields such as `settings` / `flatten_cname` on CNAME, `data` on SRV/CAA/TLSA, `priority`, `comment`, `tags`, `proxied`, `ttl`, `content`, `name`, `type`).
   - Before any delete, re-read the backup file and assert the exact target record(s) (`TARGET_HOSTNAME`, `TARGET_TYPE`, `EXPECTED_TARGET_COUNT`) exist and parse cleanly:
   ```bash
   python3 - <<'PY'
   import json, os, sys, urllib.request

   zone_id = os.environ["ZONE_ID"]
   token = os.environ["CF_API_TOKEN"]
   backup_path = os.environ["DNS_BACKUP_JSON"]  # store outside the repo
   target_name = os.environ["TARGET_HOSTNAME"]
   target_type = os.environ["TARGET_TYPE"]
   expected_count = int(os.environ["EXPECTED_TARGET_COUNT"])
   api_base = os.environ.get("CF_API_BASE", "https://api.cloudflare.com/client/v4").rstrip("/")
   if expected_count < 1:
       sys.exit("EXPECTED_TARGET_COUNT must be >= 1")

   class NoRedirect(urllib.request.HTTPRedirectHandler):
       def http_error_302(self, req, fp, code, msg, headers):
           return None
       http_error_301 = http_error_303 = http_error_307 = http_error_308 = http_error_302

   opener = urllib.request.build_opener(NoRedirect())
   headers = {"Authorization": f"Bearer {token}"}

   records = []
   seen_ids = set()
   page = 1
   expected_total_pages = None
   expected_total_count = None

   while True:
       url = f"{api_base}/zones/{zone_id}/dns_records?per_page=100&page={page}"
       with opener.open(urllib.request.Request(url, headers=headers), timeout=20) as resp:
           if not (200 <= resp.status < 300):
               sys.exit(f"Unexpected HTTP {resp.status} on page {page}")
           data = json.loads(resp.read().decode("utf-8"))
       if data.get("success") is not True:
           sys.exit(f"Cloudflare API error on page {page}: {data.get('errors')}")
       info = data.get("result_info")
       if not isinstance(info, dict):
           sys.exit(f"Missing result_info on page {page}")
       tp = info.get("total_pages")
       tc = info.get("total_count")
       if not isinstance(tp, int) or isinstance(tp, bool) or tp < 1:
           sys.exit(f"Missing/invalid result_info.total_pages on page {page}: {tp!r}")
       if not isinstance(tc, int) or isinstance(tc, bool) or tc < 0:
           sys.exit(f"Missing/invalid result_info.total_count on page {page}: {tc!r}")
       if expected_total_pages is None:
           expected_total_pages, expected_total_count = tp, tc
       elif tp != expected_total_pages or tc != expected_total_count:
           sys.exit(f"Pagination drift on page {page}: ({tp}, {tc}) != ({expected_total_pages}, {expected_total_count})")

       page_records = data.get("result")
       if not isinstance(page_records, list):
           sys.exit(f"Missing/invalid result list on page {page}")
       for rec in page_records:
           rec_id = rec.get("id")
           if not isinstance(rec_id, str) or not rec_id.strip():
               sys.exit(f"Record missing non-empty id on page {page}: {rec!r}")
           if rec_id in seen_ids:
               sys.exit(f"Duplicate DNS record id {rec_id!r} detected on page {page}")
           seen_ids.add(rec_id)
           records.append(rec)
       if page >= expected_total_pages:
           break
       page += 1

   if len(seen_ids) != expected_total_count:
       sys.exit(f"Backup uniqueness/count mismatch: {len(seen_ids)} unique IDs vs total_count={expected_total_count}")

   with open(backup_path, "w", encoding="utf-8") as fh:
       json.dump(records, fh, indent=2)

   # Re-read backup and verify exact target record(s) exist before any delete
   verified = json.loads(open(backup_path, "r", encoding="utf-8").read())
   matches = [r for r in verified if r.get("name") == target_name and r.get("type") == target_type]
   if len(matches) != expected_count:
       sys.exit(
           f"Target assertion failed in {backup_path}: found {len(matches)} "
           f"{target_type} record(s) for {target_name}, expected {expected_count}"
       )
   print(f"Backed up {len(verified)}/{expected_total_count} unique DNS records; verified {len(matches)} target record(s).")
   PY
   ```

2. **Pre-cutover conflict assessment & conflict-free paths first:**
   - Note on `override_existing_dns_record`: this Cloudflare flag applies **only to Worker-managed records** (per `cloudflare/workers-sdk#9878`), **not** to arbitrary externally managed DNS records. Do not rely on it to overwrite external `A`/`AAAA`/`CNAME` records.
   - Verify token scopes, zone/account IDs, Worker readiness, and TLS readiness before changing any DNS record.
   - Prefer non-destructive paths first when feasible:
     * **Workers Routes** (when the hostname can stay proxied under Cloudflare and fits your routing architecture without deleting the existing record), or
     * Validating end-to-end on a transition/preview hostname first.
   - Preserve untouched: all `MX`, `NS`, `SPF` (`v=spf1`), `DKIM`, `DMARC`, and **old-host verification `TXT` records** (retain verification TXT for your rollback retention window, such as `7+ days` as an illustrative team policy).

3. **Last-resort delete-then-attach (explicit brief outage window + mandatory stateful recovery):**
   Deleting external conflicting record(s) before `PUT /workers/domains` introduces a **brief DNS/cutover interruption window** between `DELETE` and Custom Domain/TLS activation. Always run both writes through `cf_api_call` (checking HTTP `2xx` AND `.success == true`) and arm the stateful recovery helper immediately:

   ```bash
   CF_API_BASE="${CF_API_BASE:-https://api.cloudflare.com/client/v4}"

   # Helper: strip only read-only Cloudflare metadata, preserving all writable fields
   # (type, name, content, ttl, proxied, comment, tags, priority, settings, data, etc.)
   restore_dns_from_backup() {
     # Step 1: Query existing Workers Custom Domain bindings for TARGET_HOSTNAME + ZONE_ID
     local domains_json existing_ids domain_id verify_json remaining_ids
     domains_json=$(cf_api_call GET "${CF_API_BASE}/accounts/${CF_ACCOUNT_ID}/workers/domains") || return 1
     existing_ids=$(printf '%s' "$domains_json" | jq -r \
       --arg host "$TARGET_HOSTNAME" --arg zid "$ZONE_ID" \
       '.result[] | select(.hostname == $host and .zone_id == $zid) | .id')

     # Step 2: If any binding exists (e.g. TLS stalled or timed-out PUT succeeded), unbind first and verify cleared
     if [[ -n "$existing_ids" ]]; then
       while IFS= read -r domain_id; do
         [[ -z "$domain_id" ]] && continue
         cf_api_call DELETE "${CF_API_BASE}/accounts/${CF_ACCOUNT_ID}/workers/domains/${domain_id}" >/dev/null || return 1
       done <<< "$existing_ids"
       verify_json=$(cf_api_call GET "${CF_API_BASE}/accounts/${CF_ACCOUNT_ID}/workers/domains") || return 1
       remaining_ids=$(printf '%s' "$verify_json" | jq -r \
         --arg host "$TARGET_HOSTNAME" --arg zid "$ZONE_ID" \
         '.result[] | select(.hostname == $host and .zone_id == $zid) | .id')
       if [[ -n "$remaining_ids" ]]; then
         printf 'ERROR: Workers Custom Domain binding still present for %s after DELETE\n' "$TARGET_HOSTNAME" >&2
         return 1
       fi
     fi

     # Step 3: Check current zone records for TARGET_HOSTNAME — fail on unexpected residual conflicts,
     # and recreate ONLY missing backed-up records preserving all writable fields
     local current_dns unexpected_conflicts payload rtype rcontent already_present
     current_dns=$(cf_api_call GET "${CF_API_BASE}/zones/${ZONE_ID}/dns_records?name=${TARGET_HOSTNAME}&per_page=100") || return 1
     unexpected_conflicts=$(jq -rn \
       --argjson cur "$current_dns" \
       --slurpfile bak "${DNS_BACKUP_JSON}" \
       --arg host "$TARGET_HOSTNAME" \
       '($bak[0] | map(select(.name == $host) | "\(.type)|\(.content)")) as $allowed
        | $cur.result[]
        | select(.name == $host and (.type == "A" or .type == "AAAA" or .type == "CNAME"))
        | select(("\(.type)|\(.content)" | IN($allowed[])) | not)
        | "\(.id) \(.type) \(.content)"')
     if [[ -n "$unexpected_conflicts" ]]; then
       printf 'ERROR: Residual conflicting DNS record(s) still exist for %s:\n%s\n' "$TARGET_HOSTNAME" "$unexpected_conflicts" >&2
       return 1
     fi

     while IFS= read -r payload; do
       [[ -z "$payload" ]] && continue
       rtype=$(printf '%s' "$payload" | jq -r '.type')
       rcontent=$(printf '%s' "$payload" | jq -r '.content // ""')
       already_present=$(printf '%s' "$current_dns" | jq -r \
         --arg host "$TARGET_HOSTNAME" --arg t "$rtype" --arg c "$rcontent" \
         '[.result[] | select(.name == $host and .type == $t and (.content // "") == $c)] | length')
       if [[ "$already_present" -eq 0 ]]; then
         cf_api_call POST "${CF_API_BASE}/zones/${ZONE_ID}/dns_records" "$payload" >/dev/null || return 1
       fi
     done < <(jq -c \
       --arg host "$TARGET_HOSTNAME" --arg rtype "$TARGET_TYPE" \
       '.[] | select(.name == $host and .type == $rtype)
        | del(.id, .zone_id, .zone_name, .created_on, .modified_on, .meta, .proxiable, .locked)' \
       "${DNS_BACKUP_JSON}")
   }

   # Delete ONLY the verified conflicting record ID(s) with strict HTTP 2xx + .success check
   cf_api_call DELETE "${CF_API_BASE}/zones/${ZONE_ID}/dns_records/${CONFLICT_RECORD_ID}" >/dev/null

   # Attach Workers Custom Domain; on failure, timeout, or stalled TLS, run stateful recovery
   put_payload=$(jq -nc \
     --arg host "$TARGET_HOSTNAME" --arg svc "$WORKER_NAME" --arg zid "$ZONE_ID" \
     '{environment:"production",hostname:$host,service:$svc,zone_id:$zid}')
   if ! cf_api_call PUT "${CF_API_BASE}/accounts/${CF_ACCOUNT_ID}/workers/domains" "$put_payload" >/dev/null; then
     restore_dns_from_backup
     exit 1
   fi
   ```

   - **Cloudflare Pages origin special case:** If the previous host was **Cloudflare Pages** (per Cloudflare's `migrate-from-pages` guide), rollback requires **both** running `restore_dns_from_backup` **and** re-attaching the custom domain to the original Pages project (`POST /accounts/${CF_ACCOUNT_ID}/pages/projects/${PAGES_PROJECT}/domains` via `cf_api_call`)!

4. **Official acceptance verification on the live hostname:**
   - Verify the active Cloudflare Workers Custom Domain binding (`GET /accounts/${CF_ACCOUNT_ID}/workers/domains`) and active SSL/TLS certificate status (`GET /zones/${ZONE_ID}/ssl/certificate_packs`) — rely on Cloudflare's official Custom Domain and certificate status rather than assuming an undocumented internal record shape.
   - Re-list DNS records to confirm all preserved `MX`/`NS`/`SPF`/`DKIM`/`TXT` records remain untouched.
   - Verify external resolution, TLS, and HTTP body via `dig example.com` + `curl -sSI https://example.com`, then run **read-only Gate A** (`--url https://example.com --route ... --missing-route ... --bypass-route /auth --check-markdown --check-assets --warm-probe --mode gate --json`) plus **production browser core CTA and auth login checks** on the live hostname. (Run mutating authenticated `POST /_edge/revalidate` checks only in authorized preview/staging or a specifically authorized production window.)

---

## 6. Two-Step Rollback (Honest Convergence Timing)

Rollback is a **stateful multi-step operation** (check/unbind Custom Domain → verify cleared → recreate saved RRset → re-attach Pages custom domain if prior host was Pages), NOT an instantaneous single-line switch — allow for DNS resolver TTL and TLS convergence and confirm externally:

1. Run `restore_dns_from_backup` above (it checks `GET /accounts/${CF_ACCOUNT_ID}/workers/domains`, unbinds any active Workers Custom Domain and confirms clearance, then recreates the exact backed-up RRset(s) preserving `type`, `name`, `content`, `ttl`, `proxied`, `comment`, `tags`, `priority`, `settings`, and `data`).
2. If the prior origin was **Cloudflare Pages**, also re-attach the custom domain in the Pages project (`cf_api_call POST "${CF_API_BASE}/accounts/${CF_ACCOUNT_ID}/pages/projects/${PAGES_PROJECT}/domains" '{"name":"example.com"}'`).
3. **Confirm external convergence:** Verify DNS resolution (`dig example.com` and `dig @1.1.1.1 example.com`), TLS certificate validity (`curl -sSI https://example.com`), and real origin HTTP body content (`curl -sS https://example.com | head`) until the prior host serves cleanly.

If DNS, SSL, or redirect issues arise during cutover or rollback, hand off immediately to `cloudflare-troubleshooting`.
