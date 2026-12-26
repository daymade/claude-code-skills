# Proxy Tool Fix Reference

Detailed instructions for making each proxy tool coexist with Tailscale on macOS.

## Identify the active macOS engine and path

1. Record the target Mac, user operation, process and the destination used by
   that operation. Check the actual LaunchDaemon or Network Extension, its
   running process and, when applicable, the exact listener and its owner.
   An installed app, a retained job definition and a compatibility listener
   can all survive a migration. If an HTTP(S) listener is involved, test a
   request through that endpoint with the explicit proxy and a cleared bypass
   list. Verify the original application's effective proxy independently.
2. Read `route -n get default` and the route to each socket's destination.
   Read `scutil --proxy` and `scutil --dns`; include resolver scope and the
   currently active physical service. Use the OS resolver (for example,
   `dscacheutil -q host -a name <host>` or `getaddrinfo`) for one destination
   in each policy class and any affected private suffix. A `dig @server`
   control answers only for the queried server.
3. Compare the app's existing and new connections. Read its actual socket
   peer, address family and interface, then correlate the same time window
   with engine inbound and outbound evidence. An old connection can outlive
   the policy change. Capture a new connection using the normal app operation
   or wait for normal reconnect. Avoid closing unrelated sessions. A rule
   match of `DIRECT` only identifies the engine's outbound decision.
4. For Tailscale or another installed private overlay such as LazyCat,
   check the peer/session, private name and route, then verify the original
   TCP or HTTPS service. An online state, ping or route by itself leaves
   application connectivity unverified.

For Shadowrocket Catalyst with a full TUN, use the [Shadowrocket procedure](#shadowrocket-macos-arm).
For a native selective TUN with a physical default route, use the section below.
For a root TUN whose intended policy is strict routing and fail-closed egress,
use its [separate procedure](#mihomo-root-tun-on-macos-lan-router-dns-bypass-geodns-steering--pf-coexistence-with-tailscale).
If evidence disagrees, keep the engine and failure layer unresolved until the
app or service path settles it.

### Selective TUN and session-scoped DNS

In this design the physical uplink owns the default route. The engine installs
only the configured fake-IP and explicit literal-IP routes. The system resolver
should return real addresses for bypass destinations, fake addresses for
proxied hostname controls, and preserve scoped overlay answers. Verify IPv4
and IPv6 where the app uses both. Use the deployment's policy and actual sockets
to decide whether a destination bypasses TUN.

For deployments designed to fall back to DHCP or the prior service resolver,
check that a supervisor publishes session-scoped DNS only after the engine's
controller and split-DNS readiness pass. Check that engine failure makes the
supervisor withdraw DNS, and that loss of the supervisor's session removes its
publication. Check that the physical resolver actually answers during fallback.
For recovery, verify DNS is republished after readiness and then repeat new
connections through the real app. Keep persistent service DNS and the
established overlay resolvers in their existing roles.

Run engine and supervisor fault cases only under the
[disruptive-change contract](network_change_recovery.md), preferably in a
non-TUN canary or on an isolated host. A non-TUN canary exercises proxy,
controller and DNS listeners. Claims about OS resolver adoption or TUN need a
separate witness in the corresponding environment. Use a common fault start
timestamp and record time to resolver fallback, time to DNS republication
and time to business recovery separately. For an automatic rollback, prove
both the timeout action without acknowledgment and the healthy acknowledgment
path. Use the same measurement, time window and a non-empty denominator for
before/after comparisons. Distinguish connection counts from transferred bytes.

## Shadowrocket (macOS ARM)

### The Problem

Shadowrocket's `tun-excluded-routes` adds a system route `100.64/10 → default gateway (en0)` for each excluded CIDR. This route has higher priority (`UGSc`) than Tailscale's route (`UCSI`), hijacking all Tailscale traffic.

### The Fix (Three Settings)

Three Shadowrocket settings work together to handle Tailscale traffic correctly:

#### 1. `[Rule]` — Add DIRECT rule (handles TUN-level routing)

```
IP-CIDR,100.64.0.0/10,DIRECT
```

This lets Tailscale traffic enter the Shadowrocket TUN interface, where the DIRECT rule passes it through without proxying. The system route table remains clean.

#### 2. `skip-proxy` — Add Tailscale CGNAT range (fixes browser 503)

In `[General]`, add `100.64.0.0/10` to `skip-proxy`:

```
skip-proxy = 192.168.0.0/16, 10.0.0.0/8, 172.16.0.0/12, 100.64.0.0/10, localhost, *.local, captive.apple.com
```

**Why this is needed**: Browsers (Chrome, Safari) use the system proxy set by the VPN profile, not `http_proxy` env vars. Without `skip-proxy`, the browser sends Tailscale requests to Shadowrocket's proxy process. The DIRECT rule tells the proxy to connect "directly" — but the proxy connects via Wi-Fi (en0), not Tailscale's utun, resulting in HTTP 503.

With `skip-proxy`, the system bypasses the proxy entirely for these IPs. The browser connects through the normal OS network stack where Tailscale's routing works correctly.

#### Check a macOS proxy exception without changing settings

Use this when a parent wildcard might already cover a host and its subdomains. Replace the example arguments with the candidate suffix, followed by the real child hostnames to check. You can include a known proxied hostname as a control. The comparison evaluates HTTPS URLs against current system settings and a copy with the candidate's exact and wildcard entries removed when present or added when absent. It uses Apple's [system proxy settings](https://developer.apple.com/documentation/cfnetwork/cfnetworkcopysystemproxysettings%28%29) and [URL proxy selection API](https://developer.apple.com/documentation/cfnetwork/cfnetworkcopyproxiesforurl%28_%3A_%3A%29).

```bash
/usr/bin/swift - service.example.com files.service.example.com <<'SWIFT'
import CFNetwork
import Foundation

let hosts = Array(CommandLine.arguments.dropFirst())
let key = kCFNetworkProxiesExceptionsList as String
guard let suffix = hosts.first?.lowercased(),
      let current = CFNetworkCopySystemProxySettings()?.takeRetainedValue() as? [String: Any] else {
    fputs("Provide a suffix and make sure the system proxy settings are readable.\n", stderr)
    exit(2)
}
let exceptions = current[key] as? [String] ?? []
let candidate = [suffix, "*." + suffix]
let kept = exceptions.filter { !candidate.contains($0.lowercased()) }
let hasException = kept.count < exceptions.count

func proxyTypes(for url: URL, settings: [String: Any]) -> String {
    let choices = CFNetworkCopyProxiesForURL(url as CFURL, settings as CFDictionary)
        .takeRetainedValue() as? [[String: Any]] ?? []
    let types = choices.compactMap { $0[kCFProxyTypeKey as String] as? String }
    return types.isEmpty ? "unknown" : types.joined(separator: ", ")
}

var alternate = current
alternate[key] = hasException ? kept : exceptions + candidate
let column = hasException ? "without" : "with"
for host in hosts {
    guard let url = URL(string: "https://\(host)/") else { continue }
    print("\(host)  current=\(proxyTypes(for: url, settings: current))  \(column)=\(proxyTypes(for: url, settings: alternate))")
}
SWIFT
```

`kCFProxyTypeNone` means CFNetwork chose to bypass the system proxy for that URL. If both columns show it, use a known proxied URL with the same settings to establish that the system proxy is active before treating the candidate as redundant. A shift between a proxy and `kCFProxyTypeNone` shows that the exception changes CFNetwork's choice. An auto-configuration result leaves the final proxy choice pending. This probe sends no HTTP request. Verify the actual application connection separately for clients with their own proxy settings, TUN forwarding, and transfer throughput.

#### 3. `tun-excluded-routes` — Do NOT add `100.64.0.0/10`

**Never** add `100.64.0.0/10` to `tun-excluded-routes`. This breaks Tailscale completely:
- Shadowrocket adds `100.64/10 → en0 (UGSc)` to the system route table
- This overrides Tailscale's `100.64/10 → utun (UCSI)` route
- Result: `tailscale ping` works (Tailscale-layer), but SSH, ping, curl, browser all fail (OS-layer)
- Reverting and restarting Shadowrocket VPN restores the routes

### Config API

Shadowrocket exposes a config editor API when the **Edit Plain Text** view is open:

```bash
# Read current config
NO_PROXY="<shadowrocket-ip>" curl -s "http://<shadowrocket-ip>:8080/api/read"

# Save updated config (replaces editor buffer)
NO_PROXY="<shadowrocket-ip>" curl -s -X POST "http://<shadowrocket-ip>:8080/api/save" --data-binary @config.txt
```

**Detect Shadowrocket IP**: The device IP changes with DHCP. Do not hardcode it. Detect it before use:

```bash
# If you know the device is on the same subnet
# Check common ports or use mDNS
curl --noproxy '*' -s --connect-timeout 2 "http://192.168.31.110:8080/api/read" | head -1
```

**Port conflict warning**: Shadowrocket's config API listens on port 8080 by default, which may conflict with other services (e.g., whisper.cpp server, development proxies). If the API returns unexpected content (HTML, JSON from another service), verify what is actually listening on the port:

```bash
lsof -nP -iTCP:8080 | head -5
```

If another service owns port 8080, you need to either stop that service or access the Shadowrocket API from a different device on the same network.

**Critical**: Use `--data-binary`, NOT `-d`. The `-d` flag URL-encodes the content, corrupting `#`, `=`, `&` and other characters in the config. This **destroys the entire configuration** — all rules, settings, and proxy groups are lost. The user must restore from backup.

```bash
# CORRECT — preserves raw content
curl -s -X POST "http://<ip>:8080/api/save" --data-binary @config.txt

# WRONG — URL-encodes special chars, destroys config
curl -s -X POST "http://<ip>:8080/api/save" -d @config.txt
```

**Important**: The API `save` only writes to the editor buffer. The user must click **Save** in the Shadowrocket UI to persist changes. After saving, the VPN connection must be restarted for route changes to take effect.

**API lifecycle and exposure** (verified 2026-09-13, macOS Catalyst build): the API listens on `*:8080` — **all interfaces, so the whole LAN can read *and* rewrite the proxy config while it is up** — and exists only while the Edit Plain Text view is open. Leaving that view (back button) stops the listener. Never leave the editor open unattended; verify shutdown with `lsof -nP -iTCP:8080 -sTCP:LISTEN` (expect zero rows). `api/read` returns the editor buffer with a `# Shadowrocket: <timestamp>` header line, so it reflects unsaved edits, not necessarily the on-disk config.

### Direct database writes (default.db) — when the GUI is not an option

The live config on macOS is a SQLite FTS3 table, not the `.conf` text (the text is an export view):

```
~/Library/Containers/com.liguangming.Shadowrocket/Data/Documents/Databases/default.db
  table config(section, name, value, option, ext, remarks, created)
```

Read the saved rule list in ascending `rowid` order and keep new rules ahead of the relevant `FINAL`. `FINAL` need not be the highest `rowid`. Check earlier proxy rules and preserve the content and relative order of all existing rules, including the tail after `FINAL`. On macOS Catalyst, a fresh request has matched a more specific suffix even with a broader suffix earlier in the saved list. Use the native proxy log from the same request to establish which rule the tunnel actually chose. Inspect compiled settings in `~/Library/Group Containers/group.com.liguangming.Shadowrocket/rule.db` (NSKeyedArchiver bplists per config section). The domain decision table is a separate compiled product described below.

Contract for safe writes:

1. Before interrupting the app or VPN, follow the [network-change recovery contract](network_change_recovery.md). Use SQLite's backup API to retain committed WAL content and independently verify the snapshot.
2. Coordinate the active writer, then compare the live schema and complete rows with the snapshot inside the write transaction. Drift aborts the write; do not replace later content with an old backup.
3. Restore the original app/VPN intent and verify actual configuration adoption and the target connection. An app quit does not establish tunnel disconnection; do not reconnect an originally disconnected VPN as an incidental effect.
4. Before relying on direct writes, inspect the selected configuration's subscription/update behavior. A refresh can replace subscription-owned content; retain an explicit replay path or use enabled local modules for supported durable rules. Do not infer the current update switch from a past installation's default.

5. **Writes to default.db do NOT reach the tunnel by themselves** (verified 2026-09-13): the tunnel consumes compiled products, and the app only regenerates them on its own events. Deleting `rule.db` yields **zero** routes (it is a config source, not a rebuildable cache). After direct db writes the app must be made to recompile — see the pipeline below.

**Compile pipeline, mapped by lsof + byte-level forensics (2026-09-13 evening):**

- The tunnel process (`MacPacketTunnel.appex`) **mmap's `~/Library/Group Containers/group.com.liguangming.Shadowrocket/default.db.rule`** — an `XDAT`-magic binary decision table used for domain/rule matching. `tun-excluded-routes` CIDRs are **not** in it (byte-pattern search finds none of them).
- The excluded routes come from `rule.db` → table `rule` → row `key='general'` → NSKeyedArchiver bplist → `tun-excluded-routes` string array. The selected policy's `ipcidr` rows mirrored that set in this experiment, but editing them alone injected **nothing** — the bplist array was the load-bearing copy.
- **On this Catalyst build every GUI compile trigger failed**: double-clicking or keyboard-selecting **Compile Config** (click selects the row; Enter/Space bounce back to Home with no recompile), **Edit Plain Text**'s `api/save` (the editor is an embedded WKWebView CodeMirror page on `*:8080`; its web Save button *is* `POST /api/save`, which writes only the web session buffer — `default.db` mtime unchanged, no recompile), and subscription refresh (`shadowrocket://update-subs`) all left `default.db.rule`'s mtime untouched.
- **Successful experiment on that build: patch `rule.db`'s `general` bplist, then quit+relaunch the app.** New segment strings were appended to the archiver's `$objects` tail, preserving existing UIDs; the array's `NS.objects` list was replaced and serialized with `plistlib.dumps(..., FMT_BINARY)`. Relaunch + reconnect installed the excluded routes; the app did **not** overwrite the patched `rule.db` on launch. This is dated evidence, not a universal compile/recovery recipe. Keep destination lists and configuration-replay scripts in the user's local configuration; this skill does not bundle them.
- **`general` bplist types & NSKeyedArchiver UID-aliasing trap (verified on macOS Catalyst `2.2.93`)**: Shadowrocket's `generalKeySet` compiles these keys as `NSMutableArray<NSString>` (`dns-server`, `fallback-dns-server`, `direct-dns-server`, `proxy-dns-server`, `tun-excluded-routes`, `bypass-tun`, `tun-included-routes`, `skip-proxy`, `always-real-ip`, `hijack-dns`, `low-power-system-domains`), while boolean flags such as `dns-direct-system` and `dns-fallback` are stored as scalar `NSString` (`"true"`/`"false"`). `NSKeyedArchiver` aliases identical scalar strings and empty arrays to a single `$objects` UID (for example, multiple unrelated boolean flags sharing one `"true"` UID, or arrays sharing an empty array UID). Direct `rule.db` patches must rebind the dictionary slot's value UID (and clone any array whose UID has refcount > 1) rather than mutating `$objects[uid]` in place; validate generated blobs with Apple's `NSKeyedUnarchiver` before deploying.
- **Re-verifying across app upgrades (dual Mach-O + backup readback)**: do not assume `2.2.93` key types, defaults, or archiver layout carry forward unchanged. Inspect **both** Mach-O binaries separately — the main app binary (compiler/writer side, e.g., `generalKeySet`) and `PlugIns/MacPacketTunnel.appex` (runtime consumer side, e.g., `parseGeneral` and `isDNSDirectSystem`) — using `strings` only to locate anchors, then `otool -oV` / `nm` / `objdump` to verify default branches and value types (`strings` alone proves key presence, never defaults or serialization shape). Cross-check findings against a read-only backup of live `rule.db`'s `general` bplist (`plistlib` + `NSKeyedUnarchiver`) before updating direct-write tooling on a newer build.
- For a current change, compare the full intended, compiled and installed route sets and test the actual target connection. An aggregate route count cannot establish adoption.

### Local modules (.sgmodule) — the durable injection point

Local module files live at `~/Library/Containers/com.liguangming.Shadowrocket/Data/Documents/Modules/*.sgmodule`. Confirm that the module is enabled in the selected configuration; file presence alone is not activation evidence. Inspect enabled module `[General]` settings alongside the global configuration and compiled exclusions before replaying changes. The dated observation that particular keys had no effect does not establish that every `[General]` key is ignored on another build. Verify the actual rule match and compiled result rather than inferring precedence from the module's location.

### Per-app traffic splitting on macOS — what can and cannot escape the TUN

Goal shape: "app X's traffic should not touch the metered proxy (and ideally not even the TUN/status-bar counters)". These mechanisms stack at different layers:

| Mechanism | Layer | Effect | Limit |
|---|---|---|---|
| `[Rule]` DIRECT (config body or module) | policy | zero proxy cost, traffic forwarded by the tunnel directly | still traverses TUN → still counted in the status-bar speed |
| `tun-excluded-routes` += app CIDRs | route table | packets to those CIDRs never enter the TUN; status bar silent | only catches packets whose destination IP is the real CDN IP **at connect time** |
| `always-real-ip` / `fake-ip-filter` | DNS answer | would return real IPs so excluded-routes can catch them | **non-functional on the macOS Catalyst build** (see below) |

The decisive variable is **how the app resolves** its download/upload hosts:

- **Apps that connect to literal IPs** (e.g. BaiduNetdisk's downloader, which gets CDN IPs from its dispatch API and never asks the system resolver): packets carry real destination IPs, so `tun-excluded-routes` catches them at the route layer. Verified working: 90+ tunnel-forwarded connections to its CDN ranges dropped to zero after exclusion; the status bar went silent during active downloads.
- **Apps that use the system resolver** (Feishu/Lark and most): they receive fake IPs (`198.18.0.0/15`) — under this TUN *every* domain resolves to a fake IP, including DIRECT-ruled ones, so `dig` cannot discriminate policy. The packet enters the TUN with a fake destination, excluded-routes never match, and the tunnel forwards post-resolution. For these apps the status bar always counts.

`always-real-ip` / `fake-ip-filter` would close this gap, but on the macOS Catalyst build they are accepted by the config layer and inert at runtime — verified dead via four independent paths: module `[General]`, direct db writes with three syntax variants, the official Edit Plain Text API + GUI Save chain, and the absence of any Fake IP settings page (the `DLWFakeIPViewController` in the binary is iOS-only). Until a build ships them working, the only way to silence the status bar for a system-resolver app is to disconnect the VPN during its bulk transfer.

**Instruments that tell the truth on this machine:**

```bash
# Which form an app's traffic takes: fake-IP (system resolver) vs real-IP (literal connect)
lsof -nP -iTCP -a -p <pid> | grep ESTABLISHED    # destination column: 198.18.x vs real

# Split-brain-proof per-policy throughput (status bar shows the SUM of these two):
plutil -p ~/Library/Group\ Containers/group.com.liguangming.Shadowrocket/NetworkUsage
#   directInPerBytes + proxyInPerBytes == inPerBytes (exactly) — DIRECT traffic IS counted.

# What the tunnel is forwarding where (DIRECT forwarding shows as real-IP sockets owned by the tunnel):
lsof -nP -iTCP -a -p $(pgrep -f MacPacketTunnel) | grep ESTABLISHED
```

**Post-fix stale TUN sockets on already-running apps**: Adding `tun-excluded-routes`
or `DIRECT` rules changes routing only for *new* sockets (`route -n get` immediately
shows the physical interface), while long-lived apps (such as video-conferencing or
persistent UDP/TCP clients) retain pre-existing sockets bound to the TUN local
address (`198.18.0.1` — both real public-IP UDP/TCP flows and Fake-IP `198.18.x.x`
sockets). Audit **both TCP and UDP** via `lsof -nP -i -a -p <pid>`, separate real-IP
from Fake-IP sockets, restart the client in an idle window, and re-audit; a Fake-IP
socket that reappears *after* restart identifies an uncovered domain rule.

### Example tun-excluded-routes (correct)

```
tun-excluded-routes = 10.0.0.0/8, 127.0.0.0/8, 169.254.0.0/16, 172.16.0.0/12, 192.0.0.0/24, 192.0.2.0/24, 192.88.99.0/24, 192.168.0.0/16, 198.51.100.0/24, 203.0.113.0/24, 224.0.0.0/4, 255.255.255.255/32
```

Note: `100.64.0.0/10` is intentionally absent.

### Complete Working Reference Config for Tailscale Compatibility

This is a validated reference showing the correct relationship between `skip-proxy`, `tun-excluded-routes`, and `[Rule]` for Tailscale coexistence:

```
[General]
# skip-proxy: bypass the HTTP proxy for these destinations (fixes browser 503)
# 100.64.0.0/10 MUST be here for browser access to Tailscale IPs
skip-proxy = 192.168.0.0/16, 10.0.0.0/8, 172.16.0.0/12, 100.64.0.0/10, localhost, *.local, captive.apple.com

# tun-excluded-routes: CIDRs excluded from TUN routing (sent directly via physical interface)
# 100.64.0.0/10 must NOT be here — including it creates an en0 route that overrides Tailscale
tun-excluded-routes = 10.0.0.0/8, 127.0.0.0/8, 169.254.0.0/16, 172.16.0.0/12, 192.0.0.0/24, 192.0.2.0/24, 192.88.99.0/24, 192.168.0.0/16, 198.51.100.0/24, 203.0.113.0/24, 224.0.0.0/4, 255.255.255.255/32

[Rule]
# Tailscale traffic enters TUN but is passed through without proxying
IP-CIDR,100.64.0.0/10,DIRECT
# ... other rules ...
```

**Key points**:
- `skip-proxy` — YES, include `100.64.0.0/10` (browser bypass)
- `tun-excluded-routes` — NO, never include `100.64.0.0/10` (would hijack routing)
- `[Rule]` — YES, include `IP-CIDR,100.64.0.0/10,DIRECT` (TUN passthrough)

### Literal-IP Controls and DIRECT Path Failures

With an explicit HTTP proxy, record CONNECT status separately from the origin HTTP status. A failed CONNECT with origin status `000` is a tunnel failure before any origin HTTP response. It cannot establish an application outage.

`curl --connect-to` preserves the TLS hostname and HTTP authority while changing the connection target. In a proxy tunnel, verify the actual CONNECT target and outbound rule for each probe. A hostname can match `DIRECT` while the corresponding literal IP falls through to `PROXY`. Success in that comparison proves reachability through the alternate path. Use a literal-IP control to isolate DNS or fake-IP handling only after confirming that both probes used the same outbound path. Match each probe to the proxy's native rule log or its actual socket.

If the hostname resolves correctly, inspect the TCP handshake on the physical interface. Repeated SYN retransmissions with no SYN-ACK or RST establish that the observed path failed before TLS. Probe the same endpoint from authorized peers on verified exits before asking the user to switch networks. Compare the same client, endpoint, TLS identity and proxy rule across exits when feasible. Record the actual exit for each test. A healthy alternate exit narrows the affected path. Attribute the drop to a specific hop, ISP or filtering mechanism only with evidence that identifies it.

### Shadowrocket DIRECT Plane vs. Upstream UDP/53 DNS Failure

When Shadowrocket uses system DNS (inheriting DHCP router DNS such as `192.168.0.1`) and the venue router or ISP drops UDP/53, the failure mimics Step 2J TUN DIRECT split-brain almost identically:

- **Before tunnel restart**: cached DIRECT domains still answer while newly queried DIRECT domains (such as a custom API gateway) fail with `SSL_ERROR_SYSCALL`, `ECONNRESET`, or proxy-port `HTTP 503`.
- **After tunnel restart**: restarting `MacPacketTunnel` clears its DNS cache and immediately breaks **every** DIRECT domain on a brand-new tunnel PID, while `--resolve <host>:443:<real-ip>` via TUN still returns `200` and proxied overseas domains continue working (resolved at the remote exit node).

**Why `dig @<ns>` and `dig -b <lan-ip>` can mislead in BOTH directions under TUN**: default `dig` routes UDP/53 into `utun*`, and `dig -b <lan-ip>` only binds the source IP without setting macOS `IP_BOUND_IF`, so off-subnet packets still enter the TUN. That breaks diagnostics in both directions: a domestic resolver can **falsely time out** when pushed into a broken TUN even though physical `en0` UDP/53 works, while an overseas resolver such as `1.1.1.1` can **falsely succeed** (at high RTT, ~1 s) over the overseas proxy tunnel even when `en0` drops 100% of UDP/53 to that IP. In addition, a venue/ISP can drop UDP/53 selectively (for example, router DNS + `223.5.5.5` + `114.114.114.114` time out while `119.29.29.29` UDP/53 and DoH to `223.5.5.5` still answer) and physical-interface TCP/53 can diverge from UDP/53, so TCP/53 success does not establish UDP/53 health.

> **Diagnostic hygiene during DNS outages**: avoid bare `arp -a`, which attempts reverse PTR DNS lookups for every neighbor and can stall for ~20 minutes when UDP/53 is dead; always pass `-n` (`arp -an`).

**Interface-bound physical DNS bisection (macOS)**:

```bash
python3 - <<'PY'
import socket, struct, time

phys_if = "<phys-if>"  # active physical interface from `ifconfig -l` + `ipconfig getifaddr` (e.g. en0 or dock en11)
if_idx = socket.if_nametoindex(phys_if)
IP_BOUND_IF = 25  # macOS IP_BOUND_IF
query = (
    b"\x12\x34\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00"
    b"\x07example\x03com\x00\x00\x01\x00\x01"
)

for ns in ["192.168.0.1", "223.5.5.5", "119.29.29.29", "114.114.114.114", "1.1.1.1"]:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.IPPROTO_IP, IP_BOUND_IF, struct.pack("I", if_idx))
    s.settimeout(2.0)
    t0 = time.time()
    try:
        s.sendto(query, (ns, 53))
        data, _ = s.recvfrom(512)
        print(f"{phys_if} UDP/53 -> {ns:15s}: OK ({(time.time()-t0)*1000:.1f}ms)")
    except Exception as e:
        print(f"{phys_if} UDP/53 -> {ns:15s}: FAIL {e}")
    finally:
        s.close()
PY

# Cross-check DoH over the physical interface when UDP/53 is selectively dropped:
curl -sS --noproxy '*' --interface <phys-if> --max-time 4 \
  "https://223.5.5.5/resolve?name=example.com&type=A"
```

**Targeted recovery**:

1. Record the original DNS (`networksetup -getdnsservers Wi-Fi`) and confirm no sibling session or watchdog is actively mutating Shadowrocket or Wi-Fi DNS (`ps`, `nesessionmanager` logs).
2. Set the physical network service DNS to two independent operators verified live on that interface (do not blindly include a resolver whose UDP/53 just timed out on that wire):

```bash
networksetup -setdnsservers Wi-Fi <verified-dns-1> <verified-dns-2>
```

3. Run **one** bounded Shadowrocket reconnect under [network_change_recovery.md](network_change_recovery.md) so `MacPacketTunnel` reloads system DNS (`MacPacketTunnel` pins its upstream UDP/53 sockets at tunnel startup; changing Wi-Fi DNS via `networksetup -setdnsservers` alone does not move an already-running tunnel off a dead resolver until reload).
4. Verify DIRECT domains, proxied overseas endpoints, `dscacheutil -q host -a name <target-host>`, and the actual failing consumer runtime (for example Node `fetch` against the affected API endpoint, not only `curl` to `/`).
5. After leaving a broken venue network, restore automatic DHCP DNS if desired: `networksetup -setdnsservers Wi-Fi Empty`.

**Layer-0 hardening — Shadowrocket native bare-IP DoH (eliminates UDP/53 dependency, including 100%-UDP/53-blocked venues)**:

When a hotel, airport, or corporate network blocks **all** outbound UDP/53 (so even switching system DNS to public resolvers cannot recover), configure RFC 8484 bare-IP DoH directly in Shadowrocket `[General]` (compiled into `rule.db` `general` bplist):

```ini
[General]
# Bare-IP DoH requires zero bootstrap DNS and preserves in-region GeoDNS when using domestic resolvers
dns-server = https://223.5.5.5/dns-query, https://1.12.12.12/dns-query
# Automatic fallback if DoH is blocked (e.g., before captive-portal login); dns-fallback defaults to true when omitted
fallback-dns-server = 119.29.29.29, 223.5.5.5, system
# REQUIRED: default is true, which forces ALL DIRECT-ruled domains onto system UDP/53 and silently bypasses dns-server DoH!
dns-direct-system = false
```

- **Why `dns-direct-system = false` is load-bearing**: `MacPacketTunnel` checks `isDNSDirectSystem` on every `DIRECT` domain lookup; when `true`, it hardcodes `"system"` and ignores `dns-server`, leaving every DIRECT domain broken during a UDP/53 outage even though DoH is configured. On macOS, split-DNS overlays such as Tailscale (`*.ts.net` → `100.100.100.100`) and mDNS (`*.local`) are handled by dedicated `scutil --dns` scoped resolvers outside Shadowrocket and remain unaffected.
- **Runtime proof (do not stop at config write)**: after reloading the tunnel, confirm `lsof -nP -a -p $(pgrep -x MacPacketTunnel) -iTCP -iUDP` shows active `:443` DoH sockets (HTTP/2 TCP or HTTP/3 UDP to the configured DoH IPs). **Do not treat non-empty `:53` UDP sockets in `MacPacketTunnel` as proof of DoH regression**: any local process (including `dig @<ip>` or a health daemon's unbound real-IP probe) that sends UDP/53 through the TUN causes `MacPacketTunnel` to open persistent outbound UDP NAT sockets `-> <ip>:53` even while its own DNS resolver is 100% on DoH. For definitive proof, briefly pause any DNS watchdog, point Wi-Fi DNS at an RFC 5737 blackhole (`networksetup -setdnsservers Wi-Fi 192.0.2.53`), flush cache, verify an uncached DIRECT domain and a PROXY target still succeed, then immediately restore Wi-Fi DNS.

**Watchdog resilience & captive-portal safety**:
- Health daemons that hardcode a single UDP/53 real-IP resolver (such as only `223.5.5.5`) or a single bare-IP physical probe emit false `NO_REALIP` or false network-outage stand-downs during selective UDP/53 drops. Use multiple independent resolvers for real-IP lookup and at least two bare-IP targets for physical-path probing. Likewise, synthetic `doctor` commands must mirror the daemon's partial-vs-all DIRECT-plane contract: a single-target HTTPS timeout while sibling domestic targets return 2xx/3xx is partial degradation, not `TUN_DIRECT_SPLIT_BRAIN` or `TUN_FULL_STALL`.
- **Strict TLS on bare-IP DoH probes**: never pass `-k` / `--insecure` when probing `https://<doh-ip>/dns-query` or `/resolve`; captive portals intercept TCP/443 with self-signed certificates and `-k` turns a captive portal into a false `HTTP 200`. Probe `http://captive.apple.com/hotspot-detect.html` over the physical interface (`--interface <if>`) first; any non-`Success` body or redirect means a captive portal is active — restore DHCP DNS (`Empty`) and defer DNS overrides until login completes.
- **Auto-restore static DNS overrides on network change**: a manual `networksetup -setdnsservers` override persists across Wi-Fi switches and sleep/wake and can break captive portals or corporate split-DNS on the next network. Track the active network fingerprint (`interface|gateway|subnet`) and automatically restore original DHCP (`Empty`) when the network changes.

## Clash / ClashX Pro

### macOS Python urllib: empty environment can still select a proxy

[Python `getproxies()`](https://docs.python.org/3/library/urllib.request.html#urllib.request.getproxies) checks proxy environment variables first, then falls back to macOS System Configuration. Clearing `http_proxy`/`https_proxy` alone does not prove a `urllib` request bypasses the system proxy. Inspect the same interpreter and process environment used by the sender:

```bash
python3 - <<'PYCODE'
import urllib.request
from urllib.parse import urlsplit
for scheme, value in urllib.request.getproxies().items():
    if scheme in ('http', 'https', 'all'):
        peer = urlsplit(value)
        print(scheme, peer.hostname, peer.port)  # excludes userinfo and URL tokens
for host in ('localhost', '127.0.0.1', 'service.example.test'):
    print(host, 'bypass=', urllib.request.proxy_bypass(host))
PYCODE
scutil --proxy
```

Replace the example hosts with the task's actual destination and internal endpoint. The probe reports HTTP-proxy selection, not the eventual overseas egress or TUN bypass. Run it in the background job's actual environment when that differs from the shell. Do not print unredacted proxy URLs or credentials.

macOS system exceptions match the supplied hostname or literal IP; the inspected CPython `_proxy_bypass_macosx_sysconf` implementation does not resolve a hostname before matching an IP range. A fake-IP range exception therefore does not establish bypass for a domestic hostname. Verify `localhost` and `127.0.0.1` separately.

For a task-local environment comparison, follow the [client-specific procedure](#no_proxy-syntax-pitfalls). In CPython, a bypass-only environment can make the proxy map nonempty and suppress the macOS fallback. Preserve proxy selection for any proxy-required destinations the same child contacts, and check both destination classes. HTTP proxy bypass still uses system routing, including any active TUN. If the ordinary domain fails while a real-IP request with the original TLS host/SNI succeeds, diagnose the forwarding path. Keep sampled IPs out of persistent routing rules and leave certificate validation enabled.

### The Fix

Add Tailscale CIDRs to the rules section before `MATCH`:

```yaml
rules:
  - IP-CIDR,100.64.0.0/10,DIRECT
  - IP-CIDR,fd7a:115c:a1e0::/48,DIRECT
  # ... other rules ...
  - MATCH,PROXY
```

For Clash with TUN mode, also add to `tun.excluded-routes` (if TUN mode doesn't create conflicting system routes on macOS):

```yaml
tun:
  enable: true
  # Only if this doesn't create conflicting system routes:
  # excluded-routes:
  #   - 100.64.0.0/10
```

Test with `route -n get 100.x.x.x` after applying to confirm no `en0` hijack.

### Mihomo Root TUN on macOS: LAN-Router DNS Bypass, GeoDNS Steering & `pf` Coexistence with Tailscale

Apply this branch only when the owning deployment intentionally uses root
`mihomo` with `auto-route: true`, `strict-route: true` and its existing
static-DNS or fail-closed policy. For a physical default route with
session-scoped, fail-open DNS, see [Selective TUN and session-scoped DNS](#selective-tun-and-session-scoped-dns).
Watch for these recurring root causes in the strict-route design:

1. **LAN-router DHCP DNS bypasses macOS TUN `dns-hijack`**:
   - Even with `tun.dns-hijack: [any:53, tcp://any:53]`, macOS TUN cannot intercept DNS packets addressed to a local LAN router IP (e.g. `192.168.0.1` via DHCP), because LAN subnets are routed directly on `en0`.
   - **Fix**: Bind `mihomo` DNS to `127.0.0.1:53` and explicitly lock the active macOS network service DNS to `127.0.0.1` (`sudo networksetup -setdnsservers <service> 127.0.0.1`), then confirm `scutil --dns` lists only `127.0.0.1`.
2. **Authoritative GeoDNS steering breaks `DIRECT` latency under `#PROXY` DoH**:
   - Adding `DOMAIN-SUFFIX,<domestic-service>,DIRECT` while all DNS resolves via an overseas `#PROXY` DoH server (`https://1.1.1.1/dns-query#PROXY`) causes GeoDNS-aware providers to hand back overseas CDN POPs (high RTT) instead of nearby local POPs.
   - **Fix**: Add a narrow `dns.nameserver-policy` keyed *only* to those specific GeoDNS-sensitive domains using an IPv4-literal local DoH endpoint (`#DIRECT`), leaving `dns.nameserver` on `#PROXY` DoH for all other domains.
3. **macOS `pf` kill-switch + selective `DIRECT` + Tailscale Network Extension (`SO_BOUND_IF`)**:
   - Tailscale's standalone macOS system extension (`io.tailscale.ipn.macsys.network-extension`) binds sockets directly to the physical NIC via `SO_BOUND_IF` as `root`. Add `+.tailscale.com`, `+.tailscale.io`, and `+.ts.net` to `dns.fake-ip-filter` so it never receives `198.18.0.0/15` fake IPs.
   - When combining a fail-closed `pf` egress kill-switch with selective `DIRECT` rules inside `mihomo`, run `mihomo` under a **dedicated non-`wheel`/non-`staff` macOS system group** (e.g. `sudo dseditgroup -o create -i 389 _mihomo`, `GroupName=_mihomo` in its LaunchDaemon) and allow `pass out quick on <iface> inet proto { tcp, udp } from any to any group _mihomo keep state`, plus narrow `user root` rules to Tailscale's controlplane block (`192.200.0.0/24`) + DERP map ports `{443, 3478}` and WireGuard UDP `41641`. If `mihomo` stops, zero processes hold that GID, keeping even `root:wheel` and login users fail-closed.
   - When auditing live sockets on macOS, pass `+c 0` to `lsof` and cross-reference PIDs against `ps -axo pid=,uid=,stat=,gid=,comm=` because default `lsof` truncates `COMMAND` to 9 characters (`io.tailsc`, `IPNExtens`) and skips zombie (`Z`) children.

## Surge

### The Fix

Add to the `[Rule]` section:

```
IP-CIDR,100.64.0.0/10,DIRECT
IP-CIDR,fd7a:115c:a1e0::/48,DIRECT
```

In Surge's **TUN Excluded Routes** (if available), the same caveat applies as Shadowrocket: excluding `100.64.0.0/10` may add an `en0` route. Test with `route -n get` to confirm.

Surge also supports `skip-proxy` and `always-real-ip`. Adding `skip-proxy` is **required** to fix browser 503 (same mechanism as Shadowrocket):

```
[General]
skip-proxy = 100.64.0.0/10, fd7a:115c:a1e0::/48
always-real-ip = *.ts.net
```

## NO_PROXY Environment Variable

### The Problem

Even when system routes are correct (Tailscale `utun` interface wins), an HTTP client configured to use a proxy can send internal requests to that proxy instead. Inspect the actual client and process configuration; environment-variable support differs by runtime. Node built-in proxy routing requires explicit enablement or an appropriate agent/dispatcher; see [Node proxy support](https://nodejs.org/api/cli.html#node_use_env_proxy1).

This is a **different conflict layer** from route hijacking — routes are fine, but the application bypasses them by sending traffic to the local proxy port.

### NO_PROXY Syntax Pitfalls

Match the host written in the URL. A request to a MagicDNS or vanity hostname needs a hostname entry even if DNS resolves it into an exempted subnet. A request to a literal IP needs an address entry or a range supported by that client. Use specific hostnames and addresses first. Keep suffixes and CIDRs within the task's destination policy. `100.0.0.0/8` includes public IP space beyond Tailscale's `100.64.0.0/10`. IP globs such as `192.168.*`, `10.*` and `100.*` are nonportable. The standalone `*` in the clients below bypasses every destination and is unsuitable for a targeted fix.

| Client's environment matcher | URL hostname | URL with a literal IP | When both cases are present |
|---|---|---|---|
| [Go standard `net/http`](https://go.dev/src/vendor/golang.org/x/net/http/httpproxy/proxy.go) | `example.test` covers the apex and subdomains. `.example.test` and `*.example.test` cover only subdomains. | Exact IPv4/IPv6 and CIDR. Use unbracketed IPv6 entries when omitting the port. `localhost` and loopback addresses bypass automatically. | First nonempty of `NO_PROXY`, then `no_proxy`. |
| [curl/libcurl](https://curl.se/libcurl/c/CURLOPT_NOPROXY.html) | A domain entry matches the domain and its subdomains. A leading dot has the same scope. Partial globs such as `*.example.test` are unsupported. | Exact IPv4 and unbracketed IPv6. CIDR was introduced in 7.86.0. Verify IPv6 ranges in the installed build before relying on them. | First nonempty of `no_proxy`, then `NO_PROXY` when no explicit bypass option is set. |
| [CPython `urllib.request`](https://docs.python.org/3/library/urllib.request.html#urllib.request.ProxyHandler) | Domain entries match the apex and subdomains with or without a leading dot. Partial globs are unsupported in the [environment matcher](https://github.com/python/cpython/blob/3.14/Lib/urllib/request.py). | Use a literal address as represented in the URL authority. The environment matcher has no CIDR support. | `no_proxy` takes precedence. An explicitly empty `no_proxy` removes the uppercase entry. |
| [Requests](https://requests.readthedocs.io/en/latest/_modules/requests/utils/#should_bypass_proxies) | Use the actual Requests version's hostname matching. | Requests' own CIDR matcher applies to literal IPv4 only. | Its own environment selection takes the first nonempty value, `no_proxy` before `NO_PROXY`. It can also consult the platform bypass matcher. |

1. Inspect the affected process or container's `NO_PROXY` and `no_proxy` and whether a proxy is configured for the URL's scheme. Inspect bypass targets privately and leave proxy credentials out of output. Check application-specific settings and, for system consumers, the [macOS exception comparison](#check-a-macos-proxy-exception-without-changing-settings). For CPython on macOS, check [which proxy settings `urllib` actually uses](#macos-python-urllib-empty-environment-can-still-select-a-proxy).
2. Select the failing URL's hostname or literal address. Preserve existing required exceptions and resolve any case conflict deliberately. For a task-local trial, pass the intended list as both variables to the single affected invocation when that client uses environment bypass. For example, with `localhost` already required, the candidate `localhost,peer.example.test,100.64.0.10` adds a synthetic name and literal IPv4 without relying on range syntax. Keep the parent environment and persisted settings out of the trial.
3. Check proxy selection in the actual client for the failing URL and a known proxy-required control. Use Go's `http.ProxyFromEnvironment` on a constructed request in a fresh process, `urllib.request.proxy_bypass` on the actual URL authority in the same interpreter and environment, or Requests' `Session.merge_environment_settings` when its session uses environment settings. Those checks can run without sending requests. For curl, compare the selected proxy and connection destination in bounded curl diagnostics. Keep verbose output private. When an actual request is authorized, replay the original operation through the affected client with its normal TLS validation and success criteria. Proxy selection alone does not establish application recovery or the eventual TUN route.

### MagicDNS Recommendation

Prefer the device's MagicDNS name when it is available. Verify the short name or FQDN actually passed to the client.

Check MagicDNS status:
```bash
tailscale dns status
```

## SSH ProxyCommand and Git Operations

### The Problem

Many developers in China configure SSH with `ProxyCommand connect -H 127.0.0.1:<port>` to tunnel SSH through their HTTP proxy. This works fine for interactive SSH and small operations. But when Shadowrocket (or Clash/Surge) runs in TUN mode, this creates a **double tunnel**:

1. `connect -H` creates an HTTP CONNECT tunnel to the local proxy port
2. Shadowrocket TUN captures the same traffic at the system level

The landing proxy sees a long-lived HTTP CONNECT connection and may drop it during large data transfers (`git push`, `git clone` of large repos).

### Data Flow Comparison

```
Double tunnel (broken):
SSH → connect -H (HTTP CONNECT tunnel) → Shadowrocket local port 1082
                                          → Shadowrocket TUN → landing proxy → GitHub

Single tunnel (correct):
SSH → system network stack → Shadowrocket TUN → landing proxy → GitHub
```

The HTTP CONNECT tunnel adds protocol framing overhead. The landing proxy (落地代理) sees a long-lived HTTP CONNECT connection and may apply aggressive timeouts or buffer limits, dropping the connection during large transfers.

### Detecting TUN Mode

```bash
# If utun interfaces exist (other than Tailscale's), a VPN TUN is active
ifconfig | grep '^utun'
```

If Shadowrocket/Clash/Surge TUN is active, `ProxyCommand connect -H` is redundant.

### The Fix — SSH over Port 443 without ProxyCommand

```bash
# 1. Add ssh.github.com host key
ssh-keyscan -p 443 ssh.github.com >> ~/.ssh/known_hosts

# 2. Update ~/.ssh/config
```

```
Host github.com
    HostName ssh.github.com
    Port 443
    User git
    # No ProxyCommand — Shadowrocket TUN handles routing at the system level.
    # Port 443 gets longer timeouts from landing proxies than port 22.
    ServerAliveInterval 60
    ServerAliveCountMax 3
    IdentityFile ~/.ssh/id_ed25519
```

### Why Port 443

HTTP proxies (and landing proxies) are optimized for port 443 traffic:
- **Longer connection timeouts**: HTTPS connections are expected to be long-lived (WebSocket, streaming, large file downloads)
- **Larger buffer limits**: Proxies allocate more resources for 443 traffic
- **No protocol inspection**: Port 22 may trigger deep packet inspection on some proxies; 443 is treated as opaque TLS

GitHub officially supports SSH on port 443 via `ssh.github.com` — it's the same service, same authentication, different port.

### Fallback When VPN Is Off

Without Shadowrocket TUN, SSH can't reach GitHub directly from China. Options:

1. **Keep old config as comment** — manually uncomment ProxyCommand when needed
2. **Use Match directive** — conditionally apply ProxyCommand (advanced):

```
Host github.com
    HostName ssh.github.com
    Port 443
    User git
    ServerAliveInterval 60
    ServerAliveCountMax 3
    IdentityFile ~/.ssh/id_ed25519

# Uncomment when Shadowrocket is off:
#   ProxyCommand /opt/homebrew/bin/connect -H 127.0.0.1:1082 %h %p
```

### Verification

```bash
# Auth test
ssh -T git@github.com
# → Hi username! You've successfully authenticated...

# Verbose — confirm ssh.github.com:443
ssh -v -T git@github.com 2>&1 | grep 'Connecting to'
# → Connecting to ssh.github.com [20.205.243.160] port 443.

# Large transfer test
cd /path/to/repo && git push origin main
```

### Performance Trade-off

Connection setup is slightly slower (~6s vs ~2s) because TUN routing has more network hops than a direct HTTP CONNECT tunnel. Actual data transfer speed is the same (bottlenecked by bandwidth, not connection setup).

## General Principles

### Conflict Layers

Proxy tools create conflicts at several independent layers on macOS. Layers 1-3 affect Tailscale connectivity; Layer 4 affects SSH git operations; Layer 5 affects VM/container runtimes:

| Layer | Setting | What it controls | Symptom when wrong |
|-------|---------|------------------|--------------------|
| 1. Route table | `tun-excluded-routes` | OS-level IP routing | Everything broken (SSH, curl, browser). `tailscale ping` works but `ping` doesn't |
| 2. HTTP env vars | `http_proxy` / `NO_PROXY` | CLI tools (curl, wget, Python, Node.js) | `curl` times out, SSH works, browser works |
| 3. System proxy | `skip-proxy` | Browser and system HTTP clients | Browser 503, `curl` works (both with/without proxy), SSH works |
| 4. SSH ProxyCommand | `ProxyCommand connect -H` | SSH git operations (push/pull/clone) | `ssh -T` works, `git push` fails intermittently with `failed to begin relaying via HTTP` |
| 5. VM/Container proxy | Docker/OrbStack proxy config | `docker pull`, `docker build` | Host `curl` works, `docker pull` times out (TLS handshake timeout) |

**Each layer is independent.** A fix at one layer doesn't help the others. You may need fixes at multiple layers simultaneously.

### Why tun-excluded-routes Breaks Tailscale

On macOS, when a VPN tool excludes a CIDR from its TUN interface, it typically adds a system route pointing that CIDR to the default gateway via `en0`. For `100.64.0.0/10`:

```
100.64/10  192.168.x.1  UGSc  en0       ← VPN tool adds this
100.64/10  link#N       UCSI  utun7     ← Tailscale's route
```

macOS route priority: `UGSc` > `UCSI` for same prefix length. Result: Tailscale traffic goes to the router, which has no route to 100.x addresses.

### Why skip-proxy Is Needed for Browsers

Even with correct routes and a DIRECT rule, browsers can still get 503. The flow:

1. Browser sends request to Shadowrocket's system proxy (set by VPN profile)
2. Shadowrocket matches `IP-CIDR,100.64.0.0/10,DIRECT`
3. Shadowrocket tries to connect "directly" — but from its own process context, via Wi-Fi (en0)
4. `100.x.x.x` is unreachable via en0 → 503

`curl` works because it uses the `http_proxy` env var (or no proxy with `--noproxy`), going through the OS network stack where Tailscale routing works. Browsers don't use `http_proxy` — they use the system proxy.

Adding `100.64.0.0/10` to `skip-proxy` makes the system bypass the proxy entirely for those IPs. The browser connects directly through the OS network stack → Tailscale utun handles routing → connection succeeds.

### The Correct Approach

For full Tailscale compatibility with proxy tools, apply all of these fixes:

1. **`[Rule]`**: `IP-CIDR,100.64.0.0/10,DIRECT` — handles TUN-level traffic
2. **`skip-proxy`**: Add `100.64.0.0/10` — fixes browser access
3. **HTTP client environment**: Apply the [client-specific bypass procedure](#no_proxy-syntax-pitfalls) when the affected application uses proxy variables.
4. **SSH `~/.ssh/config`**: Remove `ProxyCommand`, use `ssh.github.com:443` — fixes git push/pull

**Critical anti-pattern**: Do NOT add `100.64.0.0/10` to `tun-excluded-routes` — this breaks everything (see "Why tun-excluded-routes Breaks Tailscale" above).

### Quick Verification

For direct-path fixes, always verify:

```bash
# Route should go through Tailscale utun, not en0
route -n get <tailscale-ip>

# Should show only one 100.64/10 route (Tailscale's)
netstat -rn | grep 100.64

# SSH must work
ssh -o ConnectTimeout=5 <user>@<tailscale-ip> 'echo ok'

# curl must work (with and without proxy)
curl --noproxy '*' -s -o /dev/null -w "%{http_code}" http://<tailscale-ip>:<port>/
curl -s -o /dev/null -w "%{http_code}" http://<tailscale-ip>:<port>/

# Browser must work (open in Chrome, no 503)
```

**DERP-userspace exception:** If the main Skill's
[Step 2B-1](../SKILL.md#step-2b-1-tailscale-onlinederp-but-ordinary-ssh-tcp-times-out) applies,
do not use the direct-path checks above as recovery gates; follow its
[Step 6 DERP-userspace acceptance](../SKILL.md#step-6-verify-end-to-end).

### SSH Non-Login Shell Pitfall

When SSHing to a remote macOS machine, non-login shells don't load `~/.zshrc`. Tools installed via nvm, Homebrew, or other shell-level managers won't be in `$PATH`. Proxy env vars set in `~/.zshrc` also won't be loaded.

```bash
# FAILS — non-login shell, nvm/proxy not loaded
ssh <tailscale-ip> 'node --version'
# → command not found

# WORKS — explicitly source shell config
ssh <tailscale-ip> 'source ~/.zshrc 2>/dev/null; node --version'
# → v22.18.0
```

**Note**: `bash -lc` loads `.bash_profile` but NOT `.zshrc`. On macOS (default shell is zsh), always use `source ~/.zshrc` or `zsh -ic` for interactive shell initialization.

### localhost Proxy Interception in Scripts

For a loopback health check, warmup script or test harness using curl, follow [Step 2E](../SKILL.md#step-2e-fix-localhost-proxy-interception-in-scripts).

### Emergency Rollback

If a proxy config change breaks Tailscale connectivity:

```bash
# Revert the config change and restart Shadowrocket VPN
# This restores the original routes

# Or manually delete a conflicting route:
sudo route delete -net 100.64.0.0/10 <gateway-ip>
```

**Important**: Manually deleting a bad `en0` route with `sudo route delete` is only a temporary fix. Shadowrocket will re-add the route when the VPN connection is next reconnected or toggled. The only permanent fix is modifying the Shadowrocket configuration to remove `100.64.0.0/10` from `tun-excluded-routes` (it should never be there).

If `tun-excluded-routes` was modified, reverting it and restarting Shadowrocket will restore Tailscale's routing immediately.
