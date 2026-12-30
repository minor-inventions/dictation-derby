"""Race CLI contracts without invoking an app, posting shortcuts or opening an editor."""
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
import subprocess
import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import derby_cli as cli
import provenance
import suite
from test_study import example
import validate


class Race(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.runner = self.root / 'derby-mac'
        self.runner.write_bytes(b'example runner')
        self.path = self.root / 'run.json'
        self.settings = self.root / 'settings.json'
        self.config = self.root / 'apps.json'
        self.apps = json.loads(cli.EXAMPLE.read_bytes())
        for i, app in enumerate(self.apps):
            app.update(id=f'tool-{i}', version=str(i + 1))
        self.config.write_text(json.dumps(self.apps))
        self.args = ['race', 'tool-1', 'tool-0', '--config', self.config, '-o', self.path]
        self.data = example(suite.load('v1'), 1, 'native-simulation')
        self.data.update(race=True, runner='derby-mac-4')
        for entry, app in zip(self.data['reports'], self.apps[::-1]):
            entry['app'] = app

    def invoke(self, *args):
        self.stdout, self.stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(self.stdout), redirect_stderr(self.stderr):
            return cli.main(list(map(str, args)))

    def test_simulation_selection_and_private_evidence(self):
        secret = 'my-private-setting'
        self.settings.write_text(json.dumps(dict(network=secret, apps={'tool-1': dict(model=secret)})))
        raw = json.dumps(self.data).encode()
        with patch.object(cli, 'build', return_value=self.runner), \
                patch.object(cli, 'native', return_value=(0, raw)) as invoke:
            self.assertEqual(self.invoke(*self.args, '--simulate', '--settings', self.settings), 0)
            self.assertEqual(invoke.call_count, 1)
            binary, mode, payload = invoke.call_args.args
            self.assertEqual((binary, mode), (self.runner, '--simulate-race'))
            self.assertEqual(payload['apps'], self.apps[::-1])
            self.assertEqual(payload['repeats'], 1)
            self.assertFalse(payload['allowHumanAudio'])
            self.assertNotIn(secret, json.dumps(payload))
            self.assertEqual(self.invoke(*self.args, '--simulate'), 2)
            self.assertEqual(invoke.call_count, 1)
        record = json.loads(self.path.read_bytes())['provenance']
        self.assertEqual(record['schema'], 'derby-run-v1')
        self.assertEqual(record['runner_sha256'], hashlib.sha256(self.runner.read_bytes()).hexdigest())
        self.assertEqual(record['settings'], {'App B': {'model': secret}})
        self.assertEqual(record['network'], secret)
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.invoke('report', self.path, '--json'), 0)
        output = self.stdout.getvalue()
        self.assertNotIn(secret, output)
        result = json.loads(output)
        self.assertTrue(result['race'])
        self.assertTrue(result['head_to_head'][0]['scripted'])
        self.assertNotIn('paired', result)

    def test_live_race_aborted_during_scoring_saves_partial_evidence(self):
        self.data.update(mode='native-key-event', warmup='detail-v1/en-us-invite-0')
        self.data['reports'][0]['trials'] = [dict(id='plain', repeat=1, status='error')]
        self.data['reports'][1]['trials'] = []
        raw = json.dumps(self.data).encode()
        with patch.object(cli, 'build', return_value=self.runner), \
                patch.object(cli, 'native', side_effect=[(0, b''), (1, raw)]) as invoke:
            self.assertEqual(self.invoke(*self.args), 1, self.stderr.getvalue())
            self.assertEqual([c.args[1] for c in invoke.call_args_list], ['--check', '--race-suite'])
        self.assertFalse(validate.check(self.path.read_bytes()))
        self.assertIn('Incomplete', self.stdout.getvalue())
        self.assertEqual(self.invoke('report', self.path, '--html', self.root / 'partial.html'), 1)
        self.assertTrue((self.root / 'partial.html').exists())

    def test_reject_bad_settings_or_missing_permission_before_build(self):
        with patch.object(cli, 'build') as build:
            self.assertEqual(self.invoke(*self.args, '--suite', 'human-v1'), 2)
            self.assertIn('--allow-human-audio', self.stderr.getvalue())
            self.assertEqual(self.invoke(*self.args, '--apps', 'tool-0'), 2)
            self.assertEqual(self.invoke(*self.args, '--allow-human-audio'), 2)
            for obj in [[], {}, {'network': '\n'}, {'apps': []}, {'apps': {'missing': {'model': 'a'}}},
                        {'apps': {'tool-1': {'secret': 'x'}}}, {'apps': {'tool-1': {'cleanup': []}}}]:
                self.settings.write_text(json.dumps(obj))
                self.assertEqual(self.invoke(*self.args, '--settings', self.settings), 2)
            build.assert_not_called()

    def test_invalid_race_evidence(self):
        for change in [dict(race=1), dict(mode='offline-text'), dict(mode='native-key-event'),
                       dict(warmup='detail-v1/en-us-invite-0')]:
            with self.assertRaises(ValueError):
                validate.check(json.dumps(dict(self.data, **change)).encode())

    def test_no_git_checkout_is_supported(self):
        with patch.object(provenance, 'ROOT', self.root):
            self.assertNotIn('revision', provenance.capture(self.runner, {}))

    def test_html_private_and_no_overwrite(self):
        self.data['provenance'] = dict(settings={'App A': {'model': 'hidden setting'}})
        self.data['reports'][0]['trials'][0]['text'] = 'unshareable draft'
        self.path.write_text(json.dumps(self.data))
        out = self.root / 'subdir' / 'results.html'
        self.assertEqual(self.invoke('report', self.path, '--html', out), 0)
        self.assertEqual(out.stat().st_mode & 0o777, 0o600)
        page = out.read_text()
        self.assertIn('App A', page)
        self.assertNotIn('unshareable draft', page)
        self.assertNotIn('hidden setting', page)
        self.assertEqual(self.invoke('report', self.path, '--html', out), 2)
        self.assertEqual(out.read_text(), page)

    def test_two_build_html_shows_regressions_and_withholds_private_data(self):
        data = example(suite.load('developer-v1'), 1, 'offline-text')
        data['reports'] = data['reports'][:1]
        app = data['reports'][0]['app']
        app.update(name='Same build label', version='1')
        data['provenance'] = dict(schema='derby-run-v1', hardware='sensitive model')
        self.path.write_text(json.dumps(data))
        other = self.root / 'next.json'
        report = self.root / 'diff.html'
        app.update(version='2')
        data['provenance']['hardware'] = 'other sensitive model'
        trial = data['reports'][0]['trials'][0]
        trial['text'] = trial['text'].replace('Protocol.swift', 'Secret.swift')
        other.write_text(json.dumps(data))
        cmd = [sys.executable, cli.ROOT / 'derby', 'compare', self.path, other, '--html', report]
        proc = subprocess.run(cmd, capture_output=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        page = report.read_text()
        for word in ['Hardware differs', 'Baseline · Same build label', 'Candidate · Same build label',
                     'Detail lost', 'Loss', '95% interval']:
            self.assertIn(word, page)
        for word in ['Secret.swift', 'Protocol.swift', 'sensitive model', 'never run']:
            self.assertNotIn(word, page)
        self.assertEqual(subprocess.run(cmd, capture_output=True).returncode, 2)
        self.assertEqual(page, report.read_text())

    def test_terminal_pairs_show_every_interval_once(self):
        data = example(suite.load('v1'), 2, 'native-key-event')
        data.update(judgment_seed=42, review_seed=24)
        for entry in data['reports']:
            for t in entry['trials']:
                t.update(judgment='sendable', edit_ms=1000)
        self.path.write_text(json.dumps(data))
        self.assertEqual(self.invoke('report', self.path), 0)
        text = self.stdout.getvalue()
        self.assertEqual(text.count('95% CI'), 4)
        self.assertEqual(text.count('Mean wait '), 1)
        self.assertIn('6 clip groups', text)
        self.assertIn('Sendable +0.0 pp', text)
