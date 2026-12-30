"""End-to-end dataset integration with synthetic fixtures only."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import comparison
import conditions
import derby_cli
import generate
import providers
import race_html
import registry
import study
import suite
import validate
from test_publish import contribution
from test_study import example, raw


class Registry(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        root = patch.object(suite, 'ROOT', self.root)
        root.start()
        self.addCleanup(root.stop)

    def team(self):
        contribution('river-v1', 'river')
        contribution('lake-v2', 'lake', 'correction')
        with redirect_stdout(io.StringIO()):
            self.assertEqual(derby_cli.main(['compose', '--name', 'team-v1', 'river-v1', 'lake-v2']), 0)
        return suite.for_run('team-v1')

    def generated(self):
        audio = (derby_cli.ROOT / 'clips/plain.wav').read_bytes()
        with patch.object(providers, 'synthesize', return_value=audio), redirect_stdout(io.StringIO()):
            generate.main(['--output', 'private-v1', '--provider', 'local', '--voices', '2',
                           '--ids', 'developer-01,developer-02'])
        return suite.for_run('private-v1')

    def test_namespace_and_directory_protection(self):
        for name in ('', 'developer-v1', 'detail-v1', 'foo', 'Team-v1', '../x-v2', 'a-v01',
                     'a-v0', 'é-v1', 'a' * 62 + '-v1', None):
            with self.assertRaises(ValueError):
                registry.check_name(name)
        (self.root / 'community').symlink_to(self.root)
        with self.assertRaisesRegex(ValueError, 'symlink'):
            registry.available('new-v1')
        with self.assertRaisesRegex(ValueError, 'symlink'):
            list(registry.catalog(True))

    def test_catalog_and_collection_freeze(self):
        team = self.team()
        self.assertEqual({r['speaker'] for r in team.rows}, {'speaker-001', 'speaker-002'})
        names = [item['name'] for item in registry.catalog(True)]
        self.assertEqual(names, ['lake-v2', 'river-v1'])
        with patch('human.MAX_BYTES', 1), self.assertRaisesRegex(ValueError, '300 MiB'):
            registry.compose('smaller-v1', names)
        self.assertEqual(team.rows[0]['source_manifest'], suite.for_run('river-v1').manifest)
        with self.assertRaises(ValueError):
            registry.available('team-v1')
        submission = self.root / 'community/river-v1'
        (submission / 'unexpected.txt').write_text('not allowed')
        with self.assertRaises(ValueError):
            suite.for_run('team-v1')
        with self.assertRaises(ValueError):
            list(registry.catalog(True))
        (submission / 'unexpected.txt').unlink()
        duplicate = self.root / 'results/generated/river-v1'
        duplicate.mkdir(parents=True)
        with self.assertRaisesRegex(ValueError, 'ambiguous'):
            suite.for_run('river-v1')

    def test_independent_contributors(self):
        contribution('river-v1', 'river')
        contribution('river-v2', 'river', 'correction')
        contribution('other-v1', 'other')
        for source in ('river-v1', 'river-v2', 'other-v1', 'missing-v1'):
            with self.assertRaises(ValueError):
                registry.compose('team-v1', ['river-v1', source])
        self.assertFalse((self.root / 'results/collections/team-v1').exists())

    def test_named_round_trip_and_privacy(self):
        corpus = self.team()
        path = self.root / 'raw.json'
        data = example(corpus, 2, 'native-key-event')
        trials = data['reports'][1]['trials']
        trials[1]['text'] = 'private response'
        data['named_suite'] = 'team-v1'
        scores = study.diagnose(raw(data))
        self.assertEqual(scores['paired'][0]['units'], 2)
        one, two = scores['reports'][1]['summary']['by_speaker']
        self.assertEqual((one['exact'], two['exact'], two['wait_ms_p50']), (2, 1, 151))
        html = race_html.render(scores, comparison.within(raw(data), scores=scores))
        for word in ('river', 'lake', 'private response', 'team-v1', 'correction-01'):
            self.assertNotIn(word, html)
        for word in ('Community recordings', 'By speaker', 'Speaker 2', '151.0 ms'):
            self.assertIn(word, html)
        for change in (dict(named_suite='../s'), dict(personal_suite='personal'), dict(manifest='0'*64)):
            with self.assertRaises(ValueError):
                validate.check(raw(dict(data, **change)))
        args = ['race', '--suite', 'team-v1', '-o', str(path)]
        scripted = example(corpus, 1, 'native-simulation')
        with patch.object(derby_cli, 'build', return_value=Path(__file__)) as build, \
                patch.object(derby_cli, 'native', return_value=(0, raw(scripted))), \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as log:
            self.assertEqual(derby_cli.main(args), 2)
            self.assertIn('--allow-human-audio', log.getvalue())
            build.assert_not_called()
            self.assertEqual(derby_cli.main(args + ['--simulate']), 0)
        self.assertEqual(json.loads(path.read_bytes())['named_suite'], 'team-v1')
        self.assertTrue(validate.check(path.read_bytes()))

    def test_generated_groups_and_noise(self):
        corpus = self.generated()
        data = dict(example(corpus), named_suite='private-v1')
        scores = study.diagnose(raw(data))
        self.assertEqual(scores['bootstrap']['unit'], 'voice')
        self.assertEqual(scores['paired'][0]['units'], 2)
        selected = scores['reports'][0]['summary']['by_voice']
        self.assertEqual([r['planned'] for r in selected], [4, 4])
        self.assertNotIn('wait_ms_p50', selected[0])
        html = race_html.render(scores, comparison.within(raw(data), scores=scores))
        self.assertIn('By voice', html)
        self.assertIn('Generated speech', html)
        self.assertNotIn('Human speech', html)
        self.assertNotIn('en-rp', html)
        with self.assertRaises(ValueError):
            suite.for_run('personal', corpus.directory)
        with self.assertRaises(ValueError):
            registry.compose('team-v1', ['private-v1', 'other-v1'])
        variant = self.root / 'results/noisy'
        conditions.generate(corpus.directory, variant, 20)
        noisy = suite.for_run('private-v1', variant)
        after = dict(example(noisy), named_suite='private-v1')
        diff = comparison.between(raw(data), raw(after), 'Base', 'Base', noise_dir=variant)
        self.assertEqual(diff['noise_test']['condition']['snr_db'], 20)
        with self.assertRaises(ValueError):
            validate.check(raw(after))

    def test_failures_are_counted_per_voice(self):
        data = dict(example(self.generated(), 1, 'native-key-event'), named_suite='private-v1')
        trials = data['reports'][0]['trials']
        del trials[2:]
        trials[1] = dict(id=trials[1]['id'], status='timeout', repeat=1)
        groups = study.diagnose(raw(data))['reports'][0]['summary']['by_voice']
        self.assertEqual(groups[0]['exact_per_attempt'], .5)
        self.assertIsNone(groups[1]['exact_per_attempt'])
        self.assertIsNone(groups[1]['wer_on_success'])
        self.assertNotIn('wait_ms_p50', groups[1])
