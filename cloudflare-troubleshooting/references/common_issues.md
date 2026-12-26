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
1. **Use a strict API helper (no `-L`, rejects HTTP 302, checks both HTTP 2xx and `.success == true`):**
   Never rely on `curl -f` alone (it exits `0` on HTTP `302`). Wrap mutating and verification API calls with strict status + JSON checks:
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
     [[ "$code" =~ ^2[0-9]{2}$ ]] || { printf 'ERROR: HTTP %s: %s\n' "$code" "$body" >&2; return 1; }
     printf '%s' "$body" | jq -e '.success == true' >/dev/null 2>&1 || { printf 'ERROR: non-success JSON: %s\n' "$body" >&2; return 1; }
     printf '%s\n' "$body"
   }
   ```
2. **Identify record owner/type and take a verified paginated full DNS backup:**
   Never rely on a single page of `per_page=100` or default missing pagination metadata to `1`. Require integer `result_info.total_pages >= 1` and `result_info.total_count >= 0`, reject missing/duplicate record `id`s, verify `len(unique_ids) == total_count`, preserve complete writable fields (`type`, `name`, `content`, `ttl`, `proxied`, `comment`, `tags`, `priority`, `settings`, `data`), and assert the exact target record(s) exist in the backup before any delete:
   ```bash
   python3 - <<'PY'
   import json, os, sys, urllib.request

   zone_id = os.environ["ZONE_ID"]
   token = os.environ["CF_API_TOKEN"]
   backup_path = os.environ["DNS_BACKUP_JSON"]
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
   records, seen_ids, page = [], set(), 1
   exp_pages = exp_count = None
   while True:
       url = f"{api_base}/zones/{zone_id}/dns_records?per_page=100&page={page}"
       with opener.open(urllib.request.Request(url, headers=headers), timeout=20) as resp:
           if not (200 <= resp.status < 300):
               sys.exit(f"HTTP {resp.status} on page {page}")
           data = json.loads(resp.read().decode("utf-8"))
       if data.get("success") is not True:
           sys.exit(f"API error on page {page}: {data.get('errors')}")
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
       for rec in data.get("result", []):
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
   verified = json.loads(open(backup_path, "r", encoding="utf-8").read())
   matches = [r for r in verified if r.get("name") == target_name and r.get("type") == target_type]
   if len(matches) != expected_count:
       sys.exit(f"Target assertion failed: found {len(matches)} {target_type} for {target_name}, expected {expected_count}")
   PY
   ```
3. **Prefer non-destructive paths first (and know `override_existing_dns_record` limits):**
   - `override_existing_dns_record` applies **only to Worker-managed records** (per `cloudflare/workers-sdk#9878`), NOT to arbitrary external DNS records.
   - Verify token scopes, zone/account IDs, Worker availability, and TLS readiness before touching DNS. Prefer **Workers Routes** (when the hostname can stay proxied under Cloudflare and fits the architecture) or validating on a transition hostname before resorting to delete-then-attach.
4. **Last-resort delete-then-attach (brief outage window) + stateful immediate recovery:**
   - Delete **only** the verified conflicting record ID(s) via `cf_api_call DELETE` (preserving all `MX`, `NS`, `SPF`, `DKIM`, `DMARC`, and old-host verification `TXT` records).
   - Attach via `cf_api_call PUT "${CF_API_BASE}/accounts/${CF_ACCOUNT_ID}/workers/domains" "$put_payload"`.
   - **Stateful immediate recovery (if `PUT` fails, times out, or TLS provisioning stalls):**
     1. Query `GET /accounts/${CF_ACCOUNT_ID}/workers/domains` filtered by `hostname` + `zone_id`.
     2. If a binding exists (even after a timed-out `PUT` or stalled TLS), `DELETE /accounts/${CF_ACCOUNT_ID}/workers/domains/${DOMAIN_ID}` first and re-query `GET` to confirm `0` bindings remain — recreating old `A`/`CNAME` records before unbinding fails with a conflict!
     3. Recreate every missing backed-up record via `cf_api_call POST /zones/${ZONE_ID}/dns_records` stripping ONLY read-only metadata (`del(.id, .zone_id, .zone_name, .created_on, .modified_on, .meta, .proxiable, .locked)` so `settings`, `data`, `priority`, `comment`, `tags`, `proxied`, and `ttl` stay exact).
     4. If the prior origin was **Cloudflare Pages** (per Cloudflare's `migrate-from-pages` guide), also re-attach the Pages custom domain (`POST /accounts/${CF_ACCOUNT_ID}/pages/projects/${PAGES_PROJECT}/domains`).
     5. Confirm external recovery via `dig`, TLS check, and real origin HTTP body readback.
5. **Verify activation & honest rollback timing:** Confirm the active Custom Domain binding (`GET /accounts/${CF_ACCOUNT_ID}/workers/domains`), active certificate status (`GET /zones/${ZONE_ID}/ssl/certificate_packs`), untouched mail/verification records, and external `dig` + `curl -sSI https://example.com` + origin body readback (do not assume an undocumented internal record format). Delete-then-attach has a brief interruption window, and rollback is a multi-step check-unbind-restore sequence subject to DNS TTL and TLS convergence.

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
