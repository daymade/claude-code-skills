# Physical display recovery while the Mac remains running

Use for an awake, reachable Mac whose intended physical screen is black. Do not
apply a display-only recovery to a machine that cannot be reached or has actually
rebooted. Establish the target and preservation constraints first.

## Minimal diagnosis

Read current time, OS version, uptime, active displays and power/lid state:

```console
date '+%F %T %Z'
sw_vers
uptime
system_profiler SPDisplaysDataType
pmset -g batt
pmset -g assertions
ioreg -r -c IOPMrootDomain -l | grep -E '"(AppleClamshellState|IOPowerManagement)"'
pgrep -x WindowServer
```

Use subprocess timeouts and keep registry output scoped to lid/power state. Record the current
WindowServer PID and start time (`ps -p <observed-pid> -o pid,lstart,etime,comm`),
never a PID copied from a prior incident. A virtual display can coexist with the
physical screen; its presence alone does not make it the culprit or authorize
removing it.

Online/awake flags establish software state only. An app-window screenshot
establishes captured rendering only, and may be an offscreen/virtual surface.
Neither proves the physical target panel emits the intended image. Never report
“fixed” solely from those signals.

## Bounded recovery sequence

Check installed `man caffeinate` and `man pmset` before using their options on an
unfamiliar version. Within a repair request, try one bounded user-active request:

```console
/usr/bin/caffeinate -u -t 5
```

Ask for the physical result when that is the remaining observation. If the panel
is still black, explain that the next action sleeps displays briefly while keeping
the system running. It can affect all active displays and can raise the existing
lock screen; preserve authentication policy. If a known presentation, GUI capture
or another operator requires uninterrupted display, coordinate before cycling.
Do not equate lack of a resource-occupancy API with a conflict.

The following performs one display-only cycle, holds idle-system sleep temporarily
and attempts wake even if the display-sleep command fails. It changes no persistent
power setting. Run only after choosing this recovery; this is not a read-only probe.

```python
import subprocess
import time

hold = subprocess.Popen(["/usr/bin/caffeinate", "-i", "-t", "20"])
try:
    if hold.poll() is not None:
        raise RuntimeError("Idle-sleep hold exited before display recovery")
    try:
        subprocess.run(
            ["/usr/bin/pmset", "displaysleepnow"],
            check=True, timeout=5,
        )
        time.sleep(2)
    finally:
        subprocess.run(
            ["/usr/bin/caffeinate", "-u", "-t", "5"],
            check=True, timeout=8,
        )
finally:
    hold_status = hold.wait(timeout=25)
    if hold_status != 0:
        raise subprocess.CalledProcessError(hold_status, hold.args)
```

`displaysleepnow` is different from `sleepnow`, which sleeps the system. Do not
substitute it. The brief idle-sleep hold does not override lid-close sleep; keep
the lid open. The wait between display sleep and wake is not a guarantee of
actual blackout duration: other input/assertions can wake the screen sooner.
A reported command error remains an error even when the finally block wakes it.
If the caller is interrupted, read current state and issue the already authorized
bounded wake if still needed; do not blindly replay the entire cycle.

## Acceptance and failed recovery

After the action, read the selected display state and independently re-read the
WindowServer PID/start time and uptime. Confirm the person sees the intended
screen. An existing authentication prompt is handled through the authorized unlock
path; do not disable authentication. Report any session restart rather than
claiming preservation from command success.

If the cycle does not restore the panel, do not loop it or escalate to killing
WindowServer/display services. Continue focused hardware/connection and current
OS evidence. Reconnect a known cable only when necessary and coordinated; leave
reboot/logout or any work-interrupting action for its applicable authorization.

## Evidence and limits

In an observed Apple Silicon macOS case after unplugging power
and a KVM display, the built-in panel remained black although it was enumerated as
main, online and awake, and an application screenshot rendered normally. A bounded
wake and changing reported brightness from about 45% to 55% did not resolve it.
After a display-only sleep/wake cycle the person confirmed the picture returned;
WindowServer PID/start time remained unchanged. The exact cause and generality to
other hardware are unestablished. Do not label this a proven KVM, backlight or
driver defect, or promise this sequence cannot fail.

On this machine the installed `brightness` CLI could not read either display,
while the private DisplayServices API could read/write the built-in brightness.
Tool failure therefore did not prove a panel failure. The brightness write was
not the observed successful recovery; avoid making it a mandatory step or adding
a private-API dependency for ordinary use.
