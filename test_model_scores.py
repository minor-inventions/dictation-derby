"""Recognition metrics from synthetic observations, without launching recognizers."""
import json
import unittest

import comparison
import generate
import model_contract
import model_scores
import race_html
import scenarios
import study
import suite
from test_race_html import Document
from test_study import example, raw


def race(provider='local', protocol='v1', repeats=1):
    corpus = suite.load(protocol)
    data = example(corpus, repeats)
    data.update(mode='model-race', model_race=dict(provider=provider, timeout_seconds=180))
    stream = provider == 'livekit'
    names = model_contract.LIVEKIT_MODELS if stream else ('baseline', 'candidate')
    for index, entry in enumerate(data['reports']):
        entry['app'] = dict(name=names[index], processing='cloud' if stream else 'local',
                            usd_per_minute=0.01 if index == 0 else None)
        for i, trial in enumerate(entry['trials']):
            trial['elapsed_ms'] = 12000 + i
            if stream:
                trial.update(first_text_ms=400 + i, finalize_ms=200 + i)
            if index == 0:
                trial['text'] = corpus.rows[i % len(corpus.rows)]['spoken']
    return data


class ModelScores(unittest.TestCase):
    def test_script_and_target_metric_are_distinct(self):
        for protocol in ('v1', 'developer-v1'):
            result = study.diagnose(raw(race(protocol=protocol, repeats=2)))
            script, target = [entry['summary'] for entry in result['reports']]
            self.assertEqual(script['model']['script_wer_on_success'], 0)
            self.assertGreater(script['wer_on_success'], 0)
            self.assertGreater(target['model']['script_wer_on_success'], 0)
            self.assertEqual(target['wer_on_success'], 0)
            self.assertEqual(target['exact_per_attempt'], 1)
            self.assertIn('script_alignment', result['reports'][1]['trials'][0])
            self.assertNotIn('wait_ms', result['reports'][0]['trials'][0])
            self.assertNotIn('wait_ms', result['paired'][0]['metrics'])
            self.assertNotIn('Protocol.swift', json.dumps(result))

    def test_stream_timing_and_cost_use_different_denominators(self):
        data = race('livekit', repeats=2)
        rows = data['reports'][0]['trials']
        rows[0] = dict(id=rows[0]['id'], repeat=1, status='error')
        rows[1] = dict(id=rows[1]['id'], repeat=1, status='timeout')
        del rows[-2:]
        result = study.diagnose(raw(data))
        self.assertFalse(result['complete'])
        self.assertNotIn('paired', result)
        first, other = result['reports']
        m = first['summary']['model']
        attempted = sum(t['audio_seconds'] for t in first['trials'][:10])
        seconds = sum(t['audio_seconds'] for t in first['trials'][2:10])
        self.assertAlmostEqual(m['successful_audio_seconds'], seconds)
        self.assertAlmostEqual(m['attempted_audio_seconds'], attempted)
        self.assertEqual(m['coverage'], 8 / 12)
        self.assertEqual(m['failure_rate'], 2 / 10)
        self.assertAlmostEqual(m['estimated_cost_usd'], attempted * .01 / 60)
        self.assertEqual(m['estimated_usd_per_hour'], .6)
        self.assertIsNone(other['summary']['model']['estimated_cost_usd'])
        self.assertAlmostEqual(m['real_time_factor'], sum(12000 + i for i in range(2, 10)) / 1000 / seconds)
        self.assertEqual(m['first_text_ms_p50'], 405)
        self.assertEqual(m['elapsed_ms_p50'], 12005)
        self.assertEqual(m['finalize_ms_p50'], 205)
        self.assertNotIn('first_text_ms', first['trials'][1])
        self.assertEqual(first['trials'][2]['finalize_ms'], 202)
        text = model_scores.render(result)
        self.assertIn('Incomplete run', text)
        self.assertIn('8/12 successful', text)
        self.assertIn('20.0% failures', text)
        self.assertIn('Finalization p50 205.0 ms', text)
        self.assertIn('— per audio hour', text)
        html = race_html.render(result, [])
        self.assertIn('Finalization p50', html)
        self.assertIn('205.0 ms', html)
        self.assertNotIn('Paired differences', html)

    def test_no_success_and_explicit_free_rate(self):
        data = race()
        for entry in data['reports']:
            entry['trials'].clear()
        first = data['reports'][0]
        first['app']['usd_per_minute'] = 0
        first['trials'].append(dict(id='plain', repeat=1, status='timeout'))
        scores = study.diagnose(raw(data))
        failed, absent = [e['summary']['model'] for e in scores['reports']]
        self.assertEqual(failed['estimated_cost_usd'], 0)
        self.assertEqual(failed['failure_rate'], 1)
        self.assertEqual(absent['coverage'], 0)
        self.assertIsNone(absent['failure_rate'])
        for m in (failed, absent):
            for key in ('real_time_factor', 'elapsed_ms_p50', 'first_text_ms_p50', 'script_wer_on_success'):
                self.assertIsNone(m[key])
        self.assertIn('$0 per audio hour', model_scores.render(scores))
        page = race_html.render(scores, [])
        self.assertIn('No attempts', page)
        self.assertNotIn('First text p50', page)
        self.assertNotIn('Finalization p50', page)

    def test_private_speaker_labels_and_script_availability(self):
        prompt, = scenarios.select(ids='correction-01')
        for source, field in [('generated', 'by_voice'), ('personal', 'by_speaker')]:
            rows = [dict(id='a', speaker='hidden', category='correction', target=prompt['target'])]
            corpus = suite.Suite('human-v1', suite.ROOT, 'b' * 64, rows, dict(a=1.5),
                                 dict(a=prompt), dict(track=source, split='dev'))
            data = example(corpus, repeats=1)
            entry = data['reports'][0]
            entry['trials'][0].update(elapsed_ms=800, text=generate._spoken(prompt))
            scored = study.score_app(entry, corpus, 'offline-text', 1, False, False)
            model_scores.enrich_entry(scored, entry, corpus, 'local')
            self.assertEqual(scored['summary']['model']['script_wer_on_success'],
                             0 if source == 'generated' else None)
            self.assertEqual(scored['summary'][field][0]['elapsed_ms_p50'], 800)
            self.assertNotIn('hidden', json.dumps(scored))
            self.assertNotIn('Thursday', json.dumps(scored))

    def test_mixed_providers_keep_their_own_clocks_in_comparison(self):
        pair, entries = comparison.selected(raw(race()), raw(race('livekit')), 'baseline',
                                            model_contract.LIVEKIT_MODELS[0], None, 'diagnostics-v2')
        page = race_html.comparison_page(pair, entries)
        self.assertIn('Local file', page)
        self.assertIn('LiveKit stream', page)
        self.assertIn('Compare accuracy only', page)
        self.assertIsNone(pair['baseline']['model']['first_text_ms_p50'])
        self.assertEqual(pair['candidate']['model']['first_text_ms_p50'], 402)
        self.assertIsNone(pair['deltas']['mean_wait_ms'])
        self.assertNotIn('wait_ms', pair['paired']['metrics'])

    def test_html_selection_and_output_safety(self):
        data = race()
        data['reports'][1]['trials'][1]['text'] = 'private response'
        source = raw(data)
        result = study.diagnose(source)
        pairs = comparison.within(source, scores=result)
        pair, entries = comparison.selected(source, source, 'baseline', 'candidate', None, 'diagnostics-v2')
        selected = race_html.comparison_page(pair, entries)
        result['reports'][0]['app']['name'] = '<script>unsafe()</script>\x1b'
        full = race_html.render(result, pairs)
        text = model_scores.render(result)
        self.assertNotIn('\x1b', text)
        self.assertIn('&lt;script&gt;', full)
        self.assertIn('Baseline · baseline', selected)
        for page in (full, selected):
            doc = Document(page)
            self.assertFalse(doc.stack)
            self.assertNotIn('script', doc.tags)
            for phrase in ('Model leaderboard', 'Real-time factor', 'Script WER', 'Target WER',
                           'USD/hour', 'Local file', 'Elapsed p50'):
                self.assertIn(phrase, page)
            for phrase in ('private response', 'Final text p50', 'First text p50', 'app minus'):
                self.assertNotIn(phrase, page)
