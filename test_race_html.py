"""Check the standalone report against real scorer and comparison contracts."""
from html.parser import HTMLParser
import unittest
from unittest.mock import patch

import bench
import comparison
import details
import diagnostics
import race_html
import study
import suite
from test_study import example, raw


def page(data, scorer):
    source = raw(data)
    scores = scorer(source)
    return race_html.render(scores, comparison.within(source, scores=scores))


class Document(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.tags = []
        self.attrs = set()
        self.stack = []
        self.feed(text)
        self.close()

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        self.attrs.update(name for name, _ in attrs)
        if tag not in ('meta', 'br'):
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if self.stack.pop() != tag:
            raise AssertionError(f'Unbalanced HTML at {tag}')


class HtmlReport(unittest.TestCase):
    def test_complete_study(self):
        data = example(suite.load('developer-v1'), mode='native-key-event')
        trial = data['reports'][1]['trials'][0]
        trial['text'] = trial['text'].replace('Protocol.swift', 'Wrong.swift')
        text = page(data, study.diagnose)
        for expected in ('Developer dictation', 'New</bdi> vs <bdi>Base', 'Round 2 of 2',
                         '31/32 exact', 'Wrong detail', 'path-source', 'Details lost',
                         '16 clips', '95% interval', 'Inconclusive', '+7.50 ms', 'First text p50'):
            self.assertIn(expected, text)
        self.assertNotIn('Wrong.swift', text)
        self.assertNotIn('Protocol.swift', text)
        self.assertFalse(Document(text).stack)

    def test_incomplete_keeps_failures_out_of_competition(self):
        data = example(suite.load('developer-v1'))
        data['reports'][0]['trials'].clear()
        data['reports'][1]['trials'][0]['status'] = 'timeout'
        data['reports'][1]['trials'][1]['status'] = 'error'
        text = page(data, study.diagnose)
        for expected in ['Incomplete run', '32 unattempted', 'Timeout', 'Error', 'No attempts']:
            self.assertIn(expected, text)
        for unexpected in ['<th scope="col">Wins', 'Paired differences', 'nan%', 'Final text p50']:
            self.assertNotIn(unexpected, text)

    def test_scripted_labels_and_offline_safety(self):
        for mode in ('fixture-launch', 'native-simulation'):
            rows = [dict(id=c['id'], status='ok', text='private speech', wait_ms=25, first_ms=10)
                    for c in bench.corpus()]
            bad = '</style><img src="https://example.com/" onerror="go()">'
            data = dict(protocol='v1', manifest=bench.MANIFEST, mode=mode, platform='private platform',
                        provenance=dict(settings='private settings'), reports=[
                            dict(app=dict(name=bad, version='<script>run()</script>',
                                          processing='private processing', command=['private command']),
                                 trials=rows),
                            dict(app=dict(name='Other & Co'), trials=rows)])
            text = page(data, diagnostics.diagnose)
            self.assertIn('Scripted results', text)
            self.assertIn('&lt;script&gt;run()&lt;/script&gt;', text)
            self.assertIn('Other &amp; Co', text)
            self.assertIn("default-src 'none'", text)
            for unexpected in (bad, 'private', '>Wins<', '95% interval', 'Paired differences'):
                self.assertNotIn(unexpected, text)
            document = Document(text)
            self.assertFalse(document.stack)
            self.assertFalse({'script', 'iframe', 'img', 'a', 'object', 'link'} & set(document.tags))
            self.assertFalse({'src', 'href', 'onerror'} & document.attrs)

    def test_human_labels_are_anonymous(self):
        # Use a single synthetic case to exercise the human scorer with no recordings.
        row = dict(id='private-clip', category='private-case', speaker='private-speaker',
                   target='private answer')
        corpus = suite.Suite('human-v1', suite.ROOT, 'a' * 64, [row])
        with patch.object(suite, 'load', return_value=corpus):
            text = page(example(corpus, repeats=1), study.diagnose)
        self.assertNotIn('private', text)
        self.assertNotIn('Details lost', text)
        self.assertIn('Too few groups', text)
        self.assertIn('Clip 001', text)
        self.assertIn('Group 1', text)

    def test_solo_detail(self):
        trials = [dict(id=c['id'], status='ok', text=c['target']) for c in details.corpus()]
        data = dict(protocol='detail-v1', manifest=details.MANIFEST, mode='offline-text',
                    reports=[dict(app=dict(name='Solo'), trials=trials)], platform='test')
        text = page(data, details.diagnose)
        self.assertIn('Contrast pairs', text)
        self.assertIn('12/12', text)
        self.assertIn('quantity', text)
        self.assertNotIn('Final text p50', text)
        self.assertNotIn('Patel', text)

    def test_blind_judgments_are_distinct_from_detail_checks(self):
        data = example(suite.load('v1'))
        data['judgment_seed'] = 12
        for entry in data['reports']:
            for row in entry['trials']:
                row['judgment'] = 'sendable'
        data['reports'][0]['trials'][0]['judgment'] = 'critical'
        text = page(data, study.diagnose)
        self.assertIn('Critical error', text)
        self.assertIn('11 sendable', text)
        self.assertIn('Sendable drafts', text)
        self.assertNotIn('never run', text)
