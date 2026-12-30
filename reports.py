"""Shared input contract for Derby's raw JSON reports. No adapter execution."""
import json
import math

REVIEW_MODES = ('fixture-launch', 'live-stop-request', 'native-key-event')
MODES = REVIEW_MODES + ('native-simulation', 'offline-text')


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate JSON field')
        result[key] = value
    return result


def _number(token):
    value = float(token)
    if not math.isfinite(value):
        raise ValueError('nonfinite JSON number')
    return value


def loads(raw):
    try:
        return json.loads(raw, object_pairs_hook=_object, parse_float=_number, parse_constant=_number)
    except RecursionError as exc:
        raise ValueError('report nested too deeply') from exc


def _string(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'expected nonblank {field}')
    value.encode('utf-8')  # Reject unpaired surrogates before output or Tk.


def _milliseconds(value, field):
    if type(value) not in (int, float) or not 0 <= value <= 10_000:
        raise ValueError(f'invalid {field}')


def validate(report, protocol, manifest, ids, *, review=False):
    """Accept an ordered prefix for diagnostics. Review requires every success."""
    if not isinstance(report, dict) or report.get('protocol') != protocol or report.get('manifest') != manifest:
        raise ValueError(f'expected the frozen {protocol} corpus')
    mode = report.get('mode')
    if review and mode not in REVIEW_MODES:
        raise ValueError('review requires mode fixture-launch, live-stop-request or native-key-event')
    if mode not in MODES or (protocol == 'detail-v1' and mode != 'offline-text'):
        raise ValueError(f'invalid mode for {protocol}')
    _string(report.get('platform'), 'platform')
    entries = report.get('reports')
    if not isinstance(entries, list) or not entries:
        raise ValueError('expected nonempty reports array')
    names = set()
    expected = list(ids)
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict) or not isinstance(entry.get('app'), dict):
            raise ValueError(f'reports[{index}] needs an app object')
        app = entry['app']
        _string(app.get('name'), 'app.name')
        for field in ('processing', 'version'):
            if field in app:
                _string(app[field], 'app.' + field)
        if app['name'] in names:
            raise ValueError('duplicate adapter name')
        names.add(app['name'])
        trials = entry.get('trials')
        if not isinstance(trials, list) or len(trials) > len(expected):
            raise ValueError('expected trials array within corpus size')
        if review and len(trials) != len(expected):
            raise ValueError('review requires complete successful runs')
        for clip_id, trial in zip(expected, trials):
            if not isinstance(trial, dict) or trial.get('id') != clip_id:
                raise ValueError(f'expected trial {clip_id} in manifest order')
            status = trial.get('status')
            if status not in ('ok', 'timeout', 'error'):
                raise ValueError(f'invalid status for {clip_id}')
            if status != 'ok':
                if review:
                    raise ValueError('review requires complete successful runs')
                continue
            _string(trial.get('text'), f'text for {clip_id}')
            if mode != 'offline-text':
                _milliseconds(trial.get('wait_ms'), 'wait_ms')
            if mode.startswith('native-'):
                _milliseconds(trial.get('first_ms'), 'first_ms')
                if trial['first_ms'] > trial['wait_ms']:
                    raise ValueError('first_ms exceeds wait_ms')
