"""Check personal takes locally without playing audio or printing references."""
import argparse
import hashlib
import io
import json
import math
from pathlib import Path
import re
import wave

import conditions
import human
import suite

# A prompt to inspect the original locally. Never echo a match into a report.
_SENSITIVE = re.compile(
    r'@|https?://|(?:\d[ .()-]*){8}|\b(?:password|passcode|secret|api[ _-]?key)\b|'
    r'\b(?:sk-|ghp_|github_pat_)\w+', re.I)


def pcm(corpus, row):
    raw = human._read(corpus.directory / row['audio'], 12 * 1024 * 1024)
    if hashlib.sha256(raw).hexdigest() != row['sha256']:
        raise ValueError('Audio changed during review.')
    try:
        return human._pcm(raw)
    except (EOFError, wave.Error) as exc:
        raise ValueError('Expected complete PCM16 audio.') from exc


def _level(values):
    # 20 ms windows. Subtract DC so a stuck microphone still reads as silence.
    mean = sum(values) / len(values)
    power = sum(x*x for x in values) / len(values) - mean*mean
    return 10 * math.log10(max(1, power) / 32768**2)


def check(corpus, rows, *, canonical=False):
    """Inspect only selected takes. Report clip IDs and metrics, never private text."""
    clips, seen = [], set()
    for row in rows:
        issues = []
        rate, data = pcm(corpus, row)
        if canonical:
            # No private metadata chunks or trailing data in a submitted WAV.
            buf = io.BytesIO()
            with wave.open(buf, 'wb') as wav:
                wav.setparams((1, 2, rate, 0, 'NONE', 'not compressed'))
                wav.writeframes(data)
            if hashlib.sha256(buf.getvalue()).hexdigest() != row['sha256']:
                raise ValueError('Expected a metadata-free WAV from publish.')
        signal = conditions._samples(data)
        size = rate // 50
        levels = sorted(_level(signal[i:i + size]) for i in range(0, len(signal), size))
        quiet = levels[len(levels) // 10]
        loud = levels[len(levels) * 9 // 10]
        clipped = sum(abs(v) >= 32760 for v in signal) / len(signal)
        if len(levels) < 5 or levels[-5] < -50:
            issues.append('silent-or-too-short')
        if clipped >= .001:
            issues.append('clipping')
        if quiet > -42 and loud - quiet < 15:
            issues.append('possible-background-noise')
        key = hashlib.sha256(data).digest()
        if key in seen:
            issues.append('duplicate-audio')
        seen.add(key)
        scenario = corpus.scenarios[row['id']]
        if scenario['target'] is None or scenario['target'] != row['target']:
            issues.append('unverified-reference')
        if _SENSITIVE.search(row['target']):
            issues.append('possible-private-text')
        clips.append(dict(id=row['id'], scenario_id=scenario['id'], issues=issues,
                          seconds=round(len(signal) / rate, 3), quiet_dbfs=round(quiet, 1),
                          clipped_percent=round(100 * clipped, 3)))
    return dict(clips=clips, passed=all(not c['issues'] for c in clips))


def display(result):
    for c in result['clips']:
        status = ', '.join(c['issues']) or 'OK'
        print(f"{c['id']}  {c['scenario_id']}  {c['seconds']:.2f}s  "
              f"quiet {c['quiet_dbfs']:.1f} dBFS  clipped {c['clipped_percent']:.3f}%  {status}")
    print('Listen to every take privately. These checks cannot verify speech, privacy or consent.')


def main(argv=None):
    parser = argparse.ArgumentParser(prog='derby audit', description=__doc__)
    parser.add_argument('suite', choices=suite.PERSONAL)
    parser.add_argument('--human-dir', type=Path, help='personal recording directory')
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args(argv)
    try:
        corpus = suite.for_run(args.suite, args.human_dir)
        result = check(corpus, corpus.rows)
    except (OSError, ValueError, RuntimeError):
        parser.error('Check manifest and audio integrity, split, scenario IDs and nonblank references.')
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        display(result)
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
