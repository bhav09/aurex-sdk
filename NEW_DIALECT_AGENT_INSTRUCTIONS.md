# Add a New Provider to Aurex (Instructions for AI Coding Agents)

Copy this file to your coding agent when you want Aurex to understand a new LLM provider or a private company gateway.
**You do not write adapter code. You add one JSON entry.** It takes about 10 minutes.

## What a "dialect" is

Every provider sends and receives JSON. A **dialect** is a short description of *where* things sit in that JSON:
the model name, the messages, the tools, and the token counts in the reply.
Aurex reads the description and does the rest (cost, caps, loop checks, cache checks).

Almost every provider already matches one of these built-in dialects. Check first:

```bash
aurex dialects
```

| Dialect id | Used by |
| --- | --- |
| `openai_chat` | OpenAI, Groq, Together, Fireworks, OpenRouter, NVIDIA NIM, watsonx, vLLM, Azure OpenAI, most gateways |
| `openai_responses` | OpenAI Responses API |
| `anthropic_messages` | Anthropic, Claude on proxies |
| `gemini_generate_content` | Google Gemini |
| `bedrock_converse` | AWS Bedrock Converse |
| `ollama_chat` | Ollama |
| `generic_messages` | Automatic fallback for any JSON that looks like chat messages |

If your provider is OpenAI-compatible, **you need to do nothing**. Turn on `AurexConfig(universal_transport=True)` and it works.

## Step 1: Capture one real request and one real reply

Save a request body and a reply body (remove secrets). Note the URL path, for example `/acme/v2/chat`.

## Step 2: Write the dialect entry

Create `my_dialects.json`:

```json
{
  "dialects": [
    {
      "id": "acme_llm",
      "path_regex": "/acme/v2/chat$",
      "body_keys": ["turns"],
      "mutable": false,
      "request": {
        "model": "engine",
        "format": "messages",
        "messages": "turns",
        "system": "preamble",
        "tools": "functions",
        "stream": "stream"
      },
      "response": {
        "input_tokens": ["meta.tokens_in"],
        "output_tokens": ["meta.tokens_out"],
        "text": ["answer"],
        "finish_reason": ["meta.stop"],
        "tool_names": ["calls.*.name"]
      }
    }
  ],
  "sdk_user_agents": []
}
```

Field guide (all paths use dots; `*` means "every item in this list"):

| Field | Meaning |
| --- | --- |
| `id` | A unique name. |
| `path_regex` | Matches the URL path. Keep it as specific as you can. |
| `body_keys` | Keys that must exist in the request body. Stops false matches. |
| `mutable` | `true` lets Aurex rewrite the request (sort tool keys, downgrade model, clamp thinking). Use `true` only if the body is OpenAI-shaped or Anthropic-shaped. When unsure, use `false` (Aurex still checks and logs). |
| `request.format` | `messages` (list with `role` and `content`), `gemini_contents`, or `responses_input`. |
| `request.model` / `model_from_path` | Where the model name is: a body key, or a regex group on the URL path. |
| `response.*` | A list of paths. The first path that has a value wins. |

## Step 3: Load it

No code change in your app. Set one environment variable:

```bash
export AUREX_DIALECTS_FILE=/path/to/my_dialects.json
```

Or in Python at startup: `from aurex_sdk.dialects import register_dialect; register_dialect({...})`
Or in Node: `import { registerDialect } from "aurex-sdk/dialects"` (same JSON).

## Step 4: Prove it works

Run this and check that the input and output token numbers match your captured reply:

```python
import json
from aurex_sdk.dialects import detect_dialect, normalize_request, parse_response, register_dialect

register_dialect(json.load(open("my_dialects.json"))["dialects"][0])
body = json.load(open("captured_request.json"))
spec = detect_dialect("/acme/v2/chat", body)
assert spec and spec["id"] == "acme_llm"
print(normalize_request(spec, "/acme/v2/chat", body))
print(parse_response(spec, json.load(open("captured_reply.json"))))
```

## Step 5 (only when contributing it to Aurex itself)

1. Add the entry to `sdk/python/aurex_sdk/dialects.json`. This file is the single source of truth.
2. Run `cd sdk/node && npm run sync-dialects` (copies it into the Node SDK so both always match).
3. Add one case to `CASES` in `sdk/python/tests/test_07_universal_transport.py` and the same case in `sdk/node/tests/universal_transport.test.ts`.
4. Run `bash .agent/skills/aurex-smoke-test/scripts/run_smoke.sh`.

## Rules

- Never invent fields. Copy paths from a real captured reply.
- Do not add a per-vendor Python or TypeScript class. Data only.
- Streaming replies are read from `data: {...}` lines using the same `response` paths.
- If a path is missing, Aurex still works: tokens show as 0 and the call is guarded and logged.
