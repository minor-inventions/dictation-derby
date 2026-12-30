"""Cross-module checks for the 0.4 report, review and acquisition boundaries."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import bench
import derby_cli
import human
import review
import study
import suite
import validate


def raw(data):
    return json.dumps(data).encode()


def example(corpus, repeats=2, mode='offline-text'):
    apps = []
    for name in ['Base', 'New']:
        trials = []
        for number in range(1, repeats + 1):
            for index, clip in enumerate(corpus.rows):
                trial = dict(id=clip['id'], status='ok', text=clip['target'], repeat=number)
                if mode != 'offline-text':
                    trial.update(first_ms=50, wait_ms=150 + (index if name == 'New' else 0))
                trials.append(trial)
        apps.append(dict(app=dict(name=name, command=['never run']), trials=trials))
    return dict(protocol=corpus.protocol, manifest=corpus.manifest, mode=mode, platform='test',
                reports=apps, repeats=repeats)


class Study(unittest.TestCase):
    def setUp(self):
        self.corpus = suite.load('developer-v1')
        self.data = example(self.corpus)
        self.second = self.data['reports'][1]['trials']

    def test_critical_differences_and_privacy(self):
        self.second[0]['text'] = self.second[0]['text'].replace('Protocol.swift', 'Other.swift')
        self.second[1]['text'] = 'private output'
        self.second[2]['text'] = self.second[2]['text'].removesuffix('.')
        scored = study.diagnose(raw(self.data))
        self.assertTrue(scored['complete'])
        summary = scored['reports'][1]['summary']
        self.assertEqual(summary['critical_details'], dict(match=30, mismatch=1, review=1))
        self.assertEqual(summary['exact'], 29)
        self.assertEqual(summary['consistency'], dict(complete_clips=16, changed_clips=3))
        self.assertEqual(summary['by_category']['path']['planned'], 4)
        self.assertEqual([r['exact'] for r in summary['rounds']], [13, 16])
        self.assertEqual(scored['paired'][0]['metrics']['exact_pp']['delta'], -9.375)
        for phrase in ['Protocol.swift', 'Other.swift', 'private output', 'never run', 'wait_ms']:
            self.assertNotIn(phrase, json.dumps(scored))

    def test_replays_do_not_inflate_independent_units(self):
        results = []
        for rounds in [1, 3]:
            data = example(self.corpus, rounds, 'native-key-event')
            for trial in data['reports'][0]['trials'][::2]:
                trial['text'] += '!'
            score = study.diagnose(raw(data))
            self.assertEqual(score['bootstrap']['unit'], 'clip')
            pair = score['paired'][0]
            self.assertEqual(pair['units'], 16)
            metrics = pair['metrics']
            self.assertEqual(metrics['wait_ms']['delta'], 7.5)
            self.assertEqual(metrics['exact_pp']['delta'], 50)
            self.assertFalse(metrics['exact_pp']['inconclusive'])
            results.append(pair)
        self.assertEqual(results[0], results[1])

    def test_failures_and_missing_suffix_never_produce_a_comparison(self):
        self.second[16:] = [dict(id=self.second[0]['id'], status='timeout', repeat=2)]
        self.assertFalse(validate.check(raw(self.data)))
        scored = study.diagnose(raw(self.data))
        self.assertFalse(scored['complete'])
        summary = scored['reports'][1]['summary']
        self.assertEqual((summary['successes'], summary['timeouts'], summary['unattempted']),
                         (16, 1, 15))
        self.assertNotIn('paired', scored)
        self.assertEqual(scored['reports'][1]['trials'][-1]['repeat'], 2)
        with self.assertRaises(ValueError):
            review.review(self.data, None, 13, sendable=True)

    def test_reject_bad_order_repeats_and_wrong_suite(self):
        for mutation in [dict(repeats=True), dict(repeats=0), dict(repeats=1), dict(repeats=11),
                         dict(manifest='wrong'), dict(mode='fixture-launch')]:
            with self.assertRaises(ValueError):
                validate.check(raw(dict(self.data, **mutation)))
        for value in [True, 1, '2', None]:
            self.second[16]['repeat'] = value
            with self.assertRaises(ValueError):
                study.diagnose(raw(self.data))
        self.second[16]['repeat'] = 2
        self.second[16]['id'] = self.second[17]['id']
        with self.assertRaises(ValueError):
            study.diagnose(raw(self.data))

    def test_timing_and_judgments_have_separate_gates(self):
        calls = Mock(return_value='sendable')
        with self.assertRaises(ValueError):
            review.review(self.data, calls, 1)
        calls.assert_not_called()
        self.second[1]['text'] = 'critical mistake'
        self.second[2]['text'] = 'minor mistake'
        def vote(target, draft):
            return 'sendable' if draft == target else 'critical' if 'critical' in draft else 'edit'
        result = review.review(self.data, vote, 77, sendable=True)
        self.assertNotIn('edit_ms', json.dumps(result))
        scored = study.diagnose(raw(result))
        self.assertEqual(scored['reports'][1]['summary']['judgments'],
                         dict(sendable=30, critical=1, edit=1))
        self.assertEqual(scored['paired'][0]['metrics']['sendable_pp']['delta'], -6.25)
        self.second[-1].pop('judgment')
        with self.assertRaises(ValueError):
            validate.check(raw(result))
        live = example(self.corpus, 2, 'native-key-event')
        reviewed = review.review(live, lambda a, b: 450, 1)
        self.assertEqual(reviewed['reports'][0]['summary']['wait_and_edit_minutes_per_100'], 1)
        reviewed['reports'][0]['summary']['wait_and_edit_minutes_per_100'] = 42
        scored = study.diagnose(raw(reviewed))
        self.assertEqual(scored['reports'][0]['summary']['wait_and_edit_minutes_per_100'], 1)
        self.assertIn('wait_and_edit_minutes_per_100', scored['paired'][0]['metrics'])
        reviewed['reports'][0]['trials'][-1]['edit_ms'] = -10
        with self.assertRaises(ValueError):
            validate.check(raw(reviewed))

    def test_original_corpus_in_multiple_rounds(self):
        data = example(suite.load('v1'), 3)
        data['reports'][0]['trials'][8]['text'] = 'We need 40.2 boxes.'
        scored = study.diagnose(raw(data))
        self.assertEqual(scored['reports'][0]['summary']['critical_details'],
                         dict(match=8, mismatch=1))
        self.assertTrue(scored['paired'][0]['metrics']['exact_pp']['inconclusive'])

    def test_no_rankings_or_judgments_for_simulation(self):
        data = example(self.corpus, mode='native-simulation')
        self.assertNotIn('paired', study.diagnose(raw(data)))
        for sendable in (True, False):
            with self.assertRaises(ValueError):
                review.review(data, None, 11, sendable=sendable)

    def test_human_import_groups_and_tamper_detection(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            rows = []
            for i, clip in enumerate(bench.corpus()):
                name = clip['id'] + '.wav'
                (path / name).write_bytes(bench.clip(clip).read_bytes())
                rows.append(dict(audio=name, target='test target', category='test', speaker=str(i % 2)))
            source, dest = path / 'cases.json', path / 'private'
            source.write_bytes(raw(rows))
            with redirect_stdout(io.StringIO()):
                human.main([str(source), '--accept-rights', '--output', str(dest)])
            corpus = suite.load('human-v1', dest)
            data = example(corpus, 3)
            score = study.diagnose(raw(data), dest)
            self.assertEqual(score['bootstrap']['unit'], 'speaker')
            self.assertEqual(score['paired'][0]['units'], 2)
            self.assertIsNone(score['paired'][0]['metrics']['exact_pp']['ci95'])
            self.assertNotIn('test target', json.dumps(score))
            (dest / 'clip-001.wav').write_bytes(b'wrong')
            with self.assertRaisesRegex(ValueError, 'audio'):
                validate.check(raw(data), human_dir=dest)
            (dest / 'manifest.json').write_bytes(b'[]')
            with self.assertRaisesRegex(ValueError, 'manifest'):
                suite.load('human-v1', dest)

    def test_live_human_permission_before_build_or_playback(self):
        with patch.object(derby_cli, 'build') as build, redirect_stderr(io.StringIO()) as log:
            self.assertEqual(derby_cli.main(['run', '--suite', 'human-v1']), 2)
            self.assertIn('--allow-human-audio', log.getvalue())
            build.assert_not_called()
