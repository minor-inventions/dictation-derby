"""Generation contract checks. No credentials, network, playback or paid requests."""
from contextlib import redirect_stdout, redirect_stderr
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import conditions
import generate
import providers
import scenarios
import suite


class Generation(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.wav = (suite.ROOT / 'clips/plain.wav').read_bytes()
        self.cache = self.root / 'results/tts-cache-v1'
        self.output = self.root / 'results/generated/example-v1'
        root = patch.object(suite, 'ROOT', self.root)
        synth = patch.object(providers, 'synthesize', return_value=self.wav)
        root.start()
        self.send = synth.start()
        self.addCleanup(root.stop)
        self.addCleanup(synth.stop)

    def invoke(self, *args, provider='local', ids='correction-01', name='example-v1', error=None):
        cmd = ['--output', name, '--provider', provider, *args]
        if ids is not None:
            cmd += ['--ids', ids]
        with redirect_stdout(io.StringIO()) as text, redirect_stderr(io.StringIO()) as log:
            if error is None:
                self.assertEqual(generate.main(cmd), 0)
            else:
                with self.assertRaises(SystemExit) as exit_code:
                    generate.main(cmd)
                self.assertEqual(exit_code.exception.code, 2)
                self.assertIn(error, log.getvalue())
        return text.getvalue()

    def test_voice_scenario_matrix_and_noise(self):
        self.invoke('--voices', '2', ids='correction-01,developer-01')
        self.assertEqual(self.send.call_count, 4)
        prompt = self.send.call_args_list[0].args[3]
        self.assertEqual(prompt, 'Move the design review to Thursday, actually Friday, at three.')
        corpus = generate.validate(self.output)
        self.assertEqual(corpus.context['track'], 'generated')
        self.assertEqual(corpus.rows[0]['target'], 'Move the design review to Friday at 3.')
        self.assertEqual([r['speaker'] for r in corpus.rows],
                         ['speaker-001', 'speaker-001', 'speaker-002', 'speaker-002'])
        self.assertEqual(len({r['request_sha256'] for r in corpus.rows}), 4)
        self.assertEqual(len(corpus.scenarios), 4)
        self.assertTrue(all(r['scenario_sha256'] == scenarios.SHA256 for r in corpus.rows))
        self.assertTrue(all(p.stat().st_mode & 0o077 == 0 for p in self.output.iterdir()))
        noisy = self.root / 'results/variant'
        conditions.generate(self.output, noisy, 15)
        conditions.verify_pair(corpus, suite.load('human-v1', noisy))
        with self.assertRaises(ValueError):
            generate.validate(noisy)

    def test_select_only_scripted_development_scenarios(self):
        self.assertIn('52 clips', self.invoke('--dry-run', ids=None))
        self.assertIn('16 clips', self.invoke('--dry-run', '--scenarios', 'developer',
                                              '--voices', '2', ids=None))
        self.invoke(ids='developer-09', error='scenario IDs')
        self.invoke(ids='ai-prompt-01', error='scripted')
        self.invoke('--voices', '5', ids=None, error='256')
        self.invoke('--speed', 'nan', error='speed')
        self.invoke('--voice', 'en-us', '--voice', 'en-us', error='distinct')
        self.send.assert_not_called()
        self.assertFalse((self.root / 'results').exists())

    def test_cloud_preview_and_character_cap(self):
        count = len(generate._spoken(scenarios.select(ids='correction-01')[0]))
        for provider in ('openai', 'livekit', 'elevenlabs'):
            text = self.invoke('--price-per-1k', '1.25', provider=provider)
            self.assertIn('Preview only', text)
            self.assertIn('Estimated USD', text)
            self.assertIn(f'{count} input characters', text)
        self.invoke('--confirm-spend', provider='openai', error='--max-chars')
        self.invoke('--max-chars', '900', provider='openai', error='--confirm-spend')
        self.invoke('--confirm-spend', '--max-chars', str(count - 1), provider='openai',
                    error='exceed')
        self.invoke('--confirm-spend', '--max-chars', str(count), '--dry-run', provider='livekit')
        self.send.assert_not_called()
        self.assertFalse((self.root / 'results').exists())
        self.invoke('--confirm-spend', '--max-chars', str(count), provider='livekit')
        self.assertEqual(self.send.call_count, 1)
        self.assertEqual(self.send.call_args.args[0], 'livekit')

    def test_no_secret_flag_or_charge_if_a_cache_hit_disappears(self):
        with redirect_stderr(io.StringIO()) as log, self.assertRaises(SystemExit):
            generate.main(['--provider', 'openai', '--output', 'test-v1', '--api-key', 'sensitive'])
        self.assertNotIn('sensitive', log.getvalue())
        with patch.object(generate, '_cached', side_effect=[(24000, b'x' * 10), None]):
            self.invoke(provider='openai', error='Cache changed')
        self.send.assert_not_called()

    def test_resuming_pays_only_for_missing_audio(self):
        self.send.side_effect = [self.wav, providers.ProviderError('unavailable'), self.wav]
        ids = 'developer-01,developer-02'
        self.invoke('--confirm-spend', '--max-chars', '200', provider='elevenlabs', ids=ids,
                    error='unavailable')
        self.assertFalse(self.output.exists())
        self.assertEqual(len(list(self.cache.glob('*/*.wav'))), 1)
        remaining = len(generate._spoken(scenarios.select(ids='developer-02')[0]))
        preview = self.invoke(provider='elevenlabs', ids=ids)
        self.assertIn(f'1 cached · 1 new requests · {remaining} input characters', preview)
        self.invoke('--confirm-spend', '--max-chars', str(remaining), provider='elevenlabs', ids=ids)
        original = generate.validate(self.output)
        self.invoke(provider='elevenlabs', ids=ids, name='copy-v1')
        copy = generate.validate(self.output.with_name('copy-v1'))
        self.assertEqual(original.manifest, copy.manifest)
        self.assertEqual(self.send.call_count, 3)
        next(self.cache.glob('*/*.wav')).write_bytes(b'changed')
        self.invoke('--confirm-spend', '--max-chars', '200', provider='elevenlabs', ids=ids,
                    name='retry-v1', error='cache')
        self.assertEqual(self.send.call_count, 3)

    def test_cache_settings_and_exclusive_output(self):
        self.invoke('--voice', 'en-us')
        self.invoke('--voice', 'en-us', name='copy-v1')
        self.assertEqual(self.send.call_count, 1)
        self.invoke('--voice', 'en-us', '--speed', '0.9', name='slower-v1')
        self.invoke('--voice', 'en-rp', name='another-v1')
        self.assertEqual(self.send.call_count, 3)
        self.invoke(error='error:')
        self.invoke(name='developer-v1', error='error:')
        self.invoke(name='../unsafe-v1', error='error:')
        self.assertEqual(self.send.call_count, 3)

    def test_untrusted_output_and_cache(self):
        results = self.root / 'results'
        results.mkdir()
        for folder in (results / 'generated', self.cache):
            folder.symlink_to(self.root)
            self.invoke(error='error:')
            folder.unlink()
        self.cache.mkdir()
        with generate._exclusive(self.cache):
            self.invoke(error='in progress')
        self.send.assert_not_called()
        self.send.return_value = b'not a WAV'
        self.invoke(error='response')
        self.assertFalse(self.output.exists())
        self.assertFalse(list(self.cache.glob('*/*.wav')))

    def test_metadata_checked_independently_of_manifest_lock(self):
        self.invoke('--voices', '2', ids='developer-01,developer-02')
        rows = generate.validate(self.output).rows
        for change in [dict(voice='other'), dict(target='mismatch'), dict(speed=1),
                       dict(input_sha256='x'), dict(model='different'), dict(provider='unknown'),
                       dict(split='holdout'), dict(source='personal'), dict(speaker='speaker-002')]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                generate.validate_rows([dict(rows[0], **change), *rows[1:]])
        with self.assertRaises(ValueError):
            generate.validate_rows(rows[:-1])
