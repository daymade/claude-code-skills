# Shared OpenSSH `ControlMaster` Head-of-Line Freeze on Tailscale Path Flapping

Use this playbook when multiple unrelated `tailscale ssh` or `ssh` commands to the
same peer — including a trivial `echo ALIVE` probe — stall together for ~4–5 minutes
and then all burst back in the same second, while `tailscale ping` stays responsive
and fresh non-multiplexed SSH succeeds immediately.

## Root Cause

`tailscale ssh` delegates to the local `/usr/bin/ssh` binary, resolving the peer's
MagicDNS hostname to its Tailscale IP (`<tailscale-ip>`) before invoking `ssh`.
As a result, `~/.ssh/config` `Host` blocks matching `<tailscale-ip>` apply even when
you type a MagicDNS name.

When that matching block enables `ControlMaster auto` (with or without `ControlPersist`)
but omits `ServerAliveInterval` / `ServerAliveCountMax` (defaulting to `0`, disabled):

1. A Tailscale path flap (for example, between two LAN interfaces, a peer relay, and
   DERP) can drop or blackhole in-flight TCP packets on the single underlying connection
   held by the shared `[mux]` master process.
2. Every multiplexed SSH command sharing that socket suffers head-of-line blocking until
   the OS TCP retransmission timer expires (~4–5 minutes) or the original path recovers.
3. Because even `tailscale ssh <host> 'echo ALIVE'` reuses the wedged `[mux]` socket,
   the transport stall masquerades as a hung remote host, WSL instance, or GUI driver.

## Step 1: Isolate Mux Freeze vs. Remote Hang (Read-Only)

Run these three probes against the peer's **resolved Tailscale IP** (not only its
MagicDNS hostname, because `tailscale ssh` matches `~/.ssh/config` by resolved IP):

```bash
# 1. Inspect effective SSH multiplexing and keepalive settings on the resolved IP
ssh -G <user>@<tailscale-ip> | grep -iE '^(control|serveralive|connecttimeout)'

# 2. Check whether a shared ControlMaster master process is currently active
ssh -O check <user>@<tailscale-ip>

# 3. Bypass ControlMaster completely and compare latency with tailscale ping
ssh -o ControlMaster=no -o ControlPath=none -o ConnectTimeout=8 \
  <user>@<tailscale-ip> 'echo ALIVE; date'
tailscale ping -c 5 <tailscale-ip>
```

**Interpretation**:
- If `ssh -o ControlMaster=no` returns in `<1s` while normal `tailscale ssh` hangs,
  the peer is healthy and the shared `[mux]` socket is wedged.
- On Linux/WSL targets, cross-check `journalctl -u tailscaled` session start vs.
  `Session complete` timestamps against client elapsed time: remote commands that
  finished in ~1s (or arrived only at the burst timestamp) confirm a client-side mux
  stall rather than remote execution latency.
- Also check `ssh -G <user>@<magicdns-name>` vs. `ssh -G <user>@<tailscale-ip>`: if
  only the IP matches a `ControlMaster auto` block, inspecting only the MagicDNS name
  will hide the active mux configuration.

## Step 2: Bound Keepalives in `~/.ssh/config`

Back up `~/.ssh/config` first, then add bounded keepalive and connect-timeout directives
to any `ControlMaster auto` block covering Tailscale peers:

```sshconfig
Host <tailscale-ip>
    ControlMaster auto
    ControlPath ~/.ssh/cm-%r@%h:%p
    ControlPersist 600
    ConnectTimeout 10
    ServerAliveInterval 15
    ServerAliveCountMax 3
```

With `ServerAliveInterval 15` and `ServerAliveCountMax 3`, a dead path fails over in
at most ~45 seconds instead of freezing multiplexed commands for 4–5 minutes.

## Step 3: Gracefully Rotate the Live `[mux]` Master (Critical Trap)

**Do not stop after verifying `ssh -G`.** Editing `~/.ssh/config` immediately changes
`ssh -G` output, **but an already-running OpenSSH `[mux]` master process keeps the
options it started with** (`ServerAliveInterval 0`) until it exits.

**Do not `kill` the `[mux]` PID** when sibling terminals or background jobs may be
sharing that socket — killing the master tears down every active multiplexed channel.

Instead, gracefully retire the old master with `-O stop`:

```bash
# Record the old master PID
ssh -O check <user>@<tailscale-ip>

# Stop accepting new multiplexed channels while letting existing sessions finish cleanly
ssh -O stop <user>@<tailscale-ip>

# Trigger a fresh mux master with the updated keepalive settings
ssh <user>@<tailscale-ip> 'echo NEW_MUX_OK'

# Verify a NEW master PID is now serving the control socket
ssh -O check <user>@<tailscale-ip>
```

**Acceptance**:
1. `ssh -G <user>@<tailscale-ip>` reports `connecttimeout 10`, `serveraliveinterval 15`,
   and `serveralivecountmax 3`.
2. `ssh -O check <user>@<tailscale-ip>` reports a **different** master PID than before
   `ssh -O stop`, with zero disruption to previously active sibling sessions.
