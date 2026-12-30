from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import unittest
from unittest.mock import patch

import scenarios


class Scenarios(unittest.TestCase):
    def test_stable_stratified_library(self):
        rows = scenarios.load()
        self.assertEqual(len(rows), 100)
        self.assertEqual(len({r['id'] for r in rows}), 100)
        self.assertEqual(len({r['prompt'] for r in rows}), 100)
        self.assertEqual(len({r['category'] for r in rows}), 10)
        self.assertEqual(len({r['category'] for r in rows[:10]}), 10)
        self.assertTrue(all(r['split'] == 'dev' for r in rows[:10]))
        for split, count in [('dev', 8), ('holdout', 2)]:
            selected = scenarios.select(split)
            self.assertEqual(Counter(r['category'] for r in selected),
                             {r['category']: count for r in rows})
            for row in selected:
                self.assertIn(row['id'], [r['id'] for r in rows])
                self.assertRegex(row['id'], r'^[a-z]+(?:-[a-z]+)*-[0-9]{2}$')
                self.assertTrue(row['id'].startswith(row['category'] + '-'))
                self.assertTrue(row['prompt'].strip())
                self.assertEqual(row['target'] is None, not row['prompt'].startswith('Say “'))
                if row['target'] is not None:
                    self.assertTrue(row['target'].strip())
            for category in ['ai-prompt', 'spontaneous', 'long-form']:
                self.assertTrue(all(row['target'] is None for row in scenarios.select(split, category)))

    def test_selection_checks_split_category_and_order(self):
        ids = ['names-05', 'developer-01', 'conversation-03']
        for requested in [ids, ', '.join(ids)]:
            self.assertEqual([r['id'] for r in scenarios.select(ids=requested)], ids)
        self.assertEqual(len(scenarios.select('holdout', 'negation')), 2)
        for kwargs in [dict(split='test'), dict(category='unknown'), dict(ids=['unknown']),
                       dict(ids='negation-09'), dict(split='holdout', ids=ids),
                       dict(ids=ids, category='names'), dict(ids=ids + ids),
                       dict(ids=[]), dict(ids=''), dict(ids='names-05,')]:
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                scenarios.select(**kwargs)

    def test_changed_library_rejected_and_local_edits_isolated(self):
        original = scenarios.load()
        original[0]['critical']['aliases'].append('Test.')
        self.assertNotIn('Test.', scenarios.load()[0]['critical']['aliases'])
        with patch.object(scenarios, 'FILE') as fake:
            fake.read_bytes.return_value = b'[]'
            with self.assertRaisesRegex(ValueError, 'Changed scenario library'):
                scenarios.load()

    def test_all_approved_forms_and_reversals(self):
        for row in scenarios.load():
            with self.subTest(case=row['id']):
                if row['category'] not in ('negation', 'correction'):
                    self.assertIsNone(scenarios.evaluate(row, 'anything', 'anything'))
                    continue
                check, target = row['critical'], row['target']
                self.assertTrue(check['reversals'])
                for reference in [target, *check['aliases']]:
                    for text in [target, *check['aliases']]:
                        variation = text.upper().replace('’', "'").replace(' ', '  ').removesuffix('.')
                        self.assertEqual(scenarios.evaluate(row, reference, variation), 'match')
                    for wrong in check['reversals']:
                        self.assertEqual(scenarios.evaluate(row, reference, wrong), 'mismatch')
                        self.assertEqual(scenarios.evaluate(row, wrong, reference), 'review')
                for ambiguous in ['Yes.', target + ' Or try something else.', 'Never ' + target, '']:
                    self.assertEqual(scenarios.evaluate(row, target, ambiguous), 'review')

    def test_similar_values_and_changed_instructions_need_review(self):
        row = scenarios.select(ids='correction-05')[0]
        for value in ['1.5', '150', '-15', '15%', '50, sorry, 15', '15 or 50']:
            draft = f'Set the timeout to {value} seconds.'
            self.assertEqual(scenarios.evaluate(row, row['target'], draft), 'review')
        self.assertEqual(scenarios.evaluate(row, row['target'], 'Set the timeout to 50 seconds.'), 'mismatch')
        row = scenarios.select(ids='negation-01')[0]
        for draft in ['Do not delete the staging database. Clear the database.',
                      'Delete the staging database.', 'Don’t delete the production database. Just clear the cache.']:
            self.assertEqual(scenarios.evaluate(row, row['target'], draft), 'review')

    def test_cli_limits_output_to_selected_split(self):
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(scenarios.main(['--json']), 0)
        self.assertEqual(json.loads(out.getvalue()), scenarios.select())
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(scenarios.main(['--split', 'holdout', '--ids', 'names-09']), 0)
        self.assertIn('names-09', out.getvalue())
        self.assertNotIn('names-10', out.getvalue())
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as exit:
            scenarios.main(['--ids', 'names-09'])
        self.assertEqual(exit.exception.code, 2)
