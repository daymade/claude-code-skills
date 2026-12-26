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

### Reusable Strict API Helper (`curl -q` First, No `-L`, Rejects HTTP 302 + Checks `.success == true`)

Never rely on `curl -f` alone: `curl -f` exits `0` on HTTP `302` redirects, and a user's `~/.curlrc` / `$CURL_HOME/.curlrc` containing `location` can silently re-enable redirects unless **`-q` is the first argument to `curl`**. Always pass `curl -q -sS --max-redirs 0`, capture the status code, require `^2[0-9]{2}$`, AND require a JSON object with `.success == true`:

```bash
set -euo pipefail

cf_api_call() {
  local method="$1" url="$2" payload="${3:-}"
  local raw body code
  if [[ -n "$payload" ]]; then
    raw=$(curl -q -sS --max-redirs 0 --max-time 30 -w $'\n%{http_code}' -X "$method" "$url" \
      -H "Authorization: Bearer ${CF_API_TOKEN}" \
      -H "Content-Type: application/json" \
      --data "$payload") || return 1
  else
    raw=$(curl -q -sS --max-redirs 0 --max-time 30 -w $'\n%{http_code}' -X "$method" "$url" \
      -H "Authorization: Bearer ${CF_API_TOKEN}") || return 1
  fi
  code="${raw##*$'\n'}"
  body="${raw%$'\n'*}"
  if [[ ! "$code" =~ ^2[0-9]{2}$ ]]; then
    printf 'ERROR: %s %s returned HTTP %s (expected 2xx): %s\n' "$method" "$url" "$code" "$body" >&2
    return 1
  fi
  if ! printf '%s' "$body" | jq -e 'type == "object" and .success == true' >/dev/null 2>&1; then
    printf 'ERROR: %s %s returned non-success JSON: %s\n' "$method" "$url" "$body" >&2
    return 1
  fi
  printf '%s\n' "$body"
}
```

### Safe Cutover Procedure

1. **Paginated full DNS backup with hard completeness, unique-ID, and dual-stack conflict-set assertions:**
   - Reject missing/malformed `result_info.total_pages` (must be integer `>= 1`) or `result_info.total_count` (must be integer `>= 0`).
   - Require every record to be a JSON object with a non-empty unique `id` and verify `len(unique_ids) == total_count`.
   - Save the complete `GET /dns_records` objects (capturing all type-specific writable fields such as `settings` / `flatten_cname` on CNAME, `data` on SRV/CAA/TLSA, `priority`, `comment`, `tags`, `proxied`, `ttl`, `content`, `name`, `type`); restoration later projects through an **explicit writable-field allowlist** so read-only fields (`comment_modified_on`, `tags_modified_on`, `id`, `zone_id`, `meta`, etc.) are never sent to `POST`.
   - Before any delete, re-read the backup file, assert the exact conflicting record set for `TARGET_HOSTNAME` across all conflicting address/alias types (`A`, `AAAA`, `CNAME` — covering dual-stack `A` + `AAAA` hosts) matches `EXPECTED_CONFLICT_COUNT`, and write its SHA-256 checksum to `${DNS_BACKUP_JSON}.sha256` (so cutover and rollback fail closed if the backup file is truncated or tampered with):
   ```bash
   python3 - <<'PY'
   import hashlib, json, os, sys, urllib.error, urllib.request

   zone_id = os.environ["ZONE_ID"]
   token = os.environ["CF_API_TOKEN"]
   backup_path = os.environ["DNS_BACKUP_JSON"]  # store outside the repo
   target_name = os.environ["TARGET_HOSTNAME"]
   expected_count = int(os.environ["EXPECTED_CONFLICT_COUNT"])
   api_base = os.environ.get("CF_API_BASE", "https://api.cloudflare.com/client/v4").rstrip("/")
   CONFLICT_TYPES = {"A", "AAAA", "CNAME"}
   if expected_count < 1:
       sys.exit("EXPECTED_CONFLICT_COUNT must be >= 1")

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
       try:
           with opener.open(urllib.request.Request(url, headers=headers), timeout=20) as resp:
               if not (200 <= resp.status < 300):
                   sys.exit(f"Unexpected HTTP {resp.status} on page {page}")
               data = json.loads(resp.read().decode("utf-8"))
       except urllib.error.HTTPError as exc:
           sys.exit(f"Unexpected HTTP {exc.code} on page {page}")
       if not isinstance(data, dict) or data.get("success") is not True:
           sys.exit(f"Cloudflare API error on page {page}: {data!r}")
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
           if not isinstance(rec, dict):
               sys.exit(f"Non-object DNS record on page {page}: {rec!r}")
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

   # Re-read backup, verify exact conflicting A/AAAA/CNAME set, and write SHA-256 sidecar
   raw_bytes = open(backup_path, "rb").read()
   verified = json.loads(raw_bytes.decode("utf-8"))
   if not isinstance(verified, list) or not all(isinstance(r, dict) for r in verified):
       sys.exit(f"Backup verification failed: {backup_path} is not a JSON array of objects")
   matches = [
       r for r in verified
       if r.get("name") == target_name and r.get("type") in CONFLICT_TYPES
   ]
   if len(matches) != expected_count:
       sys.exit(
           f"Target assertion failed in {backup_path}: found {len(matches)} "
           f"A/AAAA/CNAME record(s) for {target_name}, expected {expected_count}"
       )
   digest = hashlib.sha256(raw_bytes).hexdigest()
   with open(f"{backup_path}.sha256", "w", encoding="utf-8") as fh:
       fh.write(f"{digest}  {os.path.basename(backup_path)}\n")
   print(f"Backed up {len(verified)}/{expected_total_count} unique DNS records; verified {len(matches)} conflicting record(s); sha256={digest}.")
   PY
   ```

2. **Pre-cutover conflict assessment & conflict-free paths first:**
   - Note on `override_existing_dns_record`: this Cloudflare flag applies **only to Worker-managed records** (per `cloudflare/workers-sdk#9878`), **not** to arbitrary externally managed DNS records. Do not rely on it to overwrite external `A`/`AAAA`/`CNAME` records.
   - Verify token scopes, zone/account IDs, Worker readiness, and TLS readiness before changing any DNS record.
   - Prefer non-destructive paths first when feasible:
     * **Workers Routes** (when the hostname can stay proxied under Cloudflare and fits your routing architecture without deleting the existing record), or
     * Validating end-to-end on a transition/preview hostname first.
   - Preserve untouched: all `MX`, `NS`, `SPF` (`v=spf1`), `DKIM`, `DMARC`, `SRV`, and **old-host verification `TXT` records** (retain verification TXT for your rollback retention window, such as `7+ days` as an illustrative team policy).

3. **Last-resort delete-then-attach (explicit brief outage window + backup-locked `DELETE_SET` + stateful dual-stack recovery):**
   Deleting external conflicting record(s) before `PUT /workers/domains` introduces a **brief DNS/cutover interruption window** between `DELETE` and Custom Domain/TLS activation. Never accept an unconstrained operator-supplied record ID; verify backup SHA-256 and exact `EXPECTED_CONFLICT_COUNT` before any write, derive `DELETE_SET` strictly from `${DNS_BACKUP_JSON}` (`name == $TARGET_HOSTNAME` and `type in ["A", "AAAA", "CNAME"]`), abort before `PUT` if any `DELETE` fails, query Workers Domains with server-side filters (`?hostname=...&zone_id=...`) + strict pagination/element-field readback (both initially and on post-unbind clearance), and recreate missing records using an **explicit writable-field allowlist** (`type`, `name`, `content`, `ttl`, `proxied`, `comment`, `tags`, `priority`, `settings`, `data`):

   ```bash
   set -euo pipefail
   CF_API_BASE="${CF_API_BASE:-https://api.cloudflare.com/client/v4}"

   cf_file_sha256() {
     local file="$1"
     if command -v shasum >/dev/null 2>&1; then
       shasum -a 256 "$file" | awk '{print $1}'
     elif command -v sha256sum >/dev/null 2>&1; then
       sha256sum "$file" | awk '{print $1}'
     else
       python3 -c 'import hashlib, sys; print(hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest())' "$file"
     fi
   }

   # Fail-closed backup verification before any API mutation: checks EXPECTED_CONFLICT_COUNT,
   # SHA-256 (BACKUP_SHA256 env and/or .sha256 sidecar), JSON validity, and exact unique-ID conflict count
   verify_backup_integrity() {
     if [[ ! "${EXPECTED_CONFLICT_COUNT:-}" =~ ^[1-9][0-9]*$ ]]; then
       printf 'ERROR: EXPECTED_CONFLICT_COUNT must be set to a positive integer (got %s)\n' "${EXPECTED_CONFLICT_COUNT:-<unset>}" >&2
       return 1
     fi
     if [[ ! -f "${DNS_BACKUP_JSON:-}" ]]; then
       printf 'ERROR: Backup file %s is missing or unreadable\n' "${DNS_BACKUP_JSON:-<unset>}" >&2
       return 1
     fi

     local actual_sha expected_sha sidecar_sha
     actual_sha=$(cf_file_sha256 "${DNS_BACKUP_JSON}" | tr '[:upper:]' '[:lower:]') || return 1
     if [[ ! "$actual_sha" =~ ^[0-9a-f]{64}$ ]]; then
       printf 'ERROR: Failed to compute valid SHA-256 for %s\n' "${DNS_BACKUP_JSON}" >&2
       return 1
     fi
     if [[ -n "${BACKUP_SHA256:-}" ]]; then
       expected_sha=$(printf '%s' "${BACKUP_SHA256}" | tr '[:upper:]' '[:lower:]')
       if [[ ! "$expected_sha" =~ ^[0-9a-f]{64}$ || "$actual_sha" != "$expected_sha" ]]; then
         printf 'ERROR: Backup SHA-256 mismatch against BACKUP_SHA256 (actual=%s expected=%s)\n' "$actual_sha" "$expected_sha" >&2
         return 1
       fi
     fi
     if [[ -f "${DNS_BACKUP_JSON}.sha256" ]]; then
       sidecar_sha=$(awk 'NR==1 {print $1}' "${DNS_BACKUP_JSON}.sha256" | tr '[:upper:]' '[:lower:]') || return 1
       if [[ ! "$sidecar_sha" =~ ^[0-9a-f]{64}$ || "$actual_sha" != "$sidecar_sha" ]]; then
         printf 'ERROR: Backup SHA-256 mismatch against %s.sha256 (actual=%s sidecar=%s)\n' "${DNS_BACKUP_JSON}" "$actual_sha" "$sidecar_sha" >&2
         return 1
       fi
     fi

     if ! jq -e 'type == "array" and length > 0 and all(.[]; type == "object")' "${DNS_BACKUP_JSON}" >/dev/null 2>&1; then
       printf 'ERROR: Backup %s is not a valid non-empty JSON array of records\n' "${DNS_BACKUP_JSON}" >&2
       return 1
     fi

     local conflict_set_json conflict_count unique_ids
     conflict_set_json=$(jq -ce \
       --arg host "$TARGET_HOSTNAME" \
       '[.[] | select(.name == $host and (.type == "A" or .type == "AAAA" or .type == "CNAME"))]' \
       "${DNS_BACKUP_JSON}") || return 1
     conflict_count=$(printf '%s' "$conflict_set_json" | jq -r 'length') || return 1
     unique_ids=$(printf '%s' "$conflict_set_json" | jq -r '[.[] | .id | select(type == "string" and length > 0)] | unique | length') || return 1
     if [[ "$conflict_count" -ne "${EXPECTED_CONFLICT_COUNT}" || "$unique_ids" -ne "$conflict_count" ]]; then
       printf 'ERROR: Backup conflict-set integrity failed for %s (found=%s unique_ids=%s expected=%s)\n' \
         "$TARGET_HOSTNAME" "$conflict_count" "$unique_ids" "${EXPECTED_CONFLICT_COUNT}" >&2
       return 1
     fi
   }

   # Server-side filtered, paginated Workers Domains lookup; aborts non-zero on missing element fields,
   # pagination metadata drift/omission, or unpaginated page-full truncation
   cf_list_worker_domains_for_host() {
     local host="$1" zid="$2"
     local host_q zid_q page=1 per_page=100 expected_total_pages="" has_info cur_tp page_len resp page_ids all_ids=""
     host_q=$(jq -rn --arg v "$host" '$v | @uri') || return 1
     zid_q=$(jq -rn --arg v "$zid" '$v | @uri') || return 1

     while true; do
       resp=$(cf_api_call GET "${CF_API_BASE}/accounts/${CF_ACCOUNT_ID}/workers/domains?hostname=${host_q}&zone_id=${zid_q}&per_page=${per_page}&page=${page}") || return 1
       if ! printf '%s' "$resp" | jq -e \
         '(.result | type == "array")
          and all(.result[];
            (type == "object")
            and (.id | type == "string" and length > 0)
            and (.hostname | type == "string" and length > 0)
            and (.zone_id | type == "string" and length > 0))' \
         >/dev/null 2>&1; then
         printf 'ERROR: workers/domains page %s returned malformed .result (missing id/hostname/zone_id): %s\n' "$page" "$resp" >&2
         return 1
       fi
       page_len=$(printf '%s' "$resp" | jq -r '.result | length') || return 1
       has_info=$(printf '%s' "$resp" | jq -r 'if (has("result_info") and .result_info != null) then "yes" else "no" end') || return 1
       if [[ "$has_info" == "yes" ]]; then
         if ! printf '%s' "$resp" | jq -e \
           '(.result_info | type == "object")
            and (.result_info | has("total_pages"))
            and (.result_info.total_pages | type == "number")
            and (.result_info.total_pages == (.result_info.total_pages | floor))
            and ((.result_info.total_pages >= 1) or (.result_info.total_pages == 0 and (.result | length) == 0))' \
           >/dev/null 2>&1; then
           printf 'ERROR: workers/domains page %s returned missing/invalid result_info.total_pages: %s\n' "$page" "$resp" >&2
           return 1
         fi
         cur_tp=$(printf '%s' "$resp" | jq -r '.result_info.total_pages') || return 1
         if [[ "$cur_tp" -eq 0 ]]; then
           if [[ "$page" -ne 1 ]]; then
             printf 'ERROR: workers/domains page %s returned total_pages=0 after page 1\n' "$page" >&2
             return 1
           fi
           cur_tp=1
         fi
         if [[ -z "$expected_total_pages" ]]; then
           expected_total_pages="$cur_tp"
         elif [[ "$cur_tp" -ne "$expected_total_pages" ]]; then
           printf 'ERROR: workers/domains pagination drift on page %s (total_pages=%s != expected=%s)\n' \
             "$page" "$cur_tp" "$expected_total_pages" >&2
           return 1
         fi
       else
         if [[ -n "$expected_total_pages" ]]; then
           printf 'ERROR: workers/domains page %s omitted result_info (expected total_pages=%s)\n' \
             "$page" "$expected_total_pages" >&2
           return 1
         fi
         if [[ "$page_len" -ge "$per_page" ]]; then
           printf 'ERROR: workers/domains unpaginated response reached per_page=%s without result_info (possible truncation)\n' \
             "$per_page" >&2
           return 1
         fi
         expected_total_pages=1
       fi
       page_ids=$(printf '%s' "$resp" | jq -r \
         --arg host "$host" --arg zid "$zid" \
         '.result[] | select(.hostname == $host and .zone_id == $zid) | .id') || return 1
       if [[ -n "$page_ids" ]]; then
         all_ids="${all_ids:+${all_ids}$'\n'}${page_ids}"
       fi
       if [[ "$page" -ge "$expected_total_pages" ]]; then
         break
       fi
       page=$((page + 1))
     done

     if [[ -n "$all_ids" ]]; then
       printf '%s\n' "$all_ids" | awk '!seen[$0]++'
     fi
   }

   # Paginated live DNS lookup for TARGET_HOSTNAME with consistent pagination and element validation
   cf_list_dns_for_host() {
     local host="$1"
     local host_q page=1 per_page=100 expected_total_pages="" has_info cur_tp page_len resp page_records merged="[]"
     host_q=$(jq -rn --arg v "$host" '$v | @uri') || return 1

     while true; do
       resp=$(cf_api_call GET "${CF_API_BASE}/zones/${ZONE_ID}/dns_records?name=${host_q}&per_page=${per_page}&page=${page}") || return 1
       if ! printf '%s' "$resp" | jq -e \
         '(.result | type == "array")
          and all(.result[]; (type == "object") and (.type | type == "string" and length > 0) and (.name | type == "string" and length > 0))' \
         >/dev/null 2>&1; then
         printf 'ERROR: dns_records page %s returned malformed or null .result: %s\n' "$page" "$resp" >&2
         return 1
       fi
       page_len=$(printf '%s' "$resp" | jq -r '.result | length') || return 1
       has_info=$(printf '%s' "$resp" | jq -r 'if (has("result_info") and .result_info != null) then "yes" else "no" end') || return 1
       if [[ "$has_info" == "yes" ]]; then
         if ! printf '%s' "$resp" | jq -e \
           '(.result_info | type == "object")
            and (.result_info | has("total_pages"))
            and (.result_info.total_pages | type == "number")
            and (.result_info.total_pages == (.result_info.total_pages | floor))
            and ((.result_info.total_pages >= 1) or (.result_info.total_pages == 0 and (.result | length) == 0))' \
           >/dev/null 2>&1; then
           printf 'ERROR: dns_records page %s returned missing/invalid result_info.total_pages: %s\n' "$page" "$resp" >&2
           return 1
         fi
         cur_tp=$(printf '%s' "$resp" | jq -r '.result_info.total_pages') || return 1
         if [[ "$cur_tp" -eq 0 ]]; then
           if [[ "$page" -ne 1 ]]; then
             printf 'ERROR: dns_records page %s returned total_pages=0 after page 1\n' "$page" >&2
             return 1
           fi
           cur_tp=1
         fi
         if [[ -z "$expected_total_pages" ]]; then
           expected_total_pages="$cur_tp"
         elif [[ "$cur_tp" -ne "$expected_total_pages" ]]; then
           printf 'ERROR: dns_records pagination drift on page %s (total_pages=%s != expected=%s)\n' \
             "$page" "$cur_tp" "$expected_total_pages" >&2
           return 1
         fi
       else
         if [[ -n "$expected_total_pages" ]]; then
           printf 'ERROR: dns_records page %s omitted result_info (expected total_pages=%s)\n' \
             "$page" "$expected_total_pages" >&2
           return 1
         fi
         if [[ "$page_len" -ge "$per_page" ]]; then
           printf 'ERROR: dns_records unpaginated response reached per_page=%s without result_info\n' "$per_page" >&2
           return 1
         fi
         expected_total_pages=1
       fi
       page_records=$(printf '%s' "$resp" | jq -c '.result') || return 1
       merged=$(jq -cn --argjson a "$merged" --argjson b "$page_records" '$a + $b') || return 1
       if [[ "$page" -ge "$expected_total_pages" ]]; then
         break
       fi
       page=$((page + 1))
     done

     printf '%s\n' "$merged"
   }

   # Stateful rollback: verify backup SHA-256 & exact EXPECTED_CONFLICT_COUNT first, unbind any Workers
   # Custom Domain and re-verify clearance via the same strict paginated reader, then recreate ALL missing
   # A/AAAA/CNAME records for TARGET_HOSTNAME using an explicit writable-field allowlist only
   restore_dns_from_backup() {
     verify_backup_integrity || return 1

     local restore_payloads_json restore_lines
     restore_payloads_json=$(jq -ce \
       --arg host "$TARGET_HOSTNAME" \
       '[.[]
         | select(.name == $host and (.type == "A" or .type == "AAAA" or .type == "CNAME"))
         | {type, name, content, ttl, proxied, comment, tags, priority, settings, data}
         | with_entries(select(.value != null))]' \
       "${DNS_BACKUP_JSON}") || {
       printf 'ERROR: Failed to project restore payloads from %s\n' "${DNS_BACKUP_JSON}" >&2
       return 1
     }
     if ! printf '%s' "$restore_payloads_json" | jq -e \
       --argjson exp "${EXPECTED_CONFLICT_COUNT}" \
       '(length == $exp) and all(.[]; (.type | type == "string" and length > 0) and (.name | type == "string" and length > 0) and (.content | type == "string" and length > 0))' \
       >/dev/null 2>&1; then
       printf 'ERROR: Backup %s restore payload count/fields failed validation for %s\n' "${DNS_BACKUP_JSON}" "$TARGET_HOSTNAME" >&2
       return 1
     fi
     restore_lines=$(printf '%s' "$restore_payloads_json" | jq -c '.[]') || return 1

     # Step 1 & 2: Server-side filtered Workers Domains check; unbind if present and confirm cleared
     local existing_ids domain_id remaining_ids
     existing_ids=$(cf_list_worker_domains_for_host "$TARGET_HOSTNAME" "$ZONE_ID") || return 1
     if [[ -n "$existing_ids" ]]; then
       while IFS= read -r domain_id; do
         [[ -z "$domain_id" ]] && continue
         cf_api_call DELETE "${CF_API_BASE}/accounts/${CF_ACCOUNT_ID}/workers/domains/${domain_id}" >/dev/null || return 1
       done <<< "$existing_ids"
       remaining_ids=$(cf_list_worker_domains_for_host "$TARGET_HOSTNAME" "$ZONE_ID") || return 1
       if [[ -n "$remaining_ids" ]]; then
         printf 'ERROR: Workers Custom Domain binding still present for %s after DELETE\n' "$TARGET_HOSTNAME" >&2
         return 1
       fi
     fi

     # Step 3: Check current live DNS records for residual conflicts, then recreate ALL missing A/AAAA/CNAME records
     local current_dns unexpected_conflicts payload rtype rcontent already_present
     current_dns=$(cf_list_dns_for_host "$TARGET_HOSTNAME") || return 1
     unexpected_conflicts=$(jq -rn \
       --argjson cur "$current_dns" \
       --argjson expected "$restore_payloads_json" \
       --arg host "$TARGET_HOSTNAME" \
       '($expected | map("\(.type)|\(.content)")) as $allowed
        | $cur[]
        | select(.name == $host and (.type == "A" or .type == "AAAA" or .type == "CNAME"))
        | select(("\(.type)|\(.content // "")" | IN($allowed[])) | not)
        | "\(.id // "<no-id>") \(.type) \(.content // "")"') || return 1
     if [[ -n "$unexpected_conflicts" ]]; then
       printf 'ERROR: Residual conflicting DNS record(s) still exist for %s:\n%s\n' "$TARGET_HOSTNAME" "$unexpected_conflicts" >&2
       return 1
     fi

     while IFS= read -r payload; do
       [[ -z "$payload" ]] && continue
       rtype=$(printf '%s' "$payload" | jq -r '.type') || return 1
       rcontent=$(printf '%s' "$payload" | jq -r '.content') || return 1
       already_present=$(printf '%s' "$current_dns" | jq -r \
         --arg host "$TARGET_HOSTNAME" --arg t "$rtype" --arg c "$rcontent" \
         '[.[] | select(.name == $host and .type == $t and (.content // "") == $c)] | length') || return 1
       if [[ "$already_present" -eq 0 ]]; then
         cf_api_call POST "${CF_API_BASE}/zones/${ZONE_ID}/dns_records" "$payload" >/dev/null || return 1
       fi
     done <<< "$restore_lines"
   }

   # Cutover locked to verified backup DELETE_SET (A/AAAA/CNAME for TARGET_HOSTNAME only)
   cutover_dns_to_worker_domain() {
     verify_backup_integrity || return 1

     local delete_set_json
     delete_set_json=$(jq -ce \
       --arg host "$TARGET_HOSTNAME" \
       '[.[] | select(.name == $host and (.type == "A" or .type == "AAAA" or .type == "CNAME"))]' \
       "${DNS_BACKUP_JSON}") || return 1

     # Optional operator-supplied IDs MUST strictly match DELETE_SET (rejects unrelated SRV/MX/TXT, wrong-host IDs, or globs)
     local requested_ids="${CONFLICT_RECORD_IDS:-${CONFLICT_RECORD_ID:-}}"
     if [[ -n "$requested_ids" ]]; then
       local id_check_err
       id_check_err=$(jq -rn --arg raw "$requested_ids" --argjson ds "$delete_set_json" '
         ($ds | map(.id)) as $allowed
         | ($raw | gsub("[,\n\r\t]"; " ") | split(" ") | map(select(length > 0))) as $req
         | ($req | map(select(. as $id | ($allowed | index($id)) == null))) as $bad
         | if ($bad | length) > 0 then "not in verified DELETE_SET: \($bad | join(","))"
           elif (($req | unique | length) != ($allowed | length)) then "count mismatch (\($req | unique | length) != \($allowed | length))"
           else "" end
       ') || return 1
       if [[ -n "$id_check_err" ]]; then
         printf 'ERROR: Refusing external conflict IDs for %s (%s)\n' "$TARGET_HOSTNAME" "$id_check_err" >&2
         return 1
       fi
     fi

     # Delete ONLY DELETE_SET records; abort immediately before PUT on ANY DELETE failure and roll back
     local delete_ids_lines rec_id deleted_ids=""
     delete_ids_lines=$(printf '%s' "$delete_set_json" | jq -r '.[].id') || return 1
     while IFS= read -r rec_id; do
       [[ -z "$rec_id" ]] && continue
       if ! cf_api_call DELETE "${CF_API_BASE}/zones/${ZONE_ID}/dns_records/${rec_id}" >/dev/null; then
         printf 'ERROR: DELETE failed for %s (already deleted: %s); aborting before PUT /workers/domains\n' \
           "$rec_id" "${deleted_ids:-none}" >&2
         restore_dns_from_backup || printf 'CRITICAL: Rollback after DELETE failure also failed; inspect %s\n' "${DNS_BACKUP_JSON}" >&2
         return 1
       fi
       deleted_ids="${deleted_ids:+${deleted_ids} }${rec_id}"
     done <<< "$delete_ids_lines"

     # Attach Workers Custom Domain; on failure, timeout, or stalled TLS, run stateful recovery
     local put_payload
     put_payload=$(jq -nc \
       --arg host "$TARGET_HOSTNAME" --arg svc "$WORKER_NAME" --arg zid "$ZONE_ID" \
       '{environment:"production",hostname:$host,service:$svc,zone_id:$zid}') || return 1
     if ! cf_api_call PUT "${CF_API_BASE}/accounts/${CF_ACCOUNT_ID}/workers/domains" "$put_payload" >/dev/null; then
       printf 'ERROR: PUT /workers/domains failed or timed out for %s; running stateful recovery\n' "$TARGET_HOSTNAME" >&2
       restore_dns_from_backup || printf 'CRITICAL: Stateful recovery failed; inspect %s\n' "${DNS_BACKUP_JSON}" >&2
       return 1
     fi
   }
   ```

   - **Cloudflare Pages origin special case:** If the previous host was **Cloudflare Pages** (per Cloudflare's `migrate-from-pages` guide), rollback requires **both** running `restore_dns_from_backup` **and** re-attaching the custom domain to the original Pages project (`POST /accounts/${CF_ACCOUNT_ID}/pages/projects/${PAGES_PROJECT}/domains` via `cf_api_call`)!

4. **Official acceptance verification on the live hostname:**
   - Verify the active Cloudflare Workers Custom Domain binding (`cf_list_worker_domains_for_host "$TARGET_HOSTNAME" "$ZONE_ID"`) and active SSL/TLS certificate status (`GET /zones/${ZONE_ID}/ssl/certificate_packs`) — rely on Cloudflare's official Custom Domain and certificate status rather than assuming an undocumented internal record shape.
   - Re-list DNS records to confirm all preserved `MX`/`NS`/`SPF`/`DKIM`/`SRV`/`TXT` records remain untouched.
   - Verify external resolution, TLS, and HTTP body via `dig example.com` + `curl -sSI https://example.com`, then run **read-only Gate A** (`--url https://example.com --route ... --missing-route ... --bypass-route /auth --check-markdown --check-assets --warm-probe --mode gate --json`) plus **production browser core CTA and auth login checks** on the live hostname. (Run mutating authenticated `POST /_edge/revalidate` checks only in authorized preview/staging or a specifically authorized production window.)

---

## 6. Two-Step Rollback (Honest Convergence Timing)

Rollback is a **stateful multi-step operation** (validate backup → check/unbind Custom Domain via server-side filtered/paginated query → verify cleared → recreate ALL missing backed-up `A`/`AAAA`/`CNAME` records via explicit writable-field allowlist → re-attach Pages custom domain if prior host was Pages), NOT an instantaneous single-line switch — allow for DNS resolver TTL and TLS convergence and confirm externally:

1. Run `restore_dns_from_backup` above (it validates the backup JSON first, checks `GET /accounts/${CF_ACCOUNT_ID}/workers/domains?hostname=...&zone_id=...` with pagination and `.result | type == "array"`, unbinds any active Workers Custom Domain and confirms clearance, then recreates every missing backed-up `A`/`AAAA`/`CNAME` record projecting only writable fields `type`, `name`, `content`, `ttl`, `proxied`, `comment`, `tags`, `priority`, `settings`, and `data` — excluding `comment_modified_on`, `tags_modified_on`, and all other read-only metadata).
2. If the prior origin was **Cloudflare Pages**, also re-attach the custom domain in the Pages project (`cf_api_call POST "${CF_API_BASE}/accounts/${CF_ACCOUNT_ID}/pages/projects/${PAGES_PROJECT}/domains" '{"name":"example.com"}'`).
3. **Confirm external convergence:** Verify DNS resolution (`dig example.com` and `dig @1.1.1.1 example.com`), TLS certificate validity (`curl -sSI https://example.com`), and real origin HTTP body content (`curl -sS https://example.com | head`) until the prior host serves cleanly.

If DNS, SSL, or redirect issues arise during cutover or rollback, hand off immediately to `cloudflare-troubleshooting`.
