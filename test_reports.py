"""Exercise raw report consumers without launching Tk, apps or adapters."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock

import bench
import details
import diagnostics
import review
import validate


class Reports(unittest.TestCase):
    def setUp(self):
        self.rows = [dict(id=r['id'], status='ok', text=r['target'], wait_ms=20, edits=100)
                     for r in bench.corpus()]
        self.entry = dict(app=dict(name='A'), trials=self.rows)
        self.report = dict(protocol='v1', manifest=bench.MANIFEST, platform='test',
                           mode='fixture-launch', reports=[self.entry])

    def reject_review(self):
        original = deepcopy(self.report)
        edit = Mock(return_value=100)
        with self.assertRaises(ValueError):
            review.review(self.report, edit, 42)
        edit.assert_not_called()
        self.assertEqual(self.report, original)

    def test_ineligible_modes_even_with_timing(self):
        for mode in ['offline-text', 'native-simulation', 'other', None]:
            self.report['mode'] = mode
            self.reject_review()
        del self.report['mode']
        self.reject_review()

    def test_preflight_checks_last_adapter_before_first_edit(self):
        self.report['mode'] = 'native-key-event'
        for row in self.rows:
            row['first_ms'] = 12
        second = deepcopy(self.entry)
        second['app']['name'] = 'B'
        self.report['reports'].append(second)
        for change in [dict(wait_ms=-1), dict(wait_ms=True), dict(wait_ms=10_001),
                       dict(wait_ms=float('inf')), dict(first_ms=False),
                       dict(wait_ms=float('nan')), dict(first_ms=21), dict(text='  '),
                       dict(status='timeout'), dict(id='other')]:
            second['trials'][-1] = dict(self.rows[-1], **change)
            self.reject_review()
        for key in ['wait_ms', 'first_ms', 'text']:
            second['trials'][-1] = self.rows[-1].copy()
            del second['trials'][-1][key]
            self.reject_review()

    def test_review_recomputes_edits(self):
        for mode in ['fixture-launch', 'live-stop-request']:
            self.report['mode'] = mode
            result = review.review(deepcopy(self.report), lambda a, b: 580, 42)
            summary = result['reports'][0]['summary']
            self.assertEqual(summary['unchanged'], 6)
            self.assertEqual(summary['wait_and_edit_minutes_per_100'], 1)

    def test_offline_cli_rejects_before_loading_tk(self):
        self.report['mode'] = 'offline-text'
        for row in self.rows:
            del row['wait_ms'], row['edits']
        raw = json.dumps(self.report)
        self.assertTrue(diagnostics.diagnose(raw.encode())['complete'])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'offline.json'
            path.write_text(raw)
            (Path(folder) / 'tkinter.py').write_text('raise AssertionError("Tk loaded")')
            run = subprocess.run([sys.executable, 'review.py', str(path)],
                                 env={'PYTHONPATH': folder}, text=True, capture_output=True)
            self.assertEqual(run.returncode, 2, run.stderr)
            self.assertIn('mode', run.stderr)
            self.assertNotIn('Traceback', run.stderr)
            self.assertEqual(run.stdout, '')

    def test_invalid_documents(self):
        raw = json.dumps(self.report)
        for bad in ['[]', 'null', '{"protocol":"v1"}', raw.replace('"A"', '"A","name":"B"'),
                    raw.replace('"A"', '"\\ud800"'), raw.replace('100', 'NaN'),
                    raw.replace('100', '1e400'), raw.replace('100', 'Infinity')]:
            with self.subTest(prefix=bad[:15]), self.assertRaises(ValueError):
                diagnostics.diagnose(bad.encode())
        for bad in [None, {}, [], [None], [dict(app='A', trials=[])],
                    [dict(app=dict(name='A'), trials=[None])]]:
            self.report['reports'] = bad
            self.reject_review()

    def test_validator_exit_codes_and_privacy(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'report.json'

            def check(expected, *flags):
                path.write_text(json.dumps(self.report))
                run = subprocess.run([sys.executable, 'validate.py', str(path), *flags],
                                     capture_output=True, text=True)
                self.assertEqual(run.returncode, expected, run.stderr)
                self.assertNotIn('secret', run.stdout + run.stderr)
                self.assertNotIn('Traceback', run.stderr)

            self.rows[0]['text'] = 'secret'
            check(0, '--review')
            self.report['mode'] = 'offline-text'
            check(0)
            check(2, '--review')
            self.rows.pop()
            check(1)
            self.rows[0]['id'] = 'secret'
            check(2)

    def test_detail_contract(self):
        self.report.update(protocol='detail-v1', manifest=details.MANIFEST, mode='offline-text')
        self.rows[:] = [dict(id=r['id'], text=r['target'], status='ok') for r in details.corpus()]
        raw = json.dumps(self.report).encode()
        self.assertTrue(validate.check(raw))
        with self.assertRaises(ValueError):
            validate.check(raw, review=True)
        self.rows[0]['status'] = 'error'
        self.assertFalse(validate.check(json.dumps(self.report).encode()))
        for bad in [None, 'invalid', [], dict(name='')]:
            self.entry['app'] = bad
            with self.assertRaises(ValueError):
                details.diagnose(json.dumps(self.report).encode())
