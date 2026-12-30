# Personal prompts · scenarios-v1

Choose from 100 English scenarios for recording your own voice. Some give
you a sentence to say aloud. Others give you a situation to respond to in
your own words. The library contains prompts and suggested references.
You supply the audio. Use invented details and leave personal information
out of recordings.

## Choose a session

Browse without opening the microphone. The default selection contains only
development prompts.

```sh
./derby scenarios --category developer
./derby scenarios --ids correction-01,negation-01
./derby scenarios --json
```

Each group of ten consecutive prompts visits the following categories
in order. For a short session, take the first five. For one pass through
all ten categories, use `./derby record --count 10`.

| Category | Task |
| --- | --- |
| `correction` | Revise a day, quantity, name or other detail while speaking |
| `negation` | Preserve an instruction, prohibition or constraint |
| `developer` | Dictate paths, flags, versions and identifiers |
| `ai-prompt` | Ask an assistant for a specific outcome in your own words |
| `conversation` | Send a spoken message with natural pauses and restarts |
| `formatting` | Turn spoken formatting cues into paragraphs, lists or punctuation |
| `names` | Preserve personal names, venues and place names |
| `numbers` | Preserve quantities, prices, times and units |
| `spontaneous` | Improvise an answer to an everyday situation |
| `long-form` | Develop an idea for about a minute, including several points |

With a **Say** prompt, speak the quoted words, including any correction
or formatting cue. Review the suggested final text after recording. Edit
it to match what you meant to send. For unscripted prompts the JSON
`target` is null. Supply a reference in your own words, keeping paragraph
breaks where you want them. Finalize references before looking at any
app's output. A valid paraphrase can still lose on exact matching. Use
[blind review](STUDY.md#blind-review) to judge whether a draft is sendable.

## Keep an evaluation set aside

IDs ending in `-01` through `-08` form the 80 development scenarios.
Use them to try different settings. The remaining 20 prompts, two per
category, form the holdout. Decide on app versions and settings before
looking at holdout prompts or results.

```sh
./derby scenarios --split holdout --category spontaneous
./derby record --split holdout --count 10
```

Explicit ID selections preserve order and must all belong to the selected
split. A single speaker can record both sets. Because the prompts are
public, a product might have encountered them before. Reusing the holdout
for tuning turns it into another development set.
Keep settings, takes and scores for the two sessions separate.

## Read the critical checks

The 20 correction and negation scenarios use a small set of full-sentence
comparisons. The check ignores case, whitespace differences, curly versus
straight apostrophes and one optional final period. It preserves internal
punctuation, signs and decimals. Each annotation in
[scenarios-v1.json](scenarios-v1.json) lists accepted aliases and specific
reversals or superseded details.

For example, `correction-05` changes a timeout from fifty seconds to
fifteen. With the suggested reference the check gives these verdicts.

| Draft | Verdict |
| --- | --- |
| Set the timeout to 15 seconds. | Match |
| Set the timeout to fifteen seconds. | Match |
| Set the timeout to 50 seconds. | Mismatch |
| Set the timeout to 1.5 seconds. | Review |
| Set the timeout to 50, sorry, 15 seconds. | Review |

Review means the rule cannot decide. An unrecognized edited reference also
sends the check to review, even if the draft matches the original prompt.
Other scenarios have no automatic meaning verdict. The rules cannot verify
what the speaker said or assess meaning generally.

The recorder stores the scenario ID, split and library SHA-256 beside the
private reference. Derby verifies the pinned library before using its
annotations. Change the library version if prompts, splits or accepted
answers change.
