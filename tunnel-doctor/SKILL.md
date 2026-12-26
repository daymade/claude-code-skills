---
name: tunnel-doctor
description: >-
  MUST be used first for tunnel / proxy-path connectivity failures or slow throughput (网络故障 / 连不上 /
  代理或隧道下超时). Diagnoses Tailscale, proxy, TUN, DNS and SSH-tunnel problems on macOS and Windows/WSL,
  e.g. Tailscale ping works but SSH fails, curl works but browser gets 503, Git/Docker fails behind
  the proxy, or downloads crawl despite a reachable proxy. Not for application-layer bugs (use
  debugging-network-issues).
allowed-tools: Read, Grep, Edit, Bash
---

# Tunnel Doctor

Diagnose and fix conflicts when Tailscale coexists with proxy/VPN tools on macOS, with specific guidance for SSH access to WSL instances.

> **Methodology base:** the general diagnostic discipline this skill builds on — evidence over assumption, falsification over confirmation, layered isolation, counter-review — lives in the **debugging-network-issues** skill. This skill is the macOS Tailscale⨯proxy *domain* layer on top of it; reach for the base skill when the symptom is *not* a known Tailscale/proxy conflict.

**Ownership boundary:** this skill owns concrete local network-path operations:
Tailscale, route/DNS/proxy interception, VM/WSL propagation, TUN forwarding
planes, and proxy node/exit/chain capacity. Use `debugging-network-issues` as the
general method when the boundary is still unknown or the symptom belongs to
SSE/CDN/application protocol behavior. This keeps one concrete operator instead
of forcing the user to choose between two overlapping proxy doctors.

## Target and task scope

Before remote probes or changes, establish whether the target is a designated test machine,
an explicitly requested colleague's working computer, or unknown. Use the owner's existing
machine-purpose ledger and current task; do not log into a colleague's machine to classify it.
Saved SSH access and previous successful tests do not grant ongoing use. Use designated test
machines for routine testing; their unavailability does not authorize another person's computer.

Keep an explicitly requested one-off test on a colleague's computer within its stated result
and necessary verification. Stop there on completion, cancellation, or a need for an unapproved
environment change. Move later performance, migration, and regression tests to designated test
machines. A test failure does not authorize disabling that person's proxy/VPN, quitting apps,
changing routes, or installing a background task. Proceed with disruptive repair there only
when the user has explicitly requested that repair and its interruption. Existing authorization
for owner test-machine maintenance remains valid; do not ask again for its routine steps.

Apply this boundary even when invoked directly, through another Skill, after compaction, or
through a peer handoff. After access is stopped, use existing records rather than another SSH
probe to verify that it stopped.

## Disruptive network changes

Before a remote bulk copy, load [transfer path preflight](references/transfer-path-preflight.md).
It owns the executable checks for LAN availability, actual Tailscale underlay,
fresh evidence and bounded throughput sampling; an address or `direct` label is insufficient.

Before any authorized VPN disconnect, app termination, route cutover, or service restart,
read [network_change_recovery.md](references/network_change_recovery.md). Validate prerequisites
before interruption, arm bounded recovery before the first disruptive action, and verify both
the repaired path and the user's original network use. A successful stop command, a detached
process, or a restart placed at the end of a script is not recovery evidence.

## Conflict Layers

Proxy/VPN tools on macOS create conflicts at several independent layers. Layers 1-3 affect Tailscale connectivity; Layer 4 affects SSH git operations; Layer 5 affects VM/container runtimes. TUN-state failure modes beyond this table — SSH/git connection drops, resolver stall, DIRECT split-brain — are covered in Steps 2H–2J:

| Layer | What breaks | What still works | Root cause |
|-------|-------------|------------------|------------|
| 1. Route table | Everything (SSH, curl, browser) | `tailscale ping` | `tun-excluded-routes` adds `en0` route overriding Tailscale utun |
| 2. HTTP env vars | `curl`, Python requests, Node.js fetch | SSH, browser | `http_proxy` set without `NO_PROXY` for Tailscale |
| 3. System proxy (browser) | Browser only (HTTP 503) | SSH, `curl` (both with/without proxy) | Browser uses VPN system proxy; DIRECT rule routes via Wi-Fi, not Tailscale utun |
| 4. SSH ProxyCommand double tunnel | `git push/pull` (intermittent) | `ssh -T` (small data) | `connect -H` creates HTTP CONNECT tunnel redundant with Shadowrocket TUN; landing proxy drops large/long-lived transfers |
| 5. VM/Container proxy propagation | `docker pull`, `docker build` | Host `curl`, running containers | VM runtime (OrbStack/Docker Desktop) auto-injects or caches proxy config; removing proxy makes it worse (VM traffic via TUN → TLS timeout) |

## Diagnostic Workflow

### Step 1: Identify the Symptom

On macOS, start with [engine and path discovery](references/proxy_conflict_reference.md#identify-the-active-macos-engine-and-path)
for “one app still goes through the proxy”, “the VPN is connected but nothing opens”,
“the proxy died, why is DNS still broken?”, or private overlay failures. Match the
consumer to the active route, resolver and interception layer before selecting
Shadowrocket, selective native TUN or strict-route troubleshooting.

Name the actual consuming command or service and its required protocols before
choosing a repair. When an authorized directly reachable peer can reach the slow
target, and authenticated SSH plus a representative transfer through that peer
already work better, treat the gateway as an integration candidate. First inspect
the consumer's effective SSH/inventory arguments and test whether its normal entry
can use that path; a successful handwritten `ssh -J` does not prove integration.

If the gateway carries the required workload, connect it through the existing
managed transport and replay the original operation without per-request jump
arguments. Verify target identity, host-key trust, content integrity, elapsed time
and the declared failure/recovery behavior. Do this before further work on a
native relay that is not required by the user's result. Keep exact hosts, ports
and live route state in the owning infrastructure configuration.

Keep unmet protocols explicit: an SSH gateway does not establish UDP or arbitrary
application connectivity. Continue the relevant network repair when those are
required; do not replace that acceptance with SSH success. The executing agent
must judge protocol fit and user intent; no bundled checker establishes either.

Determine which scenario applies:

- **A task names a Tailscale Peer Relay, or a relay/throughput test is being used to claim WAN or LAN performance** → use [path-bound Peer Relay acceptance](references/tailscale_peer_relay_acceptance.md) before selecting a repair or interpreting the measurement.
- **An active Tailscale app stalls as the peer path appears to change, or the app address and reported transport use different IP families** → [diagnose the live peer path](references/tailscale_peer_relay_acceptance.md#diagnose-the-live-peer-path) before probing.
- **Public gateway returns 502 while its backend responds normally, or the dedicated SSH tunnel key is rejected as `correct key but not from a permitted host`** → read [SSH tunnel source restrictions](references/ssh_tunnel_source_restriction.md) before changing TUN/firewall rules or treating a running process as recovery.
- **Browser returns HTTP 503, but `curl` and SSH both work** → System proxy bypass conflict (Step 2C)
- **`local.<domain>` fails in browser/default `curl`, but direct/no-proxy request works** → Local vanity domain proxy interception (Step 2C-1)
- **Tailscale ping works, SSH works, but curl/HTTP times out** → HTTP proxy env var conflict (Step 2A)
- **Tailscale ping works, SSH/TCP times out** → Check route ownership (Step 2B); if the peer is online only via DERP and ordinary TCP 22 still times out, use Step 2B-1. A matching symptom alone does not prove a route conflict.
- **Tailscale IPv4 SSH times out, or an alternate peer address triggers host-key verification** → Read [same-peer IPv4/IPv6 SSH recovery](references/tailscale_address_family_ssh.md) before declaring the host offline or changing trust/network state.
- **Remote dev server auth redirects to `localhost` → browser can't follow** → SSH tunnel needed (Step 2D)
- **A `launchd` `KeepAlive` SSH local-forward agent exits 0 immediately and respawns in a tight throttle loop while manual SSH works** → `ControlMaster` handoff conflict (Step 2D-1)
- **Multiple `tailscale ssh` / `ssh` commands (even `echo ALIVE`) stall together for 4–5 min during Tailscale path flapping while `-o ControlMaster=no` succeeds immediately** → Shared `ControlMaster` head-of-line freeze & graceful `ssh -O stop` rotation ([references/controlmaster_path_flap_freeze.md](references/controlmaster_path_flap_freeze.md))
- **`make status` / scripts curl to localhost fail with proxy** → localhost proxy interception (Step 2E)
- **`git push/pull` fails with `FATAL: failed to begin relaying via HTTP`** → SSH double tunnel (Step 2F)
- **`docker build` `RUN apk/apt` fails with `Connection refused` instantly** → OrbStack transparent proxy + TUN conflict (Step 2G-1, fix: `--network host`)
- **`docker pull` fails with `TLS handshake timeout`** → VM proxy misconfiguration (Step 2G-2, fix: `docker.json` with `host.internal`)
- **Container healthcheck `(unhealthy)` but app runs fine** → Lowercase proxy env var leak (Step 2G-4, fix: clear `http_proxy`+`HTTP_PROXY`)
- **`docker build` can't fetch base images** → VM/container proxy propagation (Step 2G)
- **`docker pull` works but `docker build` still dies fetching base-image tokens (TLS/i-o timeout) on a WSL2 + Docker Desktop host, or every runbook proxy port on a Windows+v2rayN host silently died after a v2rayN upgrade** → buildkit direct-dials past the DD proxy override / v2rayN ≥7.17 LAN-port split (references/windows_host_tun_wsl_cascade.md §2026-08-23)
- **Every Windows proxy port times out at TLS ClientHello while direct WSL IPv4 and Tailscale SSH still work, OR container `HTTPS_PROXY` works while container `--noproxy "*"` / Node direct HTTPS hangs on Docker Desktop** → Windows IPv4 `Duplicate`/APIPA fallback (Event 4199) or stale/multi-IP `host.docker.internal` in Windows `hosts` under `VpnKitTransparentProxy` ([Windows IPv4 Duplicate/APIPA & hosts drift](references/windows_host_tun_wsl_cascade.md#windows-ipv4-duplicateapipa-fallback-and-docker-desktop-transparent-proxy-hosts-drift))
- **Containers reach public IPs (`1.1.1.1`) while host `curl` reaches LAN/WSL targets (`192.168.0.x`, `172.28.x`), yet containers time out on those LAN/WSL targets and get `Connection refused` from the gateway IP (e.g. `192.168.0.1:80`)** → Docker bridge IPAM subnet collision hijacking LAN/WSL routes inside the Docker VM (Step 2G-5)
- **A container or CI builder behind a shared egress proxy reaches overseas endpoints (e.g. GitHub, container registries), yet large uploads or API requests to domestic cloud object storage or domestic cloud APIs stall or time out** → Domestic cloud endpoints missing from container `NO_PROXY`/`no_proxy` (both cases) and traversing the overseas proxy (Step 2G-6)
- **`git clone` fails with `Connection closed by 198.18.x.x`** → two different mechanisms produce this; Step 2H separates them
- **`gh api` / GitHub Actions reads fail with EOF or reset, or a proxy-generated 403 while ordinary HTTPS works** → first consult `~/.claude/references/site-access-matrix.md`; `gh` does not inherit the system proxy, so use its recorded explicit proxy and bounded retry. Treat remote Actions `pending/queued` as remote queue state, not proof of a local tunnel failure. A GitHub-origin `403`/`429` is separate: inspect rate-limit headers, error text, authentication and permissions before retrying or changing network path.
- **Every domestic/DIRECT-rule site fails at once (TLS `unexpected EOF` mid-handshake, proxy-port CONNECT returns 503, Node CLIs report `UNKNOWN_CERTIFICATE_VERIFICATION_ERROR`) while proxied overseas sites keep working** → TUN DIRECT split-brain (Step 2J)
- **Domestic DIRECT sites and host-proxied overseas sites both work, while overseas domains routed DIRECT by the host TUN fail with router DNS timeout plus `<1 ms` TCP connect and immediate TLS `SSL_ERROR_SYSCALL`/RST even under `--interface <phys-if>`** → upstream LAN router transparent proxy dead node colliding with host TUN DIRECT split (Step 2J look-alike)
- **One hostname fails after a DNS/delegation move while other sites work** → read [single-host DNS migration](references/single-host-dns-migration.md) before diagnosing a broken forwarding plane or restarting a shared tunnel.
- **Everything on macOS fails at once — domestic AND overseas, and even Step 2J's real-IP probe fails** → do not declare an outage yet; run the physical-interface discriminator in "TUN full-stall vs genuine outage" (above Step 2A)
- **Shadowrocket 一打开就高速开关；`neagent`/PlugInKit 反复报 `Failed to start extension` / `could not acquire startup assertion`；或 VPN Connected、TUN 请求成功但原消费地址（如 `127.0.0.1:<port>`）没有精确 listener / 实际请求仍失败** → 先按 [Network Extension state and stale-listener recovery](references/network_change_recovery.md#network-extension-state-and-stale-listener-recovery) 对齐实际 actor、动态 per-PID launchd owner、扩展生命周期、FD 证据与精确 listener；不要先重启所有 watchdog 或相邻 daemon，也不要用替代地址或 TUN 成功替代原消费路径验收
- **SSH connects but `operation not permitted`** → Tailscale SSH config issue (Step 4)
- **SSH connects but `be-child ssh` exits code 1** → WSL snap sandbox issue (Step 5)
- **TCP port 22 reachable (`nc -z` succeeds) but SSH fails with `kex_exchange_identification: Connection closed`** → Tailscale SSH proxy intercept on WSL (Step 5A)
- **Same `kex_exchange_identification` / `Connection closed by UNKNOWN port 65535`, but there is no Tailscale — you are behind a TUN and the host is a public cloud VM whose HTTPS still works** → could be your TUN *or* the destination's firewall allowlist; they are indistinguishable from the client. Step 2K settles it out-of-band
- **Every node of one proxy provider stalls identically (TCP connects, TLS `appconnect=0.000`), and restarting the local proxy app + packet-tunnel extension changes nothing** → provider-level event, not your tunnel; confirm with the provider's control plane and switch to a *different* provider's node (Step 2L)
- **Every tested node of one proxy provider fails fast with TLS `unrecognized name`, while subscription refresh still works** → check the provider's account dashboard for traffic limits, billing or suspension first; the symptom does not establish the cause. Read [provider account checks](references/provider_account_suspension.md) before rebuilding tunnels or restarting proxy processes.
- **A proxy subscription URL returns HTTP 200 with a short non-base64 plain-text error (e.g. `Invalid parameters`, `Suspended`, `Data limit exceeded`), causing Base64 decode errors (`Invalid base64-encoded string`)** → often a temporary billing or monthly data-cap suspension rather than a permanently dead URL. Read [provider account checks](references/provider_account_suspension.md) to inspect the raw response, verify reset timing, and retain the subscription as an auto-refresh secondary provider instead of deleting it.
- **`tailscale ssh` returns "not available on App Store builds"** → Wrong Tailscale distribution on macOS (Step 5B)
- **Any tool using system DNS (`ssh`, `curl`, `git`) hangs ~60s before resolving, but `nslookup` returns instantly** → Stalled resolver in `getaddrinfo` chain (Step 2I)
- **Windows+WSL host: everything offline at once (domestic AND overseas), WSL dead too, "even Tailscale won't come online" — and/or the user tried several recovery actions (switched NICs, toggled TUN) and can't tell which one fixed it** → Windows host TUN cascade + event-log forensics (Step 5C)
- **Unrooted Android: official Tailscale and a proxy app (e.g. `v2rayNG`) evict each other, or Tailscale peers become unreachable under a per-app VPN allowlist** → Android allows only one active `VpnService` per user profile; read [Android Tailscale + proxy coexistence](references/android_tailscale_proxy_coexistence.md) to consolidate onto a single `tsnet`-capable client, disable `VpnService` `HttpProxy`, fix allowlist UID traps, and run the 4-leg ADB verification.
- **Tailscale, DNS, route ownership, and proxy reachability all pass, but large transfers remain slow and switching the active proxy node changes throughput** → proxy node / exit / chain capacity workflow in [references/proxy_node_chain_throughput.md](references/proxy_node_chain_throughput.md)
- **You want one app's bulk traffic (BaiduNetdisk downloads, Feishu/Lark uploads) off the metered proxy — or out of the status-bar counter entirely** → not a conflict; a splitting task. Use the existing local traffic-splitting workflow if one is installed and verified; this skill does not bundle a splitter, target list, replay helper or subscription-wipe guard. For mechanism diagnosis, read [references/proxy_conflict_reference.md](references/proxy_conflict_reference.md) § "Per-app traffic splitting on macOS" — which mechanism (DIRECT rule / `tun-excluded-routes` / `always-real-ip`) can work for the app depends on whether it connects to literal IPs or the system resolver, and the DNS-layer keys are inert on the macOS Catalyst build.

### GitHub API and Actions under TUN

Start the [GitHub consumer-route runbook](references/github-consumer-route.md) when `gh` or Git reports a transport error during publication or verification. Its read-only probe identifies the affected consumer and checks the exact repository or ref before any write retry.

- The site-access matrix is the authority for `api.github.com`; do not infer the route from a fake IP or from one successful browser request. When it specifies an explicit proxy, set it on the `gh` process itself and keep retries bounded.
- A local EOF does not establish that a GitHub Actions run stopped. Query the exact run through the working API path, or from a clean observer, and separate `queued`, `in_progress`, `completed/failure` from transport failure.
- A GitHub-origin `403` or `429` is not a transport symptom. Read `x-ratelimit-*`, `retry-after`, the error message and the authenticated identity first; back off or correct auth/permissions instead of reflexively switching tunnel route.
- An unauthenticated request to a private repository API can return `404`; that is an identity/coverage result, not evidence that the run or repository object is absent.

For a self-hosted Actions checkout stall, bind the exact run, failed step and
assigned runner. Check management SSH, the job container's default proxy, and
the authenticated repository fetch independently. A short API request or public
ref read checks only that traffic. Use the runner owner's idle and queue checks
before changing the guest, then retest the original failed step.

**Key distinctions**:
- SSH does NOT use `http_proxy`/`NO_PROXY` env vars. If SSH works but HTTP doesn't → Layer 2.
- `curl` uses `http_proxy` env var, NOT the system proxy. Browser uses system proxy (set by VPN). If `curl` works but browser doesn't → Layer 3.
- If `tailscale ping` works but regular `ping` doesn't → Layer 1 (route table corrupted).
- If `ssh -T git@github.com` works but `git push` fails intermittently → Layer 4 (double tunnel).
- If host `curl https://...` works but `docker pull` times out → Layer 5 (VM proxy propagation).
- If `docker pull` works but `docker build` `RUN apk add` fails instantly with `Connection refused` → OrbStack transparent proxy broken by TUN (Step 2G-1).
- If container healthcheck shows `(unhealthy)` but app works → lowercase `http_proxy` leaked into container (Step 2G-4).
- If containers reach public IPs while host reaches LAN/WSL targets, yet containers get `Connection refused` on the LAN gateway IP (e.g. `192.168.0.1:80`) and time out on other LAN/WSL hosts → a Docker bridge subnet overlaps the LAN or WSL2 vSwitch (Step 2G-5); restarting Docker Desktop preserves the colliding bridge and does not fix it.
- If a container or CI builder behind a shared egress proxy recovers overseas endpoints while large uploads or API calls to domestic cloud storage/APIs stall or time out → domestic cloud domains are missing from the container's `NO_PROXY`/`no_proxy` (both cases) and are detouring through the overseas proxy (Step 2G-6).
- If DNS resolves to `198.18.x.x` virtual IPs → a TUN is active, which is **not** by itself a diagnosis: under TUN every hostname resolves this way, on success as well as failure. Go to Step 2H to find out which mechanism you have.
- If fake-IP connections fail but a fresh-IP `curl --resolve` succeeds, hostname-dependent resolution/forwarding is a suspect, not a proven cause. Use Step 2J for the multi-domain DIRECT failure pattern; for one recently moved domain, use [single-host DNS migration](references/single-host-dns-migration.md).
- If `nc -z` succeeds on port 22 but SSH gets no banner (`kex_exchange_identification`) → Tailscale SSH proxy intercept (Step 5A). Confirm with `tcpdump -i any port 22` on the remote — 0 packets means Tailscale intercepts above the kernel.
- If `nc -z` also succeeds on a port the destination does **not** serve (probe 65001) → under a TUN the local stack answers for the destination, so **no `nc -z` result on that host means anything**. Never read a port probe you have not calibrated this way. This supersedes the plain `nc -z` reading in the bullet above whenever a TUN — not just Tailscale — is in the path (Step 2K).
- If the destination's own `journalctl -u ssh` shows **zero** entries for your attempts → something before `sshd` is eating them, but **not necessarily the network**: a host-local packet filter drops them just as silently. `tcpdump` on the host separates "never arrived" from "arrived and was dropped locally"; only the first implicates your TUN. Reach the machine through the cloud provider's guest-agent channel to ask, since that path does not use the port you cannot reach. Check the journal, not `auth.log`: on Ubuntu 24.04 `sshd` writes nothing to `auth.log`, so an empty file there is not evidence (Step 2K).
- A cloud host enforces an inbound port **twice** — provider security group *and* host firewall (`ufw`/`firewalld`/`nftables`). Adding your IP to one leaves the other blocking, with no signal that you only did half the job (Step 2K).
- If `tailscale ssh` fails with "not available on App Store builds" → install Standalone Tailscale (Step 5B).
- If `nslookup <host>` is fast (<0.1s) but `dscacheutil -q host -a name <host>` takes 60s+ → a supplemental resolver in `scutil --dns` is dead (Step 2I).
- If `ping <resolver-ip>` succeeds but `dig @<resolver-ip>` times out → daemon dead, `utun` interface zombied. ICMP is answered by the interface; the actual port-53 service is gone (Step 2I).
- If `ssh -vvv` hangs immediately after `debug2: resolving "<host>" port <port>` and never reaches `debug1: connect to address` → DNS resolution stage, not network connect stage. This is Step 2I, not Step 2B/2H.

### Diagnosis Discipline (Read Before Committing to a Hypothesis)

When symptoms point at a component (proxy, VPN, route table, DNS), **don't commit to a hypothesis from circumstantial evidence — verify with that component's own health endpoint first.** Each component has a one-line health check faster and more reliable than ruling out neighbors:

For live Tailscale path attribution, use the [passive evidence order](references/tailscale_peer_relay_acceptance.md#diagnose-the-live-peer-path) before the daemon health probe below.

| Suspected component | Authoritative health check (run this first) |
|---------------------|---------------------------------------------|
| HTTP proxy (Shadowrocket / Clash / Surge) | `lsof -nP -iTCP:<port> -sTCP:LISTEN` proves the exact address is listening, then `curl -x http://127.0.0.1:<port> -m 10 https://api.github.com` returns 200 through that loopback listener; Connected or a LAN-only listener is not a substitute |
| Tailscale daemon | `tailscale status` returns a running backend and peer list (not `Tailscale is stopped`), then a real `tailscale ping` succeeds; `scutil --nc` Connected alone certifies only the network-configuration state |
| A specific DNS resolver | `dig @<nameserver-ip> +tries=1 +timeout=3 example.com` <100ms |
| Routing for an IP | `route -n get <ip>` shows expected interface |
| Per-resolver bisection (when DNS is suspect) | The `for ns in ...; do dig @$ns ...` loop in Step 2I |
| All nodes of one proxy provider dead but subscription refresh works | Provider account dashboard (suspended / traffic limit / billing) — before ANY local repair action |
| Subscription URL returns HTTP 200 plain text / Base64 decode error | Inspect raw HTTP status + first bytes (without printing credential tokens) and check provider billing/quota reset schedule before deleting the subscription ([provider account checks](references/provider_account_suspension.md)) |
| An agent CLI complaining "can't connect / keeps reconnecting" (Codex etc.) | Group the affected client's own runtime logs by failure stage, process and time. For Codex use the logs in its actual `CODEX_HOME` and [classify the local App Server boundary](https://github.com/daymade/claude-code-skills/blob/main/daymade-codex/local-codex/references/shared-daemon-maintenance.md#classify-reconnect-failures-at-the-local-boundary). Several simultaneous errors can share one failed daemon. Continue with the network checks below when upstream transport evidence warrants them. |

For a Codex app-server that emits neither a handshake nor a useful log, read
[startup before the local protocol](references/codex-startup-before-handshake.md)
before repeating the transport probe or changing authentication.

**Why this matters**: A symptom that matches the description of Step 2X does not, by itself, prove component X is the problem. Multiple layers can produce overlapping symptoms (a 60-second hang during `git push` could be proxy node death, fakeip route corruption, or DNS resolver stall — all plausible from the user-visible symptom alone). Reaching for the most specific verification first avoids committing to a wrong layer and chasing it down a dead end.

If the failing operation involves DNS at all, **run the per-nameserver bisection from Step 2I before suspecting proxy or routing**. It rules in/out the largest single class of macOS-on-China-network failures in under 15 seconds.

### TUN Measurement Contamination (what your probes lie about while a TUN proxy is up)

When a proxy tool runs in **TUN / global mode** (Shadowrocket, Clash, Surge), it intercepts traffic at the routing layer and fabricates parts of the network stack locally. Several everyday diagnostic commands then return **fabricated or misrouted numbers** — trusting them sends the whole investigation the wrong way. Know what each probe actually measures under TUN:

| Probe | What it looks like | What it actually is under TUN | Trust? |
|-------|-------------------|-------------------------------|--------|
| `nc -z <node-ip> <port>` / raw TCP connect showing `0.00s` | "node reachable, instant" | TUN completes the TCP handshake **locally** before tunneling. `0.00s` to an overseas host is physically impossible (light alone is tens of ms each way) — you connected to the TUN, not the node. | ❌ |
| `ping <host>` with near-zero loss / sub-ms RTT | "link healthy" | TUN can answer ICMP locally; loss and RTT are fabricated and uncorrelated with TCP. (Separately: ICMP ≠ TCP even with no TUN.) | ❌ |
| `curl … -w '%{remote_ip}'` | "connected to peer X" | Always the local TUN endpoint (`127.0.0.1` / loopback), never the real remote peer. | ❌ |
| IP-geo lookup via a **foreign** service (an `ip-api`-style endpoint) | "my egress / home IP is …" | A foreign-domain request gets routed **through the proxy**, so it reports the **exit IP**, not your real local/home IP. | ❌ for "what is my real local IP" |
| IPv4-vs-IPv6 path choice, HTTP/3 / QUIC speedup | varies | TUN typically does not forward UDP/443, so QUIC never leaves. The comparison is meaningless. | ❌ |
| A DIRECT-rule / domestic domain succeeding through your proxy config, cited as evidence the tunnel/exit node is alive | "the proxy has at least one working path, so the tunnel is probably fine" | DIRECT describes the outbound policy. The app may still have entered the TUN before the engine forwarded it locally. Use the app socket, destination route and engine inbound record to prove that distinction. A DIRECT success exercises no proxied exit. | ❌ for "is the tunnel/exit node healthy" |
| `networkQuality` with no `-I` flag | "my real down/uplink capacity" | The default run rides whatever owns the default route — under TUN that is the **tunnel**, not the wire (verified 2026-10-23: the identical run moved 64.7 → 472.6 Mbps after a node switch). Good for "is my tunnel slow", wrong as a wire baseline. Whether it exercises the node at all depends on the tool's rules for the test endpoints; a number that moves when the node changes is proof it rode the tunnel. | ✅ for tunneled capacity / ❌ for physical baseline |
| `curl ifconfig.me` / ipify exit IP used to name *which node* is active | "exit IP 1.2.3.4 means we're on node X" | The exit IP belongs to the *exit*, not the entry node: residential-IP products exit from ISP addresses that share nothing with the node address (measured 2026-10-23: a Comcast residential exit belonged to a "static residential" product, not to the datacenter node it entered through; full address withheld). Naming the active node from an exit IP misattributes success and failure to the wrong subscription. | ❌ for node attribution |

**What you *can* trust under TUN:**
- **`time_appconnect` / `time_starttransfer`** from `curl` (application-layer handshake / TTFB) — these complete only after the tunneled connection actually establishes, so they reflect the real end-to-end path.
- **A capacity number from `networkQuality -s -I <physical-if>`** (`-I` = "Bind test to interface", per its own help) as the wire baseline — it bypasses the tunnel the same way curl's `--interface` does. Trust the capacity figures; do not compare the latency/responsiveness sub-metrics across binding modes — an interface-bound run has reported higher idle latency than the tunneled run on a healthy host.
- **An in-region / domestic IP-geo source** for "what is my real local ISP" — an in-region domain hits the proxy's DIRECT rule and exits your real last mile (the foreign source gets tunneled and lies; see table). The same DIRECT-hit property is **not** evidence for the tunnel's own health — see the table row above; check `proxyBypassHosts`/DIRECT rule lists before crediting any single host's success to the tunnel.
- **The proxy/TUN config decoded from disk + the tool's own GUI** — the authoritative source of which node/route is actually active. Cross-check a file parse against the GUI; do not infer the active node from a network probe.

**Counter-move**: before citing any latency / reachability number while a TUN is up, ask *"would this number be physically possible if the packet really traversed to the destination?"* A `0.00s` connect or a `0.2ms` ping to another continent is the tell that you measured the TUN, not the network. Switch to `time_appconnect`, or temporarily disable the TUN to get a clean baseline (raw probes become meaningful again once it is off).

### TUN full-stall vs genuine outage (when EVERYTHING fails, prove the wire is dead before standing down)

The contamination table has a systemic limit: every probe that goes *through* the TUN shares one fate. That includes "real-IP" probes (`dig @<resolver>` + `curl --resolve`) — the TUN intercepts UDP/53 too. When the TUN's forwarder stalls completely, domain probes, real-IP probes and proxied probes all fail together, and the picture is **indistinguishable from a genuine physical outage**. A watchdog or investigator that reads "all probes dead" as "the network is down" will stand down through a recoverable TUN stall — or worse, blame the router (observed 2026-09-10: a proxy health daemon recorded 13 "genuine network outage, standing down" windows in one day; the layer was never proven either way until a physical-path probe was added).

The discriminator is a probe that **bypasses the TUN entirely** — bind the physical interface (curl `--interface` = `IP_BOUND_IF`, scoped routes take the packet straight out the physical NIC):

```bash
# 1) Find the physical interface that actually carries the LAN. Do NOT use
#    `route -n get default` here — under TUN it answers with the utun itself,
#    and do NOT hardcode en0..en3 (USB-C / dock Ethernet often binds at en4..en15+).
ifconfig -l | tr ' ' '\n' | grep -E '^en[0-9]+$' | while read -r i; do
  addr=$(ipconfig getifaddr "$i" 2>/dev/null) && echo "$i $addr"
done
ping -c 1 -t 2 <gateway-ip>   # sanity: is the LAN itself alive at all

# 2) Probe bare-IP targets through that interface — two independent ones.
#    Both verified answering on a healthy link 2026-09-10 (AliDNS 443 → 404,
#    DNSPod 80 → 404). Targets rot: 114.114.114.114 and 180.76.76.76 returned
#    000 on a healthy wire that same day — re-verify a target before trusting it.
for u in "https://223.5.5.5/" "http://119.29.29.29/"; do
  curl -s --noproxy '*' --interface <phys-if> -k --connect-timeout 3 --max-time 6 \
    -o /dev/null -w "$u: %{http_code}\n" "$u"
done
```

- Any non-`000` answer (even 404) → the physical path (NIC → AP → gateway → ISP) is alive and the TUN is the suspect: reconnect the tunnel **under the [recovery contract](references/network_change_recovery.md)** (the disconnect/connect mechanism lives in Step 2J) — do not stand down, do not reboot the router.
- `000` from **both** targets → a genuine outage is earned. A single target's 000 proves only that target: enterprise/campus egress whitelists and resolver-side changes each produce a lone 000 on a healthy wire.

Calibrate before trusting: on a healthy link each answer arrives in ~0.1s; a deliberately wrong interface must fail — `--interface en9` returns `000` with a nonzero exit (45 when the interface doesn't exist, 7/28 when it exists but is down or unrouted — the `000`, not the exit number, is the signal).

### Fast Path: Run Automated Checks

For common macOS conflicts (env proxy, system proxy exceptions, direct/proxy path split, local TLS trust), run:

```bash
python3 scripts/quick_diagnose.py --host local.example.com --url https://local.example.com/health
```

Optional route ownership check for a Tailscale destination:

```bash
python3 scripts/quick_diagnose.py --host <target-host> --url http://<target-host>:<port>/health --tailscale-ip <100.x.x.x>
```

Interpretation:
- `direct=PASS` + `ambient=FAIL` + `forced_proxy=FAIL` supports investigating the shell proxy path. `direct=PASS` + `system_proxy=FAIL` is a warning until the affected browser or system client fails too; only then consider a host-specific bypass.
- `forced_proxy` uses the target URL's proxy environment (`https_proxy` for HTTPS, `http_proxy` for HTTP, then `all_proxy`); a failed forced probe alone is not a reason to change a working ambient path.
- `direct=FAIL` does not support a bypass recommendation. A non-`000` HTTP response (including 403) proves a response arrived, not that the application accepted the request.
- `strict_tls=FAIL` + `direct=PASS` = path is reachable; trust issue only (install/trust local CA).
- `host in scutil exceptions: no` is context, not a fault by itself. The script's `direct` probe bypasses curl proxies but may still traverse a system TUN; it does not prove an independent physical path.

### Step 2A: Fix HTTP Proxy Environment Variables

Check if proxy env vars are intercepting Tailscale HTTP traffic:

```bash
env | grep -i proxy
```

**Broken output** — proxy is set but `NO_PROXY` doesn't exclude Tailscale:
```
http_proxy=http://127.0.0.1:1082
https_proxy=http://127.0.0.1:1082
NO_PROXY=localhost,127.0.0.1          ← Missing Tailscale!
```

**Fix** — add Tailscale MagicDNS domain + CIDR to `NO_PROXY`:

```bash
export NO_PROXY=localhost,127.0.0.1,.ts.net,100.64.0.0/10,192.168.*,10.*,172.16.*
```

| Entry | Covers | Why |
|-------|--------|-----|
| `.ts.net` | MagicDNS domains (`host.tailnet.ts.net`) | Matched before DNS resolution |
| `100.64.0.0/10` | Tailscale IPs (`100.64.*` – `100.127.*`) | Precise CIDR, no public IP false positives |
| `192.168.*,10.*,172.16.*` | RFC 1918 private networks | LAN should never be proxied |

**Two layers complement each other**: `.ts.net` handles domain-based access, `100.64.0.0/10` handles direct IP access.

**NO_PROXY syntax pitfalls** — see [references/proxy_conflict_reference.md](references/proxy_conflict_reference.md) for the compatibility matrix.

**Go `net/http` CIDR caveat**: Go's standard `net/http` does NOT support CIDR notation in `NO_PROXY`. Setting `NO_PROXY=100.64.0.0/10` works for curl and Python, but Go programs (including Tailscale-adjacent tooling) will still send traffic through the proxy. The fix is to use MagicDNS hostnames (e.g., `my-wsl-box`) instead of raw IPs, or add explicit hostnames to `NO_PROXY`:

```bash
# WRONG for Go programs — CIDR is silently ignored
NO_PROXY=100.64.0.0/10 go-program http://100.101.102.103:8002/health  # → goes through proxy

# CORRECT — use hostname (matched as suffix) or explicit IP
export NO_PROXY=localhost,127.0.0.1,.ts.net,my-wsl-box,100.101.102.103,192.168.*,10.*,172.16.*
```

This is especially relevant when accessing Tailscale services from Go-based tools (e.g., custom CLIs, Go test suites hitting remote APIs).

Verify the fix:

```bash
# Both must return HTTP 200:
NO_PROXY="...(new value)..." curl -s --connect-timeout 5 http://<host>.ts.net:<port>/health -w "HTTP %{http_code}\n"
NO_PROXY="...(new value)..." curl -s --connect-timeout 5 http://<tailscale-ip>:<port>/health -w "HTTP %{http_code}\n"
```

Then persist in shell config (`~/.zshrc` or `~/.bashrc`).

### Step 2B: Detect Route Conflicts

Check if a proxy tool hijacked the Tailscale CGNAT range:

```bash
route -n get <tailscale-ip>
```

**Healthy output** — traffic goes through Tailscale interface:
```
destination: 100.64.0.0
interface: utun7    # Tailscale interface (utunN varies)
```

**Broken output** — proxy hijacked the route:
```
destination: 100.64.0.0
gateway: 192.168.x.1    # Default gateway
interface: en0           # Physical interface, NOT Tailscale
```

**Important**: Not all `utun` interfaces are Tailscale's. Verify which utun belongs to Tailscale before concluding the route is correct:

```bash
# Find Tailscale's utun interface (has a 100.x.x.x IP)
ifconfig | grep -A2 'inet 100\.'
```

Quick indicators by MTU:
- **MTU 1280** → typically Tailscale
- **MTU 4064** → typically Shadowrocket TUN

If `route -n get` shows traffic going to a utun with MTU 4064, it is hitting Shadowrocket's TUN, not Tailscale — this is still a route conflict even though the interface name starts with `utun`.

Confirm with full route table:

```bash
netstat -rn | grep 100.64
```

Two competing routes indicate a conflict:
```
100.64/10  192.168.x.1   UGSc  en0       ← Proxy added this (wins)
100.64/10  link#N        UCSI  utun7     ← Tailscale route (loses)
```

**Root cause**: On macOS, `UGSc` (Static Gateway) takes priority over `UCSI` (Cloned Static Interface) for the same prefix length.

### Step 2B-1: Tailscale online/DERP but ordinary SSH TCP times out

`tailscale status` and `tailscale ping` prove control-plane or peer reachability, not that
ordinary TCP 22 is usable. If ping reports `via DERP(...)` with no direct path and SSH times
out, do not call the host offline. First preserve the observed route and verify that the
target is an authorized machine.

When tailscaled's userspace path works, use the standalone Tailscale binary as the SSH
`ProxyCommand`:

```sshconfig
Host <approved-tailnet-host>
  HostName <tailnet-ip>
  HostKeyAlias <existing-trusted-host-key-alias>
  StrictHostKeyChecking=yes
  ProxyCommand /Applications/Tailscale.app/Contents/MacOS/Tailscale nc <tailnet-ip> 22
```

Use the absolute executable path in Ansible, launchd and other non-interactive callers;
interactive shell aliases are not loaded there. Keep strict host-key verification and use a
small bounded retry count for transient banner timeouts. Retries absorb a bad connection
window; they do not prove host health. Verify the original authenticated command (for
example, `hostname; id -un`) and then the original workload. `tailscale nc` carries a TCP
stream only; it does not establish UDP or arbitrary application connectivity.

If the management path still fails — including roaming behind a high-latency TUN/DERP
(`tailscale netcheck` nearest DERP >800ms) where `tailscale ping` to some peers still
works yet IPv4 SSH, IPv6 SSH, and `Tailscale nc` all time out at TCP/banner exchange —
try an existing authorized public-IP jump host that is also a member of the same tailnet,
using a per-command SSH route with strict host-key checks on both hops:

```bash
ssh -J <jump-user>@<public-jump-host> \
  -o BatchMode=yes -o StrictHostKeyChecking=yes \
  -o ControlMaster=no -o ControlPath=none -o ConnectTimeout=25 \
  <target-user>@<target-tailnet-ip> 'hostname; id -un; uname -a'
```

This bypasses the local client's degraded Tailscale egress and uses the jump host's own
DERP leg. Keep `-o ControlMaster=no` on the tailnet leg (avoiding head-of-line mux stalls
during DERP flapping) while reusing any existing `ControlMaster` configured for the
public jump host, and avoid launching concurrent parallel `ssh -J` connections over the
same DERP leg (which can trigger transient banner-exchange timeouts). Confirm the
original target's identity and read-only command. Verify the guest's proxy
separately if the workload also failed.

### Step 2C: Fix System Proxy Bypass (Browser 503)

**Symptom**: Browser shows HTTP 503 for `http://<tailscale-ip>:<port>`, but both `curl --noproxy '*'` and `curl` (with proxy env var) return 200. SSH also works.

**Root cause**: The browser uses the system proxy configured by the VPN profile (Shadowrocket/Clash/Surge). The proxy matches `IP-CIDR,100.64.0.0/10,DIRECT` and tries to connect directly — but "directly" means via the Wi-Fi interface (en0), NOT through Tailscale's utun interface. The proxy process itself doesn't have a route to Tailscale IPs, so the connection fails with 503.

**Diagnosis**:

```bash
# curl with proxy env var works (curl connects to proxy port, but traffic flows differently)
curl -s -o /dev/null -w "%{http_code}" http://<tailscale-ip>:<port>/
# → 200

# Browser gets 503 because it goes through the VPN system proxy, not http_proxy env var
```

**Fix** — add Tailscale CGNAT range to `skip-proxy` in the proxy tool config:

For Shadowrocket, in `[General]`:
```
skip-proxy = 192.168.0.0/16, 10.0.0.0/8, 172.16.0.0/12, 100.64.0.0/10, localhost, *.local, captive.apple.com
```

`skip-proxy` tells the system "bypass the proxy entirely for these addresses." The browser then connects directly through the OS network stack, where Tailscale's routing table correctly handles the traffic.

**Why `skip-proxy` works but `tun-excluded-routes` doesn't**:
- `skip-proxy`: Bypasses the HTTP proxy layer only. Traffic still flows through the TUN interface and Tailscale utun handles it. Safe.
- `tun-excluded-routes`: Removes the CIDR from the TUN routing entirely. This creates a competing `en0` route that overrides Tailscale. Breaks everything.

#### Step 2C-0: Private IPv6 ULA Overlay Domains (e.g., LazyCat `*.heiyu.space`) and macOS Python `getproxies()`

Private overlay clients such as LazyCat MicroServer (`*.heiyu.space`, `*.lzcapp`, `*.lzcx`, routing through a local IPv6 ULA tunnel like `fc00::/7`) exhibit a clean three-stage proxy signature:

1. **Missing both `DIRECT` rule and `skip-proxy`**: `curl --noproxy '*'` succeeds in tens of milliseconds via the local `fc00::/7` tunnel, while requests sent to the local HTTP proxy (`127.0.0.1:<port>`) get forwarded to a remote exit node that cannot reach the local ULA tunnel and fail with `SSL_ERROR_SYSCALL` or TLS handshake timeout.
2. **`DIRECT` rule present, `skip-proxy` missing**: requests forced through `127.0.0.1:<port>` fail immediately (<50 ms) with HTTP `503` — the same mechanism as Tailscale `100.64.0.0/10` above, because the proxy process cannot route into the client's private tunnel.
3. **Both `DIRECT` and `skip-proxy` (`heiyu.space`, `*.heiyu.space`) present**: macOS `scutil --proxy` lists the domain in `ExceptionsList`, `python3 -c "import urllib.request; print(urllib.request.proxy_bypass('file.<box>.heiyu.space'))"` returns `True`, and default clients connect directly through the OS routing stack.

**macOS Python `urllib.request.getproxies()` caveat**: See [proxy conflict reference](references/proxy_conflict_reference.md) for how Python `urllib` falls back to macOS SystemConfiguration even when shell proxy variables are unset. CLI tools that mix public and private targets should honor `proxy_bypass` / `NO_PROXY` and unconditionally bypass loopback, RFC 1918, Tailscale (`*.ts.net`, `100.64.0.0/10`), private IPv6 ULA (`fc00::/7`, `*.heiyu.space`, `*.lzcapp`, `*.lzcx`), fake-IP (`198.18.0.0/15`), and IPv4-mapped IPv6 equivalents of those private ranges (e.g., `::ffff:100.64.0.0/106`, `::ffff:127.0.0.1`).

#### Step 2C-1: Fix Local Vanity Domain Interception (`local.<domain>`)

**Symptom**: `https://local.<domain>` fails in browser or default `curl`, but succeeds with direct/no-proxy command:

```bash
env -u http_proxy -u https_proxy curl -k -I https://local.<domain>/health
# -> 200
curl -I https://local.<domain>/health
# -> proxy CONNECT then TLS reset/failure
```

**Root cause**: The domain is routed through system/shell proxy instead of local direct path.

**Fix**:
1. Add domain to proxy app bypass list (`skip-proxy` for Shadowrocket).
2. Add domain to shell bypass list (`NO_PROXY`/`no_proxy`).
3. If local TLS uses internal CA, trust the local root certificate.

```bash
# ~/.zshrc
export NO_PROXY=localhost,127.0.0.1,.ts.net,100.64.0.0/10,192.168.*,10.*,172.16.*,local.<domain>,www.local.<domain>
export no_proxy="$NO_PROXY"
```

**Verification**:

```bash
python3 scripts/quick_diagnose.py --host local.<domain> --url https://local.<domain>/health
```

Expected:
- `host in NO_PROXY: yes`
- `host in scutil exceptions: yes`
- `ambient=PASS` and `direct=PASS`

### Step 2D: Fix Auth Redirect for Remote Dev (SSH Tunnel)

**Symptom**: Dev server runs on a remote machine (e.g., Mac Mini via Tailscale). You access `http://<tailscale-ip>:3010` in the browser. Login/signup works, but after auth, the app redirects to `http://localhost:3010/` which fails — `localhost` on your machine isn't running the dev server.

**Root cause**: The app's `APP_URL` (or equivalent) is set to `http://localhost:3010`. Auth libraries (Better-Auth, NextAuth, etc.) use this URL for callback redirects. Changing `APP_URL` to the Tailscale IP introduces Shadowrocket proxy conflicts and breaks local development on the remote machine.

**Fix** — SSH local port forwarding. This avoids all three conflict layers entirely:

```bash
# Forward local port 3010 to remote machine's localhost:3010
ssh -NL 3010:localhost:3010 <tailscale-ip>

# Or with autossh for auto-reconnect (recommended for long sessions)
autossh -M 0 -f -N -L 3010:localhost:3010 \
    -o "ServerAliveInterval=30" \
    -o "ServerAliveCountMax=3" \
    -o "ExitOnForwardFailure=yes" \
    <tailscale-ip>
```

Now access `http://localhost:3010` in the browser. Auth redirects to `localhost:3010` → tunnel → remote dev server → works correctly.

**Why this is the best approach**:
- No `.env` changes needed — `APP_URL=http://localhost:3010` works everywhere
- No Shadowrocket conflicts — `localhost` is always in `skip-proxy`
- No code changes — same behavior as local development
- Industry standard — VS Code Remote SSH, GitHub Codespaces use the same pattern

**Install autossh**: `brew install autossh` (macOS) or `apt install autossh` (Linux)

**Kill background tunnel**: `pkill -f 'autossh.*<tailscale-ip>'`

### Step 2D-1: launchd KeepAlive SSH Tunnel Loops Because of ControlMaster

**Symptom**: A `launchd` `KeepAlive` agent running `ssh -N -L 127.0.0.1:<local_port>:127.0.0.1:<remote_port> <host>` exits immediately (often with exit code `0`) and respawns in a tight loop, even though interactive `ssh <host>` works and the target service is healthy.

**Root cause**: `~/.ssh/config` enables `ControlMaster auto` (and/or `ControlPersist`). When a shared master connection is already alive for `<host>`, the foreground `ssh` command delegates or collides with the existing master socket and exits instead of staying resident. `launchd` interprets every immediate exit as a crashed daemon and restarts it continuously.

**Fix** — isolate dedicated supervised tunnels from SSH multiplexing so `launchd` supervises the actual tunnel process lifetime:

```bash
exec /usr/bin/ssh -n -N -T \
    -L "127.0.0.1:<local_port>:127.0.0.1:<remote_port>" \
    -o BatchMode=yes -o StrictHostKeyChecking=yes -o ExitOnForwardFailure=yes \
    -o ConnectTimeout=8 -o ServerAliveInterval=15 -o ServerAliveCountMax=3 \
    -o ControlPath=none -o ControlMaster=no -o ControlPersist=no \
    "<host>"
```

If an existing shared `ControlMaster` already owns the `127.0.0.1:<local_port>` listener (so a new `-L` would fail with `Address already in use`), wrap the agent in a small foreground supervisor script: probe `ssh -o BatchMode=yes -o ConnectTimeout=8 -O check "<host>"` to read the master PID, confirm via `lsof -nP -a -p "<pid>" -iTCP@127.0.0.1:<local_port> -sTCP:LISTEN` that that exact master owns the listener, stay resident in a foreground loop while that holds, and `exec` the isolated `-o ControlMaster=no -o ControlPath=none -o ControlPersist=no` command once the master exits.

### Step 2E: Fix localhost Proxy Interception in Scripts

**Symptom**: Makefile targets or scripts that `curl` localhost (health checks, warmup routes) fail or timeout when `http_proxy` is set globally in the shell.

**Root cause**: `http_proxy=http://127.0.0.1:1082` is set in `~/.zshrc` but `no_proxy` doesn't include `localhost`. All curl commands send localhost requests through the proxy.

**Fix** — add `--noproxy localhost` to all localhost curl commands in scripts:

```makefile
# WRONG — fails when http_proxy is set
@curl -sf http://localhost:9000/minio/health/live && echo "OK"

# CORRECT — always bypasses proxy for localhost
@curl --noproxy localhost -sf http://localhost:9000/minio/health/live && echo "OK"
```

Alternatively, set `no_proxy` globally in `~/.zshrc`:

```bash
export no_proxy=localhost,127.0.0.1
```

### Step 2F: Fix SSH ProxyCommand Double Tunnel (git push/pull failures)

**Symptom**: `ssh -T git@github.com` succeeds consistently, but `git push` or `git pull` fails intermittently with:

```
FATAL: failed to begin relaying via HTTP.
Connection closed by UNKNOWN port 65535
```

Small operations (auth, fetch metadata) work; large data transfers fail.

**Root cause**: When Shadowrocket TUN is active, it already routes all TCP traffic through its VPN tunnel. If SSH config also uses `ProxyCommand connect -H`, data flows through two proxy layers — the landing proxy drops large/long-lived HTTP CONNECT connections.

**Diagnosis**:

```bash
# 1. Confirm Shadowrocket TUN is active
ifconfig | grep '^utun'

# 2. Check SSH config for ProxyCommand
grep -A5 'Host github.com' ~/.ssh/config

# 3. Confirm: removing ProxyCommand fixes push
GIT_SSH_COMMAND="ssh -o ProxyCommand=none" git push origin main
```

**Fix** — remove ProxyCommand and switch to `ssh.github.com:443`. See [references/proxy_conflict_reference.md § SSH ProxyCommand and Git Operations](references/proxy_conflict_reference.md) for the full SSH config, why port 443 helps, and fallback options when VPN is off.

### Step 2G: Fix VM/Container Runtime Proxy Propagation (Docker pull/build failures)

**Symptom**: `docker pull` or `docker build` fails with `net/http: TLS handshake timeout`, `Connection refused` from Alpine/Debian repos, or `Internal Server Error` from `auth.docker.io`, while host `curl` to the same URLs works fine.

**Applies to**: OrbStack, Docker Desktop, or any VM-based Docker runtime on macOS with Shadowrocket/Clash TUN active.

**Root cause**: VM-based Docker runtimes (OrbStack, Docker Desktop) run the Docker daemon inside a lightweight VM. The VM's outbound traffic takes a different network path than host processes:

```
Host process (curl):   Process → TUN (Shadowrocket) → landing proxy → internet ✅
VM process (Docker):   Docker daemon → VM bridge → host network → TUN → ??? ❌
```

The TUN handles host-originated traffic correctly but may drop or delay VM-bridged traffic (different TCP stack, MTU, keepalive behavior).

**Critical distinction: `docker pull` vs `docker build` use different proxy paths**:

| Operation | Proxy source | What controls it |
|-----------|-------------|------------------|
| `docker pull` | Docker daemon config | `~/.orbstack/config/docker.json` or `docker info` |
| `docker build` (`RUN apt/apk`) | Build container env | `--build-arg http_proxy=...` or `--network host` |
| `docker run` | Container env | `-e http_proxy=...` or inherited from daemon |

Fixing `docker.json` alone will NOT fix `docker build` — the `RUN` commands inside the build container don't inherit daemon proxy settings.

**Diagnosis** — identify which sub-problem:

```bash
# 1. Can the Docker daemon pull images?
docker pull --quiet alpine:latest 2>&1

# 2. Can a RUN command inside a build reach the internet?
docker build --no-cache - <<'EOF' 2>&1
FROM alpine:latest
RUN apk update && echo "APK OK"
EOF

# 3. Can a running container reach the internet?
docker run --rm alpine:latest sh -c "apk update 2>&1 | head -3"
```

**Container and VM sub-problems and their fixes**:

#### 2G-1: `docker build` fails but host works (most common with OrbStack + Shadowrocket)

**Symptom**: `RUN apk add` or `RUN apt-get install` inside `docker build` fails with `Connection refused` instantly (< 0.2s), even though host `curl` to the same URL works.

**Root cause**: OrbStack's `network_proxy: auto` creates a transparent proxy inside the VM that intercepts all HTTPS traffic. When Shadowrocket TUN is also active, the transparent proxy's upstream connection breaks — it redirects HTTPS to `127.0.0.1` inside the VM, which has nothing listening.

**Diagnosis**:

```bash
# Verify: inside the container, HTTPS goes to 127.0.0.1 (broken transparent proxy)
docker run --rm alpine:latest sh -c "wget -q --timeout=5 -O /dev/null https://dl-cdn.alpinelinux.org/ 2>&1"
# → "wget: can't connect to remote host (127.0.0.1): Connection refused"
#                                        ^^^^^^^^^^^^ This is the smoking gun

# Verify: --network host bypasses the VM bridge and works
docker run --rm --network host alpine:latest sh -c "apk update 2>&1 | head -3"
# → "v3.23.x ... OK: 27431 distinct packages available"  ← Works!
```

**Fix** — use `--network host` for docker build:

```bash
docker build --network host -f Dockerfile -t myimage .
```

This bypasses OrbStack's VM network bridge entirely. The build container uses the host's network stack directly, where Shadowrocket TUN correctly handles traffic.

**Trade-off**: `--network host` disables build-time network isolation. For CI/CD, prefer fixing the proxy config (2G-2). For local development, `--network host` is the pragmatic fix.

**Permanent fix** — if all your builds need this, add to `~/.docker/daemon.json` or use a shell alias:

```bash
# Shell alias (add to ~/.zshrc)
alias docker-build='docker build --network host'
```

#### 2G-2: OrbStack auto-detects and caches proxy config

OrbStack's `network_proxy: auto` reads `http_proxy` from the shell environment and configures the Docker daemon. The config is stored in `~/.orbstack/config/docker.json`.

**Key behaviors**:
- `network_proxy: auto` — OrbStack reads host env, creates transparent proxy in VM
- `network_proxy: none` — Disables transparent proxy, but VM bridge traffic still routes through TUN (may timeout)
- `docker.json` — Controls `docker pull` proxy, NOT `docker build` RUN commands

**Diagnosis**:

```bash
# Check all three layers
echo "=== OrbStack config ==="
orbctl config get network_proxy

echo "=== docker.json (daemon proxy) ==="
cat ~/.orbstack/config/docker.json

echo "=== Docker info (effective proxy) ==="
docker info | grep -iE "proxy|No Proxy"
```

**Fix** — configure `docker.json` with `host.internal` (OrbStack resolves this to the host IP):

```bash
python3 -c "
import json, os
config = {
    'proxies': {
        'http-proxy': 'http://host.internal:1082',
        'https-proxy': 'http://host.internal:1082',
        'no-proxy': 'localhost,127.0.0.1,::1,192.168.128.0/24,100.64.0.0/10,host.internal,*.local'
    }
}
path = os.path.expanduser('~/.orbstack/config/docker.json')
json.dump(config, open(path, 'w'), indent=2)
print('Written:', path)
"

# Full restart required
orbctl stop && sleep 3 && orbctl start
```

**Important**: Use `host.internal` (OrbStack-specific), NOT `127.0.0.1` (points to VM loopback) and NOT `host.docker.internal` (may not resolve in all contexts).

**Why NOT remove the proxy**: When TUN is active, removing the Docker proxy means VM traffic goes directly through the bridge → TUN path, which causes TLS handshake timeouts. The proxy provides a working outbound channel.

#### 2G-3: Removing proxy makes Docker worse (counter-intuitive)

| Docker config | Traffic path | Result |
|---------------|-------------|--------|
| Proxy ON (`127.0.0.1`), no `no-proxy` | Docker → VM proxy → ??? | `docker pull` may work, localhost probes ❌ |
| Proxy ON (`host.internal`), + `no-proxy` | External: Docker → host proxy → internet; Local: direct | **Both work ✅** |
| Proxy OFF (`network_proxy: none`) | Docker → VM bridge → host → TUN → internet | TLS timeout ❌ |
| **`--network host` (build only)** | **Build container → host network → TUN → internet** | **Build works ✅** |

**Decision tree**:
- `docker pull` broken → Fix `docker.json` with `host.internal` proxy (2G-2)
- `docker build` broken → Use `--network host` (2G-1) OR pass `--build-arg http_proxy=http://host.internal:1082`
- Both broken → Fix both: `docker.json` + `--network host`

#### 2G-4: Deploy scripts and container healthchecks probe localhost through proxy

Deploy scripts that `curl localhost` inside containers or Docker healthchecks that use `wget http://localhost` will route through the proxy if env vars leak into the container.

**Common symptoms**:
- Container healthcheck shows `(unhealthy)` but the app inside is running fine
- `wget: can't connect to remote host (127.0.0.1): Connection refused` in healthcheck logs (proxy port, not app port)
- A host-side health RPC succeeds while a container's internal gRPC call or server self-client times out during startup.

**Check the actual container environment before attribution.** Proxy variables can be supplied by Compose, explicit `docker run` arguments, or the Docker client's `proxies` configuration (normally `~/.docker/config.json`); the daemon's pull proxy is a separate setting. Inspect the selected container and the client configuration used to create it, reporting variable names/presence and bypass targets without printing credential-bearing proxy URLs. Many tools clear uppercase variables but leave lowercase ones; the healthcheck `wget` uses lowercase. A bypass for `localhost` alone does not cover a Compose service hostname or container IP used by an internal RPC client.

**Fix in docker-compose.yml** — for an explicitly selected service whose calls should all be direct, clear BOTH cases:

```yaml
environment:
  # Must clear both uppercase and lowercase — wget/curl check different vars
  - HTTP_PROXY=
  - HTTPS_PROXY=
  - http_proxy=
  - https_proxy=
  - ALL_PROXY=
  - all_proxy=
  - NO_PROXY=*
  - no_proxy=*
```

Keep services that need outbound proxy access on their existing route; use exact internal bypass targets there instead of applying `NO_PROXY=*` globally. Do not remove the host/daemon proxy or restart the shared Docker daemon to repair one service.

Verify from the failing consumer's network namespace, with the same endpoint, credentials and request budget. A host probe or another container's `127.0.0.1` is not that path. Where the client permits it, one bounded invocation with proxy variables cleared can distinguish a route hypothesis; preserve the original failure. Check the server's internal startup/self-client as well as the external health endpoint before declaring recovery. A changed server boot is a confounder, so report that limit rather than claiming a proxy-only A/B result. If the route change does not resolve the failure, stop attributing it to proxy configuration and inspect the native error through the application owner.

On startup failure, retain the original subprocess exit/timeout and a bounded tail of only the affected service's logs in a private artifact. Empty time-filtered logs do not establish that the service emitted no error; compare clocks or use a bounded tail without a time filter. Do not enlarge timeouts or repeat the same empty observation as a repair.

**Fix in deploy scripts**:

```bash
_local_bypass="localhost,127.0.0.1,::1"
export NO_PROXY="${_local_bypass}${NO_PROXY:+,${NO_PROXY}}"
export no_proxy="$NO_PROXY"

# Use 127.0.0.1 instead of localhost in probe URLs (some proxy implementations
# only match exact string "localhost" in no-proxy, not the resolved IP)
curl http://127.0.0.1:3001/health   # ✅ bypasses proxy
curl http://localhost:3001/health    # ❌ may still go through proxy
```

**Verify the fix**:

```bash
# Daemon proxy presence only; inspect actual bypass targets privately.
# An absent field is unknown, not proof that no proxy exists.
docker info --format '{{json .}}' | python3 -c 'import json,sys; d=json.load(sys.stdin); print(json.dumps({k:bool(v) for k,v in d.items() if "proxy" in k.lower()}))'

# Pull test
docker pull --quiet hello-world

# Build test (the real verification)
docker build --network host --no-cache - <<'EOF'
FROM alpine:latest
RUN apk update && echo "BUILD OK"
EOF

# Selected container: output names/presence, never credential-bearing values.
docker inspect --format '{{json .Config.Env}}' "$CONTAINER" | python3 -c 'import json,sys; rows=json.load(sys.stdin); print(json.dumps({k:bool(v) for row in rows for k,sep,v in [row.partition("=")] if k.lower() in {"http_proxy","https_proxy","all_proxy","no_proxy"}}))'
# All-direct service: proxy values absent/empty; bypass remains explicitly set.
# Outbound-proxy service: proxies may remain set; privately check exact bypass targets.
```

Pull/build tests above apply only when those operations are failing; they do not
verify an internal RPC route and are not prerequisites for its repair.

#### 2G-5: Docker bridge IPAM subnet collision hijacks LAN or WSL2 routes

**Symptom**: Host (or WSL) `curl` reaches LAN or WSL2 targets (`HTTP 200`), and containers reach public IPs (`1.1.1.1`), yet containers — including `docker run --network host` on Docker Desktop — time out reaching those LAN/WSL targets and get `Connection refused` from the LAN gateway IP (e.g. `192.168.0.1:80`).

**Why this looks like a proxy bug (and why restarting Docker Desktop wastes an outage)**: Because public egress works while RFC 1918 targets fail, it mimics a wedged VpnKit transparent proxy. Do **not** restart Docker Desktop before checking the Docker VM route table: a restart brings the same colliding bridge networks right back up while interrupting every running container.

**Root cause**: Accumulated or orphaned bridge networks exhaust Docker's default `172.17–31.0.0/16` IPAM pools and spill into `192.168.0.0/20` (assigning `192.168.0.1` to an empty local bridge — which immediately answers TCP 80 with `Connection refused` while blackholing every other `192.168.0.x` host) or directly overlap the host's WSL2 Hyper-V vSwitch subnet (e.g. `172.28.0.0/16`).

**Diagnose (read-only)**:

```bash
# Inspect routes inside the Docker VM network namespace
docker run --rm --network host --entrypoint sh alpine -c "ip route"
# Look for a local bridge (br-*) claiming your LAN subnet (e.g. 192.168.0.0/20)
# or WSL2 vSwitch subnet (e.g. 172.28.0.0/16).

docker network ls
docker network inspect <bridge-id> \
  --format 'Name={{.Name}} Subnet={{json .IPAM.Config}} Containers={{len .Containers}}'
```

**Zero-downtime fix**:

1. **Empty orphan colliding bridge (`Containers=0`)**: re-verify `len .Containers == 0` and run `docker network rm <network>`. LAN routing from all running containers recovers immediately with zero restarts.
2. **Active colliding bridge on an idle single container**: confirm the container's workload is idle, attach a temporary non-overlapping bridge (`docker network create --subnet 10.239.253.0/24 ...`), disconnect and remove the colliding bridge, recreate the original named network with an explicit non-overlapping `--subnet` (e.g. `10.239.254.0/24`) and its original labels, reconnect the container with its original aliases, then disconnect and remove the temporary bridge.
3. **Prevent future collisions**: configure `default-address-pools` in Docker `daemon.json` outside your LAN and WSL2 subnets (effective for newly created networks after the next planned Docker daemon restart):

```json
{
  "default-address-pools": [
    { "base": "10.240.0.0/16", "size": 24 }
  ]
}
```

4. **Single-file bind-mount caveat**: if you also update a single-file bind-mounted scrape or proxy config (e.g. host file mounted to `/etc/vmagent/scrape.json`), back up the original first and write **in-place** to preserve the inode; `mv` / `os.replace` swaps the inode and leaves the running container reading the stale config across hot reloads (`/-/reload`).

**Verify**: Probe the original LAN/WSL endpoints from the affected container's network namespace (`HTTP 200`), then read back the consuming service's own target/health endpoint (e.g. `/api/v1/targets`) to confirm every recovered target reports `up`.

#### 2G-6: Container or CI builder proxies domestic cloud uploads/APIs through an overseas egress proxy

**Symptom**: A container or CI builder behind a shared egress proxy (`HTTP_PROXY`/`HTTPS_PROXY`) recovers overseas endpoints (such as GitHub or container registries), yet large uploads or API requests to domestic cloud object storage or domestic cloud APIs silently stall or time out because they also traverse the overseas proxy.

**Check**: Inspect the container's effective `NO_PROXY` and `no_proxy` (both cases — different SDKs and HTTP clients honor only one, and Compose/daemon/CI runner config can set or override only one case) without printing credential-bearing proxy URLs:

```bash
# Inspect effective NO_PROXY / no_proxy inside the container (never dump proxy URLs containing credentials)
docker exec "$CONTAINER" sh -c 'printf "NO_PROXY=%s\nno_proxy=%s\n" "${NO_PROXY:-<unset>}" "${no_proxy:-<unset>}"'
```

Confirm every required domestic cloud object-storage and API domain suffix is exempted in **both** variables using syntax the container's HTTP client/SDK supports (see [NO_PROXY syntax pitfalls](references/proxy_conflict_reference.md#no_proxy-syntax-pitfalls)).

**Fix**: Add the domestic cloud object-storage and API domains to **both** `NO_PROXY` and `no_proxy` in the container or CI builder's effective environment (preserving existing loopback and internal bypass entries), then recreate or reload the container/job so the process picks up both variables.

**Verify (dual-direction probe inside the container)**: Do not treat overseas reachability alone as proof that container egress is healthy. Run both probes inside the affected container's network namespace:

```bash
# 1. Overseas endpoint succeeds via the configured egress proxy
docker exec "$CONTAINER" curl -sS -o /dev/null \
  -w 'overseas(via-proxy): code=%{http_code} connect=%{http_connect} remote=%{remote_ip} appconnect=%{time_appconnect}s\n' \
  --max-time 15 https://api.github.com/

# 2. Domestic cloud endpoint connects directly without proxy
docker exec "$CONTAINER" curl -sS -o /dev/null \
  -w 'domestic(direct): code=%{http_code} connect=%{http_connect} remote=%{remote_ip} appconnect=%{time_appconnect}s\n' \
  --max-time 15 "https://<domestic-cloud-endpoint>/"
```

Require **both** directions to pass:
- The overseas probe returns a non-`000` HTTP status through the proxy (`connect=200` for an HTTP CONNECT proxy, or `remote` matching the configured proxy address for SOCKS).
- The domestic cloud probe returns a non-`000` HTTP status directly without proxy (`connect=000` and `remote` resolves to the domestic cloud endpoint's IP rather than the proxy host). When the failing workload uses a language SDK rather than `curl`, replay a bounded request through that SDK inside the container to confirm it honors the updated `NO_PROXY`/`no_proxy` syntax.

### Step 2H: SSH/Git Failing Through a TUN (`Connection closed by 198.18.x.x`)

**Symptom**: `git clone/fetch/push` fails with `Connection closed by 198.18.0.x port 443`. `ssh -T git@github.com` may also fail. DNS resolution returns `198.18.x.x` addresses instead of real IPs.

**First, a warning about this symptom**: the `198.18.x.x` in the error message is **not evidence that fake-IP caused the failure**. Under TUN, *every* hostname resolves to a fake IP, so that address appears in the error whether the connection failed for this reason or any other. It tells you a TUN is active — nothing more. Two very different mechanisms produce an identical error line, and they need opposite fixes:

| | (A) Protocol-aware mishandling | (B) Episodic forwarding-path instability |
|---|---|---|
| Claim | TUN sees port 443, expects HTTPS, drops the SSH handshake | The tunnel's forwarding path drops connections in bursts, regardless of protocol, port, or destination |
| Predicts | SSH-over-443 fails **deterministically**; HTTPS through the same proxy is fine | SSH and HTTPS both fail at a **similar rate**, in time-clustered windows |
| Correct fix | Route SSH around the TUN | Retry — the next connection usually succeeds |

**Tell them apart before doing anything** — run the *same* proxy path with plain HTTPS to an unrelated host, enough times to see a rate rather than an anecdote:

```bash
# Same proxy, plain HTTPS, unrelated destination — does it also fail?
for i in $(seq 1 40); do
  curl -s -o /dev/null -x http://127.0.0.1:<proxy-port> \
       -w '%{http_code}\n' -m 10 https://www.google.com/generate_204
done | sort | uniq -c
```

- Some HTTPS requests fail too (`000`) at a rate comparable to your SSH failures → **(B)**. The failure is not protocol- or port-specific. Rerouting SSH will not help, because the thing dropping connections is upstream of the protocol.
- HTTPS is 100% clean across many trials while SSH reliably fails → **(A)**, and the DIRECT-rule fix below is warranted.

One measured data point for (B), so the rate is concrete rather than hand-waved: on a macOS host running Shadowrocket in TUN mode, `ssh -T git@github.com` succeeded 20/20 in a good window and failed roughly 15–20% of attempts in a bad one — while plain HTTPS through the explicit proxy to an unrelated host failed at a comparable rate in the same window. Same-day `git push` failed twice in a row and then succeeded on the third try, unchanged. That machine was (B), so the port-443 story did not survive contact with the measurement. **This is one host, not a universal refutation** — run the test above and find out which one you have.

**Fix for (B) — retry, and make it automatic.** The failure is episodic, so the cheapest correct response is to try again. Make it transparent at git's transport layer rather than remembering to re-run commands:

```bash
git config --global core.sshCommand /path/to/ssh-retry-wrapper.sh
```

Two things that wrapper must get right:

- **Only retry failures that happen before key exchange completes.** Match on stderr signatures such as `kex_exchange_identification`, `Connection closed|reset by <host> port <n>`, and `Connection timed out during banner exchange`. If key exchange never completed, ssh never ran the remote command, so git received zero protocol bytes and reopening the connection is invisible to it. A mid-transfer drop carries none of those signatures and **must** pass through untouched — retrying there is what corrupts things.
- **Don't reach for `ConnectionAttempts` instead; it does not work here.** It retries only the TCP connect phase, and under TUN the handshake completes *locally* no matter what the destination does — so connect always "succeeds" and the failure lands afterwards, in the banner exchange. Measured with a listener that accepts and immediately closes: `ConnectionAttempts=1`, `3`, and `5` all produced exactly **one** accept.

⚠️ Beware stacking retries. If a wrapper script or cron job already retries pushes, adding a transport-layer retry underneath multiplies them (5 × 3 = 15 connections), and the outer layer's logs will undercount actual connection attempts.

**(C) "The SSH channel is down entirely" — a verdict shape to resist, not a mechanism.** A window of back-to-back SSH failures (`ssh.github.com:443` banner timeouts, port 22 also `Connection closed`) with HTTPS 100% clean looks like a new mechanism. It isn't: re-measured across windows the same host showed `ssh -T git@github.com` succeeding 75–84% over 25 attempts — mechanism (B)'s bad-window peak all along. **N consecutive failures inside one time window are not N independent samples**: forwarding instability is time-varying, and a bad window produces 5-in-a-row failures routinely. Before concluding "the channel is dead," re-measure minutes later.

How much sampling is enough depends on the **scope of the refusal**, not the count of failures. Read its payload and current provider contract before treating a named code as a universal rule: `KEYLESS_ACCESS_NOT_AVAILABLE` can refer to the calling address. A challenge page, a rate limit, or a connection reset is *state* — it drifts with time and IP reputation, so a same-window losing streak counts as one sample. Re-measure across windows and authorized egress before generalising beyond the observed condition.

Two facts to keep regardless:

- `nc -vz github.com 22` reporting **succeeded** proves nothing — under a TUN the local stack answers for the destination on any port. Only trust a real handshake (`ssh -T`).
- When the retry wrapper's attempts are genuinely exhausted, the one-shot HTTPS bypass leaves shared remote config untouched: `git push https://github.com/<owner>/<repo>.git HEAD:refs/heads/main` (prefix `HTTPS_PROXY=http://127.0.0.1:<proxy-port>` if the direct attempt dies with `SSL_ERROR_SYSCALL`).

**Fix for (A) — a DIRECT rule** (requires proxy tool config access), so the TUN passes this traffic through without protocol inspection:

```
IP-CIDR,140.82.112.0/24,DIRECT
IP-CIDR,192.30.252.0/22,DIRECT
```

This degrades softly: if it doesn't help, you are back where you started.

**Not recommended: hardcoding GitHub's IP in `~/.ssh/config`.** Earlier versions of this skill prescribed `HostName 140.82.112.35`. Three reasons to avoid it:

1. **It goes stale, and fails hard when it does.** GitHub rotates these addresses; a dead hardcoded IP surfaces as `connection refused`, which reads like an outage. Prescribing a weekly cron job to babysit an IP is a sign the fix is in the wrong place.
2. **It may not bypass what it claims to.** Proxy tools route by *rule*, not by whether the destination happens to be a fake IP — so unless a matching DIRECT rule exists, a literal IP takes the same forwarding path as the hostname did, and inherits the same instability.
3. **It introduces a new `known_hosts` lookup key.** `known_hosts` is keyed by connection string, not by host key, so `[140.82.112.35]:443` is unseen and triggers a TOFU prompt — which either blocks unattended automation or pressures you into loosening `StrictHostKeyChecking`. That is a real cost paid for an uncertain benefit.

If you already applied the hardcoded-IP fix and things improved, run the HTTPS test above before concluding it was the IP: episodic failures also "improve" on their own when the bad window ends.

### Step 2I: Fix Stalled DNS Resolver in `getaddrinfo` Chain

**Symptom**: `ssh`, `curl` (no `-x`), `git`, and any other tool using system DNS hangs ~60 seconds before resolving. `ssh -vvv` freezes immediately after:

```
debug2: resolving "<host>" port <port>
debug3: resolve_host: lookup <host>:<port>
```

…and never reaches `debug1: connect to address`. After the wait it eventually succeeds — but every new connection pays the same penalty. `nslookup <host>` returns instantly (~10ms) but `dscacheutil -q host -a name <host>` takes 60s+.

**Root cause**: macOS `getaddrinfo` consults every entry in `scutil --dns` whose `domain` filter matches (or has no filter at all). If one resolver's nameserver is unreachable but its interface is still in the routing table, `getaddrinfo` waits the full UDP retry timeout (typically 30-60s) before falling through to the next resolver. The most common real-world trigger is a tunneling daemon (Tailscale, Cisco AnyConnect, Pulse Secure) that crashed without unwinding its `utun` and DNS injection.

**Why `nslookup` lies**: `nslookup` reads only `/etc/resolv.conf` (one nameserver). `dscacheutil` and `getaddrinfo` go through DirectoryService, which queries the whole resolver chain in `scutil --dns`. A divergence between these two is the smoking gun.

Default `dig <host>` can also differ from the actual consumer because it queries a DNS server directly rather than necessarily following macOS's system-resolver path. Compare the **same consumer host** before attributing a stall:

```bash
HOST=<consumer-host>
dig +short "$HOST"
dscacheutil -q host -a name "$HOST"
```

Different answers or timing justify inspecting the matching scoped resolver in `scutil --dns`; they do not by themselves justify a DNS reset, cache flush or app restart.

**The "ping ok but DNS dead" trap**: `ping <resolver-ip>` may answer in <1ms even when port 53 is dead, because the `utun` interface still claims the IP and replies to ICMP locally. Don't infer resolver health from `ping`. Test the actual service: `dig @<ip> +tries=1 +timeout=3 example.com`.

#### Diagnosis: Bisect by Nameserver

Find the dead resolver in under 15 seconds:

```bash
# 1. Read every resolver's nameserver, interface, and matching scope
scutil --dns | grep -E "^resolver|nameserver|domain :|search domain|if_index"

# 2. Time each nameserver in isolation (3-second cap)
for ns in <each_unique_nameserver_from_step_1>; do
  printf "  %s: " "$ns"
  /usr/bin/time -p dig @$ns +tries=1 +timeout=3 +short example.com 2>&1 | tr '\n' ' '
  echo
done
```

Healthy nameservers respond in <0.1s. The dead one returns `connection timed out; no servers could be reached` after exactly 3.01s.

For IPv6 resolvers, run the same `dig @<ipv6>` test — Tailscale and several VPNs inject both v4 and v6 addresses, and either side dying produces the same symptom.

#### Read Resolver Attributes — Determines Blast Radius

Each `scutil --dns` resolver has attributes that decide which queries it participates in:

| Attribute | Matches | Stall radius if this resolver dies |
|-----------|---------|------------------------------------|
| `domain : foo.com` | Only `*.foo.com` queries | Bounded — only `foo.com` lookups stall |
| `search domain : foo` | All queries (search suffix appended) | Unbounded — every lookup stalls |
| No `domain` field at all | All queries (default participation) | Unbounded — every lookup stalls |

A dead resolver with a `domain` filter is annoying but localized. A dead resolver with no `domain` filter (very common with VPN-injected DNS like Tailscale's `100.100.100.100`) tanks every system lookup until you fix it.

#### Confirm the Suspect Component

Once the bisection identifies the dead nameserver, identify which app injected it (interface name in `if_index` is the strongest hint — `utun*` interfaces usually trace back to a VPN daemon).

For Tailscale specifically:

```bash
tailscale status
# Healthy: lists peers
# Dead:    failed to connect to local Tailscale service; is Tailscale running?
```

The "failed to connect" error means the daemon process is gone but the network configuration it injected (utun interface + DNS resolver entry) hasn't been cleaned up. The same pattern applies to any VPN/tunneling tool.

#### Fix

Restart the responsible app at the application level so its cleanup hooks run and remove the stale interface:

**Tailscale (App Store and Standalone macOS builds)**:

```bash
osascript -e 'quit app "Tailscale"' && sleep 3 && open -a Tailscale
```

For other VPN/tunneling tools, prefer a clean app-level quit (menu bar → Quit, or `osascript -e 'quit app "<name>"'`) over `kill -9`. Forced kill skips cleanup and can leave the same dead-interface state. Only escalate to `pkill -9 <name>` if the app refuses to exit normally.

**Why "restart the app" beats "flush DNS cache"**: `sudo dscacheutil -flushcache; sudo killall -HUP mDNSResponder` flushes cached results, but the resolver chain in `scutil --dns` is rebuilt from network configuration, not from the cache. The dead resolver is still there after a flush. The fix has to come from the app that registered the resolver in the first place.

#### Verify End-to-End

A DNS-resolver fix is easy to half-verify. All checks below must pass before declaring the system path healed:

```bash
# 1. The owning daemon is back (not just its UI)
tailscale status | head -3

# 2. The previously-dead nameserver responds fast
dig @<previously-dead-ns> +tries=1 +timeout=3 +short example.com
# Expected: <0.1s, returns IP

# 3. macOS system path is unblocked (proves getaddrinfo recovered)
/usr/bin/time -p dscacheutil -q host -a name example.com
# Expected: <0.1s, returns IP

# 4. The original failing command works WITHOUT any workaround
ssh -o "ProxyCommand=none" -T git@github.com
# Expected: "Hi <user>! You've successfully authenticated..."
```

The original failing operation is the decisive check. If you applied a workaround during diagnosis (a `ProxyCommand` that delegates DNS to a SOCKS5 proxy, a `/etc/hosts` entry, a hardcoded IP), running the original command with the workaround disabled (`ProxyCommand=none`) is the only way to know you actually healed the system DNS path rather than just routed around it.

See [references/dns_resolver_chain_stall.md](references/dns_resolver_chain_stall.md) for the full mental model of macOS resolver ordering, the IPv4-vs-IPv6 split, and a worked example walking through every diagnostic command and its real output.

### Step 2J: Fix TUN DIRECT Split-Brain (domain connections die, real-IP connections work)

**Symptom**: every site that the TUN tool routes DIRECT (domestic sites, cloud-provider APIs, your own API domain) fails **at the same time**, while proxied overseas sites keep working. The failures wear several disguises depending on the client:

- `curl` direct: `SSL routines::unexpected eof while reading` mid-handshake
- `curl -x http://127.0.0.1:<proxy-port>`: `CONNECT tunnel failed, response 503`
- Node-based CLIs (Claude Code, npm, etc.): `UNKNOWN_CERTIFICATE_VERIFICATION_ERROR` with endless retries — the fake-IP↔domain table is mismapped, so the TUN forwards your SNI to the **wrong backend**, which presents another site's certificate
- A proxy health watchdog, if you run one, keeps reporting **healthy** — see the warning below

**Root cause**: the TUN tool (Shadowrocket / Clash / Surge in fake-IP mode) has two independent forwarding planes: proxied traffic (overseas, via the node) and DIRECT traffic (matched by domain rules, forwarded from the tool's own network stack). The DIRECT plane's state can break alone — DNS-over-tunnel failure, stale fake-IP table after a network change, or internal state corruption — while the proxied plane stays perfectly healthy. Everything resolved to a fake IP whose domain matches a DIRECT rule then dies inside the tool.

**Diagnosis:**

```bash
# 1. Confirm fake-IP DNS is in effect (domain resolves into 198.18.0.0/15)
dig +short <any-direct-rule-domain>
# → 198.18.x.x

# 2. Get the real IP from a public resolver (UDP/53 usually bypasses the broken path)
dig +short @223.5.5.5 <domain>   # or @1.1.1.1 / @8.8.8.8
# → real address

# 3. Connect by real IP with correct SNI — bypasses the fake-IP table
curl -sS -o /dev/null -w '%{http_code}\n' --resolve <domain>:443:<real-ip> https://<domain>/
# → normal HTTP status: this fresh-IP path works; establish failure scope before attribution
```

Before interpreting step 3, [verify the forwarding path of both probes](references/proxy_conflict_reference.md#literal-ip-controls-and-direct-path-failures). A literal IP can match a different outbound rule even with the same TLS hostname and proxy listener. For a single destination failing before TLS, use the same reference to separate a path failure from a DNS or TUN-wide failure.

If step 3 also fails, the fresh-IP probe has not isolated split-brain. Run the interface-bound physical probe in "TUN full-stall vs genuine outage" (above Step 2A) before declaring a local-network outage.

**Scripted direct bypass for domestic/private hosts under fake-IP TUN (without toggling VPN) + auto-block auth guard**: when an unattended script must reach a domestic or private domain (e.g., customer Synology NAS) while a fake-IP TUN is active, `--noproxy '*'` alone still resolves into `198.18.0.0/15` and fails (`curl (52) Empty reply`), while hardcoding `--interface en0` fails on Thunderbolt/USB-C Ethernet (`en4..en15+`, `curl (7)`). Dynamically pick the active physical `en*` interface (`ifconfig` non-loopback IPv4), resolve the real A record via a domestic resolver (`dig @223.5.5.5 +short <host> A`), and call `curl --noproxy '*' --proxy '' --interface <phys-if> --resolve <host>:<port>:<real-ip> ...`. Against endpoints with IP auto-block (Synology DSM `POST /webapi/entry.cgi` `SYNO.API.Auth` v6 via `--config -`, fnOS sshd), **never probe candidate passwords in loops or send legacy `GET /webapi/auth.cgi` guesses** — ~5 failures trigger DSM `error 407` (source IP blocked); stop immediately on the first auth failure or `407` and read the authoritative credential source once.

**Look-alike trap — upstream/router UDP/53 DNS failure (reconnecting makes it worse)**: a TUN client configured with system DNS fails with the exact same Step 2J signature when the Wi-Fi router or ISP drops UDP/53 (partially or selectively — for example, DHCP router DNS and one public resolver time out while another operator's UDP/53 or TCP/DoH still answers). Before a reconnect, already-cached DIRECT domains still succeed while uncached ones fail (`SSL_ERROR_SYSCALL` / `ECONNRESET` / proxy-port `503`), impersonating a single-host or gateway outage; **restarting the packet tunnel wipes its DNS cache and turns that partial failure into a total DIRECT outage** on a brand-new tunnel PID while literal-IP `--resolve` via TUN still returns `200`. Before repeating tunnel reconnects, inspect whether the tunnel just restarted cleanly and bisect physical-interface UDP/53 across the DHCP router and multiple independent public resolvers (using `IP_BOUND_IF`, not plain `dig` or `dig -b`), plus DoH over `--interface <phys-if>` — see [Shadowrocket DIRECT Plane vs. Upstream UDP/53 DNS Failure](references/proxy_conflict_reference.md#shadowrocket-direct-plane-vs-upstream-udp53-dns-failure). When upstream UDP/53 is selectively dropped, set the physical service DNS to verified working resolvers (`networksetup -setdnsservers <service> <dns1> <dns2>`), check for concurrent network/GUI actors before touching the tunnel, then perform one bounded reconnect and verify both planes plus the actual consumer runtime (e.g. Node `fetch` / target API endpoint, not only `curl` to `/`). When a venue blocks **all** outbound UDP/53 (or for Layer-0 hardening), configure Shadowrocket native bare-IP DoH with `dns-direct-system = false` and verify live `:443` DoH sockets plus blackhole-DNS resolution per the same reference section (do not treat `:53` UDP NAT sockets forwarded for local `dig`/app traffic as a DoH regression).

**Look-alike trap — upstream LAN router transparent proxy dead node + host TUN DIRECT collision**: when a LAN router (e.g. OpenWrt/GL.iNet running PassWall/OpenClash/HomeProxy with domestic bypass and `chinadns-ng`) points at a dead upstream proxy node while the host runs its own TUN with `DIRECT` rules for overseas domains (such as a self-hosted API gateway or Tailscale control plane), both domestic `DIRECT` sites and host-proxied overseas traffic keep working while overseas `DIRECT` domains fail with router DNS timeout plus immediate TLS `SSL_ERROR_SYSCALL`/RST. The 10-second discriminator on the physical interface (`--interface <phys-if>`) is RTT physics: a domestic literal IP (`223.5.5.5:443`) completes TCP at real WAN RTT (~15–50 ms), whereas an overseas literal IP (`1.1.1.1:443` / `8.8.8.8:443`) finishes `time_connect` in `<1 ms` (local router transparent-proxy accept) and immediately resets TLS, while `dig @<router-ip>` answers domestic domains quickly but times out on overseas domains. Restarting the host TUN will not resolve it; disable the router's transparent proxy plugin (avoid double-layer transparent proxying beneath a host TUN) or repair its upstream node, then re-verify both `dig @<router-ip>` and `--interface <phys-if>` real WAN RTT.

**Fix** — when network maintenance and its interruption are authorized, restart the exact
tunnel under the [recovery contract](references/network_change_recovery.md), then flush the OS
DNS cache if stale fake-IP entries remain. Identify the service from its current configuration;
never substitute the Tailscale control tunnel or terminate the proxy app as a shortcut. For
Shadowrocket, `shadowrocket://disconnect` and `shadowrocket://connect` request transitions;
verify the actual VPN state after each. Do not chain them with `&&`: a failure between them
must still reach the armed recovery action. Use the corresponding API or GUI for other clients.

Run `sudo killall -HUP mDNSResponder` only within the authorized maintenance scope after the
tunnel is confirmed connected; DNS cache flushing does not restore a disconnected VPN.

**Verify each required plane** — a fix that restores one plane can leave (or put) another down:

```bash
curl -sS -o /dev/null -w 'domestic direct: %{http_code}\n' --max-time 10 https://<domestic-site>/
curl -sS -o /dev/null -w 'own DIRECT-rule domain: %{http_code}\n' --max-time 12 https://<your-api-domain>/health
curl -sS -o /dev/null -w 'cloud API: %{http_code}\n' --max-time 10 https://<cloud-provider-endpoint>/
curl -x http://127.0.0.1:<proxy-port> -sS -o /dev/null -w 'overseas via proxy: %{http_code}\n' --max-time 10 https://www.google.com/generate_204
```

**Watchdog blind spot**: if you run an automated proxy health checker, check what it actually probes. A watchdog that only tests an overseas endpoint through the proxy certifies the proxied plane and nothing else — in the incident that produced this section, the watchdog reported "healthy" every 5 minutes for 2+ hours while the DIRECT plane was completely down. A green health check is evidence only for the path it probes; probe each plane the tool forwards.

### Step 2K: Decide Whether the Blocker Is Your Tunnel or the Destination's Firewall

**Symptom**: SSH to a public host fails with `kex_exchange_identification: Connection closed by <ip>` — or `Connection closed by UNKNOWN port 65535` — while HTTPS to the *same* host keeps working. `nc -z <ip> 22` reports the port open. The method below is written for SSH; for another blocked service substitute its own port, log path and service unit throughout.

**Why this needs its own step**: it looks exactly like Step 2H, and Step 2H's fix (restart the TUN, flush DNS) will not help, because the cause may not be local at all. It also looks exactly like Step 5A — but 5A is specifically Tailscale-on-WSL, while this step is for a TUN with no Tailscale in the path. The third mechanism neither of those covers is the destination's own firewall silently dropping you — at **either** of the two layers a cloud host enforces (the provider's security group outside the machine, and `ufw`/`firewalld`/`nftables` inside it). From the client, a dropped-by-allowlist connection and a TUN forwarding failure are **indistinguishable**: both show "the connection opens, then dies before the protocol banner." Under a TUN, every additional local probe produces more misleading evidence rather than less.

**First: stop trusting `nc -z`.** Under a TUN the local stack completes the TCP handshake on the destination's behalf, so `nc -z` succeeds for **every** port, including ports the destination has closed. Calibrate before reading any port probe:

```bash
# Probe a port the destination certainly does NOT serve
nc -z -G 5 -w 5 <destination-ip> 65001 && echo "nc is lying: the TUN answered for a closed port"
# Control: an address that cannot answer at all (TEST-NET-3, RFC 5737)
nc -z -G 5 -w 5 203.0.113.199 443 || echo "control OK: this probe can still report failure"
```

- **First line prints** → on this machine `nc -z <that host> <any port>` carries **zero information** about the destination. Continue with this step and ignore every port probe from here on.
- **First line does not print** (and the control line does) → `nc -z` is trustworthy on this path, so this step's premise does not hold. Re-check whether a TUN is actually in play before continuing; if it is not, an open/closed port reading is real evidence and Step 2B/5A may fit better.

The same trap applies to hostnames: fake-IP DNS answers for names that do not exist, so an HTTP 200 does not identify which machine served it. Calibrate that too — `dig +short @1.1.1.1 <a-name-you-just-invented>` should come back empty. If it returns an address (typically `198.18.x.x`), DNS answers are synthetic and no name-based result on this machine identifies a host.

**Then ask the destination out-of-band.** The only way to settle "did my packets arrive?" is a channel that does not traverse the failing data path. On a cloud VM that is the provider's guest-agent control plane: it reaches the instance over the provider's own network, so it works even when every port you can dial is blocked.

- **Alibaba Cloud** — `aliyun ecs DescribeCloudAssistantStatus --RegionId <region> --InstanceId.1 <instance-id>` (a `LastHeartbeatTime` within the last minute proves the machine is alive and its agent is healthy), then `aliyun ecs RunCommand --RegionId <region> --InstanceId.1 <instance-id> --Type RunShellScript --ContentEncoding Base64 --CommandContent <base64> --Timeout 60`, and `aliyun ecs DescribeInvocationResults --RegionId <region> --InvokeId <id>` to collect output (the `Output` field is base64). *Commands executed and verified 2026-08-30.*
- **AWS / GCP / Azure** have equivalents (SSM Run Command, guest-agent based access, the Run Command extension). Syntax not verified here — check the provider's docs.
- **No guest agent, or the host is not on a provider that offers one** → this step cannot settle the question; you need someone with physical or console access to read the host's logs. Do not substitute another client-side probe.
- **Heartbeat stale or absent** → the agent or the host is down. That is a fact about the host, not evidence for either side of the tunnel-vs-firewall question; fix or investigate that first.

Ask the one question that settles ownership:

```bash
# run these INSIDE the destination, through the out-of-band channel
journalctl -u ssh -n 20 --no-pager || journalctl -u sshd -n 20 --no-pager   # unit is `ssh` on Debian/Ubuntu, `sshd` on RHEL
grep -a sshd /var/log/auth.log 2>/dev/null | tail -20    # Debian/Ubuntu, only if rsyslog is installed
grep -a sshd /var/log/secure   2>/dev/null | tail -20    # RHEL family
```

⚠️ **Check the journal first, and do not read an empty `auth.log` as an answer.** On Ubuntu 24.04 the file still exists and still receives `CRON` and `sudo` lines, but `rsyslog` is not installed by default and **`sshd` writes nothing to it** — measured on a live 24.04 host: 90 lines in `auth.log`, 0 of them from `sshd`, while `journalctl -u ssh` had the full record. Reading `auth.log` alone there manufactures exactly the false "no attempts arrived" this step exists to prevent.

If the server instead records `correct key but not from a permitted host`, the attempt reached sshd: inspect the dedicated key's `from=` authentication restriction using [SSH tunnel source restrictions](references/ssh_tunnel_source_restriction.md). The dynamic-address warning below concerns firewall allowlists; it is not the same enforcement layer. Follow that reference's owner-controlled correction and public-consumer verification before returning to packet-drop diagnosis.

To see an attempt land in real time, run this on the host **while you retry the connection from the client** — it shows only sockets open at that instant, so it says nothing about an attempt that already failed and was torn down:

```bash
ss -tn | grep ':22 '
```

- **Entries present** → packets arrive and `sshd` is closing you. That is a server-side problem (`MaxStartups` exhaustion, `AllowUsers`/`DenyUsers`, `hosts.deny`, full disk, fork failure) — not a tunnel problem, and outside this skill.
- **No entries for your attempts** → **do not conclude "the packets never arrived."** Zero journal entries only proves nothing reached `sshd`, which a host-local packet filter produces just as reliably as a network that never delivered anything. The two have opposite fixes and are separated by one command:

```bash
# on the host, while the client retries; needs root
timeout 20 tcpdump -nni any "tcp port 22 and host <your-egress-ip>" -c 10
ss -tan '( sport = :22 )'          # look for SYN-RECV, not just LISTEN
```

- **SYNs appear in `tcpdump`, but `ss` shows only `LISTEN` and no `SYN-RECV`** → the packets **did** arrive and a **host-local firewall** dropped them before the socket layer. The network path is fine; stop looking at your tunnel. Go to the host-firewall check below.
- **No SYNs in `tcpdump` at all** → now you have earned "never arrived." The blocker sits before the host: its cloud firewall / network ACL, or your own TUN. Continue below.

⚠️ Retransmitted SYNs (the same sequence number every second) are the giveaway for a silent drop; a *rejected* connection produces an RST instead, and a *closed* port produces one immediately.

**If nothing arrived, check the allowlist against your *real* egress IP.** Under a TUN, `curl ifconfig.me` returns the proxy exit, not the address the destination's firewall sees. The authoritative value is the source IP the provider recorded for **your own API calls**:

```bash
# Alibaba Cloud example. Do NOT grep for '"sourceIpAddress":"' — the CLI pretty-prints with a
# space after the colon, so that pattern silently matches nothing. Parse the JSON instead.
aliyun actiontrail LookupEvents --RegionId <region> --MaxResults 20   | python3 -c 'import json,sys,re; d=json.load(sys.stdin);       print("\n".join(sorted({e.get("sourceIpAddress","") for e in d.get("Events",[])
            if re.fullmatch(r"[0-9.]+", e.get("sourceIpAddress",""))})))'
```

The IP filter is load-bearing: internal service-to-service events carry a **hostname** in that field (e.g. `rmc.resourcemanager.aliyuncs.com`), not your address.

⚠️ This is authoritative **only if your provider-API traffic and your blocked connection take the same forwarding plane** (both DIRECT, or both proxied). Step 2J is the reason: a TUN routes by rule, so the provider's API domain and your destination host can sit on different planes with different exits — in which case the recorded IP is not the IP the destination's firewall sees. Confirm the two match a common rule before trusting the comparison.

**There are usually two allowlists, and fixing one is not fixing the problem.** A cloud host typically enforces the port twice: at the provider's security group (outside the machine) and again at the host's own firewall (`ufw`, `firewalld`, raw `iptables`/`nftables`). They are edited by different tools, drift independently, and a rule added to one is invisible in the other. Check **both**, always:

```bash
# outside the machine — provider security group (Alibaba Cloud shown)
aliyun ecs DescribeSecurityGroupAttribute --RegionId <region> --SecurityGroupId <sg-id>

# inside the machine, via the out-of-band channel — host firewall
ufw status verbose 2>/dev/null            # Debian/Ubuntu, if ufw is in use
firewall-cmd --list-all 2>/dev/null       # RHEL family
iptables -S 2>/dev/null | head -30        # raw rules, and the INPUT policy
nft list ruleset 2>/dev/null | head -60
```

- **Your current egress IP is missing from *either* list** → that is the fix. Add it to that layer (security group: `aliyun ecs AuthorizeSecurityGroup`, reverse `RevokeSecurityGroup`; `ufw allow from <ip> to any port <n> proto tcp`, reverse `ufw delete allow ...`). Allowlists pinned to a dynamic residential or mobile address rot silently: the rule still reads as correct, and nothing logs the day your address changes.
- **It is present in the security group but packets still never reach `sshd`** → this is the case the previous bullet's older wording got wrong. It does **not** mean the blocker is local. Run the `tcpdump` + `ss` pair above first: arriving SYNs with no `SYN-RECV` mean the *host* firewall is dropping you, and no amount of work on your own machine will change it. Only after `tcpdump` shows nothing arriving is the blocker local; continue below.

⚠️ **`iptables -S` first, not just the service-level tools.** A default `-P INPUT DROP` with explicit accepts for 80/443 looks like a healthy machine from every angle this skill checks elsewhere — `sshd` active and listening on `0.0.0.0:22`, config valid, no `fail2ban`, empty `hosts.deny`, disk and memory fine — and still drops every SSH packet. Checking `fail2ban` and `hosts.deny` while skipping the packet filter is the single easiest way to certify a blocked host as "completely healthy."

**Borrow a second vantage point before blaming your own machine.** If any other host shares your egress (another machine on the same LAN, a phone hotspot, a colleague's laptop) but *not* your network stack, run the same probe from there. It is the cheapest control that exists for "is it me or is it them," and it is the one instrument a TUN cannot corrupt, because it does not traverse the TUN. Two readings, two meanings:

- **The clean host fails too, and its egress IP matches yours** → the destination is refusing you; your tunnel was never the problem.
- **The clean host succeeds** → the blocker really is local, and you now also have a working path (`ssh -J <clean-host> <destination>` relays TCP while your key stays on your own machine).

The second vantage point doesn't have to be a second host — **a second network counts too** (phone hotspot, a different WiFi). 2026-09-24: a cafe WiFi black-holed JMS's subscription domain *and* main site *and* all nodes (every TCP connect timed out for 2h), a picture indistinguishable from "the provider is GFW-blocked" — every self-heal level failed because each heal action rode the same venue egress. Switching WiFi restored everything with zero config change. A venue change is a two-minute experiment; run it before concluding "the provider is down/blocked" from single-venue probes.

**Confirm a local blocker** by asking the proxy to relay explicitly instead of letting the TUN intercept:

```bash
ssh -o ProxyCommand="nc -X connect -x 127.0.0.1:<proxy-port> %h %p" <host>
```

- **`HTTP/1.1 503 Service Unavailable`** (or `SOCKS error 1`) → the proxy refuses to relay that port. Common for 22, which many rule sets allow only for HTTP/HTTPS ports.
- **It connects** → the proxy *can* carry this traffic, so the blocker is specifically the TUN's automatic interception, and fix 1 below is the targeted remedy.

Two fixes:

1. Add a DIRECT rule for that host/port in the TUN tool, then re-test. This is a config change to someone's proxy — get the machine owner's agreement first if it is not yours.
2. Better for anything unattended: move the automation off SSH and onto the out-of-band channel you just used. It survives **both** failure modes — the allowlist rotting *and* the proxy refusing the port — and depends on no local network state.

### Step 2L: Provider-Level Outage (all same-provider nodes stall identically)

**Symptom**: every node of one provider shows the same signature — TCP connect succeeds but the TLS handshake never completes (`time_appconnect=0.000`) — and restarting the local proxy app *and* its packet-tunnel extension changes nothing. Through the proxy, all overseas destinations fail together; direct-rule traffic keeps working.

**Why this needs its own step**: it impersonates Step 2H/2J (local TUN misbehavior) and Step 2K (one destination's firewall), but the failing component is the provider's data plane — no local repair helps, and the venue test from Step 2K is already answered: a venue problem kills plain TCP connects too, while here they succeed. The only local fix is a node from a *different* provider.

**Confirm in ~10 s with TUN-bypassing probes** (`--interface <phys-if>` + `--resolve`, using the active physical `en*` interface from "TUN full-stall vs genuine outage" and real IPs from `dig @223.5.5.5`):

1. **Baseline sanity**: an unrelated TLS host via the same physical path answers (e.g. `api.github.com` returns 200) → your wire and generic TLS are fine.
2. **Same-provider generality**: two or more nodes of the same subscription show the identical TLS stall → provider-level, not one dead node.
3. **Control plane**: the subscription domain direct — `521` (Cloudflare edge up, origin down) is the provider stating its own outage; `200/302/404` means the control plane is alive and the event is data-plane-only.

**Fix**: record the current node selection (for rollback), probe a candidate node of a *different* subscription the same way before selecting it (`time_appconnect` must be non-zero), then switch. Measured 2026-10-22: one provider's subscription origin returned 521 while all five of its VLESS nodes stalled at TLS; a second subscription's residential-IP line was healthy and restored the plane seconds after selection. With no second subscription, the honest state is "provider down — wait"; do not keep restarting local apps, and do not conclude "GFW blocked the provider" from this signature alone (a provider core outage and a protocol-level block are indistinguishable from the client — but both are answered by the same switch).
**Declaring a node recovered or dead requires a data-plane verdict, not a middle-layer one**: TLS/Reality answering again does not prove recovery, and one failed browser try right after switching does not prove death (clients black-hole everything for 1–2 s while reconnecting — wait 5–10 s). The pass/fail probe is a url-test *through* the node. To run it without touching the user's active channel, use a second local client core with its delay API: [references/node-liveness-verification.md](references/node-liveness-verification.md) (Shadowrocket credential extraction, mihomo template, control-group calibration, measured pitfalls).

### Step 3: Fix Proxy Tool Configuration

Identify the proxy tool and apply the appropriate fix. See [references/proxy_conflict_reference.md](references/proxy_conflict_reference.md) for detailed instructions per tool.

**Key principle**: Do NOT use `tun-excluded-routes` to exclude `100.64.0.0/10`. This causes the proxy to add a `→ en0` route that overrides Tailscale. Instead, let the traffic enter the proxy TUN and use a DIRECT rule to pass it through.

**Universal fix** — add this rule to any proxy tool:
```
IP-CIDR,100.64.0.0/10,DIRECT
IP-CIDR,fd7a:115c:a1e0::/48,DIRECT
```

After applying fixes, verify:

```bash
route -n get <tailscale-ip>
# Should show Tailscale utun interface, NOT en0
```

### Step 4: Configure Tailscale SSH ACL

If SSH connects but returns `operation not permitted`, the Tailscale ACL may require browser authentication for each connection.

At [Tailscale ACL admin](https://login.tailscale.com/admin/acls), ensure the SSH section uses `"action": "accept"`:

```json
"ssh": [
    {
        "action": "accept",
        "src": ["autogroup:member"],
        "dst": ["autogroup:self"],
        "users": ["autogroup:nonroot", "root"]
    }
]
```

**Note**: `"action": "check"` requires browser authentication each time. Change to `"accept"` for non-interactive SSH access.

### Step 5: Fix WSL Tailscale Installation

If SSH connects and ACL passes but fails with `be-child ssh` exit code 1 in tailscaled logs, the snap-installed Tailscale has sandbox restrictions preventing SSH shell execution.

**Diagnosis** — check WSL tailscaled logs:

```bash
# For snap installs:
sudo journalctl -u snap.tailscale.tailscaled -n 30 --no-pager

# For apt installs:
sudo journalctl -u tailscaled -n 30 --no-pager
```

Look for:
```
access granted to user@example.com as ssh-user "username"
starting non-pty command: [/snap/tailscale/.../tailscaled be-child ssh ...]
Wait: code=1
```

**Fix** — replace snap with apt installation:

Confirm a working console or another connection before removing snap: that step
interrupts Tailscale. Read `/etc/os-release`, then follow the matching distribution
and release on the [official package page](https://pkgs.tailscale.com/stable/) to
configure its signing key and signed apt repository. Stop if no matching apt
instructions exist; do not guess a distribution or pipe a remote installer into
a shell. Keep apt signature verification enabled. Run the following commands
one at a time and stop on any failure; complete the repository update and package
download before removing the working snap installation.

```bash
sudo apt-get update
sudo apt-get install --download-only tailscale

# Remove snap version
sudo snap remove tailscale

# Install apt version
sudo apt-get install tailscale
sudo systemctl enable --now tailscaled

# Start with SSH enabled
sudo tailscale up --ssh
```

**Important**: The new installation may assign a different Tailscale IP. Check with `tailscale status --self`.

### Step 5A: Fix Tailscale SSH Proxy Silent Failure on WSL

**Symptom**: TCP port 22 is reachable (`nc -z -w 5 <ip> 22` succeeds), but SSH fails immediately with:

```
kex_exchange_identification: Connection closed by remote host
```

No SSH banner is ever received. This happens even with apt-installed Tailscale (not snap).

**Root cause**: When `tailscale up --ssh` is enabled on WSL, Tailscale intercepts port 22 connections at the application layer (above the kernel network stack). If Tailscale's built-in SSH proxy malfunctions, it accepts the TCP connection but immediately closes it before sending the SSH banner.

**Key diagnostic** — on the WSL instance:

```bash
# This will show 0 packets even during active SSH attempts
sudo tcpdump -i any port 22 -c 5 -w /dev/null 2>&1
```

Zero packets means Tailscale is intercepting connections before they reach the kernel network stack. The kernel's `sshd` never sees the connection.

**Distinction from Step 5**: Step 5 covers snap sandbox issues where `be-child ssh` fails. This is a different problem — Tailscale's SSH proxy itself silently fails, regardless of installation method.

**Fix** — disable Tailscale's SSH proxy and use regular sshd:

```bash
# On the WSL instance:
sudo tailscale up --ssh=false

# Verify sshd is running
sudo service ssh status
# If not running:
sudo service ssh start

# Verify from the client machine:
ssh -o ConnectTimeout=10 <user>@<tailscale-ip> 'echo SSH_OK'
```

After disabling Tailscale SSH, connections go through the kernel network stack to `sshd` as normal. The Tailscale ACL `"action": "accept"` in Step 4 is no longer relevant — authentication is handled by `sshd` using SSH keys or passwords.

**When to keep `--ssh` enabled**: Only if you specifically need Tailscale's SSH features (ACL-based access control, no SSH key management). If standard sshd works, prefer `--ssh=false` for reliability.

### Step 5B: Fix App Store Tailscale on macOS (Missing `tailscale ssh`)

**Symptom**: Running `tailscale ssh` returns:

```
The 'tailscale ssh' subcommand is not available on macOS builds
distributed through the App Store or TestFlight.
```

**Root cause**: The App Store version of Tailscale for macOS is sandboxed and does not include the `tailscale ssh` subcommand.

**Fix** — install the Standalone version:

1. Uninstall the App Store version (delete from /Applications)
2. Download the Standalone build from https://pkgs.tailscale.com/stable/#macos
3. Install to /Applications

**Post-install CLI setup**: The standalone `tailscale` CLI binary is embedded inside the app bundle. An alias is optional for interactive shells:

```bash
# ~/.zshrc — interactive shells only
alias tailscale="/Applications/Tailscale.app/Contents/MacOS/Tailscale"
```

Ansible, launchd, scripts and non-interactive SSH callers must use the absolute binary path;
they do not load this alias. Verify through the same entry the caller will use:

```bash
# Interactive shell
source ~/.zshrc
tailscale version
tailscale ssh <user>@<hostname>   # Should work now

# Non-interactive caller
/Applications/Tailscale.app/Contents/MacOS/Tailscale version
```

### Step 5C: Windows Host TUN Proxy Takes Down the Whole Machine (Including WSL and Its Tailscale)

**Symptom**: On a Windows + WSL2 workstation, everything goes offline at once — domestic and overseas, host and WSL — and Tailscale won't come online either ("even Tailscale is down"). Recovery follows toggling the host's TUN proxy (v2rayN sing-box TUN, Clash TUN) off, not switching NICs.

**Root cause shape**: WSL2 NAT has no network path of its own; a host TUN owns the default route, so a dead proxy node black-holes the host **and** everything behind it, including the WSL tailscaled's control-plane connection. This differs from the macOS split-brain (Step 2J): both planes die, not one.

This scenario has its own reference covering details this SKILL.md doesn't repeat: the event-log timeline method for proving **which** of several recovery actions actually fixed the network (`Microsoft-Windows-NetworkProfile/Operational` events 10000/10001 name the TUN adapter, e.g. `singbox_tun`), the WSL→Windows interop pitfalls that silently produce fake "no output" during diagnosis (PATH, GBK codepage, no-tty pipe death), how to tell apart the Windows vs in-WSL tailscaled when only one is really online (APIPA `169.254.x.x` on the Tailscale adapter = engine never came up), and prevention (per-process proxy from WSL instead of host TUN).

Read [references/windows_host_tun_wsl_cascade.md](references/windows_host_tun_wsl_cascade.md) before diagnosing this shape.

### Step 6: Verify End-to-End

Run a complete connectivity test:

```bash
# 1. Check route is correct (must show Tailscale's utun, not en0 or Shadowrocket's utun)
route -n get <tailscale-ip>
# Also confirm which utun is Tailscale's:
ifconfig | grep -A2 'inet 100\.'

# 2. Test TCP connectivity
nc -z -w 5 <tailscale-ip> 22

# 3. Test SSH
ssh -T -o BatchMode=yes -o ConnectTimeout=10 -o StrictHostKeyChecking=yes <approved-ssh-alias> 'echo SSH_OK && hostname && whoami'
```

Resolve the approved alias against the selected live peer. When changing its address family, preserve its verified host-key identity using the [same-peer SSH recovery](references/tailscale_address_family_ssh.md) procedure; do not disable host-key checking. An unknown or changed key requires an independent identity check before continuing.

For a direct-path repair, all three must pass. If step 1 fails, revisit Step 3. If step 1 shows wrong utun (e.g., Shadowrocket's utun with MTU 4064 instead of Tailscale's with MTU 1280), that is also a route conflict. If step 2 passes but step 3 fails with `kex_exchange_identification`, revisit Step 5A (Tailscale SSH proxy intercept). If step 2 fails, check WSL sshd or firewall. If step 3 fails with other errors, revisit Steps 4-5.

**DERP-userspace exception (Step 2B-1):** If ordinary TCP 22 is unavailable and you intentionally used either Step 2B-1 recovery path — the `tailscale nc` `ProxyCommand` or an authorized per-command public-IP tailnet jump host (`ssh -J`) when `tailscale nc` also times out — do not require the direct route or `nc -z` checks to pass and do not claim the ordinary network path was healed. For the `tailscale nc` path, verify that `ssh -G <approved-ssh-alias>` resolves the expected `ProxyCommand`, run the authenticated identity command through that same alias, and run the original workload; for the per-command `ssh -J` path, verify the authenticated target identity command and original workload through that exact `-J` route with strict host-key verification on both hops. Report ordinary TCP 22, UDP, and non-SSH application reachability (plus `tailscale nc` when bypassed via `-J`) as still unavailable; only the SSH/workload path through the chosen Step 2B-1 fallback is verified.

**For DNS-related fixes (Step 2I)**, the three steps above are not sufficient — they don't cover system-DNS recovery. Use the four-dimensional verification at the end of Step 2I instead: daemon health, per-resolver `dig`, `dscacheutil`, and the original failing command run **without** any workaround.

## SOP: Remote Development via Tailscale

Proactive setup guide for remote development over Tailscale with proxy tools. Follow these steps **before** encountering problems.

### Prerequisites

- Tailscale installed and running on both machines
- Proxy tool (Shadowrocket/Clash/Surge) configured with Tailscale compatibility (see Step 3 above)
- SSH access working: `ssh <tailscale-ip> 'echo ok'`

### 1. Proxy-Safe Makefile Pattern

Any Makefile target that curls `localhost` must use `--noproxy localhost`. This is required because `http_proxy` is often set globally in `~/.zshrc` (common in China), and Make inherits shell environment variables.

```makefile
## ── Health Checks ─────────────────────────────────────

status:                ## Health check dashboard
	@echo "=== Dev Infrastructure ==="
	@docker exec my-postgres pg_isready -U postgres 2>/dev/null && echo "PostgreSQL: OK" || echo "PostgreSQL: FAIL"
	@curl --noproxy localhost -sf http://localhost:9000/minio/health/live >/dev/null 2>&1 && echo "MinIO: OK" || echo "MinIO: FAIL"
	@curl --noproxy localhost -sf http://localhost:3001/api/status >/dev/null 2>&1 && echo "API: OK" || echo "API: FAIL"

## ── Route Warmup ──────────────────────────────────────

warmup:                ## Pre-compile key routes (run after dev server is ready)
	@echo "Warming up dev server routes..."
	@echo -n "  /api/health → " && curl --noproxy localhost -s -o /dev/null -w '%{http_code} (%{time_total}s)\n' http://localhost:3010/api/health
	@echo -n "  /            → " && curl --noproxy localhost -s -o /dev/null -w '%{http_code} (%{time_total}s)\n' http://localhost:3010/
	@echo "Warmup complete."
```

**Rules**:
- Every `curl http://localhost` call MUST include `--noproxy localhost`
- Docker commands (`docker exec`) are unaffected by `http_proxy` — no fix needed
- `redis-cli`, `pg_isready` connect via TCP directly — no fix needed

### 2. SSH Tunnel Makefile Targets

Add these targets for remote development via Tailscale SSH tunnels:

```makefile
## ── Remote Development ────────────────────────────────

REMOTE_HOST    ?= <tailscale-ip>
TUNNEL_FORWARD ?= -L 3010:localhost:3010

tunnel:                ## SSH tunnel to remote machine (foreground)
	ssh -N $(TUNNEL_FORWARD) $(REMOTE_HOST)

tunnel-bg:             ## SSH tunnel to remote machine (background, auto-reconnect)
	autossh -M 0 -f -N $(TUNNEL_FORWARD) \
		-o "ServerAliveInterval=30" \
		-o "ServerAliveCountMax=3" \
		-o "ExitOnForwardFailure=yes" \
		$(REMOTE_HOST)
	@echo "Tunnel running in background. Kill with: pkill -f 'autossh.*$(REMOTE_HOST)'"
```

**Design decisions**:

| Choice | Rationale |
|--------|-----------|
| `?=` (conditional assign) | Allows override: `make tunnel REMOTE_HOST=100.x.x.x` |
| `TUNNEL_FORWARD` as variable | Supports multi-port: `make tunnel TUNNEL_FORWARD="-L 3010:localhost:3010 -L 9000:localhost:9000"` |
| `autossh -M 0` | Disables autossh's own monitoring port; relies on `ServerAliveInterval` instead (more reliable through NAT) |
| `ExitOnForwardFailure=yes` | Fails immediately if port is already bound, instead of silently running without tunnel |
| Kill hint uses `autossh.*$(REMOTE_HOST)` | Precise pattern — won't accidentally kill other SSH sessions |

**Install autossh**: `brew install autossh` (macOS) or `apt install autossh` (Linux/WSL)

### 3. Multi-Port Tunnels

When the project requires multiple services (dev server + object storage + API gateway):

```bash
# Forward multiple ports in one tunnel
make tunnel TUNNEL_FORWARD="-L 3010:localhost:3010 -L 9000:localhost:9000 -L 3001:localhost:3001"

# Or define a project-specific default in Makefile
TUNNEL_FORWARD ?= -L 3010:localhost:3010 -L 9000:localhost:9000
```

Each `-L` flag is independent. If one port is already bound locally, `ExitOnForwardFailure=yes` will abort the entire tunnel — fix the port conflict first.

### 4. SSH Non-Login Shell Setup

**This is a frequent source of "it works interactively but fails in scripts" bugs.** SSH non-login shells don't load `~/.zshrc` (or `~/.bashrc` on Linux), so tools installed via nvm, Homebrew, uv, cargo, or any shell-level manager won't be in `$PATH`. Proxy env vars set in `~/.zshrc` also won't be loaded.

This affects **all** remote commands run via `ssh user@host "command"`, including CI/CD pipelines, cron-triggered SSH, and Makefile remote targets. Prefix all remote commands with `source ~/.zshrc 2>/dev/null;` (macOS) or `source ~/.bashrc 2>/dev/null;` (Linux/WSL).

**Common failure**: `ssh user@host "uv run ..."` or `ssh user@host "node ..."` returns `command not found` even though the command works in an interactive SSH session.

See [references/proxy_conflict_reference.md § SSH Non-Login Shell Pitfall](references/proxy_conflict_reference.md) for details and examples.

For Makefile targets that run remote commands:

```makefile
REMOTE_CMD = ssh $(REMOTE_HOST) 'source ~/.zshrc 2>/dev/null; $(1)'

remote-status:         ## Check remote dev server status
	$(call REMOTE_CMD,curl --noproxy localhost -sf http://localhost:3010/api/health && echo "OK" || echo "FAIL")
```

### 5. End-to-End Workflow

#### First-time setup (remote machine)

```bash
# 1. Clone repo and install dependencies
ssh <tailscale-ip>
cd /path/to/project
git clone git@github.com:user/repo.git && cd repo
pnpm install  # Add --registry https://registry.npmmirror.com if in China

# 2. Copy .env from local machine (run on local)
scp .env <tailscale-ip>:/path/to/project/repo/.env

# 3. Start Docker infrastructure
make up && make status

# 4. Run database migrations
bun run db:migrate

# 5. Start dev server
bun run dev
```

#### Daily workflow (local machine)

```bash
# 1. Start tunnel
make tunnel-bg

# 2. Open browser
open http://localhost:3010

# 3. Auth, coding, testing — everything works as if local

# 4. When done, kill tunnel
pkill -f 'autossh.*<tailscale-ip>'
```

#### Why this works

```
Browser → localhost:3010 → SSH tunnel → Remote localhost:3010 → Dev server
                                     ↓
                              Auth redirects to localhost:3010
                                     ↓
                              Browser follows redirect → same tunnel → works
```

The key insight: `APP_URL=http://localhost:3010` in `.env` is correct for **both** local and remote development. The SSH tunnel makes the remote server's localhost accessible as the local machine's localhost. Auth callback redirects to `localhost:3010` always resolve correctly.

### 6. Checklist

Before starting remote development, verify:

- [ ] Tailscale connected: `tailscale status`
- [ ] SSH works: `ssh <tailscale-ip> 'echo ok'`
- [ ] Proxy tool configured: `[Rule]` has `IP-CIDR,100.64.0.0/10,DIRECT`
- [ ] `skip-proxy` includes `100.64.0.0/10`
- [ ] `tun-excluded-routes` does NOT include `100.64.0.0/10`
- [ ] `NO_PROXY` includes `.ts.net,100.64.0.0/10`
- [ ] `autossh` installed: `which autossh`
- [ ] Makefile curl commands have `--noproxy localhost`
- [ ] Remote dev server running: `ssh <ip> 'source ~/.zshrc 2>/dev/null; curl --noproxy localhost -sf http://localhost:3010/'`
- [ ] Tunnel works: `make tunnel-bg && curl -sf http://localhost:3010/`

## References

- [references/proxy_node_chain_throughput.md](references/proxy_node_chain_throughput.md) — single-hop and chained proxy capacity diagnosis, serial node comparison, real-client verification, and full-workload replay
- [references/node-liveness-verification.md](references/node-liveness-verification.md) — data-plane url-test as the only liveness verdict; verifying any node's recovery without touching the user's active channel (mihomo delay API, control-group calibration, measured pitfalls)
- [references/proxy_conflict_reference.md](references/proxy_conflict_reference.md) — Per-tool configuration (Shadowrocket, Clash, Surge), NO_PROXY syntax, SSH ProxyCommand, and conflict architecture
- [references/windows_host_tun_wsl_cascade.md](references/windows_host_tun_wsl_cascade.md) — Windows host TUN outage cascading into WSL and its Tailscale: event-log timeline forensics, WSL→Windows interop pitfalls, dual-tailscaled disambiguation, prevention
- [references/controlmaster_path_flap_freeze.md](references/controlmaster_path_flap_freeze.md) — shared OpenSSH `ControlMaster` head-of-line freeze under Tailscale path flapping, resolved-IP `ssh -G` matching, bounded keepalives, and non-disruptive `ssh -O stop` master rotation
- [references/provider_account_suspension.md](references/provider_account_suspension.md) — provider account/quota suspension triage: TLS `unrecognized name` with live subscriptions, HTTP 200 plain-text / Base64-decode subscription errors, timezone-converted reset checks, and keeping suspended `proxy-providers` as auto-refresh fallbacks
- [references/android_tailscale_proxy_coexistence.md](references/android_tailscale_proxy_coexistence.md) — unrooted Android single-`VpnService` Tailscale + proxy coexistence via built-in `tsnet` clients, `HttpProxy` disablement, per-app allowlist UID invariants, and 4-leg ADB verification
