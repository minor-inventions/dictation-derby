"""Render scripted development prompts into a private, replayable Derby suite."""
import argparse
from contextlib import contextmanager
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import sys
import tempfile
import wave

import human
import providers
import registry
import scenarios
import suite


def _spoken(scenario):
    # A correction or formatting instruction can be very different from its target.
    match = re.fullmatch('Say “(.+)”', scenario['prompt'])
    if not match or not scenario['target'] or scenario['split'] != 'dev':
        raise ValueError('Generation requires scripted development scenarios.')
    return match[1]


def _metadata(scenario, provider, model, voice, speed):
    request = dict(generator='tts-v1', provider=provider, model=model, voice=voice, speed=speed,
                   input_sha256=hashlib.sha256(_spoken(scenario).encode()).hexdigest())
    key = hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()
    return dict(request, request_sha256=key, source='generated', scenario_id=scenario['id'],
                scenario_sha256=scenarios.SHA256, split='dev')


def validate_rows(rows):
    """Verify the voice × prompt design without needing credentials or installed models."""
    library = {r['id']: r for r in scenarios.select()}
    first = rows[0]
    provider, model, speed = (first.get(k) for k in ('provider', 'model', 'speed'))
    if (not isinstance(provider, str) or provider not in providers.DEFAULTS
            or not isinstance(model, str) or not re.fullmatch(r'[a-zA-Z0-9._/-]{1,128}', model)
            or type(speed) is not float or not 0.7 <= speed <= 1.2):
        raise ValueError('Invalid generated suite settings.')
    selected, voices = {}, {}
    for i, row in enumerate(rows, 1):
        key, voice = row.get('scenario_id'), row.get('voice')
        if (not isinstance(key, str) or key not in library or not isinstance(voice, str)
                or not re.fullmatch(r'[a-zA-Z0-9_-]{1,128}', voice)):
            raise ValueError('Unknown generated scenario or voice.')
        scenario = library[key]
        metadata = _metadata(scenario, provider, model, voice, speed)
        voice_keys = voices.setdefault(voice, [])
        if (row['id'] != f'clip-{i:03}' or row['speaker'] != f'speaker-{len(voices):03}'
                or voice != next(reversed(voices)) or key in voice_keys
                or row['category'] != scenario['category'] or row['target'] != scenario['target']
                or type(row.get('speed')) is not float
                or any(row.get(k) != v for k, v in metadata.items())):
            raise ValueError('Changed generated prompts, voices or synthesis settings.')
        voice_keys.append(key)
        selected[row['id']] = scenario
    expected = next(iter(voices.values()))
    if any(keys != expected for keys in voices.values()):
        raise ValueError('Every generated voice must use the same ordered prompts.')
    return selected


def validate(directory):
    corpus = suite.load('human-v1', directory)
    if corpus.context.get('track') != 'generated' or 'condition' in corpus.context:
        raise ValueError('Expected a clean generated suite.')
    return corpus


def _plan(args):
    provider = args.provider
    defaults = providers.DEFAULTS[provider]
    model = args.model if args.model is not None else defaults['model']
    if args.voices is not None and not 1 <= args.voices <= len(defaults['voices']):
        raise ValueError(f"Choose 1–{len(defaults['voices'])} default voices or use --voice.")
    voices = args.voice or defaults['voices'][:args.voices or 1]
    if not voices or len(set(voices)) != len(voices):
        raise ValueError('Choose distinct voices.')
    prompts = scenarios.select(category=None if args.scenarios == 'all' else args.scenarios, ids=args.ids)
    scripted = [p for p in prompts if p['target']]
    if not scripted or (args.ids and scripted != prompts):
        raise ValueError('Choose scripted development prompts with intended text.')
    if len(scripted) * len(voices) > 256:
        raise ValueError('Choose fewer voices or scenarios. Suites support up to 256 clips.')
    if not math.isfinite(args.speed):
        raise ValueError('Expected a finite speed.')
    for voice in voices:
        providers.validate(provider, model, voice, args.speed)
    return [(p, _metadata(p, provider, model, v, args.speed)) for v in voices for p in scripted]


def _decode(raw):
    if not isinstance(raw, bytes) or len(raw) > 12 * 1024 * 1024:
        raise ValueError('Expected a bounded WAV response.')
    try:
        rate, samples = human._pcm(raw)
    except (EOFError, wave.Error, ValueError) as exc:
        raise ValueError('Expected a complete mono PCM16 response.') from exc
    if not samples.strip(b'\0'):
        raise ValueError('Received silent audio.')
    return rate, samples


def _cached(entry):
    if entry.is_symlink() or (entry.exists() and not entry.is_dir()):
        raise ValueError('Invalid synthesis cache entry.')
    if not entry.exists():
        return None
    files = list(entry.iterdir())
    if len(files) != 1:
        raise ValueError('Incomplete synthesis cache entry.')
    raw = human._read(files[0], 12 * 1024 * 1024)
    if files[0].name != hashlib.sha256(entry.name.encode() + raw).hexdigest() + '.wav':
        raise ValueError('Changed synthesis cache audio. Review it before retrying.')
    return _decode(raw)


def _render(entry, scenario, meta):
    raw = providers.synthesize(meta['provider'], meta['model'], meta['voice'],
                               _spoken(scenario), speed=meta['speed'])
    rate, samples = _decode(raw)
    # Keep only audio. A provider WAV can also carry tags or other metadata.
    buf = io.BytesIO()
    with wave.open(buf, 'wb') as f:
        f.setparams((1, 2, rate, 0, 'NONE', 'not compressed'))
        f.writeframes(samples)
    clean = buf.getvalue()
    with tempfile.TemporaryDirectory(dir=entry.parent) as scratch:
        staged = Path(scratch) / 'clip'
        staged.mkdir(mode=0o700)
        digest = hashlib.sha256(entry.name.encode() + clean).hexdigest()
        human._write(staged / (digest + '.wav'), clean)
        staged.rename(entry)
    return rate, samples


@contextmanager
def _exclusive(cache):
    """Prevent concurrent commands in one checkout from buying the same clip."""
    import fcntl
    fd = os.open(cache, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError('Another generation is in progress.') from exc
        yield
    finally:
        os.close(fd)


def _preview(args, jobs, cache):
    pending = {m['request_sha256'] for _, m in jobs if _cached(cache / m['request_sha256']) is None}
    chars = sum(len(_spoken(p)) for p, m in jobs if m['request_sha256'] in pending)
    voices = len({m['voice'] for _, m in jobs})
    print(f"{args.provider} · {jobs[0][1]['model']} · {voices} voices · {args.speed:g}× speed")
    print(f"{len(jobs)} clips · {len(jobs) - len(pending)} cached · "
          f"{len(pending)} new requests · {chars} input characters", flush=True)
    if args.price_per_1k is not None:
        estimate = chars * args.price_per_1k / 1000
        if args.price_per_1k <= 0 or not math.isfinite(estimate):
            raise ValueError('Use a positive USD estimate per 1,000 input characters.')
        print(f'Estimated USD {estimate:.6f} at your supplied rate.')
    if args.provider != 'local' and pending:
        print('Synthesis sends scripted text and voice settings. Provider billing may vary. '
              'Character limits do not cap the invoice.', flush=True)
        if not args.confirm_spend or args.max_chars is None:
            if not args.dry_run and (args.confirm_spend or args.max_chars is not None):
                raise ValueError('Paid generation requires both --confirm-spend and --max-chars.')
            print('Preview only. To generate, add --confirm-spend and --max-chars N.')
            return
    if args.max_chars is not None and chars > args.max_chars:
        raise ValueError('New requests exceed --max-chars. No requests sent.')
    if args.dry_run:
        print('Preview only. No requests sent.')
        return
    return pending


def _generate(args):
    registry.available(args.output)
    jobs = _plan(args)
    results = suite.ROOT / 'results'
    cache = results / 'tts-cache-v1'
    dest = registry.locations()['generated'] / args.output
    for folder in (results, cache, dest.parent):
        if folder.is_symlink() or (folder.exists() and not folder.is_dir()):
            raise ValueError('Expected real directories under results/.')
    pending = _preview(args, jobs, cache)
    if pending is None:
        return

    def rows():
        for scenario, meta in jobs:
            key = meta['request_sha256']
            entry = cache / key
            pcm = _cached(entry)
            if pcm is None:
                # Do not pay for a cache hit that disappeared since preview.
                if key not in pending:
                    raise ValueError('Cache changed during generation. Preview again.')
                pending.remove(key)
                pcm = _render(entry, scenario, meta)
            yield scenario['target'], meta['voice'], scenario['category'], *pcm, meta

    for folder in (results, cache, dest.parent):
        folder.mkdir(mode=0o700, exist_ok=True)
    with _exclusive(cache), tempfile.TemporaryDirectory(dir=results) as scratch:
        registry.available(args.output)
        staged = Path(scratch) / 'suite'
        staged.mkdir(mode=0o700)
        count, voices, digest = human._stage(staged, rows())
        validate(staged)
        registry.available(args.output)
        staged.rename(dest)
    print(f'Saved {count} generated clips from {voices} voices in {dest}.')
    print(f'Manifest SHA-256  {digest}')
    print('Review the audio before benchmarking. Keep the suite private.')


def main(argv=None):
    parser = argparse.ArgumentParser(prog='derby generate', description=__doc__, allow_abbrev=False)
    parser.add_argument('--provider', choices=providers.DEFAULTS, required=True)
    parser.add_argument('--model', help='override the default provider model')
    parser.add_argument('--speed', type=float, default=1.0, help='provider speech rate (default 1.0)')
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument('--voices', type=int, help='number of default voices (default one)')
    selection.add_argument('--voice', action='append', help='specific voice ID, repeat for multiple voices')
    parser.add_argument('--scenarios', default='all', help='category such as developer (default all scripted)')
    parser.add_argument('--ids', help='comma-separated scripted dev scenario IDs in desired order')
    parser.add_argument('--output', required=True, help='new versioned suite name, e.g. samples-v1')
    parser.add_argument('--dry-run', action='store_true', help='preview only, never synthesize')
    parser.add_argument('--price-per-1k', type=float, help='your estimated USD per 1,000 input characters')
    parser.add_argument('--confirm-spend', action='store_true', help='authorize paid requests within --max-chars')
    parser.add_argument('--max-chars', type=int, help='hard limit on uncached input characters for this run')
    args, extra = parser.parse_known_args(argv)
    if extra:
        # Never echo unexpected arguments such as a pasted --api-key.
        parser.error('Unknown option. Use ./derby providers add to configure credentials.')
    try:
        _generate(args)
    except KeyboardInterrupt:
        print('Generation interrupted. Completed clips remain cached.', file=sys.stderr)
        return 1
    except (OSError, UnicodeError, RuntimeError):
        parser.error('Cannot generate speech. Check provider setup and private output permissions.')
    except ValueError as exc:
        parser.error(str(exc))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
