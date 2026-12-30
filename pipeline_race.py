"""Compare cleanup models and prompts on identical, reference-free drafts."""
import argparse
from contextlib import contextmanager
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import platform
import sys
import time

import cleanup_adapters
import cleanup_prompts
import model_contract as stt
import model_race
import pipeline_contract as contract
import provenance
import reports
import suite


def _options(argv):
    p = argparse.ArgumentParser(prog='derby ' + argv[0], description=__doc__, allow_abbrev=False)
    if argv[0] == 'race-cleanup':
        p.add_argument('--input', type=Path, required=True, help='raw race-models JSON')
        p.add_argument('--sources', help='comma-separated recognizers to replay (default all)')
    else:
        p.add_argument('--stt-provider', choices=('local', 'livekit'), required=True)
        p.add_argument('--stt-models', required=True, help='comma-separated recognizer IDs')
        p.add_argument('--stt-config', type=Path, help='trusted local recognizer commands')
        p.add_argument('--stt-timeout', type=float, default=180)
        p.add_argument('--suite', default='v1')
        p.add_argument('--repeats', type=int, choices=range(1, suite.MAX_REPEATS + 1), default=1)
        p.add_argument('--usd-per-minute', action='append', default=[], metavar='STT_MODEL=RATE')
        p.add_argument('--allow-human-audio', action='store_true')
        p.add_argument('--max-audio-seconds', type=int, help='total across all recognizers and rounds')
    p.add_argument('--human-dir', type=Path)
    p.add_argument('--provider', choices=('builtin', 'local', 'livekit'), required=True,
                   help='cleanup provider. builtin runs a small offline rule set')
    p.add_argument('--models', help='comma-separated cleanup models. LiveKit supports '
                   + ', '.join(cleanup_adapters.LIVEKIT_MODELS) + ' (default first)')
    p.add_argument('--config', type=Path, help='trusted local cleanup commands')
    p.add_argument('--prompts', help='comma-separated conservative,balanced,aggressive (default balanced)')
    p.add_argument('--prompt-file', action='append', default=[], metavar='NAME=FILE',
                   help='additional UTF-8 cleanup instructions. Replaces default when used alone')
    p.add_argument('--timeout', type=float, default=60, help='seconds per cleanup call')
    p.add_argument('--token-rate', action='append', default=[], metavar='MODEL=IN,OUT',
                   help='estimated USD per million input and output tokens')
    p.add_argument('--dry-run', action='store_true', help='preview without keys or model calls')
    p.add_argument('--confirm-spend', action='store_true', help='authorize selected LiveKit stages')
    p.add_argument('--allow-transcripts', action='store_true', help='permit sending instructions and drafts to LiveKit')
    p.add_argument('--max-chars', type=int, help='total prompt and draft characters across cleanup requests')
    p.add_argument('-o', '--output', type=Path, help='new raw report. Full races also save a .stt.json sibling')
    return p.parse_args(argv[1:])


def _names(value):
    names = [s.strip() for s in value.split(',')]
    if not 1 <= len(names) <= stt.MAX_MODELS or len(names) != len(set(names)):
        raise ValueError(f'Choose 1–{stt.MAX_MODELS} distinct models per stage.')
    return names


def _select(args):
    default = {'livekit': cleanup_adapters.LIVEKIT_MODELS[0], 'builtin': cleanup_prompts.RULES}
    if args.provider == 'local' and (not args.models or not args.config):
        raise ValueError('Local cleanup requires --models and --config.')
    if args.provider != 'local' and args.config:
        raise ValueError('Only local cleanup accepts --config.')
    models = _names(args.models if args.models is not None else default[args.provider])
    commands = cleanup_adapters.load(args.config) if args.config else {}
    for name in models:
        contract.check_model(args.provider, name)
        if args.provider == 'local' and name not in commands:
            raise ValueError('Cleanup model missing from --config.')
    if not stt.number(args.timeout, stt.MAX_TIMEOUT, 'cleanup timeout'):
        raise ValueError('Use a positive --timeout.')
    prompts = cleanup_prompts.select(args.prompts, args.prompt_file, args.provider == 'builtin')
    rates = {}
    for item in args.token_rate:
        name, _, pair = item.partition('=')
        try:
            price_in, price_out = map(float, pair.split(','))
        except ValueError:
            raise ValueError('Expected --token-rate MODEL=IN,OUT.') from None
        if name not in models or name in rates or args.provider == 'builtin':
            raise ValueError('Specify rates once per selected local or LiveKit cleanup model.')
        rates[name] = tuple(stt.number(v, stt.MAX_RATE, 'token rate') for v in (price_in, price_out))
    if args.provider == 'builtin':
        rates[cleanup_prompts.RULES] = (0, 0)
    return models, commands, prompts, rates


def _replay(args):
    raw = args.input.read_bytes()
    data = reports.loads(raw)
    if not isinstance(data, dict) or data.get('mode') != 'model-race':
        raise ValueError('Replay requires raw race-models JSON.')
    corpus = suite.checked(data, args.human_dir)
    entries = {e['app']['name']: e for e in data['reports']}
    selected = _names(args.sources) if args.sources is not None else list(entries)
    if not entries.keys() >= set(selected):
        raise ValueError('Unknown recognizer in --sources.')
    data['reports'] = [entries[name] for name in selected]
    if any(len(e['trials']) != len(corpus.rows) * data['repeats'] for e in data['reports']):
        raise ValueError('Replay requires every selected recognition round. Errors and timeouts are allowed.')
    return raw, data, corpus


def _plan(entries, prompts, models):
    drafts = [t['text'] for e in entries for t in e['trials'] if t['status'] == 'ok']
    count = len(drafts) * len(prompts) * len(models)
    chars = (sum(map(len, drafts)) * len(prompts) + sum(map(len, prompts.values())) * len(drafts)) * len(models)
    return count, chars


def _authorize(args, count, chars, full, cloud_stt):
    calls = '1 call' if count == 1 else f'{count} calls'
    print(f'Cleanup · {args.provider} · {"up to " if full else ""}{calls} · '
          f'{chars} {"prompt characters plus pending drafts" if full else "total input characters"}')
    if args.max_chars is not None and (args.max_chars <= 0 or args.max_chars < chars):
        raise ValueError('Plan exceeds --max-chars. No trials started.')
    if args.provider == 'livekit':
        print('LiveKit and its providers receive prompts and transcripts. Input limits cannot cap your invoice.')
        if not (args.confirm_spend and args.allow_transcripts and args.max_chars is not None):
            flags = 'Use --confirm-spend --allow-transcripts --max-chars N for LiveKit cleanup.'
            if not args.dry_run and (args.confirm_spend or args.allow_transcripts or args.max_chars is not None):
                raise ValueError(flags)
            print('Preview only. ' + flags)
            return False
    elif args.allow_transcripts or (args.confirm_spend and not cloud_stt):
        raise ValueError('Only LiveKit accepts cloud permissions.')
    if args.dry_run:
        print('Preview only. No cleanup trials started.')
        return False
    return True


def _adapter(args, commands, prompts):
    if args.provider == 'livekit':
        import providers
        cleanup_adapters.preflight()
        credentials = tuple(providers._credentials('livekit'))
        return lambda name, key, draft: cleanup_adapters.livekit(
            name, prompts[key], draft, credentials=credentials, timeout=args.timeout)
    if args.provider == 'local':
        return lambda name, key, draft: cleanup_adapters.local(
            commands[name], prompts[key], draft, timeout=args.timeout)

    def builtin(name, key, draft):
        start = time.monotonic()
        text = cleanup_prompts.rules(key, draft)
        return dict(text=text, cleanup_ms=(time.monotonic() - start) * 1000,
                    input_tokens=None, output_tokens=None)
    return builtin


def _report(args, data, raw, models, prompts, rates):
    source = data['model_race']
    meta = dict(kind='replay' if hasattr(args, 'input') else 'full', stt_provider=source['provider'],
                cleanup_provider=args.provider, stt_timeout_seconds=source['timeout_seconds'],
                timeout_seconds=args.timeout, source_sha256=hashlib.sha256(raw).hexdigest(), baselines={})
    result = {k: data[k] for k in ('protocol', 'manifest', 'repeats', 'personal_suite', 'named_suite') if k in data}
    result.update(mode='pipeline-race', platform=platform.system(), runner='derby-pipeline-1',
                  provenance=provenance.capture(__file__, {}), pipeline_race=meta, reports=[])
    for entry in data['reports']:
        name = entry['app']['name']
        trials = [{k: v for k, v in t.items() if k != 'judgment'} for t in entry['trials']]
        meta['baselines'][name] = contract.fingerprint(trials)
        variants = [(model, key) for model in models for key in prompts]
        for model, key in [(None, None), *variants]:
            price_in, price_out = rates.get(model, (None, None))
            spec = dict(source=name, model=model, prompt=key,
                        prompt_sha256=cleanup_prompts.digest(prompts[key]) if key else None,
                        usd_per_minute=entry['app']['usd_per_minute'],
                        input_usd_per_million=price_in, output_usd_per_million=price_out)
            app = contract.app(name, model, key, source['provider'], args.provider)
            result['reports'].append(dict(app=app, pipeline=spec, trials=[] if model else trials))
    return result


def _run(data, clean):
    entries = data['reports']
    sources = [e for e in entries if e['pipeline']['model'] is None]
    for source in sources:
        name = source['app']['name']
        candidates = [e for e in entries if e['pipeline']['source'] == name and e['pipeline']['model']]
        for i, trial in enumerate(source['trials']):
            offset = i % len(candidates)
            for entry in candidates[offset:] + candidates[:offset]:
                spec = entry['pipeline']
                row = {k: trial[k] for k in ('id', 'repeat', 'status')}
                if row['status'] == 'ok':
                    print(f"Draft {i + 1}/{len(source['trials'])} · {entry['app']['name']}", flush=True)
                    try:
                        result = clean(spec['model'], spec['prompt'], trial['text'])
                        contract.measurement(result, data['pipeline_race']['timeout_seconds'])
                        row.update(result)
                    except TimeoutError:
                        row['status'] = 'timeout'
                    except (ValueError, OSError):
                        row['status'] = 'error'
                    if row['status'] != 'ok':
                        print(f"  {row['status']} · no retry", file=sys.stderr)
                entry['trials'].append(row)


@contextmanager
def _reserve(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'xb', opener=lambda p, flags: os.open(p, flags, 0o600)) as stream:
        def save(data):
            raw = (json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2) + '\n').encode()
            stream.write(raw)
            stream.flush()
            print(f'Saved {path}', file=sys.stderr)
            return raw
        try:
            yield save
        finally:
            if not stream.tell():
                path.unlink(missing_ok=True)


def _race(args):
    models, commands, prompts, rates = _select(args)
    full = not hasattr(args, 'input')
    cloud_stt = full and args.stt_provider == 'livekit'
    if full:
        recognition = argparse.Namespace(**vars(args))
        recognition.provider, recognition.models = args.stt_provider, args.stt_models
        recognition.config, recognition.timeout = args.stt_config, args.stt_timeout
        recognition.confirm_spend = cloud_stt and args.confirm_spend
        names, stt_rates, stt_commands = model_race._select(recognition)
        corpus = suite.with_durations(suite.for_run(args.suite, args.human_dir))
        drafts = len(names) * len(corpus.rows) * args.repeats
        count = drafts * len(models) * len(prompts)
        chars = drafts * len(models) * sum(map(len, prompts.values()))
    else:
        raw, data, corpus = _replay(args)
        names = [e['app']['name'] for e in data['reports']]
        count, chars = _plan(data['reports'], prompts, models)
    if len(names) * len(prompts) * len(models) > contract.MAX_PIPELINES:
        raise ValueError(f'Choose at most {contract.MAX_PIPELINES} source × model × prompt combinations.')
    print('Sources · ' + ', '.join(names))
    print('Cleanup models · ' + ', '.join(models))
    print('Prompts · ' + ', '.join(prompts))
    allowed = _authorize(args, count, chars, full, cloud_stt)
    if full:
        recognition.dry_run = args.dry_run or not allowed
        allowed = model_race._authorize(recognition, corpus, names, stt_rates) and allowed
    if not allowed:
        return 0
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    path = args.output or suite.ROOT / 'results' / f'derby-{stamp}.json'
    with _reserve(path) as save:
        if full:
            with _reserve(path.with_suffix('.stt.json')) as checkpoint:
                clean = _adapter(args, commands, prompts)
                recognize = model_race._adapter(recognition, stt_commands)
                data = model_race._report(recognition, corpus, names, stt_rates)
                try:
                    model_race._run(data, corpus, recognize)
                finally:
                    if any(e['trials'] for e in data['reports']):
                        raw = checkpoint(data)
            count, chars = _plan(data['reports'], prompts, models)
            print(f'Cleanup · {count} calls · {chars} total input characters')
            if args.max_chars is not None and chars > args.max_chars:
                raise ValueError('Drafts exceed --max-chars. STT saved. No cleanup attempted. Replay with race-cleanup.')
        else:
            clean = _adapter(args, commands, prompts)
        result = _report(args, data, raw, models, prompts, rates)
        try:
            _run(result, clean)
        finally:
            output = save(result)
    import derby_cli
    return derby_cli.summarize(output, human_dir=args.human_dir)


def main(argv):
    args = _options(argv)
    try:
        return _race(args)
    except KeyboardInterrupt:
        print('Cancelled. Check any provider usage before retrying.', file=sys.stderr)
        return 130
    except (ValueError, OSError) as exc:
        print(f'Derby: {exc}', file=sys.stderr)
        return 2
