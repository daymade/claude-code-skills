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
**Symptom:** Attaching a Cloudflare Workers Custom Domain (`PUT /accounts/{account_id}/workers/domains` or Dashboard Custom Domains) fails with `error 100117` while an existing unproxied apex `A` record points at the previous host.

**Solution:**
1. Snapshot all DNS records in the zone first and save the existing apex `A` IP and TTL for rollback:
   ```bash
   curl -s -X GET "https://api.cloudflare.com/client/v4/zones/{zone_id}/dns_records?per_page=100" \
     -H "Authorization: Bearer <api_token>" | jq '.result[] | {id, type, name, content, proxied, ttl}'
   ```
2. Delete **only** the conflicting apex `A` record. Keep all `MX`, `NS`, `SPF`, `DKIM`, and old-host verification `TXT` records intact (retain old-host verification TXT for at least 7 days for instant 1-line rollback).
3. Attach the Workers Custom Domain:
   ```bash
   curl -s -X PUT "https://api.cloudflare.com/client/v4/accounts/{account_id}/workers/domains" \
     -H "Authorization: Bearer <api_token>" \
     -H "Content-Type: application/json" \
     --data '{"environment":"production","hostname":"example.com","service":"<worker-name>","zone_id":"{zone_id}"}'
   ```
4. Re-query DNS records to confirm Cloudflare created the managed proxied `AAAA 100::` record without disturbing mail or verification records, then verify normal-hostname TLS and HTTP readback (`curl -I https://example.com`).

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
