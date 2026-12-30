# Race local recognizers

Use the local adapter to compare two model builds or settings on the same
recordings without installing a dictation app, configuring a microphone or
adding a cloud key. Derby launches one process per model per clip on macOS
or Linux. You supply the executable and any model weights it needs.

## Connect a file recognizer

Save a JSON object as `results/models.json`. Replace the example paths and
flags with the actual arguments for your recognizer. The first model in
`--models` is the baseline.

```json
{
  "baseline": ["/opt/voice/bin/transcribe", "--model", "/opt/voice/base.bin", "{audio}"],
  "candidate": ["/opt/voice/bin/transcribe", "--model", "/opt/voice/new.bin", "{audio}"]
}
```

Model names appear in reports. Choose public labels of 1–64 ASCII letters,
digits, periods, underscores or hyphens. Start each name with a letter or
digit. Keep a private record of which builds, weights and settings the labels
represent. Reports omit the executable paths and arguments.

Use a regular JSON file up to 64 KiB with unique names. The first argument
must be an absolute executable path. Include the literal `"{audio}"` as
exactly one separate argument. Derby substitutes a temporary file path and
passes the argument list directly. Shell features like pipes, `~`, variable
expansion and redirection do not apply. Use absolute paths for any other files.

**Inspect the configuration and executable first.** This runs code with your
user permissions. A local command can still read files, retain audio or use
the network. Choose a trusted offline recognizer and keep secrets out of
the arguments. Do not run commands copied from a benchmark report.

## Preview and run

```sh
./derby race-models --provider local --config results/models.json \
  --models baseline,candidate --suite developer-v1 --dry-run

./derby race-models --provider local --config results/models.json \
  --models baseline,candidate --suite developer-v1 --timeout 90 \
  -o results/local-run.json
./derby validate results/local-run.json
./derby report results/local-run.json --html results/local-run.html
```

The preview checks the configuration, executable paths, suite and trial
count without starting either model. Use a fresh output path for each run.
When working with personal, community, generated or other `human-v1`
audio, first confirm permission for every selected recognizer to process it,
then add `--allow-human-audio` to the run. Raw reports contain transcripts.

## Adapter contract

- **Input** is a private copy of the verified mono PCM16 WAV named
  `audio.wav` in a new temporary working directory per trial. The sample rate
  depends on the suite. Perform any required resampling inside your adapter.
  Derby supplies no reference text, clip ID or original path.
- **Environment** starts with the system default search path, the trial
  directory as `HOME` and `TMPDIR`, and `PYTHONUTF8=1`. Standard input is
  closed to user input. Pass explicit model paths so the recognizer can
  find installed weights without downloading anything into the temporary
  home directory.
- **Output** is only the transcript on standard output, in UTF-8 up to
  16 KiB including any final newline. Derby removes a single trailing LF
  or CRLF and preserves other whitespace. Write progress to standard error,
  which Derby discards. Exit zero on success. Blank, invalid, oversized or
  NUL-containing output and nonzero exits count as errors.
- **Timing** starts immediately before launch and includes model loading,
  audio processing, output and process exit. File staging is excluded. Batch
  elapsed time does not measure streaming first text or finalization. A timeout
  stops the trial's process group. Keep worker processes in that group and
  wait for them before your command exits.

If a recognizer emits JSON, add a small wrapper. For example, this Python
script assumes your CLI accepts the WAV path and returns a JSON object
with a string field named `text`.

```python
import json
import subprocess
import sys

raw = subprocess.check_output(["/opt/voice/bin/json-recognizer", sys.argv[1]])
text = json.loads(raw)["text"]
if not isinstance(text, str):
    raise SystemExit(1)
sys.stdout.buffer.write(text.encode("utf-8"))
```

Use the wrapper with an argument list such as
`["/opt/voice/bin/python", "/opt/voice/wrapper.py", "{audio}"]`. Test
it on a bundled WAV before a race. Avoid passing a target or scenario
description to the recognizer.

## Try PocketSphinx offline

The optional [PocketSphinx](https://pocketsphinx.readthedocs.io/en/latest/)
example uses the English model bundled with the package. This small
recognizer is useful for checking the workflow. Its accuracy on synthetic
dictation can be poor. From the checkout, use Python 3.12 for this example.

```sh
python3.12 -m venv .tools/pocketsphinx
.tools/pocketsphinx/bin/python -m pip install --only-binary=:all: 'pocketsphinx==5.0.4' 'soxr==1.0.0'
mkdir -p results
.tools/pocketsphinx/bin/python - <<'PY'
import json, sys
from pathlib import Path
command = [sys.executable, str(Path('tools/pocketsphinx_model.py').resolve()), '{audio}']
with open('results/pocketsphinx.json', 'x') as out:
    json.dump({'sphinx-en': command}, out, indent=2)
PY
```

Once installed, recognition works offline. The example resamples each
clip to 16 kHz and decodes the complete utterance in a fresh process.

```sh
./derby race-models --provider local --config results/pocketsphinx.json \
  --models sphinx-en --suite v1 -o results/sphinx-v1.json
./derby report results/sphinx-v1.json --html results/sphinx-v1.html
```

The config contains absolute paths. Regenerate it if you move the checkout.
Use new names for subsequent report files.
