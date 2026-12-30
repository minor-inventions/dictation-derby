"""End-to-end personal suite checks. All audio comes from test fixtures."""
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import random
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import wave

import bench
import comparison
import conditions
import derby_cli
import human
import race_html
import record
import scenarios
import study
import suite
import validate
from test_study import example, raw


class Personal(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.dest = self.root / 'results/personal'
        self.wav = self.root / 'input.wav'
        self.wav.write_bytes((suite.ROOT / 'clips/plain.wav').read_bytes())
        root_patch = patch.object(suite, 'ROOT', self.root)
        root_patch.start()
        self.addCleanup(root_patch.stop)
        self.source = self.root / 'input.json'

    def create(self, name='personal', ids=('correction-01', 'negation-01')):
        split = suite.PERSONAL[name]
        prompts = scenarios.select(split=split, ids=ids)
        self.source.write_bytes(raw([dict(scenario_id=p['id'], target=p['target'] or 'Private text.',
                                         audio=self.wav.name) for p in prompts]))
        with redirect_stdout(io.StringIO()):
            record.main(['--split', split, '--from-json', str(self.source), '--accept-rights',
                         '--output', str(self.root / 'results' / name)])
        return suite.for_run(name)

    def test_personal_alias_requires_consent_and_round_trips(self):
        for name in suite.PERSONAL:
            with patch.object(derby_cli, 'build') as build, redirect_stderr(io.StringIO()) as log:
                self.assertEqual(derby_cli.main(['race', '--suite', name]), 2)
                self.assertIn('--allow-human-audio', log.getvalue())
                build.assert_not_called()
        corpus = self.create()
        data = example(corpus, 1, 'native-simulation')
        out = self.root / 'run.json'
        with patch.object(derby_cli, 'build', return_value=self.wav), \
                patch.object(derby_cli, 'native', return_value=(0, raw(data))) as native, \
                patch.object(derby_cli, 'summarize', return_value=0), \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(derby_cli.main(['race', '--simulate', '--suite', 'personal', '-o', str(out)]), 0)
            _, mode, payload = native.call_args.args
            self.assertEqual(mode, '--simulate-race')
            self.assertEqual(payload['protocol'], 'human-v1')
            self.assertFalse(payload['allowHumanAudio'])
            self.assertEqual(payload['directory'], str(self.dest.resolve()))
        self.assertEqual(json.loads(out.read_bytes())['personal_suite'], 'personal')
        self.assertTrue(validate.check(out.read_bytes()))
        data['personal_suite'] = '../personal'
        with self.assertRaises(ValueError):
            validate.check(raw(data))

    def test_split_and_reference_guards(self):
        self.create()
        holdout = self.create('personal-holdout', ['correction-09'])
        with self.assertRaisesRegex(ValueError, 'split'):
            suite.for_run('personal', holdout.directory)
        manifest = self.dest / 'manifest.json'
        rows = json.loads(manifest.read_bytes())
        for change in [dict(scenario_id='correction-09', split='holdout'), dict(scenario_sha256='bad'),
                       dict(speaker='another'), dict(category='other'), dict(source='local'),
                       dict(scenario_id='correction-01', category='correction')]:
            invalid = raw([rows[0], dict(rows[1], **change)])
            manifest.write_bytes(invalid)
            (self.dest / 'manifest.sha256').write_text(hashlib.sha256(invalid).hexdigest())
            with self.assertRaisesRegex(ValueError, 'personal'):
                suite.load('human-v1', self.dest)

    def test_meaning_across_rounds_and_private_html(self):
        corpus = self.create()
        data = example(corpus, 2)
        after = data['reports'][1]['trials']
        after[0]['text'] = 'Move the design review to Thursday at 3.'
        after[1]['text'] = 'Delete the staging database. Just clear the cache.'
        after[2]['text'] = 'A private paraphrase.'
        with patch.object(suite, 'ROOT', derby_cli.ROOT):
            scores = study.diagnose(raw(data), self.dest)
        self.assertEqual(scores['speech'], {'track': 'personal', 'split': 'dev'})
        self.assertEqual(scores['paired'][0]['units'], 1)
        self.assertIsNone(scores['paired'][0]['metrics']['exact_pp']['ci95'])
        self.assertEqual(scores['reports'][1]['summary']['critical_details'],
                         dict(match=1, mismatch=2, review=1))
        pairs = comparison.within(raw(data), self.dest, scores=scores)
        self.assertEqual(pairs[0]['totals']['regressions'], 2)
        html = race_html.render(scores, pairs)
        self.assertIn('Details lost', html)
        self.assertIn('Personal dictation', html)
        for value in ['correction-01', 'Thursday', 'staging database', 'paraphrase', 'speaker-001']:
            self.assertNotIn(value, html)
        self.assertNotIn('paraphrase', json.dumps(scores))

    def test_verified_noise_is_explicit_and_uses_same_app(self):
        corpus = self.create()
        noisy = self.root / 'noisy'
        conditions.generate(self.dest, noisy, 14, seed=3)
        variant = suite.for_run('personal', noisy)
        before = example(corpus, 1)
        after = example(variant, 1)
        after['reports'][0]['trials'][1]['text'] = 'Delete the staging database. Just clear the cache.'
        args = [raw(before), raw(after), 'Base', 'Base', self.dest]
        with self.assertRaises(ValueError):
            comparison.between(*args)
        pair = comparison.between(*args, noise_dir=noisy)
        self.assertEqual(pair['totals']['regressions'], 1)
        self.assertEqual(pair['noise_test']['candidate_manifest'], variant.manifest)
        self.assertIn('14 dB SNR', comparison.render(pair))
        with self.assertRaisesRegex(ValueError, 'same app'):
            comparison.between(raw(before), raw(after), 'Base', 'New', self.dest, noise_dir=noisy)

    def test_long_form_by_decoded_duration_retains_failures(self):
        with wave.open(str(self.wav), 'wb') as f:
            f.setparams((1, 2, 8000, 0, 'NONE', 'not compressed'))
            f.writeframes(b'\x01\x00' * (30 * 8000))
        corpus = self.create(ids=['spontaneous-01'])
        data = example(corpus, 2)
        data['reports'][0]['trials'][1]['status'] = 'timeout'
        with patch.object(suite, 'ROOT', derby_cli.ROOT):
            scores = study.diagnose(raw(data), self.dest)
        summary = scores['reports'][0]['summary']['by_duration']['long']
        self.assertEqual((summary['planned'], summary['successes'], summary['exact']), (2, 1, 1))
        self.assertEqual(summary['audio_seconds'], 60)
        self.assertEqual(summary['wer_on_success'], 0)
        self.assertIn('30–120 s', race_html.render(scores, []))


class ExpandedReadSpeech(unittest.TestCase):
    def test_two_cases_per_speaker_disjoint_splits(self):
        stream = io.BytesIO()
        with tarfile.open(fileobj=stream, mode='w:gz') as archive:
            for i in range(40):
                prefix = f'LibriSpeech/test-clean/{i}/1/{i}-1'
                payload = (f'{i}-1-001 I THINK I AM READY\n'
                           f'{i}-1-002 I SAID THAT I WOULD SEND IT TO THEM IN THE MORNING BEFORE I LEFT\n').encode()
                item = tarfile.TarInfo(prefix + '.trans.txt')
                item.size = len(payload)
                archive.addfile(item, io.BytesIO(payload))
        sets = []
        for split, n in [('dev', 30), ('holdout', 10)]:
            stream.seek(0)
            selected = human._libri_cases(stream, split)
            speakers = {speaker for _, speaker, _ in selected.values()}
            self.assertEqual(len(selected), 2*n)
            self.assertEqual(len(speakers), n)
            sets.append(speakers)
        self.assertTrue(sets[0].isdisjoint(sets[1]))


class EditDistance(unittest.TestCase):
    def test_codepoint_distance_against_reference(self):
        def reference(a, b):
            previous = list(range(len(b) + 1))
            for i, x in enumerate(a, 1):
                current = [i]
                for j, y in enumerate(b, 1):
                    current.append(min(previous[j] + 1, current[-1] + 1, previous[j-1] + (x != y)))
                previous = current
            return previous[-1]
        rng = random.Random(42)
        for _ in range(120):
            a, b = [''.join(rng.choices('a bCá\u0301文😀\n', k=rng.randrange(105))) for _ in range(2)]
            self.assertEqual(bench.edits(a, b), reference(a, b))
        self.assertEqual(bench.edits('a'*10000, 'a'*5000 + '🦆' + 'a'*4999), 1)
