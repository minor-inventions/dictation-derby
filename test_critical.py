import hashlib
import json
from pathlib import Path
import unittest
import wave

import critical

ROOT = Path(__file__).resolve().parent / 'suites' / 'developer-v1'


class DeveloperSuite(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = {row['id']: row for row in json.loads((ROOT / 'manifest.json').read_bytes())}

    def test_audio_and_annotations(self):
        self.assertEqual(len(self.rows), 16)
        self.assertEqual(len({row['sha256'] for row in self.rows.values()}), 16)
        speakers = {}
        for row in self.rows.values():
            speakers.setdefault(row['category'], set()).add(row['speaker'])
            self.assertEqual(row['audio'], row['id'] + '.wav')
            path = ROOT / row['audio']
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), row['sha256'])
            with wave.open(str(path)) as audio:
                self.assertEqual((audio.getnchannels(), audio.getsampwidth(), audio.getframerate()),
                                 (1, 2, 22050))
                self.assertTrue(1 < audio.getnframes() / audio.getframerate() < 10)
                self.assertEqual(len(audio.readframes(audio.getnframes())), 2 * audio.getnframes())
            self.assertEqual(row['target'].count(row['critical']), 1)
        self.assertEqual(len(speakers), 8)
        for pair in speakers.values():
            self.assertEqual(pair, {'en-us', 'en-rp'})

    def test_all_targets_and_variants(self):
        for row in self.rows.values():
            with self.subTest(clip=row['id']):
                self.assertEqual(critical.evaluate(row, row['target']), 'match')
                plain = row['target'].replace('\n\n', ' ').removesuffix('.')
                self.assertEqual(critical.evaluate(row, plain), 'match')
                for alias in row['aliases']:
                    self.assertEqual(self.replace(row['id'], alias.upper()), 'match')
                for wrong in ['', row['critical'] + ' instead', 'not ' + row['critical']]:
                    self.assertEqual(self.replace(row['id'], wrong), 'mismatch')

    def replace(self, key, candidate):
        row = self.rows[key]
        return critical.evaluate(row, row['target'].replace(row['critical'], candidate))

    def test_technical_literals(self):
        self.assertEqual(self.replace('flag-help', '`--help`'), 'match')
        for key, values in [
            ('flag-help', ['-help', '--helpful', '--help --verbose', '—help', '--help=true']),
            ('flag-verbose', ['--VERBOSE', '-v', '--verbose.']),
            ('path-source', ['Sources/derbyCore/Protocol.swift', 'Sources/DerbyCore/Protocol.swift.bak']),
            ('path-test', ['tests/test-parser.py', '/tests/test_parser.py']),
            ('identifier-method', ['getUserByID', 'getUserById()', 'getuserbyid']),
            ('identifier-field', ['user.id', 'user id', 'user_id2']),
            ('version-patch', ['1.14.20', '1.1.42', '1.14.2 or 1.14.3', '1 14 2', '1.14.2-beta']),
            ('package-ui', ['Swift UI', 'swiftui']),
        ]:
            for wrong in values:
                with self.subTest(key=key, wrong=wrong):
                    self.assertEqual(self.replace(key, wrong), 'mismatch')

    def test_corrections_and_polarity(self):
        for value in ['40.2', '24, sorry, 42', '24 or 42', '42%', '-42', 'forty two thousand']:
            self.assertEqual(self.replace('correction-size', value), 'mismatch')
        self.assertEqual(self.replace('correction-delay', '50'), 'mismatch')
        self.assertEqual(self.replace('polarity-off', 'Don’t enable'), 'match')
        self.assertEqual(self.replace('polarity-on', 'Do not enable'), 'mismatch')
        self.assertEqual(self.replace('polarity-off', 'Enable'), 'mismatch')
        self.assertEqual(self.replace('paragraph-review', 'Change'), 'mismatch')
        self.assertEqual(self.replace('paragraph-summary', '30'), 'mismatch')

    def test_rewritten_context_is_unresolved(self):
        row = self.rows['correction-size']
        for text in ['', '42', 'Reduce the batch to 42 items.', 'Limit the batch to 42 seconds.',
                     'Limit the batch to 42 items. Actually, make it 24.']:
            self.assertEqual(critical.evaluate(row, text), 'review')
        self.assertEqual(critical.evaluate({}, 'unannotated'), 'review')
