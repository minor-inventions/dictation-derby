"""Retry only flagged observations. These diagnostics never enter release history."""
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import cleanup_prompts
import model_race
import pipeline_race
import reports
import study
import suite


def options(p):
    p.description = 'Diagnose flagged trials without replacing the original race or release decision.'
    p.add_argument('--only', choices=('failures', 'regressions', 'review', 'all'), default='all')
    p.add_argument('--provider', choices=('local', 'builtin', 'livekit'),
                   help='must match the selected stage. Omit for a plan only')
    p.add_argument('--config', type=Path, help='trusted local commands for this stage')
    p.add_argument('--prompt-file', action='append', default=[], metavar='NAME=FILE',
                   help='original file for a custom cleanup prompt')
    p.add_argument('--dry-run', action='store_true')
    p.add_argument('--allow-human-audio', action='store_true')
    p.add_argument('--allow-transcripts', action='store_true')
    p.add_argument('--confirm-spend', action='store_true')
    p.add_argument('--max-audio-seconds', type=int)
    p.add_argument('--max-chars', type=int)
    p.add_argument('-o', '--output', type=Path, help='new private diagnostic JSON file')


def _matches(case, only):
    if only == 'failures':
        return 'failure' in case['flags']
    if only == 'review':
        return 'review' in case['flags']
    if only == 'regressions':
        return bool(set(case['flags']) - {'failure', 'review'})
    return True


def _recognition(args, meta, name, corpus, cases):
    if args.allow_transcripts or args.max_chars is not None or args.prompt_file:
        raise ValueError('Text options do not apply to recognition.')
    args.models = name
    args.timeout = meta['timeout_seconds']
    args.usd_per_minute = []
    args.suite = corpus.protocol
    args.repeats = 1
    names, rates, commands = model_race._select(args)
    # A clip can occur in several rounds. Count each planned call against the cap.
    rows = [corpus.rows[c['clip'] - 1] for c in cases]
    plan = replace(corpus, rows=rows)
    if not model_race._authorize(args, plan, names, rates):
        return None

    def execute(trials):
        data = dict(repeats=1, model_race=meta, reports=[dict(app=dict(name=name), trials=trials)])
        model_race._run(data, plan, model_race._adapter(args, commands), retry_cases=cases)
    return execute


def _cleanup(args, meta, spec, drafts):
    if args.allow_human_audio or args.max_audio_seconds is not None:
        raise ValueError('Audio options do not apply to cleanup.')
    args.models = spec['model']
    args.prompts = spec['prompt'] if spec['prompt'] in cleanup_prompts.PRESETS else None
    args.timeout = meta['timeout_seconds']
    args.token_rate = []
    models, commands, prompts, _ = pipeline_race._select(args)
    if list(prompts) != [spec['prompt']] or cleanup_prompts.digest(prompts[spec['prompt']]) != spec['prompt_sha256']:
        raise ValueError('Supply the original custom --prompt-file NAME=FILE with the same contents.')
    if any(t['status'] != 'ok' for t in drafts):
        raise ValueError('Missing source drafts. Diagnose the raw recognizer first or rerun the full race.')
    base = dict(app=dict(name=spec['source']), pipeline=dict(source=spec['source'], model=None), trials=drafts)
    count, chars = pipeline_race._plan([base], prompts, models)
    if not pipeline_race._authorize(args, count, chars, False, False):
        return None

    def execute(trials):
        edited = dict(app=dict(name=spec['model']), pipeline=spec, trials=trials)
        pipeline_race._run(dict(reports=[base, edited], pipeline_race=meta),
                           pipeline_race._adapter(args, commands, prompts))
    return execute


def _save(save, result, cases, trials, corpus, provider, stage):
    # Score individual clips only. Never fill in missing rows from the old run.
    rows = []
    for case, trial in zip(cases, trials):
        clip = corpus.rows[case['clip'] - 1]
        entry = dict(app=dict(name='retry'), trials=[trial])
        one = replace(corpus, rows=[clip])
        scored = study.score_app(entry, one, 'offline-text', 1, False, False)['trials'][0]
        rows.append(dict(case=case, observation=trial, exact=scored.get('exact'), detail=scored.get('detail'),
                         word_errors=scored.get('alignment', {}).get('errors')))
        exact = {True: 'yes', False: 'no', None: '—'}[scored.get('exact')]
        print(f"Clip {case['clip']} · round {case['repeat']} · {trial['status']} · "
              f"exact {exact} · detail {scored.get('detail', '—')}")
    save(dict(schema='derby-rerun-v1', candidate=result['candidate'], baseline=result['baseline'],
              protocol=result['protocol'], manifest=result['manifest'], stage=stage, provider=provider,
              planned=len(cases), observations=rows))


def run(args, result, raw):
    cases = [case for case in result['cases'] if _matches(case, args.only)]
    count = '1 flagged trial' if len(cases) == 1 else f'{len(cases)} flagged trials'
    print(f"{count} · diagnostics only · original decision remains {result['decision']}")
    if not cases:
        return 0
    for case in cases[:16]:
        print(f"  Clip {case['clip']} · round {case['repeat']} · {', '.join(case['flags'])}")
    if result['mode'] not in ('model-race', 'pipeline-race'):
        if args.provider:
            raise ValueError('Only recognition and cleanup adapters support isolated retries.')
        print('Manual review only. Repeat desktop observations in a supervised race.')
        return 0

    data = reports.loads(raw)
    corpus = suite.checked(data, args.human_dir)
    entries = {e['app']['name']: e for e in data['reports']}
    entry = entries[result['candidate']['name']]
    spec = entry.get('pipeline')
    if data['mode'] == 'model-race':
        meta = data['model_race']
        spec = None
    elif spec['model'] is None:
        pipeline = data['pipeline_race']
        meta = dict(provider=pipeline['stt_provider'], timeout_seconds=pipeline['stt_timeout_seconds'])
    else:
        meta = data['pipeline_race']
    cleanup = spec is not None and spec['model'] is not None
    stage = 'cleanup' if cleanup else 'recognition'
    provider = meta['cleanup_provider'] if cleanup else meta['provider']
    if not args.provider:
        print(f'Preview only. To rerun {stage} add --provider {provider} and the adapter options.')
        return 0
    if args.provider != provider:
        raise ValueError('The provider must match the original selected stage.')
    if cleanup:
        source = entries[spec['source']]['trials']
        drafts = [source[(c['repeat'] - 1) * len(corpus.rows) + c['clip'] - 1] for c in cases]
        execute = _cleanup(args, meta, spec, drafts)
    else:
        execute = _recognition(args, meta, entry['app']['name'], corpus, cases)
    if execute is None:
        return 0
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    path = args.output or suite.ROOT / 'results' / f'retry-{stamp}.json'
    trials = []
    with pipeline_race._reserve(path) as save:
        try:
            execute(trials)
        finally:
            if trials:
                _save(save, result, cases, trials, corpus, provider, stage)
    return 0 if all(t['status'] == 'ok' for t in trials) else 1
