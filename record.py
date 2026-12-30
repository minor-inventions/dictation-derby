"""Build a private, single-speaker benchmark from guided takes or existing WAVs."""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile
import wave

import human
import reports
import scenarios

ROOT = Path(__file__).resolve().parent


class Cancelled(Exception):
    pass


def _build(scratch):
    binary = scratch / 'derby-record'
    try:
        subprocess.run(['swiftc', 'tools/record.swift', '-Xlinker', '-sectcreate', '-Xlinker',
                        '__TEXT', '-Xlinker', '__info_plist', '-Xlinker', 'tools/record.plist',
                        '-o', binary], cwd=ROOT, check=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        raise ValueError('Could not build the recorder. Check the Xcode Command Line Tools.') from exc
    return binary


def _take(binary, path):
    try:
        status = subprocess.run([binary, '--record', path], timeout=300).returncode
    except subprocess.TimeoutExpired as exc:
        raise ValueError('Recorder timed out.') from exc
    if status in (130, -2):
        raise Cancelled()
    if status:
        raise ValueError('Recorder failed. No takes saved.')


def _pcm(path):
    try:
        rate, samples = human._pcm(human._read(path, 12 * 1024 * 1024))
    except (wave.Error, EOFError) as exc:
        raise ValueError('Invalid or truncated WAV.') from exc
    if not samples.strip(b'\0'):
        raise ValueError('Silent recording. Check your input and try again.')
    return rate, samples


def _case(scenario, target, rate, samples):
    metadata = dict(source='personal', scenario_id=scenario['id'],
                    scenario_sha256=scenarios.SHA256, split=scenario['split'])
    return target, 'self', scenario['category'], rate, samples, metadata


def _existing(source, split):
    cases = reports.loads(human._read(source, 8 * 1024 * 1024))
    library = {s['id']: s for s in scenarios.select(split=split)}
    if not isinstance(cases, list) or not 1 <= len(cases) <= len(library):
        raise ValueError('Expected one JSON object per scenario in a nonempty array.')
    for i, row in enumerate(cases, 1):
        if not isinstance(row, dict) or row.keys() != {'scenario_id', 'audio', 'target'}:
            raise ValueError(f'Case {i} needs exactly scenario_id, audio and target.')
        key, name = row['scenario_id'], row['audio']
        if not isinstance(key, str) or key not in library:
            raise ValueError(f'Case {i} needs an unused scenario ID from the selected split.')
        if (not isinstance(name, str) or Path(name).name != name or '\\' in name
                or '\0' in name or not name.lower().endswith('.wav')):
            raise ValueError(f'Case {i} needs an adjacent WAV filename.')
        yield _case(library.pop(key), row['target'], *_pcm(source.parent / name))


def _choose(prompt, options):
    while True:
        choice = input(prompt + ' > ').strip().lower()
        if choice == 'cancel':
            raise Cancelled()
        if choice in options:
            return choice


def _edit():
    print('Enter the intended final text. Keep blank lines. Type a period alone to finish.')
    lines = []
    while True:
        line = input()
        if line == '.':
            break
        lines.append(line)
    target = '\n'.join(lines)
    if not target.strip() or '\0' in target or len(target) > 10000:
        print('Enter 1–10,000 characters of nonblank text.')
        return None
    return target


def _guided(selected, scratch):
    if sys.platform != 'darwin' or not all(stream.isatty() for stream in (sys.stdin, sys.stdout, sys.stderr)):
        raise ValueError('Use a macOS terminal for recording or --from-json for saved WAVs.')
    print('Use your own voice in a private space. Check the default microphone and output. '
          'Recordings stay local. Your intended text will appear in this terminal.')
    if input('Do you consent and have permission to record? Type yes to continue > ').strip().lower() != 'yes':
        raise Cancelled()
    binary = _build(scratch)
    path = scratch / 'take.wav'
    for index, scenario in enumerate(selected, 1):
        print(f"\n{index}/{len(selected)} · {scenario['id']}\n{scenario['prompt']}")
        while True:
            action = _choose('record / skip / finish / cancel', ('record', 'skip', 'finish'))
            if action == 'skip':
                break
            if action == 'finish':
                return
            _take(binary, path)
            try:
                rate, samples = _pcm(path)
            except ValueError:
                print('Empty, silent or invalid take. Check your microphone and try again.')
                path.unlink(missing_ok=True)
                continue
            print(f'{len(samples) / (2 * rate):.1f} seconds captured.')
            target = scenario['target']
            while True:
                if target is not None:
                    print(f'Intended final text\n{target}')
                else:
                    print('Choose edit to enter the intended final text.')
                action = _choose('edit / replay / keep / retake / skip / cancel',
                                 ('edit', 'replay', 'keep', 'retake', 'skip'))
                if action == 'edit':
                    target = _edit() or target
                elif action == 'replay':
                    subprocess.run(['/usr/bin/afplay', path], check=True, timeout=130)
                elif action == 'keep' and target is None:
                    print('A reference is required before keeping a take.')
                else:
                    break
            path.unlink()
            if action == 'retake':
                continue
            if action == 'keep':
                yield _case(scenario, target, rate, samples)
            break


def _selection(args):
    rows = scenarios.select(split=args.split, category=args.category, ids=args.ids)
    if args.count is not None and not 1 <= args.count <= len(rows):
        raise ValueError(f'Choose a count from 1 through {len(rows)} for this selection.')
    return rows if args.ids is not None else rows[:args.count or 5]


def _save(dest, args):
    if dest.is_symlink() or dest.exists():
        raise ValueError('Output already exists. Choose a new directory with --output.')
    resolved = dest.resolve()
    if (ROOT in resolved.parents or not args.output) and ROOT / 'results' not in resolved.parents:
        raise ValueError('Keep private recordings under results/ or outside this checkout.')
    selected = None if args.from_json else _selection(args)
    dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as scratch:
        scratch = Path(scratch).resolve()
        staged = scratch / 'suite'
        staged.mkdir(mode=0o700)
        rows = _existing(args.from_json, args.split) if args.from_json else _guided(selected, scratch)
        count, _, digest = human._stage(staged, rows)
        if not count:
            raise Cancelled()
        if not args.from_json:
            print(f'{count} accepted · {args.split} · {dest}')
            answer = input('Type save to keep this suite locally or anything else to discard > ')
            if answer.strip().lower() != 'save':
                raise Cancelled()
        if dest.is_symlink() or dest.exists():
            raise ValueError('Output already exists. Choose a new directory with --output.')
        staged.rename(dest)
    return count, digest


def main(argv=None):
    parser = argparse.ArgumentParser(prog='derby record', description=__doc__)
    parser.add_argument('--split', choices=['dev', 'holdout'], default='dev')
    parser.add_argument('--output', type=Path, help='new private suite directory')
    parser.add_argument('--category', help='choose prompts from one category')
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument('--count', type=int, help='number of prompts (default up to five)')
    selection.add_argument('--ids', help='comma-separated scenario IDs in speaking order')
    selection.add_argument('--from-json', type=Path, help='use existing WAVs and intended text without recording')
    parser.add_argument('--accept-rights', action='store_true', help='confirm rights and consent for --from-json')
    args = parser.parse_args(argv)
    if args.from_json and not args.accept_rights:
        parser.error('--from-json requires --accept-rights')
    if not args.from_json and args.accept_rights:
        parser.error('--accept-rights applies only to --from-json')
    if args.category is not None and (args.from_json or args.ids is not None):
        parser.error('--category cannot be combined with --from-json or --ids')
    name = 'personal' if args.split == 'dev' else 'personal-holdout'
    dest = args.output or ROOT / 'results' / name
    try:
        count, digest = _save(dest, args)
    except (Cancelled, KeyboardInterrupt, EOFError):
        print('Cancelled. No suite saved.', file=sys.stderr)
        return 1
    except (OSError, subprocess.SubprocessError, UnicodeError, RuntimeError) as exc:
        parser.error(f'Cannot prepare recordings ({type(exc).__name__}). Check WAVs and permissions.')
    except ValueError as exc:
        parser.error(str(exc))
    print(f'Saved {count} private takes · {name} · {dest}')
    print(f'Manifest SHA-256  {digest}')
    print('Keep recordings and references private. Check permissions separately before live playback.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
