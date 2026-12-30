import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave

import bench
from review import review


class Benchmark(unittest.TestCase):
    def test_corpus(self):
        for row in bench.corpus():
            with wave.open(str(bench.clip(row))) as audio:
                self.assertEqual(audio.getframerate(), 22050)
                self.assertGreater(audio.getnframes(), 22050)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copy('v1.json', root)
            (root / 'clips').mkdir()
            (root / 'clips/plain.wav').write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, 'changed audio'):
                bench.corpus(root)

    def test_revisions(self):
        editor = bench.Editor()
        ticks = iter([0, .2, .6, .8, 1.31])
        def pump():
            editor.value = next(values)
            return True
        values = iter(['', 'a', 'b', 'b', 'b'])
        self.assertEqual(bench.observe(editor, 0, pump, lambda: next(ticks), lambda _: None),
                         dict(status='ok', text='b', wait_ms=600))

    def test_failures(self):
        row = bench.corpus()[0]
        with patch.object(bench, 'LIMIT', .35):
            for code, status in [('exit(1)', 'error'), ('pass', 'timeout'),
                                 ('import time; time.sleep(30)', 'timeout')]:
                app = dict(command=[sys.executable, '-c', code])
                self.assertEqual(bench.trial(app, row), dict(status=status))

    def test_effort(self):
        self.assertEqual(bench.edits('A\nb.', 'ab'), 3)
        rows = [dict(status='ok', edits=0, wait_ms=600), dict(status='timeout')]
        self.assertIsNone(bench.summary(rows)['wait_minutes_per_100'])
        self.assertEqual(bench.summary(rows)['unchanged'], 1)
        self.assertEqual(bench.summary(rows[:1])['wait_minutes_per_100'], 1)

    def test_compare_and_review(self):
        with patch.object(bench, 'QUIET', .02):
            reports = bench.compare(json.loads(Path('demo.json').read_text()))
        exact, degraded = [r['trials'] for r in reports]
        self.assertEqual([r['edits'] for r in exact], [0]*6)
        self.assertEqual(bench.summary(degraded)['unchanged'], 1)
        for row in exact + degraded:
            row['wait_ms'] = 600
        report = dict(manifest=bench.MANIFEST, protocol='v1', reports=reports,
                      platform='test', mode='fixture-launch')
        review(report, lambda a, b: 600 if a == b else 1200, 42)
        key = 'wait_and_edit_minutes_per_100'
        self.assertEqual(reports[0]['summary'][key], 2)
        self.assertGreater(reports[1]['summary'][key], 2)
        degraded.pop()
        with self.assertRaises(ValueError):
            review(report, None, 42)

    def test_native_review(self):
        rows = [dict(id=r['id'], text=r['target'] + '!', status='ok', wait_ms=50, first_ms=10)
                for r in bench.corpus()]
        report = dict(manifest=bench.MANIFEST, protocol='v1', platform='test',
                      reports=[dict(app=dict(name='A'), trials=rows)],
                      mode='native-simulation')
        with self.assertRaises(ValueError):
            review(report, None, 42)
        report['mode'] = 'native-key-event'
        review(report, lambda a, b: 100, 42)
        self.assertEqual(report['reports'][0]['summary']['edits_on_success'], 6)

    def test_live_sequence_and_failure_cleanup(self):
        app = dict(start=['begin'], stop=['end'])
        row = bench.corpus()[0]
        with patch.object(bench, 'Editor') as editor, patch.object(bench, 'execute') as run, \
                patch.object(bench.time, 'sleep'), patch.object(bench, 'QUIET', 0):
            editor.return_value.read.return_value = row['target']
            result = bench.trial(app, row, object())
            self.assertEqual(result['edits'], 0)
            self.assertEqual([c.args[0] for c in run.call_args_list],
                             [['begin'], ['/usr/bin/afplay', str(bench.clip(row))], ['end']])
            run.side_effect = [None, RuntimeError(), None]
            self.assertEqual(bench.trial(app, row, object()), dict(status='error'))
            self.assertEqual(run.call_args.args[0], ['end'])
