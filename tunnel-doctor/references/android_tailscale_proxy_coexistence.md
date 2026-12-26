# Unrooted Android Tailscale + Proxy Coexistence (Single `VpnService`)

Use this playbook when an unrooted Android device needs simultaneous access to a
Tailscale tailnet (peer IPs and MagicDNS) and an upstream proxy/exit chain without
the official Tailscale app and a standalone proxy app evicting each other.

## Root Cause

Unrooted Android allows **only one active `VpnService` per user profile**. Starting
the official Tailscale app immediately tears down a standalone proxy app (such as
`v2rayNG`), and starting the proxy app tears down Tailscale. Work profiles or dual-app
hacks still isolate UIDs across profiles rather than letting one app reach both planes.

## Recommended Solution (No Root)

Consolidate both planes into a **single proxy client with built-in user-space
Tailscale (`tsnet`)**, for example:

- **Mihomo / Concord-based clients** (such as FlClash with `libconcord_tsnet`)
- **`sing-box`** built with the `with_tailscale` tag

Leave the original official Tailscale app and standalone proxy app installed and
untouched as a cold fallback (disconnected while the consolidated client owns
`VpnService`).

## Required Configuration Invariants

### 1. Tailnet Routing, Native Subscriptions, and Exit Chaining

- Route all tailnet traffic to the built-in Tailscale outbound/endpoint:
  - IPv4 CGNAT: `100.64.0.0/10`
  - IPv6 tailnet: `fd7a:115c:a1e0::/48`
  - MagicDNS: `*.ts.net` (and configure the client's DNS policy / search domain so
    MagicDNS hostnames resolve via the built-in Tailscale DNS rather than public DNS)
- Keep upstream proxy subscriptions as native `proxy-providers` (Mihomo) or provider
  blocks rather than flattening static node lists, so subscription auto-refresh keeps
  working and temporarily suspended secondary providers degrade cleanly.
- Chain residential or ISP landing exits through the upstream relay using
  `dialer-proxy` (Mihomo) or `detour` (sing-box).

### 2. Disable `VpnService` `HttpProxy` / `systemProxy`

Explicitly disable `VpnService` HTTP proxy injection (`systemProxy` /
`HttpProxy = 127.0.0.1:<port>`). Leaving a system HTTP proxy advertised on Android's
VPN interface triggers risk controls or refuses login in banking and finance apps,
even when those apps are excluded from the VPN tunnel. Rely on TUN interception for
VPN-included apps instead.

### 3. Per-App Allowlist (Whitelist) Trap

When using per-app VPN allowlist mode (only selected apps enter `tun0`):

- **Every app that must reach Tailscale peers MUST be added to the VPN allowlist.**
  An app omitted from the allowlist bypasses `tun0` completely and has no route to
  `100.64.0.0/10`, `fd7a:115c:a1e0::/48`, or `*.ts.net` — so SSH clients, browsers,
  or companion apps that talk to tailnet hosts will silently fail even while the
  built-in `tsnet` node is online.
- **Keep domestic apps, banking/finance apps, and shared system UIDs excluded**
  (specifically avoid allowing `uid 1000` / `system` and `uid 1001` / `radio` into
  the VPN tunnel).

## 4-Leg Simultaneous Verification (via ADB)

Do not certify coexistence from a single leg (for example, overseas browsing working
does not prove MagicDNS or domestic `DIRECT` routing works). When ADB is available,
temporarily forward the client's local proxy port and verify all four legs in one
pass, then remove the port forward:

```bash
LOCAL_PORT=<local-port>   # free loopback port on host (e.g. 18080)
PROXY_PORT=<proxy-port>   # mixed/HTTP proxy port exposed by the Android client

adb forward "tcp:${LOCAL_PORT}" "tcp:${PROXY_PORT}"
trap 'adb forward --remove "tcp:${LOCAL_PORT}" >/dev/null 2>&1 || true' EXIT

# Leg 1 & Leg 2: Tailscale peer IP and MagicDNS hostname via HTTP CONNECT (expect HTTP/1.1 200)
for target in "<tailnet-ip>:<port>" "<peer-hostname>:<port>"; do
  python3 -c '
import socket, sys
port, target = int(sys.argv[1]), sys.argv[2]
with socket.create_connection(("127.0.0.1", port), timeout=8) as sock:
    sock.sendall(f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n\r\n".encode())
    first_line = sock.recv(256).decode(errors="replace").splitlines()[0]
    print(f"{target} -> {first_line}")
' "${LOCAL_PORT}" "${target}"
done

# Leg 3: External HTTPS proxy egress (expect 204 or 200)
curl -sS -x "http://127.0.0.1:${LOCAL_PORT}" --max-time 10 -o /dev/null \
  -w 'external-proxy: %{http_code}\n' https://www.google.com/generate_204
# Optional exit check: curl -sS -x "http://127.0.0.1:${LOCAL_PORT}" --max-time 10 https://cloudflare.com/cdn-cgi/trace

# Leg 4: Domestic direct egress (expect 204 via DIRECT rule)
curl -sS -x "http://127.0.0.1:${LOCAL_PORT}" --max-time 10 -o /dev/null \
  -w 'domestic-direct: %{http_code}\n' "http://<domestic-204-host>/generate_204"
```

All four legs must succeed in the same active configuration:
1. Tailscale peer IP: `CONNECT <tailnet-ip>:<port>` → `200`
2. MagicDNS hostname: `CONNECT <peer-hostname>:<port>` → `200`
3. External HTTPS proxy egress: `generate_204` → `204` (or `trace` → `200`)
4. Domestic direct egress: `generate_204` → `204`

### Cross-Check Per-App Isolation and `HttpProxy` State

Proxy-port probes test the client's routing engine, not which Android apps actually
enter `tun0`. Verify true per-app isolation directly from Android's VPN manager:

```bash
# Inspect active VpnService, HttpProxy (must be unset/null), and allowed/disallowed UID ranges
adb shell dumpsys vpn_management

# Map package names to UIDs to verify membership in the reported UID ranges
adb shell pm list packages -U
```

Confirm all three invariants in the output:
1. `HttpProxy` is unset / `null` on the active `VpnService`.
2. Every Tailscale-dependent app's UID (from `pm list packages -U`) is present in the
   active VPN's allowed UIDs.
3. Banking/finance apps, excluded domestic apps, and shared system UIDs (`uid 1000`,
   `uid 1001`) are absent from the allowed UIDs.
