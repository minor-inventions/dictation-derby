import json
from pathlib import Path
import shutil
import tempfile
import unittest
import wave

import details


class DetailChallenge(unittest.TestCase):
    def setUp(self):
        self.rows = details.corpus()
        self.trials = [dict(id=r['id'], text=r['target'], status='ok') for r in self.rows]
        self.report = dict(protocol='detail-v1', manifest=details.MANIFEST,
                           platform='test', mode='offline-text',
                           reports=[dict(app=dict(name='fixture'), trials=self.trials)])

    def run_report(self):
        return details.diagnose(json.dumps(self.report).encode())

    def test_audio(self):
        self.assertEqual(len(set(r['sha256'] for r in self.rows)), 24)
        for row in self.rows:
            with wave.open(str(details.ROOT / 'clips' / 'detail-v1' / (row['id'] + '.wav'))) as f:
                self.assertEqual((f.getnchannels(), f.getframerate(), f.getsampwidth()), (1, 22050, 2))
                self.assertGreater(f.getnframes(), 22050)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            shutil.copy(details.ROOT / 'detail-v1.json', root)
            wavs = root / 'clips' / 'detail-v1'
            wavs.mkdir(parents=True)
            (wavs / (self.rows[0]['id'] + '.wav')).write_bytes(b'wrong')
            with self.assertRaisesRegex(ValueError, 'changed audio'):
                details.corpus(root)

    def test_contrast(self):
        self.trials[0]['text'] = self.trials[1]['text']
        output = self.run_report()
        self.assertNotIn('Patel', json.dumps(output))
        summary = output['reports'][0]['summary']
        self.assertEqual(summary['pairs_matched'], 11)
        self.assertEqual(summary['by_kind']['name'], {'match': 11, 'mismatch': 1})
        self.assertEqual(summary['by_voice']['en-rp']['match'], 12)

    def test_quantities(self):
        for text, expected in [('Print twenty-four copies.', 'match'),
                               ('Print 24% copies.', 'review'), ('Print -24 copies.', 'review'),
                               ('Print 25 copies.', 'mismatch'), ('Print 24 25 copies.', 'mismatch'),
                               ('Delete 24 copies.', 'review')]:
            self.assertEqual(details.detail(self.rows[10], text), expected)

    def test_partial(self):
        self.trials.pop()
        self.trials[0]['status'] = 'timeout'
        self.trials[1]['status'] = 'error'
        result = self.run_report()
        self.assertFalse(result['complete'])
        summary = result['reports'][0]['summary']
        self.assertEqual(summary['pairs_matched'], 10)
        self.assertEqual(summary['by_kind']['quantity']['unattempted'], 1)
        self.assertEqual(summary['successes'], 21)

    def test_wrong_protocol(self):
        for key, value in [('protocol', 'v1'), ('manifest', ''), ('mode', 'fixture-launch')]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                details.diagnose(json.dumps(dict(self.report, **{key: value})).encode())
