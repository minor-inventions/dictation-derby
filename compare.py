"""Rescore and compare two raw Derby runs without exporting their text."""
import argparse
from collections import defaultdict
import json
from pathlib import Path

import comparison
import details
import reports
import diagnostics as diag


def analyze(raw, version):
    scored = details.diagnose(raw, version)
    if len(scored['reports']) != 1:
        raise ValueError('expected one adapter per file')
    summary = scored['reports'][0]['summary']
    states = summary['details']
    trials = json.loads(raw)['reports'][0]['trials']
    pairs = defaultdict(list)
    normalized = {}
    for row, trial in zip(details.corpus(), trials):
        if states[row['id']] in ('match', 'mismatch'):
            normalized[row['id']] = diag.words(trial['text'], version)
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


def compare(before, after, version=diag.VERSION):
    base, original = analyze(before, version)
    candidate, proposed = analyze(after, version)
    old, new = base['details'], candidate['details']
    changed = [key for key in old if old[key] != new[key]]
    return dict(diagnostics=version, protocol='detail-v1', manifest=details.MANIFEST,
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
    parser.add_argument('--scorer', choices=diag.VERSIONS, default=diag.VERSION)
    parser.add_argument('--baseline-app', help='exact app name in the baseline report')
    parser.add_argument('--candidate-app', help='exact app name in the candidate report')
    parser.add_argument('--human-dir', type=Path, help='local human-v1 directory for both runs')
    parser.add_argument('--noise-dir', type=Path, help='verify the candidate against a derived noise suite')
    output_format = parser.add_mutually_exclusive_group()
    output_format.add_argument('--json', action='store_true', help='emit structured per-trial comparisons')
    output_format.add_argument('--html', type=Path, metavar='FILE', help='save a new offline comparison page')
    args = parser.parse_args()
    try:
        before = args.baseline.read_bytes()
        after = args.candidate.read_bytes()
        # Preserve the original detail-v1 CLI for existing scripts. Explicit
        # selection or output format opts in to the general comparison format.
        data = reports.loads(before)
        legacy = (isinstance(data, dict) and data.get('protocol') == 'detail-v1'
                  and all(v is None for v in (args.baseline_app, args.candidate_app, args.human_dir, args.noise_dir))
                  and not args.json and args.html is None)
        if legacy:
            output = compare(before, after, args.scorer)
        else:
            output, entries = comparison.selected(before, after, args.baseline_app, args.candidate_app,
                                                  args.human_dir, args.scorer, args.noise_dir)
    except comparison.ComparisonError as exc:
        parser.error(str(exc))
    except (KeyError, TypeError, ValueError, OSError, OverflowError, AttributeError):
        parser.error('Expected two readable raw reports and their unchanged local corpora. '
                     'Check each input with ./derby validate.')
    if args.html is not None:
        import race_html
        try:
            race_html.save(args.html, race_html.comparison_page(output, entries))
        except OSError as exc:
            parser.error(f'Cannot write HTML report ({exc}). Choose a new writable path.')
    elif args.json or legacy:
        print(json.dumps(output, indent=2, sort_keys=True, allow_nan=False))
    else:
        print(comparison.render(output))
    raise SystemExit(0 if output['complete'] else 1)
