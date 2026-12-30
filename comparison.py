"""Matched observations for two builds or two apps. No observed text in output."""
from collections import defaultdict
import hashlib

import conditions
import details
import diagnostics
import reports
import study
import suite


class ComparisonError(ValueError):
    """A message safe to show even with an untrusted report."""


class _Run:
    def __init__(self, raw, human_dir, version, scores=None):
        self.data = data = reports.loads(raw)
        if not isinstance(data, dict) or version not in diagnostics.VERSIONS:
            raise ComparisonError('Expected a raw report and known scorer.')
        self.sha = hashlib.sha256(raw).hexdigest()
        self.protocol = data.get('protocol')
        self.version = version
        self.repeats = data.get('repeats', 1)
        self.scores = scores
        self.speech = scores.get('speech', {}) if scores else {}
        if 'warmup' in data:
            reports.require_string(data['warmup'], 'warmup')
        if self.protocol != 'human-v1' and human_dir is not None:
            raise ComparisonError('--human-dir only applies to human-v1.')
        if self.protocol == 'detail-v1':
            self.clips = details.corpus()
            reports.validate(data, self.protocol, details.MANIFEST, [c['id'] for c in self.clips])
        elif scores is None:
            self.corpus = suite.checked(data, human_dir)
            self.speech = self.corpus.context
            if data['mode'] == 'pipeline-race':
                self.scores = scores = study.diagnose(raw, human_dir, version)
            if (suite.extended(data) or 'judgment_seed' in data) and version != diagnostics.VERSION:
                raise ComparisonError('Study reports require diagnostics-v2.')
        # Only the in-process report renderer passes freshly computed scores.
        # Never read scores, commands or file locations from the raw report.
        if scores is not None:
            if scores['input_sha256'] != self.sha or scores['diagnostics'] != version:
                raise ComparisonError('Scores do not match the input and scorer.')
            self.complete = scores['complete']
        else:
            planned = len(self.clips) if self.protocol == 'detail-v1' else len(self.corpus.rows) * self.repeats
            self.complete = all(len(e['trials']) == planned and
                                all(t['status'] == 'ok' for t in e['trials']) for e in data['reports'])

    def select(self, name, role):
        entries = self.data['reports']
        if name is None and len(entries) != 1:
            raise ComparisonError(f'Multiple apps in {role}. Select one with --{role}-app NAME.')
        for index, entry in enumerate(entries):
            if name is None or entry['app']['name'] == name:
                return self.score(index)
        raise ComparisonError(f'No app with the selected name in {role}.')

    def score(self, index):
        if self.scores is not None:
            return self.scores['reports'][index]
        entry = self.data['reports'][index]
        if self.protocol == 'detail-v1':
            return details.score(entry, self.clips, self.version)
        if suite.extended(self.data) or 'judgment_seed' in self.data:
            scored = study.score_app(entry, self.corpus, self.data['mode'], self.repeats,
                                     'judgment_seed' in self.data, 'review_seed' in self.data
                                     and suite.extended(self.data))
            if self.data['mode'] == 'model-race':
                import model_scores
                model_scores.enrich_entry(scored, entry, self.corpus, self.data['model_race']['provider'])
            return scored
        return diagnostics.score_app(entry, self.corpus.targets, self.data['mode'], self.version)


def _info(run, entry):
    app, summary = entry['app'], entry['summary']
    info = dict(name=app['name'], version=app.get('version'), input_sha256=run.sha,
                successes=summary['successes'], planned=summary['planned'], exact=summary['exact'])
    if 'model' in summary:
        info['model'] = summary['model']
    if 'pipeline' in summary:
        info['pipeline'] = summary['pipeline']
    return info


def _conditions(left, right, a, b):
    warnings = []
    if a.get('processing') != b.get('processing'):
        warnings.append('Processing modes differ.')
    if left is right:
        return warnings
    warnings.append('Separate runs can differ in cache, network or app state.')
    if left['mode'] == 'model-race':
        if left['model_race']['provider'] != right['model_race']['provider']:
            warnings.append('File and streamed audio have different clocks. Compare accuracy only.')
        if left['model_race']['timeout_seconds'] != right['model_race']['timeout_seconds']:
            warnings.append('Model trial timeouts differ.')

    if left['mode'] == 'pipeline-race':
        x, y = left['pipeline_race'], right['pipeline_race']
        if any(x[k] != y[k] for k in ('kind', 'stt_provider', 'cleanup_provider')):
            warnings.append('Pipeline run types or providers differ. Check stage timings.')
        if any(x[k] != y[k] for k in ('stt_timeout_seconds', 'timeout_seconds')):
            warnings.append('Pipeline timeouts differ.')

        def prompt(data, app):
            return next(e['pipeline'] for e in data['reports'] if e['app']['name'] == app['name'])
        first, second = prompt(left, a), prompt(right, b)
        if x['baselines'][first['source']] != y['baselines'][second['source']]:
            warnings.append('Recognition observations differ. Changes can reflect either stage.')
        if first['prompt'] == second['prompt'] and first['prompt_sha256'] != second['prompt_sha256']:
            warnings.append('The same prompt label has different instructions.')

    def binding(data, app):
        selected = next(e['app'] for e in data['reports'] if e['app']['name'] == app['name'])
        mods = selected.get('modifiers')
        if isinstance(mods, list) and all(isinstance(m, str) for m in mods):
            mods = sorted(mods)
        return selected.get('gesture'), selected.get('keyCode'), mods

    if binding(left, a) != binding(right, b):
        warnings.append('App gestures or shortcut bindings differ.')

    for key, label in [('platform', 'Platforms'), ('runner', 'Runner versions'), ('race', 'Pacing modes')]:
        default = False if key == 'race' else None
        if left.get(key, default) != right.get(key, default):
            warnings.append(label + ' differ.')

    def metadata(data):
        obj = data.get('provenance')
        return obj if isinstance(obj, dict) and obj.get('schema') == 'derby-run-v1' else {}

    def settings(meta, app):
        items = meta.get('settings')
        return items.get(app['name']) if isinstance(items, dict) else None

    x, y = metadata(left), metadata(right)
    if not x or not y:
        warnings.append('Run provenance unavailable for one or both inputs.')
        return warnings
    for key, label in [('hardware', 'Hardware'), ('architecture', 'Architecture'),
                       ('network', 'Network'), ('runner_sha256', 'Runner binary'),
                       ('derby_version', 'Derby version'), ('revision', 'Derby revision')]:
        if x.get(key) != y.get(key):
            warnings.append(label + ' differs or is missing on one side.')
    if x.get('dirty') or y.get('dirty'):
        warnings.append('At least one Derby checkout had local changes.')
    if settings(x, a) != settings(y, b):
        warnings.append('Selected app settings differ or are missing on one side.')
    return warnings


def _observation(entry, trial, native):
    ok = trial['status'] == 'ok'
    detail = trial.get('detail', entry['summary'].get('details', {}).get(trial['id']))
    return dict(status=trial['status'], exact=trial['character_edits'] == 0 if ok else None,
                detail=detail if ok else None, wait_ms=trial.get('wait_ms') if native else None,
                first_ms=trial.get('first_ms') if native else None)


def _outcome(a, b):
    if a['status'] != 'ok' or b['status'] != 'ok':
        return 'failure', None
    result = 'tie'
    if a['exact'] != b['exact']:
        result = 'win' if b['exact'] else 'loss'
    transition = a['detail'], b['detail']
    if 'review' in transition:
        return result, 'review'
    return result, {('match', 'mismatch'): 'regression',
                    ('mismatch', 'match'): 'recovery'}.get(transition)


_PLURALS = {'win': 'wins', 'loss': 'losses', 'tie': 'ties', 'failure': 'failures',
            'regression': 'regressions', 'recovery': 'recoveries', 'review': 'reviews'}


def _counts():
    return dict.fromkeys(_PLURALS.values(), 0)


def _pair(left, right, base, candidate):
    data = left.data
    native = data['mode'] == 'native-key-event'
    scripted = data['mode'] in ('native-simulation', 'fixture-launch')
    totals, categories, trials = _counts(), defaultdict(_counts), []
    for index, (old, new) in enumerate(zip(base['trials'], candidate['trials'])):
        category = left.clips[index]['kind'] if left.protocol == 'detail-v1' else old.get('category', 'v1')
        a = _observation(base, old, native)
        b = _observation(candidate, new, native)
        outcome, critical = _outcome(a, b)
        trials.append(dict(id=old['id'], repeat=old.get('repeat', 1), category=category,
                           outcome=outcome, critical=critical, baseline=a, candidate=b))
        for count in (totals, categories[category]):
            count[_PLURALS[outcome]] += 1
            if critical:
                count[_PLURALS[critical]] += 1

    complete = left.complete and right.complete
    warnings = _conditions(data, right.data, base['app'], candidate['app'])
    if scripted:
        warnings = ['Scripted checks only. No product measurements.']
    if not complete:
        warnings.append('Incomplete run. Use these counts for diagnosis only.')
    deltas = dict(exact_pp=None, wer_pp=None, mean_wait_ms=None, mean_first_ms=None)
    if complete and not scripted:
        deltas['exact_pp'] = 100 * (totals['wins'] - totals['losses']) / len(trials)
        before, after = (entry['summary']['wer_on_success'] for entry in (base, candidate))
        if before is not None and after is not None:
            deltas['wer_pp'] = 100 * (after - before)
        if data['mode'] == 'pipeline-race':
            first, second = (entry['summary']['pipeline'] for entry in (base, candidate))
            for key in ('total_ms_p50', 'estimated_cost_usd'):
                if first[key] is not None and second[key] is not None:
                    deltas[key] = second[key] - first[key]
            if all('judgments' in entry['summary'] for entry in (base, candidate)):
                a, b = (entry['summary']['judgments']['sendable'] for entry in (base, candidate))
                deltas['sendable_pp'] = 100 * (b - a) / len(trials)
        if native:
            for field in ('wait_ms', 'first_ms'):
                deltas['mean_' + field] = sum(t['candidate'][field] - t['baseline'][field]
                                              for t in trials) / len(trials)
    return dict(protocol=left.protocol, manifest=data['manifest'], mode=data['mode'], speech=left.speech,
                diagnostics=left.version, repeats=left.repeats, scripted=scripted,
                baseline=_info(left, base), candidate=_info(right, candidate), complete=complete,
                warnings=warnings, totals=totals, by_category=dict(categories), deltas=deltas, trials=trials)


def between(before, after, baseline_app=None, candidate_app=None, human_dir=None,
            version=diagnostics.VERSION, noise_dir=None):
    """Rescore two raw inputs, selecting one app on each side by exact name."""
    return selected(before, after, baseline_app, candidate_app, human_dir, version, noise_dir)[0]


def selected(before, after, baseline_app, candidate_app, human_dir, version, noise_dir=None):
    """Return the comparison and its two scored entries for presentation."""
    left = _Run(before, human_dir, version)
    if noise_dir is not None:
        if left.protocol != 'human-v1':
            raise ComparisonError('--noise-dir requires a human or personal baseline.')
        right = _Run(after, noise_dir, version)
    else:
        right = left if before == after else _Run(after, human_dir, version)
        if left.data['manifest'] != right.data['manifest']:
            raise ComparisonError('Cannot pair inputs with different manifest values.')
    for key in ('protocol', 'mode', 'repeats', 'warmup'):
        default = 1 if key == 'repeats' else None
        if left.data.get(key, default) != right.data.get(key, default):
            raise ComparisonError(f'Cannot pair inputs with different {key} values.')
    base = left.select(baseline_app, 'baseline')
    candidate = right.select(candidate_app, 'candidate')
    result = _pair(left, right, base, candidate)
    if noise_dir is not None:
        if left.data['mode'] == 'pipeline-race':
            a, b = (e['summary']['pipeline'] for e in (base, candidate))
            if any(a[k] != b[k] for k in ('prompt_sha256', 'stt_provider', 'cleanup_provider')):
                raise ComparisonError('Noise comparisons require identical pipeline settings.')
        if base['app'] != candidate['app']:
            raise ComparisonError('A noise comparison requires the same app, version and processing mode.')
        try:
            spec = conditions.verify_pair(left.corpus, right.corpus)
        except ValueError as exc:
            raise ComparisonError('Expected the clean source and its exact noise variant.') from exc
        result['noise_test'] = dict(condition=spec, candidate_manifest=right.corpus.manifest)
    if result['complete'] and not result['scripted'] and left.protocol != 'detail-v1':
        # Resample the same clips/speakers, never individual repeats.
        judged = result['mode'] == 'pipeline-race' and 'sendable_pp' in result['deltas']

        def sample(side, entry):
            rows = [dict(exact=t[side]['exact']) for t in result['trials']]
            if judged:
                for row, trial in zip(rows, entry['trials']):
                    row['judgment'] = trial['judgment']
            if result['mode'] == 'native-key-event':
                for row, trial in zip(rows, result['trials']):
                    row['wait_ms'] = trial[side]['wait_ms']
            return dict(app=result[side], trials=rows)
        result['paired'] = study.paired(sample('baseline', base), sample('candidate', candidate),
                                        left.corpus, left.repeats, judged)
    return result, [base, candidate]


def within(raw, human_dir=None, version=diagnostics.VERSION, *, scores=None):
    """Pair each candidate with its baseline. The CLI may reuse trusted local scores."""
    run = _Run(raw, human_dir, version, scores)
    if run.data['mode'] == 'pipeline-race':
        entries = run.data['reports']
        sources = {e['app']['name']: run.score(i) for i, e in enumerate(entries) if e['pipeline']['model'] is None}
        return [_pair(run, run, sources[e['pipeline']['source']], run.score(i))
                for i, e in enumerate(entries) if e['pipeline']['model'] is not None]
    baseline = run.score(0)
    return [_pair(run, run, baseline, run.score(i)) for i in range(1, len(run.data['reports']))]


def speech_label(data):
    speech = data.get('speech', {})
    parts = []
    if speech.get('track'):
        title = {'personal': 'Personal dictation', 'community': 'Community recordings',
                 'generated': 'Generated speech', 'read-v1': 'LibriSpeech read speech'}[speech['track']]
        parts.append(title + ' · ' + speech['split'])
    condition = speech.get('condition')
    if 'noise_test' in data:
        parts.append('Clean baseline vs noisy candidate')
        condition = data['noise_test']['condition']
    if condition:
        parts.append(f"{condition['kind']} noise · {condition['snr_db']} dB SNR · seed {condition['seed']}")
    return ' · '.join(parts)


def render(pair, estimates=None):
    """Compact terminal summary. The JSON representation retains every observation."""
    def label(app):
        return repr(app['name']) + (' ' + repr(app['version']) if app['version'] else '')

    human = pair['protocol'] == 'human-v1'

    checks = not human or any(t[side]['detail'] for t in pair['trials'] for side in ('baseline', 'candidate'))

    def counts(c):
        outcomes = f"{c['wins']} wins, {c['losses']} losses, {c['ties']} ties, {c['failures']} failures"
        if not checks:
            return outcomes
        return outcomes + (f" · {c['regressions']} regressions, {c['recoveries']} recoveries, "
                           f"{c['reviews']} to review")

    lines = [f"{label(pair['candidate'])} vs {label(pair['baseline'])} · {pair['protocol']} · {pair['mode']}"]
    if speech_label(pair):
        lines.append('  ' + speech_label(pair))
    lines.extend('  ' + warning for warning in pair['warnings'])
    if pair['scripted']:
        return '\n'.join(lines)
    lines.append('  Exact text · no automated critical checks' if not checks else '  Exact text · critical details')
    lines.append('  All  ' + counts(pair['totals']))
    if len(pair['by_category']) > 1:
        for name, count in list(pair['by_category'].items())[:16]:
            lines.append(f'  {name}  ' + counts(count))
        if len(pair['by_category']) > 16:
            lines.append('  Additional categories in JSON.')
    estimates = estimates or pair.get('paired')
    if estimates:
        unit = study.group_unit(pair['protocol'], pair.get('speech', {}))
        lines.append(f"  Candidate minus baseline · {estimates['units']} {unit} groups")
    elif pair['complete']:
        lines.append('  Candidate minus baseline')
    for key, title, unit in [('exact_pp', 'Exact', 'pp'), ('wer_pp', 'Word error', 'pp'),
                             ('mean_first_ms', 'Mean first text', 'ms'), ('wait_ms', 'Mean wait', 'ms'),
                             ('sendable_pp', 'Sendable', 'pp'),
                             ('wait_and_edit_minutes_per_100', 'Wait and edit', 'min/100')]:
        metric = estimates and estimates['metrics'].get(key)
        field = 'mean_wait_ms' if key == 'wait_ms' else key
        value = metric['delta'] if metric else pair['deltas'].get(field)
        if value is None:
            continue
        line = f'  {title} {value:+.1f} {unit}'
        if metric:
            bounds = metric['ci95']
            line += f' · 95% CI [{bounds[0]:+.1f}, {bounds[1]:+.1f}]' if bounds else ' · too few groups'
            if metric['inconclusive']:
                line += ' · inconclusive'
        lines.append(line)
    if 'total_ms_p50' in pair['deltas']:
        lines.append(f"  Total p50 {pair['deltas']['total_ms_p50']:+.1f} ms")
    if 'estimated_cost_usd' in pair['deltas']:
        lines.append(f"  Estimated cost {pair['deltas']['estimated_cost_usd']:+.6f} USD")
    changes = [t for t in pair['trials'] if t['outcome'] != 'tie' or t['critical']]
    for t in changes[:8]:
        detail = ' · ' + t['critical'] if t['critical'] else ''
        lines.append(f"  {t['id']} round {t['repeat']} · {t['outcome']}{detail}")
    if len(changes) > 8:
        lines.append(f'  {len(changes) - 8} more cases in JSON.')
    return '\n'.join(lines)
