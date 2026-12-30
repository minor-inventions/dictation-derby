"""Model-only timing, cost estimates and script accuracy for validated Derby races."""
from collections import Counter
from math import fsum
from statistics import median_low

import diagnostics

TIMINGS = ('elapsed_ms', 'first_text_ms', 'finalize_ms')
PROVIDERS = {'local': 'Local file', 'livekit': 'LiveKit stream'}


def _scripts(corpus):
    # A person's intended text is never a verified transcript of what they said.
    if corpus.protocol in ('v1', 'developer-v1'):
        return {c['id']: diagnostics.words(c['spoken']) for c in corpus.rows}
    if corpus.context.get('track') == 'generated':
        import generate
        return {k: diagnostics.words(generate._spoken(s)) for k, s in corpus.scenarios.items()}
    return {}


def _medians(successes):
    result = {}
    for field in TIMINGS:
        times = [t[field] for t in successes if field in t]
        result[field + '_p50'] = median_low(times) if times else None
    return result


def enrich_entry(scored, raw_entry, corpus, provider):
    """Add only measured numbers to the transcript-free study observations."""
    scripts = _scripts(corpus)
    alignment = Counter()
    successes = []
    fields = TIMINGS if provider == 'livekit' else ('elapsed_ms',)
    for trial, raw in zip(scored['trials'], raw_entry['trials']):
        if trial['status'] != 'ok':
            continue
        for field in fields:
            trial[field] = raw[field]
        if scripts:
            counts = diagnostics.alignment(scripts[trial['id']], diagnostics.words(raw['text']))
            trial['script_alignment'] = counts
            alignment.update(counts)
        successes.append(trial)

    s = scored['summary']
    groups = s.get('by_voice', s.get('by_speaker', []))
    if groups:
        by_speaker = {row['speaker']: [] for row in corpus.rows}
        speakers = {row['id']: row['speaker'] for row in corpus.rows}
        for trial in successes:
            by_speaker[speakers[trial['id']]].append(trial)
        for group_stats, ok in zip(groups, by_speaker.values()):
            group_stats.update(_medians(ok))
    seconds = fsum(corpus.durations[t['id']] for t in successes)
    # A failed request may still be billed. Count its whole clip once.
    attempted = fsum(corpus.durations[t['id']] for t in raw_entry['trials'])
    rate = raw_entry['app'].get('usd_per_minute')
    words = alignment['reference_words']
    s['model'] = dict(
        provider=provider,
        script_alignment_on_success=dict(alignment) if alignment else None,
        script_wer_on_success=alignment['errors'] / words if words else None,
        coverage=s['successes'] / s['planned'],
        failure_rate=(s['errors'] + s['timeouts']) / s['attempts'] if s['attempts'] else None,
        attempted_audio_seconds=attempted,
        successful_audio_seconds=seconds,
        real_time_factor=fsum(t['elapsed_ms'] for t in successes) / (seconds * 1000) if seconds else None,
        usd_per_minute=rate,
        estimated_usd_per_hour=rate * 60 if rate is not None else None,
        estimated_cost_usd=rate * attempted / 60 if rate is not None else None,
        **_medians(successes))


def enrich(result, data, corpus):
    provider = data['model_race']['provider']
    result['model_race'] = dict(provider=provider)
    for scored, entry in zip(result['reports'], data['reports']):
        enrich_entry(scored, entry, corpus, provider)


def amount(value):
    return '—' if value is None else f'${value:.5g}'


def milliseconds(value):
    return '—' if value is None else f'{value:.1f} ms'


def factor(value):
    return '—' if value is None else f'{value:.4g}×'


def _percent(value):
    if value is None:
        return '—'
    if 0 < value < .0005:
        return '<0.05%'
    return f'{value:.2%}' if .9995 <= value < 1 else f'{value:.1%}'


def render(scores):
    """Keep the original baseline order and identify the denominators of each metric."""
    import comparison
    provider = scores['model_race']['provider']
    rounds = '1 round' if scores['repeats'] == 1 else f"{scores['repeats']} rounds"
    lines = [f"Model leaderboard · {PROVIDERS[provider]} · {scores['protocol']} · {scores['diagnostics']}",
             f"{rounds} · manifest {scores['manifest'][:12]}"]
    speech = comparison.speech_label(scores)
    if speech:
        lines.append(speech)
    if not scores['complete']:
        lines.append('Incomplete run. Compare coverage before interpreting accuracy or speed.')
    lines.append('Exact and failure rates use attempts. Word error and timing use successes.')
    for entry in scores['reports']:
        name = ''.join(c if c.isprintable() else '?' for c in entry['app']['name'])
        s = entry['summary']
        m = s['model']
        exact = f"{s['exact']}/{s['attempts']} exact" if s['attempts'] else 'No attempts'
        lines += [
            f"\n{name} · {s['successes']}/{s['planned']} successful · {_percent(m['failure_rate'])} failures",
            f"  {exact} · {_percent(m['script_wer_on_success'])} script WER"
            f" · {_percent(s['wer_on_success'])} target WER"]
        if s['successes'] < s['planned']:
            lines.append(f"  {s['errors']} errors · {s['timeouts']} timeouts · {s['unattempted']} unattempted")
        if s['critical_details']:
            d = s['critical_details']
            lines.append(f"  Critical details · {d.get('match', 0)} matched · {d.get('mismatch', 0)} wrong"
                         f" · {d.get('review', 0)} to review")
        if 'consistency' in s:
            c = s['consistency']
            lines.append(f"  Changed across rounds · {c['changed_clips']}/{c['complete_clips']} complete clips")
        if 'judgments' in s:
            j = s['judgments']
            lines.append(f"  Blind review · {j['sendable']} sendable · {j['edit']} edit · {j['critical']} critical")
        if provider == 'livekit':
            lines.append(f"  First text p50 {milliseconds(m['first_text_ms_p50'])}"
                         f" · Finalization p50 {milliseconds(m['finalize_ms_p50'])}")
        lines.append(f"  Elapsed p50 {milliseconds(m['elapsed_ms_p50'])}"
                     f" · Real-time factor {factor(m['real_time_factor'])}")
        lines.append(f"  Estimated USD · {amount(m['estimated_usd_per_hour'])} per audio hour"
                     f" · {amount(m['estimated_cost_usd'])} for attempts")
    if provider == 'livekit':
        lines.append('\nStream elapsed includes paced audio. Finalization starts at end of input.')
    else:
        lines.append('\nFile elapsed includes local process startup.')
    lines.append('Estimates use supplied rates and full attempted audio. A dash means unavailable.')
    return '\n'.join(lines)
