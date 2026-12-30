"""Create a private human-v1 variant with reproducible synthetic background noise."""
import argparse
from array import array
import hashlib
import io
import json
import math
from pathlib import Path
import re
import sys
import tempfile
import wave

import human

VERSION = 'noise-v1'
KINDS = ('white', 'rumble')
PEAK = 30000  # About 0.8 dB of PCM16 headroom.


def validate(rows):
    """Return the shared condition, or None for a clean suite."""
    if not any('condition' in row or 'mix_gain' in row for row in rows):
        return None
    first = rows[0].get('condition')
    for row in rows:
        spec = row.get('condition')
        gain = row.get('mix_gain', 1.0)
        if (type(gain) is not float or not 0 < gain <= 1
                or not isinstance(spec, dict) or spec != first
                or set(spec) != {'version', 'source_manifest', 'kind', 'snr_db', 'seed'}
                or spec['version'] != VERSION or spec['kind'] not in KINDS
                or not isinstance(spec['source_manifest'], str)
                or not re.fullmatch('[0-9a-f]{64}', spec['source_manifest'])
                or type(spec['snr_db']) is not int or not 0 <= spec['snr_db'] <= 40
                or type(spec['seed']) is not int or not 0 <= spec['seed'] < 2**32):
            raise ValueError('Expected a single valid noise-v1 condition across the corpus.')
    return first


def _samples(data):
    samples = array('h', data)
    if sys.byteorder == 'big':
        samples.byteswap()
    return samples


def _mix(samples, rate, key, spec):
    signal = _samples(samples)
    energy = sum(x*x for x in signal)
    if not energy:
        raise ValueError('Cannot set a signal-to-noise ratio for a silent recording.')
    # Use a stable per-clip stream. Changing SNR alone keeps the waveform fixed.
    stream = f"{VERSION}/{spec['seed']}/{key}".encode('ascii')
    noise = _samples(hashlib.shake_256(stream).digest(len(samples)))
    if spec['kind'] == 'rumble':
        # One-pole low-pass filter with an approximately 100 Hz cutoff.
        period = round(rate / (2 * math.pi * 100))
        state = 0
        for i, x in enumerate(noise):
            state += (x - state) // period
            noise[i] = state

    center = round(sum(noise) / len(noise))
    power = sum((x - center)**2 for x in noise)
    if not power:
        raise ValueError('Recording too short for reproducible background noise.')
    scale = math.sqrt(energy / power) * 10**(-spec['snr_db'] / 20)
    peak = max(abs(x + scale*(y - center)) for x, y in zip(signal, noise))
    gain = PEAK / max(PEAK, peak)
    # One common gain prevents clipping without changing the requested ratio.
    residual = 0
    for i, (x, y) in enumerate(zip(signal, noise)):
        sample = round(gain * (x + scale*(y - center)))
        signal[i] = sample
        residual += (sample - x*gain)**2
    if not residual or abs(10*math.log10(energy*gain*gain / residual) - spec['snr_db']) > 0.25:
        raise ValueError('Recording too quiet to reach the requested SNR in PCM16.')
    if sys.byteorder == 'big':
        signal.byteswap()
    return signal.tobytes(), gain


def _variants(corpus, spec):
    total = 0
    for row in corpus.rows:
        data = human._read(corpus.directory / row['audio'], 12 * 1024 * 1024)
        if hashlib.sha256(data).hexdigest() != row['sha256']:
            raise ValueError('Source audio changed while creating the variant.')
        try:
            rate, samples = human._pcm(data)
        except (EOFError, wave.Error) as exc:
            raise ValueError('Expected a complete PCM16 WAV.') from exc
        mixed, gain = _mix(samples, rate, row['id'], spec)
        buf = io.BytesIO()
        with wave.open(buf, 'wb') as f:
            f.setparams((1, 2, rate, 0, 'NONE', 'not compressed'))
            f.writeframes(mixed)
        wav = buf.getvalue()
        total += len(wav)
        if total > human.MAX_BYTES:
            raise ValueError('Noise variant exceeds 300 MiB.')
        yield dict(row, condition=spec, mix_gain=gain, sha256=hashlib.sha256(wav).hexdigest()), wav


def verify_pair(clean, noisy):
    """Rebuild expected WAV hashes and metadata for two suites verified by suite.load."""
    spec = validate(noisy.rows)
    if (clean.protocol != 'human-v1' or noisy.protocol != 'human-v1'
            or not spec or validate(clean.rows) or spec['source_manifest'] != clean.manifest
            or len(clean.rows) != len(noisy.rows)):
        raise ValueError('Expected the original clean corpus and its noise variant.')
    for (expected, _), actual in zip(_variants(clean, spec), noisy.rows):
        if actual != expected:
            raise ValueError('Noise variant differs from the expected audio or metadata.')
    return spec


def generate(source, output, snr_db, seed=0, kind='white'):
    import suite
    corpus = suite.load('human-v1', source)
    if validate(corpus.rows) is not None:
        raise ValueError('Choose the clean source. Noise variants cannot be stacked.')
    spec = dict(version=VERSION, source_manifest=corpus.manifest, kind=kind, snr_db=snr_db, seed=seed)
    validate([dict(condition=spec)])
    if output.is_symlink():
        raise ValueError('Choose a new directory, not a symlink.')
    dest = output.resolve()
    if dest.exists():
        raise ValueError('Output already exists. Choose a new directory.')
    if corpus.directory in dest.parents:
        raise ValueError('Choose an output outside the source directory.')
    if human.ROOT in dest.parents and human.ROOT / 'results' not in dest.parents:
        raise ValueError('Keep noise variants under results/ or outside this checkout.')
    dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        staged = Path(tmp) / 'variant'
        staged.mkdir(mode=0o700)
        rows = []
        for row, wav in _variants(corpus, spec):
            human._write(staged / row['audio'], wav)
            rows.append(row)
        raw = (json.dumps(rows, ensure_ascii=False, sort_keys=True, indent=2) + '\n').encode()
        if len(raw) > 16 * 1024 * 1024:
            raise ValueError('Variant manifest exceeds 16 MiB.')
        digest = hashlib.sha256(raw).hexdigest()
        human._write(staged / 'manifest.json', raw)
        human._write(staged / 'manifest.sha256', (digest + '\n').encode())
        if dest.is_symlink() or dest.exists():
            raise ValueError('Output already exists. Choose a new directory.')
        staged.rename(dest)
    return len(rows), digest


def main(argv=None):
    parser = argparse.ArgumentParser(prog='derby noise', description=__doc__)
    parser.add_argument('source', type=Path, help='clean human-v1 or personal suite directory')
    parser.add_argument('--output', required=True, type=Path, help='new private suite directory')
    parser.add_argument('--snr-db', required=True, type=int, help='whole-clip SNR in dB, integer 0–40')
    parser.add_argument('--seed', type=int, default=0, help='unsigned 32-bit seed (default 0)')
    parser.add_argument('--kind', choices=KINDS, default='white', help='noise spectrum (default white)')
    args = parser.parse_args(argv)
    if not 0 <= args.snr_db <= 40 or not 0 <= args.seed < 2**32:
        parser.error('Use 0–40 dB and an unsigned 32-bit seed.')
    try:
        count, digest = generate(args.source, args.output, args.snr_db, args.seed, args.kind)
    except (OSError, EOFError, wave.Error, UnicodeError):
        parser.error('Check source WAV format, output path and permissions.')
    except ValueError as exc:
        parser.error(str(exc))
    print(f'Created {count} private clips with {args.kind} noise at {args.snr_db} dB SNR.')
    print(f'Manifest SHA-256  {digest}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
