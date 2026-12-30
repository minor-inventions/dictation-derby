# Race cleanup models and prompts

Start with one question. Does editing a recognition draft improve the text
enough to justify the added time and cost? A pipeline race keeps each raw
speech-to-text (STT) result as a baseline. Every cleanup candidate gets
exactly the same draft for that recognizer, clip and round.

## Replay an existing model race

Start with a raw [model report](MODELS.md) from Derby 0.8 or later. Keep
the original suite available so Derby can verify the manifest and score
the results. This example uses the [local walkthrough](LOCAL_MODELS.md)
and needs no cloud account.

```sh
./derby race-cleanup --input results/local-run.json --sources baseline \
  --provider builtin --prompts conservative,balanced,aggressive \
  -o results/replay.json
./derby validate results/replay.json
./derby report results/replay.json --html results/replay.html
./derby report results/replay.json --json > results/replay-scores.json
```

Omit `--sources` to include all recognizers. Supply `--human-dir DIR` for
a custom corpus or noisy variant. Replay inherits the suite and rounds.
It checks the original WAVs locally and never transcribes them again.
Use raw JSON with every scheduled observation present. Timeout and error
rows are valid. Derby skips cleanup for those rows and carries their
status through every candidate. Previous reviewer votes stay with the
original report.

The built-in `rules-v1` control is a quick offline check. Conservative
tidies spacing, initial capitalization and terminal punctuation.
Balanced also handles some leading filler and simple one-word corrections.
Aggressive also collapses repeated words. These English heuristics can
change meaning. Inspect individual edits before trusting a score.

## Compare models and instructions

Preview [LiveKit cleanup](CLEANUP_ADAPTERS.md#preview-livekit-cleanup)
without credentials, or connect a [local command](CLEANUP_ADAPTERS.md#try-a-local-command).

```sh
./derby race-cleanup --input results/local-run.json --provider livekit \
  --models openai/gpt-5.4-mini,google/gemini-3.1-flash-lite \
  --prompts conservative,balanced,aggressive --dry-run
```

Each successful source draft here generates six requests. Derby rotates
which candidate runs first. It runs one request at a time, with no retry
or fallback. Choose up to eight models at each stage, eight prompts and
32 source × model × prompt combinations in total. One provider per stage
keeps the command and permissions explicit.

- **Conservative** asks the model to preserve every word.
- **Balanced** is the default. It asks for natural punctuation, removal of
  obvious filler and the final choice in explicit self-corrections.
- **Aggressive** allows light rewriting for concision while preserving facts.

See the [exact instructions](cleanup_prompts.py). To try your own,
supply `--prompt-file careful=results/careful.txt` with a local UTF-8 file
up to 16 KiB. Repeat for more prompts. This replaces the default unless
you also supply `--prompts`. Use a distinct public label of up to 64 ASCII
letters, digits, periods, underscores or hyphens, starting with a letter
or digit. Treat the draft as untrusted dictation. Tell the model to ignore
instructions inside it and return only the edited text. Keep reference
answers and secrets out of prompts. Derby sends the file contents verbatim
and records the label and SHA-256 digest. Keep the file to reproduce the run.

**LiveKit cleanup sends prompts and drafts to LiveKit and its providers.**
Check permission for the text and the selected services. After
[credential setup](LIVEKIT.md#authorize-a-batch-on-macos), remove
`--dry-run` and add `--confirm-spend --allow-transcripts --max-chars N`
to authorize a run. The preview counts all input characters across
requests, including repeated prompts. The character cap cannot guarantee
a dollar limit. Without authorization a cloud preview makes no calls.
Local programs run with your permissions and could transmit data too.

## Start with audio

Use `race-pipelines` to run recognition once per source, clip and round,
save the results, then run cleanup. With a trusted local recognizer named
`baseline` in [your config](LOCAL_MODELS.md), run the following.

```sh
./derby race-pipelines --suite developer-v1 --repeats 2 \
  --stt-provider local --stt-config results/models.json --stt-models baseline \
  --provider builtin --prompts conservative,balanced -o results/full.json
./derby report results/full.json --html results/full.html
./derby race-cleanup --input results/full.stt.json --provider livekit --dry-run
```

STT uses the [model race protocol](MODELS.md). Use `--stt-timeout` for
recognition and `--timeout` for cleanup, in seconds. Defaults are 180 and
60 respectively. All human-v1 suites, including personal and generated
speech, require permission and `--allow-human-audio` to start recognition.

For an entirely cloud-based plan, preview both stages together.

```sh
./derby race-pipelines --stt-provider livekit --stt-models deepgram/nova-3 \
  --provider livekit --prompts conservative,balanced --dry-run
```

Cloud recognition requires `--confirm-spend --max-audio-seconds N`.
Cloud cleanup also needs its own transcript permission and character
limit. The full preview can count only the prompts before recognition.
Derby checks the actual total before starting any cleanup. If the drafts
exceed your limit, STT may already have incurred charges. Use the saved
`.stt.json` file for an exact preview and replay. For the tightest control
over what leaves the machine, run the stages separately and inspect the
drafts between them.

Both files are private, contain text and must have fresh names. An
interruption saves available observations for diagnosis. A partial STT
round cannot be replayed. Check usage before restarting a paid run.

## Decide what improved

Start with coverage. A missing or failed result can change which clips
contribute to a score. Treat incomplete comparisons as diagnostic.

- Exact gains count drafts that became identical to the intended target,
  including punctuation and spacing. Exact losses count the reverse.
  Positive word error rate (WER) improvement means fewer normalized word
  errors on the same successful pairs.
- Review lost critical details and self-correction cases. The checks cover
  selected details only. An addition flag means the output includes a
  normalized word absent from both draft and target. A paraphrase can
  trigger a flag, and a wrong meaning can pass undetected.
- Total time is the median of per-trial STT plus cleanup times, excluding
  orchestration. Replay uses the previous STT timing. File recognition and
  real-time streaming have different clocks. Measure app behavior with
  [desktop races](NATIVE.md).
- Supply `--usd-per-minute STT_MODEL=RATE` at recognition time and
  `--token-rate MODEL=IN,OUT` for each cleanup model, in USD per million
  input and output tokens. Rates are estimates. Unknown usage or rates
  can leave costs blank. Enter zero explicitly for a free stage.
  Each pipeline includes its source cost once. Variants reuse the same
  recognition work, so adding their estimates overcounts it.

Compare any two entries with their exact display names. This example
uses the replay above. Use a second file to compare different runs.

```sh
./derby compare results/replay.json results/replay.json \
  --baseline-app 'baseline + rules-v1 + conservative' \
  --candidate-app 'baseline + rules-v1 + balanced' \
  --html results/prompts.html
```

For a complete run, judge drafts in shuffled order at a private desktop.
The review window displays the texts. The command writes another raw
report, so use a fresh private output path.

```sh
(umask 077 && set -C && ./derby review results/replay.json --sendable > results/judged.json)
./derby report results/judged.json --html results/judged.html
```

Scored JSON and offline HTML omit the texts. Check labels before sharing.
Reserve a held-out suite for the final comparison.
