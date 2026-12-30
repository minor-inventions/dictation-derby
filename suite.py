"""The local audio and target contract shared by runs, validation and review."""
from dataclasses import dataclass
import hashlib
from pathlib import Path
import re

import bench
import reports

ROOT = Path(__file__).resolve().parent
NAMES = ('v1', 'developer-v1', 'human-v1')
DEVELOPER_SHA = '7b5180cff8b811123adf032fe1808b68f95db9d7bacde04894fba075b8b4e3c8'
MAX_REPEATS = 10
VERDICTS = ('sendable', 'edit', 'critical')


@dataclass(frozen=True)
class Suite:
    protocol: str
    directory: Path
    manifest: str
    rows: list

    @property
    def targets(self):
        return {row['id']: row['target'] for row in self.rows}


def load(protocol, human_dir=None):
    if protocol not in NAMES:
        raise ValueError('Unknown suite.')
    if protocol != 'human-v1' and human_dir is not None:
        raise ValueError('--human-dir only applies to human-v1.')
    if protocol == 'v1':
        return Suite(protocol, ROOT, bench.MANIFEST, bench.corpus())
    if protocol == 'developer-v1':
        directory = ROOT / 'suites' / protocol
        expected = DEVELOPER_SHA
    else:
        directory = (human_dir or ROOT / 'results' / protocol).resolve()
        lock = directory / 'manifest.sha256'
        if not lock.is_file():
            raise ValueError('Missing human suite. Run ./derby import-human or specify --human-dir.')
        if lock.is_symlink() or lock.stat().st_size > 128:
            raise ValueError('Invalid human suite lock.')
        expected = lock.read_text(encoding='ascii').strip()
    manifest = directory / 'manifest.json'
    if manifest.is_symlink() or not manifest.is_file() or manifest.stat().st_size > 16 * 1024 * 1024:
        raise ValueError('Expected a local suite manifest.')
    raw = manifest.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError('Changed suite manifest. Restore the original files.')
    rows = reports.loads(raw)
    if not isinstance(rows, list) or not 1 <= len(rows) <= 256:
        raise ValueError('Expected 1–256 clips.')
    seen = set()
    size = 0
    for row in rows:
        if not isinstance(row, dict) or not all(
                isinstance(row.get(k), str) and re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', row[k])
                for k in ('id', 'category', 'speaker')):
            raise ValueError('Invalid clip, category or speaker ID.')
        key = row['id']
        if key in seen or row.get('audio') != key + '.wav':
            raise ValueError('Expected unique clip IDs and corresponding WAV filenames.')
        seen.add(key)
        reports.require_string(row.get('target'), 'target')
        path = directory / row['audio']
        if path.is_symlink() or not path.is_file():
            raise ValueError('Missing or linked clip.')
        size += path.stat().st_size
        if size > 300 * 1024 * 1024:
            raise ValueError('Suite exceeds 300 MiB.')
        if hashlib.sha256(path.read_bytes()).hexdigest() != row.get('sha256'):
            raise ValueError('Changed suite audio.')
    return Suite(protocol, directory, expected, rows)


def extended(report):
    return isinstance(report, dict) and (
        report.get('protocol') in NAMES[1:] or 'repeats' in report)


def checked(report, human_dir=None, review=False):
    if not isinstance(report, dict):
        raise ValueError('Expected a raw report object.')
    corpus = load(report.get('protocol'), human_dir)
    repeats = None
    if extended(report):
        repeats = report.get('repeats')
        if type(repeats) is not int or not 1 <= repeats <= MAX_REPEATS:
            raise ValueError('Expected repeats from 1 through 10.')
        if report.get('mode') not in ('native-key-event', 'native-simulation', 'offline-text'):
            raise ValueError('Suite reports require native observations, simulation or offline text.')
    reports.validate(report, corpus.protocol, corpus.manifest, corpus.targets,
                     review=review, repeats=repeats)
    if extended(report) and 'review_seed' in report:
        if report['mode'] != 'native-key-event' or type(report['review_seed']) is not int:
            raise ValueError('Timed suite review requires a live native run.')
        for entry in report['reports']:
            if len(entry['trials']) != repeats * len(corpus.rows) or any(
                    t['status'] != 'ok' or type(t.get('edit_ms')) not in (int, float)
                    or not 0 <= t['edit_ms'] < 1e15 for t in entry['trials']):
                raise ValueError('Expected an editing time for every trial.')
    if 'judgment_seed' in report:
        if (report['mode'] not in ('native-key-event', 'offline-text')
                or type(report['judgment_seed']) is not int):
            raise ValueError('Invalid blind review metadata.')
        for entry in report['reports']:
            if len(entry['trials']) != (repeats or 1) * len(corpus.rows) or any(
                    t['status'] != 'ok' or t.get('judgment') not in VERDICTS for t in entry['trials']):
                raise ValueError('Expected one judgment for every successful trial.')
    return corpus
