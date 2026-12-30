# Speech providers

Use [generate](GENERATE.md) to create benchmark **inputs** from Derby's
scripted development prompts. All four providers produce synthetic speech.
Label it as AI-generated when sharing results or playing it for others.
Review each take against the spoken script before scoring a dictation app.
The same saved clips can be used offline without model access.

| Provider | Default model | First voice | Speed |
| --- | --- | --- | --- |
| `local` | `mespeak-2.0.2` | `en-us` | 0.7–1.2 |
| `livekit` | `cartesia/sonic-3` | Jacqueline | 1.0 |
| `elevenlabs` | `eleven_multilingual_v2` | Darian | 0.7–1.2 |
| `openai` | `gpt-realtime-2.1-mini` | `marin` | 0.7–1.2 |

## Try it locally

Install Node and run the following once. Rendering then works offline.
The local adapter uses the same meSpeak version as Derby's developer suite.

```sh
npm install --prefix .tools --ignore-scripts mespeak@2.0.2
./derby generate --provider local --ids correction-01 --voices 2 --output local-demo-v1
```

Default voice order is `en-us`, `en-rp`, `en-sc`, `en-wm`, `en-n`, `en`.
Use `--voice en-sc` to choose one. Speed 1.0 requests 155 words per minute.

## Manage cloud credentials

Use a trusted checkout and your own macOS login with Xcode Command Line
Tools. Choose one provider, then enter its credential at the hidden prompt.
Never put a key in a command line, voice ID, model name, report or file.

```sh
./derby providers add elevenlabs
./derby providers status elevenlabs
```

Derby compiles a temporary Swift helper and saves a non-synchronizing
generic password under `com.minor-inventions.dictation-derby.tts` in Keychain.
macOS may prompt for access. The helper exchanges credential data with
Derby over private pipes. The generation process holds the credential in
memory for the batch. Use a restricted project key and configure provider
spending controls. Anyone sharing that login may be able to use saved keys.

`./derby providers status` checks for saved items locally. It never validates
a key against a provider. To replace or forget an item, run
`./derby providers remove elevenlabs`. Revoke it separately through the provider.
Deleting a key leaves generated files and cached clips intact.

Use `--dry-run` to preview a batch without credentials. A paid request
requires `--confirm-spend` and `--max-chars N`. The limit counts uncached
script characters. It cannot bound charges for tokens, output audio or
other units. Generation sends the script and synthesis settings to the
selected provider. Check its data handling terms before authorizing use.
If a request fails, check usage before retrying. Derby does not
automatically retry a failed request.

## LiveKit Inference

Follow [LiveKit setup](LIVEKIT.md) for the optional SDK and model-specific
voice IDs. `./derby providers add livekit` asks for both the LiveKit
project API key and secret. A single saved project credential covers the
supported models available to that project.

## ElevenLabs

The [speech endpoint](https://elevenlabs.io/docs/api-reference/text-to-speech/convert)
accepts an API key, a model and a voice ID. Derby requests 24 kHz PCM.
Use the default model or `--model eleven_flash_v2_5`. Both support
[adjustable speed](https://elevenlabs.io/docs/eleven-api/guides/how-to/text-to-speech/migrate-from-openai).

The five presets follow the [Infinity voice list](https://elevenlabs.io/docs/help-center/product/voices/my-voices/what-are-default-voices)
in this order. If a preset is unavailable to your account, supply
`--voice` with a 20-character voice ID you have permission to use.

| Voice | ID |
| --- | --- |
| Darian | `gOupLcAkjEnguROwi4oS` |
| Talia | `OZ0L6eISlOejga3XjDFt` |
| Elara | `WQP7cQUF5aAS6Axh5yaa` |
| Baxter | `jSuBIjxMKhqIfb0wCK1F` |
| Eldrin | `6WwXjDDEMyNmFG95zycZ` |

## OpenAI

Use an isolated Python environment. Keep it active for generation so
Derby can find the optional WebSocket client.

```sh
python3.12 -m venv .tools/openai
source .tools/openai/bin/activate
python -m pip install 'websockets==15.0.1'
./derby providers add openai
./derby generate --provider openai --scenarios developer --voices 2 \
  --output realtime-demo-v1 --dry-run
```

Derby uses [OpenAI Realtime text-to-speech](https://developers.openai.com/api/docs/guides/text-to-speech)
with a fresh text-only input and one audio response per clip. The
[voice order](https://developers.openai.com/api/reference/resources/realtime/client-events)
is `marin`, `cedar`, `alloy`, `ash`, `ballad`, `coral`, `echo`, `sage`,
`shimmer`, `verse`. Derby requests a verbatim reading, caps each response
at 2,048 output tokens and rejects incomplete responses. The model can
still paraphrase a line or answer a spoken question. Listen before use.
