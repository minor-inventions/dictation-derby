"""Exercise replay, checkpointing and cloud permissions without real credentials or network."""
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

import cleanup_adapters
import cleanup_prompts
import comparison
import derby_cli
import livekit_stt
import local_stt
import providers
import review
import study
import suite
import validate


class PipelineRace(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.out = self.folder / 'run.json'
        self.checkpoint = self.folder / 'run.stt.json'
        self.source = self.folder / 'models.json'
        corpus = suite.load('v1')
        self.data = dict(protocol='v1', mode='model-race', platform='test', manifest=corpus.manifest,
                         repeats=1, model_race=dict(provider='local', timeout_seconds=30),
                         reports=[dict(app=dict(name=name, processing='local', usd_per_minute=0),
                                       trials=[dict(id=row['id'], repeat=1, status='ok', elapsed_ms=100,
                                                    text=f'private draft {name} {i}')
                                               for i, row in enumerate(corpus.rows)]) for name in ('A', 'B')])
        self.source.write_text(json.dumps(self.data))
        self.replay = ['race-cleanup', '--input', str(self.source)]
        self.full = ['race-pipelines', '--stt-provider', 'livekit', '--stt-models', livekit_stt.MODELS[0]]
        self.audio = ['--confirm-spend', '--max-audio-seconds', '15']
        self.cloud = ['--provider', 'livekit']
        self.builtin = ['--provider', 'builtin']
        self.allow = ['--confirm-spend', '--allow-transcripts', '--max-chars', '30000']
        self.key = self.fake(providers, '_credentials', return_value=['fake', 'sensitive'])
        self.sdk = self.fake(cleanup_adapters, 'preflight')
        self.clean = self.fake(cleanup_adapters, 'livekit', return_value=dict(
            text='private edit', cleanup_ms=50, input_tokens=11, output_tokens=5))
        self.fake(livekit_stt, 'preflight')
        self.transcribe = self.fake(livekit_stt, 'transcribe', return_value=dict(
            text='private draft', elapsed_ms=1000, first_text_ms=240, finalize_ms=100))

    def fake(self, obj, name, **kwargs):
        p = patch.object(obj, name, **kwargs)
        self.addCleanup(p.stop)
        return p.start()

    def race(self, *argv, expected=0):
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
            code = derby_cli.main([*argv, '-o', str(self.out)])
        output = out.getvalue() + err.getvalue()
        self.assertEqual(code, expected, output)
        for secret in ('sensitive', 'private draft', 'private edit', 'private instruction'):
            self.assertNotIn(secret, output)
        return output

    def test_offline_preview_and_spending_controls(self):
        args = [*self.replay, *self.cloud, '--models', ','.join(cleanup_adapters.LIVEKIT_MODELS),
                '--prompts', 'balanced,aggressive']
        self.assertIn('48 calls', self.race(*args))
        self.race(*args, *self.allow, '--dry-run')
        for flags in (['--confirm-spend'], ['--max-chars', '1'], ['--allow-transcripts'],
                      [*self.allow[:-1], '5000'], ['--token-rate', cleanup_adapters.LIVEKIT_MODELS[0] + '=nan,1']):
            self.race(*args, *flags, expected=2)
        self.race(*self.full, *self.cloud, *self.audio, expected=2)
        self.race(*self.full, *self.cloud, *self.allow, expected=2)
        self.race(*self.full, *self.builtin, '--confirm-spend', '--max-audio-seconds', '1', expected=2)
        self.race(*self.full, *self.cloud, '--dry-run')
        self.race(*self.full, *self.builtin, '--max-audio-seconds', '15', expected=2)
        self.key.assert_not_called()
        self.sdk.assert_not_called()
        self.transcribe.assert_not_called()
        self.clean.assert_not_called()
        self.assertFalse(self.out.exists())

    def test_replay_multiple_models_rotation_and_no_reference_leak(self):
        models = cleanup_adapters.LIVEKIT_MODELS
        path = self.folder / 'instructions'
        path.write_text('private instruction')
        source = self.source.read_bytes()
        text = self.race(*self.replay, *self.cloud, *self.allow, '--sources', 'B',
                         '--models', ','.join(models), '--prompts', 'balanced',
                         '--prompt-file', f'custom={path}', '--token-rate', models[0] + '=1,2')
        self.assertIn('24 calls', text)
        self.transcribe.assert_not_called()
        calls = self.clean.call_args_list
        self.assertEqual(len(calls), 24)
        variants = [(name, prompt) for name in models for prompt in
                    (cleanup_prompts.PRESETS['balanced'], 'private instruction')]
        for index, call in enumerate(calls):
            i, j = divmod(index, 4)
            self.assertEqual(call.args, (*variants[(i + j) % 4], f'private draft B {i}'))
            self.assertEqual(call.kwargs.keys(), {'timeout', 'credentials'})
        self.assertEqual(source, self.source.read_bytes())
        raw = self.out.read_bytes()
        for secret in (b'sensitive', b'private draft A', b'private instruction', str(path).encode()):
            self.assertNotIn(secret, raw)
        self.assertEqual(json.loads(raw)['pipeline_race']['source_sha256'], hashlib.sha256(source).hexdigest())
        self.assertTrue(validate.check(raw))
        scored = study.diagnose(raw)
        self.assertNotIn('private', json.dumps(scored))
        item = scored['reports'][2]['summary']['pipeline']
        self.assertEqual(item['prompt_sha256'], cleanup_prompts.digest('private instruction'))
        self.assertAlmostEqual(item['estimated_cost_usd'], 126 / 1e6)
        self.assertEqual(item['total_ms_p50'], 150)

    def test_full_checkpoint_replay_and_blind_judgments(self):
        self.race(*self.full, *self.audio, *self.builtin, '--repeats', '1',
                  '--prompts', 'conservative,balanced,aggressive')
        self.assertEqual(self.transcribe.call_count, 6)
        for path in (self.out, self.checkpoint):
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertTrue(validate.check(path.read_bytes()))
        raw = self.out.read_bytes()
        self.assertEqual(json.loads(raw)['pipeline_race']['kind'], 'full')
        with self.assertRaises(ValueError):
            validate.check(raw, review=True)
        judged = review.review(json.loads(raw), lambda *_: 'edit', 13, sendable=True)
        self.assertEqual(study.diagnose(json.dumps(judged).encode())['reports'][1]['summary']['judgments']['edit'], 6)
        for t in judged['reports'][1]['trials']:
            t['judgment'] = 'sendable'
        reviewed = json.dumps(judged).encode()
        pair = comparison.between(reviewed, reviewed, *(e['app']['name'] for e in judged['reports'][:2]))
        self.assertEqual(pair['deltas']['sendable_pp'], 100)
        self.assertEqual(pair['paired']['metrics']['sendable_pp']['delta'], 100)
        self.out.unlink()
        self.race('race-cleanup', '--input', str(self.checkpoint), *self.builtin)
        self.assertEqual(self.transcribe.call_count, 6)
        new = self.out.read_bytes()
        name = json.loads(new)['reports'][1]['app']['name']
        diff = comparison.between(raw, new, name, name)
        self.assertEqual(diff['totals']['ties'], 6)
        self.assertIn('total_ms_p50', diff['deltas'])
        self.assertIn('Total p50', comparison.render(diff))
        self.assertEqual(diff['candidate']['pipeline']['kind'], 'replay')

    def test_local_commands_only_receive_prompt_and_transcript(self):
        script = """import sys, json
request = json.load(sys.stdin)
assert sorted(request) == ['prompt', 'transcript']
assert request['transcript'].startswith('private draft')
print(request['transcript'].upper())
"""
        cfg = self.folder / 'config'
        cfg.write_text(json.dumps({'edit': [sys.executable, '-c', script]}))
        self.race(*self.replay, '--provider', 'local', '--models', 'edit', '--config', str(cfg))
        raw = self.out.read_bytes()
        self.assertNotIn(b'json.load', raw)
        pairs = comparison.within(raw)
        self.assertEqual([p['baseline']['name'] for p in pairs], ['A', 'B'])
        self.assertEqual(json.loads(raw)['reports'][3]['trials'][0]['text'], 'PRIVATE DRAFT B 0')
        self.key.assert_not_called()

    def test_failures_and_tampering(self):
        self.data['reports'][0]['trials'][0] = dict(id='plain', repeat=1, status='timeout')
        self.source.write_text(json.dumps(self.data))
        self.clean.side_effect = [TimeoutError(), ValueError('sensitive')] + [self.clean.return_value] * 3
        self.race(*self.replay, '--sources', 'A', *self.cloud, *self.allow, expected=1)
        self.assertEqual(self.clean.call_count, 5)
        raw = self.out.read_bytes()
        self.assertNotIn(b'sensitive', raw)
        data = json.loads(raw)
        self.assertEqual([t['status'] for t in data['reports'][1]['trials'][:3]], ['timeout', 'timeout', 'error'])
        self.assertFalse(validate.check(raw))
        for part, changes in [('pipeline', {'prompt_sha256': '1' * 64}), ('pipeline', {'source': 'B'}),
                              ('trial', {'input_tokens': True}), ('trial', {'cleanup_ms': -1}),
                              ('trial', {'elapsed_ms': 22}), ('failure', {'status': 'error'}),
                              ('baseline', {'text': 'different'})]:
            copy = deepcopy(data)
            base, edit = copy['reports']
            {'pipeline': edit['pipeline'], 'trial': edit['trials'][3], 'failure': edit['trials'][0],
             'baseline': base['trials'][1]}[part].update(changes)
            with self.assertRaises(ValueError, msg=changes):
                validate.check(json.dumps(copy).encode())

    def test_input_validation_and_no_overwrite_before_spend(self):
        self.checkpoint.write_text('existing')
        self.race(*self.full, *self.audio, *self.builtin, expected=2)
        self.assertEqual(self.checkpoint.read_text(), 'existing')
        self.assertFalse(self.out.exists())
        self.data['reports'][0]['trials'].pop()
        self.source.write_text(json.dumps(self.data))
        self.race(*self.replay, *self.cloud, *self.allow, expected=2)
        self.source.write_text('{}')
        self.race(*self.replay, *self.cloud, *self.allow, expected=2)
        self.out.write_text('existing')
        self.race(*self.full, *self.audio, *self.builtin, expected=2)
        self.assertEqual(self.out.read_text(), 'existing')
        self.key.assert_not_called()
        self.transcribe.assert_not_called()

    def test_keep_stt_when_cleanup_would_exceed_cap(self):
        limit = 6 * len(cleanup_prompts.PRESETS['balanced']) + 1
        self.race(*self.full, *self.audio, *self.cloud, '--allow-transcripts', '--max-chars', str(limit), expected=2)
        self.assertTrue(validate.check(self.checkpoint.read_bytes()))
        self.assertFalse(self.out.exists())
        self.clean.assert_not_called()

    def test_cancel_preserves_ordered_prefix(self):
        self.clean.side_effect = [self.clean.return_value, KeyboardInterrupt()]
        self.race(*self.full, *self.cloud, *self.allow, '--max-audio-seconds', '15', expected=130)
        self.assertTrue(validate.check(self.checkpoint.read_bytes()))
        raw = self.out.read_bytes()
        self.assertFalse(validate.check(raw))
        self.assertEqual(study.diagnose(raw)['reports'][1]['summary']['attempts'], 1)

    def test_local_stt_cloud_cleanup_and_no_paid_trials_on_preflight_failure(self):
        cfg = self.folder / 'commands'
        cfg.write_text(json.dumps({'A': [sys.executable, 'local', '{audio}']}))
        local = self.fake(local_stt, 'transcribe', return_value=dict(text='private draft', elapsed_ms=9))
        args = ['race-pipelines', '--stt-provider', 'local', '--stt-models', 'A',
                '--stt-config', str(cfg), *self.cloud, *self.allow]
        self.sdk.side_effect = ValueError('SDK missing')
        self.race(*args, expected=2)
        local.assert_not_called()
        self.key.assert_not_called()
        self.sdk.side_effect = None
        self.race(*args)
        self.assertEqual(self.clean.call_count, 6)
        self.assertEqual(json.loads(self.out.read_bytes())['reports'][1]['app']['processing'], 'hybrid')
