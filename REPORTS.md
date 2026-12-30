# Raw report format · Derby 0.2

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
| `protocol` | `v1` for the six clips or `detail-v1` for the 24 contrast clips |
| `manifest` | SHA-256 of the corresponding frozen manifest, in lowercase hex |
| `platform` | Nonblank string identifying the host used for the run |
| `mode` | One mode from the table below for the entire report |
| `reports` | Nonempty array of entries, each containing `app` and `trials` |
| `app` | Object with a distinct nonblank `name`. Optional `version` and `processing` must be nonblank strings when supplied |
| `trials` | Array in manifest order. Only a trailing suffix can be missing |
| `trials[].id` | Corresponding manifest clip ID |
| `trials[].status` | `ok`, `error` or `timeout` |
| `trials[].text` | Nonblank string on success. Omit text on failures |

## Timing and review

| Mode | Corpus | Required on success | Timed editing |
| --- | --- | --- | --- |
| `fixture-launch` | v1 | `wait_ms` | Demo only |
| `live-stop-request` | v1 | `wait_ms` | Yes |
| `native-key-event` | v1 | `first_ms`, `wait_ms` | Yes |
| `native-simulation` | v1 | `first_ms`, `wait_ms` | No |
| `offline-text` | Both | Timing ignored | No |

Timing fields for observed trials are numbers from 0 through 10,000 ms,
the v1 observation deadline. First text cannot follow the final revision.
Keep all modes separate. Only compare runs with the same corpus and scorer.

Review validates every adapter before opening Tk. It requires every clip
to have succeeded and recomputes edits from the observed text. Supplied
summaries and edit counts cannot change the result. The reviewed file
retains the raw input fields, including any commands or private metadata.

See the [offline v1 example](DIAGNOSTICS.md#offline-text-import) and
[detail-v1 example](DETAILS.md#run-your-pipeline) for adapter output.
