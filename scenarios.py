"""List personal dictation scenarios. This command never records or plays audio."""
import argparse
import hashlib
import json
from pathlib import Path

import reports

FILE = Path(__file__).resolve().with_name('scenarios-v1.json')
SHA256 = '4bb98fca0ca46262c622ea60a6725430a11877666176468c9d7219e4caa2932c'
SPLITS = ('dev', 'holdout')


def load():
    """Return fresh rows so a local edit cannot alter later evaluations."""
    raw = FILE.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SHA256:
        raise ValueError('Changed scenario library. Restore the original scenarios-v1.json.')
    return reports.loads(raw)


def select(split='dev', category=None, ids=None):
    """Return one partition, preserving requested order for explicit selections."""
    if split not in SPLITS:
        raise ValueError('Choose the dev or holdout split.')
    rows = [r for r in load() if r['split'] == split and
            (category is None or r['category'] == category)]
    if not rows:
        raise ValueError('Unknown scenario category.')
    if ids is None:
        return rows
    if isinstance(ids, str):
        ids = [key.strip() for key in ids.split(',')]
    index = {row['id']: row for row in rows}
    if not ids or any(not isinstance(key, str) or key not in index for key in ids):
        raise ValueError('Choose scenario IDs in the selected split and category.')
    if len(set(ids)) != len(ids):
        raise ValueError('Choose each scenario ID only once.')
    return [index[key] for key in ids]


def _prose(text):
    # Keep numbers, signs, units and internal punctuation intact.
    return ' '.join(text.casefold().replace('’', "'").split()).removesuffix('.')


def evaluate(scenario, target, text):
    """Recognize explicit corrections and reversals, abstaining on paraphrases."""
    check = scenario.get('critical')
    if not check:
        return None
    accepted = {_prose(s) for s in [scenario['target'], *check['aliases']]}
    if _prose(target) not in accepted:
        return 'review'
    observed = _prose(text)
    if observed in accepted:
        return 'match'
    if observed in {_prose(s) for s in check['reversals']}:
        return 'mismatch'
    return 'review'


def main(argv=None):
    parser = argparse.ArgumentParser(prog='derby scenarios', description=__doc__)
    parser.add_argument('--split', choices=SPLITS, default='dev',
                        help='show development prompts by default')
    parser.add_argument('--category', help='filter by category, e.g. developer or long-form')
    parser.add_argument('--ids', help='comma-separated scenario IDs in the desired order')
    parser.add_argument('--json', action='store_true', help='print the selected library rows as JSON')
    args = parser.parse_args(argv)
    try:
        rows = select(args.split, args.category, args.ids)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    if args.json:
        print(json.dumps(rows, indent=2))
    else:
        print(f"scenarios-v1 · {args.split} · {len(rows)} prompts")
        for row in rows:
            print(f"\n{row['id']}  {row['prompt']}")
            if row['target'] is not None:
                print('  Suggested text  ' + row['target'].replace('\n', '\n  '))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
