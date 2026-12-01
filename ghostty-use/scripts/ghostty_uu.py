"""Read-only UU terminal inventory, scoped snapshots, and Ghostty migration plans."""

from collections import Counter, defaultdict
from datetime import datetime
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from ghostty_storage import atomic_bytes, atomic_manifest
from ghostty_windows import capture_window_structure


MUX = '/Applications/UURemote.app/Contents/Helpers/tmux/uuyc-mux'
PANE_FIELDS = ('session_name', 'pane_id', 'pane_pid', 'pane_tty',
               'pane_current_command', 'pane_current_path', 'window_name')


def _tty(row, field='tty'):
    return Path(str(row.get(field) or '')).name


def _read(command):
    try:
        return subprocess.check_output(command, timeout=8, stderr=subprocess.PIPE)
    except subprocess.SubprocessError as error:
        raise RuntimeError(f'UU command {Path(command[0]).name} failed: {error}') from error


def _mux(socket):
    socket = socket or Path.home() / 'Library/Application Support/UURemote/tmux.sock'
    return [MUX, '-S', str(Path(socket).expanduser().absolute())]


def _panes(mux):
    fmt = '\t'.join('#{' + field + '}' for field in PANE_FIELDS)
    panes = []
    for line in _read([*mux, 'list-panes', '-a', '-F', fmt]).decode().splitlines():
        values = line.split('\t')
        if len(values) != len(PANE_FIELDS) or any(not value for value in values):
            raise ValueError('UU returned an incomplete pane record')
        panes.append(dict(zip(PANE_FIELDS, values)))
    return sorted(panes, key=lambda row: (row['window_name'], row['pane_id']))


def _sources(panes):
    if not isinstance(panes, list) or not panes:
        raise ValueError('expected a nonempty UU pane inventory')
    result = {}
    for pane in panes:
        if not isinstance(pane, dict):
            raise ValueError('expected a UU pane object')
        tty = _tty(pane, 'pane_tty')
        name = pane.get('window_name')
        if not tty or not isinstance(name, str) or not name or tty in result:
            raise ValueError('UU pane TTY and display name must identify one source')
        result[tty] = pane
    return result


def _output_dir(args, recovery):
    if args.out_dir:
        path = Path(args.out_dir).expanduser().absolute()
        path.mkdir(mode=0o700)
        return path
    root = Path(recovery.SNAP_DIR)
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    prefix = datetime.now().strftime('uu-remote-%Y%m%d-%H%M%S-')
    return Path(tempfile.mkdtemp(dir=root, prefix=prefix))


def snapshot(args, recovery):
    cli = shutil.which('uuyc-cli') or '/usr/local/bin/uuyc-cli'
    roster = json.loads(_read([cli, 'lterm', 'list', '--json']))
    if not isinstance(roster, dict) or roster.get('success') is not True:
        raise ValueError('UU did not return a successful terminal roster')
    data = roster.get('data')
    items = data.get('items') if isinstance(data, dict) else None
    if not isinstance(items, list) or any(
            not isinstance(row, dict) or not isinstance(row.get('name'), str) or not row['name']
            for row in items):
        raise ValueError('UU roster has missing display names')
    names = {row['name'] for row in items}
    mux = _mux(args.socket)
    panes = _panes(mux)
    sources = _sources(panes)
    if names != {pane['window_name'] for pane in panes}:
        raise ValueError('UU roster and mux pane names disagree')

    live = recovery.list_sessions(scope='all-cli', preserve_duplicates=True,
                                  terminal_ttys=set(sources))
    counts = Counter(row['sid'] for row in live)
    sessions = [row for row in live if counts[row['sid']] == 1]
    unresolved = list(live.unresolved)
    unresolved.extend(dict(row, reason='same UUID on multiple UU terminals')
                      for row in live if counts[row['sid']] > 1)
    recovery.snapshot_sessions(sessions)
    texts = [_read([*mux, 'capture-pane', '-p', '-S', '-1000', '-t', pane['pane_id']])
             for pane in panes]
    if _panes(mux) != panes:
        raise RuntimeError('UU panes changed while capturing; retry with a fresh roster')
    directory = _output_dir(args, recovery)
    for index, (pane, screen) in enumerate(zip(panes, texts), 1):
        filename = f'pane-{index:02}.txt'
        atomic_bytes(directory / filename, screen, replace=False)
        pane.update(capture=filename, capture_size=len(screen),
                    capture_sha256=hashlib.sha256(screen).hexdigest())
    manifest = directory / 'restore.json'
    atomic_manifest(manifest, {
        'kind': 'uu-remote-recovery-snapshot',
        'captured_at': datetime.now().astimezone().isoformat(timespec='seconds'),
        'scope': 'UU Remote panes on this Mac, bound by pane TTY',
        'source_socket': mux[-1],
        'sessions': sessions,
        'unresolved': unresolved,
        'terminal_inventory': live.terminal_inventory,
        'window_tab_mapping': 'unknown',
        'uu_panes': panes,
    }, replace=False)
    print(json.dumps({'snapshot': str(manifest), 'panes': len(panes),
                      'sessions': len(sessions), 'unresolved': len(unresolved)}, ensure_ascii=False))
    return 0


def _destination(tree, title):
    if not tree.get('captured'):
        return None, {}
    locations = defaultdict(list)
    matches = []
    for window in tree['windows']:
        tabs = window['tabs']
        for tab in tabs:
            if (tab.get('title_override') or tab.get('title')) == title:
                matches.append(window['id'])
            for terminal in tab['terminals']:
                if _tty(terminal):
                    locations[_tty(terminal)].append(window['id'])
    if len(matches) != 1:
        raise ValueError('destination title must match exactly one existing Ghostty tab')
    return matches[0], locations


def _history(recovery, saved, lookup):
    try:
        if saved['tool'] == 'codex':
            timestamp, error = recovery.codex_liveness(saved['sid'], lookup)
        else:
            if saved.get('transcript'):
                transcript = Path(saved['transcript'])
                identity = (transcript.stem if saved['tool'] == 'claude'
                            else transcript.parent.name)
                if identity != saved['sid']:
                    return 'identity-unavailable'
            timestamp, error = recovery._entry_liveness(saved, lookup)
    except OSError:
        return 'no-file'
    if error in ('no-file', 'identity-unavailable'):
        return error
    return None if timestamp else 'no-history-events'


def _same_pane(saved, current):
    if current is None:
        return False
    fields = ('session_name', 'pane_id', 'pane_pid')
    return all(saved.get(key) and str(saved[key]) == str(current.get(key)) for key in fields)


def build_move_plan(recovery, doc, selected, live, tree, title, live_panes):
    sources = _sources(doc.get('uu_panes'))
    destination, tty_windows = _destination(tree, title)
    live_by_id = defaultdict(list)
    for row in live:
        live_by_id[row['sid']].append(row)
    lookup = recovery.CodexLookup()
    rows = []
    for saved in selected:
        if _tty(saved) not in sources:
            raise ValueError('saved session does not match a captured UU pane')
        tty = _tty(saved)
        source = sources[tty]
        same_pane = _same_pane(source, (live_panes or {}).get(tty))
        active = live_by_id[saved['sid']]
        ghostty = [entry for entry in active if entry.get('terminal_owner') == 'ghostty']
        non_ghostty = [entry for entry in active if entry.get('terminal_owner') != 'ghostty']
        elsewhere = [entry for entry in non_ghostty if not same_pane or _tty(entry) != tty]
        source_live = same_pane and any(_tty(entry) == tty for entry in non_ghostty)
        source_unresolved = same_pane and any(
            _tty(entry) == tty and entry.get('terminal_owner') != 'ghostty' for entry in live.unresolved)
        result = {'name': source['window_name'], 'tool': saved['tool'], 'sid': saved['sid'],
                  'cwd': saved.get('cwd'),
                  'source_process': ('live' if source_live else
                                     'unresolved' if source_unresolved else
                                     'unverified' if live_panes is None else 'not_observed')}
        if ghostty:
            result['ghostty_terminals'] = [
                {'tty': entry['tty'], 'cwd': entry.get('cwd'),
                 'cwd_matches': entry.get('cwd') == saved['cwd'],
                 'window_ids': tty_windows.get(_tty(entry), [])} for entry in ghostty]
            locations = [entry['window_ids'] for entry in result['ghostty_terminals']]
            if destination is not None and any(ids == [destination] for ids in locations):
                result['state'] = 'in_requested_window'
            elif destination is not None and all(len(ids) == 1 for ids in locations):
                result['state'] = 'in_another_window'
            else:
                result['state'] = 'ghostty_window_unverified'
        elif elsewhere:
            result['state'] = 'another_terminal_live'
        elif not result['cwd']:
            result['state'] = 'source_cwd_unknown'
        else:
            error = _history(recovery, saved, lookup)
            if error:
                result.update(state='history_unavailable', reason=error)
            else:
                try:
                    command = recovery.restore_cmd(saved, ordinary_tab=True)
                except ValueError as error:
                    result.update(state='command_unavailable', reason=str(error))
                else:
                    result.update(state='open_in_requested_window', command=command)
        rows.append(result)
    return {'target_tab': title, 'target_window': destination,
            'window_observation': 'known' if destination is not None else 'requires_gui_observation',
            'source_observation': 'unverified' if live_panes is None else 'known',
            'sessions': rows}


def plan_move(args, recovery):
    doc = recovery.load_snapshot(args.snapshot)
    selected = recovery.requested_sessions(doc, args, report_exclusions=False)
    tree = capture_window_structure(timeout=5, running_only=True)
    live = recovery.list_sessions(scope='all-cli', preserve_duplicates=True)
    try:
        panes = _panes(_mux(args.socket or doc.get('source_socket')))
        live_panes = _sources(panes) if panes else {}
    except (OSError, ValueError, RuntimeError):
        live_panes = None
    result = build_move_plan(recovery, doc, selected, live, tree, args.window_tab, live_panes)
    result['unresolved'] = len(doc.get('unresolved', []))
    result['pane_count'] = len(doc['uu_panes'])
    print(json.dumps(result, ensure_ascii=False))
    return 0
