# Developer dictation · developer-v1

Can an app preserve a flag, variable name or instruction that changes
what a developer will do? The [manifest](suites/developer-v1/manifest.json)
contains 16 short synthetic prompts. Each of eight categories gets one
en-us prompt and a different en-rp prompt.

| Category | Example detail |
| --- | --- |
| Path | `Sources/DerbyCore/Protocol.swift` |
| Flag | `--verbose` |
| Identifier | `getUserById` |
| Version | `1.14.2` |
| Package | `SwiftUI` |
| Polarity | “Do not enable” versus “Enable” |
| Correction | A batch size corrected from 24 to 42 |
| Paragraph | A two-paragraph review request with an instruction to preserve an interface |

## Run the suite

On macOS, simulate the complete run first. This exercises the harness with
scripted text. For a real comparison, follow [guided setup](NATIVE.md#guided-setup)
and omit `--simulate`. Keep the editor focused and supervise each clip.

```sh
./derby run --simulate --suite developer-v1 --repeats 2
./derby report
```

For an offline adapter, present only the WAVs to the recognizer. Use
`suite.load('developer-v1')` to verify the files and retrieve the manifest
digest. Keep the manifest order for each round. Supply `protocol` of
`developer-v1`, `mode` of `offline-text`, top-level `repeats` and one-based
`repeat` on each trial. See [report formats](REPORTS.md). Never execute
recognized text as a command.

## Reading the critical check

[critical.py](critical.py) checks one annotated span per prompt. It requires
the words before and after that span to agree, ignoring prose case,
whitespace differences and omitted sentence periods.

- **match** means the entire span was preserved. Technical literals keep
  their exact case, symbols and punctuation. One pair of surrounding
  backticks is optional. Prose accepts only the specified alternatives,
  ignoring case and normalizing curly apostrophes. For example, “forty-two”
  counts for 42.
- **mismatch** means the surrounding words agree but the span is missing,
  changed or contains extra material. Both `40.2` and “24, sorry, 42” fail
  the corrected batch-size check.
- **review** means changed context prevents a reliable decision. A different
  unit after the right number needs a person to inspect it.

A match can still require editing. Missing paragraph breaks cost character
edits even when the instruction survived. A mismatch can also reflect a
valid paraphrase outside the listed alternatives. Inspect exact matches,
failures and reviewer judgments alongside these checks.

This small public set tests specific failure modes. Casing and punctuation
can be ambiguous in speech. Both voices use the same synthesizer, and their
prompts differ. Differences between the voices cannot isolate accent
effects. Replaying a clip tests consistency without adding a new speaker.

## Reproducing the files

Use the committed WAVs for comparisons. The [generator](generate-developer.cjs)
uses meSpeak 2.0.2 at speed 155 and writes mono 22,050 Hz PCM16 audio. To
reproduce the files in a scratch checkout, run the following from its root.

```sh
npm install --prefix .tools --ignore-scripts mespeak@2.0.2
node generate-developer.cjs
git diff --exit-code -- suites/developer-v1
```

Use a new suite version for changed recordings, prompts or accepted spans.
