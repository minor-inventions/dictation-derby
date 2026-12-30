# Reproducible background noise · noise-v1

Use a clean [personal recording session](RECORD.md) or an
[imported human suite](HUMAN.md) to measure how the same app handles
added interference. Keep the source private. Check that you have permission
to create derivatives and retain the source attribution and license.

## Make a noisy copy

For a personal development session in `results/personal`, run the following.

```sh
./derby noise results/personal --output results/rumble-12 --kind rumble --snr-db 12 --seed 37
./derby race --simulate --suite personal --human-dir results/rumble-12 -o results/rehearsal-noise.json
./derby report results/rehearsal-noise.json --human-dir results/rumble-12
```

The generator reads local WAVs without recording, playing or downloading
audio. Choose a fresh output directory under `results/` or outside the
checkout. Derby rejects destinations inside the source, existing outputs
and attempts to add noise to a variant. Each copy has its own manifest hash.
Keep both directories and their raw reports for later comparisons.

- `--kind white` (default) adds broadband noise. `--kind rumble` applies a
  one-pole low-pass filter with a cutoff near 100 Hz. Both are synthetic.
- `--snr-db` accepts an integer from 0 through 40. At 0 dB the signal and
  added noise have equal RMS levels. At 20 dB the signal has ten times
  the RMS amplitude of the added noise.
- `--seed` accepts 0 through 4294967295 and defaults to 0. Use the same
  seed and kind to vary the level of the same noise across experiments.
  A second seed gives another noise realization for the same speakers.

## Compare against the clean run

For an imported suite, use `--suite human-v1 --human-dir DIR`. For personal
sessions, use `--suite personal` or `--suite personal-holdout` with the
matching directory. Simulations check the schedule only. Live runs require
[supervised setup](NATIVE.md), permission for every receiving app and
provider, and `--allow-human-audio` on both clean and noisy runs.

Use the same build, settings, pacing, app order and rounds. For example,
after collecting one single-app report per condition, run the following.

```sh
./derby compare results/clean.json results/noisy.json \
  --human-dir results/personal --noise-dir results/rumble-12
```

The clean report goes first. The explicit noise comparison reconstructs
each variant and verifies its WAV digest and metadata against the clean
source. Ordinary build comparisons still require identical manifests.
Keep development and held-out scenarios separate. More noise conditions
do not increase the number of independent speakers.

## How Derby mixes clips

The SHAKE256 stream for each clip uses the ASCII string
`noise-v1/SEED/CLIP-ID`. Its bytes form signed little-endian 16-bit
samples. Derby filters rumble before centering the noise and scaling it
against the full clip, including pauses. The original signal may already
include other sounds. This ratio describes only the added interference.

A shared gain of at most one attenuates both components when needed to
keep the PCM16 peak at or below 30,000. The private manifest records this
per-clip `mix_gain`, plus a common `condition` with the generator version,
clean manifest digest, noise kind, SNR and seed. Clips keep their original
sample rate, frame count, order, intended text, speaker groups and scenario
metadata. Derby rejects silence or a quantized SNR more than 0.25 dB from
the requested level. Attenuation can affect microphone processing, so
review gain differences before attributing changes to background noise.
