"""Shared validation for model observations. Never load commands or contact a provider."""
import re

import reports

LIVEKIT_MODELS = ('deepgram/nova-3', 'assemblyai/assemblyai-stt-3-7-realtime-agent')

MAX_MODELS = 8
MAX_TIMEOUT = 600
MAX_RATE = 1_000_000


def local_name(name):
    return isinstance(name, str) and re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}', name) is not None


def check_model(provider, name):
    if provider == 'livekit':
        if name not in LIVEKIT_MODELS:
            raise ValueError('Choose a supported LiveKit model from ' + ', '.join(LIVEKIT_MODELS))
    elif provider == 'local':
        if not local_name(name):
            raise ValueError('Invalid local model ID.')
    else:
        raise ValueError('Unknown model provider.')


def number(value, maximum, field):
    if type(value) not in (int, float) or not 0 <= value <= maximum:
        raise ValueError(f'Invalid {field}.')
    return value


def measurement(provider, result, timeout):
    """Keep recognizer output independent of native app wait measurements."""
    fields = {'text', 'elapsed_ms'}
    if provider == 'livekit':
        fields.update(('first_text_ms', 'finalize_ms'))
    if not isinstance(result, dict) or result.keys() != fields:
        raise ValueError('Unexpected transcription fields.')
    reports.require_string(result['text'], 'transcript')
    if '\0' in result['text'] or len(result['text'].encode()) > 16384:
        raise ValueError('Invalid or oversized transcript.')
    elapsed = number(result['elapsed_ms'], timeout * 1000, 'elapsed time')
    if provider == 'livekit':
        number(result['first_text_ms'], elapsed, 'time to first text')
        number(result['finalize_ms'], elapsed, 'time to stream completion')


def validate(data):
    meta = data.get('model_race')
    if (not isinstance(meta, dict) or meta.keys() != {'provider', 'timeout_seconds'}
            or len(data['reports']) > MAX_MODELS or 'warmup' in data):
        raise ValueError('Invalid model race settings.')
    provider = meta['provider']
    if not number(meta['timeout_seconds'], MAX_TIMEOUT, 'model timeout'):
        raise ValueError('Expected a positive model timeout.')
    for entry in data['reports']:
        app = entry['app']
        check_model(provider, app['name'])
        if (app.keys() != {'name', 'processing', 'usd_per_minute'}
                or app['processing'] != ('cloud' if provider == 'livekit' else 'local')):
            raise ValueError('Invalid model descriptor.')
        if app['usd_per_minute'] is not None:
            number(app['usd_per_minute'], MAX_RATE, 'USD per minute')
        for trial in entry['trials']:
            result = {k: v for k, v in trial.items() if k not in ('id', 'repeat', 'status')}
            if 'judgment_seed' in data:
                result.pop('judgment', None)
            if trial['status'] == 'ok':
                measurement(provider, result, meta['timeout_seconds'])
            elif result:
                raise ValueError('Failed recognitions cannot include results.')
