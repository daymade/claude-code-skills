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
1. **Identify record owner/type and take a paginated full DNS backup** (never rely on a single page of `per_page=100` — zones with >100 records silently drop later pages). Iterate all `result_info.total_pages`, verify exported record count equals `result_info.total_count`, and save complete fields (`id`, `type`, `name`, `content`, `ttl`, `proxied`, `comment`, `tags`, `priority`):
   ```bash
   python3 - <<'PY'
   import json, os, sys, urllib.request

   zone_id = os.environ["ZONE_ID"]
   token = os.environ["CF_API_TOKEN"]
   backup_path = os.environ["DNS_BACKUP_JSON"]
   headers = {"Authorization": f"Bearer {token}"}

   records, page, total_count = [], 1, None
   while True:
       url = f"https://api.cloudflare.com/client/v4/zones/{zone_id}/dns_records?per_page=100&page={page}"
       with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=20) as resp:
           if resp.status != 200:
               sys.exit(f"HTTP {resp.status} on page {page}")
           data = json.loads(resp.read().decode("utf-8"))
       if not data.get("success"):
           sys.exit(f"API error on page {page}: {data.get('errors')}")
       info = data.get("result_info") or {}
       total_count = info.get("total_count", total_count)
       for rec in data.get("result", []):
           records.append({k: rec.get(k) for k in ("id", "type", "name", "content", "ttl", "proxied", "comment", "tags", "priority") if k in rec})
       if page >= info.get("total_pages", 1):
           break
       page += 1
   if total_count is not None and len(records) != total_count:
       sys.exit(f"Count mismatch: {len(records)} vs {total_count}")
   with open(backup_path, "w", encoding="utf-8") as fh:
       json.dump(records, fh, indent=2)
   PY
   ```
2. **Prefer non-destructive paths first:** Verify token scopes, zone/account IDs, Worker service availability, and TLS readiness before changing DNS. Where applicable (e.g., an already-proxied hostname served via Workers Routes or Cloudflare's documented `override_existing_dns_record` / pre-staged certificate flow), avoid an unbacked delete-then-attach window.
3. **When the API requires deleting the conflicting external record before `PUT /workers/domains`:**
   - Delete **only** the verified conflicting record ID(s) (`A`/`AAAA`/`CNAME` at the target hostname). Preserve all `MX`, `NS`, `SPF`, `DKIM`, `DMARC`, and old-host verification `TXT` records (keep old-host verification TXT for an agreed rollback retention window).
   - Check **both HTTP status AND JSON `.success == true`** on the `DELETE` and immediately run `PUT /accounts/{account_id}/workers/domains` checking HTTP 2xx + `.success == true`:
     ```bash
     curl -sS -f -X PUT "https://api.cloudflare.com/client/v4/accounts/${ACCOUNT_ID}/workers/domains" \
       -H "Authorization: Bearer ${CF_API_TOKEN}" \
       -H "Content-Type: application/json" \
       --data '{"environment":"production","hostname":"example.com","service":"<worker-name>","zone_id":"'"${ZONE_ID}"'"}' \
       | jq -e '.success == true'
     ```
   - **Immediate recovery branch (if `PUT` fails or TLS provisioning stalls):** Immediately recreate the deleted record(s) from `${DNS_BACKUP_JSON}` using the exact original `type`, `name`, `content`, `ttl`, `proxied`, `comment`, and `tags` (never hardcoded TTL/proxied values):
     ```bash
     jq -c '.[] | select(.id == "'"${CONFLICT_RECORD_ID}"'") | del(.id)' "${DNS_BACKUP_JSON}" \
       | curl -sS -f -X POST "https://api.cloudflare.com/client/v4/zones/${ZONE_ID}/dns_records" \
           -H "Authorization: Bearer ${CF_API_TOKEN}" \
           -H "Content-Type: application/json" \
           --data-binary @- | jq -e '.success == true'
     ```
4. **Verify activation & honest two-step rollback:** Confirm the active Custom Domain binding (`GET /accounts/{account_id}/workers/domains`), active certificate status (`GET /zones/{zone_id}/ssl/certificate_packs`), untouched mail/verification records, and external `dig` + normal-hostname `curl -I https://example.com` TLS readback (do not rely on an undocumented internal record format as a universal guarantee). Rolling back later is a **two-step** operation (detach Custom Domain + recreate original RRset from `${DNS_BACKUP_JSON}`) followed by `dig` + TLS convergence readback.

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
