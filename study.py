"""Score multi-round and real-world runs without exporting observed text."""
from collections import Counter, defaultdict
import hashlib
import random
import unicodedata

import diagnostics as diag
import reports
import suite

SOURCE = suite.ROOT
DRAWS = 2000
SEED = 4104


def _durations(trials):
    """Bucket by decoded audio length, independent of prompt names and retries."""
    groups = {}
    for t in trials:
        key = 'long' if t['audio_seconds'] >= 30 else 'short'
        counts = groups.setdefault(key, dict(planned=0, successes=0, exact=0, audio_seconds=0,
                                              reference_words=0, word_errors=0))
        counts['planned'] += 1
        counts['audio_seconds'] += t['audio_seconds']
        if t['status'] == 'ok':
            counts['successes'] += 1
            counts['exact'] += int(t['exact'])
            counts['reference_words'] += t['alignment']['reference_words']
            counts['word_errors'] += t['alignment']['errors']
    for counts in groups.values():
        words = counts['reference_words']
        counts['wer_on_success'] = counts['word_errors'] / words if words else None
        counts['audio_seconds'] = round(counts['audio_seconds'], 3)
    return groups


def _speakers(trials, corpus, mode):
    """Use first-seen ordinals so private speaker and model identifiers stay local."""
    groups = defaultdict(list)
    for i, trial in enumerate(trials):
        groups[corpus.rows[i % len(corpus.rows)]['speaker']].append(trial)
    result = []
    for group in groups.values():
        ok = [t for t in group if t['status'] == 'ok']
        words = sum(t['alignment']['reference_words'] for t in ok)
        errors = sum(t['alignment']['errors'] for t in ok)
        attempts = sum(t['status'] != 'unattempted' for t in group)
        exact = sum(t['exact'] for t in ok)
        stats = dict(planned=len(group), attempts=attempts, successes=len(ok), exact=exact,
                     exact_per_attempt=exact / attempts if attempts else None,
                     wer_on_success=errors / words if words else None)
        if mode == 'native-key-event' and ok:
            for field in ('first_ms', 'wait_ms'):
                stats[field + '_p50'] = sorted(t[field] for t in ok)[(len(ok)-1)//2]
        result.append(stats)
    return result


def group_unit(protocol, speech):
    if speech.get('track') == 'generated':
        return 'voice'
    return 'speaker' if protocol == 'human-v1' else 'clip'


def score_app(entry, corpus, mode, repeats, judged, timed):
    targets = corpus.targets
    size = len(targets)
    rounds, trials = [], []
    counts, alignment, checks, votes = Counter(), Counter(), Counter(), Counter()
    categories = defaultdict(Counter)
    for index in range(repeats):
        observed = entry['trials'][index * size:(index + 1) * size]
        scored = diag.score_app(dict(app=entry['app'], trials=observed), targets,
                                'offline-text' if mode in ('model-race', 'pipeline-race') else mode,
                                v1_slots=corpus.protocol == 'v1')
        summary = scored['summary']
        rounds.append(dict(repeat=index + 1, successes=summary['successes'], exact=summary['exact']))
        waits = [t['wait_ms'] for t in scored['trials'] if 'wait_ms' in t]
        if waits:
            rounds[-1]['mean_wait_ms'] = sum(waits) / len(waits)
        for field in ('planned', 'attempts', 'successes', 'errors', 'timeouts', 'unattempted', 'exact'):
            counts[field] += summary[field]
        alignment.update(summary['alignment_on_success'] or {})
        for position, (clip, trial) in enumerate(zip(corpus.rows, scored['trials'])):
            trials.append(trial)
            trial['repeat'] = index + 1
            trial['category'] = clip.get('category', 'v1')
            if corpus.durations:
                trial['audio_seconds'] = corpus.durations[clip['id']]
            category = categories[trial['category']]
            category['planned'] += 1
            if trial['status'] != 'ok':
                continue
            category['successes'] += 1
            trial['exact'] = trial['character_edits'] == 0
            category['exact'] += int(trial['exact'])
            if corpus.protocol == 'developer-v1':
                import critical
                verdict = critical.evaluate(clip, observed[position]['text'])
            elif corpus.scenarios:
                import scenarios
                verdict = scenarios.evaluate(corpus.scenarios[clip['id']], clip['target'],
                                             observed[position]['text'])
            else:
                verdict = summary['details'].get(clip['id'])
            if verdict:
                trial['detail'] = verdict
                checks[verdict] += 1
                category[verdict] += 1
            if timed:
                trial['edit_ms'] = observed[position]['edit_ms']
            if judged:
                vote = observed[position]['judgment']
                votes[vote] += 1
                trial['judgment'] = vote
    summary = dict(counts)
    words = alignment['reference_words']
    summary.update(
        exact_per_attempt=counts['exact'] / counts['attempts'] if counts['attempts'] else None,
        character_edits_on_success=sum(t.get('character_edits', 0) for t in trials)
        if counts['successes'] else None,
        alignment_on_success=dict(alignment) if counts['successes'] else None,
        wer_on_success=alignment['errors'] / words if words else None,
        critical_details=dict(checks), by_category=dict(categories), rounds=rounds)
    if corpus.durations:
        summary['by_duration'] = _durations(trials)
    if corpus.protocol == 'human-v1':
        field = 'by_voice' if corpus.context.get('track') == 'generated' else 'by_speaker'
        summary[field] = _speakers(trials, corpus, mode)
    if timed:
        summary['wait_and_edit_minutes_per_100'] = sum(
            t['wait_ms'] + t['edit_ms'] for t in trials) / len(trials) / 600
    if repeats > 1:
        comparable = changed = 0
        for i in range(size):
            takes = entry['trials'][i::size]
            if len(takes) == repeats and all(t['status'] == 'ok' for t in takes):
                comparable += 1
                changed += len({t['text'] for t in takes}) > 1
        summary['consistency'] = dict(complete_clips=comparable, changed_clips=changed)
    if judged:
        summary['judgments'] = {label: votes[label] for label in suite.VERDICTS}
    return dict(app=scored['app'], summary=summary, trials=trials)


def paired(base, other, corpus, repeats, judged):
    # Resample whole speakers (or synthetic cases), keeping both apps and
    # every repeat together. Unequal cluster sizes retain clip weighting.
    metrics = {'exact_pp': lambda t: 100 * t['exact']}
    if 'wait_ms' in base['trials'][0]:
        metrics['wait_ms'] = lambda t: t['wait_ms']
    if 'edit_ms' in base['trials'][0]:
        metrics['wait_and_edit_minutes_per_100'] = lambda t: (t['wait_ms'] + t['edit_ms']) / 600
    if judged:
        metrics['sendable_pp'] = lambda t: 100 * (t['judgment'] == 'sendable')
    clusters = defaultdict(list)
    for clip, a, b in zip(corpus.rows * repeats, base['trials'], other['trials']):
        unit = clip['speaker'] if corpus.protocol == 'human-v1' else clip['id']
        clusters[unit].append((a, b))
    result = dict(baseline=base['app']['name'], candidate=other['app']['name'],
                  units=len(clusters), metrics={})
    for name, measure in metrics.items():
        groups = [(sum(measure(b) - measure(a) for a, b in pairs), len(pairs))
                  for pairs in clusters.values()]
        estimate = sum(s for s, _ in groups) / sum(n for _, n in groups)
        interval = None
        if len(groups) >= 5:
            rng = random.Random(SEED)
            samples = []
            for _ in range(DRAWS):
                sample = rng.choices(groups, k=len(groups))
                samples.append(sum(s for s, _ in sample) / sum(n for _, n in sample))
            samples.sort()
            tail = DRAWS // 40
            interval = [samples[tail - 1], samples[DRAWS - tail - 1]]
        result['metrics'][name] = dict(delta=estimate, ci95=interval,
            inconclusive=interval is None or interval[0] <= 0 <= interval[1] or interval[0] == interval[1])
    return result


def diagnose(raw, human_dir=None, version=diag.VERSION):
    if version != diag.VERSION:
        raise ValueError('New suites and repeated runs require diagnostics-v2.')
    data = reports.loads(raw)
    corpus = suite.checked(data, human_dir)
    repeats = data.get('repeats', 1)
    mode = data['mode']
    judged = 'judgment_seed' in data
    timed = suite.extended(data) and 'review_seed' in data
    apps = [score_app(app, corpus, mode, repeats, judged, timed) for app in data['reports']]
    complete = all(a['summary']['successes'] == a['summary']['planned'] for a in apps)
    files = ['bench.py', 'reports.py', 'suite.py', 'diagnostics.py', 'study.py']
    if mode == 'model-race':
        files.extend(['model_contract.py', 'model_scores.py'])
    if mode == 'pipeline-race':
        files.extend(['model_contract.py', 'pipeline_contract.py', 'cleanup_prompts.py', 'pipeline_scores.py'])
    if corpus.protocol == 'developer-v1':
        files.append('critical.py')
    if corpus.protocol == 'human-v1':
        files.extend(['human.py', 'conditions.py'])
    if corpus.context.get('track') == 'generated':
        files.append('generate.py')
    if corpus.scenarios:
        files.extend(['scenarios.py', 'scenarios-v1.json'])
    result = dict(protocol=corpus.protocol, manifest=corpus.manifest, repeats=repeats,
                  diagnostics=version, scoring='study-v1', mode=mode, platform=data['platform'],
                  unicode_version=unicodedata.unidata_version,
                  source_sha256={f: hashlib.sha256((SOURCE / f).read_bytes()).hexdigest()
                                 for f in files},
                  input_sha256=hashlib.sha256(raw).hexdigest(), complete=complete, reports=apps)
    if mode == 'model-race':
        import model_scores
        model_scores.enrich(result, data, corpus)
    if mode == 'pipeline-race':
        import pipeline_scores
        pipeline_scores.enrich(result, data, corpus)
    if corpus.context:
        result['speech'] = corpus.context
    if mode == 'native-key-event' and data.get('warmup') == 'detail-v1/en-us-invite-0':
        result['warmup'] = data['warmup']
    if complete and mode not in ('native-simulation', 'pipeline-race') and len(apps) > 1:
        result['bootstrap'] = dict(unit=group_unit(corpus.protocol, corpus.context),
                                   seed=SEED, draws=DRAWS)
        result['paired'] = [paired(apps[0], a, corpus, repeats, judged) for a in apps[1:]]
    return result
