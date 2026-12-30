"""End-to-end release checks, project policies and isolated retries without network access."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
import math
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import cleanup_adapters
import cleanup_prompts
import derby_cli
import gate_policy
import suite
import validate
from test_comparison import example, raw
from test_model_scores import race
from test_pipeline_report import observations


class Policies(unittest.TestCase):
    def test_repository_policy_matches_defaults(self):
        self.assertEqual(gate_policy.load(suite.ROOT / 'derby.yaml'), gate_policy.DEFAULTS)
        self.assertEqual(gate_policy.parse('# Test\nthresholds:\n  max_exact_drop_pp: 1.5 # note'),
                         dict(max_exact_drop_pp=1.5, min_groups=5))

    def test_reject_ignored_or_malformed_rules(self):
        for value in ('', '  min_groups: 1', '  bad: 1', '  max_new_critical_errors: 0.2',
                      '  max_exact_drop_pp: NaN', '  min_completion_percent: 101',
                      '  max_wer_increase_pp: -1', '  max_sendable_drop_pp: 1e10',
                      '  max_wer_increase_pp: 0\n  max_wer_increase_pp: 1',
                      '  max_latency_increase_percent: 3\n   min_groups: 1',
                      '  max_wer_increase_pp: 0\n  min_groups: 0', '  max_wer_increase_pp: true',
                      '  max_wer_increase_pp: 1\n---\nthresholds:', '  <<: *defaults'):
            with self.assertRaises(ValueError, msg=value):
                gate_policy.parse('thresholds:\n' + value)


class GateCLI(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.store = self.folder / 'store'
        self.base = self.folder / 'stable.json'
        self.next = self.folder / 'next.json'
        self.out = self.folder / 'retry.json'
        self.config = self.folder / 'local.json'
        self.policy = self.folder / 'policy.yaml'
        self.policy.write_text('thresholds:\n  max_new_critical_errors: 0\n  min_completion_percent: 100\n')
        self.against = ['--against', 'stable', '--policy', self.policy]

    def cli(self, *argv, expected=0):
        with redirect_stdout(StringIO()) as stdout, redirect_stderr(StringIO()) as stderr:
            code = derby_cli.main([str(a) for a in (*argv, '--store', self.store)])
        text = stdout.getvalue()
        self.assertEqual(code, expected, text + stderr.getvalue())
        for secret in ('Other.swift', 'privateoriginal', 'private edit', 'credentials-secret'):
            self.assertNotIn(secret, text + stderr.getvalue())
        return text

    def test_gate_status_history_and_immutable_output(self):
        data = example('developer-v1', 1, 'native-key-event')
        self.base.write_bytes(raw(data))
        self.cli('baseline', 'save', 'stable', self.base)
        self.assertEqual(json.loads(self.cli('baseline', 'list', '--json'))[0]['name'], 'stable')
        self.base.unlink()
        self.next.write_bytes(raw(data))
        self.assertIn('PASS', self.cli('check', self.next, *self.against))
        data['reports'][0]['trials'][0]['text'] = 'Open Sources/DerbyCore/Other.swift in the editor.'
        self.next.write_bytes(raw(data))
        html = self.folder / 'fail.html'
        result = json.loads(self.cli('check', self.next, *self.against, '--html', html, '--json', expected=1))
        self.assertEqual(result['decision'], 'fail')
        self.assertIn('regression', result['cases'][0]['flags'])
        self.assertNotIn('Other.swift', html.read_text())
        self.assertEqual(html.stat().st_mode & 0o777, 0o600)
        self.cli('check', self.next, *self.against, '--html', html, expected=2)
        self.assertIn('Manual review', self.cli('rerun', self.next, *self.against))
        self.policy.write_text('thresholds:\n  min_groups: 17\n  max_new_critical_errors: 0')
        self.assertIn('INCONCLUSIVE', self.cli('check', self.next, *self.against, expected=3))
        self.cli('check', self.next, *self.against, '--no-history', expected=3)
        history = self.cli('history', 'stable', '--json', '--html', self.folder / 'history.html')
        self.assertEqual([item['decision'] for item in json.loads(history)], ['pass', 'fail', 'inconclusive'])
        self.assertNotIn('Build', history)
        self.policy.write_text('thresholds:\n  max_typos: 0')
        self.cli('check', self.next, *self.against, expected=2)

    def test_file_selection_and_no_history(self):
        data = race()
        self.base.write_bytes(raw(data))
        self.cli('check', self.base, '--against-file', self.base, expected=2)
        args = [self.base, '--against-file', self.base, '--baseline-app', 'candidate',
                '--candidate-app', 'candidate', '--policy', self.policy]
        self.assertEqual(json.loads(self.cli('check', *args, '--json'))['decision'], 'pass')
        self.assertFalse(self.store.exists())
        self.cli('check', self.base, '--against', 'missing', expected=2)
        self.base.write_bytes(b'{"reports": null}')
        self.cli('check', *args, expected=2)

    def setup_retry(self, provider='local'):
        data = race(provider, repeats=2)
        data['reports'] = data['reports'][1:]
        name = data['reports'][0]['app']['name']
        self.base.write_bytes(raw(data))
        self.cli('baseline', 'save', 'stable', self.base)
        trials = data['reports'][0]['trials']
        trials[2]['text'] = 'We need 14 boxes.'
        trials[8] = dict(id='number', repeat=2, status='timeout')
        self.next.write_bytes(raw(data))
        self.config.write_text(json.dumps({name: [sys.executable, '-c', 'print("We need 42 boxes.")', '{audio}']}))
        return ['rerun', self.next, *self.against, '--provider', provider, '-o', self.out]

    def test_local_retries_only_flagged_rounds_and_never_override_gate(self):
        args = self.setup_retry() + ['--config', self.config]
        before = self.next.read_bytes()
        self.cli(*args, '--dry-run')
        self.assertFalse(self.out.exists())
        output = self.cli(*args)
        self.assertIn('Retry round 2 · clip 3', output)
        result = json.loads(self.out.read_bytes())
        self.assertEqual(self.out.stat().st_mode & 0o777, 0o600)
        self.assertEqual(result['planned'], 2)
        self.assertEqual([(r['case']['clip'], r['observation']['repeat'], r['exact'])
                          for r in result['observations']], [(3, 1, True), (3, 2, True)])
        with self.assertRaises(ValueError):
            validate.check(self.out.read_bytes())
        self.cli(*args, expected=2)
        self.assertEqual(before, self.next.read_bytes())
        self.assertEqual(json.loads(self.cli('history', 'stable', '--json')), [])
        self.cli('check', self.next, *self.against, expected=1)

    @patch('livekit_stt.preflight')
    @patch('providers._credentials', return_value=['fake', 'credentials-secret'])
    @patch('livekit_stt.transcribe', side_effect=TimeoutError())
    def test_cloud_retry_consent_and_repeated_audio_budget(self, transcribe, credentials, sdk):
        args = self.setup_retry('livekit')
        self.cli(*args)
        self.cli(*args, '--confirm-spend', expected=2)
        # Each repeat counts toward the limit, even though both use the same WAV.
        seconds = suite.with_durations(suite.load('v1')).durations['number']
        self.cli(*args, '--confirm-spend', '--max-audio-seconds', str(math.ceil(seconds)), expected=2)
        self.cli(*args, '--confirm-spend', '--max-audio-seconds', '30', '--dry-run')
        self.cli(*args, '--provider', 'local', expected=2)
        credentials.assert_not_called()
        transcribe.assert_not_called()
        self.cli(*args, '--only', 'failures', '--confirm-spend', '--max-audio-seconds', '30', expected=1)
        self.assertEqual(transcribe.call_count, 1)
        self.assertEqual(json.loads(self.out.read_bytes())['observations'][0]['observation'],
                         dict(id='number', repeat=2, status='timeout'))

    @patch('cleanup_adapters.preflight')
    @patch('providers._credentials', return_value=['fake', 'credentials-secret'])
    @patch('cleanup_adapters.livekit', side_effect=ValueError('credentials-secret'))
    def test_retry_cloud_cleanup_counts_chars_and_never_repeats_stt(self, clean, credentials, sdk):
        data = json.loads(observations())
        base, edit = data['reports']
        data['pipeline_race']['cleanup_provider'] = 'livekit'
        model = cleanup_adapters.LIVEKIT_MODELS[0]
        prompt = cleanup_prompts.PRESETS['balanced']
        edit['pipeline'].update(model=model, prompt='balanced', prompt_sha256=cleanup_prompts.digest(prompt))
        edit['app'].update(name=f'Speech + {model} + balanced', processing='hybrid')
        self.base.write_bytes(raw(data))
        self.cli('baseline', 'save', 'stable', self.base, '--app', 'Speech')
        args = ['rerun', self.base, *self.against, '--candidate-app', edit['app']['name'],
                '--only', 'regressions', '--provider', 'livekit', '-o', self.out]
        draft = base['trials'][0]['text']
        chars = len(prompt) + len(draft)
        self.cli(*args)
        self.cli(*args, '--confirm-spend', '--max-chars', str(chars), expected=2)
        allow = ['--confirm-spend', '--allow-transcripts', '--max-chars']
        self.cli(*args, *allow, str(chars - 1), expected=2)
        credentials.assert_not_called()
        clean.assert_not_called()
        with patch('model_race._adapter') as recognize:
            self.cli(*args, *allow, str(chars), expected=1)
            recognize.assert_not_called()
        self.assertEqual(clean.call_args.args, (model, prompt, draft))
        self.assertNotIn('credentials-secret', self.out.read_text())

    def test_retry_cleanup_requires_matching_prompt_and_passes_only_raw_draft(self):
        data = json.loads(observations())
        prompt = self.folder / 'prompt.txt'
        prompt.write_text('Edit carefully.')
        data['reports'][1]['pipeline']['prompt_sha256'] = cleanup_prompts.digest(prompt.read_text())
        self.base.write_bytes(raw(data))
        self.cli('baseline', 'save', 'stable', self.base, '--app', 'Speech')
        self.config.write_text(json.dumps({'clean': [sys.executable]}))
        args = ['rerun', self.base, *self.against, '--candidate-app', 'Speech + clean + concise',
                '--provider', 'local', '--config', self.config, '--only', 'regressions', '-o', self.out]
        response = dict(text='private edit', cleanup_ms=20, input_tokens=None, output_tokens=None)
        with patch('cleanup_adapters.local', return_value=response) as clean:
            self.cli(*args, expected=2)
            args += ['--prompt-file', 'concise=' + str(prompt)]
            self.cli(*args, '--max-chars', '1', expected=2)
            prompt.write_text('Changed.')
            self.cli(*args, expected=2)
            clean.assert_not_called()
            prompt.write_text('Edit carefully.')
            self.cli(*args)
            clean.assert_called_once_with([sys.executable], prompt.read_text(),
                                          data['reports'][0]['trials'][0]['text'], timeout=30)
        self.assertEqual(json.loads(self.out.read_bytes())['stage'], 'cleanup')
