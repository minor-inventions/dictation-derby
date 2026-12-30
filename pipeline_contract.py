"""Offline checks for linked recognition and cleanup observations."""
import hashlib
import json
import re

import cleanup_prompts
import model_contract as stt
import reports

MAX_PIPELINES = 32


def check_model(provider, model):
    if provider == 'local':
        stt.check_model(provider, model)
    elif provider == 'builtin':
        if model != cleanup_prompts.RULES:
            raise ValueError('Unknown built-in cleanup model.')
    elif provider == 'livekit':
        from cleanup_adapters import LIVEKIT_MODELS
        if model not in LIVEKIT_MODELS:
            raise ValueError('Choose a supported LiveKit cleanup model from ' + ', '.join(LIVEKIT_MODELS))
    else:
        raise ValueError('Unknown cleanup provider.')


def app(source, model, prompt, stt_provider, cleanup_provider):
    remote = stt_provider == 'livekit'
    processing = 'cloud' if remote else 'local'
    if model and remote != (cleanup_provider == 'livekit'):
        processing = 'hybrid'
    name = f'{source} + {model} + {prompt}' if model else source
    return dict(name=name, processing=processing)


def fingerprint(trials):
    observations = [{k: v for k, v in t.items() if k != 'judgment'} for t in trials]
    return hashlib.sha256(json.dumps(observations, sort_keys=True).encode()).hexdigest()


def measurement(result, timeout):
    if not isinstance(result, dict) or result.keys() != {'text', 'cleanup_ms', 'input_tokens', 'output_tokens'}:
        raise ValueError('Unexpected cleanup fields.')
    reports.require_string(result['text'], 'cleanup text')
    if '\0' in result['text'] or len(result['text'].encode()) > 16384:
        raise ValueError('Invalid or oversized cleanup text.')
    stt.number(result['cleanup_ms'], timeout * 1000, 'cleanup time')
    for key in ('input_tokens', 'output_tokens'):
        n = result[key]
        if n is not None and (type(n) is not int or not 0 <= n <= 1_000_000):
            raise ValueError('Invalid token count.')


def _hash(value):
    return isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value)


def validate(data):
    meta = data.get('pipeline_race')
    if (not isinstance(meta, dict) or meta.keys() != {'kind', 'stt_provider', 'cleanup_provider',
            'stt_timeout_seconds', 'timeout_seconds', 'source_sha256', 'baselines'}
            or meta['kind'] not in ('full', 'replay') or not _hash(meta['source_sha256'])
            or not isinstance(meta['baselines'], dict) or 'warmup' in data
            or not 1 <= len(meta['baselines']) <= stt.MAX_MODELS
            or len(data['reports']) > MAX_PIPELINES + len(meta['baselines'])):
        raise ValueError('Invalid pipeline settings.')
    for key in ('timeout_seconds', 'stt_timeout_seconds'):
        if not stt.number(meta[key], stt.MAX_TIMEOUT, 'timeout'):
            raise ValueError('Expected a positive timeout.')
    provider = meta['cleanup_provider']
    sources, models, prompts, combinations = {}, {}, {}, set()
    for entry in data['reports']:
        spec = entry.get('pipeline')
        if (not isinstance(spec, dict) or spec.keys() != {'source', 'model', 'prompt', 'prompt_sha256',
                'usd_per_minute', 'input_usd_per_million', 'output_usd_per_million'}):
            raise ValueError('Invalid pipeline descriptor.')
        source, model, prompt = spec['source'], spec['model'], spec['prompt']
        stt.check_model(meta['stt_provider'], source)
        rates = (spec['input_usd_per_million'], spec['output_usd_per_million'])
        for rate in (*rates, spec['usd_per_minute']):
            if rate is not None:
                stt.number(rate, stt.MAX_RATE, 'price')
        if model is None:
            if (prompt is not None or spec['prompt_sha256'] is not None or rates != (None, None)
                    or meta['baselines'].get(source) != fingerprint(entry['trials'])):
                raise ValueError('Invalid transcription baseline.')
            sources[source] = entry
        else:
            check_model(provider, model)
            digest = spec['prompt_sha256']
            if (not stt.local_name(prompt) or not _hash(digest)
                    or (provider == 'builtin' and prompt not in cleanup_prompts.PRESETS)
                    or (prompt in cleanup_prompts.PRESETS and digest != cleanup_prompts.digest(
                        cleanup_prompts.PRESETS[prompt]))
                    or prompts.setdefault(prompt, digest) != digest or models.setdefault(model, rates) != rates
                    or source not in sources or sources[source]['pipeline']['usd_per_minute'] != spec['usd_per_minute']
                    or len(entry['trials']) > len(sources[source]['trials'])):
                raise ValueError('Inconsistent cleanup pipeline.')
            combinations.add((source, model, prompt))
        if entry['app'] != app(source, model, prompt, meta['stt_provider'], provider):
            raise ValueError('Invalid pipeline name or processing mode.')
        for i, trial in enumerate(entry['trials']):
            result = {k: v for k, v in trial.items() if k not in ('id', 'repeat', 'status')}
            if 'judgment_seed' in data:
                result.pop('judgment', None)
            source_status = sources[source]['trials'][i]['status']
            if source_status != 'ok' and trial['status'] != source_status:
                raise ValueError('Cleanup cannot replace a failed transcription.')
            if trial['status'] != 'ok':
                if result:
                    raise ValueError('Failed trials cannot include results.')
            elif model is None:
                stt.measurement(meta['stt_provider'], result, meta['stt_timeout_seconds'])
            else:
                measurement(result, meta['timeout_seconds'])
    if (sources.keys() != meta['baselines'].keys() or not combinations
            or len(combinations) != len(sources) * len(models) * len(prompts)
            or len(models) > stt.MAX_MODELS or len(prompts) > 8):
        raise ValueError('Expected one candidate per source, model and prompt.')
