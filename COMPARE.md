# Compare apps and builds · Derby 0.10

Use two raw Derby reports to find changes between builds. Use one report
to compare apps tested in the same session. Both paths rescore the original
observations locally. They never run adapter commands.

To enforce limits in CI, use [release checks](CHECKS.md). The existing
`compare` exit status continues to indicate whether the comparison ran
successfully, even when it reports regressions.

## Compare cleanup prompts and pipelines

Use [pipeline comparisons](PIPELINES.md#decide-what-improved) to compare
a raw recognizer with its cleanup or two edited versions directly. In
a multi-source race Derby pairs each candidate with its own raw draft.
For a prompt experiment, use the same saved recognition input throughout.
A warning about changed observations means recognition may contribute to
the difference. Select the raw entry inside the pipeline report to compare
against unedited recognition.

## Compare recognition models

Use the existing selectors with the model IDs from [model races](MODELS.md).

```sh
./derby compare results/recognition.json results/recognition.json \
  --baseline-app deepgram/nova-3 \
  --candidate-app assemblyai/assemblyai-stt-3-7-realtime-agent \
  --html results/recognition-comparison.html
```

Use the same manifest and repeats for comparisons between saved runs.
Model timing and cost summaries appear under each side's `model` in JSON.
File and streaming runs can be compared for accuracy. Their elapsed
times cover different work. Model and desktop app modes cannot be paired.

## Compare two saved runs

Keep the audio, settings, app order and warmup the same when testing a
new build. Save the raw reports under distinct filenames. For one app per
report, the app names may be identical.

```sh
./derby compare results/before.json results/after.json
./derby compare results/before.json results/after.json --json > results/changes.json
./derby compare results/before.json results/after.json --html results/changes.html
```

The [HTML page](HTML.md) includes both sets of results and warns about
changes in recorded conditions. Use a fresh output filename.

For a report containing several apps, select the app by its exact display
name. Each file has its own selector. For example, compare Morse Dev in
two separate multi-app sessions.

```sh
./derby compare results/before.json results/after.json \
  --baseline-app 'Morse Dev' --candidate-app 'Morse Dev'
```

For `human-v1`, pass `--human-dir DIR` when the matching suite is outside
the default location. Both reports must use the same imported manifest and
local WAVs. Keep the corpus even after collecting the reports.

For a [noise test](CONDITIONS.md), supply the clean directory with
`--human-dir` and its exact variant with `--noise-dir`. This is the only
exception to identical audio. Derby checks the same app name, version and
processing labels, reconstructs every mixed WAV and checks all metadata.
Keep model settings and environment fixed as well.

For [generated](GENERATE.md) or [community](PUBLISH.md) suites, the
saved name selects the clean dataset automatically. Use only
`--noise-dir DIR` for the candidate in a clean versus noisy comparison.
Compare apps on one fixed set of WAVs. Scores from different voice models
describe different audio and cannot be paired as identical inputs.

For the original two single-app `detail-v1` files, the default command
retains the [contrast-pair JSON](DETAILS.md#compare-two-runs), including
collapsed pairs and changed mistakes. Add `--json` to request the general
per-trial format instead. The original Python `compare.compare` API still
produces contrast-pair JSON.

## Compare apps within a run

```sh
./derby report results/race.json
./derby report results/race.json --json > results/race-scores.json
```

The first app is the baseline. Each later app gets its own comparison
against it in `head_to_head`. To select a different pairing, pass the same
raw file twice to `./derby compare` with both app selectors.

## Read the changes

Each row compares the same clip in the same round. The candidate is named
first in the terminal. Wins, losses and changes refer to the candidate.

| Result | Meaning |
| --- | --- |
| Win | Only the candidate produced the exact target |
| Loss | Only the baseline produced the exact target |
| Tie | Both were exact, or both needed edits |
| Failure | Either side had an error, timed out or never attempted that trial |
| Regression | A checked detail went from match to mismatch |
| Recovery | A checked detail went from mismatch to match |
| Review | Both trials succeeded, but the scorer could not reliably identify at least one detail |

Exact text and critical details answer different questions. Two drafts
can both need editing while only one preserves a file path. That counts as
a tie on exact text and a change on the detail check. These checks cover
the annotated spans in synthetic suites and specific [personal corrections
and negations](SCENARIOS.md). For other human speech, use the
[blind review](STUDY.md#blind-review) to judge consequential errors.

The terminal shows up to 16 categories and eight changed, failed or
ambiguous trials. In the general JSON format, `totals` and `by_category`
summarize all observations. Each entry in `trials` includes the clip ID,
one-based round, outcome and critical change, plus status, exact match,
detail verdict and available native timings for each side. App names,
versions, category labels and clip IDs remain visible. Inspect them before
sharing. The comparison omits transcripts, reference text, shortcut values,
commands and private environment labels.

## Interpret differences carefully

- Each delta subtracts the baseline from the candidate. A positive
  `exact_pp` means more exact text. A negative `wer_pp` means fewer word
  errors. Both use percentage points. Word error is undefined when there
  are no reference words.
- For native app observations, negative `mean_first_ms` and
  `mean_wait_ms` mean faster first and final text, respectively. These are
  means of paired differences. An app can be faster and less accurate.
- For complete observed `v1`, `developer-v1` and `human-v1` comparisons,
  `./derby compare` provides exploratory 95% intervals for exact text and,
  when available, native final wait. The [study method](STUDY.md#paired-uncertainty)
  keeps repeated takes together and groups human audio by speaker.
  An interval that excludes zero still cannot separate a build change
  from a change in test conditions.
- Inputs must match on protocol, manifest, mode, round count and warmup.
  A legacy single round counts as round one. Both sides use the same
  scorer. `--scorer diagnostics-v1` is for legacy reports only.
- Check warnings for differences in hardware, platform, runner, network,
  pacing, bindings, processing or app settings. Derby can compare only
  what the recordings and metadata establish. Missing settings, caches,
  provider changes and learning effects can confound a comparison.
- Simulations and scripted fixtures provide harness checks only. They
  and incomplete runs have no aggregate deltas or intervals. Even if the
  selected pair finished, a failure elsewhere in the run makes the whole
  run incomplete. Use partial counts for diagnosis and repeat the session.

Exit status 0 means the comparison completed, including when a build
regressed. Status 1 indicates incomplete trials. Status 2 indicates invalid
or incompatible input or an ambiguous app selection.
