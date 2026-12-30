# Generate speech through LiveKit

[LiveKit Inference](https://docs.livekit.io/agents/models/inference/) lets
one LiveKit Cloud project use multiple speech models. Derby uses the
Python SDK to render WAVs. You don't need a room, an agent deployment or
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
