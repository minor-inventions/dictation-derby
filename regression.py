"""Apply release criteria to locally rescored observations. Never execute adapters."""
from math import isclose
from statistics import median_low

import comparison
import diagnostics

# Deltas are always in display units. A threshold can instead be a relative
# percentage (latency), a count of newly affected trials, or a minimum level.
_RULES = {
    'wer': ('Target WER', '%', 'max_wer_increase_pp'),
    'exact': ('Exact matches', '%', 'max_exact_drop_pp'),
    'sendable': ('Sendable drafts', '%', 'max_sendable_drop_pp'),
    'latency': ('Median latency', 'ms', 'max_latency_increase_percent'),
    'critical': ('Critical errors', 'count', 'max_new_critical_errors'),
    'completion': ('Completion', '%', 'min_completion_percent'),
    'groups': ('Independent groups', 'count', 'min_groups'),
}


def _timing(mode, entry):
    summary = entry['summary']
    if mode == 'model-race':
        return 'elapsed_ms', summary['model']['provider']
    if mode == 'pipeline-race':
        p = summary['pipeline']
        return 'total_ms', (p['kind'], p['stt_provider'], p['cleanup_provider'])
    if mode in ('native-key-event', 'live-stop-request'):
        return 'wait_ms', mode
    return None, None


def _levels(pair, entry):
    s = entry['summary']
    field, _ = _timing(pair['mode'], entry)
    times = [t[field] for t in entry['trials'] if field in t]
    groups = (len(s['by_voice']) if pair['protocol'] == 'detail-v1'
              else pair.get('paired', {}).get('units'))
    return dict(
        wer=100 * s['wer_on_success'] if s['wer_on_success'] is not None else None,
        exact=100 * s['exact_per_attempt'] if s['attempts'] else None,
        sendable=100 * s['judgments']['sendable'] / s['planned'] if 'judgments' in s else None,
        latency=median_low(times) if times else None,
        critical=None,
        completion=100 * s['successes'] / s['planned'],
        groups=groups,
    )


def _above(value, limit):
    # Avoid failing a threshold solely because of float subtraction at the boundary.
    return value > limit and not isclose(value, limit, rel_tol=1e-12)


def _exceeds_latency(before, after, limit):
    return _above(after, before * (1 + limit / 100))


def _cases(pair, base, candidate, latency_limit):
    """Count affected trials once even when both reviewers and detail checks catch one."""
    cases = []
    size = len(pair['trials']) // pair['repeats']
    old_count = new_count = regressions = checked = unresolved = 0
    asymmetric_review = ('judgments' in base['summary']) != ('judgments' in candidate['summary'])
    field, _ = _timing(pair['mode'], base)
    for index, (trial, old, new) in enumerate(zip(pair['trials'], base['trials'], candidate['trials'])):
        flags = []
        if trial['outcome'] in ('loss', 'failure'):
            flags.append(trial['outcome'])
        if trial['outcome'] != 'failure':
            a, b = old.get('judgment'), new.get('judgment')
            judged = a is not None and b is not None
            if not judged and (trial['critical'] == 'review' or 'critical' in (a, b)):
                flags.append('review')
                unresolved += 1
            if trial['critical'] == 'regression':
                flags.append('regression')
            if judged and a != 'critical' and b == 'critical':
                flags.append('critical_vote')
            if judged and a == 'sendable' and b != 'sendable':
                flags.append('sendability_loss')
            if trial['baseline']['detail'] is not None or judged:
                checked += 1
                old_count += trial['baseline']['detail'] == 'mismatch' or (judged and a == 'critical')
                new_count += trial['candidate']['detail'] == 'mismatch' or (judged and b == 'critical')
                regressions += 'regression' in flags or 'critical_vote' in flags
            if new['alignment']['errors'] > old['alignment']['errors']:
                flags.append('more_word_errors')
            if latency_limit is not None and _exceeds_latency(old[field], new[field], latency_limit):
                flags.append('slower')
        if flags:
            cases.append(dict(id=trial['id'], clip=index % size + 1, repeat=trial['repeat'], flags=flags))
    reason = None
    if asymmetric_review:
        reason = 'Only one run has blind judgments. Review the other run to compare critical votes.'
    elif not checked:
        reason = 'No paired critical checks. Use an annotated suite or blind review on both runs.'
    elif unresolved:
        reason = f'Ambiguous detail checks need blind review on both runs ({unresolved} pending).'
    return cases, (old_count, new_count, regressions) if checked else (None, None, None), reason


def _metric(key, thresholds, before, after, delta, reason):
    label, unit, rule = _RULES[key]
    limit = thresholds.get(rule)
    status = 'info'
    if limit is not None:
        if key == 'critical' and delta is not None and delta > limit:
            # Even the lower bound breaches this rule, regardless of pending reviews.
            status = 'fail'
        elif reason:
            status = 'inconclusive'
        elif key == 'groups' and after < limit:
            status = 'inconclusive'
            reason = 'Too few independent groups. Repeating the same clips does not add groups.'
        elif key == 'completion':
            status = 'fail' if _above(limit, after) else 'pass'
        elif key == 'latency':
            status = 'fail' if _exceeds_latency(before, after, limit) else 'pass'
        else:
            loss = -delta if key in ('exact', 'sendable') else delta
            status = 'fail' if _above(loss, limit) else 'pass'
    return dict(key=key, label=label, unit=unit, baseline=before, candidate=after,
                delta=delta, rule=rule if limit is not None else None,
                limit=limit, status=status, reason=reason)


def evaluate(before, after, baseline_app, candidate_app, human_dir, thresholds):
    """Compare two raw reports under an already validated threshold mapping."""
    if not thresholds or thresholds.keys() - {rule for _, _, rule in _RULES.values()}:
        raise ValueError('Expected at least one rule and only known regression thresholds.')
    pair, (base, candidate) = comparison.selected(
        before, after, baseline_app, candidate_app, human_dir, diagnostics.VERSION)
    left, right = (_levels(pair, entry) for entry in (base, candidate))
    unavailable = {}
    if left['wer'] is None or right['wer'] is None:
        unavailable['wer'] = 'Word error requires reference words.'
    if left['sendable'] is None or right['sendable'] is None:
        unavailable['sendable'] = 'Blind sendability judgments are required on both runs.'
    if left['latency'] is None or right['latency'] is None:
        unavailable['latency'] = 'This comparison lacks measured latency.'
    elif _timing(pair['mode'], base) != _timing(pair['mode'], candidate):
        unavailable['latency'] = 'Latency measurements use different clocks.'
    elif left['latency'] == 0:
        unavailable['latency'] = 'Relative latency requires a positive baseline median.'

    limit = thresholds.get('max_latency_increase_percent')
    slow = (pair['complete'] and not pair['scripted'] and limit is not None
            and 'latency' not in unavailable and _exceeds_latency(left['latency'], right['latency'], limit))
    cases, counts, unavailable['critical'] = _cases(pair, base, candidate, limit if slow else None)
    left['critical'], right['critical'], new_errors = counts
    metrics = []
    for key in _RULES:
        a, b = left[key], right[key]
        reason = unavailable.get(key)
        delta = b - a if a is not None and b is not None else None
        if key == 'critical':
            delta = new_errors
        if pair['scripted']:
            a = b = delta = None
            reason = 'Scripted trials cannot provide release evidence.'
        elif not pair['complete'] and key != 'completion':
            a = b = delta = None
            reason = 'Incomplete runs cannot establish paired changes.'
        elif reason:
            if key == 'critical':
                # Unresolved checks are unknown, not a history entry claiming zero errors.
                a = b = None
                delta = new_errors or None
            else:
                delta = None
        metrics.append(_metric(key, thresholds, a, b, delta, reason))

    statuses = {m['status'] for m in metrics}
    if any(m['key'] == 'groups' and m['status'] == 'inconclusive' for m in metrics) and pair['complete']:
        decision = 'inconclusive'
    elif 'fail' in statuses:
        decision = 'fail'
    elif 'inconclusive' in statuses or not pair['complete'] or pair['scripted']:
        decision = 'inconclusive'
    else:
        decision = 'pass'
    result = {key: pair[key] for key in ('protocol', 'mode', 'manifest', 'repeats', 'warnings')}
    for side in ('baseline', 'candidate'):
        result[side] = {key: pair[side][key] for key in ('name', 'input_sha256')}
    return dict(result, schema='derby-check-v1', decision=decision, metrics=metrics,
                cases=[] if pair['scripted'] else cases)
