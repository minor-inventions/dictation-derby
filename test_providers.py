"""Provider boundary tests. No Keychain, network, local voice dependency or playback."""
import base64
from contextlib import redirect_stderr, redirect_stdout
from email.message import Message
import io
import json
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import human
import providers as p


def render(name, **overrides):
    opts = p.DEFAULTS[name]
    args = dict(model=opts['model'], voice=opts['voices'][0], text='Please say hello.', speed=1.0)
    args.update(overrides)
    return p.synthesize(name, **args)


class ProviderTests(unittest.TestCase):
    def setUp(self):
        p._credentials.cache_clear()
        self.addCleanup(p._credentials.cache_clear)
        self.keychain = self.mock(p, '_keychain', return_value=b'["secret-test"]')
        self.https = self.mock(p.http.client, 'HTTPSConnection')
        self.connect = self.mock(p, '_connect')

    def mock(self, obj, name, **kwargs):
        mock = patch.object(obj, name, **kwargs)
        self.addCleanup(mock.stop)
        return mock.start()

    def test_offline_validation_rejects_invalid_requests(self):
        for name, change in (('openai', dict(model='gpt&redirect=example')),
                             ('elevenlabs', dict(voice='a/../../path')),
                             ('elevenlabs', dict(model='bad')),
                             ('openai', dict(voice='unknown')),
                             ('openai', dict(text=' ')),
                             ('local', dict(voice='../../other')),
                             ('livekit', dict(speed=2)),
                             ('openai', dict(speed=float('nan'))),
                             ('openai', dict(speed=True))):
            with self.subTest(provider=name, change=change), self.assertRaises(p.ProviderError):
                render(name, **change)
        self.keychain.assert_not_called()
        self.https.assert_not_called()
        self.connect.assert_not_called()

    def test_local_never_uses_keychain_or_plays_audio(self):
        run = self.mock(p.subprocess, 'run')
        run.return_value.stdout = b'wav'
        self.assertEqual(render('local', speed=0.8), b'wav')
        self.assertEqual(run.call_args.args[0], ['node', 'tools/speak.cjs'])
        self.assertEqual(json.loads(run.call_args.kwargs['input']),
                         dict(voice='en-us', text='Please say hello.', speed=0.8))
        self.keychain.assert_not_called()

    def test_elevenlabs_request_and_audio(self):
        conn = self.https.return_value
        result = conn.getresponse.return_value
        result.status = 200
        result.headers = Message()
        result.headers['Content-Type'] = 'audio/pcm'
        result.read.return_value = b'\x01\x02'
        self.assertEqual(human._pcm(render('elevenlabs', speed=1.1)), (24000, b'\x01\x02'))
        self.https.assert_called_once_with('api.elevenlabs.io', timeout=60)
        method, path = conn.request.call_args.args
        self.assertEqual(method, 'POST')
        self.assertEqual(path, '/v1/text-to-speech/gOupLcAkjEnguROwi4oS?output_format=pcm_24000')
        opts = conn.request.call_args.kwargs
        self.assertEqual(opts['headers']['xi-api-key'], 'secret-test')
        self.assertEqual(json.loads(opts['body']), dict(text='Please say hello.',
                         model_id='eleven_multilingual_v2', voice_settings={'speed': 1.1}))
        result.read.assert_called_once_with(p.MAX_PCM + 1)
        conn.close.assert_called_once()

    def test_no_redirect_retry_or_response_body_on_failure(self):
        conn = self.https.return_value
        result = conn.getresponse.return_value
        result.status = 307
        result.read.return_value = b'secret-test'
        with self.assertRaisesRegex(p.ProviderError, 'HTTP 307') as cm:
            render('elevenlabs')
        result.read.assert_not_called()
        self.assertNotIn('secret-test', str(cm.exception))
        conn.request.assert_called_once()
        conn.close.assert_called_once()

    def test_invalid_audio(self):
        result = self.https.return_value.getresponse.return_value
        result.status = 200
        for mime, data, length in [('application/json', b'{}', 2), ('audio/pcm', b'\0\0', 2),
                                   ('audio/pcm', b'a', 1), ('audio/pcm', b'ab', 4),
                                   ('audio/pcm', b'a' * (p.MAX_PCM + 2), p.MAX_PCM + 2)]:
            result.headers = Message()
            result.headers['Content-Type'] = mime
            result.headers['Content-Length'] = str(length)
            result.read.return_value = data
            with self.assertRaises(p.ProviderError):
                render('elevenlabs')

    def test_openai_realtime_one_request_per_clip(self):
        ws = self.connect.return_value.__enter__.return_value
        ws.recv.side_effect = [json.dumps(e) for e in [
            dict(type='session.created'), dict(type='session.updated'), dict(type='session.updated'),
            dict(type='response.output_audio.delta', delta=base64.b64encode(b'xy').decode()),
            dict(type='response.output_audio.delta', delta=base64.b64encode(b'yz').decode()),
            dict(type='response.done', response=dict(status='completed'))]]
        self.assertEqual(human._pcm(render('openai', speed=1.1)), (24000, b'xyyz'))
        self.connect.assert_called_once_with('gpt-realtime-2.1-mini', 'secret-test')
        session, request = [json.loads(call.args[0]) for call in ws.send.call_args_list]
        self.assertEqual(session['type'], 'session.update')
        self.assertEqual(session['session']['audio']['output'],
                         dict(format=dict(type='audio/pcm', rate=24000), voice='marin', speed=1.1))
        self.assertEqual(request['type'], 'response.create')
        self.assertEqual(request['response']['max_output_tokens'], 2048)
        self.assertEqual(request['response']['input'][0]['content'][0]['text'], 'Please say hello.')
        self.assertNotIn('secret-test', json.dumps(request))

    def test_provider_errors_are_sanitized(self):
        ws = self.connect.return_value.__enter__.return_value
        for event in [dict(type='error', message='secret-test'),
                      dict(type='response.done', response=dict(status='incomplete')),
                      dict(type='response.output_audio.delta', delta='secret-test')]:
            ws.recv.side_effect = ['{"type":"session.updated"}', json.dumps(event)]
            with self.assertRaises(p.ProviderError) as cm:
                render('openai')
            self.assertNotIn('secret-test', str(cm.exception))
        self.https.side_effect = OSError('secret-test')
        with self.assertRaises(p.ProviderError) as cm:
            render('elevenlabs')
        self.assertNotIn('secret-test', str(cm.exception))

    def test_livekit_two_credentials(self):
        adapter = self.mock(p.livekit_provider, 'synthesize', return_value=b'wav')
        self.keychain.return_value = b'["key","secret"]'
        for _ in range(2):
            self.assertEqual(render('livekit'), b'wav')
        self.keychain.assert_called_once_with('get', 'livekit')
        self.assertEqual(adapter.call_args.args[-2:], ('key', 'secret'))

    def test_credential_operations(self):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out), patch.object(p.sys, 'platform', 'darwin'), \
                patch.object(p.sys.stdin, 'isatty', return_value=True), \
                patch.object(out, 'isatty', return_value=True), \
                patch.object(p.getpass, 'getpass', side_effect=['secret-key', 'secret-secret']):
            self.assertEqual(p.main(['add', 'livekit']), 0)
            self.keychain.assert_called_once_with('add', 'livekit', b'["secret-key", "secret-secret"]')
            self.assertEqual(p.main(['status', 'livekit']), 0)
            self.keychain.assert_called_with('status', 'livekit')
            self.assertEqual(p.main(['remove', 'livekit']), 0)
            self.keychain.assert_called_with('remove', 'livekit')
        self.assertNotIn('secret', out.getvalue())

    def test_never_echo_unexpected_arguments(self):
        for args in (['add', 'openai', 'secret-test'], ['add', 'secret-test']):
            out = io.StringIO()
            with redirect_stderr(out), self.assertRaises(SystemExit):
                p.main(args)
            self.assertNotIn('secret-test', out.getvalue())
        self.keychain.assert_not_called()

    def test_reject_echo_fallback_and_malformed_credentials(self):
        with patch.object(p.sys.stdin, 'isatty', return_value=True), \
                patch.object(p.sys.stderr, 'isatty', return_value=True), \
                patch.object(p.getpass, 'getpass', side_effect=p.getpass.GetPassWarning()):
            with self.assertRaises(p.ProviderError):
                p._add('openai')
        self.keychain.assert_not_called()
        for bad in (b'not JSON', b'[""]', b'["abc\\nxyz"]', b'["x","y"]'):
            self.keychain.return_value = bad
            with self.assertRaises(p.ProviderError):
                render('openai')
        self.connect.assert_not_called()


class TransportTests(unittest.TestCase):
    def test_openai_fixed_endpoint_and_private_headers(self):
        client = SimpleNamespace(connect=Mock())
        with patch.dict(sys.modules, {'websockets.sync.client': client}):
            p._connect('gpt-realtime-2.1-mini', 'secret-test')
        endpoint, = client.connect.call_args.args
        self.assertEqual(endpoint, 'wss://api.openai.com/v1/realtime?model=gpt-realtime-2.1-mini')
        options = client.connect.call_args.kwargs
        self.assertEqual(options['additional_headers'], {'Authorization': 'Bearer secret-test'})
        self.assertIsNone(options['proxy'])
        self.assertTrue(options['logger'].disabled)


    def test_credentials_travel_only_over_stdin(self):
        with patch.object(p.sys, 'platform', 'darwin'), patch.object(subprocess, 'run') as run:
            run.return_value = subprocess.CompletedProcess([], 0, b'')
            self.assertEqual(p._keychain('add', 'openai', b'secret-test'), b'')
            self.assertNotIn('secret-test', str([call.args for call in run.call_args_list]))
            self.assertEqual(run.call_args.kwargs['input'], b'secret-test')
            self.assertTrue(run.call_args.kwargs['capture_output'])
            run.return_value = subprocess.CompletedProcess([], 2, b'')
            self.assertIsNone(p._keychain('status', 'openai'))
            with self.assertRaisesRegex(p.ProviderError, 'providers add'):
                p._keychain('get', 'openai')
            run.return_value = subprocess.CompletedProcess([], 3, b'')
            with self.assertRaisesRegex(p.ProviderError, 'remove'):
                p._keychain('add', 'openai')
