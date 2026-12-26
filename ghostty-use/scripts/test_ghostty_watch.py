#!/usr/bin/env python3
"""Synthetic stdlib regressions: observation, conditional storage, supervisor, launchd."""
import argparse
import builtins
import sqlite3
from contextlib import redirect_stdout, redirect_stderr
import io
import json
import os
from pathlib import Path
import plistlib
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ghostty_session as gs
import ghostty_storage as storage
import ghostty_watch as watch

S1 = '11111111-0000-7000-8000-000000000001'
S2 = '22222222-0000-7000-8000-000000000002'
S3 = '33333333-0000-7000-8000-000000000003'


def session(sid=S1, **values):
    row = {'tool': 'codex', 'sid': sid, 'cwd': '/tmp/demo', 'profile': 'direct',
           'cmdline': 'codex resume ' + sid, 'tty': 'ttys001'}
    row.update(values)
    return row


def observation(sessions=None, unresolved=None):
    return {'sessions': sessions if sessions is not None else [session()],
            'unresolved': unresolved or [], 'ghostty_processes': 1,
            'counters': {'ps_calls': 1, 'lsof_calls': 1, 'commands': 2, 'history_body_reads': 0}}


def unknown(**values):
    row = {'tool': 'codex', 'cmdline': 'node /opt/bin/codex --model synthetic',
           'cwd': '/tmp/unknown', 'profile': 'direct', 'tty': 'ttys010', 'pid': 90,
           'reason': 'CLI UUID absent from argv'}
    row.update(values)
    return row


def opaque_unknown(**values):
    row = unknown(cmdline='/opt/vendor/codex --model synthetic prompt-with-quote"',
                  profile='unknown', reason='CLI argv unavailable: unparseable process command')
    row.update(values)
    return row


def active_calendar(minutes, stream='com.apple.launchd.calendarinterval'):
    events = []
    for index, minute in enumerate(reversed(minutes)):
        events.append('synthetic.' + str(index) + ' => {\nstream = ' + stream + '\ndescriptor = {\n"Minute" => ' + str(minute) + '\n}\n}')
    return 'event triggers = {\n' + '\n'.join(events) + '\n}\n'


class ObserverTest(unittest.TestCase):
    def test_all_cli_includes_other_terminal_and_headless_but_not_services(self):
        graph = self.process_graph() + '\n' + '\n'.join([
            '61 0 ?? codex resume 66666666-0000-7000-8000-000000000006',
            '62 0 ?? claude --chrome-native-host',
            '63 0 ?? codex exec synthetic-prompt',
            '64 0 ?? codex app-server',
            '65 0 ?? claude -p synthetic-prompt',
            '66 0 ?? /Applications/ToDesk.app/Contents/MacOS/ToDesk_Service',
        ])
        def run(command, deadline, counters):
            counters['commands'] += 1
            return graph if command[0] == '/bin/ps' else ''.join(
                'p' + pid + '\nn/tmp/demo\n' for pid in command[3].split(','))
        with mock.patch.object(watch, 'run_bounded', side_effect=run):
            observed = watch.observe(scope='all-cli', include_terminals=True)
        self.assertEqual({r['pid'] for r in observed['sessions']}, {10, 20, 31, 61})
        self.assertEqual(len({r['sid'] for r in observed['sessions']}), 4)
        other = next(r for r in observed['sessions'] if r['pid'] == 31)
        self.assertEqual(other['ancestor_pids'], [30])
        self.assertEqual(other['terminal_owner'], 'non-ghostty')
        self.assertEqual(observed['scope'], 'all-cli')
        self.assertEqual(observed['counters']['history_body_reads'], 0)

    def test_all_cli_without_ghostty_keeps_unresolved_headless_claude(self):
        def run(command, deadline, counters):
            if command[0] == '/bin/ps':
                return '90 1 ?? claude\n91 1 ?? codex\n'
            return 'p90\nn/tmp/one\np91\nn/tmp/two\n'
        with mock.patch.object(watch, 'run_bounded', side_effect=run):
            observed = watch.observe(scope='all-cli', include_terminals=True)
        self.assertEqual({r['pid'] for r in observed['unresolved']}, {90, 91})
        self.assertEqual(len(observed['terminal_inventory']), 2)
        self.assertTrue(all(r['kind'] == 'ai' for r in observed['terminal_inventory']))
        self.assertEqual(observed['ghostty_processes'], 0)

    def test_all_cli_excludes_no_persistence_headless_claude_from_unresolved(self):
        # Measured Orca magpie shape: inline JSON settings defeat ps flattening,
        # so sid is None and no transcript can ever anchor the process.
        fleet = ('70 1 ?? claude --settings {"fastMode": false, "model": "m"} '
                 '--output-format stream-json '
                 '--session-id=44444444-0000-7000-8000-000000000004 '
                 '--no-session-persistence')
        def run(command, deadline, counters):
            if command[0] == '/bin/ps':
                return '90 1 ?? claude\n' + fleet + '\n'
            return 'p90\nn/tmp/one\np70\nn/tmp/fleet\n'
        with mock.patch.object(watch, 'run_bounded', side_effect=run):
            observed = watch.observe(scope='all-cli', include_terminals=True)
        # The persistence-disabled worker is evidence-only; the plain headless
        # claude keeps the pre-existing unresolved classification.
        self.assertEqual([r['pid'] for r in observed['unresolved']], [90])
        self.assertEqual([r['pid'] for r in observed['sessions']], [])
        surfaces = {r['pid']: r for r in observed['terminal_inventory']}
        self.assertIn(70, surfaces)
        self.assertEqual(surfaces[70]['kind'], 'ai')
        self.assertIn('--no-session-persistence', surfaces[70]['cmdline'])

    def test_prompt_mentioning_the_token_stays_evidence_only(self):
        # Documented trade-off: the flattened-token match cannot tell an
        # in-prompt mention from the real flag, and an in-scan-only check
        # would false-negative on the fleet (parsing dies inside the JSON
        # blob before the flag token is reached). Both stay evidence-only.
        def run(command, deadline, counters):
            if command[0] == '/bin/ps':
                return '80 1 ?? claude "explain what --no-session-persistence does"\n'
            return 'p80\nn/tmp/prompt\n'
        with mock.patch.object(watch, 'run_bounded', side_effect=run):
            observed = watch.observe(scope='all-cli', include_terminals=True)
        self.assertEqual(observed['unresolved'], [])
        self.assertEqual(observed['sessions'], [])
        self.assertEqual([r['pid'] for r in observed['terminal_inventory']], [80])

    def test_invalid_scope_fails_before_observation(self):
        with mock.patch.object(watch, 'run_bounded') as run:
            with self.assertRaises(ValueError):
                watch.observe(scope='everything')
        run.assert_not_called()

    def test_terminal_inventory_keeps_other_shells_and_excludes_other_emulators(self):
        with mock.patch.object(watch, 'run_bounded', side_effect=self.fake_run):
            result = watch.observe(include_terminals=True)
        self.assertEqual({r['tty'] for r in result['terminal_inventory']},
                         {'ttys001', 'ttys002', 'ttys004'})
        self.assertEqual([r['tty'] for r in result['other_terminals']], ['ttys004'])
        self.assertNotIn('restore_command', result['other_terminals'][0])
        self.assertEqual(result['counters']['lsof_calls'], 1)

    def test_lsof_race_drops_only_confirmed_exited_pids(self):
        graph = '\n'.join([
            '1 0 ?? /Applications/Ghostty.app/Contents/MacOS/ghostty',
            '2 1 ttys001 /bin/zsh',
            '10 2 ttys001 node /opt/bin/codex resume ' + S1,
            '20 2 ttys002 claude --model demo -r ' + S2,
        ])
        def run(command, deadline, counters):
            counters['commands'] += 1
            if command[0] == '/bin/ps':
                # Full graph for the first snapshot; the race re-check omits pid 20.
                return graph if command[3].startswith('pid=,') else '1\n2\n10\n'
            if '20' in command[3].split(','):
                raise ValueError('lsof observation failed (exit 1)')
            return ''.join('p' + pid + '\nn/tmp/demo\n' for pid in command[3].split(','))
        with mock.patch.object(watch, 'run_bounded', side_effect=run):
            observed = watch.observe(include_terminals=True)
        self.assertEqual([r['sid'] for r in observed['sessions']], [S1])
        self.assertEqual([r['pid'] for r in observed['unresolved']], [])
        self.assertEqual([r['pid'] for r in observed['terminal_inventory']], [2])
        self.assertEqual(observed['counters']['lsof_calls'], 2)

    def test_lsof_exit1_with_all_pids_alive_stays_fatal(self):
        graph = '\n'.join([
            '1 0 ?? /Applications/Ghostty.app/Contents/MacOS/ghostty',
            '2 1 ttys001 /bin/zsh',
            '10 2 ttys001 node /opt/bin/codex resume ' + S1,
        ])
        def run(command, deadline, counters):
            counters['commands'] += 1
            if command[0] == '/bin/ps':
                return graph
            raise ValueError('lsof observation failed (exit 1)')
        with mock.patch.object(watch, 'run_bounded', side_effect=run):
            with self.assertRaises(ValueError) as ctx:
                watch.observe(include_terminals=True)
        self.assertIn('lsof observation failed', str(ctx.exception))
        # No second lsof attempt: without a confirmed exit there is no retry.

    def test_manual_inventory_uses_login_child_cwd_and_handles_no_ghostty(self):
        def run(command, deadline, counters):
            if command[0] == '/bin/ps':
                return ('1 0 ?? /Applications/Ghostty.app/Contents/MacOS/ghostty\n'
                        '2 1 ttys001 /usr/bin/login\n3 2 ttys001 /bin/zsh')
            self.assertEqual(command[3], '3')
            return 'p3\nn/tmp/work\n'
        with mock.patch.object(watch, 'run_bounded', side_effect=run):
            result = watch.observe(include_terminals=True)
        self.assertEqual(result['other_terminals'][0]['cwd'], '/tmp/work')
        with mock.patch.object(watch, 'run_bounded', return_value='1 0 ?? /bin/launchd'):
            result = watch.observe(include_terminals=True)
        self.assertEqual(result['terminal_inventory'], [])
        self.assertEqual(result['other_terminals'], [])

    def process_graph(self):
        return '\n'.join([
            '1 0 ?? /Applications/Ghostty.app/Contents/MacOS/ghostty',
            '2 1 ttys001 /bin/zsh',
            '10 2 ttys001 node /opt/bin/codex resume ' + S1,
            '11 10 ttys001 /opt/vendor/codex resume ' + S1,
            '20 2 ttys002 claude --model demo -r ' + S2,
            '30 0 ?? /Applications/Terminal.app/Contents/MacOS/Terminal',
            '31 30 ttys003 codex resume ' + S3,
            '40 2 ttys004 /bin/zsh -c echo unbalanced"',
            '50 2 ?? codex app-server',
        ])

    def fake_run(self, command, deadline, counters):
        counters['commands'] += 1
        if command[0] == '/bin/ps':
            return self.process_graph()
        return ''.join('p' + pid + '\nn/tmp/demo\n' for pid in command[3].split(','))

    def test_ghostty_parent_scope_wrapper_dedup_and_no_history(self):
        with mock.patch.object(watch, 'run_bounded', side_effect=self.fake_run), mock.patch.object(gs, 'codex_liveness', side_effect=AssertionError('body read forbidden')), mock.patch.object(gs, 'claude_liveness', side_effect=AssertionError('body read forbidden')):
            result = watch.observe()
        self.assertEqual({row['sid'] for row in result['sessions']}, {S1, S2})
        self.assertEqual(result['unresolved'], [])
        self.assertEqual(result['counters']['commands'], 2)
        self.assertEqual(result['counters']['lsof_calls'], 1)
        self.assertEqual(result['counters']['history_body_reads'], 0)

    def test_malformed_recognized_clis_are_opaque_not_round_failures(self):
        graph = self.process_graph() + '\n' + '\n'.join([
            '90 2 ttys010 /opt/vendor/codex --model synthetic prompt-with-quote"',
            '91 2 ttys011 claude --model synthetic prompt-with-quote"',
            '92 2 ttys012 node /opt/bin/codex --model synthetic prompt-with-quote"',
            '93 2 ttys013 /opt/vendor/codex --model synthetic trailing\\',
        ])
        def run(command, deadline, counters):
            counters['commands'] += 1
            return graph if command[0] == '/bin/ps' else ''.join(
                'p' + pid + '\nn/tmp/demo\n' for pid in command[3].split(','))
        with mock.patch.object(watch, 'run_bounded', side_effect=run):
            result = watch.observe()
        self.assertEqual({row['sid'] for row in result['sessions']}, {S1, S2})
        self.assertEqual({row['pid'] for row in result['unresolved']}, {90, 91, 92, 93})
        for row in result['unresolved']:
            self.assertEqual(row['profile'], 'unknown')
            self.assertIn('unparseable process command', row['reason'])
            self.assertNotIn('sid', row)
            self.assertNotIn('restore_command', row)
        self.assertEqual(result['counters']['commands'], 2)
        self.assertEqual(result['counters']['history_body_reads'], 0)

    def test_malformed_wrapper_and_native_child_do_not_hide_each_other(self):
        cases = [
            ('90 2 ttys010 node /opt/bin/codex --model synthetic prompt-with-quote"\n'
             '91 90 ttys010 /opt/vendor/codex resume ' + S3, {90}),
            ('90 2 ttys010 node /opt/bin/codex resume ' + S3 + '\n'
             '91 90 ttys010 /opt/vendor/codex --model synthetic prompt-with-quote"', set()),
        ]
        for extra, opaque_pids in cases:
            with self.subTest(opaque_pids=opaque_pids):
                graph = self.process_graph() + '\n' + extra
                def run(command, deadline, counters):
                    counters['commands'] += 1
                    return graph if command[0] == '/bin/ps' else ''.join(
                        'p' + pid + '\nn/tmp/demo\n' for pid in command[3].split(','))
                with mock.patch.object(watch, 'run_bounded', side_effect=run):
                    result = watch.observe()
                self.assertEqual({row['sid'] for row in result['sessions']}, {S1, S2, S3})
                self.assertEqual({row['pid'] for row in result['unresolved']}, opaque_pids)

    def test_probe_outputs_useful_partial_json_for_malformed_cli(self):
        graph = self.process_graph() + '\n90 2 ttys010 /opt/vendor/codex --model synthetic prompt-with-quote"'
        def run(command, deadline, counters):
            counters['commands'] += 1
            return graph if command[0] == '/bin/ps' else ''.join(
                'p' + pid + '\nn/tmp/demo\n' for pid in command[3].split(','))
        stdout, stderr = io.StringIO(), io.StringIO()
        with mock.patch.object(watch, 'run_bounded', side_effect=run), \
                redirect_stdout(stdout), redirect_stderr(stderr):
            self.assertEqual(watch.main(['probe']), 1)
        result = json.loads(stdout.getvalue())
        self.assertEqual({row['sid'] for row in result['sessions']}, {S1, S2})
        self.assertEqual([row['pid'] for row in result['unresolved']], [90])
        self.assertEqual(result['unresolved'][0]['profile'], 'unknown')
        self.assertNotIn('sid', result['unresolved'][0])
        self.assertEqual(stderr.getvalue(), '')

    def test_uuidless_wrapper_native_count_once_preserve_cwd_flags(self):
        graph = self.process_graph() + '\n90 2 ttys010 node /opt/bin/codex --model synthetic\n91 90 ttys010 /opt/vendor/codex --model synthetic'
        def run(command, deadline, counters):
            counters['commands'] += 1
            return graph if command[0] == '/bin/ps' else ''.join('p' + pid + '\nn/tmp/demo\n' for pid in command[3].split(','))
        with mock.patch.object(watch, 'run_bounded', side_effect=run):
            result = watch.observe()
        self.assertEqual(len(result['unresolved']), 1)
        self.assertEqual(result['unresolved'][0]['pid'], 90)
        self.assertIn('--model synthetic', result['unresolved'][0]['cmdline'])
        self.assertEqual(result['unresolved'][0]['cwd'], '/tmp/demo')
        self.assertNotIn('sid', result['unresolved'][0])
        self.assertEqual(result['counters']['lsof_calls'], 1)

    def test_uuid_in_model_is_not_session_identity(self):
        value = watch.cli_identity({'cmdline': 'codex --model ' + S1})
        self.assertIsNone(value[1])

    def test_noninteractive_and_other_context_clis_are_excluded(self):
        commands = [
            'claude --print --resume ' + S1 + ' synthetic-prompt',
            'claude -p -r ' + S1 + ' synthetic-prompt',
            'node /opt/bin/claude --print=true --resume=' + S1,
            'node /opt/bin/claude -cp --resume ' + S1,
            'claude -pd --resume ' + S1,
            'claude --background --resume ' + S1,
            'claude --bg --resume ' + S1,
            'claude --desktop --resume ' + S1,
            'claude --cloud synthetic --resume ' + S1,
            'claude --environment synthetic --resume ' + S1,
            'codex exec resume ' + S1,
            'node /opt/bin/codex --profile synthetic e resume ' + S1,
            'codex --model synthetic review ' + S1,
        ]
        for command in commands:
            with self.subTest(command=command):
                self.assertIsNone(watch.cli_identity({'cmdline': command}))

    def test_interactive_identity_respects_option_values_and_short_clusters(self):
        commands = [
            'claude --resume ' + S1,
            'claude --resume=' + S1,
            'node /opt/bin/claude --settings /tmp/settings/research.json --model synthetic -r ' + S1,
            "claude --system-prompt '-p' -r " + S1,
            'claude --system-prompt -p -r ' + S1,
            'claude --system-prompt resume -r ' + S1,
            'claude -dvp -r ' + S1,
            'claude -r' + S1,
            'codex --profile synthetic --model resume resume ' + S1,
            'codex --config resume resume ' + S1,
        ]
        for command in commands:
            with self.subTest(command=command):
                identity = watch.cli_identity({'cmdline': command})
                self.assertIsNotNone(identity)
                self.assertEqual(identity[1], S1)

    def test_prompt_fork_and_unknown_option_cannot_supply_current_identity(self):
        commands = [
            'claude --system-prompt resume ' + S1,
            'claude resume ' + S1,
            'claude discuss --resume ' + S1,
            'claude --resume ' + S1 + ' discuss --resume ' + S2,
            'claude --resume ' + S1 + ' synthetic-prompt',
            'codex resume ' + S1 + ' synthetic-prompt',
            'claude --resume ' + S1 + ' synthetic-prompt --print',
            'claude --resume ' + S1 + ' synthetic-prompt --fork-session',
            'claude --system-prompt "--resume" ' + S1,
            'claude --fork-session --resume ' + S1,
            'node /opt/bin/claude --resume ' + S1 + ' --fork-session',
            'claude --unknown-option --resume ' + S1,
            'claude --resume ' + S1 + ' --session-id ' + S2,
            'codex fork ' + S1,
            'codex --unknown-option resume ' + S1,
            'codex --model resume ' + S1,
        ]
        for command in commands:
            with self.subTest(command=command):
                identity = watch.cli_identity({'cmdline': command})
                self.assertIsNotNone(identity)
                self.assertIsNone(identity[1])

    def test_print_workers_on_real_shaped_tty_topology_are_not_backed_up(self):
        graph = self.process_graph() + '\n60 2 ttys006 node /opt/bin/claude -p --resume ' + S3 + ' synthetic-prompt\n61 60 ttys006 /opt/vendor/claude --print --resume ' + S3
        seen_pids = []
        def run(command, deadline, counters):
            counters['commands'] += 1
            if command[0] == '/bin/ps':
                return graph
            seen_pids.extend(command[3].split(','))
            return ''.join('p' + pid + '\nn/tmp/demo\n' for pid in command[3].split(','))
        with mock.patch.object(watch, 'run_bounded', side_effect=run):
            result = watch.observe()
        self.assertEqual({row['sid'] for row in result['sessions']}, {S1, S2})
        self.assertEqual(result['unresolved'], [])
        self.assertEqual(set(seen_pids), {'10', '20'})

    def test_failure_and_missing_cwd_are_not_empty_success(self):
        failed = subprocess.CompletedProcess([], 1, stdout='', stderr='synthetic failure')
        with mock.patch.object(watch.subprocess, 'run', return_value=failed):
            with self.assertRaises(ValueError):
                watch.observe()
        def run(command, deadline, counters):
            return self.process_graph() if command[0] == '/bin/ps' else 'p10\n'
        with mock.patch.object(watch, 'run_bounded', side_effect=run):
            with self.assertRaisesRegex(ValueError, 'cwd unavailable'):
                watch.observe()

    def test_batch_cwd_missing_multiple_partial_failure_and_deadline(self):
        for text in ('p10\nn/tmp/demo\n', 'p10\nn/tmp/demo\nn/tmp/second\np20\nn/tmp/demo\n', 'p10\nnrelative\np20\nn/tmp/demo\n'):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, 'cwd unavailable'):
                watch.parse_cwds(text, [10, 20])
        self.assertEqual(watch.parse_cwds('p10\nn/tmp/a\np20\nn/tmp/b\n', [10, 20]), {10: '/tmp/a', 20: '/tmp/b'})
        failed = subprocess.CompletedProcess([], 1, stdout='p10\nn/tmp/a\n', stderr='partial')
        with mock.patch.object(watch.subprocess, 'run', return_value=failed):
            with self.assertRaises(ValueError):
                watch.run_bounded(['/usr/sbin/lsof'], watch.time.monotonic() + 1, {'commands': 0})
        with mock.patch.object(watch.subprocess, 'run', side_effect=subprocess.TimeoutExpired('lsof', 1)):
            with self.assertRaises(subprocess.TimeoutExpired):
                watch.run_bounded(['/usr/sbin/lsof'], watch.time.monotonic() + 1, {'commands': 0})

    def test_deadline_and_corrupt_ps_fail(self):
        for text in ('', '1 2 ttys001', '1 0 ?? ghostty\n1 0 ?? ghostty'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                watch.parse_processes(text)
        with self.assertRaisesRegex(ValueError, 'deadline'):
            watch.run_bounded(['/bin/ps'], 0, {'commands': 0})


class SnapshotTest(unittest.TestCase):
    def test_command_total_requires_valid_atomic_categories(self):
        for invalid in (None, {}, {'ps_calls': None, 'lsof_calls': 1},
                        {'ps_calls': True, 'lsof_calls': 1}, {'ps_calls': -1, 'lsof_calls': 1},
                        {'ps_calls': 1, 'lsof_calls': 1, 'process_start_calls': None}):
            self.assertIsNone(watch._command_total(invalid))
        self.assertEqual(watch._command_total({'ps_calls': 1, 'lsof_calls': 1}), 2)
        self.assertEqual(watch._command_total({'ps_calls': 1, 'lsof_calls': 1, 'process_start_calls': 3}), 5)

    def test_cycle_telemetry_derives_total_commands_from_atomic_categories(self):
        self.run_cycle()
        path = self.state / 'watcher/last-cycle.json'
        raw = json.loads(path.read_text())
        self.assertNotIn('commands', raw['counters'])
        raw['counters']['commands'] = 999
        path.write_text(json.dumps(raw))
        self.assertEqual(watch.cycle_status(self.state)['counters']['commands'], 2)

    def test_manifest_stores_detail_not_derived_views_and_status_ignores_stale_count(self):
        self.run_cycle([session(S1), session(S2)])
        self.run_cycle([session(S1)], [unknown()])
        doc = json.loads(self.latest.read_text())
        for field in ('canonical_inventory', 'canonical_unresolved', 'retained_unverified',
                      'terminal_surface_count', 'other_terminals', 'coverage'):
            self.assertNotIn(field, doc)
        self.assertTrue(all(not {'status', 'age_hours', 'error', 'last_interaction'}.intersection(row)
                            for row in doc['sessions']))
        view = gs.load_snapshot(str(self.latest))
        self.assertEqual(view['coverage'], 'partial')
        self.assertTrue(all(row['status'] == 'unknown' for row in view['sessions']))
        self.assertEqual(sum(r.get('membership') == 'retained-unverified' for r in doc['sessions']), 1)
        doc['retained_unverified'] = 999  # a legacy aggregate cannot override the rows
        self.latest.write_text(json.dumps(doc))
        with mock.patch.object(watch, 'system_run', return_value=subprocess.CompletedProcess([], 1, '', '')), \
                mock.patch.object(watch, 'launch_target', return_value=self.state / 'agent.plist'):
            view = watch.status(self.state)['latest_snapshot']
        self.assertEqual((view['recorded_sessions'], view['identified_at_capture'], view['retained_unverified']), (2, 1, 1))

    def test_legacy_canonical_views_are_checked_but_not_written_again(self):
        self.run_cycle()
        doc = json.loads(self.latest.read_text())
        doc['canonical_inventory'] = watch.canonical(doc['sessions'], {})
        doc['canonical_unresolved'] = watch.canonical_unresolved(doc.get('unresolved', []))
        self.latest.write_text(json.dumps(doc))
        self.assertEqual(self.run_cycle()['state'], 'unchanged')
        self.assertEqual(self.run_cycle([session(S2)])['state'], 'changed')
        self.assertNotIn('canonical_inventory', json.loads(self.latest.read_text()))

    def test_partial_or_empty_legacy_canonical_view_is_not_new_format(self):
        self.run_cycle()
        clean = self.latest.read_bytes()
        for value in (None, [], {}):
            with self.subTest(value=value):
                doc = json.loads(clean)
                doc['canonical_inventory'] = value
                self.latest.write_text(json.dumps(doc))
                with self.assertRaisesRegex(ValueError, 'corrupt'):
                    self.run_cycle()
        doc = json.loads(clean)
        doc['canonical_unresolved'] = []
        self.latest.write_text(json.dumps(doc))
        with self.assertRaisesRegex(ValueError, 'corrupt'):
            self.run_cycle()

    def test_partial_automatic_cycle_does_not_import_other_terminal_membership(self):
        self.latest.parent.mkdir(parents=True)
        prior = {'scope': 'all-cli', 'sessions': [
            session(S1, terminal_owner='ghostty'),
            session(S2, terminal_owner='ghostty'),
            session(S3, terminal_owner='non-ghostty'),
            session('44444444-0000-7000-8000-000000000004'),
            session('55555555-0000-7000-8000-000000000005', terminal_owner=None),
            session('66666666-0000-7000-8000-000000000006', terminal_owner='')], 'unresolved': []}
        self.latest.write_text(json.dumps(prior))
        result = self.run_cycle([session(S1)], [unknown()])
        saved = json.loads(self.latest.read_text())
        self.assertEqual({r['sid'] for r in saved['sessions']}, {S1, S2})
        self.assertEqual(result['retained_unverified'], 1)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='ghostty-watch-test-')
        self.addCleanup(self.temp.cleanup)
        self.state = Path(self.temp.name) / '.ghostty-session'
        self.latest = self.state / 'snapshots/latest.json'

    def run_cycle(self, rows=None, unresolved=None, capture=None):
        stub = capture if capture is not None else {'captured': False}
        with mock.patch('ghostty_windows.capture_window_structure', return_value=stub):
            return watch.cycle(self.state, lambda deadline: observation(rows, unresolved))

    def layout(self, rows, titles=None, order=None):
        titles = titles or {}
        order = order or rows
        tabs = []
        for index, row in enumerate(order, 1):
            tabs.append({'tab_id': 'tab-' + row['sid'][:8], 'index': index,
                         'selected': index == 1, 'title_override': titles.get(row['sid'], ''),
                         'title': 'Automatic title', 'terminals': [{
                             'tty': '/dev/' + row['tty'], 'pid': str(100 + index),
                             'cwd': row['cwd'], 'title_override': '', 'title': 'Automatic title'}]})
        return {'captured': True, 'capture_channel': 'ghostty-applescript-dictionary',
                'windows': [{'id': 'window-1', 'name': 'Window', 'tabs': tabs}],
                'coverage': {'tabs': len(tabs), 'terminals': len(tabs)}}

    def archive_count(self):
        return len(list((self.state / 'snapshots').glob('snapshot-*.json')))

    def test_cold_and_warm_no_snapshot_write_but_timestamped_heartbeat(self):
        result = self.run_cycle()
        self.assertEqual(result['state'], 'changed')
        self.assertEqual(self.archive_count(), 1)
        before = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in self.latest.parent.glob('*') if path.is_file()}
        first = watch.cycle_status(self.state)
        with mock.patch.object(watch, 'atomic_manifest', side_effect=AssertionError('unchanged writer forbidden')), mock.patch.object(gs, 'snapshot_sessions', side_effect=AssertionError('body read forbidden')):
            self.assertEqual(self.run_cycle()['state'], 'unchanged')
        after = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in self.latest.parent.glob('*') if path.is_file()}
        self.assertEqual(before, after)
        heartbeat = watch.cycle_status(self.state)
        self.assertEqual(heartbeat['state'], 'unchanged')
        self.assertNotEqual(heartbeat['attempt_id'], first['attempt_id'])
        self.assertGreaterEqual(heartbeat['attempted_at'], first['attempted_at'])
        self.assertEqual(heartbeat['last_snapshot_change_at'], first['last_snapshot_change_at'])
        self.assertFalse(heartbeat['snapshot_changed'])
        self.assertNotIn('identified', heartbeat)
        for key in ('attempted_at', 'completed_at', 'last_successful_observation_at'):
            self.assertIsNotNone(datetime.fromisoformat(heartbeat[key]).tzinfo)
        lines = (self.state / 'watcher/cycles.jsonl').read_text().splitlines()
        self.assertEqual([json.loads(line)['state'] for line in lines], ['changed', 'unchanged'])
        self.assertEqual(self.latest.stat().st_mode & 0o777, 0o600)

    def test_first_auto_cycle_upgrades_same_manual_set_once(self):
        self.latest.parent.mkdir(parents=True)
        self.latest.write_text(json.dumps({'captured_at': '2026-01-01', 'sessions': [session()]}))
        self.assertEqual(self.run_cycle()['state'], 'changed')
        self.assertEqual(json.loads(self.latest.read_text())['kind'], watch.AUTO_KIND)
        self.assertEqual(self.run_cycle()['state'], 'unchanged')
        self.assertEqual(self.archive_count(), 1)

    def test_pid_tty_order_activity_false_diffs_vs_real_changes(self):
        rows = [session(S1), session(S2)]
        self.run_cycle(rows)
        changed_metadata = [dict(row, pid=900, tty='ttys099', age_hours=10, last_interaction='2099-01-01') for row in reversed(rows)]
        self.assertEqual(self.run_cycle(changed_metadata)['state'], 'unchanged')
        self.assertEqual(self.run_cycle([session(S1, cwd='/tmp/new'), session(S2)])['state'], 'changed')
        self.assertEqual(self.run_cycle([session(S1, cmdline='codex --profile synthetic resume ' + S1), session(S2)])['state'], 'changed')
        self.assertEqual(self.archive_count(), 3)

    def test_env_map_identity_and_frozen_restore_command(self):
        self.state.mkdir(parents=True)
        mapping = self.state / 'profile-env.json'
        mapping.write_text(json.dumps({'research': 'DEMO_ENV=one'}))
        row = session(S1, tool='claude', profile='research', cmdline='claude --settings /tmp/settings/research.json -r ' + S1)
        self.run_cycle([row])
        first = json.loads(self.latest.read_text())['sessions'][0]
        mapping.write_text(json.dumps({'research': 'DEMO_ENV=two'}))
        self.assertEqual(gs.restore_cmd(first), first['restore_command'])
        self.assertIn('DEMO_ENV=one', gs.restore_cmd(first))
        self.assertEqual(self.run_cycle([row])['state'], 'changed')
        self.assertIn('DEMO_ENV=two', json.loads(self.latest.read_text())['sessions'][0]['restore_command'])

    def test_nonempty_removals_retained_versions_and_empty_after_reboot(self):
        self.run_cycle([session(S1), session(S2)])
        self.assertEqual(self.run_cycle([session(S1)])['state'], 'changed')
        before = self.latest.read_bytes()
        with self.assertRaisesRegex(ValueError, 'no identified'):
            self.run_cycle([])
        self.assertEqual(self.latest.read_bytes(), before)
        self.assertEqual(self.archive_count(), 2)
        self.assertEqual(len(json.loads(before)['sessions']), 1)

    def test_ghostty_quit_is_quiet_stand_down_but_empty_live_app_is_unknown(self):
        self.run_cycle()
        before = self.latest.read_bytes()
        absent = observation([])
        absent['ghostty_processes'] = 0
        with mock.patch.object(watch, 'atomic_manifest', side_effect=AssertionError('stand-down write')), mock.patch.object(watch, 'report_error', side_effect=AssertionError('stand-down log')):
            result = watch.cycle(self.state, lambda deadline: absent)
            self.assertEqual(result['state'], 'stand-down')
        self.assertEqual(self.latest.read_bytes(), before)
        with self.assertRaisesRegex(ValueError, 'no identified'):
            self.run_cycle([])

    def test_partial_observation_saves_known_and_preserves_prior_missing(self):
        self.run_cycle([session(S1), session(S2)])
        successful_at = watch.cycle_status(self.state)['last_successful_observation_at']
        result = self.run_cycle([session(S1), session(S3)], [unknown()])
        self.assertEqual(result['state'], 'changed')
        self.assertEqual(result['retained_unverified'], 1)
        doc = json.loads(self.latest.read_text())
        self.assertEqual({row['sid'] for row in doc['sessions']}, {S1, S2, S3})
        self.assertNotIn('coverage', doc)
        self.assertEqual(gs.snapshot_coverage(doc), 'partial')
        self.assertEqual(len(doc['unresolved']), 1)
        heartbeat = watch.cycle_status(self.state)
        self.assertEqual(heartbeat['state'], 'partial')
        self.assertEqual((result['identified'], result['sessions']), (2, 3))
        for field in ('identified', 'sessions', 'unresolved', 'retained_unverified'):
            self.assertNotIn(field, heartbeat)
        stored = json.loads((self.state / 'watcher/last-cycle.json').read_text())
        for field in ('identified', 'sessions', 'unresolved', 'retained_unverified',
                      'coverage', 'snapshot_changed'):
            self.assertNotIn(field, stored)
        self.assertEqual(heartbeat['last_successful_observation_at'], successful_at)
        self.assertIn('unresolved', heartbeat['error'])
        self.assertEqual(self.run_cycle([session(S1), session(S3)], [unknown(pid=800, tty='ttys099')])['state'], 'unchanged')
        # A later complete nonempty observation can record genuine removals.
        self.run_cycle([session(S1), session(S3)])
        self.assertEqual({row['sid'] for row in json.loads(self.latest.read_text())['sessions']}, {S1, S3})

    def test_retained_membership_upgrade_is_a_snapshot_change(self):
        self.run_cycle([session(S1), session(S2)])
        self.run_cycle([session(S1)], [unknown()])
        result = self.run_cycle([session(S1), session(S2)], [unknown()])
        self.assertEqual(result['state'], 'changed')
        self.assertEqual(result['retained_unverified'], 0)
        self.assertFalse(any(row.get('membership') == 'retained-unverified'
                             for row in json.loads(self.latest.read_text())['sessions']))

    def test_native_process_timeout_keeps_timeout_classification(self):
        with mock.patch.object(watch, 'observe', side_effect=subprocess.TimeoutExpired('synthetic ps', 15)):
            with self.assertRaisesRegex(gs.RecoveryError, 'deadline expired'):
                watch.cycle(self.state)
        self.assertEqual(watch.cycle_status(self.state)['state'], 'timeout')

    def test_failure_timeout_and_stand_down_keep_positive_bounded_telemetry(self):
        self.run_cycle()
        before = self.latest.read_bytes()
        successful_at = watch.cycle_status(self.state)['last_successful_observation_at']
        for error, expected in ((OSError('synthetic denied'), 'failure'),
                                (subprocess.TimeoutExpired('synthetic ps', 15), 'timeout')):
            with self.assertRaises(type(error)):
                watch.cycle(self.state, mock.Mock(side_effect=error))
            record = watch.cycle_status(self.state)
            self.assertEqual(record['state'], expected)
            self.assertEqual(record['last_successful_observation_at'], successful_at)
            self.assertNotIn('identified', record)
            self.assertTrue(record['error'])
            self.assertEqual(self.latest.read_bytes(), before)
        absent = dict(observation([]), ghostty_processes=0)
        watch.cycle(self.state, lambda deadline: absent)
        self.assertEqual(watch.cycle_status(self.state)['state'], 'stand-down')
        log = self.state / 'watcher/cycles.jsonl'
        log.write_bytes(b'x' * (watch.MAX_LOG_BYTES + 100))
        self.run_cycle()
        self.assertLessEqual(log.stat().st_size, watch.MAX_LOG_BYTES)
        self.assertEqual(json.loads(log.read_text().splitlines()[-1])['state'], 'unchanged')

    def test_opaque_partial_cycle_roundtrip_ignores_pid_tty_and_retains_known(self):
        self.run_cycle([session(S1), session(S2)])
        result = self.run_cycle([session(S1), session(S3)], [opaque_unknown()])
        self.assertEqual(result['state'], 'changed')
        self.assertEqual(result['retained_unverified'], 1)
        doc = json.loads(self.latest.read_text())
        self.assertEqual({row['sid'] for row in doc['sessions']}, {S1, S2, S3})
        self.assertEqual(doc['unresolved'][0]['profile'], 'unknown')
        self.assertNotIn('sid', doc['unresolved'][0])
        self.assertNotIn('restore_command', doc['unresolved'][0])
        self.assertNotIn('canonical_unresolved', doc)
        opaque = watch.canonical_unresolved(doc['unresolved'])[0]
        self.assertEqual(opaque['raw_command'], doc['unresolved'][0]['cmdline'])
        self.assertEqual(opaque['parse_status'], 'opaque')
        self.assertEqual(opaque['profile'], 'unknown')
        self.assertNotIn('argv', opaque)
        self.assertNotIn('sid', opaque)
        self.assertNotIn('restore_command', opaque)
        before = {path: (path.read_bytes(), path.stat().st_mtime_ns)
                  for path in (self.state / 'snapshots').glob('*.json')}
        with mock.patch.object(watch, 'atomic_manifest', side_effect=AssertionError('unchanged writer forbidden')):
            self.assertEqual(self.run_cycle([session(S1, pid=800, tty='ttys099'), session(S3)],
                                            [opaque_unknown(pid=900, tty='ttys098')])['state'], 'unchanged')
        after = {path: (path.read_bytes(), path.stat().st_mtime_ns)
                 for path in (self.state / 'snapshots').glob('*.json')}
        self.assertEqual(after, before)
        self.run_cycle([session(S1), session(S3)])
        self.assertEqual({row['sid'] for row in json.loads(self.latest.read_text())['sessions']}, {S1, S3})
        self.assertEqual(self.archive_count(), 3)

    def test_parseable_canonical_is_unchanged_and_opaque_marker_is_not_trusted(self):
        parseable = unknown(reason='CLI argv unavailable: unparseable process command',
                            parse_status='opaque', raw_command='forged replay text')
        expected = [{'tool': 'codex', 'cwd': '/tmp/unknown', 'profile': 'direct',
                     'argv': ['--model', 'synthetic']}]
        self.assertEqual(watch.canonical_unresolved([parseable]), expected)
        opaque = watch.canonical_unresolved([opaque_unknown()])
        self.assertEqual(opaque, [{'tool': 'codex', 'cwd': '/tmp/unknown', 'profile': 'unknown',
                                   'raw_command': '/opt/vendor/codex --model synthetic prompt-with-quote"',
                                   'parse_status': 'opaque'}])
        with self.assertRaisesRegex(ValueError, 'invalid unresolved'):
            watch.canonical_unresolved([dict(parseable, cmdline='/bin/zsh prompt-with-quote"')])

    def test_partial_cold_start_is_useful_without_guessed_ids(self):
        result = self.run_cycle([session(S1)], [unknown()])
        self.assertEqual(result['state'], 'changed')
        doc = json.loads(self.latest.read_text())
        self.assertEqual(len(doc['sessions']), 1)
        self.assertNotIn('sid', doc['unresolved'][0])
        self.assertEqual(doc['liveness'], 'not-observed')
        self.assertNotIn('status', doc['sessions'][0])
        self.assertEqual(gs.load_snapshot(str(self.latest))['sessions'][0]['status'], 'unknown')

    def test_corrupt_empty_and_missing_prior_are_distinct(self):
        self.latest.parent.mkdir(parents=True)
        self.latest.write_text('{broken')
        before = self.latest.read_bytes()
        with self.assertRaises(ValueError):
            self.run_cycle()
        self.assertEqual(self.latest.read_bytes(), before)
        self.latest.write_text(json.dumps({'sessions': []}))
        self.assertEqual(self.run_cycle()['state'], 'changed')
        before = self.latest.read_bytes()
        # Interrupted deletion of latest must not silently start over old archives.
        self.latest.unlink()
        with self.assertRaisesRegex(ValueError, 'archives remain'):
            self.run_cycle()
        self.assertFalse(self.latest.exists())
        self.latest.write_bytes(before)
        value = json.loads(before)
        value['canonical_inventory'] = watch.canonical(value['sessions'], {})
        value['canonical_unresolved'] = watch.canonical_unresolved(value.get('unresolved', []))
        value['canonical_inventory'][0]['cwd'] = '/tmp/corrupt'
        self.latest.write_text(json.dumps(value))
        corrupt = self.latest.read_bytes()
        with self.assertRaisesRegex(ValueError, 'corrupt'):
            self.run_cycle()
        self.assertEqual(self.latest.read_bytes(), corrupt)

    def test_atomic_failure_preserves_useful_latest_and_lock_contention(self):
        self.run_cycle()
        before = self.latest.read_bytes()
        real_write = watch.atomic_manifest
        def fail_latest(path, doc, **kwargs):
            if Path(path) == self.latest:
                raise OSError('synthetic atomic failure')
            return real_write(path, doc, **kwargs)
        with mock.patch.object(watch, 'atomic_manifest', side_effect=fail_latest):
            with self.assertRaises(OSError):
                self.run_cycle([session(S2)])
        self.assertEqual(self.latest.read_bytes(), before)
        with storage.snapshot_lock(self.state):
            with self.assertRaisesRegex(ValueError, 'another writer'):
                self.run_cycle()
            with mock.patch.object(gs, 'SNAP_DIR', str(self.latest.parent)), \
                 mock.patch('ghostty_windows.capture_window_structure', return_value={'captured': False}):
                with self.assertRaisesRegex(ValueError, 'another writer'):
                    gs.write_snapshot([session(S2)])
        self.assertEqual(self.latest.read_bytes(), before)

    def test_automatic_manifest_carries_window_structure_on_publish(self):
        block = {'captured': True, 'capture_channel': 'ghostty-applescript-dictionary',
                 'coverage': {'tabs': 1, 'terminals': 1, 'sessions_matched': 0,
                              'unmapped_tab_ttys': [], 'sessions_without_tab': []},
                 'windows': [{'id': 'w1', 'name': 'W', 'tabs': []}]}
        summary = self.run_cycle([session(S1)], capture=dict(block))
        self.assertEqual(summary['state'], 'changed')
        doc = json.loads(self.latest.read_text())
        self.assertEqual(doc['window_tab_mapping'], 'known')
        self.assertEqual(doc['windows']['captured'], True)

    def test_automatic_manifest_records_capture_failure(self):
        self.run_cycle([session(S1)])
        doc = json.loads(self.latest.read_text())
        self.assertFalse(doc['windows']['captured'])
        self.assertEqual(doc['window_tab_mapping'], 'unknown')
        record = json.loads((self.latest.parent.parent / 'watcher' / 'last-cycle.json').read_text())
        self.assertIn('deploy', record)

    def test_partial_snapshot_does_not_bind_archived_tty_to_a_new_shell(self):
        live = session(S1)
        old = session(S2, tty='ttys002')
        self.run_cycle([live, old], capture=self.layout([live, old]))
        observation_now = observation([live], [unknown()])
        observation_now['terminal_inventory'] = [{'tty': 'ttys002', 'kind': 'other', 'cwd': '/tmp'}]
        with mock.patch('ghostty_windows.capture_window_structure', return_value=self.layout([live, old])):
            result = watch.cycle(self.state, lambda deadline: observation_now)
        self.assertEqual(result['retained_unverified'], 1)
        saved = json.loads(self.latest.read_text())
        self.assertEqual(next(r['membership'] for r in saved['sessions'] if r['sid'] == S2),
                         'retained-unverified')
        tabs = saved['windows']['windows'][0]['tabs']
        self.assertEqual(tabs[0]['terminals'][0]['session']['sid'], S1)
        self.assertIsNone(tabs[1]['terminals'][0]['session'])

    def test_title_set_edit_and_clear_each_publish_once(self):
        rows = [session(S1)]
        first = self.layout(rows, {S1: 'Synthetic group'})
        self.assertEqual(self.run_cycle(rows, capture=first)['state'], 'changed')
        self.assertEqual(self.run_cycle(rows, capture=first)['state'], 'unchanged')
        renamed = self.layout(rows, {S1: 'Renamed group'})
        self.assertEqual(self.run_cycle(rows, capture=renamed)['state'], 'changed')
        self.assertEqual(self.run_cycle(rows, capture=renamed)['state'], 'unchanged')
        cleared = self.layout(rows)
        self.assertEqual(self.run_cycle(rows, capture=cleared)['state'], 'changed')
        self.assertEqual(self.run_cycle(rows, capture=cleared)['state'], 'unchanged')
        self.assertEqual(self.archive_count(), 3)
        self.assertEqual(json.loads(self.latest.read_text())['windows']['windows'][0]['tabs'][0]['title_override'], '')

    def test_reorder_publishes_but_ephemeral_window_metadata_does_not(self):
        rows = [session(S1), dict(session(S2), tty='ttys002')]
        first = self.layout(rows)
        self.run_cycle(rows, capture=first)
        ephemeral = json.loads(json.dumps(first))
        ephemeral['windows'][0]['id'] = 'replacement-window'
        ephemeral['windows'][0]['tabs'][0]['tab_id'] = 'replacement-tab'
        ephemeral['windows'][0]['tabs'][0]['selected'] = False
        ephemeral['windows'][0]['tabs'][0]['title'] = 'Different automatic title'
        ephemeral['windows'][0]['tabs'][0]['terminals'][0]['pid'] = '999'
        self.assertEqual(self.run_cycle(rows, capture=ephemeral)['state'], 'unchanged')
        reordered = self.layout(rows, order=[rows[1], rows[0]])
        self.assertEqual(self.run_cycle(rows, capture=reordered)['state'], 'changed')
        saved_tabs = json.loads(self.latest.read_text())['windows']['windows'][0]['tabs']
        self.assertEqual([tab['terminals'][0]['session']['sid'] for tab in saved_tabs], [S2, S1])

    def test_capture_failure_never_erases_layout_and_recovery_refreshes_provenance(self):
        first_row = session(S1)
        second_row = dict(session(S2), tty='ttys002')
        known = self.layout([first_row], {S1: 'Synthetic group'})
        self.run_cycle([first_row], capture=known)
        before = self.latest.read_bytes()
        self.assertEqual(self.run_cycle([first_row], capture={'captured': False})['state'], 'unchanged')
        self.assertEqual(self.latest.read_bytes(), before)
        self.assertEqual(self.run_cycle([first_row, second_row], capture={'captured': False, 'reason': 'synthetic unavailable'})['state'], 'changed')
        inherited = json.loads(self.latest.read_text())
        self.assertEqual(inherited['window_tab_mapping'], 'unknown')
        self.assertTrue(inherited['windows']['carried_forward'])
        self.assertEqual(inherited['windows']['windows'][0]['tabs'][0]['title_override'], 'Synthetic group')
        self.assertEqual(self.run_cycle([first_row, second_row], capture=known)['state'], 'changed')
        refreshed = json.loads(self.latest.read_text())
        self.assertEqual(refreshed['window_tab_mapping'], 'known')
        self.assertNotIn('carried_forward', refreshed['windows'])
        self.assertEqual(self.run_cycle([first_row, second_row], capture=known)['state'], 'unchanged')
        self.assertEqual(self.archive_count(), 3)

    def test_successful_capture_backfills_layout_without_inventory_change(self):
        rows = [session(S1)]
        self.run_cycle(rows)
        self.assertEqual(self.run_cycle(rows, capture=self.layout(rows))['state'], 'changed')
        self.assertEqual(json.loads(self.latest.read_text())['window_tab_mapping'], 'known')

    def test_automatic_full_selection_manual_active_default_unchanged(self):
        self.run_cycle([session(S1), session(S2)])
        args = argparse.Namespace(snapshot=str(self.latest), only=None, all=False, stale_too=False, dry_run=True, reconcile_seconds=0)
        with mock.patch.object(gs, 'list_sessions', return_value=[]), mock.patch.object(gs, '_paste_tab') as paste, redirect_stdout(io.StringIO()) as output:
            self.assertEqual(gs.cmd_restore(args), 0)
        self.assertIn('selected 2 sessions', output.getvalue()); paste.assert_not_called()
        doc = json.loads(self.latest.read_text()); doc.pop('kind')
        doc['sessions'][0]['status'] = 'active'
        self.latest.write_text(json.dumps(doc))
        with mock.patch.object(gs, 'list_sessions', return_value=[]), redirect_stdout(io.StringIO()) as output:
            self.assertEqual(gs.cmd_restore(args), 0)
        self.assertIn('selected 1 sessions', output.getvalue())

    def test_history_growth_cold_warm_delta_never_opens_transcripts(self):
        real_builtin_open, real_io_open = builtins.open, io.open
        history_reads = []
        def check_path(path):
            if isinstance(path, (str, os.PathLike)) and any(part in ('.codex', '.claude') for part in Path(path).parts):
                history_reads.append(str(path))
                raise AssertionError('history body read forbidden')
        def guarded_builtin(path, *args, **kwargs):
            check_path(path)
            return real_builtin_open(path, *args, **kwargs)
        def guarded_io(path, *args, **kwargs):
            check_path(path)
            return real_io_open(path, *args, **kwargs)
        for count in (1, 1000):
            history = Path(self.temp.name) / ('.codex' if count == 1 else '.claude') / 'sessions'
            history.mkdir(parents=True)
            for index in range(count):
                (history / f'synthetic-{index}.jsonl').write_text('{"type":"synthetic"}\n')
            history_reads.clear()
            with mock.patch.object(builtins, 'open', guarded_builtin), mock.patch.object(io, 'open', guarded_io), mock.patch.object(sqlite3, 'connect', side_effect=AssertionError('history SQL forbidden')), mock.patch.object(gs, 'codex_liveness', side_effect=AssertionError('history read')), mock.patch.object(gs, 'claude_liveness', side_effect=AssertionError('history read')), mock.patch('ghostty_windows.capture_window_structure', return_value={'captured': False}):
                cold = watch.cycle(self.state / str(count), lambda deadline: observation())
                warm = watch.cycle(self.state / str(count), lambda deadline: observation())
                delta = watch.cycle(self.state / str(count), lambda deadline: observation([session(S2)]))
                self.assertEqual(history_reads, [])
                # Calibrate the instrument on actual forbidden body/SQL reads.
                with self.assertRaisesRegex(AssertionError, 'history body'):
                    (history / 'synthetic-0.jsonl').read_text()
                with self.assertRaisesRegex(AssertionError, 'history SQL'):
                    sqlite3.connect(history / 'synthetic.sqlite')
                self.assertEqual(len(history_reads), 1)
            self.assertEqual([cold['state'], warm['state'], delta['state']], ['changed', 'unchanged', 'changed'])
            self.assertEqual([r['counters']['history_body_reads'] for r in (cold, warm, delta)], [0, 0, 0])
            self.assertEqual([r['counters']['commands'] for r in (cold, warm, delta)], [2, 2, 2])


class AutomaticNativeIdentityTest(unittest.TestCase):
    def test_scheduled_path_resolves_real_shaped_metadata_and_keeps_ambiguity_unknown(self):
        with tempfile.TemporaryDirectory(prefix='ghostty-native-identity-') as temporary:
            home = Path(temporary)
            state = home / 'state'
            cwd = '/tmp/demo'
            started = datetime(2026, 11, 5, 8, 0).timestamp()
            day = datetime.fromtimestamp(started).strftime('%Y/%m/%d')
            codex_bucket = home / '.codex/sessions' / day
            codex_bucket.mkdir(parents=True)
            name = 'rollout-' + datetime.fromtimestamp(started).strftime('%Y-%m-%dT%H-%M-%S') + '-'
            codex_file = codex_bucket / (name + S2 + '.jsonl')
            codex_file.write_text(json.dumps({'type': 'session_meta', 'payload': {'id': S2, 'cwd': cwd}}) + '\n')
            claude_bucket = home / '.claude/projects/-tmp-demo'
            claude_bucket.mkdir(parents=True)
            claude_file = claude_bucket / (S3 + '.jsonl')
            claude_file.write_text(json.dumps({'cwd': cwd, 'sessionId': S3}) + '\n')
            graph = ('1 0 ?? /Applications/Ghostty.app/Contents/MacOS/ghostty\n'
                     '2 1 ttys001 /bin/zsh\n10 2 ttys001 codex resume ' + S1 + '\n'
                     '20 2 ttys002 node /opt/bin/codex --model synthetic\n'
                     '21 20 ttys002 /opt/vendor/codex --model synthetic\n'
                     '30 2 ttys003 claude --model synthetic')
            def run(command, deadline, counters):
                counters['commands'] += 1
                if command[0] == '/bin/ps':
                    return graph
                return ''.join('p' + pid + '\nn' + cwd + '\n' for pid in command[3].split(','))
            with mock.patch.object(watch, 'run_bounded', side_effect=run), \
                    mock.patch.object(gs, 'HOME', str(home)), \
                    mock.patch('ghostty_windows.capture_window_structure', return_value={'captured': False}), \
                    mock.patch.object(gs, '_codex_home', return_value=home / '.codex'), \
                    mock.patch.object(gs, '_proc_start', return_value=started), \
                    mock.patch.object(gs, '_stat_birth_mtime', return_value=(started + 1, started + 1)), \
                    mock.patch.object(gs, 'history_reader', side_effect=AssertionError('automatic index lookup forbidden')), \
                    mock.patch.object(gs, 'snapshot_sessions', side_effect=AssertionError('automatic liveness forbidden')):
                result = watch.cycle(state)
                self.assertEqual(result['identified'], 3)
                self.assertEqual(result['counters']['uuidless_resolved'], 2)
                doc = json.loads((state / 'snapshots/latest.json').read_text())
                self.assertEqual({row['sid'] for row in doc['sessions']}, {S1, S2, S3})
                self.assertEqual(len(doc['terminal_inventory']), 3)
                self.assertNotIn('terminal_surface_count', doc)
                self.assertEqual(watch.cycle(state)['state'], 'unchanged')
                # A second equal-distance valid transcript makes identity unknown,
                # rather than choosing its ID or classifying retained S2 as live.
                duplicate = codex_bucket / (name + '44444444-0000-7000-8000-000000000004.jsonl')
                duplicate.write_text(json.dumps({'type': 'session_meta', 'payload': {
                    'id': '44444444-0000-7000-8000-000000000004', 'cwd': cwd}}) + '\n')
                partial = watch.cycle(state)
                self.assertEqual((partial['identified'], partial['unresolved'], partial['retained_unverified']), (2, 1, 1))
                self.assertEqual(watch.cycle_status(state)['state'], 'partial')
                # Broken/missing candidate evidence stays unknown without an index
                # or raw history fallback. Previous recoverable backup is retained.
                duplicate.unlink()
                codex_file.write_text('{"type":"session_meta","payload":{"id":"mismatch"}}\n')
                claude_file.unlink()
                broken = watch.cycle(state)
                self.assertEqual((broken['identified'], broken['unresolved']), (1, 2))


class InstallSupervisorTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='ghostty-install-test-')
        self.addCleanup(self.temp.cleanup)
        self.state = Path(self.temp.name) / '.ghostty-session'
        self.target = Path(self.temp.name) / 'LaunchAgents' / (watch.LABEL + '.plist')

    def test_calendar_owned_interpreter_and_no_keepalive(self):
        self.assertEqual(watch.DEFAULT_EVERY_MINUTES, 10)
        definition = watch.calendar_definition(self.state)
        self.assertEqual(definition['ProgramArguments'][0], str(self.state / 'watcher/venv/bin/python'))
        self.assertEqual(definition['StartCalendarInterval'], [{'Minute': minute} for minute in range(0, 60, 10)])
        self.assertTrue(definition['RunAtLoad'])
        self.assertNotIn('KeepAlive', definition)
        self.assertNotIn('StartInterval', definition)
        self.assertNotIn('uv', definition['ProgramArguments'])

    def test_install_idempotent_and_stop_keeps_snapshots(self):
        calls = []
        loaded = False
        def run(command, check=True):
            nonlocal loaded
            calls.append(command)
            if 'print-disabled' in command:
                return subprocess.CompletedProcess(command, 0, stdout='"' + watch.LABEL + '" => true', stderr='')
            if 'bootstrap' in command:
                loaded = True
            if 'bootout' in command:
                loaded = False
            if command[:2] == ['/bin/launchctl', 'print']:
                return subprocess.CompletedProcess(command, 0 if loaded else 1, stdout=str(watch.owned_interpreter(self.state)) + '\n' + str(watch.owned_script(self.state)) + '\n' + active_calendar(range(0, 60, 10)), stderr='')
            if 'venv' in command:
                interpreter = watch.owned_interpreter(self.state)
                interpreter.parent.mkdir(parents=True, exist_ok=True)
                interpreter.write_text('synthetic runtime')
            return subprocess.CompletedProcess(command, 0, stdout='ok', stderr='')
        with mock.patch.object(watch, 'launch_target', return_value=self.target), mock.patch.object(watch, 'system_run', side_effect=run), mock.patch.object(watch.shutil, 'which', return_value='/opt/bin/uv'):
            first = watch.install(self.state, apply=True)
            before = self.target.read_bytes()
            second = watch.install(self.state, apply=True)
            self.assertTrue(first['installed']); self.assertTrue(second['installed'])
            for filename in ('ghostty_watch.py', 'ghostty_session.py', 'ghostty_storage.py'):
                self.assertEqual((self.state / 'watcher/scripts' / filename).read_bytes(),
                                 (Path(watch.__file__).parent / filename).read_bytes())
            stamp = json.loads((self.state / 'watcher' / 'install-source.json').read_text())
            self.assertEqual(stamp['source_dir'], str(Path(watch.__file__).parent))
            self.assertIn('ghostty_windows.py', stamp['files'])
            self.assertEqual(before, self.target.read_bytes())
            self.assertEqual(sum('bootstrap' in call for call in calls), 1)
            self.assertEqual(sum('venv' in call for call in calls), 1)
            archive = self.state / 'snapshots' / 'snapshot-test.json'
            archive.parent.mkdir(parents=True); archive.write_text('synthetic backup')
            self.assertTrue(watch.stop()['disabled_across_login'])
            self.assertEqual(archive.read_text(), 'synthetic backup')
            self.assertTrue(self.target.exists())

    def test_cli_default_and_explicit_cadences_reach_installer(self):
        for supplied, expected in ((None, 10), (1, 1), (5, 5), (10, 10), (15, 15), (30, 30)):
            argv = ['install', '--state-dir', str(self.state)]
            if supplied is not None:
                argv += ['--every-minutes', str(supplied)]
            with self.subTest(interval=supplied), mock.patch.object(watch, 'install', return_value={}) as install, redirect_stdout(io.StringIO()):
                self.assertEqual(watch.main(argv), 0)
                install.assert_called_once_with(self.state, expected, False)

    def test_calendar_readback_only_trusts_supported_calendar_descriptors(self):
        minutes = list(range(0, 60, 10))
        self.assertEqual(watch.active_calendar_minutes(active_calendar(minutes)), minutes)
        other = active_calendar([7], 'com.apple.launchd.other-event')
        mixed = active_calendar(minutes).replace('\n}\n', '\n}\n', 1)
        mixed = mixed.rsplit('}', 1)[0] + other.split('{', 1)[1]
        self.assertEqual(watch.active_calendar_minutes(mixed), minutes)
        bad = ['', '"Minute" => 10', other, 'event triggers = {}',
               active_calendar([60]), active_calendar([0, 0]),
               active_calendar([0]).replace('"Minute" => 0', '"Minute" => 0\n"Hour" => 12'),
               active_calendar([0]).replace('descriptor = {', 'unknown = {')]
        for value in bad:
            with self.subTest(text=value):
                self.assertIsNone(watch.active_calendar_minutes(value))
        for definition in ({}, {'StartCalendarInterval': None}, {'StartCalendarInterval': []},
                           {'StartCalendarInterval': [{'Minute': True}]}, {'StartCalendarInterval': [{'Hour': 1}]}):
            self.assertIsNone(watch.calendar_minutes(definition))

    def test_status_reports_matching_mismatching_and_unknown_active_disk_state(self):
        self.target.parent.mkdir(parents=True)
        self.target.write_bytes(plistlib.dumps(watch.calendar_definition(self.state)))
        for text, expected in ((active_calendar(range(0, 60, 10)), True), (active_calendar(range(0, 60, 5)), False), ('unrecognized schedule', 'unknown')):
            active = subprocess.CompletedProcess([], 0, stdout=text, stderr='')
            with mock.patch.object(watch, 'launch_target', return_value=self.target), mock.patch.object(watch, 'system_run', return_value=active):
                self.assertEqual(watch.status(self.state)['schedule']['match'], expected)
        self.target.unlink()
        result = watch.schedule_readback(self.target, active_calendar(range(0, 60, 10)))
        self.assertEqual(result['disk_minutes'], 'unknown')
        self.assertEqual(result['active_minutes'], list(range(0, 60, 10)))
        self.assertEqual(result['match'], 'unknown')
        self.target.write_bytes(b'corrupt plist')
        self.assertEqual(watch.schedule_readback(self.target, '')['match'], 'unknown')

    def test_install_rejects_unknown_or_wrong_active_calendar(self):
        interpreter = watch.owned_interpreter(self.state)
        interpreter.parent.mkdir(parents=True); interpreter.write_text('synthetic runtime')
        for text in ('unknown calendar format', active_calendar(range(0, 60, 1))):
            def run(command, check=True):
                if command[:2] == ['/bin/launchctl', 'print']:
                    return subprocess.CompletedProcess(command, 0, stdout=str(interpreter) + '\n' + str(watch.owned_script(self.state)) + '\n' + text, stderr='')
                return subprocess.CompletedProcess(command, 0, stdout='ok', stderr='')
            with self.subTest(schedule=text), mock.patch.object(watch, 'launch_target', return_value=self.target), mock.patch.object(watch, 'system_run', side_effect=run):
                with self.assertRaisesRegex(ValueError, 'calendar'):
                    watch.install(self.state, apply=True)

    def test_foreign_existing_agent_and_dry_run_are_safe(self):
        with mock.patch.object(watch, 'launch_target', return_value=self.target), mock.patch.object(watch, 'system_run') as run:
            watch.install(self.state, apply=False)
            run.assert_not_called(); self.assertFalse(self.state.exists())
            self.target.parent.mkdir(parents=True)
            self.target.write_bytes(plistlib.dumps({'Label': 'foreign', 'ProgramArguments': ['/tmp/other']}))
            with self.assertRaisesRegex(ValueError, 'not this managed'):
                watch.install(self.state, apply=True)
            run.assert_not_called()

    def test_failure_log_is_bounded_and_positive_error_is_observable(self):
        path = self.state / 'watcher/err.log'
        path.parent.mkdir(parents=True)
        path.write_bytes(b'x' * (watch.MAX_LOG_BYTES + 1))
        with redirect_stderr(io.StringIO()) as output:
            watch.report_error(self.state, 'synthetic deadline failure')
        self.assertIn('synthetic deadline failure', path.read_text())
        self.assertIn('unknown', output.getvalue())
        self.assertLess(path.stat().st_size, 4096)

    def test_supervisor_deadline_kills_worker_group_and_reports_unknown(self):
        interpreter = watch.owned_interpreter(self.state)
        interpreter.parent.mkdir(parents=True); interpreter.write_text('synthetic')
        script = watch.owned_script(self.state)
        script.parent.mkdir(parents=True); script.write_text('synthetic')
        process = mock.Mock(pid=999, returncode=1)
        process.communicate.side_effect = [subprocess.TimeoutExpired('synthetic worker', 15), ('', '')]
        with mock.patch.object(watch.subprocess, 'Popen', return_value=process) as launch, mock.patch.object(watch.os, 'killpg') as kill:
            with self.assertRaisesRegex(ValueError, 'supervisor deadline'):
                watch.supervise(self.state)
        self.assertEqual(launch.call_args.args[0][0], str(interpreter))
        self.assertTrue(launch.call_args.kwargs['start_new_session'])
        kill.assert_called_once_with(999, watch.signal.SIGKILL)
        telemetry = watch.cycle_status(self.state)
        self.assertEqual(telemetry['state'], 'timeout')
        self.assertTrue(telemetry['attempted_at'])
        self.assertTrue(telemetry['completed_at'])

    def test_worker_failure_and_missing_runtime_are_timestamped(self):
        with self.assertRaisesRegex(ValueError, 'runtime missing'):
            watch.supervise(self.state)
        self.assertEqual(watch.cycle_status(self.state)['state'], 'failure')
        interpreter = watch.owned_interpreter(self.state)
        interpreter.parent.mkdir(parents=True)
        interpreter.write_text('synthetic')
        script = watch.owned_script(self.state)
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_text('synthetic')
        process = mock.Mock(pid=999, returncode=1)
        process.communicate.return_value = ('', 'synthetic startup failure')
        with mock.patch.object(watch.subprocess, 'Popen', return_value=process):
            with self.assertRaisesRegex(ValueError, 'startup failure'):
                watch.supervise(self.state)
        self.assertIn('startup failure', watch.cycle_status(self.state)['error'])




class DeployFreshnessTest(unittest.TestCase):
    """deploy_freshness compares installed copies against the recorded source."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='ghostty-deploy-test-')
        self.state = Path(self.temp.name) / 'state'
        (self.state / 'watcher' / 'scripts').mkdir(parents=True)
        self.source = Path(self.temp.name) / 'src'
        self.source.mkdir()
        stamp = {'source_dir': str(self.source),
                 'installed_at': '2026-11-17T00:00:00+00:00',
                 'files': {'ghostty_watch.py': 'x', 'ghostty_windows.py': 'y'}}
        (self.state / 'watcher' / 'install-source.json').write_text(json.dumps(stamp))

    def tearDown(self):
        self.temp.cleanup()

    def test_current_when_copies_match_source(self):
        for name in ('ghostty_watch.py', 'ghostty_windows.py'):
            (self.source / name).write_bytes(b'same')
            (self.state / 'watcher' / 'scripts' / name).write_bytes(b'same')
        self.assertEqual(watch.deploy_freshness(self.state)['deploy'], 'current')

    def test_failed_and_timed_out_rounds_persist_current_deploy(self):
        for name in ('ghostty_watch.py', 'ghostty_windows.py'):
            (self.source / name).write_bytes(b'same')
            (self.state / 'watcher' / 'scripts' / name).write_bytes(b'same')
        records = []
        for error, expected in ((ValueError('synthetic failure'), 'failure'),
                                (subprocess.TimeoutExpired('synthetic ps', 15), 'timeout')):
            with self.subTest(expected=expected):
                attempt = watch.begin_attempt(self.state)
                with mock.patch.object(watch, '_cycle', side_effect=error), \
                        self.assertRaises(type(error)):
                    watch.cycle(self.state, attempt=attempt)
                record = json.loads((self.state / 'watcher' / 'last-cycle.json').read_text())
                self.assertEqual(record['state'], expected)
                self.assertEqual(record['deploy'], {
                    'deploy': 'current', 'source_dir': str(self.source), 'differing': []})
                records.append(record)
        logged = [json.loads(line) for line in
                  (self.state / 'watcher' / 'cycles.jsonl').read_text().splitlines()]
        self.assertEqual(logged, records)

    def test_supervisor_failures_persist_current_deploy(self):
        for name in ('ghostty_watch.py', 'ghostty_windows.py'):
            (self.source / name).write_bytes(b'same')
            (self.state / 'watcher' / 'scripts' / name).write_bytes(b'same')
        expected_deploy = {'deploy': 'current', 'source_dir': str(self.source), 'differing': []}
        records = []

        with self.subTest(expected='missing-runtime'):
            with self.assertRaisesRegex(ValueError, 'owned watcher runtime missing'):
                watch.supervise(self.state)
            record = json.loads((self.state / 'watcher' / 'last-cycle.json').read_text())
            self.assertEqual(record['state'], 'failure')
            self.assertEqual(record['deploy'], expected_deploy)
            records.append(record)

        interpreter = watch.owned_interpreter(self.state)
        interpreter.parent.mkdir(parents=True)
        interpreter.write_text('synthetic runtime')
        process = mock.Mock(pid=999, returncode=1)
        process.communicate.side_effect = [
            subprocess.TimeoutExpired('synthetic worker', 15), ('', '')]
        with self.subTest(expected='supervisor-deadline'):
            with mock.patch.object(watch.subprocess, 'Popen', return_value=process), \
                    mock.patch.object(watch.os, 'killpg') as kill, \
                    self.assertRaisesRegex(ValueError, 'supervisor deadline expired'):
                watch.supervise(self.state)
            self.assertEqual(kill.call_count, 1)
            record = json.loads((self.state / 'watcher' / 'last-cycle.json').read_text())
            self.assertEqual(record['state'], 'timeout')
            self.assertEqual(record['deploy'], expected_deploy)
            records.append(record)

        logged = [json.loads(line) for line in
                  (self.state / 'watcher' / 'cycles.jsonl').read_text().splitlines()]
        self.assertEqual(logged, records)

    def test_stale_lists_differing_files(self):
        (self.source / 'ghostty_watch.py').write_bytes(b'new')
        (self.state / 'watcher' / 'scripts' / 'ghostty_watch.py').write_bytes(b'old')
        (self.source / 'ghostty_windows.py').write_bytes(b'same')
        (self.state / 'watcher' / 'scripts' / 'ghostty_windows.py').write_bytes(b'same')
        result = watch.deploy_freshness(self.state)
        self.assertEqual(result['deploy'], 'stale')
        self.assertEqual(result['differing'], ['ghostty_watch.py'])

    def test_missing_source_file_counts_as_differing(self):
        for name in ('ghostty_watch.py', 'ghostty_windows.py'):
            (self.state / 'watcher' / 'scripts' / name).write_bytes(b'x')
        (self.source / 'ghostty_windows.py').write_bytes(b'x')
        self.assertEqual(watch.deploy_freshness(self.state)['deploy'], 'stale')

    def test_gone_source_dir_and_missing_stamp(self):
        self.source.rename(self.temp.name + '/src-gone')
        self.assertEqual(watch.deploy_freshness(self.state)['deploy'], 'source-unavailable')
        (self.state / 'watcher' / 'install-source.json').unlink()
        self.assertEqual(watch.deploy_freshness(self.state)['deploy'], 'no-stamp')




class DeployFreshnessHardeningTest(unittest.TestCase):
    """Round-3 review fixes: corrupt stamps, self-install guard, key hygiene."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='ghostty-deploy-hard-test-')
        self.state = Path(self.temp.name) / 'state'
        (self.state / 'watcher' / 'scripts').mkdir(parents=True)
        self.source = Path(self.temp.name) / 'src'
        self.source.mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def _stamp(self, payload):
        (self.state / 'watcher' / 'install-source.json').write_text(json.dumps(payload))

    def test_type_corrupt_stamps_degrade_to_no_stamp(self):
        for payload in ([], 'hello', None,
                        {'source_dir': 42, 'files': {}},
                        {'source_dir': str(self.source), 'files': 7}):
            self._stamp(payload)
            self.assertEqual(watch.deploy_freshness(self.state)['deploy'], 'no-stamp')

    def test_unmanaged_key_fails_loud(self):
        (self.source / 'ghostty_watch.py').write_bytes(b'x')
        (self.state / 'watcher' / 'scripts' / 'ghostty_watch.py').write_bytes(b'x')
        self._stamp({'source_dir': str(self.source), 'files': {'/etc/hosts': 'z'}})
        result = watch.deploy_freshness(self.state)
        self.assertEqual(result['deploy'], 'stale')
        self.assertTrue(result['differing'][0].endswith('(unmanaged key)'))

    def test_extra_python_file_is_stale(self):
        self._stamp({'source_dir': str(self.source), 'files': {'ghostty_watch.py': 'z'}})
        (self.source / 'ghostty_watch.py').write_bytes(b'x')
        (self.state / 'watcher' / 'scripts' / 'ghostty_watch.py').write_bytes(b'x')
        (self.state / 'watcher' / 'scripts' / 'ghostty_extra.py').write_bytes(b'new')
        result = watch.deploy_freshness(self.state)
        self.assertEqual(result['deploy'], 'stale')
        self.assertIn('ghostty_extra.py (untracked by stamp)', result['differing'])

    def test_install_refuses_self_referential_source(self):
        interpreter = watch.owned_interpreter(self.state)
        interpreter.parent.mkdir(parents=True, exist_ok=True)
        interpreter.write_text('synthetic runtime')
        ok = lambda command, check=True: subprocess.CompletedProcess(command, 0, stdout='ok', stderr='')
        with mock.patch.object(watch, 'launch_target', return_value=self.state / 'plist' / 'target.plist'), \
                mock.patch.object(watch, 'system_run', side_effect=ok), \
                mock.patch.object(watch, '__file__', str(self.state / 'watcher' / 'scripts' / 'ghostty_watch.py')), \
                self.assertRaisesRegex(ValueError, 'self-referential'):
            watch.install(self.state, apply=True)


class AgyObserverTest(unittest.TestCase):
    def test_cli_identity_for_agy_interactive_and_non_interactive(self):
        self.assertEqual(
            watch.cli_identity({'cmdline': f'agy --dangerously-skip-permissions --conversation={S1}'})[:2],
            ('agy', S1),
        )
        self.assertEqual(
            watch.cli_identity({'cmdline': f'/usr/local/bin/agy -r {S2}'})[:2],
            ('agy', S2),
        )
        self.assertEqual(
            watch.cli_identity({'cmdline': f'agy --resume {S3}'})[:2],
            ('agy', S3),
        )
        self.assertEqual(
            watch.cli_identity({'cmdline': 'agy --dangerously-skip-permissions'})[:2],
            ('agy', None),
        )
        for non_tui in (
            'agy -p hello',
            'agy --print hello',
            'agy acp',
            'agy mcp list',
            'agy remote-control status',
            'agy --help',
            'agy -h',
        ):
            self.assertIsNone(watch.cli_identity({'cmdline': non_tui}), non_tui)

        # Interactive initial-prompt flags (-i/--prompt-interactive), -- positional separator,
        # and explicit conversation selector with a trailing prompt matching a subcommand name
        # must stay interactive (not None), while marking sid=None (ambiguous) so lsof-brain
        # anchors them safely instead of trusting unquoted ps argv.
        for interactive_cmd in (
            'agy -i "help"',
            'agy --prompt-interactive="mcp"',
            'agy --prompt-interactive acp',
            'agy -- "mcp"',
            f'agy --conversation={S1} help',
            f'agy -r {S2} acp',
        ):
            ident = watch.cli_identity({'cmdline': interactive_cmd})
            self.assertIsNotNone(ident, interactive_cmd)
            self.assertEqual(ident[:2], ('agy', None), interactive_cmd)

    def test_observe_resolved_and_cycle_with_uuidless_agy(self):
        import sqlite3
        import ghostty_session as gs

        with tempfile.TemporaryDirectory(prefix='ghostty-agy-cycle-') as tmp:
            state = Path(tmp) / 'state'
            app_dir = Path(tmp) / 'agy-store'
            app_dir.mkdir(parents=True)
            conn = sqlite3.connect(str(app_dir / 'conversation_summaries.db'))
            conn.execute('CREATE TABLE conversation_summaries (conversation_id TEXT, nesting_depth INTEGER, parent_conversation_id TEXT)')
            conn.execute('INSERT INTO conversation_summaries VALUES (?, ?, ?)', (S1, 0, ''))
            conn.commit()
            conn.close()
            tpath = app_dir / 'brain' / S1 / '.system_generated' / 'logs' / 'transcript.jsonl'
            tpath.parent.mkdir(parents=True, exist_ok=True)
            tpath.write_text('{"step_index": 0, "created_at": "2026-11-26T00:00:00Z"}\n')

            graph = '\n'.join([
                '1 0 ?? /Applications/Ghostty.app/Contents/MacOS/ghostty',
                '10 1 ttys001 agy --dangerously-skip-permissions',
            ])
            brain = app_dir / 'brain'
            def run(command, deadline, counters):
                counters['commands'] += 1
                if command[0] == '/bin/ps':
                    return graph
                if '-d' in command:
                    return 'p10\nn/tmp/demo\n'
                return f'p10\nn{brain / S1 / ".system_generated"}\n'

            with mock.patch.object(watch, 'run_bounded', side_effect=run), \
                 mock.patch.object(gs, '_proc_start', return_value=1000.0), \
                 mock.patch.object(gs, 'AGY_APP_DATA_DIR_OVERRIDE', str(app_dir)), \
                 mock.patch('ghostty_windows.capture_window_structure', return_value={'captured': False}):
                resolved = watch.observe_resolved()
                self.assertEqual(resolved['unresolved'], [])
                self.assertEqual([(s['tool'], s['sid'], s['anchor']) for s in resolved['sessions']],
                                 [('agy', S1, 'lsof-brain')])

                result = watch.cycle(state)
                self.assertEqual(result['state'], 'changed')
                snap = json.loads((state / 'snapshots' / 'latest.json').read_text())
                self.assertEqual(len(snap['sessions']), 1)
                self.assertEqual(snap['sessions'][0]['tool'], 'agy')
                self.assertEqual(snap['sessions'][0]['sid'], S1)
                self.assertIn(f'--conversation={S1}', snap['sessions'][0]['restore_command'])

    def test_observe_and_canonical_support_agy_across_scopes(self):
        graph = '\n'.join([
            '1 0 ?? /Applications/Ghostty.app/Contents/MacOS/ghostty',
            f'10 1 ttys001 agy --dangerously-skip-permissions --conversation={S1}',
            '11 1 ttys002 agy --dangerously-skip-permissions',
            '12 1 ttys003 agy mcp list',
            f'30 0 ?? /Applications/UURemote.app/Contents/Helpers/tmux/uuyc-mux -S /tmp/tmux.sock',
            f'31 30 ttys004 agy --dangerously-skip-permissions --conversation={S2}',
        ])
        def run(command, deadline, counters):
            counters['commands'] += 1
            return graph if command[0] == '/bin/ps' else ''.join(
                'p' + pid + '\nn/tmp/demo\n' for pid in command[3].split(','))

        with mock.patch.object(watch, 'run_bounded', side_effect=run):
            ghostty_only = watch.observe(scope='ghostty', include_terminals=True)
            all_cli = watch.observe(scope='all-cli', include_terminals=True)

        self.assertEqual([(r['tool'], r['sid']) for r in ghostty_only['sessions']], [('agy', S1)])
        self.assertEqual([(r['tool'], r['pid']) for r in ghostty_only['unresolved']], [('agy', 11)])
        self.assertEqual({r['sid'] for r in all_cli['sessions']}, {S1, S2})
        uu_row = next(r for r in all_cli['sessions'] if r['sid'] == S2)
        self.assertEqual(uu_row['terminal_owner'], 'non-ghostty')

        canon = watch.canonical(all_cli['sessions'], {})
        self.assertEqual([r['sid'] for r in canon], [S1, S2])
        self.assertIn(f'--conversation={S1}', canon[0]['restore_command'])
        self.assertIn(f'--conversation={S2}', canon[1]['restore_command'])

    def test_run_bounded_and_system_run_replace_non_utf8_bytes(self):
        script = r"import sys; sys.stdout.buffer.write(b'ok \xff\xfe tail\n')"
        counters = {'commands': 0}
        out = watch.run_bounded([sys.executable, '-c', script], watch.time.monotonic() + 5, counters)
        self.assertEqual(counters['commands'], 1)
        self.assertIn('ok ', out)
        self.assertIn('\ufffd', out)
        self.assertIn('tail', out)

        res = watch.system_run([sys.executable, '-c', script])
        self.assertEqual(res.returncode, 0)
        self.assertIn('\ufffd', res.stdout)


if __name__ == '__main__':
    unittest.main()
