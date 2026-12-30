"""Rescore a frozen Derby report locally. Never execute adapter commands."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import unicodedata

import bench
import reports

VERSION = 'diagnostics-v2'
VERSIONS = ('diagnostics-v1', VERSION)
# Keep digit groups together so e.g. 40.2 cannot expand to "forty two".
# The final period in "42." is still ordinary sentence punctuation.
LEGACY_TOKENS = re.compile(r'[+-]?[0-9]+|[^\W_]+')
TOKENS = re.compile(r'[+-]?[.,]?[0-9]+(?:[\W_]+[0-9]+)*|[^\W_]+')
UNITS = 'zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen'.split()
TENS = 'zero ten twenty thirty forty fifty sixty seventy eighty ninety'.split()
# Fixed left and right boundaries isolate each detail in the English v1 target.
SLOTS = {
    'name': ('ask', 'to call back'),
    'number': ('we need', 'boxes'),
    'correction': ('meet me on', ''),
}


def words(text, version=VERSION):
    if version not in VERSIONS:
        raise ValueError('unknown diagnostics version')
    pattern = TOKENS if version == VERSION else LEGACY_TOKENS
    tokens = []
    for word in pattern.findall(unicodedata.normalize('NFKC', text).casefold()):
        if re.fullmatch(r'0|[1-9][0-9]?', word):
            n = int(word)
            if n < 20:
                tokens.append(UNITS[n])
            else:
                tokens.append(TENS[n // 10])
                if n % 10:
                    tokens.append(UNITS[n % 10])
        else:
            tokens.append(word)
    return tokens


def alignment(ref, hyp):
    """Minimum word edit distance, preferring the diagonal then deletion on ties."""
    if ref == hyp:
        return dict(reference_words=len(ref), substitutions=0, deletions=0, insertions=0, errors=0)
    # Each cell holds (distance, substitutions, deletions, insertions).
    previous = [(j, 0, 0, j) for j in range(len(hyp) + 1)]
    for i, target in enumerate(ref, 1):
        current = [(i, 0, i, 0)]
        for j, token in enumerate(hyp, 1):
            diff = int(target != token)
            cost, s, d, ins = previous[j-1]
            diagonal = (cost + diff, s + diff, d, ins)
            cost, s, d, ins = previous[j]
            delete = (cost + 1, s, d + 1, ins)
            cost, s, d, ins = current[-1]
            insert = (cost + 1, s, d, ins + 1)
            current.append(min(diagonal, delete, insert, key=lambda cell: cell[0]))
        previous = current
    errors, sub, delete, insert = previous[-1]
    return dict(reference_words=len(ref), substitutions=sub, deletions=delete,
                insertions=insert, errors=errors)


def detail(key, ref, hyp, text):
    # WER strips punctuation. A sign, currency, percentage or fraction may
    # change the quantity even when the remaining words match exactly.
    if key == 'number' and hyp == ref:
        cleaned = re.sub(r'(?<=[a-z])-(?=[a-z])', ' ', unicodedata.normalize('NFKC', text).casefold())
        if re.search(r'[-+−%$£€¥/]', cleaned):
            return 'review'

    left, right = (s.split() for s in SLOTS[key])
    end = len(hyp) - len(right)
    if hyp[:len(left)] != left or hyp[end:] != right or end < len(left):
        return 'review'
    return 'match' if hyp[len(left):end] == ref[len(left):len(ref)-len(right)] else 'mismatch'


def score_app(entry, targets, mode, version=VERSION, *, v1_slots=True):
    app = entry['app']
    info = {k: app[k] for k in ('name', 'version', 'processing') if k in app}
    trials = entry['trials']
    counts = Counter()
    details = {}
    rows = []
    total = Counter()
    exact = edits = 0
    for index, (key, target) in enumerate(targets.items()):
        row = dict(id=key, status='unattempted')
        rows.append(row)
        if index < len(trials):
            trial = trials[index]
            row['status'] = trial['status']
        status = row['status']
        counts[status] += 1
        if status != 'ok':
            if v1_slots and key in SLOTS:
                details[key] = status
            continue
        text = trial['text']
        if mode != 'offline-text':
            row['wait_ms'] = trial['wait_ms']
            if mode.startswith('native-'):
                row['first_ms'] = trial['first_ms']
        ref, hyp = words(target, version), words(text, version)
        row['alignment'] = alignment(ref, hyp)
        total.update(row['alignment'])
        row['character_edits'] = bench.edits(target, text)
        edits += row['character_edits']
        exact += int(text == target)
        if v1_slots and key in SLOTS:
            details[key] = detail(key, ref, hyp, text)
    attempts = len(targets) - counts['unattempted']
    success = counts['ok']
    summary = dict(planned=len(targets), attempts=attempts, successes=success,
                   errors=counts['error'], timeouts=counts['timeout'],
                   unattempted=counts['unattempted'], exact=exact,
                   exact_per_attempt=exact / attempts if attempts else None,
                   character_edits_on_success=edits if success else None,
                   alignment_on_success=dict(total) if success else None,
                   wer_on_success=total['errors'] / total['reference_words'] if total['reference_words'] else None,
                   details=details)
    return dict(app=info, summary=summary, trials=rows)


def diagnose(raw, version=VERSION):
    if version not in VERSIONS:
        raise ValueError('unknown diagnostics version')
    report = reports.loads(raw)
    targets = {r['id']: r['target'] for r in bench.corpus()}
    reports.validate(report, 'v1', bench.MANIFEST, targets)
    mode = report['mode']
    apps = [score_app(entry, targets, mode, version) for entry in report['reports']]
    result = dict(diagnostics=version, protocol='v1', manifest=bench.MANIFEST,
                validator_sha256=hashlib.sha256(Path(reports.__file__).read_bytes()).hexdigest(),
                input_sha256=hashlib.sha256(raw).hexdigest(),
                scorer_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                local_bench_sha256=hashlib.sha256(Path(bench.__file__).read_bytes()).hexdigest(),
                unicode_version=unicodedata.unidata_version,
                platform=report['platform'], mode=mode, reports=apps,
                complete=all(a['summary']['successes'] == len(targets) for a in apps))
    if mode == 'native-key-event' and report.get('warmup') == 'detail-v1/en-us-invite-0':
        result['warmup'] = report['warmup']
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    parser.add_argument('--scorer', choices=VERSIONS, default=VERSION)
    args = parser.parse_args()
    try:
        result = diagnose(args.report.read_bytes(), args.scorer)
    except (KeyError, TypeError, ValueError, OSError, OverflowError) as exc:
        parser.error(f'invalid report or corpus ({exc})')
    print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))
    raise SystemExit(0 if result['complete'] else 1)
