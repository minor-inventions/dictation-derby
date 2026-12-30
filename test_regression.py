"""Regression checks against headless, synthetic raw reports."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

import human
import regression
import suite
from test_comparison import add_app, example, raw
from test_model_scores import race
from test_pipeline_report import observations


def check(a, b, **rules):
    return regression.evaluate(raw(a), raw(b), None, None, None, rules)


def metric(result, key):
    return next(m for m in result['metrics'] if m['key'] == key)


def judge(report, default='sendable'):
    report['judgment_seed'] = 1
    for entry in report['reports']:
        for t in entry['trials']:
            t['judgment'] = default


class Regression(unittest.TestCase):
    def test_critical_recovery_cannot_mask_another_regression(self):
        baseline = example()
        candidate = deepcopy(baseline)
        baseline['reports'][0]['trials'][1]['text'] = 'Ask Lisa Chen to call back.'
        candidate['reports'][0]['trials'][2]['text'] = 'We need 7 boxes.'
        candidate['reports'][0]['summary'] = {'exact': 6, 'critical': 0}
        result = check(baseline, candidate, max_new_critical_errors=0, max_exact_drop_pp=0)
        self.assertEqual(result['decision'], 'fail')
        self.assertEqual(result['schema'], 'derby-check-v1')
        self.assertEqual(result['baseline']['input_sha256'], hashlib.sha256(raw(baseline)).hexdigest())
        critical = metric(result, 'critical')
        self.assertEqual([critical[k] for k in ('baseline', 'candidate', 'delta')], [1, 1, 1])
        self.assertEqual(metric(result, 'exact')['delta'], 0)
        self.assertEqual(result['cases'], [dict(id='number', clip=3, repeat=1,
                                               flags=['loss', 'regression', 'more_word_errors'])])
        for private in ('Secret', 'Lisa', 'Maya', 'boxes', 'lunch'):
            self.assertNotIn(private, json.dumps(result))
        self.assertEqual(check(baseline, candidate, max_new_critical_errors=1)['decision'], 'pass')

    def test_exact_and_wer_limits_and_round_alignment(self):
        a = example(rounds=2)
        b = deepcopy(a)
        b['reports'][0]['trials'][6]['text'] = 'Please send the draft before lunch'
        result = check(a, b, max_wer_increase_pp=0, max_exact_drop_pp=100/12)
        self.assertEqual(result['decision'], 'pass')
        self.assertEqual(result['cases'], [dict(id='plain', clip=1, repeat=2, flags=['loss'])])
        self.assertEqual(metric(result, 'groups')['candidate'], 6)
        self.assertEqual(check(a, b, max_exact_drop_pp=8)['decision'], 'fail')
        a['reports'][0]['trials'][6]['text'] = 'Please send the draft before Dinner.'
        b['reports'][0]['trials'][6]['text'] = 'Please send the draft.'
        worse = check(a, b, max_wer_increase_pp=0)
        self.assertEqual(worse['decision'], 'fail')
        self.assertEqual(worse['cases'][0]['flags'], ['more_word_errors'])
        self.assertGreater(metric(worse, 'wer')['delta'], 0)

    def test_ambiguous_critical_checks_and_missing_blind_review(self):
        a = example()
        b = deepcopy(a)
        b['reports'][0]['trials'][1]['text'] = 'Another sentence entirely.'
        result = check(a, b, max_new_critical_errors=0)
        self.assertEqual(result['decision'], 'inconclusive')
        self.assertIn('review', result['cases'][0]['flags'])
        self.assertIsNotNone(metric(result, 'critical')['reason'])
        self.assertEqual(check(a, b, max_sendable_drop_pp=0)['decision'], 'inconclusive')
        self.assertEqual(check(a, b, max_sendable_drop_pp=0, max_exact_drop_pp=0)['decision'], 'fail')
        b['reports'][0]['trials'][2]['text'] = 'We need 20 boxes.'
        self.assertEqual(check(a, b, max_new_critical_errors=0)['decision'], 'fail')

    def test_one_sided_blind_critical_vote_prevents_silent_pass(self):
        a = example()
        b = deepcopy(a)
        judge(b)
        b['reports'][0]['trials'][0]['judgment'] = 'critical'
        result = check(a, b, max_new_critical_errors=0)
        self.assertEqual(result['decision'], 'inconclusive')
        self.assertIsNone(metric(result, 'critical')['delta'])
        self.assertEqual(result['cases'][0]['flags'], ['review'])
        judge(a)
        self.assertEqual(check(a, b, max_new_critical_errors=0)['decision'], 'fail')

    def test_paired_blind_votes_resolve_reviews_and_deduplicate(self):
        a = example()
        b = deepcopy(a)
        judge(a)
        judge(b)
        b['reports'][0]['trials'][1].update(text='New context', judgment='critical')
        b['reports'][0]['trials'][2].update(text='We need 20 boxes.', judgment='critical')
        result = check(a, b, max_new_critical_errors=2, max_sendable_drop_pp=33)
        self.assertEqual(metric(result, 'critical')['status'], 'pass')
        self.assertEqual(metric(result, 'critical')['delta'], 2)
        self.assertEqual(metric(result, 'sendable')['status'], 'fail')
        self.assertAlmostEqual(metric(result, 'sendable')['delta'], -100/3)
        for case in result['cases']:
            self.assertIn('critical_vote', case['flags'])
            self.assertIn('sendability_loss', case['flags'])
        self.assertEqual(check(b, a, max_sendable_drop_pp=0, max_new_critical_errors=0)['decision'], 'pass')

    def test_incomplete_stops_quality_gates_and_enforces_completion(self):
        a = example()
        b = deepcopy(a)
        b['reports'][0]['trials'][0]['status'] = 'timeout'
        b['reports'][0]['trials'].pop()
        result = check(a, b, max_wer_increase_pp=0, min_completion_percent=100, min_groups=5)
        self.assertEqual(result['decision'], 'fail')
        self.assertAlmostEqual(metric(result, 'completion')['candidate'], 200/3)
        self.assertEqual(metric(result, 'wer')['status'], 'inconclusive')
        self.assertIsNone(metric(result, 'wer')['delta'])
        self.assertEqual([t['clip'] for t in result['cases']], [1, 6])
        self.assertEqual(check(a, b, min_completion_percent=50)['decision'], 'inconclusive')
        other = add_app(a)
        other['trials'].clear()
        result = regression.evaluate(raw(a), raw(a), 'Build', 'Build', None, {'min_completion_percent': 100})
        self.assertEqual(result['decision'], 'inconclusive')

    def test_scripted_never_measures_release_quality(self):
        for mode in ('fixture-launch', 'native-simulation'):
            a = example(mode=mode)
            b = deepcopy(a)
            b['reports'][0]['trials'][0]['text'] = 'changed'
            result = check(a, b, max_exact_drop_pp=0, min_completion_percent=100)
            self.assertEqual(result['decision'], 'inconclusive')
            self.assertFalse(result['cases'])
            self.assertTrue(all(m['candidate'] is None for m in result['metrics']))

    def test_timing_with_zero_unavailable_and_nearest_rank(self):
        offline = example()
        self.assertEqual(check(offline, offline, max_latency_increase_percent=1)['decision'], 'inconclusive')
        for mode in ('native-key-event', 'live-stop-request'):
            a = example(mode=mode)
            b = deepcopy(a)
            for i, trial in enumerate(b['reports'][0]['trials']):
                trial['wait_ms'] = 110 if i < 3 else 500
            self.assertEqual(check(a, b, max_latency_increase_percent=10)['decision'], 'pass')
            result = check(a, b, max_latency_increase_percent=9)
            self.assertEqual(result['decision'], 'fail')
            self.assertEqual(metric(result, 'latency')['delta'], 10)
            self.assertEqual(result['cases'][0]['flags'], ['slower'])
            for trial in a['reports'][0]['trials']:
                trial.update(first_ms=0, wait_ms=0)
            self.assertEqual(check(a, b, max_latency_increase_percent=10)['decision'], 'inconclusive')

    def test_model_and_pipeline_clocks(self):
        limit = {'max_latency_increase_percent': 1}
        local, stream = race(), race('livekit')
        a, b = raw(local), raw(stream)
        local_name = local['reports'][0]['app']['name']
        stream_name = stream['reports'][0]['app']['name']
        result = regression.evaluate(a, a, local_name, local_name, None, limit)
        self.assertEqual(metric(result, 'latency')['candidate'], 12002)
        result = regression.evaluate(a, b, local_name, stream_name, None, limit)
        self.assertEqual(result['decision'], 'inconclusive')
        self.assertIsNone(metric(result, 'latency')['delta'])
        replay = observations()
        edited = 'Speech + clean + concise'
        result = regression.evaluate(replay, replay, 'Speech', edited, None, limit)
        self.assertEqual(metric(result, 'latency')['delta'], 32)
        self.assertEqual(result['decision'], 'fail')
        full = json.loads(replay)
        full['pipeline_race']['kind'] = 'full'
        result = regression.evaluate(replay, raw(full), edited, edited, None, limit)
        self.assertEqual(result['decision'], 'inconclusive')

    def test_human_groups_missing_evidence_and_blind_review(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            rate, pcm = human._pcm((suite.ROOT / 'clips/plain.wav').read_bytes())
            human._stage(path, [('private target', 'voice', 'chat', rate, pcm, {})])
            a = example('human-v1', 5, directory=path)
            result = regression.evaluate(raw(a), raw(a), None, None, path, {'max_new_critical_errors': 0})
            self.assertEqual(result['decision'], 'inconclusive')
            self.assertIsNone(metric(result, 'critical')['delta'])
            judge(a)
            b = deepcopy(a)
            b['reports'][0]['trials'][1]['judgment'] = 'critical'
            rules = {'min_groups': 2, 'max_new_critical_errors': 0}
            result = regression.evaluate(raw(a), raw(b), None, None, path, rules)
            self.assertEqual(result['decision'], 'inconclusive')
            self.assertEqual(metric(result, 'critical')['status'], 'fail')
            self.assertEqual(metric(result, 'groups')['candidate'], 1)
            self.assertNotIn('private', json.dumps(result))
            rules['min_groups'] = 1
            self.assertEqual(regression.evaluate(raw(a), raw(b), None, None, path, rules)['decision'], 'fail')

    def test_incompatible_and_unknown_inputs_rejected(self):
        a = example()
        for b in (example('developer-v1', 1), example(mode='native-key-event'), example(rounds=2)):
            with self.assertRaises(ValueError):
                check(a, b, max_wer_increase_pp=1)
        for policy in ({}, {'unrecognized_rule': 0}):
            with self.assertRaises(ValueError):
                check(a, a, **policy)
        details = example('detail-v1')
        result = check(details, details, min_groups=3)
        self.assertEqual(metric(result, 'groups')['candidate'], 2)
        self.assertEqual(result['decision'], 'inconclusive')
