import contextlib
import hashlib
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import wave

import human


class HumanImport(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.src = self.root / 'cases.json'
        self.dest = self.root / 'corpus'
        self.wav = self.root / 'private.wav'
        self.make_clip()
        self.case = dict(audio=self.wav.name, target='A private target.\nSecond line.',
                         category='work-chat', speaker='private label', unrelated='private note')
        self.src.write_text(json.dumps([self.case]))

    def make_clip(self, channels=1, width=2, rate=16000, frames=1600):
        with wave.open(str(self.wav), 'wb') as f:
            f.setparams((channels, width, rate, frames, 'NONE', 'not compressed'))
            f.writeframes(b'\x01' * frames * width * channels)

    def invoke(self, *other, valid=False):
        logs = io.StringIO()
        args = [str(self.src), '--output', str(self.dest), *other]
        with contextlib.redirect_stdout(logs), contextlib.redirect_stderr(logs):
            if valid:
                self.assertEqual(human.main(args), 0)
            else:
                with self.assertRaises(SystemExit) as error:
                    human.main(args)
                self.assertEqual(error.exception.code, 2)
        for secret in ['private label', 'private.wav', 'private target', 'private note']:
            self.assertNotIn(secret, logs.getvalue())
        return logs.getvalue()

    def test_pinned_private_deterministic_corpus(self):
        self.src.write_text(json.dumps([self.case, dict(self.case, speaker='B'), self.case]))
        logs = self.invoke('--accept-rights', valid=True)
        raw = (self.dest / 'manifest.json').read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        self.assertIn(digest, logs)
        self.assertEqual((self.dest / 'manifest.sha256').read_text().strip(), digest)
        for secret in [b'private.wav', b'private label', b'private note']:
            self.assertNotIn(secret, raw)
        rows = json.loads(raw)
        self.assertEqual([c['speaker'] for c in rows], ['speaker-001', 'speaker-002', 'speaker-001'])
        self.assertEqual(rows[0]['target'], self.case['target'])
        self.assertEqual(rows[0]['audio'], 'clip-001.wav')
        audio = (self.dest / rows[0]['audio']).read_bytes()
        self.assertEqual(hashlib.sha256(audio).hexdigest(), rows[0]['sha256'])
        self.assertEqual(self.dest.stat().st_mode & 0o077, 0)
        for path in self.dest.iterdir():
            self.assertEqual(path.stat().st_mode & 0o077, 0)
        self.dest = self.root / 'another'
        self.invoke('--accept-rights', valid=True)
        self.assertEqual((self.dest / 'manifest.json').read_bytes(), raw)

    def test_consent_no_overwrite_and_pinned_parquet(self):
        self.invoke()
        self.assertFalse(self.dest.exists())
        self.assertIn('digest', self.invoke('--accept-rights', '--voice-arena'))
        self.assertFalse(self.dest.exists())
        self.dest.mkdir()
        self.assertIn('already exists', self.invoke('--accept-rights'))
        self.assertFalse(list(self.dest.iterdir()))

    def test_bad_second_row_leaves_no_staged_data(self):
        link = self.root / 'link.wav'
        link.symlink_to(self.wav)
        invalid = [dict(target=' '), dict(target=None), dict(speaker=''), dict(category='Very Wrong'),
                   dict(audio=str(self.wav)), dict(audio='../private.wav'), dict(audio=link.name)]
        for change in invalid:
            self.src.write_text(json.dumps([self.case, dict(self.case, **change)]))
            self.invoke('--accept-rights')
            self.assertEqual(set(self.root.iterdir()), {self.src, self.wav, link})

    def test_wav_validation(self):
        for change in [dict(channels=2), dict(width=1), dict(rate=6000), dict(frames=0),
                       dict(rate=8000, frames=960001)]:
            self.make_clip(**change)
            self.invoke('--accept-rights')
            self.assertFalse(self.dest.exists())
        self.make_clip()
        self.wav.write_bytes(self.wav.read_bytes()[:-1])
        self.invoke('--accept-rights')
        self.make_clip()
        with patch.object(human, 'MAX_BYTES', 100):
            self.invoke('--accept-rights')
        self.assertFalse(self.dest.exists())

    def test_voice_arena_shape_with_synthetic_data(self):
        try:
            import pyarrow as pa
            import pyarrow.parquet as pq
            import soundfile as sf
        except ImportError:
            self.skipTest('optional Parquet and FLAC libraries')
        stream = io.BytesIO()
        with sf.SoundFile(stream, 'w', 44100, 1, format='FLAC') as f:
            f.buffer_write(b'\x01\x00' * 4410, dtype='int16')
        table = pa.Table.from_pylist([dict(audio=dict(bytes=stream.getvalue(), path='private'),
                                            intended_text='Done.', spoken_text='private utterance',
                                            domain='ai_prompt', speaker_id=453)])
        pq.write_table(table, str(self.src))
        digest = hashlib.sha256(self.src.read_bytes()).hexdigest()
        with patch.object(human, 'ARENA_SHA', digest), patch.object(human, 'ARENA_COUNT', 1):
            self.invoke('--accept-rights', '--voice-arena', valid=True)
        raw = (self.dest / 'manifest.json').read_text()
        self.assertNotIn('private', raw)
        row = json.loads(raw)[0]
        self.assertEqual(row['revision'], human.ARENA_REV)
        self.assertEqual((row['target'], row['category'], row['speaker']),
                         ('Done.', 'ai-prompt', 'speaker-001'))
        with wave.open(str(self.dest / row['audio']), 'rb') as f:
            self.assertEqual((f.getnframes(), f.getframerate()), (4410, 44100))

    def test_librispeech_stream_and_normalized_references(self):
        with tarfile.open(self.src, 'w:gz') as tar:
            def add(path, payload):
                item = tarfile.TarInfo(path)
                item.size = len(payload)
                tar.addfile(item, io.BytesIO(payload))

            add('../ignored', b'not a corpus file')
            for speaker in (12, 22, 33):
                base = f'LibriSpeech/test-clean/{speaker}/456/{speaker}-456'
                add(base + '-0001.flac', b'synthetic')
                add(base + '.trans.txt',
                    f'{speaker}-456-0000 SHORT\n{speaker}-456-0001 WE CAN DO THIS IF I HELP\n'
                    f'{speaker}-456-0002 IT IS A DIFFERENT LINE\n'.encode())
        with patch('human._decode_flac', return_value=(16000, b'\x00\x01' * 800)) as decoder:
            self.assertIn('digest', self.invoke('--accept-rights', '--librispeech'))
            decoder.assert_not_called()
            sha = hashlib.sha256(self.src.read_bytes()).hexdigest()
            with patch.object(human, 'LIBRI_SHA', sha), patch.object(human, 'LIBRI_COUNT', 2):
                self.invoke('--accept-rights', '--librispeech', valid=True)
            self.assertEqual(decoder.call_count, 2)
        rows = json.loads((self.dest / 'manifest.json').read_bytes())
        self.assertEqual([row['source_id'] for row in rows], ['12-456-0001', '22-456-0001'])
        self.assertEqual([row['speaker'] for row in rows], ['speaker-001', 'speaker-002'])
        self.assertEqual(rows[0]['category'], 'read-speech')
        self.assertEqual(rows[0]['target'], 'We can do this if I help.')
        self.assertEqual(rows[0]['license'], 'CC-BY-4.0')
        self.assertFalse((self.root / 'ignored').exists())

    def test_afconvert_pcm_extensible_header(self):
        raw = self.wav.read_bytes()
        header = (raw[:4] + (len(raw) + 16).to_bytes(4, 'little') + raw[8:16]
                  + bytes.fromhex('28000000feff') + raw[22:36]
                  + bytes.fromhex('16001000040000000100000000001000800000aa00389b71'))
        self.assertEqual(human._pcm(header + raw[36:]), human._pcm(raw))
        with self.assertRaises(wave.Error):
            human._pcm(header[:44] + b'\x7f' + header[45:] + raw[36:])
