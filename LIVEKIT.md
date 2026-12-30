# Generate, transcribe and edit speech through LiveKit

[LiveKit Inference](https://docs.livekit.io/agents/models/inference/) lets
one LiveKit Cloud project use multiple speech models. Derby uses the
Python SDK to render WAVs and [race streaming recognizers](#race-speech-recognition-models). You don't need a room, an agent deployment or
an API key from each underlying model vendor. Availability, usage and
[billing](https://livekit.com/pricing/inference#tts) depend on your project.

## Pick a model and voice

Try either preview from the checkout without installing the SDK or adding
a key. Each example covers the same eight developer prompts twice.

```sh
./derby generate --provider livekit --scenarios developer --voices 2 \
  --output cartesia-dev-v1 --dry-run
./derby generate --provider livekit --scenarios developer \
  --model deepgram/aura-2 --voice athena --voice apollo \
  --output deepgram-dev-v1 --dry-run
```

The default is [Cartesia Sonic 3](https://docs.livekit.io/agents/models/tts/cartesia/).
The preset voices in order are Jacqueline, Blake and Robyn. For
[Deepgram Aura 2](https://docs.livekit.io/agents/models/tts/deepgram/) or
another available Inference TTS model, supply the provider/model ID and
repeat `--voice` for each compatible voice ID. Use the model's normal speed.
Preview checks local settings only. It cannot verify account access, the
model catalog or voice availability.

## Authorize a batch on macOS

Use your own login and a trusted checkout. Create an isolated Python
environment once. Activate it again for later batches.

```sh
python3.12 -m venv .tools/livekit
source .tools/livekit/bin/activate
python -m pip install 'livekit-agents==1.9.7'
./derby providers add livekit
```

Enter the project's API key and secret at the two hidden prompts.
[Keychain setup](PROVIDERS.md) has details. Derby uses the global LiveKit
Inference gateway. It sends the script and synthesis settings to the
service. Check data handling, rates and spending limits first.

The next command **authorizes paid generation**. It limits new scripted
input to 1,058 characters. It cannot guarantee a dollar limit.

```sh
./derby generate --provider livekit --scenarios developer --voices 2 \
  --output cartesia-dev-v1 --confirm-spend --max-chars 1058
./derby race --suite cartesia-dev-v1 --simulate
```

Derby disables [system fallback](https://docs.livekit.io/agents/logic/fallback-strategies/)
and rejects reported model substitutions. A failed request stops the
batch. Check billed usage before retrying. Completed clips stay cached.
The manifest records requested settings and hashes of the actual WAVs.
Listen before using a suite. Keep the original files because synthesizing
a script again can produce different speech.

The [generation guide](GENERATE.md) explains cache reuse, noisy variants,
privacy and live races. A generated voice can expose a regression on a
particular script. Use human recordings to evaluate real dictation.

## Race speech recognition models

Use the same SDK and LiveKit project credentials for direct transcription.
Derby supports [Deepgram Nova-3](https://docs.livekit.io/agents/models/stt/deepgram/)
and [AssemblyAI STT 3.7 Realtime Agent](https://docs.livekit.io/agents/models/stt/assemblyai/).
Preview a race without credentials, network calls or a desktop session.

```sh
./derby race-models --provider livekit --suite developer-v1 \
  --models deepgram/nova-3,assemblyai/assemblyai-stt-3-7-realtime-agent \
  --dry-run
```

For a cost estimate add `--usd-per-minute MODEL=RATE` for each model using
your project's rates. Review the preview before removing `--dry-run` and
adding `--confirm-spend --max-audio-seconds N`. Use the limit from the
preview. This bounds the input audio across every selected model and
round. Check your project's spending limits separately.

LiveKit and its providers receive the audio. Derby keeps reference text
and filenames local. For `human-v1`, including personal, community and
generated suites, check that you have permission to send every clip to
each provider before adding `--allow-human-audio`. Keep raw reports
private. They contain the transcribed text.

Derby opens a fresh stream for each clip with English selected and no
configured fallback models or retries. After the WebSocket handshake,
it feeds frames at real-time pace. The [LiveKit SDK](https://docs.livekit.io/reference/python/livekit/agents/inference/stt.html)
resamples to 16 kHz mono PCM16. Derby joins all final segments in order.
Interim text can establish first-text latency but never becomes the
scored transcript. A missing final or unfinished last partial fails the
trial.

- **First text** starts at stream creation and includes connection setup.
  It ends on the first nonempty interim, preflight or final transcript.
- **Finalization** runs from the end of audio input through stream
  completion. This includes the SDK's wait for late results. The gateway
  can leave a connection open after the last transcript, so this metric
  can include an inactivity timeout.
- **Elapsed time** covers connection setup, paced audio and finalization.
  Choose a `--timeout` longer than the longest clip with room for setup
  and finalization.

Keep these measurements separate from native dictation app wait times
and local file processing times.

## Compare cleanup models

Use the same project for [cleanup requests](CLEANUP_ADAPTERS.md#preview-livekit-cleanup).
[Pipeline races](PIPELINES.md) can reuse saved recognition results or
start from a suite of WAVs. Cleanup has separate text permissions and
input limits.
