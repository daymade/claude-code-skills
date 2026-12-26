# Zero-Downtime Cutover & Two-Step Rollback (Mechanic 7)

How to verify, benchmark, and cut over a public domain from static SPA hosting (Lovable, Netlify, Vercel, S3/CloudFront, GitHub Pages) to Cloudflare Workers + Native Static Assets with zero DB/Auth disruption, paginated DNS backups, failure recovery, and a verified two-step rollback path.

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
- Notice: by default, `POST /_edge/revalidate` returning `503` (secret unconfigured) **fails Gate A**. Only pass `--allow-unconfigured-revalidate` during early pre-secret previews; never cut over to production while revalidation returns `503`.

### Gate B — Real Browser & Live Revalidation Gate (Required!)
Pure HTTP/HTML inspection **cannot** prove button interactivity, real clipboard writes, or live cache invalidation. Before production cutover, verify all three in a real browser / authorized preview environment:
1. **No-app-bundle interactive CTA test:** Open the preview detail page in a real browser with external app bundles (`/assets/*.js` or `/static/js/*.js`) blocked; click/submit the primary CTA and verify it truly executes (real clipboard write, form submission, or navigation — not disabled markup and not `curl`).
2. **Real browser waterfall & hydration parity:** With JS enabled, inspect the real browser Network waterfall on cold load and on an in-site click to a second detail page; verify zero `"Loading..."` spinner flash, zero duplicate core DB fetch on hydration, and fast same-origin edge read API navigation.
3. **Authenticated live revalidation loop:** In the authorized preview/staging environment, run a real `HIT → authenticated POST 200 → MISS → HIT` cycle and confirm updated content is served (remembering single-PoP scope for `caches.default.delete()`, per [edge-ssr-architecture.md](edge-ssr-architecture.md#4-fail-closed-on-demand-revalidation)).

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

## 5. Custom Domain Cutover (`error 100117`), Paginated Backup & Failure Recovery

Cloudflare rejects Workers Custom Domain attachment (`PUT /accounts/${ACCOUNT_ID}/workers/domains`) with **`error 100117`** whenever **any** externally managed conflicting DNS record (`A`, `AAAA`, `CNAME`, etc. — not only apex `A`) already occupies the target hostname.

### Safe Cutover Procedure

1. **Paginated full zone DNS backup (NEVER single-page `per_page=100` alone!):**
   Zones with >100 records silently lose records if you fetch only page 1. Paginate through all `result_info.total_pages`, verify exported count equals `result_info.total_count`, and preserve **all RRset fields** (`id`, `type`, `name`, `content`, `ttl`, `proxied`, `comment`, `tags`, `priority`) outside the repo:
   ```bash
   python3 - <<'PY'
   import json, os, sys, urllib.request

   zone_id = os.environ["ZONE_ID"]
   token = os.environ["CF_API_TOKEN"]
   backup_path = os.environ["DNS_BACKUP_JSON"]  # e.g. outside the repo
   headers = {"Authorization": f"Bearer {token}"}

   records = []
   page = 1
   total_count = None
   while True:
       url = f"https://api.cloudflare.com/client/v4/zones/{zone_id}/dns_records?per_page=100&page={page}"
       with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=20) as resp:
           if resp.status != 200:
               sys.exit(f"HTTP {resp.status} on page {page}")
           data = json.loads(resp.read().decode("utf-8"))
       if not data.get("success"):
           sys.exit(f"Cloudflare API error on page {page}: {data.get('errors')}")
       info = data.get("result_info") or {}
       total_count = info.get("total_count", total_count)
       total_pages = info.get("total_pages", 1)
       for r in data.get("result", []):
           records.append({
               k: r.get(k)
               for k in ("id", "type", "name", "content", "ttl", "proxied", "comment", "tags", "priority")
               if k in r
           })
       if page >= total_pages:
           break
       page += 1

   if total_count is not None and len(records) != total_count:
       sys.exit(f"Backup count mismatch: got {len(records)} vs total_count={total_count}")
   with open(backup_path, "w", encoding="utf-8") as fh:
       json.dump(records, fh, indent=2)
   print(f"Backed up {len(records)}/{total_count} DNS records to {backup_path}")
   PY
   ```

2. **Pre-cutover conflict assessment & prefer conflict-free paths first:**
   - Inspect the backup for **all** records at `example.com` (identifying exact `type`, `content`, and owning host — `A`, `AAAA`, or `CNAME`).
   - Verify token permissions, zone ID, Worker service name, and TLS readiness **before** modifying any DNS record.
   - Where applicable (for example, an already-proxied hostname that can serve via Workers Routes, or Cloudflare's documented `override_existing_dns_record` / pre-staged certificate path), prefer a path that avoids a bare delete-then-attach window.
   - Preserve untouched: all `MX`, `NS`, `SPF` (`v=spf1`), `DKIM`, `DMARC`, and **old-host verification `TXT` records** (retain old-host verification TXT for an agreed rollback window, such as `7+ days` as an illustrative team policy, so the prior host does not release your domain binding).

3. **When API requires deleting conflicting external record(s) before `PUT /workers/domains`:**
   - Check **both HTTP status code AND JSON `.success == true`** on every mutating call!
   - Delete **only** the exact verified conflicting record ID(s) (`A`/`AAAA`/`CNAME` pointing at the old host):
     ```bash
     del_resp=$(curl -sS -w "\n%{http_code}" -X DELETE \
       "https://api.cloudflare.com/client/v4/zones/${ZONE_ID}/dns_records/${CONFLICT_RECORD_ID}" \
       -H "Authorization: Bearer ${CF_API_TOKEN}")
     # Verify HTTP 2xx AND jq -e '.success == true' before proceeding
     ```
   - Immediately attach the Workers Custom Domain and verify **both HTTP 2xx AND `.success == true`**:
     ```bash
     put_resp=$(curl -sS -w "\n%{http_code}" -X PUT \
       "https://api.cloudflare.com/client/v4/accounts/${ACCOUNT_ID}/workers/domains" \
       -H "Authorization: Bearer ${CF_API_TOKEN}" \
       -H "Content-Type: application/json" \
       --data '{"environment":"production","hostname":"example.com","service":"<worker-name>","zone_id":"'"${ZONE_ID}"'"}')
     ```
   - **Mandatory immediate recovery branch (if `PUT` fails or TLS provisioning stalls):**
     Immediately recreate every deleted record from `${DNS_BACKUP_JSON}` using its **exact original `type`, `name`, `content`, `ttl`, `proxied`, `comment`, and `tags`** (never hardcoded `ttl: 1` or `proxied: false`!), check HTTP 2xx + `.success == true`, and verify restoration with `dig` + `curl -I`:
     ```bash
     # Recreate exact original RRset entry from backup JSON (never hardcode ttl/proxied)
     jq -c '.[] | select(.id == "'"${CONFLICT_RECORD_ID}"'") | del(.id)' "${DNS_BACKUP_JSON}" \
       | curl -sS -f -X POST "https://api.cloudflare.com/client/v4/zones/${ZONE_ID}/dns_records" \
           -H "Authorization: Bearer ${CF_API_TOKEN}" \
           -H "Content-Type: application/json" \
           --data-binary @- | jq -e '.success == true'
     ```

4. **Official acceptance verification on the live hostname:**
   - Verify the active Cloudflare Workers Custom Domain binding (`GET /accounts/${ACCOUNT_ID}/workers/domains`) and active SSL/TLS certificate status (`GET /zones/${ZONE_ID}/ssl/certificate_packs`) — rely on Cloudflare's official Custom Domain and certificate status rather than assuming a specific internal DNS record shape.
   - Re-list DNS records to confirm all preserved `MX`/`NS`/`SPF`/`DKIM`/`TXT` records remain untouched.
   - Verify external resolution and TLS via `dig example.com` + `curl -I https://example.com`, then re-run **Gate A** (read-only flags: `--url https://example.com --route ... --missing-route ... --bypass-route /auth --check-markdown --check-assets --warm-probe --mode gate --json`) and **Gate B** (real browser CTA & auth flow) against the live apex hostname.

---

## 6. Two-Step Rollback (Honest Convergence Timing)

Rollback is a **two-step operation** (detach + restore), NOT an instantaneous single-line switch — allow for DNS resolver TTL and TLS convergence and confirm recovery externally:

1. **Step 1 — Detach the Workers Custom Domain** and check HTTP 2xx + `.success == true`:
   ```bash
   curl -sS -f -X DELETE \
     "https://api.cloudflare.com/client/v4/accounts/${ACCOUNT_ID}/workers/domains/${DOMAIN_ID}" \
     -H "Authorization: Bearer ${CF_API_TOKEN}" | jq -e '.success == true'
   ```
2. **Step 2 — Restore the exact original RRset(s) from `${DNS_BACKUP_JSON}`** (preserving original `type`, `name`, `content`, `ttl`, `proxied`, `comment`, `tags` — never hardcoded values) and confirm `.success == true`:
   ```bash
   jq -c '.[] | select(.id == "'"${CONFLICT_RECORD_ID}"'") | del(.id)' "${DNS_BACKUP_JSON}" \
     | curl -sS -f -X POST "https://api.cloudflare.com/client/v4/zones/${ZONE_ID}/dns_records" \
         -H "Authorization: Bearer ${CF_API_TOKEN}" \
         -H "Content-Type: application/json" \
         --data-binary @- | jq -e '.success == true'
   ```
3. **Step 3 — Confirm external convergence:** Verify DNS answers (`dig example.com` / `dig @1.1.1.1 example.com`) and normal-hostname TLS + HTTP readback (`curl -I https://example.com`) until the prior host serves cleanly.

If DNS, SSL, or redirect issues arise during cutover or rollback, hand off immediately to `cloudflare-troubleshooting`.
