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

## Supervised live run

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

Playback has a 15 second watchdog. Blank or unstable text after 10 seconds
from stop is a timeout. Focus loss during a trial, observed route changes,
playback errors and cancellation abort the run. Derby attempts to stop the
active shortcut once, emits partial results and exits 1. Invalid setup exits
2. Exit 0 means all observations completed. Verify the source and content
before drawing conclusions. Six synthetic clips are a smoke test.
