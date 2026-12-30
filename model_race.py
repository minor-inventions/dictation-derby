"""Race recognizers on identical WAVs without a microphone, playback or desktop control."""
import argparse
from datetime import datetime
import json
import math
import os
from pathlib import Path
import platform
import sys

import model_contract as contract
import provenance
import suite


def _options(argv):
    parser = argparse.ArgumentParser(prog='derby race-models', description=__doc__, allow_abbrev=False)
    parser.add_argument('--provider', choices=('livekit', 'local'), required=True)
    parser.add_argument('--models', required=True, help='comma-separated IDs, baseline first. LiveKit supports '
                        + ', '.join(contract.LIVEKIT_MODELS))
    parser.add_argument('--config', type=Path, help='trusted local model configuration')
    parser.add_argument('--suite', default='v1', help='benchmark from ./derby suites (default v1)')
    parser.add_argument('--human-dir', type=Path, help='custom human-v1 suite or noise variant')
    parser.add_argument('--allow-human-audio', action='store_true',
                        help='confirm permission to give these recordings to every selected model')
    parser.add_argument('--repeats', type=int, choices=range(1, suite.MAX_REPEATS + 1), default=1)
    parser.add_argument('--timeout', type=float, default=180, help='seconds for each full trial (default 180)')
    parser.add_argument('--usd-per-minute', action='append', default=[], metavar='MODEL=RATE',
                        help='estimated USD per audio minute, repeat per model')
    parser.add_argument('--dry-run', action='store_true', help='validate and preview without running a model')
    parser.add_argument('--confirm-spend', action='store_true', help='authorize sending audio to LiveKit')
    parser.add_argument('--max-audio-seconds', type=int, help='total input limit across all models and rounds')
    parser.add_argument('-o', '--output', type=Path, help='new private raw report')
    return parser.parse_args(argv)


def _select(args):
    names = [s.strip() for s in args.models.split(',')]
    if not 1 <= len(names) <= contract.MAX_MODELS or len(names) != len(set(names)):
        raise ValueError(f'Choose 1–{contract.MAX_MODELS} distinct models.')
    for name in names:
        contract.check_model(args.provider, name)
    if not contract.number(args.timeout, contract.MAX_TIMEOUT, 'timeout'):
        raise ValueError('Use a positive --timeout in seconds.')
    rates = {}
    for pair in args.usd_per_minute:
        name, _, value = pair.partition('=')
        if name not in names or name in rates:
            raise ValueError('Provide --usd-per-minute MODEL=RATE once per selected model.')
        try:
            rate = float(value)
        except ValueError:
            raise ValueError('Expected a numeric rate.') from None
        rates[name] = contract.number(rate, contract.MAX_RATE, 'USD per minute')
    if args.provider == 'local':
        import local_stt
        if args.config is None or args.confirm_spend:
            raise ValueError('Local models require --config and do not use --confirm-spend.')
        commands = local_stt.load(args.config)
        if any(name not in commands for name in names):
            raise ValueError('Selected model missing from --config.')
    else:
        if args.config is not None:
            raise ValueError('Only local models accept --config.')
        commands = None
    return names, rates, commands


def _authorize(args, corpus, names, rates):
    # A targeted retry may contain the same clip from several original rounds.
    durations = [corpus.durations[r['id']] for r in corpus.rows]
    seconds = math.fsum(durations) * args.repeats
    total = seconds * len(names)
    count = len(corpus.rows) * args.repeats * len(names)
    models = '1 model' if len(names) == 1 else f'{len(names)} models'
    trials = '1 trial' if count == 1 else f'{count} trials'
    print(f'{args.suite} · {args.provider} · {models} · {trials} · {total:.3f} total audio seconds')
    for name in names:
        estimate = f'USD {seconds * rates[name] / 60:.6f}' if name in rates else 'rate unknown'
        print(f'  {name} · {seconds:.3f} s · {estimate}')
    if args.max_audio_seconds is not None and args.max_audio_seconds < math.ceil(total):
        raise ValueError('Plan exceeds --max-audio-seconds. No trials started.')
    if corpus.protocol == 'human-v1':
        print('Check permission for every receiving model before adding --allow-human-audio.')
    if args.provider == 'livekit':
        print('LiveKit and its providers receive audio. Rates are estimates. '
              'The input limit cannot cap your invoice.')
        if not args.confirm_spend or args.max_audio_seconds is None:
            if not args.dry_run and (args.confirm_spend or args.max_audio_seconds is not None):
                raise ValueError('Use both --confirm-spend and --max-audio-seconds.')
            print(f'Preview only. To authorize, add --confirm-spend --max-audio-seconds {math.ceil(total)}.')
            return False
        if args.timeout <= max(durations):
            raise ValueError('Allow more time than the longest clip for streaming.')
    if args.dry_run:
        print('Preview only. No trials started.')
        return False
    if corpus.protocol == 'human-v1' and not args.allow_human_audio:
        raise ValueError('Models may transmit recordings. Confirm permission for all models '
                         'and providers with --allow-human-audio.')
    return True


def _adapter(args, commands):
    if commands is not None:
        import local_stt
        return lambda name, wav: local_stt.transcribe(commands[name], wav, timeout=args.timeout)
    import livekit_stt
    import providers
    livekit_stt.preflight()
    credentials = tuple(providers._credentials('livekit'))
    return lambda name, wav: livekit_stt.transcribe(name, wav, timeout=args.timeout, credentials=credentials)


def _report(args, corpus, names, rates):
    entries = [dict(app=dict(name=name, processing='cloud' if args.provider == 'livekit' else 'local',
                             usd_per_minute=rates.get(name)), trials=[]) for name in names]
    data = dict(protocol=corpus.protocol, manifest=corpus.manifest, mode='model-race',
                repeats=args.repeats, platform=platform.system(), runner='derby-model-1',
                model_race=dict(provider=args.provider, timeout_seconds=args.timeout),
                provenance=provenance.capture(__file__, {}), reports=entries)
    if args.suite not in suite.NAMES:
        data['personal_suite' if args.suite in suite.PERSONAL else 'named_suite'] = args.suite
    return data


def _run(data, corpus, recognize, *, retry_cases=None):
    entries = data['reports']
    for repeat in range(data['repeats']):
        for index, row in enumerate(corpus.rows):
            # Recheck the digest immediately before use. Share only the WAV bytes.
            wav = suite.audio(corpus, row)
            start = (index + repeat) % len(entries)
            for entry in entries[start:] + entries[:start]:
                name = entry['app']['name']
                if retry_cases is None:
                    number = repeat + 1
                    label = f"Round {number} · clip {index + 1}/{len(corpus.rows)}"
                else:
                    number = retry_cases[index]['repeat']
                    label = f"Retry round {number} · clip {retry_cases[index]['clip']}"
                print(f"{label} · {name}", flush=True)
                trial = dict(id=row['id'], repeat=number)
                try:
                    observation = recognize(name, wav)
                    contract.measurement(data['model_race']['provider'], observation,
                                         data['model_race']['timeout_seconds'])
                    trial.update(status='ok', **observation)
                except TimeoutError:
                    trial['status'] = 'timeout'
                except (ValueError, OSError):
                    # Never persist provider responses, command output or exception messages.
                    trial['status'] = 'error'
                entry['trials'].append(trial)
                if trial['status'] != 'ok':
                    print(f"  {trial['status']} · no retry", file=sys.stderr)


def main(argv=None):
    args = _options(argv)
    try:
        names, rates, commands = _select(args)
        corpus = suite.with_durations(suite.for_run(args.suite, args.human_dir))
        if not _authorize(args, corpus, names, rates):
            return 0
        stamp = datetime.now().strftime('%Y%m%d-%H%M%S-%f')
        path = args.output or suite.ROOT / 'results' / f'derby-{stamp}.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        # Reserve the file before any paid trial. Keep a valid prefix on cancellation.
        with open(path, 'xb', opener=lambda p, flags: os.open(p, flags, 0o600)) as out:
            try:
                recognize = _adapter(args, commands)
                data = _report(args, corpus, names, rates)
                try:
                    _run(data, corpus, recognize)
                finally:
                    if any(e['trials'] for e in data['reports']):
                        raw = (json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + '\n').encode()
                        out.write(raw)
                        out.flush()
                        print(f'Saved {path}', file=sys.stderr)
            finally:
                if not out.tell():
                    path.unlink(missing_ok=True)
        import derby_cli
        return derby_cli.summarize(raw, human_dir=args.human_dir)
    except KeyboardInterrupt:
        print('Cancelled. Check any provider usage before retrying.', file=sys.stderr)
        return 130
    except (ValueError, OSError) as exc:
        print(f'Derby: {exc}', file=sys.stderr)
        return 2
