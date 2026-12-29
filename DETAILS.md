# Names and quantities · detail-v1

Can a system tell “fifteen” from “fifty” when the sentence around the
number stays the same? Always guessing the more common answer can score
half the clips while failing every pair.

This separate development set has 12 English sentences rendered in two
meSpeak 2.0.2 voices (en-us and en-rp, speed 155). Each voice gets three
name pairs and three quantity pairs. All 24 WAVs are mono PCM16 at
22,050 Hz. Use the committed files. The generator records provenance.
The voices share a synthesizer. These are public synthetic stress cases,
not a human holdout or evidence of general accuracy.

## Run your pipeline

1. Verify the corpus with `python3 -c 'import details; print(details.MANIFEST, len(details.corpus()))'`.
2. Send each `clips/detail-v1/<id>.wav` in manifest order to your local
   speech pipeline, resetting cross-clip state. Give it audio alone. Save
   the final text from each clip. Report the build, settings and any audio
   conversion. Do not supply the answers or tune the dictionary on this
   set for the primary run. Report any vocabulary-assisted run separately.
3. Use the [offline text input format](DIAGNOSTICS.md#offline-text-import)
   with `protocol` set to `detail-v1`, `manifest` set to `details.MANIFEST`
   and rows from `details.corpus()`. For example, convert a local JSON
   object mapping each clip ID to its final synthetic output.

```sh
python3 - <<'PY'
import json, platform, details
from pathlib import Path
outputs = json.loads(Path('results/outputs.json').read_text())
trials = [dict(id=r['id'], text=outputs[r['id']], status='ok') for r in details.corpus()]
app = dict(name='Example', version='build-id', processing='local')
data = dict(protocol='detail-v1', manifest=details.MANIFEST, platform=platform.platform(),
            mode='offline-text', reports=[dict(app=app, trials=trials)])
Path('results/detail-input.json').write_text(json.dumps(data))
PY
python3 details.py results/detail-input.json > results/detail-scores.json
```

Use `status` of `timeout` or `error` without text for failures. Missing
trailing clips count as unattempted. The scorer checks the manifest and
WAV hashes and rejects out-of-order IDs. Exit 0 indicates a complete run,
1 an incomplete run and 2 invalid data. No latency is scored. The scorer
omits text and adapter commands. Review labels before sharing.

## Read the scores

The headline number is `pairs_matched` out of 12. A pair earns one point
only if both contrast members match in that voice. Inspect `by_kind`
and `by_voice` for counts of individual clips. Missing keys mean zero.
Retain the original denominator when a trial fails or needs review.

The scorer applies Diagnostics v1 word normalization. It checks the
surrounding words against the frozen left and right phrases and marks
changed boundaries for review. Within those boundaries the entire name
or count must match. Quantity symbols such as a sign or percent trigger
review. Spelled and numeric counts can match even if capitalization,
punctuation or digit formatting still costs character edits. This narrow
lexical check cannot establish that the output preserves meaning.

The report also includes exact matches, character edits, normalized word
errors, failures and input and scorer hashes. Keep the original six-clip
scores and live app timings separate. Freeze changed prompts, recordings
or rules under a new version.
