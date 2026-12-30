"""Exercise Derby's LiveKit boundary without network access or credentials."""
import asyncio
import base64
import importlib.util
import json
import logging
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import human
import livekit_provider as lk
import providers


class LiveKit(unittest.TestCase):
    def test_models_and_voice_selection(self):
        for voice in lk.VOICES:
            providers.validate('livekit', lk.DEFAULT_MODEL, voice, 1.0)
        providers.validate('livekit', 'deepgram/aura-2', 'athena', 1)
        for args in [('https://other.invalid', 'athena', 1), ('deepgram/aura-2', lk.VOICES[0], 1),
                     ('deepgram/aura-2', 'athena', 1.2), (lk.DEFAULT_MODEL, 'bad:voice', 1)]:
            with self.assertRaises(providers.ProviderError):
                providers.validate('livekit', *args)

    def test_error_never_logs_credentials(self):
        level = logging.root.manager.disable
        for error in [ImportError('secret'), RuntimeError('secret')]:
            with patch.object(lk, '_render', side_effect=error), self.assertRaises(providers.ProviderError) as exc:
                lk.synthesize(lk.DEFAULT_MODEL, lk.VOICES[0], 'test', 1, 'key', 'secret')
            self.assertNotIn('secret', str(exc.exception))
            self.assertEqual(logging.root.manager.disable, level)

    @unittest.skipUnless(importlib.util.find_spec('livekit') and importlib.util.find_spec('livekit.agents'),
                         'requires optional livekit-agents')
    def test_real_sdk_fake_transport(self):
        import aiohttp

        pcm = b'\x01\x00' * lk.RATE
        sent = []

        class Socket:
            closed = False

            def __init__(self):
                self.messages = asyncio.Queue()

            async def send_str(self, packet):
                data = json.loads(packet)
                sent.append(data)
                if data['type'] == 'session.flush':
                    if fallback:
                        self.messages.put_nowait(dict(
                            type='fallback_activated', model='other', cause='unknown',
                            provider='other', voice='other', fallback_type='system_default'))
                    self.messages.put_nowait(dict(type='output_audio', audio=base64.b64encode(pcm).decode()))
                    self.messages.put_nowait(dict(type='done'))

            async def receive(self):
                msg = await self.messages.get()
                return SimpleNamespace(type=aiohttp.WSMsgType.TEXT, data=json.dumps(dict(msg, session_id='test')))

            async def close(self):
                self.closed = True

        async def connect(url, **kwargs):
            self.assertTrue(url.startswith('wss://agent-gateway.livekit.cloud/v1/tts?'))
            return Socket()

        with patch.object(aiohttp.ClientSession, 'ws_connect', side_effect=connect) as gateway:
            fallback = False
            args = ('deepgram/aura-2', 'athena', 'Test.', 1, 'fake', 'x' * 40)
            rate, audio = human._pcm(lk.synthesize(*args))
            self.assertEqual(rate, lk.RATE)
            # The SDK can append a 10 ms silent end-of-segment marker.
            self.assertTrue(audio == pcm or audio == pcm + bytes(lk.RATE // 50))
            self.assertEqual(gateway.call_count, 1)
            self.assertTrue(sent[0]['fallback']['disable_system_default_fallback'])
            request = next(m for m in sent if m['type'] == 'input_transcript')
            self.assertEqual(request['transcript'].strip(), 'Test.')
            self.assertEqual(request['generation_config']['voice'], 'athena')
            fallback = True
            with self.assertRaises(providers.ProviderError):
                lk.synthesize(*args)
