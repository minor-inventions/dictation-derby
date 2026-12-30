"""Exercise the public release boundary with synthetic speech in temporary directories."""
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

import audit
import conditions
import human
import publish
import record
import scenarios
import suite

ROOT = Path(__file__).resolve().parent


def _take(scenario='correction-01', audio='plain', target=None, data=None):
    prompt = next(r for r in scenarios.load() if r['id'] == scenario)
    rate, samples = human._pcm((ROOT / 'clips' / (audio + '.wav')).read_bytes())
    return record._case(prompt, target or prompt['target'], rate, data or samples)


def _preview(args):
    with redirect_stdout(io.StringIO()) as preview:
        publish.main(args)
    return re.search(r'--reviewed ([a-f0-9]{16})', preview.getvalue())[1]


def _write(args):
    token = _preview(args)
    with redirect_stdout(io.StringIO()):
        publish.main(args + ['--reviewed', token, '--consent', '--accept-rights', '--write'])


def contribution(name, attribution, audio='plain', scenario='correction-01'):
    """Make a synthetic fixture in a patched test root, never the actual checkout."""
    if suite.ROOT.resolve() == ROOT:
        raise AssertionError('Patch suite.ROOT to an isolated test directory first.')
    with tempfile.TemporaryDirectory() as tmp:
        human._stage(Path(tmp), [_take(scenario, audio)])
        _write(['personal', '--human-dir', tmp, '--name', name,
                '--attribution', attribution, '--license', 'CC-BY-4.0'])
    return publish.validate(suite.ROOT / 'community' / name)


class Publication(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.source = self.root / 'results' / 'personal'
        self.source.mkdir(parents=True)
        self.dest = self.root / 'community' / 'river-v1'
        self.args = ['personal', '--name', 'river-v1', '--attribution', 'river', '--license', 'CC-BY-4.0']
        root = patch.object(suite, 'ROOT', self.root)
        root.start()
        self.addCleanup(root.stop)

    def reject(self, args):
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            publish.main(args)

    def test_preview_and_confirmation_pinned_to_selection(self):
        human._stage(self.source, [_take(), _take('correction-02', 'command')])
        with redirect_stdout(io.StringIO()):
            self.assertEqual(publish.main(self.args[:3]), 0)
        token = _preview(self.args)
        flags = ['--consent', '--accept-rights', '--reviewed', token, '--write']
        for missing in ('--consent', '--accept-rights'):
            self.reject(self.args + [f for f in flags if f != missing])
        self.reject(self.args + ['--write', '--consent', '--accept-rights'])
        self.reject(self.args + ['--ids', 'correction-01'] + flags)
        self.reject(self.args[:-1] + ['CC0-1.0'] + flags)
        self.reject(self.args[:4] + ['different'] + self.args[5:] + flags)
        self.reject(self.args[:2] + ['../escape-v1'] + self.args[3:] + flags)
        self.reject(self.args[:4] + ['private@example.com'] + self.args[5:] + flags)
        self.assertFalse(self.dest.parent.exists())
        _write(self.args)
        submitted = publish.validate(self.dest)
        self.assertEqual(len(submitted.rows), 2)
        self.assertEqual(submitted.rows[0]['source'], 'community')
        self.assertEqual(submitted.rows[1]['license'], 'CC-BY-4.0')
        self.reject(self.args + flags)
        self.assertEqual(publish.validate(self.dest).manifest, submitted.manifest)

    def test_valid_personal_filenames_and_incomplete_references(self):
        human._stage(self.source, [_take()])
        path = self.source / 'manifest.json'
        rows = json.loads(path.read_bytes())
        (self.source / 'clip-001.wav').rename(self.source / 'my-take.wav')
        rows[0].update(id='my-take', audio='my-take.wav')

        def save():
            path.write_bytes(publish._json(rows))
            (self.source / 'manifest.sha256').write_text(hashlib.sha256(path.read_bytes()).hexdigest())

        save()
        with redirect_stdout(io.StringIO()):
            self.assertEqual(audit.main(['personal']), 0)
        _write(self.args)
        self.assertTrue((self.dest / 'clip-001.wav').is_file())
        self.assertNotIn('my-take', (self.dest / 'manifest.json').read_text())
        rows[0]['target'] = ' '
        save()
        with redirect_stderr(io.StringIO()) as log, self.assertRaises(SystemExit):
            audit.main(['personal'])
        self.assertIn('nonblank references', log.getvalue())

    def test_private_reference_never_exported_or_printed(self):
        private = 'password 123456789 and private@example.com'
        human._stage(self.source, [_take('spontaneous-01', 'command', private), _take()])
        with redirect_stdout(io.StringIO()) as log:
            self.assertEqual(audit.main(['personal', '--json']), 1)
        self.assertNotIn('private@example.com', log.getvalue())
        self.assertEqual(json.loads(log.getvalue())['clips'][0]['issues'],
                         ['unverified-reference', 'possible-private-text'])
        self.reject(self.args)
        _write(self.args + ['--ids', 'correction-01'])
        corpus = publish.validate(self.dest)
        self.assertEqual([row['id'] for row in corpus.rows], ['clip-001'])
        self.assertEqual(corpus.rows[0]['scenario_id'], 'correction-01')
        self.assertNotIn(private, str(corpus.rows))
        self.assertEqual(len(list(self.dest.iterdir())), 4)

    def test_audio_flags(self):
        human._stage(self.source, [
            _take(data=b'\x00\x00' * 22050),
            _take('correction-02', data=b'\xff\x7f\x00\x80' * 11025),
            _take('correction-03', data=b'\x00\x10\x00\xf0' * 11025),
            _take('correction-04'), _take('correction-05'),
        ])
        corpus = suite.for_run('personal')
        result = audit.check(corpus, corpus.rows)
        self.assertFalse(result['passed'])
        for clip, expected in zip(result['clips'], ('silent-or-too-short', 'clipping',
                                                  'possible-background-noise', None, 'duplicate-audio')):
            if expected:
                self.assertIn(expected, clip['issues'])
            else:
                self.assertFalse(clip['issues'])
        self.reject(self.args)

    def test_reject_wrong_track_split_condition_and_custom_targets(self):
        human._stage(self.source, [_take(target='Changed target.')])
        self.reject(self.args)
        holdout = self.root / 'holdout'
        holdout.mkdir()
        human._stage(holdout, [_take('correction-09')])
        self.reject(self.args + ['--human-dir', str(holdout)])
        noisy = self.root / 'noisy'
        conditions.generate(self.source, noisy, 30)
        self.reject(self.args + ['--human-dir', str(noisy)])
        corpus = contribution('other-v1', 'other')
        self.reject(self.args + ['--human-dir', str(corpus.directory)])
        self.assertFalse(self.dest.exists())

    def test_symlink_and_integrity(self):
        human._stage(self.source, [_take()])
        self.dest.parent.symlink_to(self.root / 'results', target_is_directory=True)
        self.reject(self.args + ['--reviewed', 'a'*16, '--consent', '--accept-rights', '--write'])
        self.dest.parent.unlink()
        _write(self.args)
        extra = self.dest / 'secret'
        extra.write_text('unreviewed')
        with self.assertRaises(ValueError):
            publish.validate(self.dest)
        extra.unlink()
        declaration = self.dest / 'contribution.json'
        original = declaration.read_bytes()
        declaration.write_bytes(original.replace(b'"consent": true', b'"consent": false'))
        with self.assertRaises(ValueError):
            publish.validate(self.dest)
        declaration.write_bytes(original)
        wav = self.dest / 'clip-001.wav'
        wav.unlink()
        wav.symlink_to(self.source / 'clip-001.wav')
        with self.assertRaises(ValueError):
            publish.validate(self.dest)

    def test_rehashed_extra_audio_metadata_is_rejected(self):
        contribution('river-v1', 'river')
        wav = self.dest / 'clip-001.wav'
        wav.write_bytes(wav.read_bytes() + b'private filename')
        manifest = self.dest / 'manifest.json'
        rows = json.loads(manifest.read_bytes())
        rows[0]['sha256'] = hashlib.sha256(wav.read_bytes()).hexdigest()
        manifest.write_bytes(publish._json(rows))
        digest = hashlib.sha256(manifest.read_bytes()).hexdigest()
        (self.dest / 'manifest.sha256').write_text(digest + '\n')
        declaration = self.dest / 'contribution.json'
        declaration.write_bytes(publish._json(dict(json.loads(declaration.read_bytes()), manifest_sha256=digest)))
        with self.assertRaisesRegex(ValueError, 'metadata-free'):
            publish.validate(self.dest)


if __name__ == '__main__':
    unittest.main()
