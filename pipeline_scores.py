"""Compare validated cleanup outputs with their own recognizer, without exporting text."""
from collections import Counter
from math import fsum
from statistics import median_low

import diagnostics


def _medians(successes):
    result = {}
    for field in ('stt_ms', 'cleanup_ms', 'total_ms'):
        values = [t[field] for t in successes if field in t]
        result[field + '_p50'] = median_low(values) if values else None
    return result


def _cleanup_cost(pipeline, calls):
    # Recognition failures never reached cleanup. A failed cleanup call may
    # still have been billed and cannot be assigned a token count.
    if not calls:
        return 0
    cost = 0
    for direction in ('input', 'output'):
        rate = pipeline[direction + '_usd_per_million']
        if rate == 0:
            continue
        tokens = [t.get(direction + '_tokens') for t in calls]
        if rate is None or None in tokens:
            return None
        cost += rate * sum(tokens) / 1_000_000
    return cost


def _critical_change(before, after):
    if 'review' in (before, after):
        return 'review'
    if before == 'match':
        return 'preserved' if after == 'match' else 'lost'
    if before == 'mismatch':
        return 'recovered' if after == 'match' else 'same'
    return None


def _compare(pairs, corpus):
    targets = corpus.targets
    exact, critical, corrections = Counter(), Counter(), Counter()
    flags = words = improvements = 0
    for trial, raw, original, source in pairs:
        change = 'same'
        if trial['exact'] != original['exact']:
            change = 'gain' if trial['exact'] else 'loss'
        detail = _critical_change(original.get('detail'), trial.get('detail'))
        # This is only a review cue. A new word could be a valid paraphrase.
        novel = set(diagnostics.words(raw['text'])).difference(
            diagnostics.words(source['text']), diagnostics.words(targets[trial['id']]))
        trial.update(exact_change=change, critical_change=detail, addition_flag=bool(novel))
        exact[change] += 1
        critical[detail] += 1
        flags += bool(novel)
        words += trial['alignment']['reference_words']
        improvements += original['alignment']['errors'] - trial['alignment']['errors']
        if trial['category'] == 'correction' or (corpus.protocol == 'v1' and trial['id'] == 'correction'):
            corrections[change] += 1
    return dict(paired_successes=len(pairs), exact_gains=exact['gain'], exact_losses=exact['loss'],
                wer_improvement=improvements / words if words else None,
                critical_preserved=critical['preserved'], critical_lost=critical['lost'],
                critical_recovered=critical['recovered'], critical_review=critical['review'],
                addition_flags=flags, self_correction_pairs=sum(corrections.values()),
                self_correction_gains=corrections['gain'], self_correction_losses=corrections['loss'])


def enrich(result, data, corpus):
    """Attach stage metrics after validation has established clip and repeat order."""
    meta = {k: data['pipeline_race'][k] for k in ('kind', 'stt_provider', 'cleanup_provider')}
    result['pipeline_race'] = meta
    entries = list(zip(result['reports'], data['reports']))
    baselines = {raw['pipeline']['source']: (scored, raw) for scored, raw in entries
                 if raw['pipeline']['model'] is None}
    for scored, entry in entries:
        pipeline = {k: entry['pipeline'].get(k) for k in (
            'source', 'model', 'prompt', 'prompt_sha256', 'usd_per_minute',
            'input_usd_per_million', 'output_usd_per_million')}
        cleanup = pipeline['model'] is not None
        baseline, raw_baseline = baselines[pipeline['source']]
        summary = scored['summary']
        successes, calls, pairs = [], [], []
        for trial, raw, original, source in zip(scored['trials'], entry['trials'],
                                                baseline['trials'], raw_baseline['trials']):
            if original['status'] != 'ok':
                continue
            if cleanup:
                calls.append(raw)
            if trial['status'] != 'ok':
                continue
            trial['stt_ms'] = source['elapsed_ms']
            if cleanup:
                trial['cleanup_ms'] = raw['cleanup_ms']
                pairs.append((trial, raw, original, source))
            trial['total_ms'] = trial['stt_ms'] + trial.get('cleanup_ms', 0)
            successes.append(trial)

        groups = summary.get('by_voice', summary.get('by_speaker'))
        if groups:
            by_speaker = {row['speaker']: [] for row in corpus.rows}
            speakers = {row['id']: row['speaker'] for row in corpus.rows}
            for trial in successes:
                by_speaker[speakers[trial['id']]].append(trial)
            for group, trials in zip(groups, by_speaker.values()):
                group.update(_medians(trials))

        seconds = fsum(corpus.durations[t['id']] for t in entry['trials'])
        rate = pipeline['usd_per_minute']
        stt_cost = rate * seconds / 60 if rate is not None else None
        cleanup_cost = _cleanup_cost(pipeline, calls)
        cost = stt_cost + cleanup_cost if None not in (stt_cost, cleanup_cost) else None
        attempts = summary['attempts']
        summary['pipeline'] = dict(
            **meta, **pipeline, **_medians(successes),
            coverage=summary['successes'] / summary['planned'],
            failure_rate=(summary['errors'] + summary['timeouts']) / attempts if attempts else None,
            attempted_audio_seconds=seconds, estimated_stt_cost_usd=stt_cost,
            estimated_cleanup_cost_usd=cleanup_cost, estimated_cost_usd=cost,
            estimated_usd_per_hour=cost * 3600 / seconds if seconds and cost is not None else None)
        if cleanup:
            summary['pipeline'].update(_compare(pairs, corpus))
