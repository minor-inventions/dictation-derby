"""Standalone 0.10 comparison and trend reports. Never include draft text."""
from html import escape

import race_html


_STYLE = """
.pill{display:inline-block;padding:.15rem .65rem;border-radius:1rem;letter-spacing:.04em;
 font-size:.8rem;font-weight:700;color:#68450b;background:#fff1c8}
.pass{color:#005844;background:#cff4e4}.fail{color:#872912;background:#ffe1d7}
h1 .pill{font-size:1.15rem;vertical-align:middle;padding:.45rem .9rem}
article svg{display:block;width:100%;margin-top:.85rem}
article .range{font-size:.85rem;color:var(--muted)}
"""
_FLAGS = {
    'loss': 'Lost exact match', 'regression': 'Lost critical detail',
    'failure': 'Failed trial', 'review': 'Check detail', 'more_word_errors': 'More word errors',
    'sendability_loss': 'Lost sendability', 'critical_vote': 'New critical vote',
    'slower': 'Slower trial',
}


def _clean(value):
    # A CI log may treat embedded newlines or workflow commands as instructions.
    return ''.join(c if c.isprintable() else ' ' for c in value).replace('::', '∷').replace('##[', '# #[')


def _badge(decision):
    if decision == 'info':
        return '<small>Info</small>'
    status = {'pass': 'pass', 'fail': 'fail', 'inconclusive': 'inconclusive'}[decision]
    return f'<span class="pill {status}">{status.upper()}</span>'


def _page(title, heading, subheading, content):
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title} · Dictation Derby</title><style>{race_html.STYLE}{_STYLE}</style></head>
<body><header><div>
<div class="brand"><strong>Dictation Derby</strong><span>{title}</span></div>
<h1>{heading}</h1><p>{subheading}</p></div></header><main>{content}</main>
<footer>Check labels before sharing. A dash means the measurement is unavailable.</footer>
</body></html>"""


def _value(value, unit, signed=False, precise=False):
    if value is None:
        return '—'
    number = f'{value:.2f}'.rstrip('0').rstrip('.')
    if (precise or number in ('0', '-0', '100')) and float(number) != value:
        number = f'{value:.14g}'
    return ('+' if signed and value > 0 else '') + number + {'count': '', '%': '%', 'ms': ' ms', 'pp': ' pp'}[unit]


def _change(metric):
    delta = metric['delta']
    if delta is None:
        return '—'
    if metric['key'] == 'critical':
        return _value(delta, 'count') + ' new'
    unit = metric['unit']
    # Show a small breach even if the ordinary rounding would hide it.
    def near_limit(value):
        return metric['status'] == 'fail' and round(abs(value), 2) <= metric['limit']
    text = _value(delta, 'pp' if unit == '%' else unit, signed=True, precise=unit == '%' and near_limit(delta))
    if unit == 'ms' and metric['baseline']:
        relative = 100 * delta / metric['baseline']
        text += ' (' + _value(relative, '%', signed=True, precise=near_limit(relative)) + ')'
    return text


_RULES = {
    'max_wer_increase_pp': ('Max rise', 'pp'),
    'max_exact_drop_pp': ('Max drop', 'pp'),
    'max_sendable_drop_pp': ('Max drop', 'pp'),
    'max_latency_increase_percent': ('Max rise', '%'),
    'max_new_critical_errors': ('Max new', 'count'),
    'min_completion_percent': ('Min', '%'),
    'min_groups': ('Min', 'count'),
}


def _measurements(result):
    for metric in result['metrics']:
        limit = '—'
        if metric['rule']:
            name, unit = _RULES[metric['rule']]
            limit = name + ' ' + _value(metric['limit'], unit, precise=True)
        near_min = (metric['key'] == 'completion' and metric['status'] == 'fail'
                    and round(metric['candidate'], 2) >= metric['limit'])
        yield (_clean(metric['label']), _value(metric['baseline'], metric['unit']),
               _value(metric['candidate'], metric['unit'], precise=near_min), _change(metric), limit)


def _cases(result):
    for i, case in enumerate(result['cases'], 1):
        label = _clean(case['id'])
        if result['protocol'] == 'human-v1':
            label = f"Clip {case['clip']:03d}" if 'clip' in case else f'Case {i}'
        yield label, str(case['repeat']), ', '.join(_FLAGS[f] for f in case['flags'])


def _table(headers, rows, left):
    widths = [max(map(len, column)) for column in zip(headers, *rows)]
    return ['  '.join(value.ljust(width) if i in left else value.rjust(width)
                      for i, (width, value) in enumerate(zip(widths, row))).rstrip()
            for row in [headers, *rows]]


_HEADERS = ('Metric', 'Baseline', 'Candidate', 'Change', 'Limit', 'Result')


def render(result):
    """Short, log-safe verdict with the first eight flagged trials."""
    lines = [f"Derby check · {result['decision'].upper()} · {_clean(result['protocol'])} · {_clean(result['mode'])}",
             f"  Baseline   {_clean(result['baseline']['name'])}",
             f"  Candidate  {_clean(result['candidate']['name'])}", '']
    rows = [(*row, metric['status'].upper()) for row, metric in zip(_measurements(result), result['metrics'])]
    lines.extend(_table(_HEADERS, rows, {0, 5}))
    for metric in result['metrics']:
        if metric['reason'] and metric['status'] != 'info':
            lines.append(f"  {_clean(metric['label'])} · {_clean(metric['reason'])}")
    lines.extend('  Warning · ' + _clean(w) for w in result['warnings'])
    if result['cases']:
        lines.append(f"\nFlagged trials · {len(result['cases'])}")
        for i, (label, repeat, flags) in enumerate(_cases(result)):
            if i == 8:
                lines.append(f"  {len(result['cases']) - 8} more in JSON or HTML.")
                break
            lines.append(f'  {label} · round {repeat} · {flags}')
    return '\n'.join(lines)


def html(result):
    """Show the evidence behind a check, including every flagged trial."""
    rows = []
    for (label, *values), metric in zip(_measurements(result), result['metrics']):
        status = _badge(metric['status'])
        if metric['reason']:
            status += '<small>' + race_html._label(metric['reason']) + '</small>'
        rows.append((race_html._label(label), [*map(escape, values), status]))
    content = [
        '<section><h2>Quality thresholds</h2>',
        '<p class="note">Change is candidate minus baseline. Percentage rates use percentage points (pp). '
        'New critical errors count regressions even when other errors were fixed.</p>',
        race_html._table('Threshold results', _HEADERS, rows),
        '</section>']
    if result['warnings']:
        content.append('<section class="notice"><h3>Test conditions</h3>' +
                       ''.join(f'<p>{race_html._label(w)}</p>' for w in result['warnings']) + '</section>')
    if result['cases']:
        rows = [(race_html._label(label), [repeat, escape(flags)]) for label, repeat, flags in _cases(result)]
        content += [f'<section><h2>Flagged trials · {len(rows)}</h2>',
                    '<p class="note">A flag identifies a trial to inspect. The thresholds above determine the verdict.</p>',
                    race_html._table('Flagged trials', ['Clip', 'Round', 'Reason'], rows), '</section>']
    content.append('<section><h2>Inputs</h2><div class="cards">')
    for key in ('baseline', 'candidate'):
        side = result[key]
        content.append(f'<article><small>{key.title()}</small><h3>{race_html._label(side["name"])}</h3>'
                       f'<p class="note">SHA-256 <code>{escape(side["input_sha256"])}</code></p></article>')
    content.append('</div></section>')
    subtitle = (f"Compared with {race_html._label(result['baseline']['name'])} · "
                f"{race_html._label(result['protocol'])} · {race_html._label(result['mode'])} · "
                + race_html._count(result['repeats'], 'round'))
    heading = race_html._label(result['candidate']['name']) + ' ' + _badge(result['decision'])
    return _page('Regression check', heading, subtitle, ''.join(content))


_HISTORY = [('wer', 'Word error', '%'), ('exact', 'Exact', '%'), ('sendable', 'Sendable', '%'),
            ('latency', 'Median latency', 'ms'), ('new', 'New critical errors', 'count'),
            ('completion', 'Completion', '%')]


def _columns(rows):
    for key, label, unit in _HISTORY:
        values = [r['new_critical_errors'] if key == 'new' else r['metrics'].get(key) for r in rows]
        if any(v is not None for v in values):
            yield (label, unit, values)


def _records(rows, columns):
    for i, row in enumerate(rows):
        yield (str(i + 1), _clean(row['timestamp'][:19].replace('T', ' ')), _clean(row['candidate_sha256'][:12]),
               _clean(row.get('candidate_label_sha256', '—')[:8]), _clean(row.get('policy_sha256', '—')[:8]),
               row['decision'].upper(), *(_value(values[i], unit) for _, unit, values in columns))


def _headings(columns):
    return ['#', 'Saved (UTC)', 'Report SHA', 'Selection', 'Policy', 'Result', *(label for label, _, _ in columns)]


def _policy_note(rows):
    if len({r.get('policy_sha256') for r in rows}) > 1:
        return 'Policy changed. Check the policy IDs before comparing verdicts.'
    return ''


def history(rows):
    if not rows:
        return 'No recorded checks.'
    columns = list(_columns(rows))
    lines = _table(_headings(columns), list(_records(rows, columns)), {1, 2, 3, 4, 5})
    note = _policy_note(rows)
    return '\n'.join([note, *lines] if note else lines)


def _trend(label, unit, values):
    """Plot runs at equal spacing. Never connect points across missing observations."""
    observed = [v for v in values if v is not None]
    lo, hi = min(observed), max(observed)
    precise = hi != lo and _value(lo, unit) == _value(hi, unit)

    def show(value):
        return _value(value, unit, precise=precise)

    points = []
    path = []
    command = 'M'
    for i, v in enumerate(values):
        if v is None:
            command = 'M'
            continue
        x = 8 + i * 284 / (len(values) - 1) if len(values) > 1 else 150
        y = 42 if hi == lo else 76 - 68 * ((v - lo) / (hi - lo))
        path.append(f'{command}{x:.2f},{y:.2f}')
        command = 'L'
        points.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="3.5">'
                      f'<title>Check {i+1} · {show(v)}</title></circle>')
    return f"""<article><h3>{label}</h3>
<div class="spread score"><span class="big">{show(values[-1])}</span><small>Latest</small></div>
<svg role="img" aria-label="{label} by check, values in the table below" viewBox="0 0 300 84">
<path d="M8 8H292 M8 42H292 M8 76H292" stroke="#d4dedb" stroke-dasharray="3 4"></path>
<path d="{' '.join(path)}" fill="none" stroke="#006853" stroke-width="2"></path>
<g fill="#006853">{''.join(points)}</g></svg>
<div class="spread range"><span>Low {show(lo)}</span><span>High {show(hi)}</span></div></article>"""


def history_html(rows):
    if not rows:
        return _page('Check history', 'No recorded checks', '', '')
    columns = list(_columns(rows))
    cards = ''.join(_trend(*column) for column in columns)
    records = []
    for n, timestamp, digest, selection, policy, verdict, *cells in _records(rows, columns):
        identifiers = [f'<code>{escape(x)}</code>' for x in (digest, selection, policy)]
        records.append((f'Check {n}', [escape(timestamp), *identifiers, _badge(verdict.lower()), *cells]))
    note = _policy_note(rows)
    content = f'<p class="notice">{note}</p>' if note else ''
    if cards:
        content += ('<section><h2>Candidate trends</h2>'
                    '<p class="note">Each chart runs from oldest to newest on its own scale. Gaps indicate missing '
                    'measurements. New critical errors are relative to the saved baseline.</p>'
                    f'<div class="cards">{cards}</div></section>')
    content += ('<section><h2>Recorded checks</h2>'
                '<p class="note">The short hashes identify each candidate report, selected label and policy.</p>'
                + race_html._table('Check history', _headings(columns), records) + '</section>')
    subtitle = 'Baseline SHA-256 · <code>' + escape(rows[0]['baseline_sha256']) + '</code>'
    return _page('Check history', race_html._count(len(rows), 'check'), subtitle, content)
