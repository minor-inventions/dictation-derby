# Dictation Derby

**The finish line is text you can send.**

Dictation Derby compares speech recognition models and cleanup prompts on
identical recordings, plus Mac dictation apps in the same editor. Measure
how long you wait, how often the text needs no changes and how much time
you spend fixing it.

## Quick start · Derby 0.10

From the checkout, run `./derby --help` for the full command list. Python
3.9+ is enough for the portable demo, validation and scoring.

```sh
./derby demo
./derby report --html results/demo.html
```

Open the new HTML file locally. The demo uses scripted answers to check
Derby. HTML and raw reports never replace existing files. Pick fresh names
each time.

## Check a release for regressions

Save a known-good run and compare a candidate against the same recordings.
Use complete observed reports from a desktop, model or pipeline race.
The scripted demo is ineligible as a release baseline.

```sh
./derby baseline save stable results/before.json
./derby check results/after.json --against stable --html results/check.html
./derby history stable --html results/history.html
```

[Release checks](CHECKS.md) flag lost critical details even when average
accuracy improves. Choose limits in [derby.yaml](derby.yaml), inspect
the affected clips and retry flagged recognition or cleanup trials.
The [GitHub Action](CHECKS.md#github-actions) blocks a release on failed
or inconclusive checks and needs no provider credentials.

## Measure what cleanup changes

[Replay a saved recognition race](PIPELINES.md) to compare editing prompts
without transcribing the audio again. See which edits fix a draft, which
lose a critical detail and how much latency each adds. Try the built-in
rules on a [local run](LOCAL_MODELS.md#preview-and-run), or connect
[local and LiveKit models](CLEANUP_ADAPTERS.md).

```sh
./derby race-cleanup --input results/local-run.json --provider builtin \
  --prompts conservative,balanced,aggressive -o results/replay.json
./derby report results/replay.json --html results/replay.html
```

Starting with audio? Use [a full pipeline race](PIPELINES.md#start-with-audio)
to save both the raw recognition results and the cleanup comparison.

## Race recognition models

Preview a [model race](MODELS.md) without credentials, API calls or
desktop access. The first model is the baseline.

```sh
./derby race-models --provider livekit --suite developer-v1 \
  --models deepgram/nova-3,assemblyai/assemblyai-stt-3-7-realtime-agent \
  --dry-run
```

Use [LiveKit](LIVEKIT.md#race-speech-recognition-models) for streaming
or [run a local recognizer](LOCAL_MODELS.md) on each file. The leaderboard
shows script and target accuracy, critical errors, timing, reliability and
estimated cost at rates you supply. Recognition runs need no microphone,
audio playback or installed dictation apps.

## Build a personal benchmark

Which app handles your voice, corrections and vocabulary best? Start with
five [guided takes](RECORD.md) on a Mac. Use your normal microphone in a
private space, before configuring a loopback for races. You choose when
to start each take and can replay, edit the intended text or discard it.
Choose **save** at the end. Use invented examples.

```sh
./derby scenarios --ids correction-01,negation-01,spontaneous-01
./derby record
./derby race --simulate --suite personal
./derby report --html results/personal-check.html
```

Simulation checks the workflow with scripted drafts. For a real comparison,
follow [guided setup](NATIVE.md#guided-setup) and verify permission for
each receiving app and its providers. They may transmit your voice.
For example, after setting up these app IDs, run the following.

```sh
./derby race morse-dev wispr-flow --suite personal --allow-human-audio
./derby report --html results/personal-race.html
```

The [100 scenarios](SCENARIOS.md) span ten categories including developer
requests, self-corrections, negation, spontaneous messages and long-form
dictation. Use the 80 development prompts to refine settings. Keep the
20 held-out prompts for a later check with `./derby record --split holdout`
and `--suite personal-holdout`. Recordings stay local until you choose
to use them in a live app. Keep raw reports and audio private.

To test resilience, [add reproducible noise](CONDITIONS.md) to a separate
copy. To try a broader range of speakers without recording yourself,
[import the 40-speaker read-speech sample](HUMAN.md#expanded-read-speech).
The standard bundled suites still work without recordings or downloads.

## Add voices to a benchmark

Use `./derby suites` to list validated datasets. To try more voices
without recording a person, [generate a private suite](GENERATE.md).
This preview uses no credentials or API credits.

```sh
./derby generate --provider livekit --scenarios developer --voices 2 \
  --output cartesia-dev-v1 --dry-run
```

[LiveKit Inference](LIVEKIT.md) lets one project use several speech models.
Derby also supports [ElevenLabs, OpenAI and offline meSpeak](PROVIDERS.md).
Generate once, check the WAVs and replay the same files for every app.
Reports separate generated voices from human speakers.

To share your own recordings, run `./derby audit personal` and read the
[contribution guide](PUBLISH.md). Public release requires explicit review,
credit, license and consent. Derby prepares local files only. Combine
reviewed versions with `./derby compose` for a multi-speaker race.

## Race dictation apps

On macOS 14+ with Swift 5.9+, rehearse two rounds of developer dictation.
This simulation uses two example apps without audio playback, desktop
interaction or shortcut access.

```sh
./derby race --simulate --suite developer-v1 --repeats 2 -o results/rehearsal.json
./derby report results/rehearsal.json --html results/rehearsal.html
```

For a [live race](NATIVE.md), choose installed apps, verify each shortcut
and route just the test audio through a virtual loopback. Use an isolated
desktop and supervise the whole race. Apps may send audio to a provider or
change the clipboard. Never use real personal material for setup.

```sh
./derby setup --apps morse-dev,wispr-flow
./derby doctor
# Resolve the checks before starting. Replace the IDs with your saved choices.
./derby race morse-dev wispr-flow --repeats 2 -o results/pair.json
./derby report results/pair.json --html results/pair.html
```

Confirm calibration in each app, then click **Start race**. Hold shortcuts
advance automatically after a quiet period. For toggle shortcuts, confirm
the app stopped after every trial. Press **Escape** to end the race. Check
that recording stopped and restore audio routing when finished. For one
click per trial, use `./derby run`. For calibration alone, use
`./derby calibrate`.

The first app is the baseline. Read the [HTML report](HTML.md) or run
`./derby report results/pair.json --json` for exact wins and losses,
critical details, failed trials and individual clip results. Compare two
builds with [`./derby compare`](COMPARE.md). For example, run these
commands around an update, confirming settings again if the app changed.

```sh
./derby race morse-dev --suite developer-v1 -o results/before.json
# Update the app and rerun setup if necessary. Keep the test conditions fixed.
./derby race morse-dev --suite developer-v1 -o results/after.json
./derby compare results/before.json results/after.json --html results/changes.html
```

Race files capture the runner build and hardware. Add [settings labels](REPORTS.md#race-provenance)
to track model, vocabulary, cleanup and network conditions privately.
Keep the raw files local. Simulations and demos provide no product measurements.

## Choose a speech suite

| Suite | What it tests | Input |
| --- | --- | --- |
| `v1` (default) | Six short smoke tests, including names, numbers and corrections | Bundled synthetic clips |
| [`developer-v1`](DEVELOPER.md) | 16 prompts covering paths, identifiers, flags, negation and other developer details | Bundled synthetic clips |
| [`personal`, `personal-holdout`](RECORD.md) | Your voice and intended final text on distinct sets of prompts | Private recordings or existing WAVs |
| [`human-v1`](HUMAN.md) | Consented recordings, 12 or 40 LibriSpeech speakers, or optional Voice Arena data | Locally imported recordings |
| [Generated](GENERATE.md) | The same scripts in multiple synthetic voices | Named private suites |
| [Community](PUBLISH.md) | Contributed speech and multi-speaker comparisons | Versioned recordings |
| [`detail-v1`](DETAILS.md) | Paired name and quantity contrasts | Offline only, via `details.py` |

Try two developer rounds on a Mac. This headless smoke test needs no apps,
microphone or permissions. Each example app produces 32 scripted trials.

```sh
./derby run --suite developer-v1 --simulate --repeats 2
./derby report
```

After [guided setup](NATIVE.md#guided-setup), omit `--simulate` to compare
the installed apps. A repeat changes which app goes first for each clip.
The [study guide](STUDY.md) explains how to read the paired estimates,
inspect inconsistent outputs and run a blind “would you send it?” review.

Private recordings stay outside Git. Import and live playback have separate
permission checks. See the [human speech guide](HUMAN.md) for licensing,
local import and playback. Never use a simulation to rank products.

## Try the demo

Run two scripted adapters
on the same six synthetic English clips in about ten seconds. Python 3.9+
and a POSIX shell are enough. Run from the checkout root.

```sh
python3 -m unittest -v
mkdir -p results
python3 bench.py > results/demo.json
python3 -c 'import json; print([a["summary"] for a in json.load(open("results/demo.json"))["reports"]])'
```

Expect 6/6 unchanged and zero edits for Exact, 1/6 unchanged and 24 edits
for Degraded. Both fixtures look up canned answers by WAV digest. These
numbers test the harness. They say nothing about a dictation product.

## Check a report

Derby validates raw reports before scoring or opening the review editor.
Run either check locally without Tk, audio playback or shortcut access.

```sh
python3 validate.py results/demo.json
python3 validate.py --review results/demo.json
```

The first command checks any supported raw corpus. The second checks eligibility
for timed editing. See [report formats and exit codes](REPORTS.md) for adapter
requirements. Keep reports private because they can contain text and commands.

## Diagnose a result

Run `python3 diagnostics.py results/demo.json > results/diagnostics.json`.
This separate [diagnostics-v2 report](DIAGNOSTICS.md) rescores the same text
without running an adapter or changing the frozen protocol. It shows normalized
word errors, critical detail checks and missing or failed trials. The demo
has 0/28 and 5/28 word errors respectively. All three critical details fail
in the degraded fixture. Use `--scorer diagnostics-v1` only to reproduce
older scores. Keep exact matches alongside word scores because
punctuation and line breaks matter.

## Frozen v1 protocol

The runner verifies the SHA-256 of v1.json and every WAV before starting.
The manifest lists the spoken prompt and one desired final text per case.
The clips use meSpeak 2.0.2, en-us, speed 155, mono 22,050 Hz PCM.
generate.cjs records provenance (install with
`npm install --prefix .tools --ignore-scripts mespeak@2.0.2` in a scratch
copy). Use the committed bytes for comparisons. Change the protocol version
for any scoring, timing or corpus change. Record the checkout SHA with results.

* Run in manifest order, rotating the first adapter each clip. Each trial
  gets a blank document. The observer samples approximately every 10 ms
  on a monotonic clock. It requires 500 ms of unchanged nonblank text
  within 10 seconds. Wait ends at the last observed change, excluding
  confirmation time. Revisions after confirmation can be missed.
* Compare decoded Unicode code points exactly, including case, punctuation,
  spaces and line breaks. Each insertion, deletion or substitution costs
  one. Report minimum edits per case and total on successes. Unchanged
  means zero edits divided by all attempts. Other valid phrasings can lose.
* Report nearest-rank p50 and p95 on successes. Empty or unstable text and
  hung commands time out. Command failures and lost focus count as errors.
  Exit status 1 signals failed trials. Inspect attempts and failures before
  comparing. Mean milliseconds divided by 600 gives minutes per 100 takes.
  Only use projections for complete successful runs.
* For a timed human pass, run
  `python3 review.py results/demo.json > results/reviewed.json` with Tk.
  A reviewer sees randomized anonymous outputs and targets. Correct each
  exactly and click Accept, even for unchanged text. Time includes reading,
  errors and clicking. The saved seed records order. The combined estimate
  adds measured wait and review time. Use the same reviewer and conditions.
  Character distance alone cannot predict time. Repeated targets may teach
  the reviewer. Six clips and one synthetic voice are a smoke test.

## Add a file adapter

Copy demo.json. Each command is an argument array. The runner appends
an absolute WAV path and a fresh destination path. Replace the destination
atomically with the entire UTF-8 document on each change and exit zero
after the final write. The external observer waits for successful exit
and stability. It ignores stdout and adapter clocks. Fixture timing includes
process launch and any audio processing. Keep these results separate from live
runs. Run `python3 bench.py my.json` with two or more unique names.

## Native Mac runner (experimental)

[Build and try derby-mac](NATIVE.md) on macOS 14+. Run a headless simulation
or supervise hold and toggle shortcuts in one AppKit editor. Native reports
separate time to first text from time to the last observed revision.
Keep these results separate from the Python hook timings below.

## Compare installed Mac apps with Python hooks (experimental)

Use a supervised, isolated Mac with Python/Tk and a virtual audio loopback.
Route default output exclusively into the loopback and select only that
input in both apps. Disable notifications and other audio, check routing
with a synthetic clip, and keep personal content and physical mics out.
Apps may send audio to their providers. The runner never configures devices
or permissions. Review all commands first. Configs run as your user, and
reports include command arrays and observed text. Keep secrets out.

Create live.json with your own executable shortcut hooks, for example

```json
[
  {"name":"A","version":"record build","monthly_usd":null,"processing":"local",
   "start":["./a","down"],"stop":["./a","up"]},
  {"name":"B","version":"record build","monthly_usd":null,"processing":"cloud",
   "start":["./b","down"],"stop":["./b","up"]}
]
```

Run `python3 bench.py --live live.json > results/live.json`.
Hooks should dispatch a global shortcut without moving focus and return
immediately. For push-to-talk, hold on down and release on up. Make stop
safe even after a failed start. Hooks have five seconds each. The runner
waits 500 ms after start, plays the WAV with afplay (15 s limit), then
requests stop. Only the shared Tk text field supplies the answer. Timing
starts immediately before launching the stop hook, including dispatch cost.
It approximates release-to-stable text. Use equivalent hooks across apps.
Streaming text already present can score near zero.

On a live failure the comparison stops to avoid attributing a late paste
to the next app. Check recording stopped, discard partial comparisons,
and rerun from scratch. Keep the editor focused throughout. Restore audio
routing afterward. Record app versions, prices, processing mode, settings,
hardware, network and warmup conditions alongside each run. Repeat with
reversed order before drawing conclusions. No live product results ship here.

## Names and quantities

Try the separate [detail-v1 challenge](DETAILS.md) to see whether a pipeline
distinguishes similar names and quantities. It contains 24 frozen synthetic
clips and scores both members of each contrast pair. Run
`python3 details.py results/detail-input.json` on an offline report from
your adapter. Keep those results separate from the original six-clip v1.

## Repository license and provenance

The [MIT license](LICENSE) covers Derby's original code, documentation and
bundled synthetic benchmarks. Community recordings have the individual
terms and credits in each contribution's `contribution.json`. The generators record how the
synthetic WAV files were made with [meSpeak.js](https://www.masswerk.at/mespeak/)
2.0.2 using the en-us and en-rp voices. The synthesizer is a separate GPL
tool used during preparation. Derby ships the recordings and manifests.
Running the tests and scoring the clips requires no synthesizer installation.
Third-party tools, imported datasets and dictation apps retain their own
licenses. See [human speech attribution and terms](HUMAN.md).
