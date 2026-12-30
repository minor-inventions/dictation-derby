# Race speech recognition models

Use `./derby race-models` to test recognizers directly on a fixed set of WAVs.
Use [app races](NATIVE.md) when you want to include a dictation app's
cleanup, shortcut handling and insertion into an editor. Derby keeps these
measurements separate.

## Plan a race

This preview needs only Python 3.9+. It reads the local suite, checks the
model identifiers and counts the audio. It never looks up credentials or
contacts a provider.

```sh
./derby race-models --provider livekit --suite developer-v1 \
  --models deepgram/nova-3,assemblyai/assemblyai-stt-3-7-realtime-agent \
  --dry-run
```

This selects 16 clips for each model. The first model is the baseline.
Each model receives the same audio in manifest order. Derby rotates the
first model to run for each clip and round, running one trial at a time.
Use `--repeats 2` to repeat the race, up to ten rounds. Each repeat
transcribes the audio again and can incur another charge.

- **LiveKit** streams audio at real-time pace with one fresh connection per
  trial. See [LiveKit setup](LIVEKIT.md#race-speech-recognition-models).
- **Local** launches a trusted program on each WAV. The
  [offline example](LOCAL_MODELS.md#try-pocketsphinx-offline) runs a real
  English recognizer without a service account.

Choose one provider per run. Use `./derby suites` to find benchmarks.
The default is the six-clip `v1` suite. The [developer suite](DEVELOPER.md)
checks identifiers, commands and other details. You can also use
[personal](RECORD.md), [generated](GENERATE.md), [community](PUBLISH.md)
and [imported](HUMAN.md) suites. Check permission for every recipient
before adding `--allow-human-audio` to run any of these recording suites.
A local executable can also transmit audio. The offline-only `detail-v1`
protocol still uses its separate adapter format.

## Control usage

Use `--usd-per-minute MODEL=RATE` once per model for which you know the
rate. For example, `--usd-per-minute deepgram/nova-3=0.01` illustrates the
syntax with a hypothetical rate. Missing prices stay unknown. Estimates
multiply full attempted audio minutes by your rate, including failed
attempts. Billing increments, connection length, project credits and other
fees may change actual costs.

A LiveKit run defaults to preview. After checking the audio, recipients and
pricing, authorize it with **both** `--confirm-spend` and
`--max-audio-seconds N`. The limit covers all models and rounds combined,
rounded up to whole seconds. It limits input audio, not the bill. Set
provider spending limits separately. Never put credentials in command
arguments. LiveKit uses the existing macOS Keychain entry.

Each trial has a 180-second deadline by default, adjustable with
`--timeout` up to 600 seconds. For streaming, include the duration of the
longest clip plus connection and finalization time. Errors and timeouts
are recorded without provider messages. Derby continues with the next
trial and does not retry. Press Ctrl-C to stop. Completed observations are
saved if interrupted. A cancelled in-flight request may still be billed.

## Interpret the result

```sh
./derby validate results/sphinx-v1.json
./derby report results/sphinx-v1.json --json
./derby report results/sphinx-v1.json --html results/sphinx-v1.html
```

Add `-o FILE` to the race command for a named private report. Otherwise
use `./derby report` for the latest default run. Pass the same
`--human-dir DIR` for a custom corpus or noisy variant. Raw JSON includes
transcripts. Keep it private. Scoring, validation and [HTML export](HTML.md)
use the original local audio and never call a recognizer. Check model
labels before sharing.

The leaderboard keeps baseline order. Compare coverage and failure rate
before accuracy. Word error rates (WER) include only successful trials.

- **Script WER** compares recognition with the words used to synthesize
  each clip. It is available for the bundled and generated scripts.
  Verify generated audio, since a synthesis model can change the words.
- **Target WER** compares recognition with the intended final text. A
  faithful transcript can include a spoken correction or punctuation
  command the writer wanted removed. Exact matches also require the
  target's punctuation, spacing and case. [Critical checks](SCENARIOS.md)
  help identify meaningful errors.
- **Real-time factor** divides summed elapsed time by summed successful
  audio duration. A value of 0.5 means processing took half the audio
  duration. File elapsed includes model startup. Stream elapsed includes
  connection, paced audio and waiting for the stream to finish. Compare
  speed only within the same measurement method.
- **First text** and **finalization** are streaming metrics. The former
  starts at stream creation. The latter measures end of input to stream
  completion and can include an SDK inactivity wait.

Use [compare](COMPARE.md) for saved runs and [blind review](STUDY.md) for
sendability. A completed race exits 0, a valid run with failures exits 1,
invalid input or setup exits 2, and cancellation exits 130.
