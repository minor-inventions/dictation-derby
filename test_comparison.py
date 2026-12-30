"""Comparisons across builds and app selections, using scripted data only."""
from contextlib import redirect_stdout
from copy import deepcopy
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import bench
import compare
import comparison
import details
import human
import study
import suite


def raw(data):
    return json.dumps(data).encode()


def example(protocol='v1', rounds=None, mode='offline-text', directory=None):
    if protocol == 'detail-v1':
        clips, manifest = details.corpus(), details.MANIFEST
    else:
        corpus = suite.load(protocol, directory)
        clips, manifest = corpus.rows, corpus.manifest
    trials = []
    for n in range(1, (rounds or 1) + 1):
        for clip in clips:
            t = dict(id=clip['id'], text=clip['target'], status='ok')
            if rounds:
                t['repeat'] = n
            if mode != 'offline-text':
                t.update(first_ms=25, wait_ms=100)
            trials.append(t)
    app = dict(name='Build', version='1', command=['Secret'], processing='local')
    data = dict(protocol=protocol, mode=mode, platform='Secret',
                manifest=manifest, reports=[dict(app=app, trials=trials)])
    if rounds:
        data['repeats'] = rounds
    return data


def add_app(data, name='New'):
    entry = deepcopy(data['reports'][0])
    entry['app']['name'] = name
    data['reports'].append(entry)
    return entry


class Comparison(unittest.TestCase):
    def test_native_versions_rescored_and_private(self):
        data = example(mode='native-key-event')
        before = raw(data)
        app = data['reports'][0]
        app['app']['version'] = '2'
        app['summary'] = dict(exact=6)
        app['trials'][2].update(text='We need 14 boxes.', first_ms=85, wait_ms=400, exact=True)
        app['trials'][4]['text'] = 'Secret'
        pair = comparison.between(before, raw(data))
        self.assertEqual(pair['candidate']['exact'], 4)
        self.assertEqual(pair['candidate']['version'], '2')
        self.assertEqual(pair['totals'], dict(wins=0, losses=2, ties=4, failures=0,
                                              regressions=1, recoveries=0, reviews=1))
        self.assertEqual(pair['deltas']['mean_wait_ms'], 50)
        self.assertEqual(pair['deltas']['mean_first_ms'], 10)
        self.assertEqual(pair['paired']['metrics']['wait_ms']['delta'], 50)
        self.assertAlmostEqual(pair['deltas']['exact_pp'], -100 / 3)
        self.assertGreater(pair['deltas']['wer_pp'], 0)
        for text in ['need', 'boxes', 'Secret', 'Maya']:
            self.assertNotIn(text, json.dumps(pair) + comparison.render(pair))
        self.assertIn('number round 1 · loss · regression', comparison.render(pair))
        self.assertEqual(comparison.between(raw(data), before)['totals']['recoveries'], 1)

    def test_within_select_repeated_category_and_cached_scores(self):
        data = example('developer-v1', 2)
        changed = add_app(data)
        add_app(data, 'Third')
        changed['trials'][16]['text'] = 'Open Sources/DerbyCore/Other.swift in the editor.'
        changed['trials'][3]['text'] = 'Secret'
        data['reports'][0]['trials'][16]['text'] = data['reports'][0]['trials'][16]['text'][:-1]
        blob = raw(data)
        pairs = comparison.within(blob)
        self.assertEqual(len(pairs), 2)
        self.assertEqual(comparison.within(blob, scores=study.diagnose(blob)), pairs)
        self.assertEqual(pairs[0]['trials'][16]['outcome'], 'tie')
        self.assertEqual(pairs[0]['trials'][16]['critical'], 'regression')
        self.assertEqual(pairs[0]['trials'][16]['repeat'], 2)
        self.assertEqual(pairs[0]['by_category']['path']['regressions'], 1)
        self.assertEqual(pairs[0]['by_category']['flag']['reviews'], 1)
        self.assertIsNone(pairs[0]['deltas']['mean_wait_ms'])
        self.assertEqual(pairs[1]['totals']['wins'], 1)
        with self.assertRaisesRegex(ValueError, 'baseline-app'):
            comparison.between(blob, blob)
        with self.assertRaisesRegex(ValueError, 'candidate-app'):
            comparison.between(blob, blob, 'New')
        with self.assertRaisesRegex(ValueError, 'No app'):
            comparison.between(blob, blob, 'New', 'missing')
        selected = comparison.between(blob, blob, 'New', 'Third')
        self.assertEqual(selected['totals']['recoveries'], 1)
        self.assertEqual(selected['paired']['units'], 16)
        self.assertEqual(selected['warnings'], [])
        with self.assertRaises(ValueError):
            comparison.within(blob, scores=study.diagnose(raw(dict(data, platform='changed'))))

    def test_failures_and_missing_rounds_are_separate(self):
        data = example('v1', 2)
        entry = add_app(data)
        entry['trials'][0]['status'] = 'error'
        data['reports'][0]['trials'][0]['status'] = 'timeout'
        entry['trials'][2]['status'] = 'timeout'
        del entry['trials'][6:]
        pair = comparison.within(raw(data))[0]
        self.assertEqual(pair['totals']['failures'], 8)
        self.assertEqual(pair['totals']['ties'], 4)
        self.assertEqual(pair['totals']['losses'], 0)
        self.assertEqual(pair['totals']['regressions'], 0)
        self.assertFalse(pair['complete'])
        self.assertTrue(all(v is None for v in pair['deltas'].values()))
        self.assertEqual(pair['trials'][8]['candidate']['status'], 'unattempted')
        self.assertIsNone(pair['trials'][8]['candidate']['exact'])
        self.assertNotIn('paired', comparison.between(raw(data), raw(data), 'Build', 'New'))

    def test_whole_run_must_succeed_for_deltas(self):
        data = example()
        add_app(data)
        add_app(data, 'Third')['trials'].pop()
        blob = raw(data)
        for pair in [comparison.within(blob)[0], comparison.between(blob, blob, 'Build', 'New')]:
            self.assertFalse(pair['complete'])
            self.assertEqual(pair['totals']['failures'], 0)
            self.assertTrue(all(v is None for v in pair['deltas'].values()))
            self.assertNotIn('paired', pair)

    def test_scripted_inputs_cannot_produce_product_claims(self):
        for mode in ['fixture-launch', 'native-simulation']:
            data = example(mode=mode)
            entry = add_app(data)
            entry['trials'][0]['text'] = 'Secret'
            pair = comparison.within(raw(data))[0]
            self.assertTrue(pair['scripted'])
            self.assertIn('Scripted', comparison.render(pair))
            self.assertNotIn('wins', comparison.render(pair))
            self.assertNotIn('paired', pair)
            self.assertTrue(all(v is None for v in pair['deltas'].values()))

    def test_strict_matching_and_validation(self):
        data = example()
        for changed in [dict(data, manifest='wrong'), dict(data, warmup='different'),
                        example('developer-v1', 1), example('v1', 2),
                        example(mode='native-key-event')]:
            with self.assertRaises(ValueError):
                comparison.between(raw(data), raw(changed))
        self.assertTrue(comparison.between(raw(data), raw(example('v1', 1)))['complete'])
        with self.assertRaises(ValueError):
            comparison.between(raw(data), raw(data), human_dir=Path('.'))
        data['reports'][0]['trials'].reverse()
        with self.assertRaises(ValueError):
            comparison.within(raw(data))
        with self.assertRaises(ValueError):
            comparison.within(b'{"x":1,"x":2}')
        with self.assertRaises(ValueError):
            comparison.within(raw(example('developer-v1', 1)), version='diagnostics-v1')

    def test_environment_warnings_exclude_values(self):
        data = example(mode='native-key-event')
        data['warmup'] = 'detail-v1/en-us-invite-0'
        data['provenance'] = dict(schema='derby-run-v1', hardware='Secret1', network='Secret',
                                  settings={'Build': {'cleanup': 'Secret'}})
        before = raw(data)
        data.update(platform='Secret2', runner='Secret', race=True, repeats=1)
        data['reports'][0]['app'].update(gesture='hold', keyCode=49, modifiers=['control'])
        for t in data['reports'][0]['trials']:
            t['repeat'] = 1
        data['reports'][0]['app']['processing'] = 'cloud'
        data['provenance'].update(hardware='Secret2', network='Secret2',
                                  settings={'Build': {'cleanup': 'Secret2'}})
        pair = comparison.between(before, raw(data))
        warnings = ' '.join(pair['warnings'])
        for label in ['Hardware', 'Network', 'Platforms', 'Runner', 'Pacing', 'Processing', 'settings', 'bindings']:
            self.assertIn(label, warnings)
        self.assertNotIn('Secret', json.dumps(pair))
        data.pop('provenance')
        self.assertIn('provenance', ' '.join(comparison.between(before, raw(data))['warnings']))

    def test_human_speakers_and_corpus_integrity(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            rows = []
            for i, clip in enumerate(bench.corpus()):
                name = clip['id'] + '.wav'
                (path / name).write_bytes(bench.clip(clip).read_bytes())
                rows.append(dict(audio=name, target='Secret', speaker=str(i % 2), category='chat'))
            source, dest = path / 'input.json', path / 'samples'
            source.write_bytes(raw(rows))
            with redirect_stdout(io.StringIO()):
                human.main([str(source), '--output', str(dest), '--accept-rights'])
            blob = raw(example('human-v1', 2, directory=dest))
            pair = comparison.between(blob, blob, human_dir=dest)
            self.assertEqual(pair['paired']['units'], 2)
            self.assertIsNone(pair['paired']['metrics']['exact_pp']['ci95'])
            self.assertEqual(pair['by_category']['chat']['ties'], 12)
            self.assertNotIn('Secret', json.dumps(pair))
            (dest / 'clip-001.wav').write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, 'audio'):
                comparison.between(blob, blob, human_dir=dest)

    def test_cli_formats_exit_codes_and_legacy_contract(self):
        with tempfile.TemporaryDirectory() as tmp:
            first, second = Path(tmp) / 'old', Path(tmp) / 'new'
            def run(*args):
                result = subprocess.run([sys.executable, compare.__file__, first, second, *args],
                                        capture_output=True, text=True)
                return result.returncode, result.stdout
            data = example('detail-v1')
            first.write_bytes(raw(data))
            data['reports'][0]['trials'][0]['text'] = 'Invite Gina Patel to lunch.'
            second.write_bytes(raw(data))
            self.assertEqual(json.loads(run()[1]), compare.compare(first.read_bytes(), second.read_bytes()))
            self.assertEqual(json.loads(run('--json')[1])['totals']['regressions'], 1)
            data = example()
            first.write_bytes(raw(data))
            second.write_bytes(raw(data))
            self.assertIn('6 ties', run()[1])
            add_app(data)['trials'].pop()
            second.write_bytes(raw(data))
            self.assertEqual(run()[0], 2)
            code, output = run('--candidate-app', 'New', '--json')
            self.assertEqual(code, 1)
            self.assertFalse(json.loads(output)['complete'])
            self.assertEqual(run('--candidate-app', 'Build')[0], 1)
