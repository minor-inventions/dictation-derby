"""Shared input contract for Derby's raw JSON reports. No adapter execution."""
import json
import math

REVIEW_MODES = ('fixture-launch', 'live-stop-request', 'native-key-event')
MODES = REVIEW_MODES + ('native-simulation', 'offline-text', 'model-race', 'pipeline-race')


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


def require_string(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'expected nonblank {field}')
    value.encode('utf-8')  # Reject unpaired surrogates before output or Tk.


def _milliseconds(value, field):
    if type(value) not in (int, float) or not 0 <= value <= 10_000:
        raise ValueError(f'invalid {field}')


def validate(report, protocol, manifest, ids, *, review=False, repeats=None):
    """Accept an ordered prefix for diagnostics. Review requires every success."""
    if not isinstance(report, dict) or report.get('protocol') != protocol or report.get('manifest') != manifest:
        raise ValueError(f'expected the frozen {protocol} corpus')
    if repeats is None and 'repeats' in report:
        raise ValueError('Use ./derby report for repeated runs.')
    mode = report.get('mode')
    if mode == 'model-race':
        if repeats is None:
            raise ValueError('Model races require numbered rounds.')
    elif 'model_race' in report:
        raise ValueError('Unexpected model race metadata.')
    if mode == 'pipeline-race':
        if repeats is None:
            raise ValueError('Pipeline races require numbered rounds.')
    elif 'pipeline_race' in report:
        raise ValueError('Unexpected pipeline metadata.')
    if 'race' in report:
        if (report['race'] is not True or repeats is None
                or mode not in ('native-key-event', 'native-simulation')):
            raise ValueError('Expected a native race with numbered rounds.')
        if mode == 'native-key-event' and report.get('warmup') != 'detail-v1/en-us-invite-0':
            raise ValueError('Live races require the guided warmup.')
        if mode == 'native-simulation' and 'warmup' in report:
            raise ValueError('Simulation cannot claim live calibration.')
    if review and mode not in REVIEW_MODES:
        raise ValueError('review requires mode fixture-launch, live-stop-request or native-key-event')
    if mode not in MODES or (protocol == 'detail-v1' and mode != 'offline-text'):
        raise ValueError(f'invalid mode for {protocol}')
    require_string(report.get('platform'), 'platform')
    entries = report.get('reports')
    if not isinstance(entries, list) or not entries:
        raise ValueError('expected nonempty reports array')
    names = set()
    clips = list(ids)
    expected = clips * (repeats or 1)
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict) or not isinstance(entry.get('app'), dict):
            raise ValueError(f'reports[{index}] needs an app object')
        app = entry['app']
        require_string(app.get('name'), 'app.name')
        for field in ('processing', 'version'):
            if field in app:
                require_string(app[field], 'app.' + field)
        if app['name'] in names:
            raise ValueError('duplicate adapter name')
        names.add(app['name'])
        trials = entry.get('trials')
        if not isinstance(trials, list) or len(trials) > len(expected):
            raise ValueError('expected trials array within corpus size')
        if review and len(trials) != len(expected):
            raise ValueError('review requires complete successful runs')
        for pos, (clip_id, trial) in enumerate(zip(expected, trials)):
            if not isinstance(trial, dict) or trial.get('id') != clip_id:
                raise ValueError(f'expected trial {clip_id} in manifest order')
            if repeats is not None:
                if type(trial.get('repeat')) is not int or trial['repeat'] != 1 + pos // len(clips):
                    raise ValueError('Expected one-based repeat numbers in round order.')
            elif 'repeat' in trial:
                raise ValueError('Trial repeat requires a top-level repeats count.')
            status = trial.get('status')
            if status not in ('ok', 'timeout', 'error'):
                raise ValueError(f'invalid status for {clip_id}')
            if status != 'ok':
                if review:
                    raise ValueError('review requires complete successful runs')
                continue
            require_string(trial.get('text'), f'text for {clip_id}')
            if mode not in ('offline-text', 'model-race', 'pipeline-race'):
                _milliseconds(trial.get('wait_ms'), 'wait_ms')
            if mode.startswith('native-'):
                _milliseconds(trial.get('first_ms'), 'first_ms')
                if trial['first_ms'] > trial['wait_ms']:
                    raise ValueError('first_ms exceeds wait_ms')
    if mode == 'model-race':
        import model_contract
        model_contract.validate(report)

    if mode == 'pipeline-race':
        import pipeline_contract
        pipeline_contract.validate(report)
