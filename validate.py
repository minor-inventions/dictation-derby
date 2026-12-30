"""Check a raw Derby report without opening an editor or running an adapter."""
import argparse
from pathlib import Path

import suite
import details
import reports


def check(raw, review=False, human_dir=None):
    report = reports.loads(raw)
    if isinstance(report, dict) and report.get('protocol') == 'detail-v1':
        if human_dir is not None:
            raise ValueError('--human-dir only applies to human-v1.')
        ids = [row['id'] for row in details.corpus()]
        reports.validate(report, 'detail-v1', details.MANIFEST, ids, review=review)
        planned = len(ids)
    else:
        corpus = suite.checked(report, human_dir, review=review)
        planned = len(corpus.rows) * report.get('repeats', 1)
    return all(len(entry['trials']) == planned and
               all(row['status'] == 'ok' for row in entry['trials'])
               for entry in report['reports'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    parser.add_argument('--review', action='store_true', help='require eligibility for timed review')
    parser.add_argument('--human-dir', type=Path, help='local human-v1 directory')
    args = parser.parse_args()
    try:
        complete = check(args.report.read_bytes(), args.review, args.human_dir)
    except (ValueError, OSError) as exc:
        parser.error(f'invalid report or corpus ({exc})')
    print('complete' if complete else 'incomplete')
    raise SystemExit(0 if complete else 1)
