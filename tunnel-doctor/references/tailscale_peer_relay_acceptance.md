# Bind Peer Relay acceptance to the actual path

Use when testing a named Tailscale Peer Relay or interpreting a network speed
claim. Keep the user's selected candidates and protocol requirements. This
recipe grants no authority to change ACLs, credentials, relay settings, routing,
or an active daemon. Keep machine addresses in the owning deployment inventory.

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

1. Capture the installed Tailscale version and exact peer identity. Inspect
   `tailscale status` for that peer and, when authorized, `tailscale ping <peer>`.
   Bind the output to the test's time window; an initial probe can use a different
   path from a later transfer.
2. Run the approved representative operation through its normal entry. For a
   read-only SSH transfer, retain authentication/host-key success, the selected
   content hash, verified bytes and monotonic start/end times. Ping alone is not
   application acceptance.
3. Observe transport during that operation and correlate both endpoints with
   the selected relay's available logs, counters or bounded packet evidence.
   Match endpoint, direction and window; unrelated relay traffic is not proof.
   Do not invent an unavailable counter or diagnostic flag. Report the narrower
   observed scope when the relay-side evidence is unavailable.
4. Preserve the complete per-peer path labels. `direct`, DERP `relay` and
   `peer-relay` are distinct; a substring match for `relay`, a tailnet address or
   relay configuration alone cannot classify the path. A path transition must
   remain visible in the result.

Tailscale prefers direct communication and can fall back through a peer relay
or DERP. An already direct business flow verifies that direct path, not the
proposed relay. To exercise fallback, use only an explicitly authorized isolated
client and its existing preparation workflow; do not disable the working
production path or enroll another node merely to obtain a relay result.

### Diagnose the live peer path

1. **Observe before probing.** Match the exact application's socket and peer to
   timestamped per-peer status and available transport evidence. Mark setup,
   intervals with application data in flight, and samples after close. Treat an
   initial relay-to-direct upgrade separately from reselection during ongoing
   traffic. Report peer-level observations when the evidence cannot identify
   the flow's path. A home DERP field, first packet or polling interval cannot
   establish how long the flow used a path. Leave unsampled intervals unknown.
   Default [`tailscale ping`](https://tailscale.com/docs/reference/ping-types)
   sends DISCO path-discovery traffic and can change the path it reports. If
   needed, use it after the passive baseline and label its result separately.
2. **Read the address at each layer.** An app can use a tailnet IPv4 address while
   its [outer transport](https://tailscale.com/compare/reviewer-guide#can-it-route-ipv4-traffic-over-ipv6)
   is direct UDP over IPv6. Verify the outer endpoint for the active flow.
   Leave public IPv4 direct reachability and remote fault attribution open.
3. **Correlate repeated mid-flow changes.** If the primary egress stays the same,
   check for short-lived local virtual interfaces, tunnel socket rebinds and
   simultaneous changes on other peers. Use event order and ownership evidence
   to separate the initiating component from the OS component that applies the
   change. Interface names, PIDs and timing alone cannot identify the initiator.
4. **Compare the same application action over comparable windows.** Match path
   changes to stalls, progress and TCP retransmissions where applicable. Even a
   direct path can carry retransmissions. Use the [performance comparison below](#keep-availability-and-performance-claims-separate)
   before claiming a speedup.

For example, relay at setup, direct during the transfer and a relay sample after
close support an initial upgrade. A direct-to-relay-to-direct sequence with data
in flight on the same connection supports mid-flow reselection. If other peers
also change near a local rebind, investigate a shared cause and keep attribution
open until the event source is tied to the rebind.

### Custom / private DERP rollout acceptance

When activating a newly added custom DERP region (`derpMap`), do not stop at
`tailscale netcheck` reporting the new region as `Nearest DERP`:

- **Already-connected peers can stay pinned to their previous Home DERP** until
  periodic re-election or a `tailscaled` restart, causing `tailscale ping` to
  keep traversing the old high-latency DERP even while `netcheck` reports single-digit
  latency to the new region.
- Verify the active home relay on the target node (`tailscale status --json`
  `.Self.Relay`) and run `tailscale ping <peer>` from an authorized client to
  confirm the observed relay label (`via DERP(<code>)`) and latency before
  declaring the rollout active. Restarting `tailscaled` on a node that joined
  before the `derpMap` save forces immediate home-DERP re-election.

The official [connection types](https://tailscale.com/docs/reference/connection-types)
and [Peer Relay observation](https://tailscale.com/docs/features/peer-relay#step-3-observe-peer-relay-traffic)
describe the labels and probes. Resolve current flags from the installed CLI
and those docs before proposing configuration changes.

## Keep availability and performance claims separate

| Evidence | Supported conclusion |
|---|---|
| Named peer-relay path plus the bound business result and relay-side correlation | That relay carried the tested operation in this window; retain byte count and duration. |
| Successful direct flow, or only a same-LAN relay test | The observed direct or LAN path worked; WAN relay availability remains untested. |
| Relay trial did not establish; only a filtered packet window is available | That trial did not establish under the observed conditions; the specific NAT/firewall cause remains unknown. |
| One SSH stream has low throughput | That workload/path was slow; it does not establish LAN or NIC capacity, nor a performance improvement. |

For a speed comparison, keep source/destination, payload, direction, concurrency,
encryption, tool and observation window comparable, and prove which path each
sample actually used. Record units and verified bytes; CPU, disk and SSH setup
can contribute to elapsed time. Without a comparable baseline, report throughput
as a sample, not an optimization. Stop once the evidence decides the next
business action; do not cycle unrelated network settings to improve a metric.

Return the bound identities, topology, observed path/transitions, business result,
timing, evidence locations and remaining gaps. Clean up only task-owned temporary
clients/rules through their original owner, and independently verify that the
pre-existing consumers still have their preserved entry and trust configuration.
