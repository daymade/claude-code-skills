import contextlib
import hashlib
import io
import json
from pathlib import Path
import stat
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import ghostty_session as recovery
import ghostty_uu as uu


SID = '12345678-1234-4321-8642-123456789abc'
OTHER_SID = '23456789-1234-4321-8642-123456789abc'
SOURCE = {'sid': SID, 'tty': 'ttys001', 'tool': 'claude', 'cwd': '/tmp/project space',
          'terminal_owner': 'non-ghostty', 'pid': 12,
          'cmdline': ('claude --dangerously-skip-permissions --permission-mode bypassPermissions '
                      '--tmux=classic --worktree old -- --dangerously-skip-permissions')}
PANE = {'window_name': 'Terminal A', 'pane_tty': '/dev/ttys001', 'pane_id': '%1',
        'session_name': 'uu-example', 'pane_pid': '11'}
DOC = {'sessions': [SOURCE], 'uu_panes': [PANE]}
DIRECT = dict(SOURCE, tty='ttys003', terminal_owner='ghostty', cwd='/tmp', pid=35)
TREE = {'captured': True, 'windows': [
    {'id': 'w1', 'tabs': [{'title': 'anchor', 'terminals': [{'tty': 'ttys002'}]}]},
    {'id': 'w2', 'tabs': [{'title': 'another', 'terminals': [{'tty': '/dev/ttys003'}]}]},
]}


class TestUUMigration(unittest.TestCase):
    def plan(self, live, tree=TREE, title='anchor', unresolved=(), live_panes=None):
        return uu.build_move_plan(recovery, DOC, [SOURCE],
                                  recovery.SessionList(live, unresolved=unresolved),
                                  tree, title, live_panes)['sessions'][0]

    def test_live_uu_is_not_direct_and_command_preserves_id_and_cwd(self):
        with patch.object(recovery, '_entry_liveness', return_value=('event time', 'ok')):
            result = self.plan([SOURCE], live_panes={'ttys001': PANE})
        self.assertEqual(result['state'], 'open_in_requested_window')
        self.assertEqual(result['source_process'], 'live')
        self.assertEqual(result['command'],
                         f"cd -- '/tmp/project space' && claude -r {SID}")

    def test_existing_direct_session_stays_accounted_for_with_different_cwd(self):
        result = self.plan([DIRECT], title='another', unresolved=[SOURCE],
                           live_panes={'ttys001': PANE})
        self.assertEqual(result['state'], 'in_requested_window')
        self.assertEqual(result['source_process'], 'unresolved')
        self.assertFalse(result['ghostty_terminals'][0]['cwd_matches'])
        for result, expected in (
                (self.plan([DIRECT]), 'in_another_window'),
                (self.plan([DIRECT], tree={'captured': False}), 'ghostty_window_unverified')):
            self.assertEqual(result['state'], expected)
            self.assertNotIn('command', result)

    def test_existing_direct_session_can_reuse_a_closed_uu_panes_tty(self):
        tree = {'captured': True, 'windows': [
            {'id': 'w1', 'tabs': [{'title': 'anchor', 'terminals': [{'tty': 'ttys001'}]}]},
        ]}
        direct = dict(DIRECT, tty='ttys001')
        result = self.plan([direct], tree=tree, live_panes={})
        self.assertEqual(result['state'], 'in_requested_window')
        self.assertEqual(result['source_process'], 'not_observed')
        self.assertNotIn('command', result)
        result = self.plan([SOURCE], live_panes={'ttys001': dict(PANE, pane_pid='30')})
        self.assertEqual(result['state'], 'another_terminal_live')
        self.assertEqual(result['source_process'], 'not_observed')
        result = self.plan([SOURCE])
        self.assertEqual(result['state'], 'another_terminal_live')
        self.assertEqual(result['source_process'], 'unverified')

    def test_ambiguous_window_and_missing_history(self):
        with self.assertRaisesRegex(ValueError, 'exactly one'):
            self.plan([], tree={'captured': True, 'windows': TREE['windows'] * 2})
        with patch.object(recovery, '_entry_liveness', return_value=(None, 'ok')):
            self.assertEqual(self.plan([])['state'], 'history_unavailable')
        self.assertEqual(self.plan([dict(DIRECT, terminal_owner='non-ghostty')])['state'],
                         'another_terminal_live')

    def test_codex_migration_uses_saved_cwd_and_local_history(self):
        saved = dict(SOURCE, tool='codex', cmdline=(
            f'codex resume {SID} -C/path --cd /elsewhere --worktree '
            '--remote unix:///tmp/server.sock --remote-auth-token-env TOKEN -m model'))
        command = recovery.restore_cmd(saved, ordinary_tab=True)
        self.assertEqual(command, f"cd -- '/tmp/project space' && codex resume {SID} -m model")

    def test_clustered_legacy_selector_does_not_yield_a_migration_command(self):
        saved = dict(SOURCE, cmdline='claude -cwtree --tmux')
        with patch.object(recovery, '_entry_liveness', return_value=('event time', 'ok')):
            result = uu.build_move_plan(recovery, DOC, [saved], recovery.SessionList(),
                                        TREE, 'anchor', {})['sessions'][0]
        self.assertEqual(result['state'], 'command_unavailable')
        self.assertNotIn('command', result)

    def test_exclusion_keeps_plan_output_as_one_json_object(self):
        args = SimpleNamespace(snapshot='snapshot', window_tab='anchor', only=None, exclude=[SID],
                               socket=None)
        with patch.object(recovery, 'load_snapshot', return_value=DOC), \
                patch.object(uu, 'capture_window_structure', return_value=TREE), \
                patch.object(uu, '_panes', side_effect=RuntimeError('UU unavailable')), \
                patch.object(recovery, 'list_sessions', return_value=recovery.SessionList()), \
                contextlib.redirect_stdout(io.StringIO()) as output:
            uu.plan_move(args, recovery)
        self.assertEqual(json.loads(output.getvalue())['sessions'], [])

    def test_scoped_capture_keeps_pane_text_and_preserves_latest(self):
        roster = b'{"success":true,"data":{"items":[{"name":"Terminal A"}]}}'
        screen = b'example text\n'
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            latest = root / 'latest.json'
            latest.write_bytes(b'original')
            destination = root / 'bundle'
            args = SimpleNamespace(out_dir=str(destination), socket='/tmp/example.sock')
            session = recovery.SessionList([dict(SOURCE)])
            with patch.object(uu, '_read', side_effect=[roster, screen]), \
                    patch.object(uu, '_panes', side_effect=[[dict(PANE)], [dict(PANE)]]), \
                    patch.object(recovery, 'list_sessions', return_value=session) as observe, \
                    patch.object(recovery, 'snapshot_sessions'), \
                    patch.object(recovery, 'SNAP_DIR', root), \
                    contextlib.redirect_stdout(io.StringIO()):
                uu.snapshot(args, recovery)
            observe.assert_called_once_with(scope='all-cli', preserve_duplicates=True,
                                            terminal_ttys={'ttys001'})
            self.assertEqual(latest.read_bytes(), b'original')
            manifest = json.loads((destination / 'restore.json').read_bytes())
            captured = destination / manifest['uu_panes'][0]['capture']
            self.assertEqual(manifest['sessions'][0]['sid'], SID)
            self.assertEqual(captured.read_bytes(), screen)
            self.assertEqual(manifest['uu_panes'][0]['capture_sha256'],
                             hashlib.sha256(screen).hexdigest())
            self.assertEqual(stat.S_IMODE(destination.stat().st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(captured.stat().st_mode), 0o600)

    def test_scope_is_applied_before_fresh_session_assignment(self):
        inventory = {'sessions': [dict(DIRECT, sid=OTHER_SID)], 'unresolved': [],
                     'terminal_inventory': [PANE, DIRECT], 'other_terminals': []}
        with patch('ghostty_watch.observe', return_value=inventory), \
                patch.object(recovery, '_assign_transcripts', return_value=[]) as assign:
            recovery.list_sessions(scope='all-cli', preserve_duplicates=True,
                                   terminal_ttys={'ttys001'})
        assign.assert_called_once_with([], {})


if __name__ == '__main__':
    unittest.main()
