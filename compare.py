"""Compare two single-adapter detail-v1 reports without emitting their text."""
import argparse
from collections import defaultdict
import json
from pathlib import Path

import details
from diagnostics import words


def analyze(raw):
    scored = details.diagnose(raw)
    if len(scored['reports']) != 1:
        raise ValueError('expected one adapter per file')
    summary = scored['reports'][0]['summary']
    states = summary['details']
    trials = json.loads(raw)['reports'][0]['trials']
    pairs = defaultdict(list)
    normalized = {}
    for row, trial in zip(details.corpus(), trials):
        if states[row['id']] in ('match', 'mismatch'):
            normalized[row['id']] = words(trial['text'])
            pairs[row['voice'], row['pair']].append((row['id'], normalized[row['id']]))
    collapsed = []
    for pair in pairs.values():
        if len(pair) == 2:
            (first, left), (second, right) = pair
            if left == right:
                collapsed.append([first, second])
    return dict(input_sha256=scored['input_sha256'], complete=scored['complete'],
                pairs_matched=summary['pairs_matched'], pairs_planned=summary['pairs_planned'],
                by_kind=summary['by_kind'], collapsed=collapsed, details=states), normalized


def compare(before, after):
    base, original = analyze(before)
    candidate, proposed = analyze(after)
    old, new = base['details'], candidate['details']
    changed = [key for key in old if old[key] != new[key]]
    return dict(protocol='detail-v1', manifest=details.MANIFEST,
                complete=base['complete'] and candidate['complete'],
                baseline=base, candidate=candidate,
                changed_mismatches=[k for k in old if old[k] == new[k] == 'mismatch'
                                    and original[k] != proposed[k]],
                lost=[k for k in changed if old[k] == 'match'],
                recovered=[k for k in changed if new[k] == 'match'],
                transitions=[dict(id=k, before=old[k], after=new[k]) for k in changed])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('baseline', type=Path)
    parser.add_argument('candidate', type=Path)
    args = parser.parse_args()
    try:
        output = compare(args.baseline.read_bytes(), args.candidate.read_bytes())
    except (KeyError, TypeError, ValueError, OSError, OverflowError, AttributeError):
        parser.error('expected two readable raw detail-v1 offline reports, one adapter each')
    print(json.dumps(output, indent=2, sort_keys=True))
    raise SystemExit(0 if output['complete'] else 1)
