# Raw report format · Derby 0.9

Use the JSON emitted by the runner or an offline adapter as input. Save
the original bytes for reproducibility. A diagnostics summary or comparison
omits the original text and cannot substitute for a raw report.

```sh
python3 validate.py results/demo.json
python3 validate.py --review results/demo.json
```

These commands verify the local corpus and report structure. They never
invoke adapter commands. Exit 0 means all trials succeeded, 1 means a valid
incomplete run, and 2 means invalid input or an ineligible review. Validation
cannot verify which app produced text, its settings or the claimed timings.

## Required fields

Use one JSON object with unique keys and finite numbers. Additional metadata
is allowed. The fields below are consumed by the scorers.

| Field | Requirement |
| --- | --- |
| `protocol` | `v1` for the six clips, `detail-v1` for the 24 contrast clips, `developer-v1` or `human-v1` |
| `manifest` | SHA-256 of the corresponding frozen manifest, in lowercase hex |
| `platform` | Nonblank string identifying the host used for the run |
| `mode` | One mode from the table below for the entire report |
| `reports` | Nonempty array of entries, each containing `app` and `trials` |
| `app` | Object with a distinct nonblank `name`. Optional `version` and `processing` must be nonblank strings when supplied |
| `trials` | Array in manifest order. Only a trailing suffix can be missing |
| `trials[].id` | Corresponding manifest clip ID |
| `trials[].status` | `ok`, `error` or `timeout` |
| `trials[].text` | Nonblank string on success. Omit text on failures |

## Additional suites and repeats

New `developer-v1`, `human-v1` and multi-round `v1` reports use the
same fields above with two additions. Include a top-level integer
`repeats` from 1 through 10, plus a one-based integer `repeat` on every
trial, including failures. Supply the whole manifest in order for each
round before starting the next. A partial run can omit a trailing suffix.
Single-round legacy reports stay unchanged. Use `./derby validate FILE`
and `./derby report FILE`. Add `--human-dir DIR` to both commands if a
human corpus lives outside the default location. Derby never reads arbitrary paths
from a raw report.

Named generated and community suites share the `human-v1` WAV format and
live permission gate. Their `named_suite` field selects a versioned name
from `./derby suites`. Derby checks the manifest and audio when rescoring.
Keep the original datasets available, including each source of a composed
collection. For a noisy run, also supply the variant with `--human-dir`.
Derby verifies its bytes against the named clean suite.

In scored JSON, `speech.track` distinguishes `generated` and `community`.
The summary lists `by_voice` or `by_speaker` in order of first appearance
in the manifest. Each group uses all attempts for exact matches and
successful trials for word errors. Native live runs include lower median
first and final text times in milliseconds for successes. Repeats stay
together when resampling. These groups describe this sample only. Voice
IDs, credits and model settings remain in the local dataset manifest.

For an offline adapter, load the corpus with `suite.load('developer-v1')`
or `suite.load('human-v1', Path('results/my-set'))`. Set `protocol` and
`manifest` from that object. For each row in `corpus.rows`, pass only
`corpus.directory / row['audio']` to the recognizer. Join each answer to
its original ID and round. Declare `mode` as `offline-text`. Keep each
adapter in the same report for [paired comparisons](STUDY.md). Record the
model, settings and conversion steps separately.

## Timing and review

| Mode | Corpus | Required on success | Timed editing |
| --- | --- | --- | --- |
| `fixture-launch` | v1 | `wait_ms` | Demo only |
| `live-stop-request` | v1 | `wait_ms` | Yes |
| `native-key-event` | v1, developer-v1, human-v1 | `first_ms`, `wait_ms` | Yes |
| `native-simulation` | v1, developer-v1, human-v1 | `first_ms`, `wait_ms` | No |
| `offline-text` | All | Timing ignored | No |
| `model-race` | v1, developer-v1, human-v1 | Model clocks below | No |
| `pipeline-race` | v1, developer-v1, human-v1 | Separate STT and cleanup clocks | No |

Timing fields for app trials are numbers from 0 through 10,000 ms,
the v1 observation deadline. First text cannot follow the final revision.
Keep all modes separate. Only compare runs with the same corpus and scorer.

Timed review validates every adapter before opening Tk. It requires every clip
to have succeeded and recomputes edits from the observed text. Supplied
summaries and edit counts cannot change the result. The reviewed file
retains the raw input fields, including any commands or private metadata.

See the [offline v1 example](DIAGNOSTICS.md#offline-text-import) and
[detail-v1 example](DETAILS.md#run-your-pipeline) for adapter output.

## Race provenance

`./derby race` uses the repeated report format even with the default one
round. Native runner `derby-mac-4` adds `race: true`. A live race requires
the guided warmup `detail-v1/en-us-invite-0`. A simulation skips calibration
and never claims a live warmup. Failure during calibration writes no report.
An interruption after calibration can leave an incomplete report.

The CLI adds a private `provenance` object with schema `derby-run-v1` to
every race and to manual `run` commands with `--settings`. It records the
Derby version, UTC start, architecture and runner binary SHA-256. When
available it also records the Mac model identifier, Git revision and whether
the checkout had local changes. The raw report already contains the OS,
ordered apps, versions, processing labels, gestures, bindings, suite digest,
mode and round count. A build hash identifies the runner bytes. It cannot
authenticate observations or prove what settings a product used.

Derby does not inspect app settings. To supply private labels, save a JSON
file such as `results/conditions.json` and add
`--settings results/conditions.json` to the command. Use saved app IDs for
the selected apps. All fields are optional. Supply at least one label.
Use printable strings of at most 160 characters. Do not include credentials,
dictionary contents, actual dictation or personal information.

```json
{
  "network": "wired",
  "apps": {
    "morse-dev": {"build": "candidate-2", "model": "local-default", "cleanup": "on", "vocabulary": "off"},
    "wispr-flow": {"model": "default", "vocabulary": "off"}
  }
}
```

The CLI associates the labels with the app names in the report. Private
labels stay out of diagnostics, comparisons and HTML. A comparison warns
when recorded conditions differ. Missing settings cannot be inferred.
See [comparison semantics](COMPARE.md) and [HTML sharing](HTML.md).

## Personal sessions and long recordings

Both personal suites use `protocol: "human-v1"` and the existing live
permission check. The CLI adds `personal_suite` with a fixed alias,
`personal` or `personal-holdout`, so subsequent commands can find the
default local directory. The report cannot supply an arbitrary path.
For custom storage, pass `--human-dir DIR` explicitly. Each personal
manifest identifies one speaker, one prompt split and unique scenario
IDs from the pinned library. Checks use only verified local metadata.

Human reports derive `audio_seconds` from decoded WAV frames. The
`by_duration` summary groups attempts by actual clip length. Short means
under 30 seconds and long means 30 through 120 seconds. Scheduled seconds
include every round, even on a failure. Each bucket reports planned,
successful and exact counts and word error on successful observations.
A prompt inviting a minute of speech can still produce a short recording.
Playback duration is separate from observed post-stop latency.

Scores identify personal and expanded read-speech sets in `speech.track`
and `speech.split`. A variant also has `speech.condition`. JSON retains
category and clip IDs. HTML uses ordinal labels for human data. Both show
only narrow automatic checks for annotated personal corrections and
negations. See [scenario rules](SCENARIOS.md). A single personal speaker
never produces a multi-speaker confidence interval, regardless of repeats.

## Direct model runs

A [model race](MODELS.md) uses numbered rounds even for a single pass.
The `model_race` object identifies the provider (`local` or `livekit`) and
`timeout_seconds`. Each `app` contains the model ID as `name`, its
`processing` method (`local` or `cloud`) and `usd_per_minute` (null when
unknown). Configuration commands and credentials are excluded.

Successful trials contain `text` and `elapsed_ms`. LiveKit trials also
require `first_text_ms` and `finalize_ms`. Both are bounded by elapsed
time. Errors and timeouts contain only ID, repeat and status. Timed app
editing is unavailable. Complete successful races support blind
sendability review.

Scored JSON includes `summary.model` with coverage, failure rate,
successful and attempted audio seconds, script alignment, timing medians,
real-time factor and estimates. The standard `wer_on_success` measures
target WER. Raw transcripts stay out of scored reports.

## Pipeline runs

A [pipeline race](PIPELINES.md) includes numbered rounds. The top-level
`pipeline_race` holds `kind` (full or replay), providers, timeouts, the
source report SHA-256 and a digest of each selected baseline's observations
excluding judgments. These hashes track inputs and cannot authenticate an
untrusted report.

Each entry has a `pipeline` descriptor with source, model, prompt label,
prompt SHA-256 and optional prices. A null model identifies the raw STT
baseline. Cleanup successes contain edited text, `cleanup_ms` and nullable
input and output token counts. Failed trials contain only ID, repeat and
status. Scoring matches the source by name, clip and repeat to derive stage
totals and changes in `summary.pipeline`. Blind sendability review is
available on complete runs. Timed native editing requires a desktop race.
