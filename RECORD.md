# Record a personal benchmark

Build a private suite for one speaker. Use the same recordings and intended
text for every app or build you compare. A personal result describes your
voice and these prompts. It does not establish performance across speakers.

## Guided session on macOS

Use a private terminal on macOS 14+ with Python 3.9+ and the Swift compiler
from the Xcode Command Line Tools. Select your microphone as the default
input and check your playback device first. If you've just run a competition,
restore your normal devices before recording. Derby never changes the route.

```sh
./derby scenarios --category developer
./derby record
```

The default session offers five development prompts. These commands show
alternative selections. Choose a new destination each time.

```sh
./derby record --category long-form --count 2 --output results/long
./derby record --ids correction-01,negation-01,spontaneous-01 --output results/short
./derby record --split holdout --count 10
```

1. Use your own voice, avoid personal details and keep other people out of
   the recording. Type **yes** to confirm consent and permission. Derby
   compiles a local Swift helper. No microphone opens at this step.
2. Read the prompt. Type **record** to start a take. macOS may ask for
   microphone permission. Wait for **Recording now** before speaking.
   Press Return to stop. Each take stops automatically at 120 seconds.
3. Choose **replay** to hear the take on the default output or **retake**
   to discard it and return to the prompt. **Skip** omits the scenario.
   Check that the reference is what you wanted inserted after corrections,
   including punctuation and paragraph breaks.
4. Choose **edit** to replace the reference. Type one or more lines and
   finish with a period alone on a new line. Blank lines are preserved.
   Prompts without suggested text require this step. Type **keep** to
   accept the current audio and reference.
5. Complete the prompts or type **finish** before the next take. Type
   **save** to keep the accepted takes. **Cancel** at a choice or Ctrl-C
   discards the whole pending session. Normal cancellation clears its
   temporary files. Keep terminal scrollback private.

See [scenarios and detail checks](SCENARIOS.md) for which prompts support
automatic checks. A changed reference can require manual review. Choose the
reference before comparing the apps. Use development results to refine a
configuration and reserve the holdout prompts for a separate evaluation.

## Start from existing WAVs

The file workflow never compiles a helper, opens a microphone, plays audio
or starts an app. Place one JSON array beside your recordings. For example,
save this as `takes.json` outside the checkout.

```json
[
  {"scenario_id":"correction-01","audio":"meeting.wav","target":"Move the design review to Friday at 3."},
  {"scenario_id":"spontaneous-01","audio":"message.wav","target":"Your intended final text."}
]
```

Replace the sample text with the intended final text for your recordings.
Use one speaker, one split and each scenario ID at most once. Use plain
filenames for adjacent mono PCM16 WAVs at 8–48 kHz, each at most 120 seconds.
Do not use symlinks. Silent all-zero audio is rejected. Only supply
`--accept-rights` after checking permission for this use.

```sh
./derby record --from-json /path/to/takes.json --accept-rights --output results/my-takes
./derby race --simulate --suite personal --human-dir results/my-takes
./derby report --human-dir results/my-takes
```

## Compare privately

Development recordings default to `results/personal` and holdout recordings
to `results/personal-holdout`. Existing directories are never replaced.
Use a fresh directory under `results/` or outside the checkout for custom
output. Pass that directory with `--human-dir` when running, validating,
reviewing, comparing or reporting on those recordings.

```sh
./derby race --simulate --suite personal
./derby report
./derby race --simulate --suite personal-holdout
```

These simulations use scripted text. For a [live race](NATIVE.md), restore
the isolated loopback setup and verify that each app and its providers may
receive the recordings. Live human audio requires the separate
`--allow-human-audio` flag. The [human suite privacy rules](HUMAN.md)
apply. Each manifest pins the audio, reference, scenario library and split.
Keep the suite, source recordings and raw reports private. If you decide
to contribute selected scripted takes, [audit them and prepare a separate
public copy](PUBLISH.md).
