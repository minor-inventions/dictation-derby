"""Transcript-free reporting for raw speech recognition and cleanup pipelines."""
from model_scores import amount, milliseconds


TIMING = ('Total p50 uses the per-trial sum of STT and cleanup times. Other overhead is excluded. '
          'Replay reuses the original STT timing and cost.')
COST = ('Each pipeline estimate uses full attempted audio and reported cleanup tokens at supplied rates. '
        'Variants share STT work. Do not add the estimates together.')
ADDITIONS = ('Review flags count drafts with a normalized word absent from both raw STT and target. '
             'A flag alone does not establish an error.')


def input_label(pipeline):
    kind = 'Replay' if pipeline['kind'] == 'replay' else 'Full run'
    stt = {'livekit': 'LiveKit stream', 'local': 'Local file'}[pipeline['stt_provider']]
    if 'model' in pipeline and pipeline['model'] is None:
        return f'{kind} · {stt}'
    cleanup = {'livekit': 'LiveKit', 'local': 'local', 'builtin': 'built-in'}[pipeline['cleanup_provider']]
    return f'{kind} · {stt} · {cleanup} cleanup'


def improvement(value):
    return '—' if value is None else f'{100 * value:+.2f} pp'


def _label(name):
    return ''.join(c if c.isprintable() else '?' for c in name)


def render(scores):
    """Keep each source together with the cleanup variants run against it."""
    import comparison

    rounds = scores['repeats']
    lines = [f"Pipeline leaderboard · {scores['protocol']} · {scores['diagnostics']}",
             f"{rounds} round{'s' if rounds != 1 else ''} · manifest {scores['manifest'][:12]}"]
    speech = comparison.speech_label(scores)
    if speech:
        lines.append(speech)
    if not scores['complete']:
        lines.append('Incomplete run. Compare coverage before interpreting results.')
    lines.append(input_label(scores['pipeline_race']))
    lines.append('Exact uses attempts. Target WER and timing use successes.')
    lines.append('Cleanup changes use successful pairs with the same raw STT. Positive WER improvement is better.')
    for entry in scores['reports']:
        s = entry['summary']
        p = s['pipeline']
        name = _label(entry['app']['name'])
        exact = f"{s['exact']}/{s['attempts']} exact" if s['attempts'] else 'No attempts'
        wer = '—' if s['wer_on_success'] is None else f"{s['wer_on_success']:.2%}"
        lines.append(f"\n{name}{' (raw STT)' if p['model'] is None else ''} · "
                     f"{s['successes']}/{s['planned']} successful · {exact} · {wer} target WER")
        if s['successes'] < s['planned']:
            lines.append(f"  {s['errors']} errors · {s['timeouts']} timeouts · {s['unattempted']} unattempted")
        if p['model'] is not None:
            lines.append(f"  vs {_label(p['source'])} · {p['paired_successes']} paired successes · "
                         f"{improvement(p['wer_improvement'])} WER improvement")
            lines.append(f"  Exact gains {p['exact_gains']} · exact losses {p['exact_losses']} · "
                         f"possible additions to review {p['addition_flags']}")
            lines.append(f"  Critical details · {p['critical_preserved']} preserved · "
                         f"{p['critical_recovered']} recovered · {p['critical_lost']} lost · "
                         f"{p['critical_review']} to review")
            if p['self_correction_pairs']:
                lines.append(f"  Self-correction pairs {p['self_correction_pairs']} · "
                             f"exact gains {p['self_correction_gains']} · exact losses {p['self_correction_losses']}")
        elif s['critical_details']:
            d = s['critical_details']
            lines.append(f"  Critical details · {d.get('match', 0)} matched · {d.get('mismatch', 0)} wrong"
                         f" · {d.get('review', 0)} to review")
        if 'judgments' in s:
            j = s['judgments']
            lines.append(f"  Blind review · {j['sendable']} sendable · {j['edit']} edit · {j['critical']} critical")
        lines.append(f"  STT p50 {milliseconds(p['stt_ms_p50'])} · cleanup p50 {milliseconds(p['cleanup_ms_p50'])}"
                     f" · total p50 {milliseconds(p['total_ms_p50'])}")
        lines.append(f"  Estimated USD · {amount(p['estimated_stt_cost_usd'])} STT · "
                     f"{amount(p['estimated_cleanup_cost_usd'])} cleanup · {amount(p['estimated_cost_usd'])} total"
                     f" · {amount(p['estimated_usd_per_hour'])} per audio hour")
    lines.extend(['', ADDITIONS, TIMING, COST, 'A dash means unavailable or inapplicable.'])
    return '\n'.join(lines)
