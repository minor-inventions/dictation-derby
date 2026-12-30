"""Immutable private baseline snapshots and transcript-free check history."""
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import tempfile

import comparison
import diagnostics
import reports
import suite


METRICS = {'wer', 'exact', 'sendable', 'latency', 'critical', 'completion', 'groups'}
SUMMARY = {'name', 'app', 'protocol', 'mode', 'manifest', 'repeats', 'input_sha256', 'timestamp'}


def _timestamp():
    return datetime.now(timezone.utc).isoformat(timespec='microseconds')


def _valid_timestamp(value):
    if not isinstance(value, str):
        return False
    try:
        stamp = datetime.fromisoformat(value)
    except ValueError:
        return False
    return stamp.tzinfo == timezone.utc and stamp.isoformat(timespec='microseconds') == value


def _name(name):
    if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,63}', name):
        raise ValueError('Use a baseline name of 1–64 ASCII letters, digits, dots, underscores or '
                         'hyphens starting with a letter or digit.')


def _directory(root, *parts, create=False):
    folder = Path(root)
    for part in ('', *parts):
        folder = folder / part
        if folder.is_symlink() or (folder.exists() and not folder.is_dir()):
            raise ValueError('Expected local directories without symlinks in the baseline store.')
        if create:
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    return folder


def _publish(path, *chunks):
    """Publish a complete private file only if the target is still absent."""
    temp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with temp:
            temp.writelines(chunks)
        os.link(temp.name, path)
    finally:
        os.unlink(temp.name)


def _encode(data):
    return (json.dumps(data, sort_keys=True, allow_nan=False) + '\n').encode()


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _hash(value):
    return isinstance(value, str) and re.fullmatch('[a-f0-9]{64}', value)


def save(root, name, raw, app=None, human_dir=None):
    """Verify a complete observation and pin both the input bytes and selected app."""
    _name(name)
    run = comparison._Run(raw, human_dir, diagnostics.VERSION)
    if not run.complete or run.data['mode'] in ('fixture-launch', 'native-simulation'):
        raise ValueError('A baseline needs complete, successful observations. Scripted runs are ineligible.')
    selected = run.select(app, 'baseline')['app']['name']
    if not selected.isprintable():
        raise ValueError('Use a printable baseline app name.')
    summary = dict(name=name, app=selected, protocol=run.protocol, mode=run.data['mode'],
                   manifest=run.data['manifest'], repeats=run.repeats, input_sha256=run.sha,
                   timestamp=_timestamp())
    # A single header line plus the original raw bytes preserves the exact input
    # digest, even with nonstandard whitespace or a different JSON encoding.
    header = _encode(dict(schema='derby-baseline-v1', summary=summary, sha256=_digest(_encode(summary))))
    path = _directory(root, 'baselines', create=True) / (name + '.snapshot')
    try:
        _publish(path, header, raw)
    except FileExistsError:
        raise ValueError('Baseline already exists. Save under a new name.') from None
    return summary


def _snapshot(root, name, *, include_raw=False):
    _name(name)
    path = _directory(root, 'baselines') / (name + '.snapshot')
    if path.is_symlink() or not path.is_file():
        raise ValueError('Missing baseline. Choose a saved baseline name.')
    with path.open('rb') as stream:
        header = reports.loads(stream.readline())
        # Listing and history check integrity without retaining large pipeline reports.
        if include_raw:
            raw = stream.read()
            digest = _digest(raw)
        else:
            raw = None
            state = hashlib.sha256()
            for chunk in iter(lambda: stream.read(1024 * 1024), b''):
                state.update(chunk)
            digest = state.hexdigest()
    summary = header.get('summary') if isinstance(header, dict) else None
    if (not isinstance(summary, dict) or summary.keys() != SUMMARY
            or header.get('schema') != 'derby-baseline-v1' or summary['name'] != name
            or not _valid_timestamp(summary['timestamp']) or not _hash(summary['manifest'])
            or summary['protocol'] not in (*suite.NAMES, 'detail-v1') or summary['mode'] not in reports.MODES
            or summary['mode'] in ('fixture-launch', 'native-simulation')
            or type(summary['repeats']) is not int or not 1 <= summary['repeats'] <= suite.MAX_REPEATS
            or not isinstance(summary['app'], str) or not summary['app'].strip() or not summary['app'].isprintable()
            or header.get('sha256') != _digest(_encode(summary))
            or summary['input_sha256'] != digest):
        raise ValueError('Baseline snapshot changed. Restore the original snapshot.')
    return summary, raw


def load(root, name):
    summary, raw = _snapshot(root, name, include_raw=True)
    return raw, summary['app']


def baselines(root):
    folder = _directory(root, 'baselines')
    return [_snapshot(root, p.stem)[0] for p in sorted(folder.glob('*.snapshot'))]


def _validate_row(row, baseline_sha):
    keys = {'timestamp', 'decision', 'baseline_sha256', 'candidate_sha256', 'metrics', 'new_critical_errors',
            'policy_sha256', 'candidate_label_sha256'}
    if (not isinstance(row, dict) or row.keys() != keys or row['baseline_sha256'] != baseline_sha
            or not _hash(row['candidate_sha256']) or row['decision'] not in ('pass', 'fail', 'inconclusive')
            or not _hash(row['policy_sha256']) or not _hash(row['candidate_label_sha256'])
            or not _valid_timestamp(row['timestamp']) or not isinstance(row['metrics'], dict)
            or row['metrics'].keys() - METRICS):
        raise ValueError('Invalid history entry for this baseline.')
    for value in row['metrics'].values():
        if value is not None and (type(value) not in (int, float) or not math.isfinite(value)):
            raise ValueError('Expected finite numeric history metrics.')
    errors = row['new_critical_errors']
    if errors is not None and (type(errors) is not int or errors < 0):
        raise ValueError('Invalid critical error count.')


def record(root, name, result):
    """Append a compact numeric projection. Never serialize a full check result."""
    summary, _ = _snapshot(root, name)
    if (result['schema'] != 'derby-check-v1' or result['baseline']['name'] != summary['app']
            or any(result[k] != summary[k] for k in ('protocol', 'mode', 'manifest', 'repeats'))):
        raise ValueError('Check does not match the saved baseline.')
    metrics = {m['key']: m for m in result['metrics'] if m['key'] in METRICS}
    policy = json.dumps(result.get('thresholds', {}), sort_keys=True, separators=(',', ':'), allow_nan=False)
    row = dict(timestamp=_timestamp(), decision=result['decision'],
               policy_sha256=_digest(policy.encode()),
               candidate_label_sha256=_digest(result['candidate']['name'].encode()),
               baseline_sha256=result['baseline']['input_sha256'],
               candidate_sha256=result['candidate']['input_sha256'],
               metrics={key: m['candidate'] for key, m in metrics.items()},
               new_critical_errors=metrics.get('critical', {}).get('delta'))
    _validate_row(row, summary['input_sha256'])
    data = _encode(row)
    folder = _directory(root, 'history', name, create=True)
    _publish(folder / (_digest(data) + '.json'), data)


def history(root, name):
    summary, _ = _snapshot(root, name)
    rows = []
    for path in _directory(root, 'history', name).glob('*.json'):
        if path.is_symlink() or not path.is_file():
            raise ValueError('Expected a regular history file.')
        data = path.read_bytes()
        if path.stem != _digest(data):
            raise ValueError('History entry changed.')
        row = reports.loads(data)
        _validate_row(row, summary['input_sha256'])
        rows.append(row)
    return sorted(rows, key=lambda row: row['timestamp'])
