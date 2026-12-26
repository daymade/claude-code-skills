#!/usr/bin/env python3
"""Observe Ghostty descendants on a calendar; save complete manifests only on change.

Runtime shares the manual inventory's bounded identity resolver (cwd/start-time
transcript metadata for Claude/Codex; indexed process-owned handles for agy).
The observer can read the native window tree and never opens or restores tabs.
Every attempt leaves timestamped telemetry, independently of snapshot changes.
"""
import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import shlex
import shutil
import signal
import struct
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone

import ghostty_session as gs
from ghostty_storage import atomic_bytes, atomic_manifest, read_manifest, snapshot_lock

LABEL = 'io.ghostty.session-snapshot'
AUTO_KIND = 'automatic-recovery-snapshot'
DEADLINE_SECONDS = 15
WINDOW_CAPTURE_SECONDS = 15
TELEMETRY_GRACE_SECONDS = 3
MAX_PROCESS_BYTES = 8 << 20
MAX_PROCESSES = 25000
MAX_SESSIONS = 256
MAX_LOG_BYTES = 1 << 20
DEFAULT_EVERY_MINUTES = 10
OPAQUE_REASON = 'CLI argv unavailable: unparseable process command'


def home_state():
    return Path.home() / '.ghostty-session'


def owned_interpreter(state):
    return Path(state) / 'watcher' / 'venv' / 'bin' / 'python'


def owned_script(state):
    return Path(state) / 'watcher' / 'scripts' / 'ghostty_watch.py'


def run_bounded(command, deadline, counters):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise ValueError('observation deadline expired')
    counters['commands'] += 1
    result = subprocess.run(command, capture_output=True, encoding='utf-8',
                            errors='replace', timeout=remaining)
    if result.returncode:
        raise ValueError(f'{Path(command[0]).name} observation failed (exit {result.returncode})')
    if len(result.stdout.encode()) > MAX_PROCESS_BYTES:
        raise ValueError('process observation exceeds byte limit')
    return result.stdout


def _lsof_cwd_output(pids, deadline, counters):
    """cwd lsof for observed pids, tolerating pids that exited in the ps→lsof race.

    lsof exits 1 when any requested pid no longer exists; on a host with many
    short-lived CLI helpers that races the ps snapshot and must not kill the
    whole observation. Re-check liveness once with a bounded ps: pids confirmed
    gone are dropped (their process ended, so no session row is owed), while a
    still-listed pid without a cwd stays a hard coverage failure.
    """
    def cwd_lsof(survivors):
        return run_bounded(['/usr/sbin/lsof', '-a', '-p', ','.join(map(str, survivors)),
                            '-d', 'cwd', '-Fpn'], deadline, counters)

    counters['lsof_calls'] += 1
    try:
        return cwd_lsof(pids), set()
    except ValueError as error:
        if 'lsof observation failed (exit 1)' not in str(error):
            raise
        text = run_bounded(['/bin/ps', '-ww', '-axo', 'pid='], deadline, counters)
        alive = {int(token) for token in text.split() if token.isdigit()}
        gone = {pid for pid in pids if pid not in alive}
        if not gone:
            raise  # real coverage failure, not a vanish race
        counters['lsof_calls'] += 1
        survivors = [pid for pid in pids if pid in alive]
        if not survivors:
            return '', gone
        return cwd_lsof(survivors), gone


def parse_processes(text):
    procs = {}
    for line in text.splitlines():
        fields = line.split(None, 3)
        if len(fields) != 4:
            raise ValueError('incomplete ps process graph')
        pid, parent = int(fields[0]), int(fields[1])
        if pid in procs:
            raise ValueError('duplicate pid in ps process graph')
        procs[pid] = {'pid': pid, 'ppid': parent, 'tty': fields[2], 'cmdline': fields[3]}
        if len(procs) > MAX_PROCESSES:
            raise ValueError('process graph exceeds process limit')
    if not procs:
        raise ValueError('empty ps process graph')
    return procs


def executable_tokens(command):
    try:
        tokens = shlex.split(command)
    except ValueError as error:
        raise ValueError('unparseable process command; coverage unknown') from error
    return tokens


def decode_darwin_argv(raw):
    """Read exactly argc arguments; never decode the following environment."""
    if len(raw) < 5:
        raise ValueError('kernel argument vector unavailable')
    count = struct.unpack_from('i', raw)[0]
    if not 1 <= count <= 65536:
        raise ValueError('invalid kernel argument count')
    try:
        offset = raw.index(b'\0', 4) + 1
        while offset < len(raw) and raw[offset] == 0:
            offset += 1
        args = []
        for _ in range(count):
            end = raw.index(b'\0', offset)
            args.append(os.fsdecode(raw[offset:end]))
            offset = end + 1
    except ValueError:
        raise ValueError('incomplete kernel argument vector') from None
    if not args[0]:
        raise ValueError('kernel executable argument unavailable')
    return args

def darwin_argv(pid):
    if type(pid) is not int or pid <= 0:
        raise ValueError('positive process identity required')
    libc = ctypes.CDLL(None, use_errno=True)
    libc.sysctl.argtypes = [ctypes.POINTER(ctypes.c_int), ctypes.c_uint, ctypes.c_void_p,
                           ctypes.POINTER(ctypes.c_size_t), ctypes.c_void_p, ctypes.c_size_t]
    libc.sysctl.restype = ctypes.c_int
    mib = (ctypes.c_int * 3)(1, 49, pid)  # CTL_KERN, KERN_PROCARGS2
    buffer = ctypes.create_string_buffer(os.sysconf('SC_ARG_MAX'))
    size = ctypes.c_size_t(len(buffer))
    if libc.sysctl(mib, 3, buffer, ctypes.byref(size), None, 0) != 0:
        raise OSError(ctypes.get_errno(), 'kernel process arguments unavailable')
    return decode_darwin_argv(buffer.raw[:size.value])


# Static option arity from the installed CLIs' --help; never query help per round.
CLAUDE_REQUIRED = set("--agent --agents --append-system-prompt --autocompact --debug-file --effort --environment --fallback-model --input-format --json-schema --max-budget-usd --model -n --name --output-format --permission-mode --permission-prompts --plugin-dir --plugin-url --remote-control-session-name-prefix --session-id --setting-sources --settings --system-prompt --system-prompt-snapshot".split())
CLAUDE_OPTIONAL = set("-d --debug --cloud --from-pr --prompt-suggestions --remote-control -r --resume --teleport -w --worktree".split())
CLAUDE_VARIADIC = set("--add-dir --allowedTools --allowed-tools --betas --disallowedTools --disallowed-tools --file --mcp-config --tools".split())
CLAUDE_BOOLEAN = set("--allow-dangerously-skip-permissions --ax-screen-reader --bg --background --bare --brief --chrome -c --continue --dangerously-skip-permissions --desktop --disable-slash-commands --exclude-dynamic-system-prompt-sections --fork-session --forward-subagent-text -h --help --ide --include-hook-events --include-partial-messages --no-chrome --no-session-persistence -p --print --replay-user-messages --restricted --safe-mode --strict-mcp-config --tmux --verbose -v --version".split())
CLAUDE_OTHER_CONTEXT = set("-p --print --bg --background --desktop --cloud --environment -h --help -v --version".split())
CODEX_REQUIRED = set("-c --config --enable --disable --remote --remote-auth-token-env -m --model --local-provider -p --profile -s --sandbox -C --cd --add-dir -a --ask-for-approval".split())
CODEX_VARIADIC = set("-i --image".split())
CODEX_BOOLEAN = set("--strict-config --oss --approve-for-me --dangerously-bypass-approvals-and-sandbox --dangerously-bypass-hook-trust --worktree --search --no-alt-screen --no-daemon --last --all --include-non-interactive --full-auto -h --help -V --version".split())
CODEX_OTHER_COMMANDS = set("agents exec e review login logout mcp plugin app-server remote-control app completion update doctor sandbox debug apply queue archive delete migrate-rollouts unarchive cloud exec-server features help mcp-server daemon companion".split())
AGY_REQUIRED = set("--add-dir --agent --conversation --effort -i --prompt-interactive --input-format --json-schema --log-file --mode --model --output-format --print-timeout --project -r --resume --settings".split())
AGY_OPTIONAL = set()
AGY_VARIADIC = set()
AGY_BOOLEAN = set("-c --continue --dangerously-skip-permissions --disable-slash-commands --new-project -p --print --prompt --remote-agent --remote-control --sandbox -h --help -v --version".split())
AGY_OTHER_CONTEXT = set("-p --print --prompt -h --help -v --version".split())
AGY_OTHER_COMMANDS = set("acp agent agents changelog conversations help install mcp mic-serve models plugin plugins remote-control update usage".split())
SUPPORTED_TOOLS = ("codex", "claude", "agy")


def cli_identity(row):
    raw = row["cmdline"].split(None, 2)
    if not raw:
        return None
    first = Path(raw[0]).name
    if first not in ("codex", "claude", "agy", "node", "nodejs"):
        return None
    if first in ("node", "nodejs") and (len(raw) < 2 or Path(raw[1]).name not in SUPPORTED_TOOLS):
        return None
    index = 1 if first in ('node', 'nodejs') else 0
    try:
        tokens = executable_tokens(row["cmdline"])
    except ValueError:
        # ps flattened a recognized interactive candidate beyond shell recovery.
        # Preserve the row as opaque evidence; never infer argv, SID or profile.
        return Path(raw[index]).name, None, None, index
    tool = Path(tokens[index]).name
    if tool == 'claude':
        required, optional, variadic, boolean = CLAUDE_REQUIRED, CLAUDE_OPTIONAL, CLAUDE_VARIADIC, CLAUDE_BOOLEAN
    elif tool == 'codex':
        required, optional, variadic, boolean = CODEX_REQUIRED, set(), CODEX_VARIADIC, CODEX_BOOLEAN
    else:
        required, optional, variadic, boolean = AGY_REQUIRED, AGY_OPTIONAL, AGY_VARIADIC, AGY_BOOLEAN
    tail = tokens[index + 1:]
    if tool == 'claude' and (tail[:1] in (['code-mode'], ['chrome'], ['--chrome-native-host'])
                             or tail[:2] == ['Computer', 'Use']):
        return None
    ids, forked, ambiguous, command = set(), False, False, None
    cursor = 0
    positional_only = False
    while cursor < len(tail):
        token = tail[cursor]
        cursor += 1
        if token == '--':
            positional_only = True
            continue
        if not positional_only and token.startswith('-') and token != '-':
            # Required/optional short-option values bind the rest of a cluster.
            cluster = token[1:] if not token.startswith('--') else None
            pending = [token.split('=', 1)[0]] if cluster is None else ['-' + cluster[0]]
            attached = token.split('=', 1)[1] if cluster is None and '=' in token else None
            if cluster is not None:
                cluster = cluster[1:]
            while pending:
                option = pending.pop(0)
                if tool == 'claude' and option in CLAUDE_OTHER_CONTEXT:
                    return None
                if tool == 'codex' and option in ('-h', '--help', '-V', '--version'):
                    return None
                if tool == 'agy' and option in AGY_OTHER_CONTEXT:
                    return None
                if option in boolean:
                    if option == '--fork-session':
                        forked = True
                    if cluster:
                        pending.append('-' + cluster[0])
                        cluster = cluster[1:]
                    continue
                if option not in required | optional | variadic:
                    ambiguous = True
                    break  # unknown arity: later words cannot establish identity
                value = attached
                if cluster:
                    value, cluster = cluster, ''
                if value is None:
                    if cursor < len(tail) and (option in required or not tail[cursor].startswith('-')):
                        value = tail[cursor]
                        cursor += 1
                    elif option in required or option in variadic:
                        ambiguous = True
                if option in variadic:
                    while cursor < len(tail) and not tail[cursor].startswith('-'):
                        cursor += 1
                if tool == 'claude' and option in ('-r', '--resume', '--session-id'):
                    if value and gs.UUID_RE.fullmatch(value):
                        ids.add(value)
                    else:
                        ambiguous = True
                if tool == 'agy' and option in ('-r', '--resume', '--conversation'):
                    if value and gs.UUID_RE.fullmatch(value):
                        ids.add(value)
                    else:
                        ambiguous = True
                if tool == 'agy' and option in ('-i', '--prompt-interactive'):
                    # Initial prompt text loses quoting in ps output; stay interactive
                    # without trusting argv selectors and never match subcommands.
                    ambiguous = True
            if ambiguous:
                break
            continue
        if tool == 'codex':
            if command is None:
                command = token
                if command in CODEX_OTHER_COMMANDS:
                    return None
                if command == 'fork':
                    forked = True
            elif command == 'resume' and not ids:
                if gs.UUID_RE.fullmatch(token):
                    ids.add(token)
                else:
                    ambiguous = True
            elif command == 'resume' and ids:
                ambiguous = True  # trailing positional prompt is not replay-safe
        elif tool == 'agy':
            if command is None and not positional_only and not ids and token in AGY_OTHER_COMMANDS:
                return None
            ambiguous = True
            break
        else:
            # ps loses argv quoting: prompt-bearing Claude invocations are
            # unresolved even when an earlier selector looked valid.
            ambiguous = True
            break
    # Codex prompt text beginning "resume <UUID>" is indistinguishable from its
    # subcommand in flattened ps output; this interface relies on that argv boundary.
    sid = next(iter(ids)) if len(ids) == 1 and not forked and not ambiguous else None
    return tool, sid, tokens, index


def parse_cwds(text, pids):
    paths = {pid: [] for pid in pids}
    current = None
    for line in text.splitlines():
        if line.startswith('p'):
            current = int(line[1:])
        elif line.startswith('n') and current in paths:
            paths[current].append(line[1:])
    if any(len(values) != 1 or not values[0].startswith('/') for values in paths.values()):
        raise ValueError('process cwd unavailable or ambiguous; coverage unknown')
    return {pid: values[0] for pid, values in paths.items()}


def observe(deadline=None, *, include_terminals=False, scope='ghostty', preserve_duplicates=False):
    if scope not in ('ghostty', 'all-cli'):
        raise ValueError('scope must be ghostty or all-cli')
    deadline = deadline or time.monotonic() + DEADLINE_SECONDS
    counters = {'ps_calls': 1, 'lsof_calls': 0, 'commands': 0, 'history_body_reads': 0}
    text = run_bounded(['/bin/ps', '-ww', '-axo', 'pid=,ppid=,tty=,command='], deadline, counters)
    procs = parse_processes(text)
    roots = {pid for pid, row in procs.items()
             if Path(row['cmdline'].split(None, 1)[0]).name.lower() == 'ghostty'}
    candidates, seen = [], set()
    terminals, cli_ttys = {}, set()
    for pid, row in procs.items():
        if time.monotonic() >= deadline:
            raise ValueError('observation deadline expired during process selection')
        current, chain = row['ppid'], set()
        while current in procs and current not in roots and current not in chain:
            chain.add(current)
            current = procs[current]['ppid']
        in_ghostty = current in roots
        if not in_ghostty and scope == 'ghostty':
            continue
        terminal = row['tty'].startswith(('ttys', 'pts/'))
        if include_terminals and terminal and in_ghostty:
            # The shallowest process represents a terminal surface. A surface
            # is a TTY, not a tab: splits and window membership remain unknown.
            depth = len(chain)
            old = terminals.get(row['tty'])
            if old is None or (depth, pid) < (old[0], old[1]['pid']):
                terminals[row['tty']] = (depth, row)
        identity = cli_identity(row)
        if identity is None:
            continue
        tool, sid, tokens, index = identity
        if not terminal and scope == 'ghostty':
            continue
        parent = procs.get(row['ppid'])
        wrapper = cli_identity(parent) if parent else None
        if (wrapper and wrapper[0] == tool and wrapper[3] == 1
                and parent['tty'] == row['tty'] and (sid is None or sid == wrapper[1])):
            continue  # native vendor child of the same Node TUI
        if not preserve_duplicates and sid is not None and (tool, sid) in seen:
            continue
        if sid is not None:
            seen.add((tool, sid))
        surface = row['tty'] if terminal else 'pid:' + str(pid)
        cli_ttys.add(surface)
        if include_terminals and not in_ghostty:
            # Headless processes share "??"; keep their surfaces distinct by PID.
            terminals[surface] = (0, row)
        candidates.append((row, tool, sid, tokens))
        if len(candidates) > MAX_SESSIONS:
            raise ValueError('Ghostty session count exceeds observation limit')
    selected, unresolved = [], []
    representatives = {tty: row for tty, (_, row) in terminals.items()}
    # Prefer the child shell/TUI's cwd over login's home directory.
    for tty, representative in list(representatives.items()):
        if Path(representative['cmdline'].split(None, 1)[0]).name == 'login':
            children = [row for row in procs.values()
                        if row['ppid'] == representative['pid'] and row['tty'] == tty]
            if children:
                representatives[tty] = min(children, key=lambda row: row['pid'])
    if candidates or representatives:
        pids = sorted({row['pid'] for row, _, _, _ in candidates}
                      | {row['pid'] for row in representatives.values()})
        output, gone_pids = _lsof_cwd_output(pids, deadline, counters)
        if gone_pids:
            # Processes that exited in the ps→lsof race owe no session or
            # inventory row; dropping them keeps every remaining row's cwd real.
            candidates = [(row, tool, sid, tokens) for row, tool, sid, tokens in candidates
                          if row['pid'] not in gone_pids]
            representatives = {tty: row for tty, row in representatives.items()
                               if row['pid'] not in gone_pids}
        cwds = parse_cwds(output, [pid for pid in pids if pid not in gone_pids])
        for row, tool, sid, tokens in candidates:
            entry = {'tool': tool, 'cwd': cwds[row['pid']], 'cmdline': row['cmdline'],
                     'profile': 'unknown' if tokens is None else gs._detect_profile(row['cmdline']),
                     'tty': row['tty']}
            if preserve_duplicates:
                entry['pid'] = row['pid']
            if scope == 'all-cli':
                ancestry, parent_pid = [], row['ppid']
                while parent_pid in procs and parent_pid not in ancestry:
                    ancestry.append(parent_pid)
                    parent_pid = procs[parent_pid]['ppid']
                entry.update(pid=row['pid'], ppid=row['ppid'], ancestor_pids=ancestry,
                             terminal_owner='ghostty' if roots.intersection(ancestry) else 'non-ghostty')
            if sid is None:
                if tool == 'claude' and '--no-session-persistence' in row['cmdline'].split():
                    # A headless worker that persists no transcript (measured:
                    # Orca magpie fleet, 9 processes, 2026-12-26). No transcript
                    # can ever anchor it and restore has nothing to reopen, so
                    # the unresolved queue would read as lost user work. The
                    # process's surface keeps its terminal_inventory row as the
                    # record. Flattened-token matching is the only workable
                    # predicate — argv parsing dies inside inline JSON settings
                    # before the flag token is reached — so an in-prompt mention
                    # of the bare token is also evidence-only; a prompt-bearing
                    # claude is unresolved even when a selector looked valid, and
                    # nothing here can make it a transcript selector.
                    continue
                entry.update(pid=row['pid'], reason=OPAQUE_REASON if tokens is None else 'CLI UUID absent from argv')
                unresolved.append(entry)
            else:
                entry['sid'] = sid
                selected.append(entry)
    result = {'sessions': selected, 'unresolved': unresolved, 'scope': scope,
              'ghostty_processes': len(roots), 'counters': counters}
    if include_terminals:
        inventory = [{'tty': tty, 'pid': row['pid'], 'cwd': cwds[row['pid']],
                      'cmdline': row['cmdline'],
                      'kind': 'ai' if tty in cli_ttys else 'other'}
                     for tty, row in sorted(representatives.items())]
        result.update(terminal_inventory=inventory,
                      other_terminals=[row for row in inventory if row['kind'] == 'other'])
    return result


def profile_mapping(state):
    path = Path(state) / 'profile-env.json'
    if not path.exists():
        return {}
    with path.open('rb') as handle:
        raw = handle.read(65537)
    if len(raw) > 65536:
        raise ValueError('profile map exceeds byte limit')
    mapping = json.loads(raw)
    if not isinstance(mapping, dict) or any(not isinstance(k, str) or not isinstance(v, str) for k, v in mapping.items()):
        raise ValueError('profile environment map must contain string keys and values')
    return mapping


def canonical(sessions, mapping):
    identities = set()
    rows = []
    for row in sessions:
        if not isinstance(row, dict):
            raise ValueError('snapshot session must be an object')
        if row.get('tool') not in SUPPORTED_TOOLS or not gs.UUID_RE.fullmatch(str(row.get('sid', ''))):
            raise ValueError('invalid snapshot session identity')
        identity = (row['tool'], row['sid'])
        if identity in identities:
            raise ValueError('duplicate snapshot identity')
        identities.add(identity)
        command = gs.restore_cmd(row, env_mapping=mapping)
        rows.append({'tool': row['tool'], 'sid': row['sid'], 'cwd': row.get('cwd') or '',
                     'profile': row.get('profile') or 'direct', 'restore_command': command})
    return sorted(rows, key=lambda row: (row['tool'], row['sid']))


def canonical_unresolved(rows):
    values = []
    for row in rows:
        identity = cli_identity(row)
        if identity is None:
            raise ValueError('invalid unresolved CLI record')
        tool, _, tokens, index = identity
        if tokens is None:
            values.append({'tool': tool, 'cwd': row.get('cwd') or '', 'profile': 'unknown',
                           'raw_command': row['cmdline'], 'parse_status': 'opaque'})
        else:
            values.append({'tool': tool, 'cwd': row.get('cwd') or '',
                           'profile': row.get('profile') or 'direct', 'argv': tokens[index + 1:]})
    return sorted(values, key=lambda row: json.dumps(row, sort_keys=True))


def observe_resolved(deadline=None):
    live = gs.list_sessions(deadline=deadline or time.monotonic() + DEADLINE_SECONDS)
    result = dict(live.observation, sessions=list(live), unresolved=live.unresolved)
    result['counters'] = dict(result['counters'], identity_resolution='bounded-cwd-start-metadata',
                              uuidless_resolved=sum(row.get('anchor') in ('transcript', 'lsof-brain', 'lsof-presence')
                                                    for row in live))
    return result


def _command_total(counters):
    if not isinstance(counters, dict):
        return None
    values = [counters.get('ps_calls'), counters.get('lsof_calls'),
              counters.get('process_start_calls', 0)]
    return sum(values) if all(type(value) is int and value >= 0 for value in values) else None


def cycle_status(state):
    path = Path(state) / 'watcher' / 'last-cycle.json'
    if not path.exists():
        return {'state': 'unknown', 'error': 'no recorded observation attempt'}
    with path.open('rb') as handle:
        raw = handle.read(65537)
    if len(raw) > 65536:
        raise ValueError('cycle telemetry exceeds byte limit')
    result = json.loads(raw)
    if not isinstance(result, dict):
        raise ValueError('cycle telemetry must be an object')
    for field in ('sessions', 'identified', 'unresolved', 'retained_unverified'):
        result.pop(field, None)  # current inventory statistics belong to status.latest_snapshot
    counters = result.get('counters')
    total = _command_total(counters)
    if total is not None:
        counters['commands'] = total
    action = result.get('snapshot_state')
    if action in ('changed', 'unchanged', 'stand-down'):
        result['snapshot_changed'] = action == 'changed'
    states = {'partial': 'partial', 'failure': 'unknown', 'timeout': 'unknown',
              'running': 'unknown', 'stand-down': 'Ghostty absent',
              'changed': 'complete', 'unchanged': 'complete'}
    if result.get('state') in states:
        result['coverage'] = states[result['state']]
    return result


def begin_attempt(state, *, attempt_id=None, attempted_at=None):
    prior = cycle_status(state)
    attempt = {key: prior.get(key) for key in ('last_successful_observation_at',
               'last_observed_at', 'last_snapshot_change_at')}
    attempt.update(attempt_id=attempt_id or uuid.uuid4().hex,
                   attempted_at=attempted_at or datetime.now(timezone.utc).isoformat(),
                   state='running', completed_at=None, error=None)
    atomic_bytes(Path(state) / 'watcher' / 'last-cycle.json',
                 (json.dumps(attempt, ensure_ascii=False) + '\n').encode())
    return attempt


def finish_attempt(state, attempt, result=None, *, error=None, timeout=False):
    completed = datetime.now(timezone.utc).isoformat()
    record = dict(attempt, completed_at=completed)
    if error is not None:
        record['deploy'] = deploy_freshness(state)
        record.update(state='timeout' if timeout else 'failure', error=str(error)[:2048],
                      counters=None)
    else:
        record.update({key: value for key, value in result.items() if key not in (
            'sessions', 'identified', 'unresolved', 'retained_unverified', 'coverage', 'snapshot_changed')})
        record.update(snapshot_state=result['state'],
                      error=None, last_observed_at=completed)
        if result.get('unresolved', 0):
            record.update(state='partial', error='live TUI identities unresolved')
        else:
            record.update(last_successful_observation_at=completed)
        if result['state'] == 'changed':
            record['last_snapshot_change_at'] = completed
    counters = record.get('counters')
    if _command_total(counters) is not None:
        record['counters'] = {key: value for key, value in counters.items() if key != 'commands'}
    line = (json.dumps(record, ensure_ascii=False, sort_keys=True) + '\n').encode()
    directory = Path(state) / 'watcher'
    log = directory / 'cycles.jsonl'
    previous = b''
    if log.exists():
        with log.open('rb') as handle:
            handle.seek(max(0, log.stat().st_size - MAX_LOG_BYTES))
            previous = handle.read(MAX_LOG_BYTES)
        if len(previous) + len(line) > MAX_LOG_BYTES:
            previous = previous[-(MAX_LOG_BYTES - len(line)):]
            previous = previous.partition(b'\n')[2]
    atomic_bytes(log, previous + line)
    atomic_bytes(directory / 'last-cycle.json', line)
    return record


def deploy_freshness(state):
    """Compare installed watcher copies against the source recorded at install.

    Returns {'deploy': current|stale|source-unavailable|no-stamp, ...}; never
    raises — deployment telemetry must not break an observation round.
    """
    watcher = Path(state) / 'watcher'
    result = {'deploy': 'unknown', 'source_dir': None, 'differing': []}
    try:
        stamp = json.loads((watcher / 'install-source.json').read_text())
        source = Path(stamp['source_dir'])
        fingerprints = stamp['files']
        if not isinstance(fingerprints, dict):
            raise TypeError('stamp files must be a mapping')
    except (OSError, ValueError, KeyError, TypeError):
        result['deploy'] = 'no-stamp'
        return result
    result['source_dir'] = str(source)
    if not source.is_dir():
        result['deploy'] = 'source-unavailable'
        return result
    for filename in sorted(fingerprints):
        safe = os.path.basename(filename) == filename and filename not in ('.', '..')
        try:
            same = safe and (watcher / 'scripts' / filename).read_bytes() == (source / filename).read_bytes()
        except OSError:
            same = False
        if not same:
            result['differing'].append(filename if safe else filename + ' (unmanaged key)')
    try:
        present = {entry.name for entry in (watcher / 'scripts').iterdir() if entry.suffix == '.py'}
    except OSError:
        present = set(fingerprints)
    for extra in sorted(present - set(fingerprints)):
        result['differing'].append(extra + ' (untracked by stamp)')
    result['deploy'] = 'stale' if result['differing'] else 'current'
    return result


def cycle(state, observer=None, *, attempt=None):
    attempt = attempt or begin_attempt(state)
    started = time.monotonic()
    try:
        result = _cycle(state, observer or observe_resolved)
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        attempt['duration_seconds'] = time.monotonic() - started
        finish_attempt(state, attempt, error=error, timeout=isinstance(error, subprocess.TimeoutExpired)
                       or 'deadline expired' in str(error))
        raise
    result['duration_seconds'] = time.monotonic() - started
    result['deploy'] = deploy_freshness(state)
    finish_attempt(state, attempt, result)
    return result


def _cycle(state, observer):
    state = Path(state)
    started = time.monotonic()
    from ghostty_windows import (canonical_layout, capture_window_structure,
                                 join_windows_to_sessions)
    with snapshot_lock(state):
        result = observer(started + DEADLINE_SECONDS)
        if result['ghostty_processes'] == 0:
            return {'state': 'stand-down', 'sessions': 0, 'identified': 0, 'unresolved': 0,
                    'coverage': 'Ghostty absent', 'duration_seconds': time.monotonic() - started,
                    'counters': result['counters']}
        if not result['sessions']:
            raise ValueError('coverage unknown: no identified Ghostty sessions; prior backup retained')
        mapping = profile_mapping(state)
        latest = state / 'snapshots' / 'latest.json'
        previous = None
        old_rows, old_unknown, old_layout = [], [], None
        if latest.exists():
            previous = read_manifest(latest)
            old_rows = canonical(previous['sessions'], mapping)
            old_unknown = canonical_unresolved(previous.get('unresolved', []))
            old_layout = canonical_layout(previous.get('windows'), previous.get('terminal_inventory', []))
            if previous.get('kind') == AUTO_KIND and (
                'canonical_inventory' in previous or 'canonical_unresolved' in previous
            ) and (
                previous.get('canonical_inventory') != old_rows
                or previous.get('canonical_unresolved', []) != old_unknown
            ):
                raise ValueError('automatic snapshot canonical inventory is corrupt')
        elif latest.parent.is_dir() and any(latest.parent.glob('snapshot-*.json')):
            raise ValueError('latest snapshot missing while archives remain; choose a known archive explicitly')
        observed = list(result['sessions'])
        retained = 0
        if result['unresolved'] and previous:
            known = {(row['tool'], row['sid']) for row in observed}
            for row in previous['sessions']:
                if previous.get('scope') == 'all-cli' and row.get('terminal_owner') != 'ghostty':
                    # The original wider manual archive remains a recovery source;
                    # unknown/non-Ghostty provenance is not automatic membership.
                    continue
                if (row['tool'], row['sid']) not in known:
                    observed.append(dict(row, membership='retained-unverified'))
                    retained += 1
        rows = canonical(observed, mapping)
        unknown = canonical_unresolved(result['unresolved'])
        summary = {'sessions': len(rows), 'identified': len(result['sessions']),
                   'unresolved': len(unknown), 'retained_unverified': retained,
                   'identity_errors': sorted({str(row.get('reason', 'identity unknown'))[:256]
                                              for row in result['unresolved']})[:32],
                   'duration_seconds': time.monotonic() - started, 'counters': result['counters']}
        retained_ids = {(row['tool'], row['sid']) for row in observed
                        if row.get('membership') == 'retained-unverified'}
        old_retained_ids = {(row['tool'], row['sid']) for row in (previous or {}).get('sessions', [])
                            if row.get('membership') == 'retained-unverified'}
        windows = capture_window_structure(timeout=WINDOW_CAPTURE_SECONDS, running_only=True)
        summary['window_capture'] = 'captured' if windows.get('captured') else 'unavailable'
        current_layout = None
        if windows.get('captured'):
            # Retained entries carry historical TTYs that may have been reused.
            windows = join_windows_to_sessions(windows, result['sessions'])
            current_layout = canonical_layout(windows, result.get('terminal_inventory', []))
        summary['duration_seconds'] = time.monotonic() - started
        layout_unchanged = current_layout is None or (
            current_layout == old_layout and previous.get('window_tab_mapping') == 'known'
            and not previous.get('windows', {}).get('carried_forward'))
        if (previous is not None and previous.get('kind') == AUTO_KIND and rows == old_rows
                and unknown == old_unknown and retained_ids == old_retained_ids and layout_unchanged):
            return dict(summary, state='unchanged')
        sessions = []
        by_id = {(row['tool'], row['sid']): row for row in rows}
        for row in observed:
            entry = dict(row)
            for key in ('status', 'error', 'last_interaction', 'age_hours'):
                entry.pop(key, None)  # automatic liveness is unobserved at the document level
            entry['restore_command'] = by_id[(row['tool'], row['sid'])]['restore_command']
            sessions.append(entry)
        doc = {'kind': AUTO_KIND, 'scope': 'ghostty', 'captured_at': datetime.now(timezone.utc).isoformat(),
               'active_hours_threshold': gs.ACTIVE_HOURS, 'liveness': 'not-observed',
               'unresolved': result['unresolved'], 'sessions': sessions}
        doc['window_tab_mapping'] = 'unknown'
        if 'terminal_inventory' in result:
            doc['terminal_inventory'] = result['terminal_inventory']
        if windows.get('captured'):
            doc['window_tab_mapping'] = 'known'
            doc['windows'] = windows
        elif previous and isinstance(previous.get('windows'), dict) and previous['windows'].get('captured'):
            inherited = dict(previous['windows'])
            inherited['carried_forward'] = True
            inherited['capture_error'] = windows.get('reason', 'window capture unavailable')[:300]
            doc['windows'] = inherited
        else:
            doc['windows'] = windows
        archive = latest.parent / ('snapshot-auto-' + datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S-%f') + '-' + uuid.uuid4().hex[:8] + '.json')
        atomic_manifest(archive, doc, replace=False)
        atomic_manifest(latest, doc)
        return dict(summary, state='changed', snapshot=str(archive))


def calendar_definition(state, every_minutes=DEFAULT_EVERY_MINUTES):
    state = Path(state).expanduser().absolute()
    return {'Label': LABEL,
            'ProgramArguments': [str(owned_interpreter(state)), str(owned_script(state)), 'run', '--state-dir', str(state)],
            'RunAtLoad': True,
            'StartCalendarInterval': [{'Minute': minute} for minute in range(0, 60, every_minutes)],
            'StandardOutPath': str(state / 'watcher' / 'out.log'),
            'StandardErrorPath': str(state / 'watcher' / 'err.log'),
            'Nice': 10, 'ThrottleInterval': 30,
            'EnvironmentVariables': {'PATH': '/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin'}}


def calendar_minutes(definition):
    """Recognize only the minute-only calendar contract this installer owns."""
    entries = definition.get('StartCalendarInterval') if isinstance(definition, dict) else None
    entries = [entries] if isinstance(entries, dict) else entries
    if not isinstance(entries, list) or not entries:
        return None
    minutes = []
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {'Minute'}:
            return None
        minute = entry['Minute']
        if type(minute) is not int or not 0 <= minute < 60 or minute in minutes:
            return None
        minutes.append(minute)
    return sorted(minutes)


def active_calendar_minutes(text):
    """Read calendarinterval descriptors only; unfamiliar launchctl text is unknown."""
    lines = text.splitlines()
    def block(start):
        depth = 0
        for end in range(start, len(lines)):
            depth += lines[end].count('{') - lines[end].count('}')
            if depth == 0:
                return lines[start + 1:end], end
            if depth < 0:
                break
        return None
    starts = [i for i, line in enumerate(lines) if re.fullmatch(r'\s*event triggers = \{\s*', line)]
    if len(starts) != 1 or block(starts[0]) is None:
        return None
    body, _ = block(starts[0])
    # Restrict subsequent block parsing to this event-triggers section.
    lines, entries, cursor = body, [], 0
    while cursor < len(lines):
        if not lines[cursor].strip():
            cursor += 1
            continue
        if not re.fullmatch(r'\s*[^{}]+ => \{\s*', lines[cursor]):
            return None
        event = block(cursor)
        if event is None:
            return None
        event_lines, end = event
        cursor = end + 1
        streams = [m[1] for line in event_lines if (m := re.fullmatch(r'\s*stream = (\S+)\s*', line))]
        if len(streams) != 1:
            return None
        if streams[0] != 'com.apple.launchd.calendarinterval':
            continue
        descriptor = '\n'.join(event_lines)
        match = re.search(r'(?m)^\s*descriptor = \{\s*\n([^{}]*)^\s*\}\s*$', descriptor)
        if not match:
            return None
        values = [line.strip() for line in match[1].splitlines() if line.strip()]
        if len(values) != 1 or not (value := re.fullmatch(r'"Minute" => (\d+)', values[0])):
            return None
        entries.append({'Minute': int(value[1])})
    return calendar_minutes({'StartCalendarInterval': entries})


def schedule_readback(target, active_text):
    try:
        disk = calendar_minutes(plistlib.loads(Path(target).read_bytes()))
    except (OSError, ValueError):
        disk = None
    active = active_calendar_minutes(active_text)
    return {'disk_minutes': disk if disk is not None else 'unknown',
            'active_minutes': active if active is not None else 'unknown',
            'match': disk == active if disk is not None and active is not None else 'unknown'}


def launch_target():
    return Path.home() / 'Library' / 'LaunchAgents' / (LABEL + '.plist')


def system_run(command, check=True):
    result = subprocess.run(command, capture_output=True, encoding='utf-8',
                            errors='replace', timeout=30)
    if check and result.returncode:
        raise ValueError(f'{Path(command[0]).name} failed: {result.stderr.strip()}')
    return result


def install(state, every_minutes=DEFAULT_EVERY_MINUTES, apply=False):
    state = Path(state).expanduser().absolute()
    definition = calendar_definition(state, every_minutes)
    target = launch_target()
    if target.exists():
        old = plistlib.loads(target.read_bytes())
        if old.get('Label') != LABEL or old.get('ProgramArguments') != definition['ProgramArguments']:
            raise ValueError('existing LaunchAgent is not this managed observer; no overwrite')
    if not apply:
        return {'target': str(target), 'definition': definition, 'apply': False}
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    watcher = state / 'watcher'
    watcher.mkdir(exist_ok=True, mode=0o700)
    interpreter = owned_interpreter(state)
    if not interpreter.exists():
        uv = shutil.which('uv')
        if uv is None:
            raise ValueError('uv required for the one-time owned Python 3.12 environment')
        system_run([uv, 'venv', '--python', '3.12', str(watcher / 'venv')])
    system_run([str(interpreter), '-c', 'import fcntl, json, plistlib; print("owned runtime ready")'])
    source = Path(__file__).resolve().parent
    if source.resolve() == (watcher / 'scripts').resolve():
        raise ValueError('install must run from the skill source, not the installed copy; refusing self-referential stamp')
    fingerprints = {}
    for filename in ('ghostty_watch.py', 'ghostty_storage.py', 'ghostty_session.py', 'ghostty_windows.py'):
        data = (source / filename).read_bytes()
        fingerprints[filename] = hashlib.sha256(data).hexdigest()
        installed = watcher / 'scripts' / filename
        if not installed.exists() or installed.read_bytes() != data:
            atomic_bytes(installed, data)
        if installed.read_bytes() != data:
            raise ValueError('installed watcher source readback mismatch')
    atomic_bytes(watcher / 'install-source.json', (json.dumps(
        {'source_dir': str(source), 'installed_at': datetime.now(timezone.utc).isoformat(),
         'files': fingerprints}, sort_keys=True) + '\n').encode())
    for filename in ('out.log', 'err.log'):
        log = watcher / filename
        if not log.exists():
            atomic_bytes(log, b'', replace=False)
    definition_bytes = plistlib.dumps(definition)
    pending = watcher / 'launchagent.plist'
    if not pending.exists() or pending.read_bytes() != definition_bytes:
        atomic_bytes(pending, definition_bytes)
    system_run(['/usr/bin/plutil', '-lint', str(pending)])
    service = f'gui/{os.getuid()}/{LABEL}'
    loaded = system_run(['/bin/launchctl', 'print', service], check=False)
    same = target.exists() and target.read_bytes() == definition_bytes
    expected_minutes = calendar_minutes(definition)
    active_matches = loaded.returncode == 0 and active_calendar_minutes(loaded.stdout) == expected_minutes
    reload_needed = not same or not active_matches
    if loaded.returncode == 0 and reload_needed:
        system_run(['/bin/launchctl', 'bootout', service])
    if not same:
        atomic_bytes(target, definition_bytes)
    system_run(['/bin/launchctl', 'enable', f'user/{os.getuid()}/{LABEL}'])
    if loaded.returncode != 0 or reload_needed:
        system_run(['/bin/launchctl', 'bootstrap', f'gui/{os.getuid()}', str(target)])
    active = system_run(['/bin/launchctl', 'print', service]).stdout
    if str(interpreter) not in active or str(owned_script(state)) not in active:
        raise ValueError('launchd runtime readback mismatch')
    if plistlib.loads(target.read_bytes()) != definition:
        raise ValueError('LaunchAgent disk readback mismatch')
    schedule = schedule_readback(target, active)
    if schedule['active_minutes'] == 'unknown':
        raise ValueError('active launchd calendar schedule unknown; install not verified')
    if schedule['active_minutes'] != expected_minutes or schedule['match'] is not True:
        raise ValueError('active launchd calendar does not match disk/requested minutes')
    return {'installed': True, 'label': LABEL, 'runtime': str(interpreter), 'target': str(target), 'schedule': schedule}


def stop():
    system_run(['/bin/launchctl', 'disable', f'user/{os.getuid()}/{LABEL}'])
    service = f'gui/{os.getuid()}/{LABEL}'
    if system_run(['/bin/launchctl', 'print', service], check=False).returncode == 0:
        system_run(['/bin/launchctl', 'bootout', service])
    if system_run(['/bin/launchctl', 'print', service], check=False).returncode == 0:
        raise ValueError('observer is still loaded after stop')
    disabled = system_run(['/bin/launchctl', 'print-disabled', f'user/{os.getuid()}']).stdout
    if not re.search(r'\"' + re.escape(LABEL) + r'\"\s*=>\s*true', disabled):
        raise ValueError('persistent disabled state could not be verified')
    return {'stopped': True, 'disabled_across_login': True, 'snapshots_retained': True}


def status(state):
    target = launch_target()
    active = system_run(['/bin/launchctl', 'print', f'gui/{os.getuid()}/{LABEL}'], check=False)
    result = {'label': LABEL, 'registered': target.exists(), 'loaded': active.returncode == 0,
              'runtime': str(owned_interpreter(state)), 'runtime_exists': owned_interpreter(state).exists()}
    if active.returncode == 0:
        for key in ('last exit code', 'runs', 'state', 'pid'):
            match = re.search(r'^\s*' + re.escape(key) + r'\s*=\s*(.+)$', active.stdout, re.MULTILINE)
            result[key] = match[1] if match else 'unknown'
    result['schedule'] = schedule_readback(target, active.stdout if active.returncode == 0 else '')
    latest = Path(state) / 'snapshots' / 'latest.json'
    if latest.exists():
        doc = read_manifest(latest)
        retained = sum(row.get('membership') == 'retained-unverified' for row in doc['sessions'])
        result['latest_snapshot'] = {'captured_at': doc.get('captured_at'), 'kind': doc.get('kind', 'manual'),
                                     'recorded_sessions': len(doc['sessions']),
                                     'identified_at_capture': len(doc['sessions']) - retained,
                                     'coverage': gs.snapshot_coverage(doc),
                                     'unresolved': len(doc.get('unresolved', [])), 'retained_unverified': retained}
    result.update(deploy_freshness(state))
    result['last_cycle'] = cycle_status(state)
    result['meaning'] = ('last_cycle.attempted_at is the last attempt; last_successful_observation_at '
                         'is complete coverage; last_snapshot_change_at is the last saved change')
    return result


def report_error(state, message):
    path = Path(state) / 'watcher' / 'err.log'
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    line = datetime.now(timezone.utc).isoformat() + ' Ghostty snapshot observation unknown: ' + str(message)[:2048]
    fd = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_APPEND | os.O_NOFOLLOW, 0o600)
    try:
        os.fchmod(fd, 0o600)
        if os.fstat(fd).st_size > MAX_LOG_BYTES:
            os.ftruncate(fd, 0)  # failure telemetry only; never touch snapshots
        same_stderr = (os.fstat(2).st_dev, os.fstat(2).st_ino) == (os.fstat(fd).st_dev, os.fstat(fd).st_ino)
        if same_stderr:
            os.lseek(2, 0, os.SEEK_END)
        else:
            os.write(fd, (line + '\n').encode())
        print(line, file=sys.stderr, flush=True)
    finally:
        os.close(fd)


def supervise(state):
    attempt = begin_attempt(state)
    started = time.monotonic()
    try:
        return _supervise(state, attempt)
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        recorded = cycle_status(state)
        if recorded.get('attempt_id') != attempt['attempt_id'] or recorded.get('state') == 'running':
            attempt['duration_seconds'] = time.monotonic() - started
            finish_attempt(state, attempt, error=error, timeout='deadline expired' in str(error))
        raise


def _supervise(state, attempt):
    interpreter = owned_interpreter(state)
    script = owned_script(state)
    if not interpreter.is_file() or not script.is_file():
        raise ValueError('owned watcher runtime missing; run install --apply')
    command = [str(interpreter), str(script), '_cycle', '--state-dir', str(state),
               '--attempt-id', attempt['attempt_id'], '--attempted-at', attempt['attempted_at']]
    process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                               text=True, start_new_session=True)
    try:
        _, error = process.communicate(timeout=DEADLINE_SECONDS + WINDOW_CAPTURE_SECONDS + TELEMETRY_GRACE_SECONDS)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.communicate()
        raise ValueError('supervisor deadline expired; prior backup retained')
    if process.returncode:
        raise ValueError(error.strip() or f'observation worker exit {process.returncode}')
    recorded = cycle_status(state)
    if (recorded.get('attempt_id') != attempt['attempt_id']
            or recorded.get('state') not in ('changed', 'unchanged', 'stand-down', 'partial')
            or not recorded.get('completed_at')):
        raise ValueError('observation worker exited without completed cycle telemetry')
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    for command in ('install', 'status', 'stop', 'run', 'probe', '_cycle'):
        item = sub.add_parser(command)
        item.add_argument('--state-dir', type=gs.nonempty, default=str(home_state()))
        if command == 'install':
            item.add_argument('--apply', action='store_true')
            item.add_argument('--every-minutes', type=int, choices=(1, 2, 3, 5, 10, 15, 20, 30, 60), default=DEFAULT_EVERY_MINUTES)
        if command == '_cycle':
            item.add_argument('--attempt-id')
            item.add_argument('--attempted-at')
    args = parser.parse_args(argv)
    state = Path(args.state_dir).expanduser().absolute()
    try:
        if args.command == 'run':
            return supervise(state)
        if args.command == '_cycle':
            attempt = begin_attempt(state, attempt_id=args.attempt_id, attempted_at=args.attempted_at)
            cycle(state, attempt=attempt)
            return 0
        if args.command == 'probe':
            started = time.monotonic()
            result = observe_resolved()
            result['duration_seconds'] = time.monotonic() - started
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 1 if result['unresolved'] or not result['sessions'] else 0
        result = (install(state, args.every_minutes, args.apply) if args.command == 'install'
                  else stop() if args.command == 'stop' else status(state))
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        if args.command == 'run':
            report_error(state, error)
        else:
            print('ERROR: ' + str(error), file=sys.stderr)
        return 1 if args.command in ('run', '_cycle', 'probe') else 2


if __name__ == '__main__':
    raise SystemExit(main())
