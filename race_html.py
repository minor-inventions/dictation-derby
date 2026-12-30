"""Render scored Derby reports as one offline page, without the raw input."""
from collections import Counter
from html import escape
import os
import sys

import comparison
import model_scores
import pipeline_report
import study

# Never embed score objects, raw metadata, or trial text in the document.
# Values from reports go only into escaped text nodes or numeric formats.
SUITES = {
    'v1': 'Six-clip check', 'developer-v1': 'Developer dictation',
    'human-v1': 'Human speech', 'detail-v1': 'Names and quantities',
}
MODES = {
    'native-key-event': 'Mac dictation', 'live-stop-request': 'Live hooks',
    'offline-text': 'Offline text', 'native-simulation': 'Simulation',
    'fixture-launch': 'Scripted demo', 'model-race': 'Model race',
    'pipeline-race': 'Pipeline race',
}
STYLE = """
*{box-sizing:border-box}
:root{--ink:#122c35;--muted:#49606a;--sea:#006853;--rust:#9b3623;--line:#d4dedb;--paper:#f4f6f3}
body{margin:0;background:var(--paper);color:var(--ink);font:1rem/1.5 system-ui,sans-serif;
 font-variant-numeric:tabular-nums;overflow-wrap:anywhere}
main,header>div,footer{width:min(1120px,92%);margin:auto}
header{background:#103039;color:white;border-bottom:5px solid #75e3bb;padding:1.6rem 0 2rem}
.brand,.spread{display:flex;gap:.6rem;align-items:center;flex-wrap:wrap;justify-content:space-between}
.brand{font-size:.78rem;font-weight:700;letter-spacing:.1em;text-transform:uppercase}
.brand strong:before{content:"";display:inline-block;width:32px;height:16px;margin-right:12px;
 background:conic-gradient(#75e3bb 25%,transparent 0 50%,#75e3bb 0 75%,transparent 0) 0 0/16px 16px;vertical-align:middle}
h1,h2,h3,p{margin:0}h1{font-size:clamp(2rem,6vw,3.65rem);letter-spacing:-.04em;line-height:1.1;margin:1.5rem 0 .6rem}
h2{font-size:1.55rem;letter-spacing:-.025em}h3{font-size:1.2rem}
header p{color:#dcebe8}section{margin:2rem 0}
.notice{margin-top:1rem;background:#fff1c8;color:#65440c;border-left:4px solid #b67b08;padding:.9rem 1.2rem}
.notice.delta{background:#e1f2ea;color:var(--ink);border-color:var(--sea);margin-bottom:.5rem}
.notice.error{color:#782b1c;background:#ffebe3;border-color:var(--rust)}
.note,small,footer{color:var(--muted);font-size:.915rem}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,18rem),1fr));gap:1rem;margin-top:1rem}
article,.frame,details{background:white;border:1px solid var(--line);border-radius:.8rem;min-width:0}
article{padding:1.25rem}article p{font-size:.915rem;margin-top:.55rem}
.big{font-weight:700;font-size:2rem;letter-spacing:-.03em;line-height:1.15}
.score{margin-top:1.2rem;align-items:baseline}
progress{display:block;width:100%;height:.6rem;margin:.6rem 0 1rem;appearance:none;
 border:0;border-radius:1rem;background:#e6ebe9;overflow:hidden;color:var(--sea)}
progress::-webkit-progress-bar{background:#e6ebe9}
progress::-webkit-progress-value{background:var(--sea)}
progress::-moz-progress-bar{background:var(--sea)}
.good{color:var(--sea)}.bad{color:var(--rust);font-weight:650}
dl{display:grid;grid-template-columns:1fr auto;gap:.3rem;margin:0}
dt{color:var(--muted)}dd{margin:0;font-weight:650}
article .sub{padding-top:.7rem;margin-top:.8rem;border-top:1px solid var(--line)}
.frame{overflow:auto;margin-top:1rem}
table{border-collapse:separate;border-spacing:0;width:100%;text-align:right;font-size:.92rem}
th,td{padding:.75rem .95rem;border-top:1px solid var(--line);vertical-align:top;min-width:6rem}
thead th{font-size:.83rem;background:#ecf1ee;border-top:0;vertical-align:bottom}
th:first-child{text-align:left;min-width:9rem;position:sticky;left:0;max-width:40vw}
.frame+h3{margin-top:1.25rem}
tbody th{background:white}tbody tr:hover>*{background:#f1f8f4}
td small{display:block;font-size:.83rem}tr.total>*{background:#e8f4ee;font-weight:700}
details{margin-top:1rem}summary{font-weight:650;padding:1rem;cursor:pointer}
details .frame{border:none;border-radius:0;margin:0}
:focus-visible{outline:3px solid #176ab8;outline-offset:-3px}
footer{border-top:1px solid var(--line);padding:1.25rem 0 2rem}footer p+p{margin-top:.5rem}
@media(max-width:560px){article{padding:1rem}th,td{padding:.65rem}th:first-child{min-width:7rem}}
@media print{
 body,header,header p{background:white;color:black;font-size:10pt}
 .frame{overflow:visible}th,td,th:first-child{position:static;min-width:0;padding:.4em}
 article,tr,summary{break-inside:avoid}h2,h3{break-after:avoid}main,header>div,footer{width:100%}
}
"""


def _label(value):
    return '<bdi>' + escape(''.join(c if c.isprintable() else ' ' for c in value)) + '</bdi>'


def _count(n, unit):
    return f'{n:d} {unit}' + ('' if n == 1 else 's')


def _percent(value):
    if value is None:
        return '—'
    # A full human suite can have 2,560 attempts. Keep one missed trial visible.
    if 0 < value < .0005:
        return '&lt;0.05%'
    return f'{value:.2%}' if .9995 <= value < 1 else f'{value:.1%}'


def _table(caption, columns, rows):
    """Wrap a table in a named, keyboard-scrollable region for narrow screens."""
    head = ''.join(f'<th scope="col">{column}</th>' for column in columns)
    body = []
    for name, values in rows:
        cells = ''.join(f'<td>{value}</td>' for value in values)
        style = ' class="total"' if name == 'All categories' else ''
        body.append(f'<tr{style}><th scope="row">{name}</th>{cells}</tr>')
    return (f'<div class="frame" role="region" tabindex="0" aria-label="{escape(caption)}">'
            f'<table aria-label="{escape(caption)}"><thead><tr>{head}</tr></thead>'
            f'<tbody>{"".join(body)}</tbody></table></div>')


def _models(entries):
    quality, performance = [], []
    providers = {e['summary']['model']['provider'] for e in entries}
    streams = 'livekit' in providers
    timing_note = 'File timing includes process startup.' if 'local' in providers else ''
    if streams:
        timing_note += (' Stream timing includes paced input. First text is measured from stream start. '
                        'Finalization begins at end of input.')
    for entry in entries:
        name = _label(entry['app']['name'])
        s = entry['summary']
        m, d = s['model'], s['critical_details']
        details = (f"{d.get('match', 0)} matched<small>{d.get('mismatch', 0)} wrong · "
                   f"{d.get('review', 0)} to review</small>") if d else '—'
        exact = (f"{_percent(s['exact_per_attempt'])}<small>{s['exact']}/{s['attempts']}</small>"
                 if s['attempts'] else 'No attempts')
        quality.append((name, [
            f"{s['successes']}/{s['planned']}<small>{_percent(m['coverage'])}</small>",
            f"{_percent(m['failure_rate'])}<small>{s['errors']} errors · {s['timeouts']} timeouts</small>",
            _percent(m['script_wer_on_success']), _percent(s['wer_on_success']),
            exact, details]))
        times = [model_scores.milliseconds(m[k + '_p50']) for k in model_scores.TIMINGS
                 if k == 'elapsed_ms' or streams]
        performance.append((name, [model_scores.PROVIDERS[m['provider']], *times,
                                   model_scores.factor(m['real_time_factor']),
                                   model_scores.amount(m['estimated_usd_per_hour']),
                                   model_scores.amount(m['estimated_cost_usd'])]))
    columns = ['Model', 'Input', 'Elapsed p50']
    if streams:
        columns.extend(['First text p50', 'Finalization p50'])
    columns.extend(['Real-time factor', 'USD/hour', 'USD for attempts'])
    return ('<section><h2>Model leaderboard</h2>'
            '<p class="note">Coverage counts successes out of scheduled trials. Failure and exact rates use '
            'attempts. Word error rates (WER) use successes. Script WER checks the synthesis script '
            'when available. Target WER and exact matches check the intended final text.</p>'
            + _table('Model accuracy and reliability',
                     ['Model', 'Coverage', 'Failed', 'Script WER', 'Target WER', 'Exact', 'Critical details'],
                     quality)
            + '</section><section><h2>Timing and estimated cost</h2>'
            '<p class="note">Timing uses successful trials. Real-time factor divides total elapsed time by '
            f'audio duration. {timing_note}</p>'
            + _table('Model timing and estimated cost', columns, performance)
            + '<p class="note">Hourly estimates use 60 minutes of audio. Estimates for attempts use '
            'the full duration of every attempted clip, including failures. Actual bills may differ. '
            'A dash means unavailable.</p></section>')


def _change_count(value, style):
    return f'<b class="{style}">{value:d}</b>' if value else '0'


def _pipelines(entries):
    quality, changes, details, performance = [], [], [], []
    for entry in entries:
        s = entry['summary']
        p = s['pipeline']
        name = _label(entry['app']['name'])
        if p['model'] is None:
            name += '<br><small>Raw STT</small>'
        else:
            changes.append((name, [_label(p['source']), f"{p['paired_successes']:d}",
                                   _change_count(p['exact_gains'], 'good'),
                                   _change_count(p['exact_losses'], 'bad'),
                                   pipeline_report.improvement(p['wer_improvement']),
                                   f"{p['addition_flags']:d}"]))
            corrections = (f"Gains {p['self_correction_gains']:d} · losses {p['self_correction_losses']:d}"
                           f"<small>{_count(p['self_correction_pairs'], 'pair')}</small>"
                           if p['self_correction_pairs'] else '—')
            details.append((name, [f"{p['critical_preserved']:d}", f"{p['critical_recovered']:d}",
                                   _change_count(p['critical_lost'], 'bad'),
                                   f"{p['critical_review']:d}", corrections]))
        exact = (f"{_percent(s['exact_per_attempt'])}<small>{s['exact']:d}/{s['attempts']:d}</small>"
                 if s['attempts'] else 'No attempts')
        quality.append((name, [f"{s['successes']:d}/{s['planned']:d}<small>{_percent(p['coverage'])}</small>",
                               exact, _percent(s['wer_on_success']), model_scores.milliseconds(p['total_ms_p50']),
                               model_scores.amount(p['estimated_cost_usd'])]))
        times = [model_scores.milliseconds(p[key]) for key in ('stt_ms_p50', 'cleanup_ms_p50', 'total_ms_p50')]
        costs = [model_scores.amount(p[key]) for key in ('estimated_stt_cost_usd', 'estimated_cleanup_cost_usd',
                                                         'estimated_cost_usd', 'estimated_usd_per_hour')]
        performance.append((name + f'<br><small>{pipeline_report.input_label(p)}</small>', [*times, *costs]))
    output = ['<section><h2>Pipeline leaderboard</h2>'
              '<p class="note">Coverage counts successes out of scheduled trials. Exact matches use attempts. '
              'Target word error rate (WER) and timing use successes. A dash means unavailable or inapplicable.</p>',
              _table('Pipeline accuracy and reliability',
                     ['Pipeline', 'Coverage', 'Exact', 'Target WER', 'Total p50', 'Est. USD'], quality),
              '</section>']
    if changes:
        output.extend([
            '<section><h2>What cleanup changed</h2>'
            '<p class="note">Each cleanup is compared with its own raw STT on successful pairs. '
            'Gains became exact. Losses were exact before cleanup. Positive WER improvement means fewer '
            f'word errors, in percentage points (pp). {pipeline_report.ADDITIONS}</p>',
            _table('Cleanup vs raw STT', ['Pipeline', 'Raw STT', 'Pairs', 'Exact gains', 'Exact losses',
                                          'WER improvement', 'Review flags'], changes),
            '<h3>Critical details and self-corrections</h3>'
            '<p class="note">Detail counts cover only selected checks. Self-corrections show exact gains '
            'and losses for clips where the speaker corrected themselves.</p>',
            _table('Preservation of critical details', ['Pipeline', 'Preserved', 'Recovered', 'Lost',
                                                         'To review', 'Self-corrections'], details), '</section>'])
    output.extend(['<section><h2>Timing and estimated cost</h2>',
                   f'<p class="note">{pipeline_report.TIMING} {pipeline_report.COST}</p>',
                   _table('Pipeline timing and estimated cost',
                          ['Pipeline', 'STT p50', 'Cleanup p50', 'Total p50', 'STT USD', 'Cleanup USD',
                           'Total USD', 'USD/hour'], performance), '</section>'])
    return ''.join(output)


def _card(entry):
    app, s = entry['app'], entry['summary']
    meta = []
    if app.get('version'):
        meta.append(_label(app['version']))
    if app.get('processing') in ('local', 'cloud', 'hybrid', 'unknown'):
        meta.append(escape(app['processing']))
    fraction = s['exact_per_attempt']
    exact = f'{s["exact"]:d}/{s["attempts"]:d} exact' if s['attempts'] else 'No attempts'
    output = [
        f'<article><h3>{_label(app["name"])}</h3><small>{" · ".join(meta)}</small>',
        f'<div class="spread score"><strong class="big">{_percent(fraction)}</strong>'
        f'<span>{exact}</span></div>',
    ]
    if fraction is not None:
        output.append(f'<progress value="{fraction:.8f}" max="1" aria-label="Exact match rate"></progress>')
    stats = [('Successful', f'{s["successes"]:d}/{s["planned"]:d}'),
             ('Word error rate', _percent(s['wer_on_success']))]
    for key, label in [('first_ms', 'First text p50'), ('wait_ms', 'Final text p50')]:
        times = sorted(t[key] for t in entry['trials'] if key in t)
        if times:
            stats.append((label, f'{times[(len(times)-1)//2]:.1f} ms'))
    if 'pairs_matched' in s:
        stats.append(('Contrast pairs', f'{s["pairs_matched"]:d}/{s["pairs_planned"]:d}'))
    if 'wait_and_edit_minutes_per_100' in s:
        stats.append(('Wait and edit per 100', f'{s["wait_and_edit_minutes_per_100"]:.2f} min'))
    output.append('<dl>' + ''.join(f'<dt>{k}</dt><dd>{v}</dd>' for k, v in stats) + '</dl>')
    if s['successes'] != s['planned']:
        output.append(f'<p class="bad">{s["errors"]:d} errors · {s["timeouts"]:d} timeouts · '
                      f'{s["unattempted"]:d} unattempted</p>')
    checks = s.get('critical_details') or Counter(s.get('details', {}).values())
    if checks:
        output.append(f'<p class="sub"><b>Critical details</b><br>{checks.get("match", 0):d} matched · '
                      f'{checks.get("mismatch", 0):d} wrong · {checks.get("review", 0):d} to review</p>')
    for bucket, d in s.get('by_duration', {}).items():
        length = '30–120 s' if bucket == 'long' else 'Under 30 s'
        output.append(f'<p class="sub"><b>{length}</b> · {d["successes"]:d}/{d["planned"]:d} successful'
                      f' · {d["exact"]:d} exact · {_percent(d["wer_on_success"])} word error rate</p>')
    if 'judgments' in s:
        votes = s['judgments']
        output.append(f'<p><b>Blind review</b><br>{votes["sendable"]:d} sendable · '
                      f'{votes["edit"]:d} need edits · {votes["critical"]:d} critical errors</p>')
    if 'consistency' in s:
        c = s['consistency']
        if c['complete_clips']:
            output.append(f'<p>Output varied on {c["changed_clips"]:d}/{c["complete_clips"]:d} complete clips.</p>')
    return ''.join(output) + '</article>'


METRICS = {
    'exact_pp': ('Exact matches', 'pp'),
    'sendable_pp': ('Sendable drafts', 'pp'),
    'wait_ms': ('Mean final wait', 'ms'),
    'wait_and_edit_minutes_per_100': ('Wait and edit per 100', 'min'),
}


def _intervals(scores):
    rows = []
    for pair in scores['paired']:
        for key, (name, unit) in METRICS.items():
            if key not in pair['metrics']:
                continue
            metric = pair['metrics'][key]
            bounds = metric['ci95']
            interval = ('Too few groups' if bounds is None
                        else f'{bounds[0]:+.2f} to {bounds[1]:+.2f} {unit}')
            if metric['inconclusive']:
                interval += '<small>Inconclusive</small>'
            rows.append((_label(pair['candidate']), [name, f'{metric["delta"]:+.2f} {unit}', interval]))
    group = study.group_unit(scores['protocol'], scores.get('speech', {}))
    subject = {'model-race': 'model', 'pipeline-race': 'pipeline'}.get(scores['mode'], 'app')
    return ('<section><h2>Paired differences</h2>'
            f'<p class="note">Each {subject} minus {_label(scores["paired"][0]["baseline"])}. '
            'Positive percentage points (pp) favor the candidate. Negative times favor the candidate. '
            f'Exploratory bootstrap intervals keep rounds together in {_count(scores["paired"][0]["units"], group)}.</p>'
            + _table('Paired estimates', ['Candidate', 'Measure', 'Difference', '95% interval'], rows)
            + '</section>')


def _categories(pair, label):
    keys = ['wins', 'losses', 'ties']
    columns = ['Category', 'Wins', 'Losses', 'Ties']
    note = 'No automatic critical-detail checks for these clips.'
    if pair['protocol'] != 'human-v1' or any(
            t[side]['detail'] for t in pair['trials'] for side in ('baseline', 'candidate')):
        keys.extend(['regressions', 'recoveries', 'reviews'])
        columns.extend(['Details lost', 'Recovered', 'To review'])
        note = ('Details lost or recovered count changes between a match and a mismatch. '
                'Ambiguous details need review.')
    rows = [(label(k), [f'{v[key]:d}' for key in keys]) for k, v in pair['by_category'].items()]
    rows.append(('All categories', [f'{pair["totals"][key]:d}' for key in keys]))
    differences = []
    for key, name, unit in [('exact_pp', 'Exact', 'pp'), ('wer_pp', 'Word error', 'pp'),
                            ('mean_first_ms', 'Mean first text', 'ms'), ('mean_wait_ms', 'Mean final wait', 'ms')]:
        value = pair['deltas'][key]
        if value is not None:
            differences.append(f'{name} <b>{value:+.2f} {unit}</b>')
    candidate, base = _label(pair['candidate']['name']), _label(pair['baseline']['name'])
    return (f'<section><h2>{candidate} vs {base}</h2>'
            f'<p class="note">{candidate} wins a trial when only its draft is exact. '
            f'Ties include two imperfect drafts. {note}</p>'
            + f'<p class="notice delta">{candidate} minus {base} &nbsp;·&nbsp; ' + ' &nbsp;·&nbsp; '.join(differences)
            + '</p><p class="note">pp means percentage points. Lower word error and shorter waits are better.</p>'
            + _table('Head-to-head results by category', columns, rows) + '</section>')


def _category_summary(entries, label, subject):
    # Solo, scripted or incomplete runs still have useful category diagnostics.
    rows = []
    for entry in entries:
        summary = entry['summary']
        for key, c in summary.get('by_category', {}).items():
            rows.append((label(key), [_label(entry['app']['name']),
                                      f'{c.get("successes", 0):d}/{c["planned"]:d}',
                                      f'{c.get("exact", 0):d}']))
        for key, c in summary.get('by_kind', {}).items():
            n = sum(c.get(k, 0) for k in ('match', 'mismatch', 'review'))
            rows.append((label(key), [_label(entry['app']['name']),
                                      f'{n:d}/{sum(c.values()):d}', f'{c.get("match", 0):d}']))
    if not rows:
        return ''
    measure = 'Detail matches' if 'by_kind' in entries[0]['summary'] else 'Exact'
    return ('<section><h2>Categories</h2>' +
            _table('Category results', ['Category', subject, 'Successful', measure], rows) + '</section>')


def _cell(entry, i):
    trial = entry['trials'][i]
    if trial['status'] != 'ok':
        return f'<span class="bad">{escape(trial["status"].capitalize())}</span>'
    edits = trial['character_edits']
    parts = ['<b class="good">Exact</b>' if not edits else _count(edits, 'edit')]
    detail = trial.get('detail') or entry['summary'].get('details', {}).get(trial['id'])
    if detail:
        parts.append({'match': '<small>Detail matched</small>',
                      'mismatch': '<small class="bad">Wrong detail</small>',
                      'review': '<small>Review detail</small>'}[detail])
    if 'judgment' in trial:
        parts.append({'critical': '<small class="bad">Critical error</small>',
                      'edit': '<small>Needs edits</small>',
                      'sendable': '<small>Sendable</small>'}[trial['judgment']])
    if 'wait_ms' in trial:
        parts.append(f'<small>{trial["wait_ms"]:.1f} ms</small>')
    if 'total_ms' in trial:
        parts.append(f'<small>Total {model_scores.milliseconds(trial["total_ms"])}</small>')
        if trial.get('exact_change') == 'gain':
            parts.append('<small class="good">Fixed by cleanup</small>')
        elif trial.get('exact_change') == 'loss':
            parts.append('<small class="bad">Lost exact match in cleanup</small>')
        if trial.get('critical_change') == 'lost':
            parts.append('<small class="bad">Detail lost in cleanup</small>')
        elif trial.get('critical_change') == 'recovered':
            parts.append('<small class="good">Detail recovered in cleanup</small>')
        if trial.get('addition_flag'):
            parts.append('<small class="bad">Review possible addition</small>')
    if 'elapsed_ms' in trial:
        parts.append(f'<small>Elapsed {model_scores.milliseconds(trial["elapsed_ms"])}</small>')
        if 'finalize_ms' in trial:
            parts.append(f'<small>Finalization {model_scores.milliseconds(trial["finalize_ms"])}</small>')
    return ''.join(parts)


def _clips(entries, rounds, human, pair, category):
    size = len(entries[0]['trials']) // rounds
    output = ['<section><h2>Clip results</h2><p class="note">Edits count character changes. '
              'Critical checks cover selected details only.'
              + (' Times show final wait.' if any('wait_ms' in t for e in entries for t in e['trials']) else '')
              + '</p>']
    columns = ['Clip'] + [_label(e['app']['name']) for e in entries]
    show_outcome = len(entries) == 2 and pair and pair['complete'] and not pair['scripted']
    if show_outcome:
        columns.append('Second vs first')
    for number in range(rounds):
        rows = []
        for j in range(size):
            i = number * size + j
            trial = entries[0]['trials'][i]
            name = f'Clip {j+1:03d}' if human else _label(trial['id'])
            key = pair['trials'][i]['category'] if pair else trial.get('category')
            if key and (human or key != 'v1'):
                name += f'<br><small>{category(key)}</small>'
            if 'audio_seconds' in trial:
                name += f'<br><small>{trial["audio_seconds"]:.1f} s</small>'
            values = [_cell(entry, i) for entry in entries]
            if show_outcome:
                result = pair['trials'][i]
                outcome = {'win': '<b class="good">Win</b>', 'loss': '<b class="bad">Loss</b>',
                           'tie': 'Tie'}[result['outcome']]
                detail = {'regression': '<small class="bad">Detail lost</small>',
                          'recovery': '<small class="good">Detail recovered</small>',
                          'review': '<small>Review detail</small>', None: ''}[result['critical']]
                values.append(outcome + detail)
            rows.append((name, values))
        title = f'Round {number+1} of {rounds}'
        output.append(f'<details open><summary>{title}</summary>{_table(title, columns, rows)}</details>')
    return ''.join(output) + '</section>'


def render(scores: dict, pairs: list) -> str:
    """Return a standalone report from rescored data and within-run pairs."""
    mode, protocol = scores['mode'], scores['protocol']
    entries = scores['reports']
    rounds = scores.get('repeats', 1)
    size = entries[0]['summary']['planned'] // rounds
    scripted = mode in ('native-simulation', 'fixture-launch')
    complete = scores['complete']
    human = protocol == 'human-v1'
    track = scores.get('speech', {}).get('track')
    title = {'generated': 'Generated speech', 'community': 'Community recordings'}.get(track, SUITES[protocol])
    selection = scores.get('selection') is True
    models = mode == 'model-race'
    pipelines = mode == 'pipeline-race'
    subject = 'pipeline' if pipelines else 'model' if models else 'app'
    count_label = 'Baseline and candidate' if selection else _count(len(entries), subject)
    state = 'Complete' if complete else 'Incomplete'
    pacing = ' · Race' if scores.get('race') is True else ''
    parts = [f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title} · {MODES[mode]} · Dictation Derby</title><style>{STYLE}</style></head>
<body><header><div>
<div class="brand"><strong>Dictation Derby</strong><span>{MODES[mode]}{pacing} · {state}</span></div>
<h1>{title}</h1>
<p>{count_label} &nbsp;·&nbsp; {_count(size, "clip")} × {_count(rounds, "round")}
&nbsp;·&nbsp; {_count(size * rounds * len(entries), "scheduled trial")}</p>
</div></header><main>"""]
    speech = comparison.speech_label(scores)
    if speech:
        parts.append(f'<p class="notice delta">{escape(speech)}</p>')
    if scripted:
        parts.append('<p class="notice"><b>Scripted results.</b> These trials test the harness only. '
                     'Do not use them to compare products.</p>')
    if selection and not scripted:
        conditions = [escape(w) for w in pairs[0]['warnings'] if not w.startswith('Incomplete run.')]
        if conditions:
            parts.append('<p class="notice"><b>Test conditions</b><br>' + ' '.join(conditions) + '</p>')
    if not complete:
        warning = ('Cleanup counts cover successful pairs only. Use these for diagnosis.' if pipelines else
                   'Head-to-head comparisons are withheld.')
        parts.append(f'<p class="notice error"><b>Incomplete run.</b> Some trials failed or never started. '
                     f'{warning}</p>')
    if pipelines or models:
        parts.append(_pipelines(entries) if pipelines else _models(entries))
        parts.append(f'<details><summary>More {subject} diagnostics</summary>')
    parts.append('<section><h2>Run summary</h2>'
                 '<p class="note">Exact matches include punctuation and spacing and use all attempts. '
                 'Word error rates and median times use successful trials. A dash means unavailable.</p>'
                 '<div class="cards">')
    parts.extend(_card(entry) for entry in entries)
    parts.append('</div></section>')
    if pipelines or models:
        parts.append('</details>')

    field, unit = ('by_voice', 'Voice') if track == 'generated' else ('by_speaker', 'Speaker')
    rows = []
    fields = {'first_ms_p50': 'First text p50', 'wait_ms_p50': 'Final text p50'}
    if pipelines:
        fields = {'total_ms_p50': 'Total p50'}
    elif models:
        fields = {'elapsed_ms_p50': 'Elapsed p50'}
        if any(e['summary']['model']['provider'] == 'livekit' for e in entries):
            fields.update(first_text_ms_p50='First text p50', finalize_ms_p50='Finalization p50')
    for entry in entries:
        for i, group in enumerate(entry['summary'].get(field, []), 1):
            times = [model_scores.milliseconds(group.get(key)) for key in fields]
            rows.append((f'{unit} {i}', [_label(entry['app']['name']),
                         f"{group['successes']}/{group['planned']}", _percent(group['exact_per_attempt']),
                         _percent(group['wer_on_success']), *times]))
    if rows:
        heading = f'By {unit.lower()}'
        parts.append(f'<section><h2>{heading}</h2>'
                     + _table(heading, [unit, subject.title(), 'Successful', 'Exact', 'Word error',
                                        *fields.values()], rows) + '</section>')

    groups = {key: i for i, key in enumerate(entries[0]['summary'].get('by_category', {}), 1)}

    def category(key):
        return f'Group {groups[key]}' if human else _label(key)

    if complete and not scripted and pairs:
        parts.extend(_categories(pair, category) for pair in pairs)
    else:
        parts.append(_category_summary(entries, category, subject.title()))
    if complete and not scripted and scores.get('paired'):
        parts.append(_intervals(scores))
    parts.append(_clips(entries, rounds, human, pairs[0] if pairs else None, category))
    if 'noise_test' in scores:
        digest = scores['noise_test']['candidate_manifest']
        parts.append(f'<p class="note">Noise variant SHA-256 <code>{escape(digest)}</code></p>')
    parts.append(f"""</main><footer>
<p><strong>{protocol}</strong> · {mode} · {escape(scores["diagnostics"])}</p>
<p>Manifest SHA-256 &nbsp;<code>{escape(scores["manifest"])}</code></p>
<p>These results describe this sample only. Check {subject} labels and versions before sharing.</p>
</footer></body></html>""")
    return '\n'.join(parts)


def comparison_page(pair, entries):
    """Disambiguate two versions even when both apps have identical names."""
    scores = {k: pair[k] for k in ('mode', 'protocol', 'manifest', 'diagnostics', 'repeats', 'complete')}
    scores.update(selection=True, reports=[], speech=pair.get('speech', {}))
    if 'noise_test' in pair:
        scores['noise_test'] = pair['noise_test']
    display = dict(pair)
    for side, entry in zip(('baseline', 'candidate'), entries):
        label = side.title() + ' · ' + entry['app']['name']
        display[side] = dict(pair[side], name=label)
        scores['reports'].append(dict(entry, app=dict(entry['app'], name=label)))
    if 'paired' in pair:
        scores['paired'] = [dict(pair['paired'], baseline=display['baseline']['name'],
                                 candidate=display['candidate']['name'])]
    return render(scores, [display])


def save(path, page):
    data = page.encode('utf-8')
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'xb', opener=lambda p, flags: os.open(p, flags, 0o600)) as out:
        out.write(data)
    print(f'Saved {path}. Check labels before sharing.', file=sys.stderr)
