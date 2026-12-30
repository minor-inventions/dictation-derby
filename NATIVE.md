# Native Mac runner (experimental)

Use macOS 14 or newer and Swift 5.9+ from the repository root. No third-party
Swift dependencies or installed dictation apps are needed for simulation.

```sh
swift test
swift build -c release
mkdir -p results
.build/release/derby-mac --simulate native.example.json > results/sim.json
python3 diagnostics.py results/sim.json > results/sim-scores.json
```

The runner verifies the v1 manifest and all six WAV hashes and opens the
audio for decoding. Simulation runs the observation logic without playback,
global shortcuts or an editor window. Both example adapters should show six
successful observations, first text at 125 ms and final text at 250 ms.
These values are scripted. Never rank products using `native-simulation`.

## Guided setup

Use an isolated desktop. Silence other audio and notifications. Use bundled synthetic clips for setup. Human
recordings require [separate permission](HUMAN.md). A dictation app may send it to a provider or replace your
clipboard. The editor records whatever text arrives during scored trials.
Keep the raw files private.

1. Run `./derby setup`. Choose IDs from the table or enter a new ID for a
   custom app. A comma-separated list sets the initial order. The wizard
   reads versions from known bundles under `/Applications` and
   `~/Applications`. It shows the OS version for Apple Dictation. Confirm
   each version, processing mode, gesture and shortcut. Use `unknown` for
   processing if you cannot verify where an app runs.
2. Set each shortcut in its app. These are **suggested bindings**. Derby
   cannot read or modify app preferences, detect OS conflicts or confirm
   which app will respond. Avoid bindings already used by other apps or
   accessibility features. Use another binding if needed.
3. Select the same virtual loopback device for the Mac's default input
   and output and for each dictation app's microphone. Start the apps
   and verify they are idle. Leave physical microphones out of the path.
4. Run `./derby doctor`. It builds the runner, verifies and decodes the
   audio, checks the default virtual route and macOS shortcut-posting
   access, and validates the saved bindings. It never posts a shortcut,
   plays audio or changes permissions. Exit 1 means setup is incomplete.
   Exit 2 indicates an invalid configuration or build error.
5. Run `./derby run`. Click **Play calibration** for each app. Wait for
   “Invite Nina Patel to lunch.” Check the intended app started and stopped,
   and that the inserted text came from the clip. Choose **Confirm and
   continue** or **End run**. Each scored trial still requires a click.
   Keep the editor focused. Restore your audio settings after the run.

| App ID | Suggested gesture | Suggested shortcut |
| --- | --- | --- |
| `morse` or `morse-dev` | hold | `option+space` |
| [`wispr-flow`](https://docs.wisprflow.ai/articles/2612050838-Supported-%26-Unsupported-Keyboard-Hotkey-Shortcuts) | hold | `control+option+space` |
| [`superwhisper`](https://superwhisper.com/docs/modes/modes) | toggle | `option+shift+space` |
| [`apple-dictation`](https://support.apple.com/guide/mac-help/mh40584/mac) | toggle | `control+option+shift+space` |

The setup wizard accepts combinations of `option` or `control` with
`space`, optionally adding `shift` or `command`. For hold gestures it also
accepts `left-option` or `right-option`. Pick distinct shortcuts if using
both Morse builds. Only use a toggle if a second tap actually stops the app.

### Files and repeat runs

- Save an alternate config with `./derby setup --config results/other.json`.
  Pass that same option to `doctor`, `calibrate` or `run`. The default is
  `results/apps.json`. Setup replaces the selected list only after approval.
  Rerun setup after a detected app changes version or moves.
- `./derby calibrate --apps morse,wispr-flow` checks just those two saved
  IDs without writing a report. A guided run always starts fresh. The
  warmup uses one pinned detail-v1 clip outside the six v1 cases. Its text
  and timing never enter the report. The raw `warmup` field records its ID.
  Compare guided runs with other runs using the same warmup conditions.
- `./derby run --simulate` defaults to the example configuration. Supply a
  config or saved IDs to simulate your own apps. No live settings are needed.
- `demo`, `run` and `race` save private, timestamped files under `results/`.
  Give `-o PATH` to choose a new file. Existing files are never overwritten.
  `./derby report` finds the most recently modified `results/derby-*.json`.
  For a custom path use `./derby report PATH`. Add `--json` for diagnostics
  without transcript text or commands. App labels and platform remain visible.
- If calibration fails, check the app's input, recording state, shortcut,
  paste access and other apps using those keys. Use **End run** to stop.
  Confirm recording stopped before retrying. No calibration failure enters
  the scores. An interruption during scoring saves a partial report and
  returns 1. Discard the comparison and rerun once the cause is resolved.

## Supervised race

Use `race` for consecutive trials in one focused editor. Keep using
`run` for manual control of each trial. Test the schedule without
posting any keys, playing audio or opening an editor first.

```sh
./derby race --simulate --suite developer-v1 --repeats 2
```

For a live race, follow [guided setup](#guided-setup) above. Use your
saved IDs in the desired order. For example, after verifying both bindings
and completing the routing checks, start the six synthetic clips or
request a longer developer comparison.

```sh
./derby race morse-dev wispr-flow
./derby race morse-dev wispr-flow --suite developer-v1 --repeats 2
```

1. Click **Play calibration** and verify the correct app started, inserted
   the warmup and stopped. Confirm each app separately. End the race if
   any recording state is uncertain.
2. Click **Start race**. Keep the window focused and watch every trial.
   The heading identifies the app, round, clip and number of trials left.
   After the usual 500 ms stability check, Derby monitors the editor for
   an additional 1.5 seconds before accepting a result. Both checks are
   excluded from measured latency.
3. Hold shortcuts advance automatically. Choose **Pause after clip** to
   wait at the next boundary, then **Resume race** when the app is idle.
   Toggle shortcuts always pause. Click **Stopped — continue** only after
   verifying that recording actually stopped. A second tap may start a
   recording if the first failed. Text stays under observation during
   pauses and on the final trial.
4. Press **Esc** in Derby or click **End race** to abort. Check each app
   stopped recording and restore audio settings. Focus loss during a trial
   or pause, an observed route or permission change, a failed trial, text
   before playback or a late edit during the extra check ends the race.
   A pending trial is discarded as an error. After calibration, keep a
   partial report for diagnosis only. Start a fresh race after fixing the
   problem.

Derby cannot verify the receiving app, detect a private microphone change
or guarantee delivery of a stop shortcut. A paste after the next playback
starts can still be attributed to the wrong app. Supervision is essential
even for hold shortcuts. Use the [human audio safeguards](HUMAN.md) for
any imported recordings.

Race reports include `race: true`, `runner: "derby-mac-4"` and a round
number on every trial, including single-round v1. Simulation substitutes
scripted text and confirmation for operator interaction. Keep simulations,
manual runs and races separate when interpreting results.

## Repeated comparisons

`./derby run --suite developer-v1 --repeats 2` schedules each clip twice
for each configured app. A guided run calibrates each app once before
round one. Check the round, clip number and remaining count in the window.
Each trial still requires a click. The runner checks all WAV hashes before
the first shortcut and rechecks imported bytes at playback. An interruption
ends the entire session. Save any partial results for diagnosis only.

Use the [human import guide](HUMAN.md) before a human run. The default
six-clip run keeps its previous format. [Study reports](STUDY.md) cover
the new suites and multi-round runs.

## Direct supervised live run

The original `--live` interface below skips calibration. Use the guided
commands above for the checked warmup path.


Use a dedicated desktop. Global shortcuts can trigger other apps and the
dictation software may send audio to a provider or change your clipboard.
Close unrelated apps, silence other audio and keep raw reports private.
Derby records whatever lands in its editor. It does not identify the source.

1. Copy `native.example.json` to `results/apps.json`. Keep one or more
   entries. Supply the real name, version and processing mode for each.
   Configure each target app with its own global Space shortcut (keyCode 49)
   using option or control, optionally with shift or command. Use `hold`
   for push-to-talk or `toggle` for two taps. For a lone Option key set
   `keyCode` to 58 (left) or 61 (right), `modifiers` to `[]` and `gesture`
   to `hold`. Check for system conflicts.
2. Set the Mac's default input and output to the same virtual loopback device.
   Select that input in each app too. Verify each app starts idle, accepts
   posted shortcuts and inserts into a plain editor. Derby can check the
   default route but cannot inspect an app's private input or recording state.
   It checks event posting access at startup. It does not change permissions
   or audio settings.
3. Start the command below. Check the app and clip shown before clicking
   **Run this clip**. Watch the intended app start and stop. Keep the editor
   focused, don't type and wait for any delayed changes before advancing.
   Discard the run if the wrong app responds or a revision arrives late.
   Use **End run** to cancel. Always verify recording stopped, especially
   after interruption. Force quitting can prevent delivery of the stop event.
4. Restore your audio settings. Inspect the JSON locally. Run diagnostics on
   partial reports too. Only use the optional Python/Tk editing pass on a
   complete live run.

```sh
.build/release/derby-mac --live results/apps.json > results/live.json
python3 diagnostics.py results/live.json > results/live-scores.json
python3 review.py results/live.json > results/reviewed.json
```

## Interpreting native-key-event

App order rotates per clip. Each trial uses a cleared AppKit text view and
a 500 ms lead-in after the start shortcut. The monotonic clock starts just
before posting the stop shortcut after playback finishes. It measures the
request, not physical key release or confirmation by the app. `first_ms`
is the first nonblank text and `wait_ms` the last observed change. Text
already present at stop counts as zero remaining wait. A 500 ms quiet
window confirms stability and is excluded from the reported wait. Changes
after that window can be missed. Never pool these timings with Python
hooks, offline replay or simulation.

Playback has a watchdog of 15 seconds or the clip duration plus five seconds,
whichever is longer. Blank or unstable text after 10 seconds
from stop is a timeout. Focus loss during a trial, observed route changes,
playback errors and cancellation abort the run. Derby attempts to stop the
active shortcut once, emits partial results and exits 1. Invalid setup exits
2. Exit 0 means all observations completed. Verify the source and content
before drawing conclusions. Six synthetic clips are a smoke test.
