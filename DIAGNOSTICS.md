# Diagnostics v2

Use this optional report to explain a Derby v1 run. The scorer verifies the
local manifest and WAVs, reads only the supplied report and recomputes scores
from output text. It never invokes an adapter. The v1 clips, timing rules and targets
remain frozen. See [report validation](REPORTS.md) for input requirements.

```sh
python3 diagnostics.py results/demo.json > results/demo-diagnostics.json
python3 -c 'import json; print([a["summary"] for a in json.load(open("results/demo-diagnostics.json"))["reports"]])'
```

### Reading a result

* **Exact** counts unchanged trials. The denominator includes errors and
  timeouts. Character edits sum minimum code point changes on successes.
* **Word errors** compare successful outputs to the intended final text.
  Saying “new paragraph” should produce a paragraph. That phrase counts as
  two extra words if transcribed literally. A missing paragraph break alone
  costs zero words and still fails exact match.
* **WER** divides total substitutions, deletions and insertions by total
  normalized reference words across successful clips. It can exceed 1.
  Alignment minimizes unit edit cost and resolves ties in the order diagonal,
  deletion, insertion. This measures final text quality, not verbatim speech
  recognition. It does not assess meaning.
* **Details** check the name, quantity and corrected weekday. The scorer
  compares the entire normalized span inside the fixed prompt boundaries.
  “Meet me on Monday, sorry, Tuesday” fails even though Tuesday is present.
  A changed surrounding phrase returns `review`. Quantity symbols such as
  a percent sign can also trigger review. These are narrow lexical checks.
  A reviewer should verify meaning before making claims about accuracy.
* **Failures** retain their status and never earn credit. Unattempted clips
  appear separately when a run stops early. Undefined rates are null. Inspect
  completion before comparing scores. A partial run may have zero word errors
  on its few successes. Exit 0 means every clip succeeded for every adapter,
  1 means the report is incomplete, and 2 indicates invalid input.

### Reproducing scores from before 0.2

Use the same scorer for both runs in a comparison. Each diagnostic, detail
and comparison output identifies its scoring rules in `diagnostics`.

```sh
python3 diagnostics.py --scorer diagnostics-v1 results/demo.json
python3 details.py --scorer diagnostics-v1 results/detail-input.json
python3 compare.py --scorer diagnostics-v1 results/baseline.json results/candidate.json
```

This option keeps the old normalization for valid reports. Input checks
and source hashes reflect the current checkout. For the original tooling
and report layout, use commit `1dcc266fefade36506e5d4a95b9320c576fcc803`.

### Normalization

Apply Unicode NFKC and case folding. Split at punctuation, whitespace and
underscores. Keep adjacent ASCII signs on digit strings. Expand unsigned
ASCII integers from 0 through 99 without leading zeros to English words.
“42”, “forty two” and “forty-two” match.

In v2 a leading decimal point or comma stays attached to digits. Digit
groups separated by punctuation or whitespace form one literal token.
For example, v1 expanded both parts of “40.2” into “forty two”, which
incorrectly earned credit for 42. In v2 neither “40.2” nor “40 2” matches
42. A trailing sentence period in “42.” is still ignored. These conservative
rules treat ambiguous groups literally without inferring a locale.

These rules cover this small English corpus. They omit fuzzy spelling,
filler removal and date parsing. Changes require a new diagnostics version.

### Reproducibility and privacy

Keep the input file byte-for-byte. The report records SHA-256 values for
the input, scorer, validator, local bench.py and corpus manifest, plus the Unicode
version, input platform, mode and supplied app name, version and processing
type. Local source hashes identify scoring code. They cannot authenticate
the original recording. Keep the runner revision, adapter settings,
hardware, audio route, warmup and run order with the source evidence.
The scorer omits raw text, commands and arbitrary app fields. Check app
labels and platform for sensitive information before sharing.

Only compare like modes. `fixture-launch` and `live-stop-request` retain
per-trial wait times from v1. The report does not combine them. Human review
times remain in the original reviewed file.

### Offline text import

For a speech pipeline with no external editor, supply `offline-text`. This
mode ignores all timing and is ineligible for a live leaderboard. Use the
v1 manifest digest from `bench.MANIFEST`. Supply at least one distinct app,
with trials in manifest order. A trial needs `id`, a status of `ok`, `error`
or `timeout`, and nonblank `text` for a success. A missing suffix is
unattempted. Unknown, duplicate or out-of-order clip IDs are invalid.

The following converts a local JSON object mapping each clip ID to final
text into an offline input. Use only synthetic Derby trials. Replace the
app labels and use the platform where the outputs were collected.

```python
import json
from pathlib import Path
import bench

outputs = json.loads(Path('results/outputs.json').read_text())
trials = [dict(id=c['id'], status='ok', text=outputs[c['id']]) for c in bench.corpus()]
app = dict(name='Example', version='build-id', processing='local')
data = dict(protocol='v1', manifest=bench.MANIFEST, platform='OS and architecture',
            mode='offline-text', reports=[dict(app=app, trials=trials)])
Path('results/offline.json').write_text(json.dumps(data))
```

Run `python3 diagnostics.py results/offline.json`. Preserve the same inputs
when comparing scoring revisions.
