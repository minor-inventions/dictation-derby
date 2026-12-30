"""Synthetic pipeline comparisons with no audio playback, extraction or API calls."""
from copy import deepcopy
import json
import unittest

import pipeline_contract
import pipeline_scores
import scenarios
import study
import suite
from test_study import example


def observations(corpus, repeats=1):
    data = example(corpus, repeats)
    data['mode'] = 'pipeline-race'
    data['pipeline_race'] = dict(kind='replay', stt_provider='local', cleanup_provider='local',
                                 source_sha256='d' * 64, timeout_seconds=2, stt_timeout_seconds=5)
    base, cleanup = data['reports']
    base['pipeline'] = dict(source='Base', model=None, prompt=None, prompt_sha256=None,
                            usd_per_minute=.01, input_usd_per_million=None, output_usd_per_million=None)
    cleanup['pipeline'] = dict(base['pipeline'], model='editor', prompt='light', prompt_sha256='e' * 64,
                               input_usd_per_million=1, output_usd_per_million=3)
    for i, (source, candidate) in enumerate(zip(base['trials'], cleanup['trials'])):
        source['elapsed_ms'] = 100 + i
        candidate.update(cleanup_ms=50 - i, input_tokens=12, output_tokens=6)
    return data


def scores(data, corpus):
    data['pipeline_race']['baselines'] = {}
    for entry in data['reports']:
        p = entry['pipeline']
        entry['app'] = pipeline_contract.app(p['source'], p['model'], p['prompt'], 'local', 'local')
        if p['model'] is None:
            data['pipeline_race']['baselines'][p['source']] = pipeline_contract.fingerprint(entry['trials'])
    pipeline_contract.validate(data)
    reports = [study.score_app(entry, corpus, 'offline-text', data['repeats'],
                               'judgment_seed' in data, False) for entry in data['reports']]
    pipeline_scores.enrich(dict(reports=reports), data, corpus)
    return reports


class PipelineScores(unittest.TestCase):
    def setUp(self):
        self.corpus = suite.with_durations(suite.load('v1'))
        self.data = observations(self.corpus)
        self.baseline, self.cleanup = self.data['reports']

    def test_matched_source_repeats_and_review_flags(self):
        data = observations(self.corpus, 2)
        base, cleanup = data['reports']
        unrelated = deepcopy(data['reports'])
        for entry in unrelated:
            entry['pipeline']['source'] = 'Different'
        data['reports'][:0] = unrelated
        base['trials'][4]['text'] = 'Meet me on Monday.'
        cleanup['trials'][7]['text'] = 'Ask Lisa Chen to call back.'
        cleanup['trials'][8]['text'] = 'We need forty two boxes.'  # Same normalized words.
        cleanup['trials'][10]['text'] = 'Arrange for Friday instead.'
        data['judgment_seed'] = 1
        for entry in data['reports']:
            for trial in entry['trials']:
                trial['judgment'] = 'sendable'
        cleanup['trials'][7]['judgment'] = 'critical'
        reports = scores(data, self.corpus)
        result = reports[-1]
        p = result['summary']['pipeline']
        self.assertEqual(p['paired_successes'], 12)
        self.assertEqual((p['exact_gains'], p['exact_losses']), (1, 3))
        self.assertEqual((p['self_correction_pairs'], p['self_correction_gains'],
                          p['self_correction_losses']), (2, 1, 1))
        self.assertEqual((p['critical_preserved'], p['critical_recovered'],
                          p['critical_lost'], p['critical_review']), (3, 1, 1, 1))
        self.assertEqual(p['addition_flags'], 2)
        self.assertEqual(result['summary']['judgments'], dict(sendable=11, edit=0, critical=1))
        self.assertEqual(result['trials'][4]['exact_change'], 'gain')
        self.assertEqual(result['trials'][7]['critical_change'], 'lost')
        self.assertFalse(result['trials'][8]['addition_flag'])
        self.assertLess(p['wer_improvement'], 0)
        for phrase in ('Friday', 'Monday', 'Lisa', 'never run'):
            self.assertNotIn(phrase, json.dumps(reports))

    def test_stage_sums_before_medians_and_token_costs(self):
        base, cleanup = [e['summary']['pipeline'] for e in scores(self.data, self.corpus)]
        self.assertEqual(base['stt_ms_p50'], 102)
        self.assertIsNone(base['cleanup_ms_p50'])
        self.assertEqual(base['total_ms_p50'], 102)
        self.assertEqual(cleanup['kind'], 'replay')
        self.assertEqual(cleanup['cleanup_ms_p50'], 47)
        self.assertEqual(cleanup['total_ms_p50'], 150)
        seconds = sum(self.corpus.durations.values())
        cost = seconds * .01 / 60 + 6 * (12 + 3 * 6) / 1_000_000
        self.assertAlmostEqual(base['estimated_usd_per_hour'], .6)
        self.assertAlmostEqual(cleanup['estimated_cost_usd'], cost)
        self.assertAlmostEqual(cleanup['estimated_usd_per_hour'], cost * 3600 / seconds)

    def test_only_joint_successes_affect_changes_and_attempts_affect_cost(self):
        self.baseline['trials'][0]['text'] = 'Please send the draft before dinner.'
        self.baseline['trials'][1]['text'] = 'Wrong.'
        rows = self.cleanup['trials']
        rows[1] = dict(id='name', status='timeout', repeat=1)
        rows[2] = self.baseline['trials'][2] = dict(id='number', status='error', repeat=1)
        del rows[3:]
        result = scores(self.data, self.corpus)[1]
        p = result['summary']['pipeline']
        self.assertEqual(p['coverage'], 1 / 6)
        self.assertEqual(p['failure_rate'], 2 / 3)
        self.assertEqual(p['paired_successes'], 1)
        self.assertEqual(p['exact_gains'], 1)
        self.assertEqual(p['exact_losses'], 0)
        self.assertAlmostEqual(p['wer_improvement'], 1 / 6)
        self.assertEqual(p['stt_ms_p50'], 100)
        self.assertNotIn('exact_change', result['trials'][1])
        self.assertIsNone(p['estimated_cleanup_cost_usd'])
        self.assertIsNone(p['estimated_usd_per_hour'])
        self.assertAlmostEqual(p['attempted_audio_seconds'], sum(self.corpus.durations[r['id']] for r in rows))
        rows[1] = self.baseline['trials'][1] = dict(id='name', status='timeout', repeat=1)
        p = scores(self.data, self.corpus)[1]['summary']['pipeline']
        self.assertAlmostEqual(p['estimated_cleanup_cost_usd'], 30 / 1_000_000)

    def test_zero_rates_missing_usage_and_no_attempts(self):
        self.cleanup['trials'][0]['input_tokens'] = None
        p = scores(self.data, self.corpus)[1]['summary']['pipeline']
        self.assertIsNone(p['estimated_cost_usd'])
        self.baseline['pipeline']['usd_per_minute'] = None
        self.cleanup['pipeline'].update(input_usd_per_million=0, output_usd_per_million=0,
                                        usd_per_minute=None)
        p = scores(self.data, self.corpus)[1]['summary']['pipeline']
        self.assertEqual(p['estimated_cleanup_cost_usd'], 0)
        self.assertIsNone(p['estimated_cost_usd'])
        self.baseline['pipeline']['usd_per_minute'] = self.cleanup['pipeline']['usd_per_minute'] = 0
        self.assertEqual(scores(self.data, self.corpus)[1]['summary']['pipeline']['estimated_usd_per_hour'], 0)
        self.cleanup['trials'].clear()
        p = scores(self.data, self.corpus)[1]['summary']['pipeline']
        self.assertEqual(p['coverage'], 0)
        for key in ('wer_improvement', 'failure_rate', 'stt_ms_p50', 'cleanup_ms_p50',
                    'total_ms_p50', 'estimated_usd_per_hour'):
            self.assertIsNone(p[key])

    def test_personal_and_generated_group_timing_and_privacy(self):
        prompt, = scenarios.select(ids='correction-01')
        for track, key in [('generated', 'by_voice'), ('personal', 'by_speaker')]:
            row = dict(id='a', speaker='hidden', category='correction', target=prompt['target'])
            corpus = suite.Suite('human-v1', suite.ROOT, 'a' * 64, [row], dict(a=2),
                                 dict(a=prompt), dict(track=track))
            data = observations(corpus)
            data['reports'][0]['trials'][0]['text'] = prompt['critical']['reversals'][0]
            result = scores(data, corpus)[1]
            self.assertEqual(result['summary'][key][0]['total_ms_p50'], 150)
            self.assertEqual(result['summary']['pipeline']['self_correction_gains'], 1)
            self.assertNotIn('hidden', json.dumps(result))
            self.assertNotIn('Thursday', json.dumps(result))
