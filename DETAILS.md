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

Derby 0.2 uses [Diagnostics v2 normalization](DIAGNOSTICS.md#normalization).
The `detail-v1` corpus and raw input format are unchanged. `20.4` no longer
earns credit for `24`. For historical scores, pass `--scorer diagnostics-v1`
to both `details.py` and `compare.py`. Each comparison uses one scorer for
both inputs, including the checks for collapsed pairs and changed mistakes.

The scorer checks the surrounding words against the frozen left and right
phrases and marks changed boundaries for review. Within those boundaries the entire name
or count must match. Quantity symbols such as a sign or percent trigger
review. Spelled and numeric counts can match even if capitalization,
punctuation or digit formatting still costs character edits. This narrow
lexical check cannot establish that the output preserves meaning.

The report also includes exact matches, character edits, normalized word
errors, failures and input and scorer hashes. Keep the original six-clip
scores and live app timings separate. Freeze changed prompts, recordings
or rules under a new version.

## Compare two runs

Keep the raw single-adapter inputs to the scorer. Run from the Derby checkout.

```sh
python3 compare.py results/baseline.json results/candidate.json > results/diff.json
```

The command rescores both inputs against the same frozen files. Check the
builds, settings and audio route yourself. Keep vocabulary-assisted runs
separate when reporting unassisted performance.

* `lost` lists clip IDs that stopped matching. `recovered` lists new matches.
  Inspect `transitions` to separate lexical mismatches from changed context
  (`review`), errors, timeouts and unattempted clips.
* `changed_mismatches` flags a wrong answer that became a different wrong
  answer after normalization. Check these locally for plausible substitutions
  such as an unrelated dictionary name. They do not count as recoveries.
* `collapsed` lists pairs of clip IDs where both normalized outputs were
  identical within one voice despite different targets. One answer may
  still be correct. Both clips must be scorable as a match or mismatch.
  A changed surrounding phrase or ambiguous symbol needs manual review.
* Output contains counts, IDs, statuses and hashes. It omits transcripts,
  app labels, platform names and commands. Save the input files locally
  to identify each run by its hash.

Exit 0 means both runs completed, even with regressions. Exit 1 indicates
an incomplete run and 2 invalid input. The comparison adds no new score.
