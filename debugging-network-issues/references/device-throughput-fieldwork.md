# Device throughput fieldwork

Use this READ-DO workflow when gathering evidence through an unfamiliar device or
local-client API, or comparing a device's wired/Wi-Fi throughput. Keep the existing streaming, CDN,
proxy and two-channel investigations in the main Skill; this reference supplies
the device-side admission and measurement checks at their point of use.

The investigator executes these checks. No bundled tool enforces endpoint
classification, experiment validity or causal attribution.

## Bind the machines and paths before probing

Record the operator, controlled host, sender, receiver, protocol, direction and
intended interfaces. Draw the control path separately from the payload path: a
remote management connection can cross the WAN while the measured transfer stays
on a LAN. Management RPC success or failure measures that control path alone.

Reuse existing authorized router/ONT/NAS inventory, credentials and access owners
before discovering another management channel. Check readiness without changing
configuration; keep unavailable access explicit and continue independent read-only
work. Device discovery does not authorize configuration changes or new credentials.

## Classify an unfamiliar endpoint before calling it

1. Read its current implementation, schema or maintained owner contract offline.
   Identify parameters, validation order, state writes and downstream effects.
   HTTP GET, a getter-like name, an RPC transport or an HTTP 400 response does not
   prove the implementation is read-only: a handler can write before validating.
2. End the discovery tool call and inspect the returned evidence. Classify the
   candidate as a verified read, a known mutation or unknown; record the basis.
   Do not print source and then send the dependent request in the same script,
   batch or uninterrupted tool sequence. The agent's decision must precede a
   separate execution call.
3. Execute verified reads within scope. Keep known, already authorized operations
   such as a documented cache refresh available under their owner's contract.
   Route a mutation through its existing authorization and recovery procedure;
   leave an unknown endpoint uncalled until its effects are established.

If an accidental request may have written state, preserve its result and inspect
the complete touched field group, including client-side configuration. Restore
only from an authoritative baseline within authorization; do not invent missing
values or borrow credentials. Reconnection or a repaired network profile cannot
prove that additional client fields recovered. Verify the original consuming
operation separately; keep unobserved recovery unknown.

## Establish the actual data plane and comparison

Read live association on the device, including BSSID, frequency/band, channel
width and available PHY/rate observations. On Linux, use the device's `iw`
link/station observations rather than a cached application label. Preserve
unavailable fields as unknown; a PHY rate is not measured payload throughput.

Bind the probe to its intended interface where supported. Correlate the client's
actual local/remote socket addresses with the receiver's peer address; use socket
or NIC byte deltas when those observations leave the interface ambiguous. Treat
source IP and an unbound default-route query as corroboration, not a standalone
verdict. A wired default route does not invalidate a wireless-bound transfer whose
two ends confirm that path.

Use the same device, receiver, direction, protocol, payload policy and measurement
budget for A/B/A, restoring A after B. Record what actually changed in association
and PHY settings, rather than calling the switch a pure band intervention when
BSSID, width, channel or negotiated rates changed too. A repeatable rate change
supports association-state dependence; it does not isolate AP, radio conditions,
driver, firmware or hardware by itself.

For a horizontal control, compare another device on the same AP and band, with
the same direction, receiver and time window. Record remaining differences such
as antenna placement, capabilities and negotiated rates. A healthy peer brackets
the scope of the symptom; a peer on a different AP/band does not establish a
device defect. Keep this control distinct from the main Skill's two independent
application stacks sharing one path: the experiments answer different questions.

Measure payload received over the observed monotonic interval. For uploads, a
sender's `size_upload` is not the receiver's count; for downloads, server socket
writes are not client reception. State direction and units, preserve return code,
stdout and stderr, and distinguish a budget-ended transfer with received payload
from a DNS, authentication or connection failure. Do not turn a failed probe's
zero bytes into a low-throughput sample.

## Recover a live LAN copy with uneven streams

Read the existing copy's receiver-side progress first, including growing
partial files. If the rate still threatens delivery, compare one bounded fresh
connection in the same direction over the verified LAN route. Keep the
existing transfer's rate and the new connection's rate tied to their observed
intervals. Two SSH streams can guide a recovery choice on that route. Use
independent stacks when the investigation needs to isolate application behavior.

In a direct LAN copy, the ongoing transfer moved about 19 MB/s shortly before a
small fresh SSH sample reached about 75 MB/s. The resumed copy later slowed
again. Two streams handling disjoint manifest batches finished the copy. The
wireless slowdown's cause remained unknown.

If a resumed copy still threatens delivery and the bounded comparison supports
trying two streams, use the original tool's resume mode. Reuse the valid
partials, assign each remaining path to one writer and keep both streams on the
verified route. Check net progress across both streams and end probing when the
actual copy is advancing acceptably. Verify the receiver against the agreed
manifest at completion.

## Budget the protected experiment and verify recovery

Before any disruptive change, resolve **tunnel-doctor** and load its
[network-change recovery contract](https://github.com/daymade/claude-code-skills/blob/main/tunnel-doctor/references/network_change_recovery.md).
It owns authorization, original-state preservation, independently armed restoration,
failure/cancellation and cleanup. If that owner or the required recovery path is
unavailable, stop before mutation and continue read-only collection.

Save the original connection UUID/profile and relevant configured band/BSSID
restrictions as well as the live association. Budget the complete synchronous
protected section: worst-case activation/association wait, every sequential
transfer, cleanup and in-window readback, plus an explicit margin. Keep the
control session, test services and target-side recovery lifetime sufficient for
that budget; a per-transfer timeout is not the experiment's total duration.

Use a monotonic deadline for elapsed checks and record the actual intervention,
sample and rollback boundaries. A checkpoint TTL or requested timeout is not a
hard wall-clock promise. If rollback enters a sample, the association differs
from the intended state, or a prerequisite fails, mark that round invalid and
stop the next round. Preserve unexpected nonzero outer results even when later
cleanup succeeds.

Label an in-region `profile_after` snapshot as pre-rollback evidence when that is
where it was taken. After rollback has independently completed, or its window
has ended and completion is confirmed, read the original profile fields, active
UUID and actual association again. A rollback message or an earlier snapshot
does not establish restoration. Resolve any mismatch before another trial, and
test the user's original application/download path before claiming recovery.

## Hand off evidence without converting intervention into history

Separate pre-intervention observations from settings introduced during diagnosis.
Use pre-intervention evidence to establish that an attribute was present in the
original failure; a later pinned BSSID or client configuration
cannot be retroactively attributed to the product. Preserve unknown provenance.

For a vendor handoff, include versions, topology, sanitized reproduction commands,
per-round actual association, receiver counts/timing, exit results and validity.
Give every load-bearing factual claim a locatable safe original inside the
handoff package; retain originals privately and provide redacted copies when
necessary. A source path that only exists on the investigator's machine is not
vendor evidence. Keep historical measurements separate from a later corrected
recipe, and state the causal boundary that the comparisons actually support.

Stop when the requested diagnosis and recovery have their necessary evidence.
If the original downloader or real-file completeness check was not rerun, state
that specific unverified result; a synthetic throughput success cannot close it.

## Wired NIC packet loss, SFP+ transceiver locks, and Linux bridge cutovers

Apply these wired L1/L2 checks when a Linux host passes small pings or SSH yet stalls on bulk TCP uploads, an SFP+ port stays `NO-CARRIER` despite a green switch link LED, or gateway connectivity fails immediately after switching a bridge uplink NIC.

- **MTU-sized payload loss hidden by 56B ping**: a degraded copper NIC, EEE negotiation bug, or bad cable can pass SSH and default 56B `ping` cleanly while dropping 25–45% of 1400B frames and stalling bulk TCP/object-store uploads. Pair small pings with `ping -c 50 -i 0.05 -s 1400 <peer>` and inspect `ethtool -S <if>`, `ethtool --show-eee <if>`, and `/sys/class/net/<if>/carrier_changes` before blaming upstream endpoints.
- **Vendor-strict SFP+ copper (`SFP-10G-T`) `RX_LOS` hardware latch**: white-label optical-emulating `SFP-10G-T` modules can forward clean LAN RX frames (`rx_bytes` rising, `0` CRC errors, activity LED blinking, peer switch LED solid green) while locking SFF-8472 A2h byte `110` bit 1 (`0x016e` = `0x02`, `RX_LOS = 1`) and byte `113` bit 6 (`0x0171` = `0x40`, `Laser rx power low alarm`). Strict NIC firmware (such as Intel X710 / `i40e`) enforces `RX_LOS` in hardware and leaves Linux in `<NO-CARRIER>` (`tx_bytes = 0`) with no software override. Diagnose with `ethtool -m <if> hex on` and `ethtool -S <if>`; resolve by swapping to a vendor-compatible transceiver or SFP+ DAC.
- **Linux L2 bridge NIC cutover MAC drift vs. router static IP-MAC binding**: moving a bridge's uplink to a different physical NIC changes the bridge MAC unless `hwaddress` is explicitly pinned. When the LAN gateway enforces a static IP-MAC binding for the original MAC, **same-LAN peers still ping cleanly while gateway traffic suffers 100% loss even though `ip neigh` shows the gateway `REACHABLE`**. Guard any remote bridge cutover by arming a host-side timed rollback (`systemd-run --on-active=60s` restoring `/etc/network/interfaces` and running `ifreload -a`) first, bringing the retiring physical NIC `DOWN` to avoid switch MAC flapping, pinning `hwaddress <original-mac>` on the bridge (or updating the router binding in lockstep), and disarming rollback only after verifying 0% loss on 1400B pings to gateway and peers plus the real consumer transfer.
- **Several clients lose upstream access through one access switch**: if several clients on the same access switch lose upstream access in the same window and at least one self-assigns an IPv4 address, check local link state and frame exchange first — a client can keep its previous IPv4 address while losing gateway reachability. Compare DHCP exchanges and, where addressing permits, gateway reachability with a healthy client on the same VLAN that bypasses the suspect uplink, and align client and switch timelines. Before intervention, check link events, speed and duplex, VLAN forwarding state, and error and drop counters at both uplink ports. After an authorized reseat, verify a fresh lease on each client that self-assigned an address, plus gateway reachability and a successful request to the original service from the affected clients. Use direct port evidence or a controlled comparison to locate a physical fault; with that evidence missing, report the suspected shared path and leave the physical fault location unknown.

## Source semantics

- [HTTP safe-method semantics](https://www.rfc-editor.org/rfc/rfc9110.html#section-9.2.1)
  define intended method semantics; inspect an unfamiliar implementation's effects.
- [Linux wireless `iw` documentation](https://wireless.docs.kernel.org/en/latest/en/users/documentation/iw.html)
  describes live link and station observations.
- [NetworkManager checkpoint API](https://networkmanager.dev/docs/api/latest/gdbus-org.freedesktop.NetworkManager.html)
  defines checkpoint and rollback interfaces; verify the target's actual recovery.
