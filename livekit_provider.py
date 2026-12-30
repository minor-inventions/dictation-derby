"""File-only speech synthesis through the optional LiveKit Inference SDK."""
import asyncio
import io
import logging
import os
import re
import wave

DEFAULT_MODEL = 'cartesia/sonic-3'
VOICES = ('9626c31c-bec5-4cca-baa8-f8ba9e84c8bc',  # Jacqueline
          'a167e0f3-df7e-4d52-a9c3-f949145efdab',  # Blake
          'f31cc6a7-c1e8-4764-980c-60a361443dd1')  # Robyn
RATE = 24000


def validate(model, voice, speed):
    from providers import ProviderError
    if not isinstance(model, str) or not re.fullmatch(r'[a-z0-9-]{1,40}/[a-zA-Z0-9._-]{1,80}', model):
        raise ProviderError('Use a LiveKit Inference model such as cartesia/sonic-3.')
    if (not isinstance(voice, str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,128}', voice)
            or (voice in VOICES and not model.startswith('cartesia/'))):
        raise ProviderError('Choose a matching LiveKit --voice ID for that model.')
    if speed != 1:
        raise ProviderError('LiveKit uses the native voice speed. Omit --speed.')


async def _render(model, voice, text, key, secret):
    import aiohttp
    from livekit.agents import APIConnectOptions, inference

    # Use a dedicated session outside AgentSession. Reject redirects and ignore
    # gateway overrides in the environment when using a Keychain credential.
    async def reject_redirect(*args):
        raise ValueError('Unexpected redirect')

    trace = aiohttp.TraceConfig()
    trace.on_request_redirect.append(reject_redirect)
    options = APIConnectOptions(max_retry=0, timeout=30)
    pcm, fallbacks = bytearray(), []
    async with aiohttp.ClientSession(trace_configs=[trace]) as session:
        async with inference.TTS(
            model=model, voice=voice, sample_rate=RATE, api_key=key, api_secret=secret,
            base_url='https://agent-gateway.livekit.cloud/v1', http_session=session,
            disable_system_default_fallback=True, conn_options=options,
        ) as engine:
            engine.on('fallback_activated', fallbacks.append)
            async with engine.synthesize(text, conn_options=options) as stream:
                async for packet in stream:
                    frame = packet.frame
                    if frame.sample_rate != RATE or frame.num_channels != 1:
                        raise ValueError('Unexpected audio format')
                    pcm.extend(bytes(frame.data))
                    if len(pcm) > 120 * RATE * 2:
                        raise ValueError('Audio too long')
    if fallbacks or not pcm or len(pcm) % 2:
        raise ValueError('Missing or substituted audio')
    buf = io.BytesIO()
    with wave.open(buf, 'wb') as wav:
        wav.setparams((1, 2, RATE, 0, 'NONE', 'not compressed'))
        wav.writeframes(pcm)
    return buf.getvalue()


def synthesize(model, voice, text, speed, api_key, api_secret):
    from providers import ProviderError
    validate(model, voice, speed)
    if os.getenv('LK_DUMP_TTS'):
        raise ProviderError('Unset LK_DUMP_TTS before generating private audio.')
    if not api_key or not api_secret:
        raise ProviderError('Add the LiveKit project key and secret first.')
    # SDK error logs may include response bodies. This CLI runs one request at a time.
    previous = logging.root.manager.disable
    try:
        logging.disable(logging.CRITICAL)
        return asyncio.run(asyncio.wait_for(_render(model, voice, text, api_key, api_secret), 90))
    except ImportError:
        raise ProviderError('Install livekit-agents==1.9.7 as described in LIVEKIT.md.') from None
    except Exception:
        raise ProviderError('LiveKit generation failed. Check project access, model and voice. '
                            'Check usage before retrying.') from None
    finally:
        logging.disable(previous)
