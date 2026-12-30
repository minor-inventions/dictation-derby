# Contribute a voice benchmark

Keep recordings private by default. A public recording can identify you even
under a pseudonym. People can retain copies, redistribute them, or send them
to transcription providers. Removing a PR or deleting a file later cannot
recall copies. Only proceed if you want that exposure.

## Select and review

[Record](RECORD.md) your own voice in a private space. Use the scripted
development prompts and keep the suggested references unchanged. Keep
personalized text, spontaneous speech, holdout recordings, generated voices
and noise variants private. Start with one or two prompts.

```sh
./derby record --ids correction-01,negation-01
./derby audit personal
./derby publish personal --name river-v1 --ids correction-01,negation-01
```

The last command previews your selection. It writes nothing. Omit `--ids` to
include every take in the source suite. Use `--human-dir` with both audit and
publish if you recorded to a custom directory. A name must be a new lowercase
slug ending in a positive version such as `river-v1`. Use a new version for
changes and preserve existing datasets so old scores remain reproducible.

Open the selected `clip-NNN.wav` files in your private recording directory
(default `results/personal/`) and listen through the beginning and end of
each one. Compare the spoken words with `./derby scenarios --ids ...` and
the intended text in `manifest.json`. Check for stray conversations, other
voices, identifying details, incorrect words and abrupt cutoffs. Re-record
or exclude questionable clips.

### What audit checks

Derby verifies manifest and WAV hashes, structure, IDs, split and references.
It flags changed or unscripted references, common signs of private text and
duplicate PCM, even if WAV headers differ. For mono PCM16 it also flags

- fewer than five 20 ms windows reaching −50 dBFS after removing DC,
- at least 0.1% of samples with absolute amplitude at least 32,760,
- a quiet level above −42 dBFS and less than 15 dB between the 10th and
  90th percentile window levels, a possible sign of steady background noise.

These heuristics can flag good takes and miss problems. They cannot understand
the recording, establish consent or guarantee privacy. Audit never plays audio
or prints targets. `--json` includes metrics and issue names. Exit status 0
means no flags, 1 means review is needed and 2 indicates invalid input.
Publishing requires a clean selection.

## Prepare a directory locally

Pick a public handle (lowercase, starts with a letter, up to 39 letters,
digits and hyphens). Read the terms for your recordings and choose
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) or
[CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/). Preview again
with the exact handle and license you intend to use.

```sh
./derby publish personal --name river-v1 --ids correction-01,negation-01 \
  --attribution river --license CC-BY-4.0
```

The preview prints a review token bound to the source manifest, selection,
name, credit and license. If you listened to every take, consent to public
release and hold the necessary rights, repeat the same command with the
printed flags. Replace `TOKEN` with the value from your preview.

```sh
./derby publish personal --name river-v1 --ids correction-01,negation-01 \
  --attribution river --license CC-BY-4.0 \
  --reviewed TOKEN --consent --accept-rights --write
./derby suites --community-only
./derby race --simulate --suite river-v1
```

Derby rewrites the WAV containers without recording metadata and renumbers
the selected clips. The new `community/river-v1/` directory contains only
those WAVs, `manifest.json`, its SHA-256 lock and `contribution.json` with
your public handle, license, attestations and manifest hash. The handle and
license also appear in the pinned manifest. The command does not stage,
commit, upload or play the files.

## Submit and reuse

Review the new directory once more before sharing. If you decide to submit
a PR, stage only this new directory and inspect the staged file list before
committing. Never include the source takes, settings, keys, results, unrelated
files or private logs. Submitting a PR makes the contribution available to
others before merge. Automated checks can validate the files and declarations.
Human reviewers still need to check the recordings.

Once two distinct contributions exist, combine them into a local multi-speaker
suite. The names below are examples. Use names from `./derby suites`.

```sh
./derby compose --name community-v1 river-v1 meadow-v1
./derby race --simulate --suite community-v1
```

Keep each contributor's credit and terms with the audio. Check permissions
before [live playback](NATIVE.md), especially when an app uses a cloud service.
Live use requires the separate `--allow-human-audio` flag.
