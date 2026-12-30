# Comparing dictation runs · study-v1

Test the same prompts on the same Mac with the same app versions and
settings. Record hardware, network conditions, models, vocabulary assistance
and the checkout revision. Keep raw reports and any human recordings private.

## Run two rounds

On a supervised Mac, [configure your apps](NATIVE.md#guided-setup) and
check the virtual input in each one. Substitute your saved app IDs below.

```sh
./derby run --suite developer-v1 --apps morse,wispr-flow --repeats 2 -o results/pair.json
./derby validate results/pair.json
./derby report results/pair.json
./derby report results/pair.json --json > results/pair-scores.json
```

Substitute `./derby race morse wispr-flow --suite developer-v1 --repeats 2 -o results/pair.json`
to advance automatically between hold trials under supervision. See
[native controls](NATIVE.md) before starting. Use the same pacing and
calibration for both builds in a [cross-run comparison](COMPARE.md).

This schedules 64 scored observations and one prior calibration for each
app. The example needs live apps. For a headless check, use
`./derby run --simulate --suite developer-v1 --repeats 2`. Simulations omit
paired statistics and cannot enter blind review.

The manifest order is fixed. With zero-based indices, the first app for
each clip is `(clip index + round index) % app count`. The rest follow in
cyclic order. Choose a multiple of the app count for the number of rounds
to give each app the same number of turns going first on each clip.
Derby supports 1–10 rounds. Calibration, caches and app learning can change
results. A first round after calibration is already warmed up.

## Interpreting the results

- **Exact** requires the full target, including punctuation and whitespace.
  Normalized word errors complement this score. A technically meaningful
  punctuation error can disappear during normalization.
- **Details** check specific developer spans or the three original v1 slots.
  [Developer rules](DEVELOPER.md) flag missing or changed details and
  separate ambiguous context for manual review. [Personal prompts](SCENARIOS.md) add
  checks for explicit corrections and negation. For unannotated recordings,
  use blind review below.
- **Consistency** counts clips with differing final text across rounds.
  Only clips that succeeded in every round enter the denominator. Repeating
  the same mistake can produce perfectly consistent output.
- **Timing** measures first and final text from the stop request in native
  runs. The app summary shows nearest-rank medians. JSON includes per-round
  success counts, exact counts and mean observed waits where available.
  Offline inputs have no measured wait.
- **Failures** stay in the report. Inspect timeouts and unattempted cases
  alongside the scores on successes. Incomplete runs omit paired estimates.

### Paired uncertainty

Within a complete report the first app is the baseline. Each comparison
subtracts it from a later app for the same clip and round. Positive exact
or sendable differences favor the candidate, in percentage points.
Negative mean wait or wait-and-edit differences favor the candidate.
Wait differences use means of paired values, so they can differ from
subtracting the two displayed medians.

Derby draws 2,000 bootstrap samples with replacement using seed 4104.
Each sample draws as many groups as the original. A group contains all
recordings from one human speaker, all prompts for one generated voice,
or one clip for the bundled synthetic suites. Both apps and every round
stay together. The estimate is weighted
by observations, so people with more recordings contribute more. The
2.5th and 97.5th nearest-rank percentiles give an exploratory 95% interval.
Below five independent groups Derby suppresses the interval. Missing
intervals, intervals covering zero and zero-width intervals are flagged
inconclusive. These estimates describe the submitted sample. They do not
correct for multiple comparisons, app updates, correlated prompts or
reviewer bias. Small synthetic sets cannot establish a product ranking.

## Blind review

The two reviewer tasks serve different purposes. Each shuffles drafts
across apps and rounds and shows the reference and draft without app names.
Use separate passes with the same reviewer and conditions. Save outputs
under new filenames. Shell redirection can overwrite files.

```sh
umask 077
./derby review results/pair.json --sendable > results/judged.json
./derby report results/judged.json
./derby review results/pair.json > results/timed.json
./derby report results/timed.json
```

- **Sendable** means you would send the draft as written. Equivalent
  formatting or wording can qualify. Choose **Needs editing** for an
  ordinary fix. Choose **Critical error** when the draft changes the
  intended action, name, amount or technical detail in a consequential
  way. This untimed task accepts complete native, offline or model runs.
- **Timed editing** requires matching the target exactly. Reading and
  accepting an unchanged draft still take time. In a complete native
  study report, the projection in minutes per 100 takes equals the mean
  wait plus editing time in milliseconds, divided by 600. Repeated exposure
  to a target can shorten later review times.

Review uses Python/Tk. The raw reviewed file includes the original text,
a randomization seed and a judgment or editing time per trial. Scoring
recomputes totals. A report alone cannot authenticate the reviewer or the
app. Share only inspected, transcript-free summaries. Check app labels,
platform and category names first.
