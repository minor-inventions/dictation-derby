"""Exercise regression and history reports with real, locally scored observations."""
from pathlib import Path
import tempfile
import unittest

import baseline_store
import gate_report
import regression
import suite
from test_race_html import Document
from test_study import example, raw


def compare(data, **limits):
    source = raw(data)
    return regression.evaluate(source, source, 'Base', data['reports'][1]['app']['name'], None, limits)


class GateReport(unittest.TestCase):
    def setUp(self):
        self.data = example(suite.load('developer-v1'), repeats=1, mode='native-key-event')
        self.draft = self.data['reports'][1]['trials'][0]

    def offline(self, page):
        doc = Document(page)
        self.assertFalse(doc.stack)
        self.assertIn("default-src 'none'", page)
        self.assertFalse({'script', 'link', 'img', 'iframe', 'object'} & set(doc.tags))
        self.assertFalse({'href', 'src', 'onerror', 'onclick', 'onload'} & doc.attrs)

    def test_failure_shows_observation_change_rule_and_flagged_trial(self):
        self.draft['text'] = self.draft['text'].replace('Protocol.swift', 'Other.swift')
        result = compare(self.data, max_new_critical_errors=0, max_latency_increase_percent=3,
                         max_wer_increase_pp=.5, max_exact_drop_pp=1, min_completion_percent=100)
        terminal = gate_report.render(result)
        page = gate_report.html(result)
        self.offline(page)
        for output in (terminal, page):
            for expected in ('FAIL', '1 new', 'Max new 0', 'Max rise 0.5 pp', '-6.25 pp',
                             '+7 ms (+4.67%)', 'Lost critical detail', 'path-source'):
                self.assertIn(expected, output)
            for private in ('Protocol.swift', 'Other.swift', 'never run'):
                self.assertNotIn(private, output)
        self.assertIn('more in JSON or HTML', terminal)
        self.assertIn(result['cases'][-1]['id'], page)

    def test_rounding_does_not_hide_a_breach(self):
        # A 4.664% rise over the default 150 ms baseline.
        for t in self.data['reports'][1]['trials']:
            t['wait_ms'] = 156.996
        result = compare(self.data, max_latency_increase_percent=4.662)
        for output in (gate_report.render(result), gate_report.html(result)):
            self.assertIn('Max rise 4.662%', output)
            self.assertIn('(+4.664', output)
            self.assertIn('FAIL', output)

    def test_missing_evidence_and_safe_labels(self):
        label = 'A&<script>\n::warning::test\r##[error]bad\x1b[0m\u202e'
        self.data['reports'][1]['app']['name'] = label
        result = compare(self.data, max_sendable_drop_pp=1)
        terminal = gate_report.render(result)
        for control in ('\x1b', '\r', '\u202e', '::', '##['):
            self.assertNotIn(control, terminal)
        page = gate_report.html(result)
        self.offline(page)
        self.assertIn('A&amp;&lt;script&gt;', page)
        for output in (terminal, page):
            self.assertIn('INCONCLUSIVE', output)
            self.assertIn('Blind sendability', output)
            self.assertIn('Max drop 1 pp', output)

    def test_ordinal_refs_for_private_speech(self):
        result = compare(self.data, max_wer_increase_pp=.5)
        result.update(protocol='human-v1', cases=[dict(id='private-clip', clip=17, repeat=2, flags=['review'])])
        for output in (gate_report.render(result), gate_report.html(result)):
            self.assertIn('Clip 017', output)
            self.assertNotIn('private-clip', output)
            self.assertIn('PASS', output)

    def test_history_integrates_with_storage_and_marks_gaps(self):
        with tempfile.TemporaryDirectory() as temp:
            baseline_store.save(Path(temp), 'fixed', raw(self.data), app='Base')
            for text in (self.draft['text'], None, 'private candidate draft'):
                data = example(suite.load('developer-v1'), repeats=1, mode='native-key-event')
                if text:
                    data['reports'][1]['trials'][0]['text'] = text
                else:
                    data['reports'][1]['trials'][0]['status'] = 'timeout'
                result = regression.evaluate(raw(self.data), raw(data), 'Base', 'New', None,
                                             {'max_exact_drop_pp': 0})
                baseline_store.record(Path(temp), 'fixed', result)
            rows = baseline_store.history(Path(temp), 'fixed')
        terminal = gate_report.history(rows)
        page = gate_report.history_html(rows)
        self.offline(page)
        self.assertIn('<svg role="img"', page)
        self.assertRegex(page, r'M8\.00,[\d.]+ M292\.00,')
        for output in (terminal, page):
            for expected in ('PASS', 'FAIL', 'INCONCLUSIVE', '93.75%', rows[-1]['candidate_sha256'][:12]):
                self.assertIn(expected, output)
            self.assertNotIn('private candidate draft', output)
        brief = gate_report.history_html(rows[:1])
        self.offline(brief)
        self.assertIn('M150.00,42.00', brief)

    def test_history_disambiguates_labels_and_changed_policy(self):
        row = dict(timestamp='2026-03-01T23:45:07+00:00', decision='pass',
                   baseline_sha256='a' * 64, candidate_sha256='b' * 64, metrics={}, new_critical_errors=None)
        rows = [dict(row, candidate_label_sha256='c' * 64, policy_sha256='e' * 64),
                dict(row, candidate_label_sha256='d' * 64, policy_sha256='f' * 64)]
        for render in (gate_report.history, gate_report.history_html):
            self.assertNotIn('Policy changed', render([row]))
            output = render(rows)
            self.assertIn('Policy changed', output)
            for symbol in 'cdef':
                self.assertIn(symbol * 8, output)
                self.assertNotIn(symbol * 64, output)

    def test_empty_history(self):
        self.assertIn('No recorded checks', gate_report.history([]))
        page = gate_report.history_html([])
        self.offline(page)
        self.assertIn('No recorded checks', page)
        self.assertNotIn('<svg', page)
