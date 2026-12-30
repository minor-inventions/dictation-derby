"""Render synthetic pipeline results without sending data or exposing drafts."""
import json
import unittest

import comparison
import diagnostics
import pipeline_contract
import pipeline_report
import race_html
import study
import suite
from test_race_html import Document
from test_study import example, raw


def observations(failed=False, name='Speech'):
    corpus = suite.load('developer-v1')
    data = example(corpus, repeats=1)
    base, clean = data['reports']
    base['app'] = pipeline_contract.app(name, None, None, 'local', 'local')
    clean['app'] = pipeline_contract.app(name, 'clean', 'concise', 'local', 'local')
    base['trials'][1]['text'] += ' privateoriginal'
    clean['trials'][0]['text'] = clean['trials'][0]['text'].replace('Protocol.swift', 'PrivateDraft.swift')
    if failed:
        clean['trials'] = [dict(id=t['id'], repeat=1, status='timeout') for t in clean['trials']]

    base['pipeline'] = dict(source=name, model=None, prompt=None, prompt_sha256=None,
                            usd_per_minute=0, input_usd_per_million=None, output_usd_per_million=None)
    clean['pipeline'] = dict(base['pipeline'], model='clean', prompt='concise', input_usd_per_million=1,
                             output_usd_per_million=2, prompt_sha256='a' * 64)
    for trial in base['trials']:
        trial.update(elapsed_ms=543)
    if not failed:
        for trial in clean['trials']:
            trial.update(cleanup_ms=32, input_tokens=100, output_tokens=25)
    data['mode'] = 'pipeline-race'
    data['pipeline_race'] = dict(kind='replay', stt_provider='local', cleanup_provider='local',
                                 stt_timeout_seconds=60, timeout_seconds=30, source_sha256='b' * 64,
                                 baselines={name: pipeline_contract.fingerprint(base['trials'])})
    return raw(data)


class PipelineReport(unittest.TestCase):
    def test_cleanup_changes_and_cost(self):
        source = observations()
        scores = study.diagnose(source)
        pair, = comparison.within(source, scores=scores)
        text = pipeline_report.render(scores)
        for label in ['Replay', 'Speech (raw STT)', '16 paired successes', 'Exact gains 1',
                      'exact losses 1', '1 lost', 'possible additions to review 1',
                      'STT p50 543.0 ms', 'cleanup p50 32.0 ms', 'total p50 575.0 ms',
                      '$0 STT', '$0.0024 cleanup']:
            self.assertIn(label, text)
        page = race_html.render(scores, [pair])
        for label in ['Pipeline leaderboard', 'Speech + clean', 'Raw STT', 'Exact losses',
                      'Fixed by cleanup', 'Detail lost in cleanup', 'Review possible addition',
                      'STT p50', 'Cleanup p50', 'Total p50', '575.0 ms', '$0.0024', 'USD/hour']:
            self.assertIn(label, page)
        self.assertFalse(Document(page).stack)
        for private in ('privateoriginal', 'PrivateDraft', 'Protocol.swift', 'a' * 64, 'b' * 64):
            self.assertNotIn(private, text + page)
        self.assertNotIn('Final text p50', page)

    def test_incomplete_and_unknown_cost(self):
        source = observations(failed=True)
        scores = study.diagnose(source)
        pair, = comparison.within(source, scores=scores)
        text = pipeline_report.render(scores)
        for label in ['Incomplete run', '0/16 successful', '16 timeouts', '0 paired successes',
                      '— WER improvement', 'cleanup p50 —', '— cleanup', '— total']:
            self.assertIn(label, text)
        page = race_html.render(scores, [pair])
        for label in ['Incomplete run', 'Timeout', '0/16', 'What cleanup changed', '—']:
            self.assertIn(label, page)
        self.assertNotIn('Paired differences', page)
        self.assertNotIn('>Wins<', page)
        self.assertFalse(Document(page).stack)

    def test_full_run_with_two_recognizers_and_missing_usage(self):
        data = json.loads(observations())
        other = json.loads(observations(name='Other'))
        data['pipeline_race']['kind'] = 'full'
        data['pipeline_race']['baselines'].update(other['pipeline_race']['baselines'])
        # Keep both raw recognizers first to catch pairing by position.
        data['reports'].insert(1, other['reports'][0])
        data['reports'].append(other['reports'][1])
        data['reports'][-1]['trials'][0]['input_tokens'] = None
        source = raw(data)
        scores = study.diagnose(source)
        pairs = comparison.within(source, scores=scores)
        text = pipeline_report.render(scores)
        for label in ['Full run', 'vs Speech ·', 'vs Other ·', '$0.0024 cleanup', '— cleanup · — total']:
            self.assertIn(label, text)
        page = race_html.render(scores, pairs)
        self.assertIn('Other + clean + concise</bdi> vs <bdi>Other', page)
        self.assertNotIn('Other + clean + concise</bdi> vs <bdi>Speech', page)
        self.assertFalse(Document(page).stack)

    def test_selected_pipelines_retain_their_own_baselines(self):
        source = observations()
        other = observations(name='Alternate')
        pair, entries = comparison.selected(source, other, 'Speech + clean + concise',
                                            'Alternate + clean + concise', None, diagnostics.VERSION)
        page = race_html.comparison_page(pair, entries)
        self.assertIn('Baseline · Speech + clean', page)
        self.assertIn('Candidate · Alternate + clean', page)
        self.assertIn('compared with its own raw STT', page)
        self.assertIn('<td><bdi>Speech</bdi></td>', page)
        self.assertIn('<td><bdi>Alternate</bdi></td>', page)
        self.assertIn('Paired differences', page)
        self.assertFalse(Document(page).stack)
