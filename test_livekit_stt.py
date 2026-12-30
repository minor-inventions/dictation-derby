"""Exercise the recognizer and the pinned LiveKit SDK with a fake speech gateway."""
import asyncio
import base64
from contextlib import redirect_stderr
import importlib.util
import io
import json
import logging
import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import wave

import livekit_stt as lk


def wav(rate=16000, ms=125):
    buf = io.BytesIO()
    with wave.open(buf, 'wb') as f:
        f.setparams((1, 2, rate, 0, 'NONE', ''))
        f.writeframes(b'\x01\x02' * (rate * ms // 1000))
    return buf.getvalue()


class Offline(unittest.TestCase):
    def test_validate_without_sdk(self):
        for model in lk.MODELS:
            lk.validate(model)
        for model in ('', None, 'auto', 'deepgram/nova-3:en', 'https://other.invalid'):
            with self.assertRaises(ValueError):
                lk.validate(model)
        with patch.object(lk.metadata, 'version', return_value='1.0.0'):
            with self.assertRaisesRegex(ValueError, 'livekit-agents'):
                lk.preflight()

    def test_no_implicit_credentials(self):
        for credentials in (None, [], ['fake'], ('fake', ''), 'xy'):
            with self.assertRaisesRegex(ValueError, 'secret'):
                lk.transcribe(lk.MODELS[0], wav(), credentials=credentials, timeout=5)

    def test_sanitized_failure_and_timeout(self):
        level = logging.root.manager.disable
        for error, expected in [(RuntimeError('sensitive'), ValueError), (TimeoutError('sensitive'), TimeoutError)]:
            with patch.object(lk, 'preflight'), patch.object(lk, '_stream', side_effect=error):
                with self.assertRaises(expected) as exc:
                    lk.transcribe(lk.MODELS[0], wav(), credentials=['fake', 'sensitive'], timeout=1)
                self.assertNotIn('sensitive', str(exc.exception))
                self.assertEqual(logging.root.manager.disable, level)


class Socket:
    closed = False

    def __init__(self, behavior):
        self.messages = asyncio.Queue()
        self.sent = []
        self.behavior = behavior

    def send(self, event, text=''):
        self.messages.put_nowait(dict(type=event, transcript=text))

    async def send_str(self, data):
        msg = json.loads(data)
        self.sent.append(msg)
        if msg['type'] == 'session.create':
            self.send('session.created')
        elif msg['type'] == 'input_audio' and len(self.sent) == 2:
            self.send('interim_transcript', 'Draft')
            if self.behavior == 'premature':
                self.send('session.closed')
            elif self.behavior != 'interim':
                self.send('final_transcript', 'First.')
        elif msg['type'] == 'session.finalize':
            if self.behavior == 'hang':
                return
            if self.behavior == 'failed':
                self.send('error', 'sensitive')
            elif self.behavior == 'ok':
                self.send('final_transcript', 'Last.')
            else:
                self.send('interim_transcript', 'Not final')
            self.send('session.closed')

    async def ping(self):
        self.messages.put_nowait(None)

    async def receive(self):
        import aiohttp
        msg = await self.messages.get()
        if msg is None:
            return SimpleNamespace(type=aiohttp.WSMsgType.PONG)
        return SimpleNamespace(type=aiohttp.WSMsgType.TEXT, data=json.dumps(msg))

    async def close(self):
        self.closed = True


@unittest.skipUnless(importlib.util.find_spec('livekit') and importlib.util.find_spec('livekit.agents'),
                     'requires optional livekit-agents')
class SDK(unittest.TestCase):
    def transcribe(self, model, behavior, rate=16000, timeout=3):
        import aiohttp
        calls = []

        async def connect(session, url, **kwargs):
            calls.append(url)
            params = SimpleNamespace(response=SimpleNamespace(status=101))
            trace, = session.trace_configs
            if behavior == 'redirect':
                await trace.on_request_redirect.send(session, None, params)
            await trace.on_request_end.send(session, None, params)
            self.socket = Socket(behavior)
            return self.socket

        with patch.object(aiohttp.ClientSession, 'ws_connect', connect), \
                patch.dict(os.environ, LIVEKIT_INFERENCE_URL='https://other.invalid'):
            try:
                return lk.transcribe(model, wav(rate), credentials=('fake', 'x' * 40), timeout=timeout)
            finally:
                self.assertEqual(len(calls), 1)
                self.assertTrue(calls[0].startswith('wss://agent-gateway.livekit.cloud/v1/stt?'))
                if behavior != 'redirect':
                    self.assertTrue(self.socket.closed)

    def test_real_sdk_complete_and_paced(self):
        for model, rate in [(lk.MODELS[0], 16000), (lk.MODELS[1], 24000), (lk.MODELS[0], 22050)]:
            with self.subTest(model=model):
                result = self.transcribe(model, 'ok', rate)
                self.assertEqual(result['text'], 'First. Last.')
                self.assertGreater(result['first_text_ms'], 0)
                self.assertLessEqual(result['first_text_ms'], result['elapsed_ms'])
                self.assertGreaterEqual(result['finalize_ms'], 0)
                self.assertGreaterEqual(result['elapsed_ms'] - result['finalize_ms'], 120)
                start, *frames, end = self.socket.sent
                self.assertEqual(start['model'], model)
                self.assertNotIn('fallback', start)
                self.assertEqual(start['connection']['retries'], 0)
                self.assertEqual(start['settings']['sample_rate'], '16000')
                self.assertEqual(start['settings']['encoding'], 'pcm_s16le')
                self.assertEqual(end['type'], 'session.finalize')
                audio = b''.join(base64.b64decode(f['audio']) for f in frames)
                self.assertAlmostEqual(len(audio), 4000, delta=2)
                if rate == 16000:
                    self.assertEqual(audio, b'\x01\x02' * 2000)

    def test_failure_never_returns_a_partial_or_retries(self):
        for behavior in ('premature', 'failed', 'interim', 'partial', 'redirect'):
            with self.subTest(behavior=behavior), redirect_stderr(io.StringIO()) as log:
                with self.assertRaises(ValueError) as exc:
                    self.transcribe(lk.MODELS[0], behavior)
                self.assertNotIn('sensitive', log.getvalue() + str(exc.exception))

    def test_stalled_drain_times_out(self):
        with self.assertRaises(TimeoutError):
            self.transcribe(lk.MODELS[0], 'hang', timeout=.35)
