"""Stream one verified WAV to an explicitly selected LiveKit Inference recognizer."""
import asyncio
from importlib import metadata
import logging
import math

import human
import model_contract

MODELS = model_contract.LIVEKIT_MODELS
RATE = 16000
SDK_VERSION = '1.9.7'


def validate(model):
    model_contract.check_model('livekit', model)


def preflight():
    """Keep preview, scoring and local model runs independent of the optional SDK."""
    try:
        if metadata.version('livekit-agents') != SDK_VERSION:
            raise ImportError
        import aiohttp
        from livekit import rtc
        from livekit.agents import APIConnectOptions, APITimeoutError, inference, stt
    except Exception:
        raise ValueError(f'Install livekit-agents=={SDK_VERSION} as described in LIVEKIT.md.') from None


async def _feed(stream, connected, rate, pcm):
    from livekit import rtc
    await connected.wait()
    clock = asyncio.get_running_loop().time
    start = clock()
    # Deliver 20 ms frames as if captured in real time. Absolute deadlines
    # avoid accumulating sleep drift. The SDK resamples and flushes the tail.
    step = 2 * (rate // 50)
    for i in range(0, len(pcm), step):
        data = pcm[i:i + step]
        frame = rtc.AudioFrame(data, rate, 1, len(data) // 2)
        await asyncio.sleep(max(0, start + (i + len(data)) / (2 * rate) - clock()))
        stream.push_frame(frame)
    stream.end_input()
    return clock()


async def _collect(stream):
    from livekit.agents.stt import SpeechEventType as Event
    clock = asyncio.get_running_loop().time
    segments = []
    remaining = 16384
    first = None
    partial = False
    async for event in stream:
        if event.type not in (Event.INTERIM_TRANSCRIPT, Event.PREFLIGHT_TRANSCRIPT, Event.FINAL_TRANSCRIPT):
            continue
        if not event.alternatives:
            continue
        text = event.alternatives[0].text.strip()
        if not text:
            continue
        if first is None:
            first = clock()
        partial = event.type != Event.FINAL_TRANSCRIPT
        if not partial:
            remaining -= len(text.encode('utf-8')) + bool(segments)
            if remaining < 0:
                raise ValueError('Transcript too long.')
            segments.append(text)
    # A previous final is insufficient when a later utterance never finalized.
    if not segments or partial:
        raise ValueError('Missing final transcript.')
    return ' '.join(segments), first, clock()


async def _stream(model, rate, pcm, credentials):
    import aiohttp
    from livekit.agents import APIConnectOptions, APITimeoutError, inference

    connected = asyncio.Event()

    async def reject_redirect(*args):
        raise ValueError('Unexpected redirect.')

    async def opened(session, context, params):
        # Do not queue up a burst of audio while waiting for the handshake.
        if params.response.status == 101:
            connected.set()

    trace = aiohttp.TraceConfig()
    trace.on_request_redirect.append(reject_redirect)
    trace.on_request_end.append(opened)
    options = APIConnectOptions(max_retry=0)
    async with aiohttp.ClientSession(trace_configs=[trace]) as session:
        async with inference.STT(
            model=model, language='en', sample_rate=RATE, fallback=[],
            api_key=credentials[0], api_secret=credentials[1], http_session=session,
            base_url='https://agent-gateway.livekit.cloud/v1', conn_options=options,
        ) as engine:
            start = asyncio.get_running_loop().time()
            async with engine.stream(conn_options=options) as stream:
                sender = asyncio.create_task(_feed(stream, connected, rate, pcm))
                reader = asyncio.create_task(_collect(stream))
                try:
                    end, (text, first, done) = await asyncio.gather(sender, reader)
                except APITimeoutError:
                    raise TimeoutError from None
                finally:
                    sender.cancel()
                    reader.cancel()
                    await asyncio.gather(sender, reader, return_exceptions=True)
    if done < end:
        raise ValueError('Recognition ended before the clip finished.')
    return dict(text=text, elapsed_ms=(done - start) * 1000, first_text_ms=(first - start) * 1000,
                finalize_ms=(done - end) * 1000)


def transcribe(model, wav, *, timeout, credentials):
    """Recognize one clip. Never include server messages or request headers in errors."""
    validate(model)
    if (not isinstance(credentials, (list, tuple)) or len(credentials) != 2
            or not all(isinstance(v, str) and v.strip() for v in credentials)):
        raise ValueError('Add the LiveKit project key and secret first.')
    if type(timeout) not in (float, int) or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError('Choose a positive finite timeout.')
    preflight()
    # The CLI runs one model at a time. SDK diagnostics can include provider data.
    previous = logging.root.manager.disable
    try:
        logging.disable(logging.CRITICAL)
        rate, pcm = human._pcm(wav)
        return asyncio.run(asyncio.wait_for(_stream(model, rate, pcm, credentials), timeout))
    except (TimeoutError, asyncio.TimeoutError):
        raise TimeoutError('LiveKit transcription timed out.') from None
    except Exception:
        raise ValueError('LiveKit transcription failed. Check project access and usage.') from None
    finally:
        logging.disable(previous)
