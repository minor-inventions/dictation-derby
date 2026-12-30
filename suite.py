"""The local audio and target contract shared by runs, validation and review."""
from dataclasses import dataclass, field, replace
import hashlib
from pathlib import Path
import re
import wave

import bench
import human
import reports

ROOT = Path(__file__).resolve().parent
NAMES = ('v1', 'developer-v1', 'human-v1')
PERSONAL = {'personal': 'dev', 'personal-holdout': 'holdout'}
DEVELOPER_SHA = '7b5180cff8b811123adf032fe1808b68f95db9d7bacde04894fba075b8b4e3c8'
MAX_REPEATS = 10
VERDICTS = ('sendable', 'edit', 'critical')


@dataclass(frozen=True)
class Suite:
    protocol: str
    directory: Path
    manifest: str
    rows: list
    durations: dict = field(default_factory=dict)
    scenarios: dict = field(default_factory=dict)
    context: dict = field(default_factory=dict)

    @property
    def targets(self):
        return {row['id']: row['target'] for row in self.rows}


def _personal(rows):
    import scenarios
    library = {c['id']: c for c in scenarios.load()}
    selected = {}
    seen = set()
    for row in rows:
        key = row.get('scenario_id')
        if (row.get('source') != 'personal' or row.get('scenario_sha256') != scenarios.SHA256
                or not isinstance(key, str) or key not in library or key in seen
                or row.get('split') != library[key]['split'] or row['category'] != library[key]['category']
                or row['split'] != rows[0]['split'] or row['speaker'] != rows[0]['speaker']):
            raise ValueError('Expected unique personal scenarios from one split and one speaker.')
        selected[row['id']] = library[key]
        seen.add(key)
    return selected


def _community(rows):
    import scenarios
    import registry
    library = {r['id']: r for r in scenarios.select() if r['target']}
    selected, speakers, seen = {}, {}, set()
    for row in rows:
        name = row.get('contribution')
        registry.check_name(name)
        speaker, key = row['speaker'], row.get('scenario_id')
        if (row.get('source') != 'community' or row.get('split') != 'dev'
                or row.get('scenario_sha256') != scenarios.SHA256
                or not isinstance(key, str) or key not in library or (speaker, key) in seen
                or row['category'] != library[key]['category'] or row['target'] != library[key]['target']
                or speakers.setdefault(speaker, name) != name):
            raise ValueError('Expected unique, unchanged community development prompts per speaker.')
        selected[row['id']] = library[key]
        seen.add((speaker, key))
    if len(set(speakers.values())) != len(speakers):
        raise ValueError('Use one speaker per contribution.')
    return selected


def _speech(rows):
    import conditions
    context, prompts = {}, {}
    if rows[0].get('source') == 'generated':
        import generate
        prompts = generate.validate_rows(rows)
        context.update(track='generated', split='dev')
    elif rows[0].get('source') == 'community':
        prompts = _community(rows)
        context.update(track='community', split='dev')
    elif any(r.get('source') in ('personal', 'generated', 'community') or 'scenario_id' in r for r in rows):
        prompts = _personal(rows)
        context.update(track='personal', split=rows[0]['split'])
    elif any(r.get('collection') == 'read-v1' for r in rows):
        split = rows[0].get('partition')
        if split not in ('dev', 'holdout') or any(
                r.get('source') != 'LibriSpeech' or r.get('collection') != 'read-v1'
                or r.get('partition') != split for r in rows):
            raise ValueError('Expected one LibriSpeech partition.')
        context.update(track='read-v1', split=split)
    condition = conditions.validate(rows)
    if condition:
        context['condition'] = condition
    return prompts, context


def for_run(name, human_dir=None):
    # Personal suites share the native human audio protections and speaker grouping.
    if name in NAMES:
        return load(name, human_dir)
    if name not in PERSONAL:
        import registry
        corpus = registry.resolve(name)
        if human_dir is not None:
            import conditions
            variant = load('human-v1', human_dir)
            conditions.verify_pair(corpus, variant)
            return variant
        return corpus
    directory = human_dir or ROOT / 'results' / name
    if not directory.exists():
        raise ValueError(f'Missing {name} recordings. Run ./derby record --split {PERSONAL[name]} first.')
    corpus = load('human-v1', directory)
    if corpus.context.get('track') != 'personal' or corpus.context['split'] != PERSONAL[name]:
        raise ValueError('Personal recordings do not match the requested split.')
    return corpus


def load(protocol, human_dir=None):
    if protocol not in NAMES:
        raise ValueError('Unknown suite.')
    if protocol != 'human-v1' and human_dir is not None:
        raise ValueError('--human-dir only applies to human-v1.')
    if protocol == 'v1':
        return Suite(protocol, ROOT, bench.MANIFEST, bench.corpus())
    if protocol == 'developer-v1':
        directory = ROOT / 'suites' / protocol
        expected = DEVELOPER_SHA
    else:
        directory = (human_dir or ROOT / 'results' / protocol).resolve()
        lock = directory / 'manifest.sha256'
        if not lock.is_file():
            raise ValueError('Missing human suite. Run ./derby import-human or specify --human-dir.')
        if lock.is_symlink() or lock.stat().st_size > 128:
            raise ValueError('Invalid human suite lock.')
        expected = lock.read_text(encoding='ascii').strip()
    manifest = directory / 'manifest.json'
    if manifest.is_symlink() or not manifest.is_file() or manifest.stat().st_size > 16 * 1024 * 1024:
        raise ValueError('Expected a local suite manifest.')
    raw = manifest.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError('Changed suite manifest. Restore the original files.')
    rows = reports.loads(raw)
    if not isinstance(rows, list) or not 1 <= len(rows) <= 256:
        raise ValueError('Expected 1–256 clips.')
    seen = set()
    size = 0
    durations = {}
    for row in rows:
        if not isinstance(row, dict) or not all(
                isinstance(row.get(k), str) and re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', row[k])
                for k in ('id', 'category', 'speaker')):
            raise ValueError('Invalid clip, category or speaker ID.')
        key = row['id']
        if key in seen or row.get('audio') != key + '.wav':
            raise ValueError('Expected unique clip IDs and corresponding WAV filenames.')
        seen.add(key)
        reports.require_string(row.get('target'), 'target')
        path = directory / row['audio']
        if path.is_symlink() or not path.is_file():
            raise ValueError('Missing or linked clip.')
        size += path.stat().st_size
        if size > 300 * 1024 * 1024:
            raise ValueError('Suite exceeds 300 MiB.')
        if protocol == 'human-v1' and path.stat().st_size > 12 * 1024 * 1024:
            raise ValueError('Expected an imported mono PCM16 WAV.')
        audio = path.read_bytes()
        if hashlib.sha256(audio).hexdigest() != row.get('sha256'):
            raise ValueError('Changed suite audio.')
        if protocol == 'human-v1':
            try:
                rate, samples = human._pcm(audio)
            except (wave.Error, EOFError) as exc:
                raise ValueError('Expected an imported mono PCM16 WAV.') from exc
            durations[key] = len(samples) / (2 * rate)
    if protocol == 'human-v1':
        prompts, context = _speech(rows)
        return Suite(protocol, directory, expected, rows, durations, prompts, context)
    return Suite(protocol, directory, expected, rows)


def audio(corpus, row):
    """Recheck the bytes passed to a model, even after suite preflight."""
    path = (bench.clip(row, corpus.directory) if corpus.protocol == 'v1'
            else corpus.directory / row['audio'])
    wav = human._read(path, 12 * 1024 * 1024)
    if hashlib.sha256(wav).hexdigest() != row['sha256']:
        raise ValueError('Changed model input. Restore the original suite.')
    return wav


def with_durations(corpus):
    if corpus.durations:
        return corpus
    durations = {}
    for row in corpus.rows:
        try:
            rate, samples = human._pcm(audio(corpus, row))
        except (wave.Error, EOFError) as exc:
            raise ValueError('Expected a complete PCM16 WAV.') from exc
        durations[row['id']] = len(samples) / (2 * rate)
    return replace(corpus, durations=durations)


def extended(report):
    return isinstance(report, dict) and (
        report.get('protocol') in NAMES[1:] or 'repeats' in report)


def checked(report, human_dir=None, review=False):
    if not isinstance(report, dict):
        raise ValueError('Expected a raw report object.')
    if 'named_suite' in report:
        import registry
        name = report['named_suite']
        registry.check_name(name)
        if report.get('protocol') != 'human-v1' or 'personal_suite' in report:
            raise ValueError('Conflicting suite metadata.')
        corpus = for_run(name, human_dir)
    elif 'personal_suite' in report:
        name = report['personal_suite']
        if report.get('protocol') != 'human-v1' or not isinstance(name, str) or name not in PERSONAL:
            raise ValueError('Unknown personal suite.')
        corpus = for_run(name, human_dir)
    else:
        corpus = load(report.get('protocol'), human_dir)
    repeats = None
    if extended(report):
        repeats = report.get('repeats')
        if type(repeats) is not int or not 1 <= repeats <= MAX_REPEATS:
            raise ValueError('Expected repeats from 1 through 10.')
        if report.get('mode') not in ('native-key-event', 'native-simulation', 'offline-text', 'model-race', 'pipeline-race'):
            raise ValueError('Expected a native, simulated, offline, model or pipeline race report.')
    reports.validate(report, corpus.protocol, corpus.manifest, corpus.targets,
                     review=review, repeats=repeats)
    if report['mode'] in ('model-race', 'pipeline-race'):
        corpus = with_durations(corpus)
    if extended(report) and 'review_seed' in report:
        if report['mode'] != 'native-key-event' or type(report['review_seed']) is not int:
            raise ValueError('Timed suite review requires a live native run.')
        for entry in report['reports']:
            if len(entry['trials']) != repeats * len(corpus.rows) or any(
                    t['status'] != 'ok' or type(t.get('edit_ms')) not in (int, float)
                    or not 0 <= t['edit_ms'] < 1e15 for t in entry['trials']):
                raise ValueError('Expected an editing time for every trial.')
    if 'judgment_seed' in report:
        if (report['mode'] not in ('native-key-event', 'offline-text', 'model-race', 'pipeline-race')
                or type(report['judgment_seed']) is not int):
            raise ValueError('Invalid blind review metadata.')
        for entry in report['reports']:
            if len(entry['trials']) != (repeats or 1) * len(corpus.rows) or any(
                    t['status'] != 'ok' or t.get('judgment') not in VERDICTS for t in entry['trials']):
                raise ValueError('Expected one judgment for every successful trial.')
    return corpus
