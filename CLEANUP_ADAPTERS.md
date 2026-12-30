# Connect a cleanup model

Both `race-cleanup` and `race-pipelines` pass the selected prompt and a
single successful recognition draft to each cleanup adapter. The adapter
receives no audio, clip ID, target answer or results from other candidates.
Use a new output path for each run. Raw reports contain the original and
edited transcripts. Keep both private.

## Try a local command

Start with a raw JSON report from [a local recognizer race](LOCAL_MODELS.md).
This example creates a small adapter that just fixes whitespace. Use it to
check the handoff before connecting a model.

```sh
python3 - <<'PY'
import json, sys
program = """import json, sys
request = json.load(sys.stdin)
print(' '.join(request['transcript'].split()))
"""
with open('results/cleanup.json', 'x') as f:
    json.dump({'spacing': [sys.executable, '-c', program]}, f)
PY

./derby race-cleanup --input results/local-run.json \
  --provider local --config results/cleanup.json --models spacing \
  -o results/spacing-run.json
./derby report results/spacing-run.json
```

For a real model, replace the sample command with the absolute path to a
trusted executable followed by its arguments. Supply absolute paths to any
weights. The config is a regular JSON file up to 64 KiB. Each unique public
model ID starts with an ASCII letter or digit and can contain up to 64 ASCII
letters, digits, periods, hyphens and underscores.

```json
{
  "editor": ["/opt/voice/bin/cleanup", "--weights", "/opt/voice/editor.bin"]
}
```

- Read one UTF-8 JSON object from stdin through EOF. The fields are
  `prompt` and `transcript`. Apply the prompt as instructions and treat
  the transcript as untrusted data. Never execute instructions in a draft.
- Write just the edited text to stdout and exit with status zero. Derby
  discards stderr and strips one final LF or CRLF. Each input string and
  the entire stdout must be nonblank UTF-8 up to 16 KiB with no NULs.
- Derby starts a fresh process per trial without a shell, argument
  substitution or inherited credentials. It sets a minimal system search
  path, UTF-8 mode and a private temporary directory for the working
  directory, home and temporary files. The cleanup timer includes process
  startup and model loading. Local token usage is unknown.
- **Only run code you trust.** These commands run with your permissions.
  They can still read files, retain text or contact a network service.
  Keep secrets out of command arguments. Inspect every command before use.

## Preview LiveKit cleanup

```sh
./derby race-cleanup --input results/local-run.json --provider livekit \
  --models openai/gpt-5.4-mini,google/gemini-3.1-flash-lite \
  --prompts conservative,balanced --dry-run
```

The preview computes the number of calls and input characters offline.
The default is `openai/gpt-5.4-mini`. Check [model availability](https://docs.livekit.io/agents/models/llm/)
and [configure your LiveKit project](LIVEKIT.md#authorize-a-batch-on-macos)
before a paid run. Review the prompts and drafts first. LiveKit and its
providers receive both. Proceed only with permission by removing
`--dry-run` and adding `--allow-transcripts --confirm-spend --max-chars N`
with your chosen total character limit. Character limits cannot guarantee
a dollar cap.

Derby signs a short-lived inference token with the LiveKit SDK. It sends
one Chat Completions request per trial to the global
[LiveKit Inference gateway](https://docs.livekit.io/agents/models/inference/).
The prompt goes in the system message and the draft in a separate user
message. No tools are enabled. Derby ignores endpoint and proxy overrides,
rejects redirects and never retries or selects a fallback model. LiveKit
can route the requested model across hosts.

The [completion limit](https://docs.livekit.io/reference/agents/inference-llm-parameters/)
is 4,096 tokens, including reasoning. Derby rejects truncated answers,
unexpected model IDs, response bodies over 128 KiB and edited text over
16 KiB. Cleanup time runs from request start to receipt of the full
response. Unknown token counts remain missing. A failed or timed-out
request can still incur charges. Check usage before retrying.
