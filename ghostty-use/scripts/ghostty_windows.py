"""Ghostty window/tab structure and native actions via the scripting dictionary.

Captures the app's window -> tab -> terminal-surface tree with each surface's
TTY device, PID, working directory and auto/override titles, then joins tab
TTYs to snapshot sessions by TTY basename. Read-only and best-effort: any
failure returns {"captured": False, "reason": ...} so the snapshot path
never breaks on hosts without Ghostty AppleScript support.
"""

import math
import os
import re
import subprocess
from urllib.parse import unquote

OSASCRIPT = "osascript"

_RESTORE_TAB_APPLESCRIPT = """
on run argv
  set restoreLine to item 1 of argv
  set expectedWindow to item 2 of argv
  set expectedTab to item 3 of argv
  set restoreCwd to item 4 of argv
  set createWindow to (item 5 of argv is "new-window")
  set tabTitle to item 6 of argv
  set terminalTitle to item 7 of argv
  tell application "Ghostty"
    if restoreLine is "" then
      set cfg to new surface configuration from {initial working directory:restoreCwd}
    else if restoreCwd is "" then
      set cfg to {initial input:(restoreLine & linefeed)}
    else
      set cfg to new surface configuration from {initial working directory:restoreCwd, initial input:(restoreLine & linefeed)}
    end if
    if createWindow then
      set w to new window with configuration cfg
      set t to selected tab of w
    else if (count of windows) is 0 then
      if expectedWindow is not "" or expectedTab is not "" then error "Restore window was closed"
      set w to new window with configuration cfg
      set t to selected tab of w
    else
      set w to front window
      if expectedWindow is not "" and (id of w) is not expectedWindow then error "Restore window or tab selection changed"
      if expectedTab is not "" and (id of selected tab of w) is not expectedTab then error "Restore window or tab selection changed"
      set t to new tab in w with configuration cfg
    end if
    set surfaceTTY to ""
    repeat 20 times
      try
        set surfaceTTY to tty of focused terminal of t
        if surfaceTTY starts with "/dev/" then exit repeat
      end try
      delay 0.05
    end repeat
    -- A title failure must not hide the binding for a tab that already started.
    try
      if tabTitle is not "" then set name override of t to tabTitle
      if terminalTitle is not "" then set name override of focused terminal of t to terminalTitle
    end try
    return (id of w) & linefeed & (id of t) & linefeed & surfaceTTY
  end tell
end run
"""


def supports_native_restore(timeout=8):
    """Check the running app version before using the Ghostty 1.4 scripting API."""
    result = subprocess.run([OSASCRIPT, "-e", 'tell application "Ghostty" to get version'],
                            capture_output=True, text=True, timeout=timeout)
    if result.returncode:
        raise ValueError(_applescript_error(result, "Ghostty version unavailable"))
    version = re.match(r"^(\d+)\.(\d+)(?:[.\s-]|$)", result.stdout.strip())
    if version is None:
        raise ValueError("Ghostty returned an unrecognized version")
    return tuple(map(int, version.groups())) >= (1, 4)


def open_restore_tab(command, *, cwd="", window_id="", selected_tab_id="", timeout=12,
                     new_window=False, tab_title="", terminal_title=""):
    """Open a native tab with startup input, returning the exact tab and TTY."""
    if new_window and (window_id or selected_tab_id):
        raise ValueError("new window cannot target an existing window or tab")
    result = subprocess.run(
        [OSASCRIPT, "-e", _RESTORE_TAB_APPLESCRIPT, "--", command, window_id, selected_tab_id,
         cwd, "new-window" if new_window else "", tab_title, terminal_title],
        capture_output=True, text=True, timeout=timeout,
    )
    if result.returncode:
        raise ValueError(_applescript_error(result, "native tab creation failed"))
    fields = result.stdout.strip().splitlines()
    if (len(fields) != 3 or not all(fields[:2]) or not fields[2].startswith("/dev/")
            or (window_id and fields[0] != window_id)):
        raise ValueError("native tab creation returned no usable tab/TTY binding")
    return tuple(fields)


def front_tab_id(timeout=8):
    """Read only the current front tab, without enumerating other windows."""
    script = """
if application "Ghostty" is not running then return ""
tell application "Ghostty"
  if (count of windows) is 0 then return ""
  return id of selected tab of front window
end tell
"""
    try:
        result = subprocess.run([OSASCRIPT, "-e", script], capture_output=True,
                                text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError, UnicodeDecodeError):
        return None
    selected = result.stdout.strip()
    return selected if result.returncode == 0 and selected else None


def capture_window_ids(timeout=8):
    """Read stable native window IDs, including an empty list when Ghostty is absent."""
    script = """
if application "Ghostty" is not running then return ""
tell application "Ghostty" to set windowIDs to id of every window
set AppleScript's text item delimiters to linefeed
return windowIDs as text
"""
    result = subprocess.run([OSASCRIPT, "-e", script], capture_output=True, text=True, timeout=timeout)
    if result.returncode:
        raise ValueError(_applescript_error(result, "Ghostty window ID capture failed"))
    return set(result.stdout.splitlines()) - {""}

_WINDOW_STRUCTURE_APPLESCRIPT = """
on run
  set tabCh to character id 9
  set nl to linefeed
  set out to "GHOSTTY-LAYOUT-2" & nl
  tell application "Ghostty"
    repeat with w in (get windows)
      set wp to (get properties of w)
      set wid to id of wp
      set out to out & "WINDOW" & tabCh & wid & tabCh & my fieldText(name of wp) & nl
      repeat with t in (get tabs of w)
        set tp to (get properties of t)
        set tid to id of tp
        set out to out & "TAB" & tabCh & wid & tabCh & tid & tabCh & (index of tp) & tabCh & (selected of tp) & tabCh & my fieldText(name override of tp) & tabCh & my fieldText(name of tp) & nl
        repeat with tm in (get terminals of t)
          set mp to (get properties of tm)
          set out to out & "TERM" & tabCh & tid & tabCh & (id of mp) & tabCh & (tty of mp) & tabCh & (pid of mp) & tabCh & my fieldText(working directory of mp) & tabCh & my fieldText(name override of mp) & tabCh & my fieldText(name of mp) & nl
        end repeat
      end repeat
    end repeat
  end tell
  return out
end run

on fieldText(value)
  if value is missing value then return ""
  set value to my replaceText(value as text, "%", "%25")
  set value to my replaceText(value, tab, "%09")
  set value to my replaceText(value, linefeed, "%0A")
  return my replaceText(value, return, "%0D")
end fieldText

on replaceText(value, needle, replacement)
  set savedDelimiters to AppleScript's text item delimiters
  set AppleScript's text item delimiters to needle
  set chunks to text items of value
  set AppleScript's text item delimiters to replacement
  set resultText to chunks as text
  set AppleScript's text item delimiters to savedDelimiters
  return resultText
end replaceText
"""

_TERMINAL_COMMAND_APPLESCRIPT = """
on run argv
  set targetID to item 1 of argv
  set expectedTTY to item 6 of argv
  set expectedPID to item 7 of argv
  set submitPresses to (item 3 of argv) as integer
  set preDelay to ((item 4 of argv) as integer) / 1000
  set postDelay to ((item 5 of argv) as integer) / 1000
  set separator to character id 30
  if application "Ghostty" is not running then error "Ghostty is not running"
  tell application "Ghostty"
    set matchingTerminals to every terminal whose id is targetID
    if (count of matchingTerminals) is not 1 then error "Terminal ID is missing or ambiguous"
    set t to item 1 of matchingTerminals
    set beforeTitle to name of t
    set beforeTTY to tty of t
    set beforePID to (pid of t) as text
    if (expectedTTY is not "" and beforeTTY is not expectedTTY) or ¬
      (expectedPID is not "" and beforePID is not expectedPID) then error "Terminal binding changed"
    input text (item 2 of argv) to t
    delay preDelay
    repeat submitPresses times
      if (tty of t) is not beforeTTY or ((pid of t) as text) is not beforePID then error "Terminal binding changed during submission"
      send key "enter" to t
      delay postDelay
    end repeat
    set afterTitle to ""
    set afterTTY to ""
    set afterPID to ""
    try
      set afterTitle to name of t
      set afterTTY to tty of t
      set afterPID to (pid of t) as text
    end try
  end tell
  return targetID & separator & beforeTTY & separator & beforePID & separator & beforeTitle & separator & afterTTY & separator & afterPID & separator & afterTitle
end run
"""


def send_terminal_command(terminal_id, text, *, submit_presses=2, pre_submit_delay=0.25,
                          post_submit_delay=0.35, timeout=15, expected_tty=None,
                          expected_pid=None):
    """Send one line to an exact native surface and return its input receipt."""
    for name, value in (("terminal_id", terminal_id), ("text", text)):
        if not value.strip() or any(char in value for char in "\x00\r\n"):
            raise ValueError(f"{name} must be a nonempty single line")
    if type(submit_presses) is not int or submit_presses < 1:
        raise ValueError("submit_presses must be a positive integer")
    if not all(math.isfinite(delay) and delay >= 0 for delay in (pre_submit_delay, post_submit_delay)):
        raise ValueError("submit delays must be nonnegative and finite")
    argv = [OSASCRIPT, "-e", _TERMINAL_COMMAND_APPLESCRIPT, "--", terminal_id, text,
            str(submit_presses), str(round(pre_submit_delay * 1000)), str(round(post_submit_delay * 1000)),
            expected_tty or "", str(expected_pid) if expected_pid is not None else ""]
    receipt = {"terminal_id": terminal_id, "returncode": None, "reason": None,
               "before": None, "after": None}
    try:
        completed = subprocess.run(argv, capture_output=True, encoding="utf-8",
                                   errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        receipt["reason"] = "osascript timed out; input may have been partially delivered"
        return receipt
    except OSError as error:
        receipt["reason"] = f"osascript failed: {error}"
        return receipt
    receipt["returncode"] = completed.returncode
    if completed.returncode:
        receipt["reason"] = _applescript_error(completed, "native terminal input failed")
        return receipt

    fields = completed.stdout.removesuffix("\n").split("\x1e")
    if len(fields) != 7 or fields[0] != terminal_id:
        receipt["reason"] = "native input returned no usable surface metadata"
        return receipt
    _, before_tty, before_pid, before_title, after_tty, after_pid, after_title = fields
    receipt["before"] = {"tty": before_tty, "pid": _to_int(before_pid), "title": before_title}
    if after_tty:
        receipt["after"] = {"tty": after_tty, "pid": _to_int(after_pid), "title": after_title}
    return receipt


def _to_int(value, default=None):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default

def parse_window_structure(text):
    """Parse WINDOW/TAB/TERM tab-separated lines into the manifest windows block."""
    windows, tabs, terms = [], {}, {}
    marker = "GHOSTTY-LAYOUT-2\n"
    escaped = text.startswith(marker)
    lines = text.removeprefix(marker).split('\n') if escaped else text.splitlines()
    for line in lines:
        parts = line.split("\t")
        if escaped:
            parts = [unquote(field) for field in parts]
        kind = parts[0] if parts else ""
        if kind == "WINDOW" and len(parts) >= 3:
            windows.append({"id": parts[1], "name": parts[2]})
        elif kind == "TAB" and len(parts) >= 7:
            tabs[parts[2]] = {"window": parts[1], "tab_id": parts[2],
                              "index": _to_int(parts[3], 0),
                              "selected": parts[4] == "true",
                              "title_override": parts[5], "title": parts[6]}
        elif kind == "TERM" and len(parts) >= 8:
            terms.setdefault(parts[1], []).append(
                {"terminal_id": parts[2], "tty": parts[3], "pid": parts[4],
                 "cwd": parts[5], "title_override": parts[6], "title": parts[7]})
    by_window = {}
    for tid in sorted(tabs, key=lambda k: tabs[k]["index"]):
        by_window.setdefault(tabs[tid]["window"], []).append(dict(tabs[tid], terminals=terms.get(tid, [])))
    return {"windows": [dict(w, tabs=by_window.get(w["id"], [])) for w in windows],
            "coverage": {"tabs": len(tabs), "terminals": sum(len(v) for v in terms.values())}}

def capture_window_structure(timeout=30, *, running_only=False):
    """Run the capture AppleScript; degrade to captured=False on any failure.

    ``timeout`` bounds the osascript call; supervised callers pass their
    remaining observation budget so a slow capture degrades instead of
    exceeding the supervisor kill window.
    """
    script = _WINDOW_STRUCTURE_APPLESCRIPT
    if running_only:
        script = script.replace("on run\n", 'on run\n  if application "Ghostty" is not running then error "Ghostty is not running"\n', 1)
    try:
        result = subprocess.run([OSASCRIPT, "-e", script],
                                capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError, UnicodeDecodeError) as error:
        return {"captured": False, "reason": f"osascript failed: {error}"}
    if result.returncode != 0:
        lines = (result.stderr or result.stdout or "").strip().splitlines()
        reason = lines[-1][:200] if lines else "no output"
        return {"captured": False, "reason": f"osascript rc={result.returncode}: {reason}"}
    try:
        block = parse_window_structure(result.stdout)
    except Exception as error:  # defensive: capture must never break snapshot
        return {"captured": False, "reason": f"parse failed: {error}"}
    block["captured"] = True
    block["capture_channel"] = "ghostty-applescript-dictionary"
    return block

def join_windows_to_sessions(windows, sessions):
    """Attach session anchors to captured terminals by TTY basename.

    Mutates ``windows`` in place and is not idempotent (repeat calls grow
    ``unmapped_tab_ttys``); call once per parsed capture.

    unmapped_tab_ttys: captured surfaces without a session match by TTY.
    sessions_without_tab: session TTYs absent from the captured surfaces.
    """
    tty_to_session = {}
    for entry in sessions:
        tty = os.path.basename(str(entry.get("tty") or ""))
        if tty:
            tty_to_session[tty] = entry
    matched, unmapped = 0, []
    tab_ttys = set()
    for window in windows["windows"]:
        for tab in window["tabs"]:
            for term in tab["terminals"]:
                tty = os.path.basename(term.get("tty") or "")
                tab_ttys.add(tty)
                entry = tty_to_session.get(tty)
                term["session"] = ({"sid": entry.get("sid"), "tool": entry.get("tool"),
                                    "profile": entry.get("profile"), "status": entry.get("status")}
                                   if entry else None)
                if entry:
                    matched += 1
                else:
                    unmapped.append(term.get("tty") or "(no-tty terminal)")
    windows["coverage"].update({
        "sessions_matched": matched,
        "unmapped_tab_ttys": unmapped,
        "sessions_without_tab": sorted(tty for tty in set(tty_to_session) - tab_ttys),
    })
    return windows


def ordinary_terminal_cwds(inventory):
    """Return working directories recorded for surfaces outside the AI inventory."""
    return {os.path.basename(row['tty']): row['cwd'] for row in inventory
            if row.get('kind') == 'other' and row.get('tty') and row.get('cwd')}


def canonical_layout(windows, inventory=()):
    """Return the change-only layout projection, or None when capture is unknown.

    Window/tab IDs, TTYs, PIDs, automatic titles and selection are deliberately
    excluded. Compare mapped sessions and recorded ordinary surfaces in tab order.
    """
    if not isinstance(windows, dict) or not windows.get("captured"):
        return None
    shells = ordinary_terminal_cwds(inventory)
    rows = []
    try:
        for window_index, window in enumerate(windows["windows"], 1):
            for tab in window["tabs"]:
                sids = [(term.get("session") or {}).get("sid") for term in tab["terminals"]]
                sids = [sid for sid in sids if isinstance(sid, str) and sid]
                cwd = [shells[tty] for term in tab["terminals"]
                       if (tty := os.path.basename(term.get('tty') or '')) in shells
                       and not term.get('session')]
                if not sids and not cwd:
                    continue
                title = tab.get("title_override") or ""
                if not isinstance(title, str):
                    raise ValueError("tab title override must be text")
                row = {"window": window_index, "tab": int(tab["index"]),
                       "sessions": sids, "title_override": title}
                if cwd:
                    row['ordinary_cwds'] = cwd
                surface_titles = [term.get('title_override') or '' for term in tab['terminals']]
                if any(surface_titles):
                    row['terminal_title_overrides'] = surface_titles
                rows.append(row)
    except (KeyError, TypeError, AttributeError) as error:
        raise ValueError("invalid captured window layout") from error
    return rows


def recorded_single_window_layout(windows, selected=None):
    """Project selected sessions onto a single window with one terminal per tab."""
    if not isinstance(windows, dict) or not windows.get("captured"):
        return None
    try:
        order, titles = [], {}
        target_window = None
        for window in windows["windows"]:
            for tab in sorted(window["tabs"], key=lambda row: row["index"]):
                terminals = tab["terminals"]
                sids = [(term.get("session") or {}).get("sid") for term in terminals]
                targets = [sid for sid in sids if isinstance(sid, str) and sid
                           and (selected is None or sid in selected)]
                if not targets:
                    continue
                if target_window is not None and target_window is not window:
                    return None
                if len(terminals) != 1 or len(targets) != 1 or targets[0] in order:
                    return None
                target_window = window
                sid = targets[0]
                order.append(sid)
                title = tab.get("title_override") or ""
                if not isinstance(title, str):
                    return None
                if title:
                    titles[sid] = title
        return {"order": order, "titles": titles, "window": target_window} if order else None
    except (KeyError, TypeError, AttributeError):
        return None


def _applescript_quote(value):
    return '"' + value.replace('\\', '\\\\').replace('"', '\\"').replace('\n', '\\n').replace('\r', '\\r') + '"'


def _applescript_error(result, fallback):
    lines = (result.stderr or result.stdout or "").strip().splitlines()
    return lines[-1][:300] if lines else fallback


def apply_tab_title_overrides(windows, titles, timeout=15):
    """Write custom titles to current tabs selected by joined SID, never by index."""
    assignments, seen, ambiguous = [], set(), set()
    for window in windows.get("windows", []):
        for tab in window.get("tabs", []):
            sids = [(term.get("session") or {}).get("sid") for term in tab.get("terminals", [])]
            sids = [sid for sid in sids if sid in titles]
            if len(sids) > 1 or (sids and sids[0] in seen):
                ambiguous.update(sids)
                continue
            if sids:
                seen.add(sids[0])
                assignments.append((tab["tab_id"], sids[0], titles[sids[0]]))
    result = {"applied": 0, "missing": sorted(set(titles) - seen - ambiguous),
              "ambiguous": sorted(ambiguous), "error": None}
    if ambiguous:
        result["error"] = "ambiguous current tab/session mapping"
        return result
    if not assignments:
        return result
    lines = ['tell application "Ghostty"', "  repeat with w in windows",
             "    repeat with t in tabs of w", "      set tid to id of t"]
    for tab_id, _, title in assignments:
        lines.append(f"      if tid is {_applescript_quote(tab_id)} then set name override of t to {_applescript_quote(title)}")
    lines += ["    end repeat", "  end repeat", "end tell"]
    try:
        completed = subprocess.run([OSASCRIPT, "-e", "\n".join(lines)],
                                   capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError, UnicodeDecodeError) as error:
        result["error"] = f"osascript failed: {error}"
        return result
    if completed.returncode:
        result["error"] = _applescript_error(completed, "title override failed")
        return result
    result["applied"] = len(assignments)
    return result


def apply_recorded_tab_order(windows, order, timeout=15):
    """Move selected existing tabs into recorded order without moving other tabs.

    Emits only nonpositive ``move_tab`` deltas: Ghostty 1.4 misreads every
    positive ``move_tab:+N`` delta as "move the tab to the end" while still
    returning success (verified 2026-12-16 on Ghostty 1.4.0), so a plan with
    positive deltas corrupts the order without any osascript error. Each step
    selects its own tab before moving, because the action applies to the
    currently focused tab regardless of the AppleScript target.
    """
    result = {"applied": 0, "missing": [], "error": None}
    try:
        if len(set(order)) != len(order):
            result["error"] = "recorded order contains duplicate session IDs"
            return result
        selected = set(order)
        layout = recorded_single_window_layout(windows, selected)
        if layout is None:
            result["error"] = "current order targets are missing or span an unsupported layout"
            result["missing"] = [sid for sid in order if not any(
                (term.get("session") or {}).get("sid") == sid
                for window in windows["windows"] for tab in window["tabs"] for term in tab["terminals"])]
            return result
        tabs = sorted(layout["window"]["tabs"], key=lambda row: row["index"])
        by_sid, sid_rows = {}, []
        for tab in tabs:
            sids = [(term.get("session") or {}).get("sid") for term in tab.get("terminals", [])]
            sids = [sid for sid in sids if isinstance(sid, str) and sid in selected]
            sid = sids[0] if sids else None
            sid_rows.append(sid)
            if sid in selected:
                if sid in by_sid:
                    result["error"] = "duplicate current tab/session mapping"
                    return result
                by_sid[sid] = tab
        missing = sorted(selected - set(by_sid))
        if missing:
            result["missing"] = missing
            result["error"] = "current order targets are missing"
            return result
        slots = [index for index, sid in enumerate(sid_rows) if sid in selected]
        if len(slots) != len(order):
            result["error"] = "current order mapping is not unambiguous"
            return result
        current = [tab["tab_id"] for tab in tabs]
        if len(set(current)) != len(current):
            result["error"] = "duplicate native tab IDs"
            return result
        target_ids = {tab["tab_id"] for tab in by_sid.values()}
        # Selection sort by left moves only. Pulling order[k] left onto the
        # k-th selected slot reproduces any recorded relative order while
        # keeping bystander tabs out of the operations entirely, and it can
        # never emit a positive delta that Ghostty 1.4 executes as "move to
        # the end".
        operations = []
        for k, sid in enumerate(order):
            tid = by_sid[sid]["tab_id"]
            slot = [index for index, row in enumerate(current)
                    if row in target_ids][k]
            p = current.index(tid)
            if p == slot:
                continue
            operations.append((tid, -(p - slot)))
            current.insert(slot, current.pop(p))
    except (KeyError, TypeError, AttributeError, ValueError) as error:
        result["error"] = f"invalid current window layout: {error}"
        return result
    if not operations:
        return result
    # Ghostty 1.4 applies `move_tab` to the currently focused tab regardless
    # of the AppleScript target, and every positive delta lands the tab at
    # the end of the window, so each plan step must select its own tab first
    # and then send one nonpositive delta in a dedicated osascript
    # (verified 2026-12-16 on Ghostty 1.4.0).
    for tab_id, delta in operations:
        selection = select_tab(tab_id, timeout=timeout)
        if not selection.get("selected"):
            result["error"] = f"select before move failed: {selection.get('reason', 'unknown')}"
            return result
        lines = ['tell application "Ghostty"',
                 "  repeat with w in windows", "    repeat with t in tabs of w",
                 f"      if id of t is {_applescript_quote(tab_id)} then",
                 f"        set action_result to perform action {_applescript_quote('move_tab:' + str(delta))} on (focused terminal of t)",
                 '        if action_result is false then error "move_tab rejected"',
                 "      end if", "    end repeat", "  end repeat", "end tell"]
        try:
            completed = subprocess.run([OSASCRIPT, "-e", "\n".join(lines)],
                                       capture_output=True, text=True, timeout=timeout)
        except (OSError, subprocess.SubprocessError, UnicodeDecodeError) as error:
            result["error"] = f"osascript failed: {error}"
            return result
        if completed.returncode:
            result["error"] = _applescript_error(completed, "native tab movement failed")
            return result
    result["applied"] = len(operations)
    return result


# Ghostty's AppleScript dictionary has no single-event compare-and-select.
# Resolve the target before the final checks to minimize the IPC window.
_SELECT_TAB_APPLESCRIPT = """
on run argv
  set targetTab to item 1 of argv
  set expectedWindow to item 2 of argv
  set expectedTab to item 3 of argv
  tell application "Ghostty"
    if expectedWindow is not "" or expectedTab is not "" then
      if (count of windows) is 0 then return "changed"
    end if
    if expectedWindow is not "" then
      set searchWindow to front window
      if (id of searchWindow) is not expectedWindow then return "changed"
      set searchWindows to {searchWindow}
    else
      set searchWindows to windows
    end if
    set targetRef to missing value
    repeat with w in searchWindows
      repeat with t in tabs of w
        if id of t is targetTab then
          set targetRef to contents of t
          exit repeat
        end if
      end repeat
      if targetRef is not missing value then exit repeat
    end repeat
    if targetRef is missing value then return "missing"
    if expectedWindow is not "" or expectedTab is not "" then
      if (count of windows) is 0 then return "changed"
      if expectedWindow is not "" then
        if (id of front window) is not expectedWindow then return "changed"
      end if
      if expectedTab is not "" then
        if (id of selected tab of front window) is not expectedTab then return "changed"
      end if
    end if
    select tab targetRef
    return "selected"
  end tell
end run
"""


def select_tab(tab_id, timeout=15, *, expected_window_id="", expected_selected_tab_id=""):
    """Select a tab by ID, optionally binding the action to the current selection."""
    argv = [OSASCRIPT, "-e", _SELECT_TAB_APPLESCRIPT, "--", tab_id,
            expected_window_id, expected_selected_tab_id]
    try:
        completed = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError, UnicodeDecodeError) as error:
        return {"selected": False, "unchanged": False, "reason": f"osascript failed: {error}"}
    if completed.returncode:
        return {"selected": False, "unchanged": False,
                "reason": _applescript_error(completed, "select tab failed")}
    status = completed.stdout.strip().lower()
    if status in ("selected", "true"):
        return {"selected": True, "unchanged": False, "reason": None}
    if status == "changed":
        return {"selected": False, "unchanged": True, "reason": "selection changed before focus return"}
    return {"selected": False, "unchanged": False, "reason": "tab id not found"}
