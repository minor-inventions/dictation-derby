"""Private offline snapshots and compact check history."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import baseline_store as store
from test_comparison import add_app, example, raw


class BaselineStore(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / 'local'
        self.data = example()
        self.source = raw(self.data)
        self.snapshot = self.root / 'baselines/stable.snapshot'
        self.folder = self.root / 'history/stable'

    def test_saved_input_is_byte_exact_and_exclusive(self):
        self.assertEqual(store.baselines(self.root), [])
        self.assertFalse(self.root.exists())
        source = b'  ' + self.source + b'\r\n'
        summary = store.save(self.root, 'stable', source)
        self.assertEqual(summary['input_sha256'], hashlib.sha256(source).hexdigest())
        self.assertEqual(summary['repeats'], 1)
        self.assertEqual(store.load(self.root, 'stable'), (source, 'Build'))
        self.assertNotIn('Secret', json.dumps(summary))
        self.assertEqual(self.snapshot.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.snapshot.parent.stat().st_mode & 0o777, 0o700)
        with self.assertRaisesRegex(ValueError, 'already exists'):
            store.save(self.root, 'stable', self.source)
        self.assertEqual(store.load(self.root, 'stable'), (source, 'Build'))
        first = store.save(self.root, 'first-1.0', raw(example('developer-v1', 2)))
        self.assertEqual(first['repeats'], 2)
        self.assertEqual(store.baselines(self.root), [first, summary])

    def test_multiple_apps_require_selection_and_complete_observations(self):
        other = add_app(self.data)
        source = raw(self.data)
        for app in (None, 'unknown'):
            with self.assertRaises(ValueError):
                store.save(self.root, 'stable', source, app)
        other['trials'].pop()
        with self.assertRaises(ValueError):
            store.save(self.root, 'stable', raw(self.data), 'Build')
        self.assertFalse(self.root.exists())
        summary = store.save(self.root, 'stable', source, 'New')
        self.assertEqual(store.load(self.root, 'stable'), (source, 'New'))
        self.assertEqual(summary['app'], 'New')

    def test_refuse_unsafe_names_simulations_and_invalid_runs(self):
        for name in ('', '..', '.', '../app', '/tmp/test', 'a/b', 'x' * 65, 'a\tb', '-x', 'x\\a'):
            with self.assertRaises(ValueError):
                store.save(self.root, name, self.source)
            with self.assertRaises(ValueError):
                store.load(self.root, name)
        self.data['reports'][0]['trials'][0]['status'] = 'error'
        for data in (self.data, example(mode='fixture-launch'), example(mode='native-simulation'),
                     dict(example(), manifest='bad'), {}):
            with self.assertRaises(ValueError):
                store.save(self.root, 'stable', raw(data))
        self.assertFalse(self.root.exists())

    def test_symlinks_and_snapshot_changes(self):
        self.root.symlink_to(self.root.parent)
        with self.assertRaises(ValueError):
            store.save(self.root, 'stable', self.source)
        self.root.unlink()
        store.save(self.root, 'stable', self.source)
        data = self.snapshot.read_bytes()
        for changed in (data + b' ', data.replace(b'Build', b'Other', 1)):
            self.snapshot.write_bytes(changed)
            with self.assertRaises(ValueError):
                store.load(self.root, 'stable')
        header, payload = data.split(b'\n', 1)
        for key, value in [('repeats', True), ('app', 'unsafe\nlabel'), ('timestamp', 'unsafe'),
                           ('protocol', 'unsafe'), ('mode', 'unsafe'), ('manifest', 'unsafe')]:
            envelope = json.loads(header)
            envelope['summary'][key] = value
            envelope['sha256'] = hashlib.sha256(store._encode(envelope['summary'])).hexdigest()
            self.snapshot.write_bytes(store._encode(envelope) + payload)
            with self.assertRaises(ValueError):
                store.baselines(self.root)
        original = self.snapshot.rename(self.root / 'original')
        self.snapshot.symlink_to(original)
        with self.assertRaises(ValueError):
            store.load(self.root, 'stable')
        self.snapshot.unlink()
        self.snapshot.parent.rmdir()
        self.snapshot.parent.symlink_to(self.root)
        with self.assertRaises(ValueError):
            store.save(self.root, 'stable', self.source)

    def test_simultaneous_saves_have_one_winner_and_no_partial_files(self):
        def save(source):
            try:
                store.save(self.root, 'stable', source)
                return source
            except ValueError:
                return None

        with ThreadPoolExecutor(max_workers=2) as pool:
            winners = list(filter(None, pool.map(save, (self.source, b' ' + self.source))))
        self.assertEqual(winners, [store.load(self.root, 'stable')[0]])
        with patch.object(store.os, 'link', side_effect=OSError('out of space')):
            with self.assertRaises(OSError):
                store.save(self.root, 'failed', self.source)
        self.assertEqual(list(self.snapshot.parent.iterdir()), [self.snapshot])

    def result(self):
        saved = store.save(self.root, 'stable', self.source)
        return dict(schema='derby-check-v1', decision='fail', protocol='v1', mode='offline-text',
                    manifest=saved['manifest'], repeats=1, thresholds=dict(min_groups=5, max_new_critical_errors=0),
                    baseline=dict(name='Build', input_sha256=saved['input_sha256']),
                    candidate=dict(name='private name', input_sha256='a' * 64),
                    metrics=[dict(key='critical', candidate=3, delta=1, reason='private reason'),
                             dict(key='wer', candidate=2.5), dict(key='latency', candidate=None),
                             dict(key='private label', candidate=3)],
                    warnings=['private warning'], cases=[dict(id='private clip')])

    def test_history_only_contains_validated_numbers_and_hashes(self):
        result = self.result()
        self.assertEqual(store.history(self.root, 'stable'), [])
        for status in ('fail', 'inconclusive', 'pass'):
            result['decision'] = status
            store.record(self.root, 'stable', result)
        rows = store.history(self.root, 'stable')
        self.assertEqual([row['decision'] for row in rows], ['fail', 'inconclusive', 'pass'])
        self.assertEqual(rows[0]['metrics'], dict(critical=3, wer=2.5, latency=None))
        self.assertEqual(rows[0]['new_critical_errors'], 1)
        self.assertEqual(rows[0]['candidate_sha256'], 'a' * 64)
        policy = b'{"max_new_critical_errors":0,"min_groups":5}'
        self.assertEqual(rows[0]['policy_sha256'], hashlib.sha256(policy).hexdigest())
        self.assertEqual(rows[0]['candidate_label_sha256'], hashlib.sha256(b'private name').hexdigest())
        for path in self.folder.iterdir():
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertNotIn('private', path.read_text())
        path.write_bytes(path.read_bytes() + b' ')
        with self.assertRaises(ValueError):
            store.history(self.root, 'stable')

    def test_reject_wrong_baseline_or_unsafe_history(self):
        result = self.result()
        for key, value in [('decision', 'maybe'), ('protocol', 'human-v1'), ('repeats', 2),
                           ('baseline', dict(name='Build', input_sha256='b' * 64)),
                           ('baseline', dict(name='Other', input_sha256=result['baseline']['input_sha256'])),
                           ('candidate', dict(name='Build', input_sha256='private'))]:
            with self.assertRaises(ValueError):
                store.record(self.root, 'stable', dict(result, **{key: value}))
        for value in ('private', {}, True, float('nan'), float('inf')):
            copy = deepcopy(result)
            copy['metrics'][0]['candidate'] = value
            with self.assertRaises(ValueError):
                store.record(self.root, 'stable', copy)
        self.assertFalse(self.folder.exists())
        self.folder.parent.mkdir()
        self.folder.symlink_to(self.root)
        with self.assertRaises(ValueError):
            store.record(self.root, 'stable', result)
