"""Exercise local command adapters with public audio and tiny test processes."""
import json
import os
from pathlib import Path
import sys
import tempfile
import textwrap
import time
import unittest
from unittest.mock import patch

import local_stt
import model_contract

WAV = (Path(__file__).parent / 'clips/plain.wav').read_bytes()


def command(code, *args):
    return [sys.executable, '-c', textwrap.dedent(code), '{audio}', *args]


class LocalModels(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.config = self.root / 'models.json'
        self.marker = self.root / 'marker'

    def test_loading_never_executes_commands(self):
        argv = command('import pathlib, sys; pathlib.Path(sys.argv[2]).touch()', str(self.marker))
        expected = {'one': argv, 'Two-2.0_rc': command('print("Hello.")')}
        self.config.write_text(json.dumps(expected))
        self.assertEqual(local_stt.load(self.config), expected)
        self.assertFalse(self.marker.exists())
        link = self.root / 'link'
        link.symlink_to(self.config)
        with self.assertRaises(ValueError):
            local_stt.load(link)

    def test_bad_configs(self):
        valid = command('print("Hello.")')
        invalid = [None, [], {}, {'models': {'one': valid}}, {'reports': [{'app': {}}]},
                   {'one': 'shell {audio}'}, {'one': [sys.executable, 0, '{audio}']},
                   {'one': ['relative', '{audio}']}, {'one': [str(self.root), '{audio}']},
                   {'one': [str(self.config), '{audio}']}, {'one': valid[:-1]},
                   {'one': valid + ['{audio}']}, {'one': valid + ['--in={audio}']},
                   {'one': valid + ['x\0']}, {'one': valid + ['\ud800']}]
        for name in ('', '.', 'a/b', '-private', 'ü', 'one two', 'x'*65, 'a\n'):
            invalid.append({name: valid})
        for raw in [json.dumps(x) for x in invalid] + ['{"one":1,"one":2}', '{', ' '*65537]:
            self.config.write_text(raw)
            with self.assertRaises(ValueError):
                local_stt.load(self.config)
        self.assertFalse(model_contract.local_name([]))
        self.assertFalse(model_contract.local_name(None))

    def test_anonymous_wav_no_inherited_secrets_or_shell_and_precise_text(self):
        argv = command(r"""
            import os, pathlib, sys
            wav = pathlib.Path(sys.argv[1])
            assert wav.name == 'audio.wav'
            assert wav.parent == pathlib.Path.cwd()
            assert wav.parent.stat().st_mode & 0o077 == 0
            assert wav.stat().st_mode & 0o077 == 0
            assert list(wav.parent.glob('*.wav')) == [wav]
            assert sys.stdin.read() == ''
            assert 'DERBY_FAKE_SECRET' not in os.environ
            assert os.environ['HOME'] == os.environ['TMPDIR'] == str(wav.parent)
            assert sys.argv[3] == '$HOME && echo *'
            out = pathlib.Path(sys.argv[2])
            out.write_bytes(wav.read_bytes())
            out.with_suffix('.path').write_text(str(wav))
            print('hidden diagnostics', file=sys.stderr)
            sys.stdout.buffer.write(' Café. \nSecond line.  \r\n'.encode())
        """, str(self.marker), '$HOME && echo *')
        with patch.dict(os.environ, DERBY_FAKE_SECRET='secret'):
            result = local_stt.transcribe(argv, WAV, timeout=10)
        self.assertEqual(set(result), {'text', 'elapsed_ms'})
        self.assertEqual(result['text'], ' Café. \nSecond line.  ')
        self.assertGreater(result['elapsed_ms'], 0)
        self.assertEqual(self.marker.read_bytes(), WAV)
        self.assertFalse(Path(self.marker.with_suffix('.path').read_text()).parent.exists())

    def test_no_private_error_details(self):
        for code in ('pass', 'print("   ")', r'print("private\0text")',
                     r'import sys; sys.stdout.buffer.write(b"private\xff")',
                     'import sys; print("private"); sys.exit("private")',
                     'print("private" * 100000)'):
            with self.assertRaises(ValueError) as failure:
                local_stt.transcribe(command(code), WAV, timeout=10)
            self.assertNotIn('private', str(failure.exception))
        with self.assertRaises(ValueError) as failure:
            local_stt.transcribe(['/missing/private', '{audio}'], WAV, timeout=10)
        self.assertNotIn('private', str(failure.exception))

    def test_capture_limit_and_timeout_input(self):
        limit = local_stt.MAX_STDOUT
        argv = command(f'print("a"*{limit}, end="")')
        self.assertEqual(len(local_stt.transcribe(argv, WAV, timeout=10)['text']), limit)
        for timeout in [None, True, 0, -1, float('nan'), float('inf')]:
            with self.assertRaises(ValueError):
                local_stt.transcribe(argv, WAV, timeout=timeout)

    def test_timeout_closes_group_and_removes_temporary_files(self):
        # A descendant can retain stdout even after its parent exits.
        argv = command("""
            import pathlib, subprocess, sys
            subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(15)'])
            pathlib.Path(sys.argv[2]).write_text(sys.argv[1])
        """, str(self.marker))
        start = time.monotonic()
        with patch.object(os, 'killpg', wraps=os.killpg) as kill:
            with self.assertRaises(TimeoutError):
                local_stt.transcribe(argv, WAV, timeout=1)
        kill.assert_called_once()
        self.assertLess(time.monotonic() - start, 10)
        self.assertFalse(Path(self.marker.read_text()).parent.exists())

    def test_timeout_after_stdout_closes(self):
        argv = command('import os, time; os.close(1); time.sleep(15)')
        with self.assertRaises(TimeoutError):
            local_stt.transcribe(argv, WAV, timeout=.3)
