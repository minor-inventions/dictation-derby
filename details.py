"""Score the separate frozen detail-v1 synthetic contrast pairs offline."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re
import unicodedata

import diagnostics as diag
import reports

ROOT = Path(__file__).resolve().parent
MANIFEST = '3046c0dd19fefeef84e59d522867db8ac3a2d693fe469d1c2b66767d9a2c7433'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def corpus(root=ROOT):
    data = (root / 'detail-v1.json').read_bytes()
    if digest(data) != MANIFEST:
        raise ValueError('changed detail-v1 manifest')
    rows = json.loads(data)
    for row in rows:
        wav = root / 'clips' / 'detail-v1' / (row['id'] + '.wav')
        if digest(wav.read_bytes()) != row['sha256']:
            raise ValueError('changed audio: ' + row['id'])
    return rows


def detail(row, text, version=diag.VERSION):
    left, right = diag.words(row['left'], version), diag.words(row['right'], version)
    tokens = diag.words(text, version)
    if tokens[:len(left)] != left or tokens[-len(right):] != right:
        return 'review'
    if row['kind'] == 'quantity':
        # Ignore hyphens within spelled-out numbers but never silently
        # normalize signs, percentages, money or fractions to a plain count.
        folded = unicodedata.normalize('NFKC', text).casefold()
        cleaned = re.sub(r'(?<=[a-z])-(?=[a-z])', ' ', folded)
        if re.search(r'[^a-z0-9\s.,!?]', cleaned):
            return 'review'
    return 'match' if tokens == diag.words(row['target'], version) else 'mismatch'


def score(entry, rows, version):
    targets = {row['id']: row['target'] for row in rows}
    result = diag.score_app(entry, targets, 'offline-text', version)
    summary = result['summary']
    kinds = defaultdict(Counter)
    voices = defaultdict(Counter)
    pairs = defaultdict(list)
    for i, (row, trial) in enumerate(zip(rows, result['trials'])):
        status = trial['status']
        if status == 'ok':
            status = detail(row, entry['trials'][i]['text'], version)
        summary['details'][row['id']] = status
        kinds[row['kind']][status] += 1
        voices[row['voice']][status] += 1
        pairs[(row['voice'], row['pair'])].append(status)
    summary.update(by_kind=kinds, by_voice=voices, pairs_planned=len(pairs),
                   pairs_matched=sum(values == ['match', 'match'] for values in pairs.values()))
    return result


def diagnose(raw, version=diag.VERSION):
    if version not in diag.VERSIONS:
        raise ValueError('unknown diagnostics version')
    data = reports.loads(raw)
    rows = corpus()
    reports.validate(data, 'detail-v1', MANIFEST, [row['id'] for row in rows])
    scored = [score(entry, rows, version) for entry in data['reports']]
    return dict(diagnostics=version, protocol='detail-v1', manifest=MANIFEST, mode='offline-text',
                platform=data['platform'], input_sha256=digest(raw),
                unicode_version=unicodedata.unidata_version,
                source_sha256={name: digest((ROOT / name).read_bytes()) for name in
                               ('bench.py', 'diagnostics.py', 'details.py', 'reports.py')},
                complete=all(r['summary']['successes'] == len(rows) for r in scored),
                reports=scored)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    parser.add_argument('--scorer', choices=diag.VERSIONS, default=diag.VERSION)
    args = parser.parse_args()
    try:
        output = diagnose(args.report.read_bytes(), args.scorer)
    except (KeyError, TypeError, ValueError, OSError) as exc:
        parser.error(f'invalid report or corpus ({exc})')
    print(json.dumps(output, indent=2, sort_keys=True, allow_nan=False))
    raise SystemExit(0 if output['complete'] else 1)
