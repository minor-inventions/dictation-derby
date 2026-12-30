"""Exercise microphone decisions with fakes. Never record or play any sound."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import wave

import record
import scenarios
import suite


class Terminal(io.StringIO):
    def isatty(self):
        return True


class Recording(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.output = self.root / 'personal'
        self.wav = self.root / 'secret.wav'
        self.make_wav(self.wav)
        self.case = dict(scenario_id='correction-01', audio=self.wav.name,
                         target='Private line one.\n\nPrivate line two.')
        self.source = self.root / 'input.json'
        self.source.write_text(json.dumps([self.case]))

    def make_wav(self, path, silent=False):
        with wave.open(str(path), 'wb') as f:
            f.setparams((1, 2, 16000, 0, 'NONE', 'not compressed'))
            f.writeframes((b'\0\0' if silent else b'\x10\x01') * 8000)

    def invoke(self, *args, expected=0):
        logs = Terminal()
        with redirect_stdout(logs), redirect_stderr(logs):
            try:
                result = record.main(['--output', str(self.output), *map(str, args)])
            except SystemExit as exc:
                result = exc.code
        self.assertEqual(result, expected, logs.getvalue())
        return logs.getvalue()

    def saved(self, *args, expected=0):
        with patch.object(record.subprocess, 'run', side_effect=AssertionError('No child expected')):
            logs = self.invoke('--from-json', self.source, '--accept-rights', *args, expected=expected)
        for secret in ('Private line', self.wav.name):
            self.assertNotIn(secret, logs)
        return logs

    def guided(self, answers, *args, expected=0):
        def take(binary, path):
            self.assertFalse(path.exists())
            self.make_wav(path)

        with patch.object(record.sys, 'platform', 'darwin'), patch.object(record.sys, 'stdin', Terminal()), \
                patch('builtins.input', side_effect=answers), patch.object(record, '_build') as build, \
                patch.object(record, '_take', side_effect=take) as capture, \
                patch.object(record.subprocess, 'run') as replay:
            self.invoke(*args, expected=expected)
        return build, capture, replay

    def test_local_import_uses_validated_scenarios_and_private_audio(self):
        self.source.write_text(json.dumps([self.case, dict(self.case, scenario_id='negation-01')]))
        logs = self.saved()
        corpus = suite.for_run('personal', self.output)
        self.assertIn(corpus.manifest, logs)
        first, second = corpus.rows
        self.assertEqual(first['category'], 'correction')
        self.assertEqual(first['scenario_sha256'], scenarios.SHA256)
        self.assertEqual(first['target'], self.case['target'])
        self.assertEqual(first['speaker'], second['speaker'])
        self.assertNotIn(self.wav.name, json.dumps(corpus.rows))
        self.assertEqual(corpus.durations, {'clip-001': 0.5, 'clip-002': 0.5})
        for path in [self.output, *self.output.iterdir()]:
            self.assertEqual(path.stat().st_mode & 0o077, 0)
        with self.assertRaises(ValueError):
            suite.for_run('personal-holdout', self.output)
        self.assertIn('already exists', self.saved(expected=2))
        self.assertEqual(suite.for_run('personal', self.output).manifest, corpus.manifest)

    def test_rights_selection_and_private_destination_before_recording(self):
        with patch.object(record, '_build') as build:
            for args in [('--from-json', self.source), ('--accept-rights',), ('--count', '0'),
                         ('--ids', 'missing'), ('--category', 'long-form', '--count', '100'),
                         ('--ids', 'negation-01,negation-01'), ('--ids', 'negation-10')]:
                self.invoke(*args, expected=2)
            build.assert_not_called()
        with patch.object(record, 'ROOT', self.root.resolve()):
            self.assertIn('outside this checkout', self.saved(expected=2))
        self.assertFalse(self.output.exists())

    def test_reject_partial_invalid_or_mixed_sources(self):
        link = self.root / 'link.wav'
        link.symlink_to(self.wav)
        valid = dict(self.case, scenario_id='developer-01')
        for changes in [dict(scenario_id='correction-01'), dict(scenario_id='negation-10'),
                        dict(audio='../secret.wav'), dict(audio=link.name), dict(audio=str(self.wav)),
                        dict(target=' '), dict(target='x' * 10001), dict(speaker='not allowed')]:
            self.source.write_text(json.dumps([self.case, dict(valid, **changes)]))
            self.saved(expected=2)
            self.assertEqual(set(self.root.iterdir()), {self.source, self.wav, link})
        self.source.write_text(json.dumps([self.case]))
        self.make_wav(self.wav, silent=True)
        self.assertIn('Silent', self.saved(expected=2))
        self.wav.write_bytes(b'1')
        self.assertIn('WAV', self.saved(expected=2))
        self.assertFalse(self.output.exists())

    def test_holdout_is_explicit(self):
        self.source.write_text(json.dumps([dict(self.case, scenario_id='negation-10')]))
        self.saved('--split', 'holdout')
        corpus = suite.for_run('personal-holdout', self.output)
        self.assertEqual(corpus.context['split'], 'holdout')
        self.assertEqual(corpus.rows[0]['scenario_id'], 'negation-10')

    def test_interactive_edit_replay_retake_and_save(self):
        actions = ['yes', 'skip', 'record', 'replay', 'retake', 'record', 'keep', 'edit',
                   'First paragraph.', '', 'Second paragraph.', '.', 'keep', 'record', 'keep', 'save']
        build, capture, replay = self.guided(actions, '--ids', 'numbers-01,spontaneous-01,negation-01')
        build.assert_called_once()
        self.assertEqual(capture.call_count, 3)
        self.assertEqual(replay.call_count, 1)
        self.assertEqual(replay.call_args.args[0][0], '/usr/bin/afplay')
        first, second = suite.for_run('personal', self.output).rows
        self.assertEqual(first['target'], 'First paragraph.\n\nSecond paragraph.')
        self.assertEqual(second['target'], scenarios.select(ids='negation-01')[0]['target'])
        self.assertEqual(set(self.root.iterdir()), {self.source, self.wav, self.output})

    def test_consent_stop_and_discard(self):
        build, capture, replay = self.guided(['no'], expected=1)
        build.assert_not_called()
        capture.assert_not_called()
        replay.assert_not_called()
        for actions in [['yes', 'cancel'], ['yes', 'record', 'keep', 'finish', 'discard'],
                        ['yes', 'record', KeyboardInterrupt()], ['yes', 'record', 'skip', EOFError()]]:
            self.guided(actions, expected=1)
            self.assertEqual(set(self.root.iterdir()), {self.source, self.wav})
        self.guided(['yes', 'record', 'keep', 'finish', 'save'])
        self.assertEqual(len(suite.for_run('personal', self.output).rows), 1)
