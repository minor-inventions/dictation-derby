"""Discover named datasets and combine reviewed contributions for local races."""
import argparse
import hashlib
import json
import re
import sys
import tempfile
from pathlib import Path

import human
import suite


def check_name(name):
    if (not isinstance(name, str) or len(name) > 64
            or not re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*-v[1-9][0-9]*', name)
            or name in (*suite.NAMES, *suite.PERSONAL, 'detail-v1', 'read-v1')):
        raise ValueError('Use a unique lowercase versioned name such as team-v1 (up to 64 characters).')


def locations():
    return {'community': suite.ROOT / 'community',
            'generated': suite.ROOT / 'results/generated',
            'collection': suite.ROOT / 'results/collections'}


def _matches(name):
    check_name(name)
    found = []
    for kind, parent in locations().items():
        path = parent / name
        if parent.is_symlink() or parent.parent.is_symlink() or path.is_symlink():
            raise ValueError('Suite directories cannot be symlinks.')
        if path.exists():
            found.append((kind, path))
    return found


def available(name):
    if _matches(name):
        raise ValueError('Suite already exists. Choose a new version.')


def resolve(name):
    found = _matches(name)
    if len(found) != 1:
        raise ValueError('Missing or ambiguous suite. Check ./derby suites.')
    kind, path = found[0]
    if kind == 'generated':
        import generate
        return generate.validate(path)
    if kind == 'community':
        import publish
        return publish.validate(path)
    corpus = suite.load('human-v1', path)
    if corpus.context.get('track') != 'community':
        raise ValueError('Expected a community collection.')
    names = list(dict.fromkeys(row['contribution'] for row in corpus.rows))
    sources = _sources(names)
    expected = list(_combined(sources))
    if corpus.rows != expected:
        raise ValueError('Collection has changed. Restore its original contributions.')
    return corpus


def _sources(names):
    import publish
    if len(set(names)) != len(names) or not 2 <= len(names) <= 256:
        raise ValueError('Choose at least two distinct contributions.')
    sources, seen, speakers = [], set(), set()
    total = 0
    for name in names:
        if _matches(name) != [('community', locations()['community'] / name)]:
            raise ValueError('Only reviewed community contributions can be combined.')
        corpus = publish.validate(locations()['community'] / name)
        attribution = corpus.rows[0]['attribution'].casefold()
        if attribution in speakers:
            raise ValueError('Use one contribution per speaker.')
        speakers.add(attribution)
        for row in corpus.rows:
            if row['sha256'] in seen:
                raise ValueError('Duplicate audio in collection.')
            seen.add(row['sha256'])
            total += (corpus.directory / row['audio']).stat().st_size
            if total > human.MAX_BYTES:
                raise ValueError('Collections support at most 300 MiB of audio.')
        if len(seen) > 256:
            raise ValueError('Collections support at most 256 clips.')
        sources.append(corpus)
    return sources


def _combined(sources):
    i = 0
    for number, source in enumerate(sources, 1):
        for row in source.rows:
            i += 1
            key = f'clip-{i:03}'
            yield dict(row, id=key, audio=key + '.wav', speaker=f'speaker-{number:03}',
                       source_manifest=source.manifest)


def compose(name, names):
    available(name)
    sources = _sources(names)
    destination = locations()['collection'] / name
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    rows = list(_combined(sources))
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        stage = Path(tmp)
        original = (s.directory / r['audio'] for s in sources for r in s.rows)
        total = 0
        for row, path in zip(rows, original):
            data = human._read(path, 12 * 1024 * 1024)
            total += len(data)
            if total > human.MAX_BYTES or hashlib.sha256(data).hexdigest() != row['sha256']:
                raise ValueError('Collection exceeds 300 MiB or source changed.')
            human._write(stage / row['audio'], data)
        data = (json.dumps(rows, sort_keys=True, indent=2, ensure_ascii=False) + '\n').encode()
        human._write(stage / 'manifest.json', data)
        human._write(stage / 'manifest.sha256', (hashlib.sha256(data).hexdigest() + '\n').encode())
        suite.load('human-v1', stage)
        available(name)
        stage.rename(destination)
    return destination


def catalog(community_only=False):
    items = []
    if not community_only:
        for name in (*suite.NAMES, *suite.PERSONAL):
            if name in ('v1', 'developer-v1') or (suite.ROOT / 'results' / name).exists():
                items.append((name, suite.for_run(name)))
    for kind, parent in locations().items():
        if community_only and kind != 'community':
            continue
        if parent.is_symlink() or parent.parent.is_symlink():
            raise ValueError('Suite directories cannot be symlinks.')
        if parent.exists():
            for path in sorted(parent.iterdir()):
                items.append((path.name, resolve(path.name)))
    for name, corpus in items:
        track = corpus.context.get('track', 'human' if corpus.protocol == 'human-v1' else 'synthetic')
        yield dict(name=name, track=track, clips=len(corpus.rows),
                   speakers=len({r['speaker'] for r in corpus.rows}) if corpus.durations else None,
                   manifest=corpus.manifest)


def _count(n, unit):
    return f"{n} {unit}" + ('' if n == 1 else 's')


def main(argv=None):
    parser = argparse.ArgumentParser(prog='derby')
    commands = parser.add_subparsers(dest='command', required=True)
    show = commands.add_parser('suites', help='list and validate available benchmarks')
    show.add_argument('--json', action='store_true')
    show.add_argument('--community-only', action='store_true', help='audit public datasets only')
    combine = commands.add_parser('compose', help='combine community speakers locally')
    combine.add_argument('--name', required=True)
    combine.add_argument('contributions', nargs='+')
    args = parser.parse_args(argv)
    try:
        if args.command == 'compose':
            print(compose(args.name, args.contributions))
        else:
            items = list(catalog(args.community_only))
            if args.json:
                print(json.dumps(items, indent=2))
            else:
                for item in items:
                    parts = [item['name'], item['track'], _count(item['clips'], 'clip')]
                    if item['speakers']:
                        unit = 'voice' if item['track'] == 'generated' else 'speaker'
                        parts.append(_count(item['speakers'], unit))
                    print(' · '.join([*parts, item['manifest'][:12]]))
                if not items:
                    print('No community contributions installed.')
    except (ValueError, OSError) as exc:
        print(f'derby {args.command}: {exc}', file=sys.stderr)
        return 2
    return 0
