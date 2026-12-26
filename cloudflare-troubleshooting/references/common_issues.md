# Common Cloudflare Issues and Solutions

## Redirect Loop Errors (ERR_TOO_MANY_REDIRECTS)

### Symptom
Browser displays "This page isn't working" or "ERR_TOO_MANY_REDIRECTS"

### Common Causes

#### 1. SSL Mode Mismatch (Most Common)
**Scenario:** Origin server enforces HTTPS, but Cloudflare SSL mode is "Flexible"

**Explanation:**
- Browser → HTTPS → Cloudflare
- Cloudflare → HTTP → Origin Server (because of Flexible mode)
- Origin Server → Redirects to HTTPS (because it enforces HTTPS)
- Infinite loop

**Affected Platforms:**
- GitHub Pages
- Netlify
- Vercel
- Heroku
- Most modern hosting platforms

**Solution:**
Change SSL mode from "Flexible" to "Full" or "Full (strict)"

```bash
# Diagnose
python scripts/check_cloudflare_config.py example.com user@example.com API_KEY

# Preview the fix
python scripts/fix_ssl_mode.py example.com user@example.com API_KEY full --purge-cache

# Apply after reviewing the current -> target SSL mode
python scripts/fix_ssl_mode.py example.com user@example.com API_KEY full --apply --purge-cache
```

#### 2. Conflicting Page Rules
**Scenario:** Multiple redirect rules that conflict with each other

**Solution:**
- Review Page Rules in Cloudflare Dashboard
- Remove conflicting "Always Use HTTPS" or "Forwarding URL" rules
- Ensure redirect rules don't create loops

#### 3. Origin Server Misconfiguration
**Scenario:** Origin server has incorrect redirect rules in .htaccess or nginx config

**Solution:**
- Check origin server configuration
- Verify redirects don't conflict with Cloudflare settings
- Test direct origin access (bypass Cloudflare)

### Resolution Steps

1. **Check SSL mode:**
   ```bash
   curl -X GET "https://api.cloudflare.com/client/v4/zones/ZONE_ID/settings/ssl" \
     -H "X-Auth-Email: email" \
     -H "X-Auth-Key: key"
   ```

2. **Fix SSL mode if needed:**
   ```bash
   python scripts/fix_ssl_mode.py domain.com email API_KEY full --apply
   ```

3. **If stale HTTP redirects remain, purge HTTP cache:**
   ```bash
   curl -X POST "https://api.cloudflare.com/client/v4/zones/ZONE_ID/purge_cache" \
     -H "X-Auth-Email: email" \
     -H "X-Auth-Key: key" \
     -d '{"purge_everything":true}'
   ```

4. **If only the browser retains the old redirect, compare a fresh browser context before deciding whether its cache needs clearing**

---

## DNS Resolution Issues

### Symptom
Website not accessible or showing old content

### Common Causes

#### 1. DNS Not Propagated
**Solution:** Compare registrar save, parent publication and recursive answers using the registry's publication policy and observed TTLs. For Pages or a delegation/DNSSEC move, follow [the custom-domain procedure](pages-custom-domain.md); waiting alone does not establish correct configuration.

Check propagation:
```bash
dig domain.com
nslookup domain.com
```

#### 2. Incorrect DNS Records
**Solution:**
- Verify A/AAAA/CNAME records point to correct IPs
- For GitHub Pages: Use A records to GitHub IPs or CNAME to username.github.io
- Ensure "Proxied" status matches requirements

#### 3. DNSSEC Issues
**Solution:**
- Check DNSSEC status in Cloudflare Dashboard
- Verify DS records at registrar match Cloudflare's DNSSEC settings

#### 4. Workers Custom Domain Cutover Conflict (Error 100117)
**Symptom:** Attaching a Cloudflare Workers Custom Domain (`PUT /accounts/{account_id}/workers/domains` or Dashboard Custom Domains) fails with `error 100117` because an externally managed DNS record (`A`, `AAAA`, `CNAME`, or another conflicting RRset — not only apex `A`) already exists at the target hostname.

**Solution:**
1. **Use a strict API helper (`curl -q` first, no `-L`, rejects HTTP 302, checks both HTTP 2xx and `.success == true`):**
   Never rely on `curl -f` alone (it exits `0` on HTTP `302`), and always place **`-q` as the first argument to `curl`** (plus `--max-redirs 0`) so a user's `~/.curlrc` / `$CURL_HOME/.curlrc` containing `location` cannot silently follow redirects:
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
     [[ "$code" =~ ^2[0-9]{2}$ ]] || { printf 'ERROR: HTTP %s: %s\n' "$code" "$body" >&2; return 1; }
     printf '%s' "$body" | jq -e 'type == "object" and .success == true' >/dev/null 2>&1 || { printf 'ERROR: non-success JSON: %s\n' "$body" >&2; return 1; }
     printf '%s\n' "$body"
   }
   ```
2. **Identify record owner/type and take a verified paginated full DNS backup (with SHA-256 checksum):**
   Never rely on a single page of `per_page=100` or default missing pagination metadata to `1`. Require integer `result_info.total_pages >= 1` and `result_info.total_count >= 0`, reject non-object rows or missing/duplicate record `id`s, verify `len(unique_ids) == total_count`, save full record objects (restoration later projects through an explicit writable-field allowlist), assert the full conflicting `A`/`AAAA`/`CNAME` set for `TARGET_HOSTNAME` (including dual-stack `A` + `AAAA`) matches `EXPECTED_CONFLICT_COUNT`, and write `${DNS_BACKUP_JSON}.sha256` before any delete:
   ```bash
   python3 - <<'PY'
   import hashlib, json, os, sys, urllib.error, urllib.request

   zone_id = os.environ["ZONE_ID"]
   token = os.environ["CF_API_TOKEN"]
   backup_path = os.environ["DNS_BACKUP_JSON"]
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
   records, seen_ids, page = [], set(), 1
   exp_pages = exp_count = None
   while True:
       url = f"{api_base}/zones/{zone_id}/dns_records?per_page=100&page={page}"
       try:
           with opener.open(urllib.request.Request(url, headers=headers), timeout=20) as resp:
               if not (200 <= resp.status < 300):
                   sys.exit(f"HTTP {resp.status} on page {page}")
               data = json.loads(resp.read().decode("utf-8"))
       except urllib.error.HTTPError as exc:
           sys.exit(f"HTTP {exc.code} on page {page}")
       if not isinstance(data, dict) or data.get("success") is not True:
           sys.exit(f"API error on page {page}: {data!r}")
       info = data.get("result_info")
       if not isinstance(info, dict):
           sys.exit(f"Missing result_info on page {page}")
       tp, tc = info.get("total_pages"), info.get("total_count")
       if not isinstance(tp, int) or isinstance(tp, bool) or tp < 1:
           sys.exit(f"Invalid result_info.total_pages on page {page}: {tp!r}")
       if not isinstance(tc, int) or isinstance(tc, bool) or tc < 0:
           sys.exit(f"Invalid result_info.total_count on page {page}: {tc!r}")
       if exp_pages is None:
           exp_pages, exp_count = tp, tc
       elif tp != exp_pages or tc != exp_count:
           sys.exit(f"Pagination drift on page {page}")
       page_records = data.get("result")
       if not isinstance(page_records, list):
           sys.exit(f"Missing/invalid result list on page {page}")
       for rec in page_records:
           if not isinstance(rec, dict):
               sys.exit(f"Non-object DNS record on page {page}: {rec!r}")
           rid = rec.get("id")
           if not isinstance(rid, str) or not rid.strip() or rid in seen_ids:
               sys.exit(f"Missing or duplicate record id on page {page}: {rid!r}")
           seen_ids.add(rid)
           records.append(rec)
       if page >= exp_pages:
           break
       page += 1
   if len(seen_ids) != exp_count:
       sys.exit(f"Unique ID count mismatch: {len(seen_ids)} vs {exp_count}")
   with open(backup_path, "w", encoding="utf-8") as fh:
       json.dump(records, fh, indent=2)
   raw_bytes = open(backup_path, "rb").read()
   verified = json.loads(raw_bytes.decode("utf-8"))
   if not isinstance(verified, list) or not all(isinstance(r, dict) for r in verified):
       sys.exit("Backup verification failed: not a JSON array of objects")
   matches = [r for r in verified if r.get("name") == target_name and r.get("type") in CONFLICT_TYPES]
   if len(matches) != expected_count:
       sys.exit(f"Target assertion failed: found {len(matches)} A/AAAA/CNAME for {target_name}, expected {expected_count}")
   digest = hashlib.sha256(raw_bytes).hexdigest()
   with open(f"{backup_path}.sha256", "w", encoding="utf-8") as fh:
       fh.write(f"{digest}  {os.path.basename(backup_path)}\n")
   PY
   ```
3. **Prefer non-destructive paths first (and know `override_existing_dns_record` limits):**
   - `override_existing_dns_record` applies **only to Worker-managed records** (per `cloudflare/workers-sdk#9878`), NOT to arbitrary external DNS records.
   - Verify token scopes, zone/account IDs, Worker availability, and TLS readiness before touching DNS. Prefer **Workers Routes** (when the hostname can stay proxied under Cloudflare and fits the architecture) or validating on a transition hostname before resorting to delete-then-attach.
4. **Last-resort delete-then-attach (brief outage window) + backup-locked `DELETE_SET` + stateful dual-stack recovery:**
   - Never pass an unconstrained operator-supplied record ID to `DELETE`. Verify backup SHA-256 and exact `EXPECTED_CONFLICT_COUNT` before any write, and derive `DELETE_SET` directly from `${DNS_BACKUP_JSON}` (`name == $TARGET_HOSTNAME` and `type in ["A", "AAAA", "CNAME"]`), preserving all `MX`, `NS`, `SPF`, `DKIM`, `DMARC`, `SRV`, and old-host verification `TXT` records.
   - Abort immediately before `PUT /workers/domains` if **any** `DELETE` fails, and run `restore_dns_from_backup` to recreate any deleted records.
   - **Stateful immediate recovery (if `DELETE` or `PUT` fails, times out, or TLS provisioning stalls):**
     1. Validate `${DNS_BACKUP_JSON}` integrity before any API mutation: verify `BACKUP_SHA256` / `${DNS_BACKUP_JSON}.sha256`, require positive integer `EXPECTED_CONFLICT_COUNT`, and assert the backup's `A`/`AAAA`/`CNAME` conflict set for `TARGET_HOSTNAME` has exact count `EXPECTED_CONFLICT_COUNT` with unique non-empty `id`s (fail non-zero with 0 writes if truncated or tampered).
     2. Query `GET /accounts/${CF_ACCOUNT_ID}/workers/domains?hostname=${TARGET_HOSTNAME}&zone_id=${ZONE_ID}` with strict element validation (`.result` array where every row has non-empty string `.id`, `.hostname`, `.zone_id`) and strict pagination consistency (consistent positive `result_info.total_pages` across every page, or `< per_page` when unpaginated) — abort non-zero with 0 DNS POSTs on any missing field, `result: null`, or pagination drift/omission!
     3. If a binding exists (even on page 2+, after a timed-out `PUT`, or under stalled TLS), `DELETE /accounts/${CF_ACCOUNT_ID}/workers/domains/${DOMAIN_ID}` first and re-query through the same strict paginated reader to confirm `0` bindings remain — recreating old `A`/`AAAA`/`CNAME` records before unbinding fails with a conflict!
     4. Recreate **every** missing backed-up `A`/`AAAA`/`CNAME` record for `TARGET_HOSTNAME` (covering dual-stack `A` + `AAAA`) via `cf_api_call POST /zones/${ZONE_ID}/dns_records` projecting **only an explicit writable-field allowlist** (`type`, `name`, `content`, `ttl`, `proxied`, `comment`, `tags`, `priority`, `settings`, `data`, dropping nulls and automatically excluding `comment_modified_on`, `tags_modified_on`, `id`, `zone_id`, `meta`, and all other read-only fields).
     5. If the prior origin was **Cloudflare Pages** (per Cloudflare's `migrate-from-pages` guide), also re-attach the Pages custom domain (`POST /accounts/${CF_ACCOUNT_ID}/pages/projects/${PAGES_PROJECT}/domains`).
     6. Confirm external recovery via `dig`, TLS check, and real origin HTTP body readback.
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
         printf 'ERROR: Backup SHA-256 mismatch against BACKUP_SHA256\n' >&2
         return 1
       fi
     fi
     if [[ -f "${DNS_BACKUP_JSON}.sha256" ]]; then
       sidecar_sha=$(awk 'NR==1 {print $1}' "${DNS_BACKUP_JSON}.sha256" | tr '[:upper:]' '[:lower:]') || return 1
       if [[ ! "$sidecar_sha" =~ ^[0-9a-f]{64}$ || "$actual_sha" != "$sidecar_sha" ]]; then
         printf 'ERROR: Backup SHA-256 mismatch against %s.sha256\n' "${DNS_BACKUP_JSON}" >&2
         return 1
       fi
     fi
     if ! jq -e 'type == "array" and length > 0 and all(.[]; type == "object")' "${DNS_BACKUP_JSON}" >/dev/null 2>&1; then
       printf 'ERROR: Backup %s is not a valid non-empty JSON array of records\n' "${DNS_BACKUP_JSON}" >&2
       return 1
     fi
     local conflict_set_json conflict_count unique_ids
     conflict_set_json=$(jq -ce --arg host "$TARGET_HOSTNAME" '[.[] | select(.name == $host and (.type == "A" or .type == "AAAA" or .type == "CNAME"))]' "${DNS_BACKUP_JSON}") || return 1
     conflict_count=$(printf '%s' "$conflict_set_json" | jq -r 'length') || return 1
     unique_ids=$(printf '%s' "$conflict_set_json" | jq -r '[.[] | .id | select(type == "string" and length > 0)] | unique | length') || return 1
     if [[ "$conflict_count" -ne "${EXPECTED_CONFLICT_COUNT}" || "$unique_ids" -ne "$conflict_count" ]]; then
       printf 'ERROR: Backup conflict-set integrity failed for %s (found=%s unique_ids=%s expected=%s)\n' \
         "$TARGET_HOSTNAME" "$conflict_count" "$unique_ids" "${EXPECTED_CONFLICT_COUNT}" >&2
       return 1
     fi
   }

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
           printf 'ERROR: workers/domains pagination drift on page %s (total_pages=%s != expected=%s)\n' "$page" "$cur_tp" "$expected_total_pages" >&2
           return 1
         fi
       else
         if [[ -n "$expected_total_pages" ]]; then
           printf 'ERROR: workers/domains page %s omitted result_info (expected total_pages=%s)\n' "$page" "$expected_total_pages" >&2
           return 1
         fi
         if [[ "$page_len" -ge "$per_page" ]]; then
           printf 'ERROR: workers/domains unpaginated response reached per_page=%s without result_info\n' "$per_page" >&2
           return 1
         fi
         expected_total_pages=1
       fi
       page_ids=$(printf '%s' "$resp" | jq -r --arg host "$host" --arg zid "$zid" '.result[] | select(.hostname == $host and .zone_id == $zid) | .id') || return 1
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

   cf_list_dns_for_host() {
     local host="$1"
     local host_q page=1 per_page=100 expected_total_pages="" has_info cur_tp page_len resp page_records merged="[]"
     host_q=$(jq -rn --arg v "$host" '$v | @uri') || return 1
     while true; do
       resp=$(cf_api_call GET "${CF_API_BASE}/zones/${ZONE_ID}/dns_records?name=${host_q}&per_page=${per_page}&page=${page}") || return 1
       if ! printf '%s' "$resp" | jq -e '(.result | type == "array") and all(.result[]; (type == "object") and (.type | type == "string" and length > 0) and (.name | type == "string" and length > 0))' >/dev/null 2>&1; then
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
           printf 'ERROR: dns_records pagination drift on page %s (total_pages=%s != expected=%s)\n' "$page" "$cur_tp" "$expected_total_pages" >&2
           return 1
         fi
       else
         if [[ -n "$expected_total_pages" ]]; then
           printf 'ERROR: dns_records page %s omitted result_info (expected total_pages=%s)\n' "$page" "$expected_total_pages" >&2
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

   restore_dns_from_backup() {
     verify_backup_integrity || return 1
     local restore_payloads_json restore_lines
     restore_payloads_json=$(jq -ce \
       --arg host "$TARGET_HOSTNAME" \
       '[.[]
         | select(.name == $host and (.type == "A" or .type == "AAAA" or .type == "CNAME"))
         | {type, name, content, ttl, proxied, comment, tags, priority, settings, data}
         | with_entries(select(.value != null))]' \
       "${DNS_BACKUP_JSON}") || return 1
     if ! printf '%s' "$restore_payloads_json" | jq -e \
       --argjson exp "${EXPECTED_CONFLICT_COUNT}" \
       '(length == $exp) and all(.[]; (.type | type == "string" and length > 0) and (.name | type == "string" and length > 0) and (.content | type == "string" and length > 0))' \
       >/dev/null 2>&1; then
       printf 'ERROR: Backup %s restore payload count/fields failed validation for %s\n' "${DNS_BACKUP_JSON}" "$TARGET_HOSTNAME" >&2
       return 1
     fi
     restore_lines=$(printf '%s' "$restore_payloads_json" | jq -c '.[]') || return 1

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

   cutover_dns_to_worker_domain() {
     verify_backup_integrity || return 1
     local delete_set_json
     delete_set_json=$(jq -ce --arg host "$TARGET_HOSTNAME" '[.[] | select(.name == $host and (.type == "A" or .type == "AAAA" or .type == "CNAME"))]' "${DNS_BACKUP_JSON}") || return 1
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
     local delete_ids_lines rec_id deleted_ids=""
     delete_ids_lines=$(printf '%s' "$delete_set_json" | jq -r '.[].id') || return 1
     while IFS= read -r rec_id; do
       [[ -z "$rec_id" ]] && continue
       if ! cf_api_call DELETE "${CF_API_BASE}/zones/${ZONE_ID}/dns_records/${rec_id}" >/dev/null; then
         printf 'ERROR: DELETE failed for %s (already deleted: %s); aborting before PUT /workers/domains\n' "$rec_id" "${deleted_ids:-none}" >&2
         restore_dns_from_backup || printf 'CRITICAL: Rollback after DELETE failure also failed; inspect %s\n' "${DNS_BACKUP_JSON}" >&2
         return 1
       fi
       deleted_ids="${deleted_ids:+${deleted_ids} }${rec_id}"
     done <<< "$delete_ids_lines"
     local put_payload
     put_payload=$(jq -nc --arg host "$TARGET_HOSTNAME" --arg svc "$WORKER_NAME" --arg zid "$ZONE_ID" '{environment:"production",hostname:$host,service:$svc,zone_id:$zid}') || return 1
     if ! cf_api_call PUT "${CF_API_BASE}/accounts/${CF_ACCOUNT_ID}/workers/domains" "$put_payload" >/dev/null; then
       printf 'ERROR: PUT /workers/domains failed or timed out for %s; running stateful recovery\n' "$TARGET_HOSTNAME" >&2
       restore_dns_from_backup || printf 'CRITICAL: Stateful recovery failed; inspect %s\n' "${DNS_BACKUP_JSON}" >&2
       return 1
     fi
   }
   ```
5. **Verify activation & honest rollback timing:** Confirm the active Custom Domain binding (`cf_list_worker_domains_for_host "$TARGET_HOSTNAME" "$ZONE_ID"`), active certificate status (`GET /zones/${ZONE_ID}/ssl/certificate_packs`), untouched mail/SRV/verification records, and external `dig` + `curl -sSI https://example.com` + origin body readback (do not assume an undocumented internal record format). Delete-then-attach has a brief interruption window, and rollback is a multi-step check-unbind-restore sequence subject to DNS TTL and TLS convergence.

---

## SSL/TLS Certificate Errors

### Symptom
"Your connection is not private" or "NET::ERR_CERT_COMMON_NAME_INVALID"

### Common Causes

#### 1. Universal SSL Certificate Provisioning Delay
**Solution:** Inspect the current certificate/domain validation state and any unmet issuance prerequisite; do not infer readiness from a fixed delay.

#### 2. CAA Records Blocking Certificate Issuance
**Solution:**
- Check CAA records
- Ensure CAA allows Let's Encrypt: `letsencrypt.org` or Cloudflare CAs

#### 3. Full (Strict) Mode with Invalid Origin Certificate
**Solution:**
- Use "Full" mode instead of "Full (strict)" if origin cert is self-signed
- Or install valid certificate on origin server

---

## Performance Issues

### Symptom
Slow page load times despite using Cloudflare

### Common Causes

#### 1. Cache Not Configured
**Solution:**
- Enable Auto Minify (JS, CSS, HTML)
- Set up Page Rules for cache levels
- Configure Browser Cache TTL

#### 2. Large Assets Not Optimized
**Solution:**
- Enable Cloudflare Image Optimization
- Use WebP format
- Implement lazy loading

#### 3. Too Many Uncached Requests
**Solution:**
- Review cache analytics
- Add cache rules for static assets
- Use Cloudflare Workers for dynamic caching

---

## Access Denied / 403 Errors

### Symptom
"Error 1020: Access Denied" or generic 403

### Common Causes

#### 1. Firewall Rules Blocking Traffic
**Solution:**
- Review Firewall Rules in Security → WAF
- Check IP Access Rules
- Verify Managed Rulesets aren't too strict

#### 2. Rate Limiting
**Solution:**
- Check Rate Limiting rules
- Adjust thresholds if legitimate traffic is blocked

#### 3. Browser Integrity Check (including R2 Custom Domain `403` / Error `1010`)
**Symptom:** Automated probes using bare `Python-urllib/*` (or uptime monitors without a browser `User-Agent`) receive `HTTP 403` with Cloudflare error code `1010` on a proxied site or R2 custom domain, while browsers, `curl`, and PowerShell (`Invoke-WebRequest`) receive `HTTP 200`.
**Solution:**
- First compare the exact URL with a standard browser `User-Agent` header (`curl -I -A "Mozilla/5.0 ..." <url>`) to separate a UA-triggered Browser Integrity Check block from a bucket/origin permission error.
- Prefer configuring the probe or monitor (for example, Uptime Kuma `requestHeaders`) to send a standard `User-Agent` instead of disabling Browser Integrity Check zone-wide.
- Disable "Browser Integrity Check" (Security → Settings) only when uncontrolled third-party clients cannot set headers.

---

## Origin Server Errors (502/503/504)

### Symptom
"502 Bad Gateway" or "504 Gateway Timeout"

### Common Causes

#### 1. Origin Server Down
**Solution:**
- Verify origin server is running
- Check origin server logs
- Test direct IP access

#### 2. Origin SSL Certificate Invalid (Full Strict mode)
**Solution:**
- Switch to "Full" mode temporarily
- Fix origin certificate
- Or use Cloudflare Origin Certificate

#### 3. Timeout Issues
**Solution:**
- Increase origin server timeout settings
- Optimize slow queries/code
- Consider using Cloudflare Workers for timeouts

---

## Page Rules Not Working

### Symptom
Page Rules don't seem to apply

### Common Causes

#### 1. Rule Order
**Solution:** Page Rules are executed top-to-bottom; reorder if needed

#### 2. Pattern Matching Issues
**Solution:**
- Use `*` for wildcards correctly
- Test patterns: `example.com/*` vs `*example.com/*`

#### 3. Cache Already Set
**Solution:** If an old HTTP response remains cached after the rule change, purge the relevant HTTP cache and recheck the normal hostname.

---

## Troubleshooting Workflow

### Step 1: Identify the Issue
- Collect error messages and codes
- Note when issue started
- Check if issue is intermittent or consistent

### Step 2: Check Cloudflare Status
- Visit https://www.cloudflarestatus.com
- Verify no ongoing incidents

### Step 3: Run Diagnostics
```bash
python scripts/check_cloudflare_config.py domain.com email API_KEY
```

### Step 4: Review Recent Changes
- Check Cloudflare Audit Log
- Review recent DNS/SSL/Page Rule changes

### Step 5: Test Bypass
- Temporarily set DNS to "DNS Only" (grey cloud)
- Test if issue persists without Cloudflare

### Step 6: Apply Fixes
- Implement specific solutions based on diagnosis
- Purge HTTP cache only when stale HTTP responses are implicated
- Test in incognito/private mode

### Step 7: Monitor
- Verify fix works consistently
- Check analytics for any anomalies
- Document solution for future reference
