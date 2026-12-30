# Offline HTML reports

Generate a standalone scorecard from a raw Derby run. To try it with scripted
data, run these commands in the checkout.

```sh
./derby demo -o results/example.json
./derby report results/example.json --html results/example.html
```

Open the HTML file in a browser. It needs no server, network connection,
scripts or external assets. Each round expands and collapses independently.
On a narrow screen, focus a table and use the arrow keys to scroll across it.

For your own run, replace the input path and choose a new output filename.
Derby validates and scores the raw file locally. Existing files are never
overwritten. For an imported human suite outside the default location,
also supply `--human-dir DIR`. Keep that directory for rescoring.

## Read the comparison

- **Run summary** shows apps in their original order. Exact text includes
  punctuation and whitespace. Check how many trials succeeded before reading
  word error rates or wait times. The p50 value is the median. A dash means
  the metric is unavailable.
- **By speaker** or **By voice** groups clips by first appearance in the
  manifest. Look for a drop in accuracy or slower final text for a particular
  voice. Native runs show app waits. Model and pipeline races use the timing
  definitions below. Speaker handles, voice IDs and generated suite names
  stay off the page.
- **Head-to-head tables** compare each later app with the first app in the
  input. Pipeline races compare each variant with its own raw recognizer.
  The candidate wins when only its draft matches the target exactly.
  If neither draft matches, the trial is a tie even if one needs fewer edits.
  Critical details are scored separately. A candidate can preserve a flag
  and still lose on punctuation.
- **Paired differences** use the [study method](STUDY.md) when available.
  The difference in mean wait can differ from subtracting the two medians.
  A positive exact-match difference favors the candidate. A negative wait
  difference means the candidate was faster.
- **Clip results** show each round separately. Look for repeated mismatches,
  ambiguous details and any critical judgments from blind review. Character
  edits measure distance from the target. Only a timed editing pass measures
  how long fixes actually take.

Scripted and incomplete runs omit head-to-head tables and paired estimates.
An incomplete report still writes the diagnostic page and exits with status 1.
Use the [comparison command](COMPARE.md) to compare two separate files.
The page labels the first input as the baseline and the second as the
candidate, even when the app names match. It calls out differences in
recorded test conditions without including private settings. In a complete
two-entry comparison, the last column shows the candidate’s exact outcome
and any change in critical details.

```sh
./derby compare results/before.json results/after.json --html results/changes.html
```

## Model races

For a `race-models` report, the leaderboard keeps the input order so the
baseline stays first. Start with **coverage** (successes divided by scheduled
trials) and **failed** (errors and timeouts divided by attempts). Unattempted
trials lower coverage. Only successful trials contribute to WER and timing.

- **Script WER** compares normalized words with the script used to synthesize
  bundled or generated audio. Check the WAVs first. A voice may skip a word
  or pronounce an identifier differently from the script. Human recordings
  have no verified script score.
- **Target WER** compares normalized words with the intended final text.
  **Exact** counts verbatim target matches per attempt. A recognizer that
  preserves a spoken self-correction can score well against the script and
  poorly against the target. Category differences use the target.
- **Elapsed p50** is the lower median time to complete a trial. Local file
  measurements include process startup. A LiveKit stream includes connection
  time and real-time audio delivery. **First text** runs from stream start
  to the first nonempty transcript. **Finalization** runs from end of input
  to stream completion. Only streams have those two measurements.
- **Real-time factor** divides total elapsed time by total audio duration
  across successful trials. A value of 0.5× means one second of processing
  per two seconds of audio. Compare speed only within the same input mode.
  Native dictation app waits have their own clock.
- **USD/hour** estimates the cost of an hour of audio from the supplied
  per-minute price. **USD for attempts** counts each attempted clip at its
  full duration, including failed attempts and repeats. A missing rate
  shows a dash. An explicit zero rate shows $0. Provider billing can differ.

## Pipeline races

The **Pipeline leaderboard** shows scores for raw speech-to-text (STT)
and for each cleanup model and prompt. Check coverage first.
A variant can have a lower word error rate because it failed on hard clips.

**What cleanup changed** pairs each successful cleanup with the raw draft
it received, even when you select two cleaned variants from different runs.
The head-to-head table farther down compares the entries you selected.

- **Exact gains** count drafts that became exact. **Exact losses** count
  formerly exact drafts that cleanup changed. The self-correction column
  shows these counts for correction clips only.
- **WER improvement** subtracts cleaned WER from raw WER on those same pairs.
  A positive number means fewer word errors. The head-to-head word error
  difference uses the opposite order, candidate minus baseline.
- **Critical details** show whether cleanup preserved, recovered or lost a
  checked detail. Ambiguous checks need human review.
- **Review flags** count drafts containing a normalized word absent from
  both the raw transcript and the target. A paraphrase can trigger a flag.
  Check the marked round and clip against the private report before drawing
  conclusions. The HTML omits the words themselves.

**Total p50** is the lower median of the per-trial sums of STT and cleanup
time on successful trials. The stage medians can come from different clips.
Replay uses the source run’s STT measurements and estimates its cost again
for comparison. Only cleanup runs again.

Each cost estimate combines full attempted audio and reported cleanup token
usage at the supplied rates. A missing rate or missing billable token count
produces a dash (—) for the affected estimate. An explicit zero rate shows $0.
**USD/hour** scales the estimate to one hour of attempted audio. Variants
reuse STT, so adding the rows would count recognition more than once.

## Before sharing

The page includes app or model names, versions, prompt labels, known processing
modes, suite and scorer identifiers, the manifest digest, and individual trial metrics.
Bundled suites use public clip and category labels. For human suites, clip
numbers follow manifest order and group numbers follow the order in which
categories first appear. Speaker and category names stay private. The page shows clip duration,
the development or holdout label, and synthetic noise settings when used.
Personal scenario IDs and reference text stay out of the page.

Audio, transcripts, references, prompt text, commands, platform strings,
failure messages and private settings are omitted. Cost estimates can reveal rates.
Inspect the labels, versions and results before sharing. A manifest digest
can link reports from the same corpus. Keep raw reports private and follow
any applicable [dataset terms](HUMAN.md).
