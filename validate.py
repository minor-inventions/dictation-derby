"""Check a raw Derby report without opening an editor or running an adapter."""
import argparse
from pathlib import Path

import bench
import details
import reports


def check(raw, review=False):
    report = reports.loads(raw)
    if not isinstance(report, dict) or report.get('protocol') not in ('v1', 'detail-v1'):
        raise ValueError('expected protocol v1 or detail-v1')
    protocol = report['protocol']
    source = bench if protocol == 'v1' else details
    ids = [row['id'] for row in source.corpus()]
    reports.validate(report, protocol, source.MANIFEST, ids, review=review)
    return all(len(entry['trials']) == len(ids) and
               all(row['status'] == 'ok' for row in entry['trials'])
               for entry in report['reports'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    parser.add_argument('--review', action='store_true', help='require eligibility for timed review')
    args = parser.parse_args()
    try:
        complete = check(args.report.read_bytes(), args.review)
    except (ValueError, OSError) as exc:
        parser.error(f'invalid report or corpus ({exc})')
    print('complete' if complete else 'incomplete')
    raise SystemExit(0 if complete else 1)
