import contextlib
import io
import json
from pathlib import Path
import plistlib
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import bench
import derby_cli as cli
import presets


class Setup(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.config = self.root / 'apps.json'
        self.out = self.root / 'run.json'
        self.stdout = io.StringIO()
        self.stderr = io.StringIO()

    def invoke(self, *args):
        with contextlib.redirect_stdout(self.stdout), contextlib.redirect_stderr(self.stderr):
            return cli.main(list(map(str, args)))

    def test_discovery_and_version_changes(self):
        folder = self.root / 'Morse Dev.app/Contents'
        folder.mkdir(parents=True)
        info = folder / 'Info.plist'
        info.write_bytes(plistlib.dumps(dict(CFBundleShortVersionString='2', CFBundleVersion='42')))
        found = presets.discover([self.root])
        self.assertEqual(found['morse-dev'], '2 (42)')
        self.assertNotIn('morse', found)
        app = dict(id='morse-dev', name='Morse Dev', detectedVersion='2 (42)')
        presets.check_versions([app], found)
        for changed in [{}, {'morse-dev': '3'}]:
            with self.assertRaises(ValueError):
                presets.check_versions([app], changed)
        info.write_bytes(b'invalid plist')
        self.assertNotIn('morse-dev', presets.discover([self.root]))

    def test_bindings_and_selection(self):
        self.assertEqual(presets.shortcut('right-option', 'hold'), (61, []))
        for text in ['shift+space', 'control+a', 'left-option', 'option+option+space', 'space']:
            with self.assertRaises(ValueError):
                presets.shortcut(text, 'toggle')
        apps = [dict(name='Wispr Flow'), dict(name='Morse')]
        self.assertEqual(presets.select(apps, 'morse,wispr-flow'), apps[::-1])
        for ids in ['morse,morse', 'unknown', '', 'morse,']:
            with self.assertRaises(ValueError):
                presets.select(apps, ids)

    @patch('derby_cli.build', return_value='runner')
    @patch('derby_cli.native', return_value=(0, b''))
    def test_wizard_reprompts_for_collision_and_preserves_old_config(self, native, build):
        args = ['setup', '--apps', 'morse,custom', '--config', self.config]
        answers = ['1', '', '', '', 'Other', '2', 'hybrid', '', 'option+space', 'right-option']
        with patch('builtins.input', side_effect=answers + ['y']):
            self.assertEqual(self.invoke(*args), 0)
        self.assertIn('already uses', self.stdout.getvalue())
        self.assertEqual(self.config.stat().st_mode & 0o777, 0o600)
        saved = self.config.read_bytes()
        apps = json.loads(saved)
        self.assertEqual(apps[1]['keyCode'], 61)
        native.assert_called_once_with('runner', '--check', apps)
        with patch('builtins.input', side_effect=answers + ['n']):
            self.assertEqual(self.invoke(*args), 1)
        self.assertEqual(self.config.read_bytes(), saved)

    def test_doctor_reports_independent_failures_without_playback(self):
        self.config.write_bytes(cli.EXAMPLE.read_bytes())
        for missing in ['loopback', 'posting', None]:
            checks = dict(loopback=True, posting=True)
            if missing:
                checks[missing] = False
            with patch.object(cli, 'native', side_effect=[(0, json.dumps(checks)), (0, b'')]) as call:
                with contextlib.redirect_stdout(self.stdout):
                    self.assertEqual(cli.doctor('runner', self.config), int(bool(missing)))
                self.assertEqual([x.args[1] for x in call.call_args_list], ['--doctor', '--check'])
        self.assertIn('Accessibility', self.stdout.getvalue())
        self.assertIn('loopback', self.stdout.getvalue())

    @patch('derby_cli.build', return_value='runner')
    def test_simulation_and_no_overwrite(self, build):
        args = ['run', '--simulate', '--output', self.out]
        with patch.object(cli, 'native', return_value=(0, self.raw('native-simulation'))) as call:
            self.assertEqual(self.invoke(*args), 0)
            self.assertEqual(call.call_args.args[1], '--simulate')
            self.assertEqual(self.invoke(*args), 2)
            self.assertEqual(call.call_count, 1)
        self.assertEqual(self.out.stat().st_mode & 0o777, 0o600)
        self.assertIn('Scripted', self.stdout.getvalue())
        self.assertNotIn('private text', self.stdout.getvalue())
        self.stdout = io.StringIO()
        self.assertEqual(self.invoke('report', self.out, '--json'), 0)
        self.assertEqual(json.loads(self.stdout.getvalue())['mode'], 'native-simulation')
        self.assertNotIn('private text', self.stdout.getvalue())

    @staticmethod
    def raw(mode, partial=False):
        trials = [dict(id=row['id'], status='ok', text='private text', first_ms=10, wait_ms=20)
                  for row in bench.corpus()]
        if partial:
            trials = [trials[0], dict(id=trials[1]['id'], status='timeout')]
        return json.dumps(dict(protocol='v1', manifest=bench.MANIFEST, mode=mode, platform='test',
                               reports=[dict(app=dict(name='Test'), trials=trials)])).encode()

    @patch('derby_cli.build', return_value='runner')
    def test_cancelled_calibration_and_partial_run(self, build):
        apps = json.loads(cli.EXAMPLE.read_bytes())
        for app in apps:
            app['version'] = '1'
        self.config.write_text(json.dumps(apps))
        args = ['--config', self.config, '--apps', 'app-b']
        with patch.object(cli, 'native', side_effect=[(0, b''), (0, b'')]) as call:
            self.assertEqual(self.invoke('calibrate', *args), 0)
            call.assert_called_with('runner', '--calibrate', [apps[1]])
        with patch.object(cli, 'native', side_effect=[(0, b''), (1, b'')]) as call:
            self.assertEqual(self.invoke('run', *args, '-o', self.out), 1)
            call.assert_called_with('runner', '--guided-live', [apps[1]])
            self.assertFalse(self.out.exists())
        partial = self.raw('native-key-event', partial=True)
        with patch.object(cli, 'native', side_effect=[(0, b''), (1, partial)]):
            self.assertEqual(self.invoke('run', *args, '-o', self.out), 1)
            self.assertEqual(self.out.read_bytes(), partial)
        self.assertIn('Incomplete', self.stdout.getvalue())

    def test_guided_reports_only_export_known_warmup(self):
        for value in ['detail-v1/en-us-invite-0', 'private text']:
            data = json.loads(self.raw('native-key-event'))
            data['warmup'] = value
            self.stdout = io.StringIO()
            self.out.write_text(json.dumps(data))
            self.assertEqual(self.invoke('report', self.out, '--json'), 0)
            result = json.loads(self.stdout.getvalue())
            self.assertEqual('warmup' in result, value != 'private text')
            self.assertNotIn('private text', self.stdout.getvalue())

    def test_wrapper_outside_repo(self):
        self.out.write_bytes(self.raw('native-simulation'))
        for args in [['validate', self.out], ['report', self.out]]:
            result = subprocess.run([cli.ROOT / 'derby', *args], cwd=self.root, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
