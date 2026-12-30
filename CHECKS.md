# Regression checks · Derby 0.10

Use `./derby check` when a regression should block a release. It rescores
two raw reports locally against the same corpus and scorer. It never
launches an adapter, reads credentials, starts playback or contacts a
provider. [Compare](COMPARE.md) remains available for exploring differences
without enforcing a policy.

## Save a known-good run

Start with a complete, successful [app race](NATIVE.md),
[model race](MODELS.md), [pipeline race](PIPELINES.md) or offline
observation. Keep the original corpus on disk. For example, run the
same developer suite before and after a change to Morse, following
the normal supervised desktop procedure. With those reports in hand:

```sh
./derby baseline save morse-stable results/before.json
./derby baseline list
./derby check results/after.json --against morse-stable --html results/check.html
./derby history morse-stable --html results/history.html
```

For a multi-entry report choose the exact display name with `--app` on
save and `--candidate-app` on check. Pass `--human-dir DIR` to both for
a custom human corpus. Inputs must match on protocol, manifest, mode,
round count and warmup. Check warnings about build, hardware, network,
provider and settings differences before attributing a change to code.

You can also check two entries from one run or two files directly. This
works without a baseline store and leaves no history.

```sh
./derby check results/local-run.json --against-file results/local-run.json \
  --baseline-app baseline --candidate-app candidate --json
```

## Choose the criteria before testing

The CLI reads `derby.yaml` in the current working directory. Use
`--policy FILE` to choose another file. If the default file is absent,
Derby uses the same limits as this [starter policy](derby.yaml).

```yaml
thresholds:
  max_wer_increase_pp: 0.5
  max_latency_increase_percent: 10
  max_new_critical_errors: 0
  min_completion_percent: 100
  min_groups: 5
```

An explicit policy replaces the defaults. Only `min_groups` defaults to
five when omitted. Include at least one quality or completion rule. Derby
reads a small YAML subset with one `thresholds` block, uniformly
space-indented keys, plain nonnegative decimals and optional comments.
Duplicate or unknown keys, invalid ranges, tags and aliases are errors.
Equality with a limit passes.

| Rule | Meaning |
| --- | --- |
| `max_wer_increase_pp` | Maximum rise in target word error rate in percentage points. A change from 4% to 4.5% is a rise of 0.5 points. |
| `max_exact_drop_pp` | Maximum drop in exact target matches in percentage points, including punctuation and spacing. |
| `max_sendable_drop_pp` | Maximum drop in the share of drafts judged sendable, in percentage points. Requires [blind judgments](STUDY.md#blind-review) on both inputs. |
| `max_latency_increase_percent` | Maximum relative increase in median latency. With a 400 ms baseline and a 10% limit, 440 ms passes. |
| `max_new_critical_errors` | Maximum number of newly affected trials. A recovered detail on another clip cannot cancel a regression. |
| `min_completion_percent` | Minimum percentage of scheduled candidate trials that succeeded. |
| `min_groups` | Minimum independent groups. Repeating the same recordings adds observations within a group. |

Use integer counts for groups and critical errors. Exact, sendable and
completion limits range from 0 to 100. Groups start at one. The other
limits are capped at one million.

**Critical errors** include a checked detail going from match to mismatch
or a paired blind judgment becoming critical. Both signals on the same
clip and round count once. Automated checks cover selected details only.
An ambiguous check needs paired blind review. If just one side has
judgments, review the other before relying on the critical count. Where
evidence is unresolved, a positive count is a lower bound. A dash means
the measurement is unavailable. For speech without annotated details,
collect judgments or explicitly choose a policy limited to other metrics.

**Latency** uses the lower median of native stop-to-final waits, model
elapsed times or per-trial sums of recognition and cleanup times. A file
recognizer and a real-time stream have different clocks. Pipeline comparisons
also require the same run kind and providers for timing. Zero baseline
latency cannot establish a relative increase. Omit the latency rule in
an offline-text policy.

**Sample size** follows the [paired study](STUDY.md#paired-uncertainty).
Derby counts clips for bundled v1 and developer suites, speakers for human
speech and voices for generated speech and detail-v1. A personal benchmark
has one speaker. Set `min_groups: 1` explicitly for a personal check and
interpret it only for that speaker. The limits apply to the observed
sample. A pass does not establish statistical significance or a minimum
absolute quality level.

## Act on the result

| Exit | Result | Interpretation |
| --- | --- | --- |
| 0 | Pass | All configured limits met with sufficient evidence. |
| 1 | Fail | At least one measured limit was breached. |
| 2 | Invalid | Fix an input, selection, policy, store or output error. |
| 3 | Inconclusive | A required measure or enough independent evidence is missing. |

Scripted fixtures and simulations never pass and cannot be saved as
baselines. Incomplete runs suppress paired quality changes, even when
another entry caused the failure. A candidate below the completion
threshold fails. Other incomplete runs are inconclusive. For complete
runs below the group minimum, the overall decision is inconclusive and
individual breaches remain visible. Otherwise a known breach takes
precedence over an unresolved metric. Every nonzero result blocks CI.

Use `--json` for `derby-check-v1`, including input hashes, selected names,
thresholds, metric levels, deltas, reasons, warnings and all flagged cases.
Each case identifies the clip and round. A case can merit inspection even
when the aggregate rule passes. Terminal output shows the first eight.
Add `--html FILE` for a separate offline report. Use fresh paths.

## Retry only the affected trials

Use the same check arguments with `rerun`. Omit the provider to inspect
the plan. With the [local recognizer example](LOCAL_MODELS.md), retry
only candidate errors, timeouts and missing observations as follows.

```sh
./derby rerun results/after.json --against stable \
  --candidate-app candidate --only failures \
  --provider local --config results/models.json -o results/retry.json
```

Choose `--only regressions` for lost exact matches, new critical errors,
lost sendability, increased word errors and individual slow trials when
the latency rule failed. Use `--only review` for unresolved cases or omit
the filter to include every flag. Desktop and offline-text checks give
a manual review plan. Keep desktop races supervised.

- Recognition retries use the original WAV and original timeout. Each
  selected round counts toward the audio budget. Human-v1 audio requires
  `--allow-human-audio`.
- Cleanup retries reuse the original recognition draft. For a custom
  prompt, supply the original `--prompt-file NAME=FILE`. The digest must
  match. If recognition itself failed, select the raw recognizer and
  diagnose that stage first or repeat the full race.
- The provider must match the selected stage. Local programs require an
  explicit trusted config. Inspect the commands and verify the model build
  before use. Reports cannot supply executable paths.
- LiveKit defaults to preview. Recognition needs `--confirm-spend` and
  `--max-audio-seconds N`. Cleanup needs `--confirm-spend`,
  `--allow-transcripts` and `--max-chars N`. Calls may incur charges.
  Use `--dry-run` to check the plan without credentials or calls.

The private `derby-rerun-v1` file contains new observations, original case
references and per-clip scores. Exit 0 means the retry completed or was
previewed, 1 means an adapter failed, 2 means invalid setup and 130 means
cancellation. A retry cannot overwrite the original, enter check history
or serve as release evidence. Run the full suite again to reassess.

## Store and share results

A named baseline is an immutable snapshot of the entire raw report
and selected entry, including private text. Keep it local. Save a fresh
name for each accepted baseline. Hashes detect changes but cannot
authenticate an untrusted run. Use `--store DIR` consistently to override
the default ignored `results/checks` directory.

Each check against a named baseline records a UTC timestamp, verdict,
numeric measurements and hashes of the baseline, candidate, selection
and policy. Use `--no-history` to skip recording. Run `./derby history NAME`
with `--json` for chronological data or `--html FILE` for offline charts.
Check the policy and selection IDs before comparing rows. Gaps indicate
unavailable measurements.

Check reports omit transcript and reference text. App labels remain
visible, and JSON includes clip IDs. Review them before sharing. Raw race
files, snapshots, judgments and retries belong in private storage.

## GitHub Actions

Use the [composite action](action.yml) in an existing job with Python
3.9+ and both raw reports available on the runner. Replace the placeholder
with a reviewed Derby commit that includes the action.

```yaml
- name: Check dictation quality
  id: derby
  uses: minor-inventions/dictation-derby@REVIEWED_COMMIT_SHA
  with:
    baseline: results/stable.json
    candidate: results/next.json
    policy: derby.yaml
    baseline-app: baseline
    candidate-app: candidate
```

Omit the app selectors for single-entry reports. Pass `human-dir` for
a matching private human-v1 directory. Named corpora must be available in
the Derby checkout. The action requires a policy file, emits a
`decision` output and writes the verdict to the step summary. Only a pass
succeeds. No cloud key, desktop, report upload or persistent store is
needed for scoring. Keep the baseline, policy and runner under trusted
control. Use synthetic data for public CI and keep sensitive reports
off untrusted pull request runners.
