# Local human speech · human-v1

A human-v1 suite is a local selection of recordings with intended final text.
Only compare runs with the same manifest digest. A new recording, reference,
speaker grouping or ordering can change that digest.

## Import your own recordings

Use recordings you have permission to process. Keep the inputs outside the
checkout. The importer reads a JSON array and adjacent WAVs without network
access. For example, save the following as `cases.json` alongside two recordings.

```json
[
  {"audio":"draft.wav", "target":"Can you send the draft by Friday?", "speaker":"a", "category":"work-chat"},
  {"audio":"change.wav", "target":"Meet me on Tuesday.", "speaker":"b", "category":"correction"}
]
```

- Supply one to 256 cases in the order to test. Use a stable label for each
  speaker across the whole set. Repeated takes from one speaker belong to the
  same group for uncertainty estimates. Include each clip once and use the
  runner's repeats option for reruns.
- `target` is what should be inserted after resolving spoken corrections and
  formatting, up to 10,000 characters. Use a nonblank string for `speaker`.
  Use lowercase ASCII letters, digits and single separating hyphens for
  `category` (maximum 48 characters). Categories can appear in shared scores.
- Each `audio` must be a filename next to the JSON, with no paths or symlinks.
  Use mono PCM16 WAV, 8–48 kHz, up to 120 seconds per clip and 300 MiB
  combined after conversion. Check the recordings for silence, wrong
  references and duplicates before importing.

Pass `--accept-rights` only after verifying consent and rights for your use.
From the Derby checkout, run these commands with the input path adjusted.

```sh
./derby import-human /path/to/cases.json --accept-rights
./derby run --simulate --suite human-v1
./derby report
```

Simulation checks the pipeline without sending audio to an app. For a
[supervised run](NATIVE.md#guided-setup), verify that every app and any cloud
provider it uses may receive these recordings. Select only those apps.
The separate `--allow-human-audio` flag enables live playback.

```sh
./derby run --suite human-v1 --allow-human-audio
```

The default destination is `results/human-v1`. To keep multiple suites, import
with `--output DIR` and pass `--human-dir DIR` to run and report. Choose a new
directory under `results/` or outside the checkout. Existing directories
are never replaced.

## Local evidence and privacy

The importer copies the samples into plain WAV containers without source
metadata and assigns clip and speaker IDs in order of first appearance.
It retains the target, category and grouping. Voices and text can identify
people even after relabeling. Keep the directory, raw reports and original
recordings private. Don't commit them.

The generated `manifest.json` records each audio file's SHA-256. Keep the
reported manifest SHA-256 independently of the local `manifest.sha256` file.
These digests identify the bytes used in a comparison. They cannot verify
consent, authenticity or the quality of the reference text.

## LibriSpeech read-speech sample

To try human speech without making your own recordings, download the
[LibriSpeech test-clean archive from OpenSLR](https://www.openslr.org/12/)
separately. Choose `test-clean.tar.gz` (330.6 MiB). The importer verifies the
[archive SHA-256](https://github.com/pytorch/audio/blob/main/src/torchaudio/datasets/librispeech.py)
`39fde525e59672dc6d1551919b1478f724438a95aa55f874b576be21967e6c23`
before scanning the tar stream. It never extracts archive paths. Only the
selected FLACs are decoded, using macOS afconvert or FFmpeg if afconvert
is unavailable.

```sh
./derby import-human /path/to/test-clean.tar.gz --librispeech --accept-rights --output results/librispeech
./derby run --simulate --suite human-v1 --human-dir results/librispeech
./derby report --human-dir results/librispeech
```

This sample covers 12 people reading English audiobooks. Keep it separate
from spontaneous dictation, formatting and developer tasks. In archive
transcript order, Derby takes the first eligible utterance for each of the
first 12 eligible speakers. A case has 5–12 words and starts with I, we, he,
she, it, you, they, the or this. Selected audio runs in archive audio order.
The original uppercase transcripts lack punctuation. Derby lowercases them,
capitalizes the first letter and standalone “I”, and adds a period. These
are mechanical scoring targets. Proper names, sentence boundaries and
punctuation can differ from a perfectly acceptable rendering. Inspect word
errors alongside exact matches.

**Attribution for this selection.** [LibriSpeech ASR corpus, SLR12](https://www.openslr.org/12/),
Vassil Panayotov, Guoguo Chen, Daniel Povey and Sanjeev Khudanpur,
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), derived from
LibriVox recordings. Derby selects a subset, converts FLAC to PCM16 WAV
and normalizes the targets as described above. The manifest retains each
public utterance ID in `source_id`. Keep attribution, license, source and
changes with shared material. Derby's MIT license applies separately.

## Expanded read speech

With the same pinned [LibriSpeech test-clean archive](https://www.openslr.org/12/),
you can prepare a development set of 60 clips from 30 speakers and a
holdout of 20 clips from 10 other speakers. The original 12-speaker
import remains available without `--split`.

```sh
./derby import-human /path/to/test-clean.tar.gz --librispeech --split dev --accept-rights --output results/read-dev
./derby import-human /path/to/test-clean.tar.gz --librispeech --split holdout --accept-rights --output results/read-holdout
./derby race --simulate --suite human-v1 --human-dir results/read-dev
./derby report --human-dir results/read-dev
```

Derby's `read-v1` selection uses the first 30 speakers in archive
transcript order for development and the final 10 for evaluation. All
12 speakers in the original small sample are in development. For each
speaker Derby takes the first 5–12 word and first 15–30 word utterance,
without a first-word filter. Audio order, target normalization, attribution,
conversion and CC BY 4.0 licensing are as above. These partitions are
local to Derby within the public test-clean split. A held-out speaker
here may have been encountered by a model before. Keep each speaker's
two observations together in uncertainty estimates. These are audiobook
readings and do not establish accent coverage or spontaneous speech quality.

## Optional Voice Arena import

The [Voice Arena Dictation Dataset](https://huggingface.co/datasets/VoiceArena/Dictation_Dataset)
lists [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/).
Check attribution and noncommercial restrictions before use. Obtain separate
permission from the rights holder for uses outside the license. Derby's
MIT license does not cover those recordings or references.

The importer accepts only the original, local
[pinned test Parquet file](https://huggingface.co/datasets/VoiceArena/Dictation_Dataset/blob/ab671bb28d33defac2955fda2a588e75599a368b/data/test-00000-of-00001.parquet)
at revision `ab671bb28d33defac2955fda2a588e75599a368b`. Its SHA-256 is
`0b13f09bc5f5a326df0a7b002159b627ddcba37af0f19bbc413934c3a0bbfe80`.
Download it separately if permitted. No dataset loader or remote code is used.

Only this optional import needs PyArrow and SoundFile. For example, using
Python 3.12 and a local virtual environment, run the following after
reviewing the terms. Change the path to the downloaded Parquet file.

```sh
python3.12 -m venv .tools/human
.tools/human/bin/python -m pip install --only-binary=:all: pyarrow==27.0.0 soundfile==0.14.0
.tools/human/bin/python derby import-human /path/to/test-00000-of-00001.parquet \
  --voice-arena --accept-rights --output results/voice-arena
./derby run --simulate --suite human-v1 --human-dir results/voice-arena
./derby report --human-dir results/voice-arena
```

This import uses all 151 rows in file order, decodes FLAC into PCM16 WAV,
uses `intended_text` for the target, relabels `speaker_id`, and changes
underscores in `domain` to hyphens. It omits age, gender, location and
verbatim transcripts. Retain source attribution, license and changes if
sharing permitted results. The [Voice Arena leaderboard](https://voicearena.com/dictation-bench)
reports 150 public scored cases. Derby uses its own scoring method and
does not reproduce that leaderboard or guess which row to exclude.
