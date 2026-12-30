"""Noise tests use generated PCM only. Never play audio or request microphone access."""
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
import math
from pathlib import Path
import struct
import tempfile
import unittest
import wave

import conditions
import human
import scenarios
import suite


class Noise(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / 'clean'
        self.output = self.root / 'noisy'
        self.source.mkdir()
        self.signal = [32767, -32768, 1200, -3000, 0, 0, 0, 0] * 200
        samples = struct.pack('<1600h', *self.signal)
        rows = [('Private reference', speaker, 'chat', 16000, samples,
                 dict(source='local', split='dev', license='private-license'))
                for speaker in ['a', 'b', 'a']]
        human._stage(self.source, rows)
        self.clean = suite.load('human-v1', self.source)

    def invoke(self, *extra, fail=False):
        log = io.StringIO()
        with redirect_stdout(log), redirect_stderr(log):
            args = [str(self.source), '--output', str(self.output), '--snr-db', '12', *extra]
            if fail:
                with self.assertRaises(SystemExit) as error:
                    conditions.main(args)
                self.assertEqual(error.exception.code, 2)
            else:
                self.assertEqual(conditions.main(args), 0)
        for secret in ['Private reference', 'private-license']:
            self.assertNotIn(secret, log.getvalue())
        return log.getvalue()

    def test_reproducible_private_variant_preserves_metadata(self):
        self.invoke('--seed', '37')
        a = suite.load('human-v1', self.output)
        self.assertEqual(conditions.verify_pair(self.clean, a),
                         dict(source_manifest=self.clean.manifest, version='noise-v1',
                              kind='white', seed=37, snr_db=12))
        self.assertNotEqual(a.manifest, self.clean.manifest)
        self.assertEqual(len({r['sha256'] for r in a.rows}), 3)
        for original, mixed in zip(self.clean.rows, a.rows):
            for k, value in original.items():
                if k != 'sha256':
                    self.assertEqual(mixed[k], value)
        self.assertEqual(self.output.stat().st_mode & 0o077, 0)
        self.output = self.root / 'identical'
        self.invoke('--seed', '37')
        for file in self.output.iterdir():
            self.assertEqual(file.stat().st_mode & 0o077, 0)
            self.assertEqual(file.read_bytes(), (a.directory / file.name).read_bytes())
        self.output = self.root / 'different'
        self.invoke('--seed', '38')
        b = suite.load('human-v1', self.output)
        self.assertNotEqual(a.rows[0]['sha256'], b.rows[0]['sha256'])
        self.assertEqual(suite.load('human-v1', self.source), self.clean)

    def test_personal_holdout_keeps_scenario_and_split(self):
        self.source = self.root / 'clean-holdout'
        self.source.mkdir()
        case = next(r for r in scenarios.load() if r['split'] == 'holdout' and r.get('critical'))
        metadata = dict(source='personal', scenario_id=case['id'],
                        scenario_sha256=scenarios.SHA256, split='holdout')
        human._stage(self.source, [(case['target'], 'a', case['category'], 16000,
                                    struct.pack('<1600h', *self.signal), metadata)])
        self.invoke()
        clean = suite.for_run('personal-holdout', self.source)
        noisy = suite.for_run('personal-holdout', self.output)
        self.assertEqual(clean.scenarios, noisy.scenarios)
        self.assertEqual(clean.durations, noisy.durations)
        self.assertEqual(conditions.verify_pair(clean, noisy), noisy.context['condition'])
        with self.assertRaises(ValueError):
            suite.for_run('personal', self.output)

    def test_measured_snr_peak_duration_and_spectrum(self):
        expected = {
            'white': 'ed473af72af07dc7e33de85ddaab91465265b39b13cb5313ed148c04492af967',
            'rumble': 'b34935555b48de12e4dbfc89294cd833fddcb49736a9e2574f505df8e2872b60',
        }
        differences = {}
        for kind in conditions.KINDS:
            self.output = self.root / kind
            self.invoke('--kind', kind)
            row = suite.load('human-v1', self.output).rows[0]
            with wave.open(str(self.output / row['audio']), 'rb') as f:
                self.assertEqual((f.getnchannels(), f.getsampwidth(), f.getframerate(), f.getnframes()),
                                 (1, 2, 16000, 1600))
                frames = f.readframes(1600)
                self.assertEqual(hashlib.sha256(frames).hexdigest(), expected[kind])
                y = struct.unpack('<1600h', frames)
            self.assertEqual(max(map(abs, y)), 30000)
            gain = row['mix_gain']
            self.assertTrue(0 < gain < 1)
            noise = [mixed - gain*x for mixed, x in zip(y, self.signal)]
            energy = sum((x*gain)**2 for x in self.signal)
            ratio = energy / sum(x*x for x in noise)
            self.assertAlmostEqual(10*math.log10(ratio), 12, places=2)
            differences[kind] = sum((x-y)**2 for x, y in zip(noise, noise[1:])) / energy
        self.assertLess(differences['rumble'], differences['white'] / 5)

    def test_guardrails_and_cleanup(self):
        for args in [('--seed', '-1'), ('--seed', str(2**32)), ('--snr-db', '-1'),
                     ('--snr-db', '41'), ('--snr-db', '3.2'), ('--kind', 'bad')]:
            self.invoke(*args, fail=True)
            self.assertFalse(self.output.exists())
        self.output.mkdir()
        self.invoke(fail=True)
        self.assertEqual(list(self.output.iterdir()), [])
        for dest in [self.source / 'child', human.ROOT / 'blocked-private-output']:
            with self.assertRaises(ValueError):
                conditions.generate(self.source, dest, 10)
            self.assertFalse(dest.exists())
        self.output = self.root / 'link'
        self.output.symlink_to(self.root / 'missing')
        self.invoke(fail=True)
        self.assertFalse((self.root / 'missing').exists())
        self.output = self.root / 'valid'
        self.invoke()
        self.source, self.output = self.output, self.root / 'stacked'
        self.assertIn('stacked', self.invoke(fail=True))
        self.assertFalse(self.output.exists())

    def replace_audio(self, folder, data):
        path = folder / 'manifest.json'
        rows = json.loads(path.read_bytes())
        (folder / rows[-1]['audio']).write_bytes(data)
        rows[-1]['sha256'] = hashlib.sha256(data).hexdigest()
        raw = json.dumps(rows).encode()
        path.write_bytes(raw)
        (folder / 'manifest.sha256').write_text(hashlib.sha256(raw).hexdigest())

    def test_bad_wav_or_silence_leaves_no_partial_output(self):
        self.replace_audio(self.source, b'bad')
        self.invoke(fail=True)
        for channels, level, snr in [(2, 500, 10), (1, 0, 10), (1, 1, 40)]:
            buf = io.BytesIO()
            with wave.open(buf, 'wb') as f:
                f.setparams((channels, 2, 16000, 0, 'NONE', 'not compressed'))
                f.writeframes(struct.pack('<h', level) * channels * 1600)
            self.replace_audio(self.source, buf.getvalue())
            self.invoke('--snr-db', str(snr), fail=True)
            self.assertEqual(set(self.root.iterdir()), {self.source})

    def test_reject_tampered_audio_even_after_rehashing(self):
        self.invoke()
        original = (self.source / self.clean.rows[-1]['audio']).read_bytes()
        self.replace_audio(self.output, original)
        changed = suite.load('human-v1', self.output)
        with self.assertRaises(ValueError):
            conditions.verify_pair(self.clean, changed)
        (self.source / self.clean.rows[0]['audio']).write_bytes(b'corrupt')
        self.output = self.root / 'changed'
        self.invoke(fail=True)
        self.assertFalse(self.output.exists())

    def test_reject_mixed_conditions_wrong_source_and_relabeling(self):
        self.invoke()
        noisy = suite.load('human-v1', self.output)
        self.assertIsNone(conditions.validate(self.clean.rows))
        spec = noisy.rows[0]['condition']
        for change in [dict(seed=True), dict(snr_db=12.0), dict(version='later'),
                       dict(source_manifest='not a digest'), dict(unknown=1), dict(kind='other')]:
            with self.assertRaises(ValueError):
                conditions.validate([dict(condition=dict(spec, **change))])
        for row in [self.clean.rows[0], dict(condition=dict(spec, seed=1))]:
            with self.assertRaises(ValueError):
                conditions.validate([noisy.rows[0], row])
        with self.assertRaises(ValueError):
            conditions.verify_pair(noisy, self.clean)
        noisy.rows[0]['target'] = 'Changed'
        with self.assertRaises(ValueError):
            conditions.verify_pair(self.clean, noisy)
