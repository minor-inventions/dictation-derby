import json
import unittest

import compare
import details


class PairedComparison(unittest.TestCase):
    def setUp(self):
        self.trials = [dict(id=row['id'], text=row['target'], status='ok')
                       for row in details.corpus()]
        self.entry = dict(app=dict(name='private', command=['private']), trials=self.trials)
        self.before = self.raw()

    def raw(self, **changes):
        data = dict(protocol='detail-v1', manifest=details.MANIFEST, mode='offline-text',
                    platform='private', reports=[self.entry])
        data.update(changes)
        return json.dumps(data).encode()

    def test_collapse_and_recovery(self):
        self.trials[9]['text'] = 'allow thirteen days'
        result = compare.compare(self.before, self.raw())
        self.assertEqual(result['lost'], ['en-us-days-1'])
        self.assertEqual(result['candidate']['collapsed'], [['en-us-days-0', 'en-us-days-1']])
        self.assertEqual(result['transitions'][0]['after'], 'mismatch')
        self.assertEqual(compare.compare(self.raw(), self.before)['recovered'], result['lost'])
        for value in ('private', 'Patel', 'thirteen'):
            self.assertNotIn(value, json.dumps(result))

    def test_both_wrong(self):
        for t in self.trials[:2]:
            t['text'] = 'Invite someone to lunch.'
        result = compare.compare(self.before, self.raw())
        self.assertEqual(len(result['lost']), 2)
        self.assertEqual(len(result['candidate']['collapsed']), 1)

    def test_different_wrong_name_is_visible_without_disclosing_it(self):
        self.trials[0]['text'] = 'Invite Tina Patel to lunch.'
        initial = self.raw()
        self.trials[0]['text'] = 'invite Tina Patel to lunch'
        self.assertEqual(compare.compare(initial, self.raw())['changed_mismatches'], [])
        self.trials[0]['text'] = 'Invite Gina Patel to lunch.'
        result = compare.compare(initial, self.raw())
        self.assertEqual(result['changed_mismatches'], ['en-us-invite-0'])
        self.assertEqual(result['transitions'], [])
        self.assertNotIn('Patel', json.dumps(result))

    def test_incomplete_and_review(self):
        self.trials[8]['text'] = 'Allow 30% days.'
        self.trials[1]['status'] = 'error'
        self.trials[2]['status'] = 'timeout'
        self.trials.pop()
        result = compare.compare(self.before, self.raw())
        self.assertFalse(result['complete'])
        self.assertEqual(result['candidate']['collapsed'], [])
        self.assertEqual([row['after'] for row in result['transitions']],
                         ['error', 'timeout', 'review', 'unattempted'])

    def test_bad_inputs(self):
        for raw in (self.raw(reports=[self.entry, dict(self.entry, app=dict(name='other'))]),
                    self.raw(protocol='v1'), self.raw(manifest='other')):
            with self.assertRaises(ValueError):
                compare.compare(self.before, raw)

    def test_decimals_cost_both_pairs_and_use_one_scorer(self):
        for trial in self.trials:
            trial['text'] = trial['text'].replace('Print 2', 'Print 20.')
        raw = self.raw()
        scored = details.diagnose(raw)
        self.assertEqual(scored['diagnostics'], 'diagnostics-v2')
        summary = scored['reports'][0]['summary']
        self.assertEqual(summary['exact'], 20)
        self.assertGreater(summary['wer_on_success'], 0)
        result = compare.compare(self.before, raw)
        self.assertEqual(result['diagnostics'], 'diagnostics-v2')
        self.assertEqual(result['candidate']['pairs_matched'], 10)
        self.assertEqual(len(result['lost']), 4)
        historical = compare.compare(self.before, raw, 'diagnostics-v1')
        self.assertEqual(historical['candidate']['pairs_matched'], 12)
        self.assertEqual(historical['lost'], [])
        self.trials[10]['text'] = 'Print 20.5 copies.'
        diff = compare.compare(raw, self.raw())
        self.assertEqual(diff['changed_mismatches'], ['en-us-copies-0'])
        self.assertEqual(diff['candidate']['collapsed'], [['en-us-copies-0', 'en-us-copies-1']])
