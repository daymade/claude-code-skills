# Bind Peer Relay acceptance to the actual path

Use when testing a named Tailscale Peer Relay or interpreting a network speed
claim. Keep the user's selected candidates and protocol requirements. This
recipe grants no authority to change ACLs, credentials, relay settings, routing,
or an active daemon. Keep machine addresses and raw status or capture evidence
in the owning private inventory. Use synthetic peer identifiers in public examples.

## Bind the test before sending traffic

Record the exact source, destination and proposed relay, their observed network
locations, the approved business operation and its identity/integrity checks.
Distinguish same-LAN, cross-network and actual WAN vantage points. A cloud relay
in the configuration does not prove the tested traffic traverses it; a hotspot
does not by itself identify why SSH timed out.

Reuse the existing trusted SSH or application entry, host-key binding and
permissions. Read its effective configuration before adding per-command route
arguments. Keep SSH-gateway acceptance separate from UDP or arbitrary-protocol
acceptance when the task requires those protocols.

## Observe the business flow and its transport together

1. Follow [the live peer path procedure](#diagnose-the-live-peer-path) when
   collecting the baseline and observing the approved operation. For a
   read-only SSH transfer, retain authentication/host-key success, the selected
   content hash and verified bytes.
2. Correlate transport at both endpoints during the operation with
   the selected relay's available logs, counters or bounded packet evidence.
   Match endpoint, direction and window; unrelated relay traffic is not proof.
   Do not invent an unavailable counter or diagnostic flag. Report the narrower
   observed scope when the relay-side evidence is unavailable.

Use the [acceptance table below](#keep-availability-and-performance-claims-separate)
to decide what the operation establishes. To exercise fallback, use only an
explicitly authorized isolated client and its existing preparation workflow;
do not disable a working production path or enroll another node for the trial.

### Diagnose the live peer path

1. **Observe before probing.** Record the installed Tailscale version and the
   selected peer. Start timestamped [`tailscale status`](https://tailscale.com/docs/reference/tailscale-cli#status)
   samples and available socket, transport and application observations before
   an authorized replay through the normal entry. Set the [timing boundaries](#keep-availability-and-performance-claims-separate)
   before measuring a replay. If the flow is already live, begin with its
   available evidence. Use the app's local and remote socket endpoints and its
   session or request identity to bind the peer and mark setup, application
   data in flight and after close. Keep the full labels `direct`, DERP `relay`
   and `peer-relay`. Use the peer row as
   peer-level evidence until you can join it to the flow. A peer's `active`
   status, byte counters and home DERP field do not identify an application
   socket. Leave unsampled intervals unknown and record any probe that already
   ran before the baseline. Align timestamps across hosts before correlating events.
2. **Read the address at each layer.** Record the app socket's tailnet address
   and family separately from the observed outer endpoint and transport. A
   tailnet IPv4 socket can run over [direct UDP over IPv6](https://tailscale.com/compare/reviewer-guide#can-it-route-ipv4-traffic-over-ipv6).
   A direct IPv6 sample leaves direct public IPv4 reachability open. If the
   outer evidence covers a relay leg, identify the leg and its family.
3. **Distinguish formation from reselection.** Use flow start, progress and
   close evidence to distinguish the initial upgrade to direct from a path
   change while data is in flight on an established connection. A sample after
   close describes its own instant. It cannot retroactively classify the flow,
   establish a mid-flow fallback or fill a gap between samples.
4. **Correlate repeated mid-flow changes.** Even on unchanged primary egress,
   compare short-lived local virtual-interface events, tunnel socket rebinds
   and peer path changes in timestamp order. Check whether other peers changed
   in the same window. Treat correlated changes as a shared-path lead and
   require ownership evidence tying the initiating component to the rebind.
   An OS process that applies the change, an interface name or a PID alone
   leaves the initiator and remote fault attribution open.
5. **Use active diagnostics only in a separate window.** If more reachability
   evidence is needed and the target and probe are authorized, run it after the
   passive observation window. Default [`tailscale ping <peer>`](https://tailscale.com/docs/reference/ping-types)
   sends DISCO path-discovery traffic and can change the path it reports. Label
   probe-induced observations separately from the business flow.

| Synthetic observations | Supported reading |
|---|---|
| DERP in setup, direct once bytes move, DERP in a sample after close | Initial upgrade. The final sample cannot establish a fallback during the transfer. |
| Direct, DERP, then direct, each joined to the same established socket while data is in flight | Mid-flow reselection in the observed windows. Correlate any concurrent local rebind across peers before assigning a cause. |
| Only a direct DISCO pong after close, or an `active` peer row without socket evidence | Probe or peer evidence only. The application's path is unknown. |

Use the [bulk-copy preflight](transfer-path-preflight.md#read-only-executable-preflight)
for its own transfer admission job. Its active convergence probes and bounded
SSH sample cannot answer what path an existing application used.

### Custom / private DERP rollout acceptance

When accepting a newly added custom DERP region (`derpMap`), read the target's
reported home region first (`tailscale status --json`, `.Self.Relay` where
exposed by that version). An existing node may still show an older region even
when [`tailscale netcheck`](https://tailscale.com/docs/reference/tailscale-cli#netcheck)
reports the new region as `Nearest DERP`. For an authorized peer probe, follow
the [live peer path procedure above](#diagnose-the-live-peer-path) and record
the observed `via DERP(<code>)` and latency separately. Use the actual path
evidence when accepting a business flow. If a separate maintenance task calls
for restarting `tailscaled` to refresh selection, follow [network change
recovery](network_change_recovery.md) and read back the selected region and path.

The official [connection types](https://tailscale.com/docs/reference/connection-types)
and [Peer Relay observation](https://tailscale.com/docs/features/peer-relay#step-3-observe-peer-relay-traffic)
describe the labels and probes. Resolve current flags from the installed CLI
and those docs before proposing configuration changes.

## Keep availability and performance claims separate

| Evidence | Supported conclusion |
|---|---|
| Named peer-relay path plus the bound business result and relay-side correlation | That relay carried the operation in the correlated window. |
| Successful direct flow, or only a same-LAN relay test | The observed direct or LAN path worked; WAN relay availability remains untested. |
| Relay trial did not establish; only a filtered packet window is available | That trial did not establish under the observed conditions; the specific NAT/firewall cause remains unknown. |
| One SSH stream has low throughput | That workload/path was slow; it does not establish LAN or NIC capacity, nor a performance improvement. |

Time the same user-visible operation from the same start event to the same
completion event using a monotonic clock. Record failures or timeouts as their
own outcomes. For a transfer, record verified bytes and units. Keep
source/destination, payload, direction, concurrency, encryption, tool and
observation window comparable. Record setup and retries where present.
CPU, disk and SSH setup can contribute to elapsed time. Join progress, stalls and
TCP retransmissions where applicable to the same socket, direction and window.
Direct traffic can retransmit. Retransmissions can corroborate an impact in that
window while leaving path identity and cause open. Without comparable operations
and evidence of each path, report the measured duration or throughput as a
sample. Stop once the evidence decides the next business action.

Return the bound identities, topology, observed path/transitions, business result,
timing, evidence locations and remaining gaps. Clean up only task-owned temporary
clients/rules through their original owner, and independently verify that the
pre-existing consumers still have their preserved entry and trust configuration.
