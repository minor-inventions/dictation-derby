"""Run one isolated cleanup trial on an untrusted draft, without audio or targets."""
import asyncio
from datetime import timedelta
import json
import logging
from pathlib import Path
import re
import subprocess
import tempfile

import livekit_stt
import local_stt
import model_contract
import reports

LIVEKIT_MODELS = ('openai/gpt-5.4-mini', 'google/gemini-3.1-flash-lite')
GATEWAY = 'https://agent-gateway.livekit.cloud/v1/chat/completions'
MAX_TEXT = 16 * 1024
MAX_RESPONSE = 128 * 1024  # JSON escaping and metadata in addition to the text.


def _check_text(text):
    try:
        if (isinstance(text, str) and len(text) <= MAX_TEXT and text.strip()
                and '\0' not in text and len(text.encode('utf-8')) <= MAX_TEXT):
            return
    except UnicodeError:
        pass
    raise ValueError('Expected nonblank UTF-8 cleanup text up to 16 KiB without NULs.')


def _check_inputs(prompt, transcript, timeout):
    if not model_contract.number(timeout, model_contract.MAX_TIMEOUT, 'timeout'):
        raise ValueError('Use a positive timeout.')
    _check_text(prompt)
    _check_text(transcript)


def load(path):
    """Validate an explicit local configuration without executing commands."""
    return local_stt.load(path, audio=False)


def local(argv, prompt, transcript, *, timeout):
    _check_inputs(prompt, transcript, timeout)
    try:
        local_stt.check_command(argv, audio=False)
        with tempfile.TemporaryDirectory() as tmp:
            folder = str(Path(tmp).resolve())
            # A private, unlinked stdin avoids pipe deadlock if the child never reads.
            with tempfile.TemporaryFile(dir=folder) as request:
                request.write(json.dumps(dict(prompt=prompt, transcript=transcript),
                                         ensure_ascii=False).encode('utf-8'))
                request.seek(0)
                result = local_stt.run_command(argv, folder, timeout, stdin=request)
        return dict(text=result['text'], cleanup_ms=result['elapsed_ms'],
                    input_tokens=None, output_tokens=None)
    except (TimeoutError, subprocess.TimeoutExpired):
        raise TimeoutError('Local cleanup timed out.') from None
    except (OSError, ValueError, subprocess.SubprocessError):
        raise ValueError('Local cleanup failed. Check the command and UTF-8 output.') from None


def preflight():
    """Check the same optional installation as STT without credentials or network."""
    livekit_stt.preflight()
    try:
        import aiohttp
        from livekit.api import AccessToken, InferenceGrants
    except ImportError:
        raise ValueError(f'Install livekit-agents=={livekit_stt.SDK_VERSION} as described in LIVEKIT.md.') from None


def _completion(raw, elapsed, model):
    data = reports.loads(raw.decode('utf-8'))
    if 'error' in data or len(data['choices']) != 1:
        raise ValueError
    # Providers may return their own name or a dated snapshot of the requested alias.
    vendor, name = model.split('/')
    actual = data['model'].removeprefix(vendor + '/')
    if not re.fullmatch(re.escape(name) + r'(?:-[0-9]{4}-[0-9]{2}-[0-9]{2}|-[0-9]{3})?', actual):
        raise ValueError
    choice = data['choices'][0]
    message = choice['message']
    if (choice['finish_reason'] != 'stop' or message['role'] != 'assistant'
            or message.get('refusal') or message.get('tool_calls') or message.get('function_call')):
        raise ValueError
    text = message['content']
    _check_text(text)
    usage = data.get('usage')
    if usage is None:
        usage = {}
    counts = (usage.get('prompt_tokens'), usage.get('completion_tokens'))
    for n in counts:
        if n is not None and (type(n) is not int or not 0 <= n <= 1_000_000):
            raise ValueError
    return dict(text=text, cleanup_ms=elapsed, input_tokens=counts[0], output_tokens=counts[1])


async def _request(model, prompt, transcript, credentials):
    import aiohttp
    from livekit import api

    # Use the SDK's inference grant with a single non-streaming Chat Completions
    # request. This exposes finish_reason and lets us reject redirects and cap bytes.
    token = (api.AccessToken(*credentials).with_identity('agent')
             .with_inference_grants(api.InferenceGrants(perform=True))
             .with_ttl(timedelta(minutes=10)).to_jwt())
    headers = {'Authorization': 'Bearer ' + token, 'Accept-Encoding': 'identity'}
    body = dict(model=model, stream=False, max_completion_tokens=4096, messages=[
        dict(role='system', content=prompt),
        dict(role='user', content=transcript),
    ])
    clock = asyncio.get_running_loop().time
    raw = bytearray()
    # The caller enforces one deadline across connection, headers and body.
    async with aiohttp.ClientSession(trust_env=False, auto_decompress=False,
                                     timeout=aiohttp.ClientTimeout(total=None)) as client:
        start = clock()
        async with client.post(GATEWAY, headers=headers, json=body, allow_redirects=False) as response:
            if response.status != 200:
                raise ValueError
            async for block in response.content.iter_chunked(8192):
                if len(raw) + len(block) > MAX_RESPONSE:
                    raise ValueError
                raw.extend(block)
            elapsed = (clock() - start) * 1000
    return _completion(raw, elapsed, model)


def livekit(model, prompt, transcript, *, credentials, timeout):
    _check_inputs(prompt, transcript, timeout)
    if model not in LIVEKIT_MODELS:
        raise ValueError('Choose a supported LiveKit cleanup model.')
    if (not isinstance(credentials, (list, tuple)) or len(credentials) != 2
            or not all(isinstance(v, str) and v.strip() for v in credentials)):
        raise ValueError('Add the LiveKit project key and secret first.')
    preflight()
    previous = logging.root.manager.disable
    try:
        logging.disable(logging.CRITICAL)
        return asyncio.run(asyncio.wait_for(_request(model, prompt, transcript, credentials), timeout))
    except (TimeoutError, asyncio.TimeoutError):
        raise TimeoutError('LiveKit cleanup timed out.') from None
    except Exception:
        raise ValueError('LiveKit cleanup failed. Check project access and usage.') from None
    finally:
        logging.disable(previous)
