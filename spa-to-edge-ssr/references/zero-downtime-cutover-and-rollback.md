# Zero-Downtime Cutover & 1-Line Rollback (Mechanic 7)

How to verify, benchmark, and cut over a public domain from static SPA hosting (Lovable, Netlify, Vercel, S3/CloudFront, GitHub Pages) to Cloudflare Workers + Native Static Assets with zero DB/Auth disruption and instant rollback.

---

## 1. Keep DB and Auth Untouched

- Do **not** migrate your database, auth provider, RLS policies, OAuth callback URLs, or write mutations during the frontend delivery cutover.
- Only replace the **edge HTTP serving layer** for public HTML, static assets, and read-only public JSON/Markdown endpoints.
- Keep existing auth callback URLs (`https://example.com/auth/callback`) passing through `BYPASS` + `Cache-Control: no-store` to the hydrated SPA shell so existing user logins keep working seamlessly.

---

## 2. Isolated Preview Deployment (`*.workers.dev`) First

1. Deploy the Worker + Static Assets to a preview hostname (`https://<worker-preview>.workers.dev`) BEFORE modifying any production DNS or custom domain binding.
2. Point canonical generation (`PUBLIC_ORIGIN=https://example.com`) at the intended public origin while testing on preview so you can verify exact canonical tags before cutover.
3. Run the deterministic gate in strict mode against the preview origin:
   ```bash
   python3 scripts/verify_edge_delivery.py \
     --url https://preview.example.workers.dev \
     --baseline https://example.com \
     --route /packages/sample-widget \
     --missing-route /nonexistent-edge-check \
     --expect-text "Sample Widget" \
     --expect-canonical "https://example.com/packages/sample-widget" \
     --check-markdown \
     --revalidate-path /_edge/revalidate \
     --check-assets \
     --warm-probe \
     --mode gate --json
   ```
4. Confirm `exit 0`, `failedCount: 0`, and non-zero `examinedCount` before touching production DNS.

---

## 3. Honest Real-Network Benchmarking Protocol

**Banned proxy-metric patterns (never cite these as proof of speedup):**
- Synthetic loopback proxy latencies (for example, local `--entry-delay-ms` harnesses pretending to measure real-world network savings).
- Cherry-picking **Warm Edge HIT** numbers alone while hiding **Cold Edge MISS** upstream latency.
- Comparing a cached local dev server against a cold remote production origin.

**Required side-by-side report:**
Measure BOTH the current production origin (`--baseline`) and the preview/new origin (`--url`) over the **same real network** on cold and warm requests, reporting:
1. **Cold Edge MISS** (`Cache-Status: MISS` on a freshly purged or uncached slug): total TTFB, HTML body complete, and `Server-Timing` breakdown (`origin` vs `edge`).
2. **Warm Edge HIT / STALE** (second request to the same slug): total TTFB and `Server-Timing`.
3. **Browser real-network First Contentful Paint / primary CTA usability** with and without JS enabled, plus in-site navigation latency (old cross-origin DB fetch vs. new same-origin edge read API).

---

## 4. Least-Privilege Scoped API Token (Never Global API Key in CI)

Create a dedicated Cloudflare API Token scoped strictly to the target account and zone — **never** put a Global API Key in GitHub Actions or deployment scripts.

| Permission scope | Permission | Access | Why needed |
|---|---|---|---|
| Account | Workers Scripts | Edit | Deploy Worker + Static Assets bundles |
| Account | Account Settings | Read | Verify account metadata during Wrangler deploy |
| Zone (`example.com` only) | Workers Routes / Custom Domains | Edit | Attach/inspect Custom Domain binding |
| Zone (`example.com` only) | DNS | Edit | Cut over apex `A` conflict (or keep DNS read-only in CI and perform one-time DNS cutover interactively) |

Keep `REVALIDATE_SECRET` in Workers Secrets (`wrangler secret put REVALIDATE_SECRET`), separate from the deploy API Token.

---

## 5. Apex Custom Domain Cutover (`error 100117`) & DNS Preservation

When attaching a Cloudflare Workers Custom Domain to an apex domain (`example.com`) currently served by an external static host (such as Lovable / Netlify / GitHub Pages), Cloudflare rejects the attachment with **`error 100117`** if an unproxied apex `A` record already exists.

### Safe Cutover Checklist

1. **Snapshot the full zone DNS inventory first** (save outside the repo):
   ```bash
   curl -sS -X GET "https://api.cloudflare.com/client/v4/zones/${ZONE_ID}/dns_records?per_page=100" \
     -H "Authorization: Bearer ${CF_API_TOKEN}" | jq '.result[] | {id, type, name, content, proxied, ttl}'
   ```
   Record the exact old apex `A` record IP(s) and TTL so rollback is a single API call.
2. **Identify records that MUST be preserved untouched:**
   - All `MX`, `NS`, `SPF` (`v=spf1`), `DKIM`, `DMARC`, and domain-ownership `TXT` records.
   - **Old-host verification `TXT` records** (for example, `_lovable`, `_vercel`, `_github-pages-challenge-*`) — keep these intact for **at least 7 days** post-cutover so the old host does not release your domain binding while rollback remains warm.
3. **Delete ONLY the conflicting apex `A` record(s)** matching `example.com`:
   ```bash
   curl -sS -X DELETE "https://api.cloudflare.com/client/v4/zones/${ZONE_ID}/dns_records/${APEX_A_RECORD_ID}" \
     -H "Authorization: Bearer ${CF_API_TOKEN}"
   ```
4. **Attach the Workers Custom Domain** (`PUT /accounts/${ACCOUNT_ID}/workers/domains` or Wrangler `routes` with `custom_domain: true`):
   ```bash
   curl -sS -X PUT "https://api.cloudflare.com/client/v4/accounts/${ACCOUNT_ID}/workers/domains" \
     -H "Authorization: Bearer ${CF_API_TOKEN}" \
     -H "Content-Type: application/json" \
     --data '{"environment":"production","hostname":"example.com","service":"<worker-name>","zone_id":"'"${ZONE_ID}"'"}'
   ```
   Cloudflare automatically creates a managed, proxied `AAAA 100::` record pointing at the Worker and provisions/reuses Universal SSL.
5. **Verify DNS, TLS, and full delivery invariants on the live apex hostname:**
   - Re-list DNS records: confirm managed `AAAA 100::` exists AND all MX/NS/SPF/DKIM/verification TXT records remain unchanged.
   - Run `scripts/verify_edge_delivery.py --url https://example.com ... --mode gate --json` and confirm `exit 0` with non-zero `examinedCount`.
   - Test an authenticated flow (login/logout on `/auth`) and verify `X-Edge-Cache: BYPASS` + `Cache-Control: no-store`.

---

## 6. Instant 1-Line Rollback

Because the old static host binding and verification `TXT` were preserved and DB/Auth were untouched, rollback takes seconds:

1. Detach the Workers Custom Domain (`DELETE /accounts/${ACCOUNT_ID}/workers/domains/${DOMAIN_ID}`), which removes Cloudflare's managed `AAAA 100::` record.
2. Restore the saved apex `A` record pointing back to the previous host IP:
   ```bash
   curl -sS -X POST "https://api.cloudflare.com/client/v4/zones/${ZONE_ID}/dns_records" \
     -H "Authorization: Bearer ${CF_API_TOKEN}" \
     -H "Content-Type: application/json" \
     --data '{"type":"A","name":"example.com","content":"<SAVED_OLD_HOST_IP>","ttl":1,"proxied":false}'
   ```
3. Verify the restored origin with `curl -I https://example.com`.

If DNS troubleshooting or SSL/certificate errors surface during or after cutover, hand off immediately to `cloudflare-troubleshooting`.
