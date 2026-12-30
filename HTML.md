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
  voice. Only live native runs show per-group latency. Speaker handles,
  voice IDs and generated suite names stay off the page.
- **Head-to-head tables** compare each later app with the first app in the
  input. The candidate wins when only its draft matches the target exactly.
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

## Before sharing

The page includes app names, versions, known processing modes, suite and
scorer identifiers, the manifest digest, and individual trial metrics.
Bundled suites use public clip and category labels. For human suites, clip
numbers follow manifest order and group numbers follow the order in which
categories first appear. Speaker and category names stay private. The page shows clip duration,
the development or holdout label, and synthetic noise settings when used.
Personal scenario IDs and reference text stay out of the page.

Audio, transcripts, references, commands, platform strings, failure messages
and settings are omitted. Inspect the app labels, versions and results before
sharing. A manifest digest can link reports from the same corpus. Keep raw
reports private and follow any applicable [dataset terms](HUMAN.md).
