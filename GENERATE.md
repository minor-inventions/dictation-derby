# Generate a private voice benchmark

Use one script across several synthetic voices. Derby renders each clip to
a file once, then every dictation app receives the same WAV during a live
race. Generation never opens a microphone or plays audio. A simulated race
checks the workflow with scripted answers.

## Try two local voices

With Node installed, install meSpeak once under the ignored tools directory.
Rendering then works offline on macOS or Linux.

```sh
npm install --prefix .tools --ignore-scripts mespeak@2.0.2
./derby generate --provider local --voice en-us --voice en-rp \
  --ids correction-01,developer-01 --output walkthrough-v1
./derby suites
./derby race --simulate --suite walkthrough-v1 -o results/walkthrough.json
./derby report results/walkthrough.json --html results/walkthrough.html
```

Derby saves four clips in `results/generated/walkthrough-v1/`. Check the
WAVs against the prompts before drawing conclusions. A model may skip a
correction, expand an acronym differently or even improvise an answer.
Exclude a bad prompt across **all** voices by generating a fresh version
with a shorter `--ids` list. The cache lets you reuse the other clips.

## Preview cloud usage

Preview [LiveKit Inference](LIVEKIT.md), OpenAI or ElevenLabs without
credentials, network access or paid requests. Choose **one** provider for
each suite. For example, these commands preview 16 and 40 clips respectively.

```sh
./derby generate --provider livekit --scenarios developer --voices 2 \
  --output livekit-dev-v1 --dry-run
./derby generate --provider elevenlabs --scenarios developer --voices 5 \
  --output developer-realistic-v1 --dry-run
```

The preview counts uncached requests and characters. Use `--price-per-1k`
with your own estimated USD rate per thousand characters for a rough cost.
Providers may charge for tokens, duration or other usage. **The character
limit cannot cap your bill.** Check the provider's prices and account limits
before authorizing a batch.

On macOS, follow [provider setup](PROVIDERS.md) for dependencies and the
Keychain prompt. Use a trusted checkout. For LiveKit, the following example
authorizes up to 1,058 scripted input characters, enough for the eight
developer scripts with two default voices in an empty cache.

```sh
./derby providers add livekit
./derby generate --provider livekit --scenarios developer --voices 2 \
  --output livekit-dev-v1 --confirm-spend --max-chars 1058
```

Uncached cloud generation requires **both** authorization flags. If the
batch exceeds the limit, Derby stops before requesting any speech.
Omitting both previews an uncached cloud batch. If every clip is already
cached, Derby can build the suite offline. Add `--dry-run` to prevent any
generation or output, even from cache.

Only the built-in script and synthesis settings go to the speech model.
For example, the first correction says “Move the design review to Thursday,
actually Friday, at three.” The intended final text “Move the design review
to Friday at 3.” stays local during generation. A live race is a separate
decision. The receiving apps may transmit the resulting audio. Follow the
[live setup](NATIVE.md) and confirm `--allow-human-audio` for this imported
audio format once you have permission.

## Select the same material for every voice

- `--scenarios developer` selects one category. The default uses all 52
  scripted development prompts. Free-form and held-out prompts are excluded.
  `--ids` selects specific scripts in order. See `./derby scenarios`.
- `--voices N` takes the first N provider defaults. Alternatively repeat
  `--voice ID` for each desired voice. Defaults and supported `--model` and
  `--speed` options depend on the [adapter](PROVIDERS.md).
- Choose a unique lowercase name ending in a version like `-v1`. Existing
  suites are never replaced. Keep batches within 256 clips and 300 MiB.
- For a paired [background noise test](CONDITIONS.md), use the clean
  directory as input. Keep its original suite name for both runs.

```sh
./derby noise results/generated/walkthrough-v1 --snr-db 15 --output results/walkthrough-noisy
./derby race --simulate --suite walkthrough-v1 --human-dir results/walkthrough-noisy \
  -o results/walkthrough-noisy.json
```

## Reproducibility and privacy

The manifest binds script IDs, scenario library digest, intended text,
provider, requested model and voice, speed, generator version, spoken
input hash and WAV hashes. Keep the original suite. A provider can change
a model behind the same name. Replay and validation use the stored WAVs
and require no credentials. Voice-level scores describe these samples
only. Use human recordings for evidence about real speakers.

Derby saves each completed request in `results/tts-cache-v1/` before
continuing. The cache key covers the spoken text hash and synthesis
settings, including the model and voice. It is shared across output
names within the checkout. If interrupted, check provider usage before
retrying. A failed or interrupted request may still have been billed.
Preview the same command again to see what remains.

The cache, suites and reports stay under ignored `results/`. Keep them
private and check your rights to the voices and outputs. Derby's
community publishing command accepts personal recordings only.
