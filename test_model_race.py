"""Exercise race orchestration without paying, playing audio or accessing Keychain."""
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import comparison
import derby_cli
import human
import livekit_stt
import local_stt
import providers
import review
import study
import suite
import validate
from test_study import raw


class ModelRace(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.out = self.root / 'run.json'
        self.config = self.root / 'models.json'
        self.config.write_text(json.dumps({name: [sys.executable, '-c', f"print('private {name}')", '{audio}']
                                           for name in ('A', 'B')}))
        self.cloud = ['--provider', 'livekit', '--models', ','.join(livekit_stt.MODELS)]
        self.local = ['--provider', 'local', '--config', str(self.config), '--models', 'A,B']
        self.authorize = ['--max-audio-seconds', '30', '--confirm-spend']
        self.key = self.mock(providers, '_credentials', return_value=['fake', 'sensitive'])
        self.sdk = self.mock(livekit_stt, 'preflight')
        self.transcribe = self.mock(livekit_stt, 'transcribe', return_value=dict(
            text='private hypothesis', elapsed_ms=4800, first_text_ms=510, finalize_ms=400))

    def mock(self, module, name, **kwargs):
        claim = patch.object(module, name, **kwargs)
        self.addCleanup(claim.stop)
        return claim.start()

    def run_models(self, *args, expected=0):
        with redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()) as error:
            status = derby_cli.main(['race-models', *args, '-o', str(self.out)])
        text = output.getvalue() + error.getvalue()
        self.assertEqual(status, expected, text)
        self.assertNotIn('sensitive', text)
        self.assertNotIn('private hypothesis', text)
        return text

    def test_preview_and_hard_limit_across_models_and_repeats(self):
        text = self.run_models(*self.cloud, '--usd-per-minute', livekit_stt.MODELS[0] + '=0.30')
        self.assertIn('30', text)
        self.assertIn('USD 0.073407', text)
        self.assertIn('rate unknown', text)
        self.run_models(*self.cloud, *self.authorize, '--dry-run')
        self.run_models(*self.cloud, *self.authorize, '--repeats', '2', expected=2)
        self.run_models(*self.cloud, '--confirm-spend', expected=2)
        self.run_models(*self.cloud, '--max-audio-seconds', '30', expected=2)
        self.run_models(*self.cloud, *self.authorize, '--timeout', '1', expected=2)
        self.run_models(*self.cloud, *self.authorize, '--config', str(self.config), expected=2)
        self.assertFalse(self.out.exists())
        self.sdk.assert_not_called()
        self.key.assert_not_called()
        self.transcribe.assert_not_called()

    def test_stream_rotation_report_and_blind_review(self):
        output = self.run_models(*self.cloud, '--confirm-spend', '--max-audio-seconds', '59',
                                 '--repeats', '2', '--usd-per-minute', livekit_stt.MODELS[1] + '=0.01')
        self.assertIn('Model leaderboard', output)
        self.key.assert_called_once_with('livekit')
        self.assertEqual(self.transcribe.call_count, 24)
        a, b = livekit_stt.MODELS
        calls = self.transcribe.call_args_list
        self.assertEqual([c.args[0] for c in calls], [a, b, b, a] * 3 + [b, a, a, b] * 3)
        for i, row in enumerate(suite.load('v1').rows * 2):
            left, right = calls[2*i:2*i+2]
            self.assertIs(left.args[1], right.args[1])
            self.assertEqual(hashlib.sha256(left.args[1]).hexdigest(), row['sha256'])
            self.assertEqual(left.kwargs.keys(), {'timeout', 'credentials'})
        data = self.out.read_bytes()
        self.assertNotIn(b'sensitive', data)
        self.assertEqual(self.out.stat().st_mode & 0o777, 0o600)
        self.assertTrue(validate.check(data))
        with self.assertRaises(ValueError):
            validate.check(data, review=True)
        judged = review.review(json.loads(data), lambda goal, text: 'edit', 12, sendable=True)
        scores = study.diagnose(raw(judged))
        self.assertEqual(scores['reports'][1]['summary']['judgments']['edit'], 12)
        self.assertNotIn('private hypothesis', json.dumps(scores))
        self.run_models(*self.cloud, *self.authorize, expected=2)
        self.assertEqual(data, self.out.read_bytes())
        self.assertEqual(self.transcribe.call_count, 24)

    def test_protect_imported_audio_and_fail_closed_before_auth(self):
        corpus = self.root / 'input'
        corpus.mkdir()
        rate, pcm = human._pcm((suite.ROOT / 'clips/plain.wav').read_bytes())
        human._stage(corpus, [('Secret reference', 'speaker', 'general', rate, pcm, {})])
        flags = ['--suite', 'human-v1', '--human-dir', str(corpus)]
        self.assertIn('--allow-human-audio', self.run_models(*self.cloud, *self.authorize, *flags, expected=2))
        self.key.assert_not_called()
        self.sdk.side_effect = ValueError('SDK unavailable')
        self.run_models(*self.cloud, *self.authorize, *flags, '--allow-human-audio', expected=2)
        self.assertFalse(self.out.exists())
        self.key.assert_not_called()
        self.transcribe.assert_not_called()
        with patch.object(local_stt, 'transcribe') as local:
            self.run_models(*self.local, *flags, expected=2)
            self.run_models(*self.local, *flags, '--dry-run')
            local.assert_not_called()

    def test_real_file_adapter_and_no_execution_during_report(self):
        self.run_models(*self.local)
        data = self.out.read_bytes()
        self.assertNotIn(str(self.root).encode(), data)
        self.assertNotIn(sys.executable.encode(), data)
        self.config.unlink()
        page = self.root / 'report.html'
        with patch.object(local_stt, 'transcribe') as local, redirect_stderr(io.StringIO()):
            self.assertTrue(validate.check(data))
            self.assertEqual(derby_cli.main(['report', str(self.out), '--html', str(page)]), 0)
            pair = comparison.between(data, data, 'A', 'B')
            self.assertEqual(pair['baseline']['model']['provider'], 'local')
            self.assertNotIn('private A', page.read_text())
            self.assertIn('Model leaderboard', page.read_text())
            local.assert_not_called()
        self.key.assert_not_called()
        self.sdk.assert_not_called()

    def test_failure_timeout_cancellation_preserve_evidence(self):
        self.transcribe.side_effect = [TimeoutError('sensitive'), ValueError('sensitive'),
                                      self.transcribe.return_value, KeyboardInterrupt()]
        self.run_models(*self.cloud, *self.authorize, expected=130)
        data = self.out.read_bytes()
        self.assertFalse(validate.check(data))
        self.assertNotIn(b'sensitive', data)
        scores = study.diagnose(data)
        a, b = scores['reports']
        self.assertEqual(a['summary']['timeouts'], 1)
        self.assertEqual(b['summary']['errors'], 1)
        self.assertEqual(b['summary']['unattempted'], 4)
        self.assertNotIn('paired', scores)
        self.assertEqual(self.transcribe.call_count, 4)

    def test_incomplete_run_and_defensive_measurements(self):
        self.transcribe.side_effect = [dict(text='private', elapsed_ms=-1)] * 12
        self.run_models(*self.cloud, *self.authorize, expected=1)
        self.assertFalse(validate.check(self.out.read_bytes()))
        self.assertNotIn(b'private', self.out.read_bytes())
        self.assertEqual(self.transcribe.call_count, 12)

    def test_invalid_plans(self):
        for names in ('A,A', '', 'x', 'A/B', 'a b', 'a,' + ','.join(map(str, range(8)))):
            self.run_models(*self.local[:-1], names, expected=2)
        for value in ('other=1', 'A=nan', 'B=-1', 'B=inf', 'B=x', 'A'):
            self.run_models(*self.local, '--usd-per-minute', value, expected=2)
        self.run_models(*self.local, '--timeout', 'nan', expected=2)
        self.run_models(*self.local, '--confirm-spend', expected=2)
        self.run_models(*self.cloud[:-1], 'unsupported', expected=2)
        self.assertFalse(self.out.exists())
        self.key.assert_not_called()

    def test_untrusted_reports_reject_mixed_clocks_and_invalid_costs(self):
        self.run_models(*self.cloud, *self.authorize)
        data = json.loads(self.out.read_bytes())
        for key, change in (
            ('report', dict(mode='offline-text')), ('report', dict(warmup='misleading')),
            ('meta', dict(provider='local')), ('meta', dict(timeout_seconds=False)), ('meta', dict(timeout_seconds=1)),
            ('app', dict(processing='local')), ('app', dict(usd_per_minute=True)),
            ('app', dict(usd_per_minute=-1)), ('app', dict(command=['unsafe'])),
            ('trial', dict(first_text_ms=True)), ('trial', dict(elapsed_ms=100)),
            ('trial', dict(finalize_ms=-1)), ('trial', dict(first_text_ms=4801)),
            ('trial', dict(wait_ms=100)), ('trial', dict(status='error')),
            ('trial', dict(text='x' * 16385)),
        ):
            altered = deepcopy(data)
            entry = altered['reports'][1]
            obj = dict(report=altered, meta=altered['model_race'], app=entry['app'], trial=entry['trials'][-1])
            obj[key].update(change)
            with self.subTest(key=key, fields=list(change)), self.assertRaises(ValueError):
                validate.check(raw(altered))
        self.assertEqual(self.transcribe.call_count, 12)

    def test_changed_audio_is_never_sent(self):
        corpus = suite.with_durations(suite.load('v1'))
        with patch.object(suite, 'for_run', return_value=corpus), patch.object(
                human, '_read', return_value=b'unexpected bytes'):
            self.run_models(*self.cloud, *self.authorize, expected=2)
        self.assertFalse(self.out.exists())
        self.transcribe.assert_not_called()
