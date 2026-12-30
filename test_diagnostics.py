import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import bench
import diagnostics as diag


class Diagnostics(unittest.TestCase):
    def setUp(self):
        self.rows = [dict(id=r['id'], text=r['target'], status='ok', edits=1000)
                     for r in bench.corpus()]
        self.entry = dict(app=dict(name='Example', command=['private command'],
                                   version='1', processing='local'), trials=self.rows)
        self.report = dict(protocol='v1', mode='offline-text', platform='test',
                           manifest=bench.MANIFEST, reports=[self.entry])

    def run_report(self):
        return diag.diagnose(json.dumps(self.report).encode())

    def test_reproducible_and_minimal(self):
        report = self.run_report()
        self.assertEqual(report, self.run_report())
        self.assertEqual(report['input_sha256'], hashlib.sha256(json.dumps(self.report).encode()).hexdigest())
        self.assertNotIn('private command', json.dumps(report))
        self.assertNotIn('Maya Chen', json.dumps(report))
        self.assertTrue(report['complete'])
        app = report['reports'][0]
        self.assertEqual(app['app'], dict(name='Example', version='1', processing='local'))
        self.assertEqual(app['summary']['exact'], 6)
        self.assertEqual(app['summary']['character_edits_on_success'], 0)

    def test_formatting_and_meaning(self):
        self.rows[1]['text'] = 'Ask May Chen to call back.'
        self.rows[2]['text'] = 'we need forty-two boxes'
        self.rows[3]['text'] = 'First line second line'
        self.rows[4]['text'] = 'Meet me on Monday, sorry, Tuesday.'
        self.rows[5]['text'] = 'Are you ready'
        summary = self.run_report()['reports'][0]['summary']
        self.assertEqual(summary['exact'], 1)
        self.assertEqual(summary['details'], dict(name='mismatch', number='match', correction='mismatch'))
        self.assertEqual(summary['alignment_on_success'],
                         dict(reference_words=28, substitutions=1, insertions=2, deletions=0, errors=3))
        self.assertEqual(summary['wer_on_success'], 3/28)

    def test_detail_boundaries(self):
        for text, outcome in [('We need 142 boxes', 'mismatch'), ('We need -42 boxes', 'mismatch'),
                              ('We need 42% boxes', 'review'), ('We need $42 boxes', 'review'),
                              ('We need 042 boxes', 'mismatch'), ('We need 42 or 40 boxes', 'mismatch'),
                              ('Do not order 42 boxes', 'review'), ('We need ４２ boxes.', 'match')]:
            self.rows[2]['text'] = text
            self.assertEqual(self.run_report()['reports'][0]['summary']['details']['number'], outcome)

    def test_incomplete(self):
        self.rows[1] = dict(id='name', status='error')
        self.rows[2] = dict(id='number', status='timeout')
        del self.rows[3:]
        report = self.run_report()
        self.assertFalse(report['complete'])
        summary = report['reports'][0]['summary']
        self.assertEqual(summary['attempts'], 3)
        self.assertEqual(summary['exact_per_attempt'], 1/3)
        self.assertEqual(summary['unattempted'], 3)
        self.assertEqual(summary['details'], dict(name='error', number='timeout', correction='unattempted'))
        self.assertEqual(summary['wer_on_success'], 0)
        self.rows.clear()
        summary = self.run_report()['reports'][0]['summary']
        self.assertIsNone(summary['wer_on_success'])
        self.assertIsNone(summary['exact_per_attempt'])

    def test_alignment(self):
        self.assertEqual(diag.alignment(['a','b'], []), dict(reference_words=2, errors=2, substitutions=0,
                                                               deletions=2, insertions=0))
        self.assertEqual(diag.alignment(['a','b'], ['b','a'])['substitutions'], 2)
        self.assertEqual(diag.alignment(['a'], ['x','y','z'])['errors'], 3)

    def test_reject_invalid(self):
        for key, value in [('protocol','v2'), ('manifest','changed'), ('mode','unknown'),
                           ('reports',[self.entry, self.entry])]:
            old = self.report[key]
            self.report[key] = value
            with self.assertRaises(ValueError):
                self.run_report()
            self.report[key] = old
        for key, value in [('id','name'), ('status','missing'), ('text','  ')]:
            old = self.rows[0][key]
            self.rows[0][key] = value
            with self.assertRaises(ValueError):
                self.run_report()
            self.rows[0][key] = old

    def test_modes(self):
        for mode in ['native-key-event', 'native-simulation', 'live-stop-request','fixture-launch']:
            self.report['mode'] = mode
            for row in self.rows:
                row['wait_ms'] = 12.5
                row['first_ms'] = 5
            report = self.run_report()
            self.assertEqual(report['mode'], mode)
            self.assertEqual(report['reports'][0]['trials'][0]['wait_ms'], 12.5)
            if mode.startswith('native-'):
                self.assertEqual(report['reports'][0]['trials'][0]['first_ms'], 5)
                self.rows[0]['first_ms'] = 13
                with self.assertRaises(ValueError):
                    self.run_report()
                self.rows[0]['first_ms'] = 5
            self.rows[0]['wait_ms'] = float('nan')
            with self.assertRaises(ValueError):
                self.run_report()
        self.report['mode'] = 'offline-text'
        with self.assertRaises(ValueError):
            self.run_report()  # NaN is invalid JSON even in unused fields.
        self.rows[0]['wait_ms'] = 12.5
        self.assertNotIn('wait_ms', json.dumps(self.run_report()))

    def test_partial_cli_exit(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'partial.json'
            self.rows.pop()
            path.write_text(json.dumps(self.report))
            run = subprocess.run([sys.executable, 'diagnostics.py', str(path)],
                                 capture_output=True, text=True)
            self.assertEqual(run.returncode, 1)
            self.assertFalse(json.loads(run.stdout)['complete'])

    def test_numeric_boundaries_and_legacy_replay(self):
        for value in ['40.2', '４０．２', '40,2', '40, 2', '40 2', '40/2', '.42', '40. 2']:
            with self.subTest(value=value):
                self.rows[2]['text'] = f'We need {value} boxes.'
                scored = self.run_report()
                self.assertEqual(scored['diagnostics'], 'diagnostics-v2')
                summary = scored['reports'][0]['summary']
                self.assertNotEqual(summary['details']['number'], 'match')
                self.assertGreater(summary['wer_on_success'], 0)
        self.rows[2]['text'] = 'We need 40.2 boxes.'
        legacy = diag.diagnose(json.dumps(self.report).encode(), 'diagnostics-v1')
        self.assertEqual(legacy['diagnostics'], 'diagnostics-v1')
        self.assertEqual(legacy['reports'][0]['summary']['details']['number'], 'match')
        self.assertEqual(legacy['reports'][0]['summary']['wer_on_success'], 0)
        with self.assertRaises(ValueError):
            diag.diagnose(json.dumps(self.report).encode(), 'future')
