"""Unit tests for ghostty_windows: parse, join and degradation (no GUI, no real osascript).

Run from this directory: python3 -m unittest test_ghostty_windows -v
Fixtures are synthetic; real captured tab titles never enter the repository.
"""

import copy
import re
import subprocess
import unittest
from unittest import mock

import ghostty_windows as gw

SAMPLE = "\n".join([
    "WINDOW\twin-1\tMain Window",
    "TAB\twin-1\ttab-a\t1\ttrue\tOverride A\tAuto A",
    "TAB\twin-1\ttab-b\t2\tfalse\t\tcwd | repo",
    "TERM\ttab-a\tterm-1\t/dev/ttys001\t101\t/tmp/a\t\tAuto A",
    "TERM\ttab-b\tterm-2\t/dev/ttys002\t202\t/tmp/b\tovr-b\tcwd | repo",
]) + "\n"


def joined_layout():
    block = gw.join_windows_to_sessions(gw.parse_window_structure(SAMPLE), [
        {'sid': 's1', 'tool': 'codex', 'tty': 'ttys001'},
        {'sid': 's2', 'tool': 'claude', 'tty': 'ttys002'}])
    block['captured'] = True
    return block


class ParseWindowStructureTests(unittest.TestCase):
    def test_parse_orders_tabs_by_index_and_keeps_overrides(self):
        block = gw.parse_window_structure(SAMPLE)
        self.assertEqual(block["coverage"], {"tabs": 2, "terminals": 2})
        tabs = block["windows"][0]["tabs"]
        self.assertEqual([t["tab_id"] for t in tabs], ["tab-a", "tab-b"])
        self.assertEqual(tabs[0]["title_override"], "Override A")
        self.assertTrue(tabs[0]["selected"])
        self.assertEqual(tabs[1]["title_override"], "")
        self.assertEqual(tabs[1]["terminals"][0]["title_override"], "ovr-b")

    def test_parse_drops_malformed_rows_without_raising(self):
        block = gw.parse_window_structure(SAMPLE + "TAB\twin-1\tshort\nTERM\ttab-x\tmissing\n")
        self.assertEqual(block["coverage"]["tabs"], 2)
        self.assertEqual(block["coverage"]["terminals"], 2)

    def test_parse_handles_empty_output(self):
        block = gw.parse_window_structure("")
        self.assertEqual(block["windows"], [])
        self.assertEqual(block["coverage"], {"tabs": 0, "terminals": 0})


class JoinWindowsToSessionsTests(unittest.TestCase):
    def test_join_attaches_anchors_and_reports_unmapped(self):
        joined = gw.join_windows_to_sessions(
            gw.parse_window_structure(SAMPLE),
            [{"sid": "s1", "tool": "codex", "profile": "direct",
              "status": "active", "tty": "/dev/ttys001"}])
        self.assertEqual(joined["coverage"]["sessions_matched"], 1)
        self.assertEqual(joined["coverage"]["unmapped_tab_ttys"], ["/dev/ttys002"])
        self.assertEqual(joined["coverage"]["sessions_without_tab"], [])
        tabs = joined["windows"][0]["tabs"]
        self.assertEqual(tabs[0]["terminals"][0]["session"]["sid"], "s1")
        self.assertIsNone(tabs[1]["terminals"][0]["session"])

    def test_join_reports_sessions_without_tab(self):
        joined = gw.join_windows_to_sessions(
            gw.parse_window_structure(SAMPLE),
            [{"sid": "s9", "tool": "claude", "tty": "ttys099"}])
        self.assertEqual(joined["coverage"]["sessions_without_tab"], ["ttys099"])
        self.assertEqual(joined["coverage"]["sessions_matched"], 0)


class TargetedInputTests(unittest.TestCase):
    def test_terminal_input_uses_argv_and_preserves_surface_metadata(self):
        terminal_id = 'surface-"quoted"'
        command = 'say "quoted" \\ literal'
        fields = [terminal_id, "/dev/ttys007", "80", "before, tab\tline\n",
                  "/dev/ttys007", "80", "after\n"]
        completed = subprocess.CompletedProcess([], 0, stdout="\x1e".join(fields) + "\n", stderr="")
        with mock.patch.object(gw.subprocess, "run", return_value=completed) as run:
            result = gw.send_terminal_command(terminal_id, command, expected_tty="/dev/ttys007",
                                              expected_pid=80)
        argv = run.call_args.args[0]
        self.assertEqual(argv[:2], [gw.OSASCRIPT, "-e"])
        self.assertEqual(argv[3:], ["--", terminal_id, command, "2", "250", "350", "/dev/ttys007", "80"])
        script = argv[2]
        self.assertIn("on run argv", script)
        self.assertIn("every terminal whose id is targetID", script)
        self.assertIn("input text (item 2 of argv) to t", script)
        self.assertIn('send key "enter" to t', script)
        self.assertLess(script.index("Terminal binding changed"), script.index("input text (item"))
        for forbidden in (terminal_id, command, "activate", "select tab", "clipboard", "System Events"):
            self.assertNotIn(forbidden, script)
        self.assertEqual(result["before"], {"tty": "/dev/ttys007", "pid": 80, "title": fields[3]})
        self.assertEqual(result["after"], {"tty": "/dev/ttys007", "pid": 80, "title": fields[6]})
        self.assertEqual(result["returncode"], 0)
        self.assertIsNone(result["reason"])

    def test_input_denial_and_timeout_are_distinct_receipts(self):
        denied = subprocess.CompletedProcess([], 1, stdout="", stderr="Not authorized (-1743)\n")
        timeout = subprocess.TimeoutExpired("osascript", 15)
        with mock.patch.object(gw.subprocess, "run", side_effect=[denied, timeout]):
            failure = gw.send_terminal_command("surface-a", "/compact")
            unknown = gw.send_terminal_command("surface-a", "/compact")
        self.assertEqual(failure["returncode"], 1)
        self.assertIn("-1743", failure["reason"])
        self.assertIsNone(unknown["returncode"])
        self.assertIn("partially delivered", unknown["reason"])

    def test_capture_running_only_does_not_open_ghostty_to_discover_targets(self):
        completed = subprocess.CompletedProcess([], 0, stdout=SAMPLE, stderr="")
        with mock.patch.object(gw.subprocess, "run", return_value=completed) as run:
            self.assertTrue(gw.capture_window_structure(running_only=True)["captured"])
        script = run.call_args.args[0][2]
        self.assertLess(script.index("is not running"), script.index('tell application "Ghostty"'))
        self.assertNotIn("input text", script)


class NativeRestoreTests(unittest.TestCase):
    def test_startup_input_and_optional_cwd_are_passed_as_arguments(self):
        completed = subprocess.CompletedProcess([], 0, stdout="win-1\ntab-a\n/dev/ttys001\n", stderr="")
        command = 'cd -- "/fixture/project space" && agy'
        cwd = '/fixture/project space'
        with mock.patch.object(gw.subprocess, 'run', return_value=completed) as run:
            self.assertEqual(gw.open_restore_tab(command), ('win-1', 'tab-a', '/dev/ttys001'))
            self.assertEqual(gw.open_restore_tab(command, cwd=cwd, window_id='win-1',
                                                 selected_tab_id='previous', timeout=9),
                             ('win-1', 'tab-a', '/dev/ttys001'))
        self.assertEqual(run.call_args_list, [
            mock.call([gw.OSASCRIPT, '-e', gw._RESTORE_TAB_APPLESCRIPT, '--', command, '', '', '', '', '', ''],
                      capture_output=True, text=True, timeout=12),
            mock.call([gw.OSASCRIPT, '-e', gw._RESTORE_TAB_APPLESCRIPT, '--', command,
                       'win-1', 'previous', cwd, '', '', ''],
                      capture_output=True, text=True, timeout=9),
        ])
        script = gw._RESTORE_TAB_APPLESCRIPT
        self.assertIn('set restoreCwd to item 4 of argv', script)
        self.assertIn('if restoreCwd is "" then\n      set cfg to {initial input:(restoreLine & linefeed)}', script)
        self.assertIn('new surface configuration from {initial working directory:restoreCwd, '
                      'initial input:(restoreLine & linefeed)}', script)
        self.assertIn('new window with configuration cfg', script)
        self.assertIn('new tab in w with configuration cfg', script)

    def test_new_window_can_open_empty_shell_without_startup_input(self):
        result = subprocess.CompletedProcess([], 0, stdout="new-window\ntab-a\n/dev/ttys001\n", stderr="")
        with mock.patch.object(gw.subprocess, 'run', return_value=result) as run:
            self.assertEqual(gw.open_restore_tab('', cwd='/fixture', new_window=True,
                                                 tab_title='Shell', terminal_title='Surface'),
                             ('new-window', 'tab-a', '/dev/ttys001'))
        self.assertEqual(run.call_args.args[0][-7:],
                         ['', '', '', '/fixture', 'new-window', 'Shell', 'Surface'])
        with self.assertRaisesRegex(ValueError, 'existing window'):
            gw.open_restore_tab('', cwd='/fixture', new_window=True, window_id='existing-window')

    def test_native_open_refuses_an_error_or_unusable_binding_with_cwd(self):
        for code, stdout, stderr, reason in (
            (1, '', 'automation denied', 'automation denied'),
            (0, 'win-1\ntab-a\n', '', 'no usable tab/TTY binding'),
            (0, 'wrong-window\ntab-a\n/dev/ttys001\n', '', 'no usable tab/TTY binding'),
        ):
            with self.subTest(reason=reason, stdout=stdout), \
                    mock.patch.object(gw.subprocess, 'run',
                                      return_value=subprocess.CompletedProcess([], code, stdout, stderr)):
                with self.assertRaisesRegex(ValueError, reason):
                    gw.open_restore_tab('agy', cwd='/fixture/project', window_id='win-1')

    def test_native_focus_return_guards_window_and_tab_in_one_invocation(self):
        completed = subprocess.CompletedProcess([], 0, stdout='changed\n', stderr='')
        with mock.patch.object(gw.subprocess, 'run', return_value=completed) as run:
            result = gw.select_tab('initiating-tab', expected_window_id='win-1',
                                   expected_selected_tab_id='restored-tab')
        self.assertEqual(result, {'selected': False, 'unchanged': True,
                                  'reason': 'selection changed before focus return'})
        run.assert_called_once_with(
            [gw.OSASCRIPT, '-e', gw._SELECT_TAB_APPLESCRIPT, '--', 'initiating-tab', 'win-1', 'restored-tab'],
            capture_output=True, text=True, timeout=15,
        )
        script = gw._SELECT_TAB_APPLESCRIPT
        self.assertEqual(script.count('tell application "Ghostty"'), 1)
        lookup, final_checks = script.split('if targetRef is missing value then return "missing"', 1)
        self.assertIn('if (count of windows) is 0 then return "changed"', lookup)
        self.assertIn('set searchWindow to front window', lookup)
        self.assertIn('if (id of searchWindow) is not expectedWindow then return "changed"', lookup)
        self.assertIn('set searchWindows to {searchWindow}', lookup)
        self.assertIn('set searchWindows to windows', lookup)
        self.assertIn('set targetRef to contents of t', lookup)
        self.assertNotIn('select tab ', lookup)
        guards, receipt = final_checks.split('select tab targetRef', 1)
        self.assertIn('if (id of front window) is not expectedWindow then return "changed"', guards)
        self.assertIn('if (id of selected tab of front window) is not expectedTab then return "changed"', guards)
        self.assertNotIn('repeat', guards)
        self.assertNotIn('tabs of', guards)
        self.assertTrue(receipt.lstrip().startswith('return "selected"'))

    def test_native_select_tab_preserves_unguarded_calls_and_legacy_receipts(self):
        for status, selected in (('selected', True), ('true', True), ('missing', False), ('false', False)):
            with self.subTest(status=status), mock.patch.object(
                    gw.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, status + '\n', '')) as run:
                result = gw.select_tab('target-tab', 5)
                self.assertEqual(result, {'selected': selected, 'unchanged': False,
                                          'reason': None if selected else 'tab id not found'})
                self.assertEqual(run.call_args.args[0][3:], ['--', 'target-tab', '', ''])
                self.assertEqual(run.call_args.kwargs['timeout'], 5)

    def test_native_focus_return_reports_transport_failure_as_failure(self):
        denied = subprocess.CompletedProcess([], 1, stdout='', stderr='automation denied')
        for process_result, reason in ((denied, 'automation denied'), (OSError('unavailable'), 'osascript failed: unavailable')):
            with self.subTest(reason=reason), mock.patch.object(gw.subprocess, 'run', side_effect=[process_result]):
                result = gw.select_tab('target-tab', expected_selected_tab_id='restored-tab')
                self.assertEqual(result, {'selected': False, 'unchanged': False, 'reason': reason})


class LayoutProjectionTests(unittest.TestCase):
    def test_escaped_layout_preserves_controls_and_literal_percent_codes(self):
        raw = ("GHOSTTY-LAYOUT-2\nWINDOW\tw\tWindow\n"
               "TAB\tw\ttab\t1\ttrue\tcustom%09title%0Aend\tname%250A\n"
               "TERM\ttab\tsurface\t/dev/ttys001\t1\t/tmp/a%0Db\t%2525\tTerminal\n")
        window = gw.parse_window_structure(raw)['windows'][0]
        tab = window['tabs'][0]
        self.assertEqual(tab['title_override'], 'custom\ttitle\nend')
        self.assertEqual(tab['title'], 'name%0A')
        self.assertEqual(tab['terminals'][0]['cwd'], '/tmp/a\rb')
        self.assertEqual(tab['terminals'][0]['title_override'], '%25')

    def test_projection_detects_last_ordinary_tab_and_its_working_directory(self):
        block = joined_layout()
        previous = gw.canonical_layout(block, [])
        last = copy.deepcopy(block['windows'][0]['tabs'][-1])
        last['index'] += 1
        last['terminals'] = [dict(tty='/dev/ttys099', session=None)]
        block['windows'][0]['tabs'].append(last)
        inventory = [dict(kind='other', tty='ttys099', cwd='/tmp')]
        expected = gw.canonical_layout(block, inventory)
        self.assertEqual(len(expected), len(previous) + 1)
        self.assertEqual(expected[-1]['ordinary_cwds'], ['/tmp'])
        self.assertEqual(gw.canonical_layout(block, []), previous)
        inventory[0]['cwd'] = '/home'
        self.assertNotEqual(gw.canonical_layout(block, inventory), expected)

    def test_projection_ignores_ephemeral_metadata_but_detects_title_and_order(self):
        block = joined_layout()
        baseline = gw.canonical_layout(block)
        changed = copy.deepcopy(block)
        changed['windows'][0]['id'] = 'new-window-id'
        changed['windows'][0]['tabs'][0]['tab_id'] = 'new-tab-id'
        changed['windows'][0]['tabs'][0]['selected'] = False
        changed['windows'][0]['tabs'][0]['title'] = 'different automatic title'
        changed['windows'][0]['tabs'][0]['terminals'][0]['pid'] = '999'
        self.assertEqual(gw.canonical_layout(changed), baseline)
        changed['windows'][0]['tabs'][0]['terminals'][0]['title_override'] = 'Renamed surface'
        self.assertNotEqual(gw.canonical_layout(changed), baseline)
        changed['windows'][0]['tabs'][0]['terminals'][0]['title_override'] = block['windows'][0]['tabs'][0]['terminals'][0]['title_override']
        changed['windows'][0]['tabs'][0]['title_override'] = 'Renamed'
        self.assertNotEqual(gw.canonical_layout(changed), baseline)
        reordered = copy.deepcopy(block)
        reordered['windows'][0]['tabs'][0]['index'] = 2
        reordered['windows'][0]['tabs'][1]['index'] = 1
        self.assertNotEqual(gw.canonical_layout(reordered), baseline)

    def test_restore_layout_accepts_only_unambiguous_single_window_tabs(self):
        block = joined_layout()
        self.assertEqual(gw.recorded_single_window_layout(block),
                         {'order': ['s1', 's2'], 'titles': {'s1': 'Override A'},
                          'window': block['windows'][0]})
        split = copy.deepcopy(block)
        split['windows'][0]['tabs'][0]['terminals'].append(
            copy.deepcopy(split['windows'][0]['tabs'][1]['terminals'][0]))
        self.assertIsNone(gw.recorded_single_window_layout(split))
        multiple = copy.deepcopy(block)
        multiple['windows'].append(copy.deepcopy(multiple['windows'][0]))
        self.assertIsNone(gw.recorded_single_window_layout(multiple))
        malformed = copy.deepcopy(block)
        malformed['windows'][0]['tabs'][0]['title_override'] = 42
        self.assertIsNone(gw.recorded_single_window_layout(malformed))

    def test_layout_uses_the_selected_window_and_refuses_split_targets(self):
        block = joined_layout()
        other_tab = copy.deepcopy(block['windows'][0]['tabs'].pop())
        block['windows'].append({'id': 'other-window', 'tabs': [other_tab]})
        self.assertEqual(gw.recorded_single_window_layout(block, {'s1'})['order'], ['s1'])
        self.assertEqual(gw.recorded_single_window_layout(block, {'s2'})['order'], ['s2'])
        self.assertIsNone(gw.recorded_single_window_layout(block, {'s1', 's2'}))
        other_tab['terminals'].append({'session': None})
        self.assertIsNone(gw.recorded_single_window_layout(block, {'s2'}))

    def test_reordering_only_moves_selected_tabs_across_bystanders(self):
        block = joined_layout()
        first, second = block['windows'][0]['tabs']
        second['index'] = 3
        bystander = {'tab_id': 'plain-shell', 'index': 2, 'terminals': [{'session': None}]}
        block['windows'][0]['tabs'] = [first, bystander, second]
        block['windows'].append({'id': 'other-window', 'tabs': [
            {'tab_id': 'other-shell', 'index': 1, 'terminals': [{'session': None}]}]})
        with mock.patch.object(gw, 'select_tab',
                               return_value={'selected': True, 'unchanged': False, 'reason': None}) as sel, \
             mock.patch.object(gw.subprocess, 'run',
                               return_value=subprocess.CompletedProcess([], 0, stdout='', stderr='')) as run:
            result = gw.apply_recorded_tab_order(block, ['s2', 's1'])
        # One left move suffices: tab-b (s2) is pulled onto the first slot.
        self.assertEqual(result, {'applied': 1, 'missing': [], 'error': None})
        sel.assert_called_once_with('tab-b', timeout=15)
        script = run.call_args.args[0][-1]
        self.assertIn('move_tab:-2', script)
        self.assertNotIn('plain-shell', script)
        self.assertNotIn('other-shell', script)

    def test_order_writer_never_emits_positive_deltas(self):
        # Ghostty 1.4 executes every positive `move_tab:+N` delta as "move
        # the tab to the end" while reporting success (verified 2026-12-16),
        # so the plan must contain only nonpositive deltas and still land
        # the recorded relative order.
        sids = ['s1', 's2', 's3', 's4']
        tabs = [{'tab_id': f'tab-{i}', 'index': i,
                 'terminals': [{'session': {'sid': sid}}]}
                for i, sid in enumerate(sids, 1)]
        block = {'captured': True, 'coverage': {}, 'windows': [
            {'id': 'win-1', 'tabs': tabs}]}
        recorded_order = list(reversed(sids))
        with mock.patch.object(gw, 'select_tab',
                               return_value={'selected': True, 'unchanged': False, 'reason': None}), \
             mock.patch.object(gw.subprocess, 'run',
                               return_value=subprocess.CompletedProcess([], 0, stdout='', stderr='')) as run:
            result = gw.apply_recorded_tab_order(block, recorded_order)
        self.assertIsNone(result['error'])
        self.assertEqual(result['applied'], len(run.call_args_list))
        scripts = [call.args[0][-1] for call in run.call_args_list]
        deltas = []
        for script in scripts:
            deltas += re.findall(r'move_tab:(-?\d+)', script)
        self.assertTrue(deltas, 'expected at least one move_tab operation')
        self.assertTrue(all(delta.startswith('-') for delta in deltas),
                        f'positive delta emitted: {deltas}')
        # Simulate the emitted left moves and confirm the final order.
        pairs = []
        for script in scripts:
            pairs += re.findall(r'if id of t is "(tab-\d+)" then.*?move_tab:(-?\d+)', script, re.S)
        self.assertEqual(len(pairs), len(deltas))
        layout = [tab['tab_id'] for tab in tabs]
        tab_of_sid = {f's{i}': f'tab-{i}' for i in range(1, 5)}
        current = list(layout)
        for tab_id, delta in pairs:
            p = current.index(tab_id)
            current.insert(p + int(delta), current.pop(p))
        self.assertEqual(current, [tab_of_sid[sid] for sid in recorded_order])

    def test_title_writer_targets_tab_override_by_joined_sid(self):
        block = joined_layout()
        with mock.patch.object(gw.subprocess, 'run',
                               return_value=subprocess.CompletedProcess([], 0, stdout='', stderr='')) as run:
            result = gw.apply_tab_title_overrides(block, {'s2': 'Custom "Group"'})
        self.assertEqual(result, {'applied': 1, 'missing': [], 'ambiguous': [], 'error': None})
        script = run.call_args.args[0][-1]
        self.assertIn('if tid is "tab-b" then set name override of t to "Custom \\"Group\\""', script)
        self.assertNotIn('name override of tm', script)

    def test_title_writer_reports_missing_and_applescript_failure(self):
        block = joined_layout()
        missing = gw.apply_tab_title_overrides(block, {'absent': 'Synthetic'})
        self.assertEqual(missing['missing'], ['absent'])
        with mock.patch.object(gw.subprocess, 'run',
                               return_value=subprocess.CompletedProcess([], 1, stdout='', stderr='synthetic denied')):
            failed = gw.apply_tab_title_overrides(block, {'s1': 'Replacement'})
        self.assertEqual(failed['applied'], 0)
        self.assertIn('synthetic denied', failed['error'])

    def test_order_writer_moves_existing_tab_by_joined_sid(self):
        block = joined_layout()
        with mock.patch.object(gw, 'select_tab',
                               return_value={'selected': True, 'unchanged': False, 'reason': None}), \
             mock.patch.object(gw.subprocess, 'run',
                               return_value=subprocess.CompletedProcess([], 0, stdout='', stderr='')) as run:
            result = gw.apply_recorded_tab_order(block, ['s2', 's1'])
        self.assertEqual(result, {'applied': 1, 'missing': [], 'error': None})
        script = run.call_args.args[0][-1]
        self.assertIn('if id of t is "tab-b" then', script)
        self.assertIn('perform action "move_tab:-1" on (focused terminal of t)', script)
        self.assertIn('if action_result is false then error "move_tab rejected"', script)

    def test_order_writer_noop_and_missing_target_send_no_action(self):
        block = joined_layout()
        with mock.patch.object(gw, 'select_tab',
                               return_value={'selected': True, 'unchanged': False, 'reason': None}) as sel, \
             mock.patch.object(gw.subprocess, 'run') as run:
            self.assertEqual(gw.apply_recorded_tab_order(block, ['s1', 's2']),
                             {'applied': 0, 'missing': [], 'error': None})
            missing = gw.apply_recorded_tab_order(block, ['s1', 'absent'])
        self.assertEqual(missing['missing'], ['absent'])
        self.assertIn('missing', missing['error'])
        run.assert_not_called()
        sel.assert_not_called()


class CaptureDegradationTests(unittest.TestCase):
    def _capture_with(self, binary):
        original, gw.OSASCRIPT = gw.OSASCRIPT, binary
        try:
            return gw.capture_window_structure()
        finally:
            gw.OSASCRIPT = original

    def test_nonzero_exit_degrades(self):
        result = self._capture_with("/usr/bin/false")
        self.assertFalse(result["captured"])
        self.assertIn("osascript rc=1", result["reason"])

    def test_missing_binary_degrades(self):
        result = self._capture_with("/nonexistent/osascript")
        self.assertFalse(result["captured"])
        self.assertIn("osascript failed", result["reason"])

    def test_capture_default_and_explicit_timeouts(self):
        completed = subprocess.CompletedProcess([], 0, stdout=SAMPLE, stderr='')
        with mock.patch.object(gw.subprocess, 'run', return_value=completed) as run:
            self.assertTrue(gw.capture_window_structure()['captured'])
            self.assertTrue(gw.capture_window_structure(timeout=3.5, running_only=True)['captured'])
        self.assertEqual([call.kwargs['timeout'] for call in run.call_args_list], [30, 3.5])


if __name__ == "__main__":
    unittest.main()
