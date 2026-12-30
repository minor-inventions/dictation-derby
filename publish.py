"""Prepare reviewed personal speech for a public PR. Never runs Git or uploads."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import tempfile

import audit
import human
import scenarios
import suite

LICENSES = ('CC-BY-4.0', 'CC0-1.0')
PERSONAL_FIELDS = {'audio', 'id', 'target', 'speaker', 'category', 'sha256',
                   'source', 'scenario_id', 'scenario_sha256', 'split'}
PUBLIC_FIELDS = PERSONAL_FIELDS | {'contribution', 'attribution', 'license'}


def _handle(value):
    if (not isinstance(value, str) or not 1 <= len(value) <= 39
            or not re.fullmatch('[a-z][a-z0-9]*(?:-[a-z0-9]+)*', value)):
        raise ValueError('Use a short public handle starting with a letter (a–z, digits, hyphens).')


def _json(data):
    return (json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + '\n').encode()


def _declaration(name, handle, license_id, manifest):
    return dict(schema='derby-contribution-v1', name=name, attribution=handle, license=license_id,
                consent=True, rights=True, reviewed=True, manifest_sha256=manifest)


def validate(directory):
    """Validate one submitted directory, including flags, exact files and audio."""
    import registry
    directory = Path(directory)
    registry.check_name(directory.name)
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError('Expected a regular contribution directory.')
    corpus = suite.load('human-v1', directory)
    expected = {'manifest.json', 'manifest.sha256', 'contribution.json'}
    expected.update(row['audio'] for row in corpus.rows)
    if {p.name for p in directory.iterdir()} != expected:
        raise ValueError('Unexpected or missing contribution files.')
    handle, license_id = (corpus.rows[0].get(k) for k in ('attribution', 'license'))
    _handle(handle)
    if license_id not in LICENSES:
        raise ValueError('Invalid contribution license.')
    declaration = _declaration(directory.name, handle, license_id, corpus.manifest)
    if (human._read(directory / 'contribution.json', 4096) != _json(declaration)
            or (directory / 'manifest.sha256').read_bytes() != (corpus.manifest + '\n').encode()
            or hashlib.sha256(_json(corpus.rows)).hexdigest() != corpus.manifest):
        raise ValueError('Invalid contribution declaration, consent or manifest. Regenerate with publish.')
    for i, row in enumerate(corpus.rows, 1):
        if (row.keys() != PUBLIC_FIELDS or row['source'] != 'community' or row['split'] != 'dev'
                or row['speaker'] != 'speaker-001' or row['id'] != f'clip-{i:03}'
                or row['contribution'] != directory.name or row['attribution'] != handle
                or row['license'] != license_id or row['target'] != corpus.scenarios[row['id']]['target']):
            raise ValueError('Expected a single contributor and unchanged scripted development prompts.')
    if not audit.check(corpus, corpus.rows, canonical=True)['passed']:
        raise ValueError('Contribution failed audio or reference checks.')
    return corpus


def _selected(corpus, ids):
    if corpus.context != dict(track='personal', split='dev') or any(
            row.keys() != PERSONAL_FIELDS or row['source'] != 'personal' for row in corpus.rows):
        raise ValueError('Use only clean personal development takes.')
    if ids is None:
        return corpus.rows
    by_id = {row['scenario_id']: row for row in corpus.rows}
    try:
        return [by_id[s['id']] for s in scenarios.select(ids=ids)]
    except KeyError as exc:
        raise ValueError('Choose scenario IDs recorded in the source suite.') from exc


def _cases(corpus, rows, args):
    for row in rows:
        metadata = dict(source='community', split='dev', scenario_id=row['scenario_id'],
                        scenario_sha256=scenarios.SHA256, contribution=args.name,
                        attribution=args.attribution, license=args.license)
        yield row['target'], 'self', row['category'], *audit.pcm(corpus, row), metadata


def _write(corpus, rows, args):
    import registry
    parent = suite.ROOT / 'community'
    if parent.is_symlink():
        raise ValueError('Refusing a linked community directory.')
    parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=parent) as tmp:
        staged = Path(tmp) / args.name
        staged.mkdir(mode=0o700)
        _, _, digest = human._stage(staged, _cases(corpus, rows, args))
        declaration = _declaration(args.name, args.attribution, args.license, digest)
        human._write(staged / 'contribution.json', _json(declaration))
        validate(staged)
        registry.available(args.name)
        staged.rename(parent / args.name)


def _prepare(args):
    import registry
    registry.available(args.name)
    if args.attribution is not None:
        _handle(args.attribution)
    corpus = suite.for_run('personal', args.human_dir)
    rows = _selected(corpus, args.ids)
    result = audit.check(corpus, rows)
    audit.display(result)
    if not result['passed']:
        raise ValueError('Resolve flagged takes or select a clean subset with --ids.')
    count = '1 take' if len(rows) == 1 else f'{len(rows)} takes'
    print(f'Public destination  community/{args.name}  ·  {count}')
    print('Your voice can identify you. Others can copy the audio and references or send them to providers.')
    if not args.attribution or not args.license:
        if args.write:
            raise ValueError('A public handle and license are required.')
        print('Preview only. Add --attribution and --license to review the public credit and terms.')
        return
    print(f'Public credit  {args.attribution}  ·  {args.license}')
    # Bind confirmation to the original bytes, selected rows, credit and terms.
    selection = [corpus.manifest, [r['id'] for r in rows], args.name, args.attribution, args.license]
    token = hashlib.sha256(_json(selection)).hexdigest()[:16]
    if not args.write:
        print('Preview only. Check every selected recording and reference privately. Read PUBLISH.md.')
        print(f'If you agree, repeat with --reviewed {token} --consent --accept-rights --write')
        return
    if args.reviewed != token or not args.consent or not args.accept_rights:
        raise ValueError('Preview this exact selection and confirm review, public consent and rights.')
    _write(corpus, rows, args)
    print('Prepared locally. Review the files before staging anything in Git. Nothing was uploaded.')


def main(argv=None):
    parser = argparse.ArgumentParser(prog='derby publish', description=__doc__, allow_abbrev=False)
    parser.add_argument('suite', choices=['personal'])
    parser.add_argument('--name', required=True, help='new versioned suite name, e.g. river-v1')
    parser.add_argument('--human-dir', type=Path, help='personal development suite directory')
    parser.add_argument('--ids', help='comma-separated scenario IDs to include, in order')
    parser.add_argument('--attribution', help='public contributor handle (1–39 characters)')
    parser.add_argument('--license', choices=LICENSES, help='terms for your contribution')
    parser.add_argument('--reviewed', metavar='TOKEN', help='confirm private review of every selected take')
    parser.add_argument('--consent', action='store_true', help='I consent to public release of my voice and text')
    parser.add_argument('--accept-rights', action='store_true', help='I have the rights to release under these terms')
    parser.add_argument('--write', action='store_true', help='prepare the public directory locally')
    args = parser.parse_args(argv)
    try:
        _prepare(args)
    except (OSError, RuntimeError, UnicodeError):
        parser.error('Check the source, destination and file permissions.')
    except ValueError as exc:
        parser.error(str(exc))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
