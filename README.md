<p align="left">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./docs/assets/logo-white.png">
    <source media="(prefers-color-scheme: light)" srcset="./docs/assets/logo-dark.png">
    <img alt="Aurex SDK Logo" src="./docs/assets/logo-dark.png" width="56">
  </picture>
</p>

# Aurex SDK — Stop AI Token Waste Before, During, and After Every Call

[![PyPI](https://img.shields.io/pypi/v/aurex-sdk.svg)](https://pypi.org/project/aurex-sdk/)
[![Python](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://pypi.org/project/aurex-sdk/)
[![Node.js](https://img.shields.io/badge/node-%3E%3D18-green.svg)](./sdk/node)
[![License: MIT](https://img.shields.io/badge/license-MIT-teal.svg)](./LICENSE)

**Aurex (`aurex-sdk`) is an open-source Python and Node.js guardrail that protects your LLM bill inside your own app.** Because it runs directly in memory (`<0.1 ms` overhead) instead of routing traffic through a third-party proxy, it adds **zero network latency** and **zero raw prompts ever leave your servers**.

> **Docs & AI Coding Agents:** Browse the interactive docs & issue breakdown at [**bhav09.github.io/aurex-sdk**](https://bhav09.github.io/aurex-sdk/), or point Claude Code, Cursor, Antigravity, Copilot, or Codex to [`llms.txt`](./llms.txt) and [`AGENTS.md`](./AGENTS.md) for instant drop-in setup.

## What Problem Are Teams Facing?

Most engineering teams only discover runaway AI spend weeks later on their monthly cloud invoice:

- **Quiet prompt-cache & `200k` price traps:** Changing a single timestamp at the top of a system prompt wipes out 50%–90% prompt-cache discounts—and crossing `200,000` input tokens on Claude or Gemini suddenly **doubles the price of the entire request**.
- **No per-task kill switch while agents run:** Cloud budget alerts arrive hours late. Meanwhile, a stuck tool loop, 20,000 hidden "thinking" tokens billed at output rates, or nested `429` retries can drain budget in minutes.
- **Paying full price for broken `HTTP 200` replies:** Models regularly return `200 OK` with empty text or repeated whitespace/JSON loops—charging full price while leaving the user's task unfinished.

## Why Aurex?

Dashboards only show you yesterday's token spike after the money is spent, and proxy gateways force you to route sensitive prompts and API keys through an external server. Aurex sits inside your process to prevent real upstream failure modes developers hit every day:

- **Hidden reasoning tokens exhausting `max_output_tokens` and returning empty or hung `HTTP 200` replies:** Reported in [googleapis/python-genai#782](https://github.com/googleapis/python-genai/issues/782) and [openai/codex#60294](https://github.com/openai/codex/issues/60294).
- **Long-session prompt caches collapsing & missing live cloud spend cutoffs:** Reported in [anthropics/claude-code#91151](https://github.com/anthropics/claude-code/issues/91151) and [`r/googlecloud` (`\$0.56` to `\$34,315` Gemini bill in minutes)](https://www.reddit.com/r/googlecloud/comments/1jz43y6/056_to_34315_in_minutes_google_gemini_api_just/).

*(See all 23 tracked frontier-lab GitHub issues and Reddit threads in [`docs/README.md`](./docs/README.md).)*

## What Does Aurex Solve?

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./docs/assets/architecture-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="./docs/assets/architecture-light.svg">
    <img alt="Aurex SDK In-Process Architecture" src="./docs/assets/architecture-light.svg" width="100%">
  </picture>
</p>

Aurex hooks into your existing OpenAI, Anthropic, Google Gemini, Groq, Together, LiteLLM, Hugging Face, and Ollama clients with zero code rewrites (and any other provider through the [universal transport](#works-with-any-ai-provider)) across three stages:

1. **Before the Call (Prefix & `200k` Cliff Shield):** Keeps prompt caches warm by sorting JSON keys deterministically, pinpoints the exact character index breaking your cache, flags `>5 min` idle cache-expiry gaps, and warns before crossing the `200k` 2x price cliff.
2. **During the Call (Live Spend & Loop Circuit Breaker):** Enforces per-session and per-minute dollar caps (shared across pods via optional Redis), clamps hidden thinking budgets, logs aborted streams, stops duplicate retries, and raises `AurexBlocked` when an agent loops.
3. **After the Call + CI (Outcome Cost & PR Gate):** Flags empty or looped `HTTP 200` replies as wasted spend, pairs spend with `mark_success()` to measure true **cost per completed task**, and posts cost regression diffs on Pull Requests.

## How to Use It

### Step 1: Install

```bash
# Python
pip install aurex-sdk

# Node.js / TypeScript
npm install aurex-sdk
```

*(Optional multi-worker Redis & OpenTelemetry support: `pip install "aurex-sdk[redis,otel]"` or `npm install ioredis @opentelemetry/api`.)*

### Step 2: Initialize Once at App Startup

**Python**
```python
from aurex_sdk import AurexAuditor, AurexBlocked, AurexConfig, patch_all
import openai

auditor = AurexAuditor(
    AurexConfig(
        budget_guard={"max_cost_per_session": 1.50, "max_thinking_tokens": 4096, "on_budget_exceeded": "throw"},
        enable_loop_guard=True,
    )
)
patch_all(auditor)

client = openai.OpenAI()
try:
    resp = client.chat.completions.create(
        model="gpt-4o",
        messages=[{"role": "user", "content": "Summarize support ticket #42."}],
        workflow_id="ticket-42",
    )
    auditor.mark_success("ticket-42")
except AurexBlocked as err:
    print("Circuit breaker stopped session:", err.reason)
finally:
    auditor.flush()
```

**Node.js / TypeScript**
```typescript
import { AurexAuditor, AurexBlocked } from "aurex-sdk";
import OpenAI from "openai";

const auditor = AurexAuditor.getInstance({
  budgetGuard: { maxCostPerSession: 1.5, maxThinkingTokens: 4096, onBudgetExceeded: "throw" },
  enableLoopGuard: true,
});
await auditor.patchAll();
auditor.instrument(OpenAI); // Needed only in Next.js / Vite bundlers

const client = new OpenAI();
try {
  const resp = await client.chat.completions.create({
    model: "gpt-4o",
    messages: [{ role: "user", content: "Summarize support ticket #42." }],
    workflowId: "ticket-42",
  } as any);
  auditor.markSuccess("ticket-42");
} catch (err) {
  if (err instanceof AurexBlocked) console.error("Circuit breaker stopped session:", err.reason);
} finally {
  await auditor.flushAndWait();
}
```

*(Zero-code option: run `aurex install-hook` once and start your app with `AUREX_ENABLED=1`.)*

### Step 3: Audit Locally & Gate Pull Requests in CI

```bash
aurex audit
aurex ci --ledger .aurex/ledger.jsonl --baseline main_ledger.jsonl --github-comment --fail-on-regression
```

## Works With Any AI Provider

Aurex does not need a special wrapper per provider. There are two ways in, and you can use both:

| Your situation | What to do | Why it works |
| --- | --- | --- |
| You use an official client (OpenAI, Anthropic, Google, LiteLLM, Ollama, Hugging Face) | `patch_all(auditor)` | Aurex patches the client you already have. |
| You use raw HTTP, a community wrapper, or a private company gateway | `AurexConfig(universal_transport=True)` (or `AUREX_UNIVERSAL=1`) | Aurex watches outgoing HTTP, recognises the request shape, and guards it. |

```python
auditor = AurexAuditor(AurexConfig(universal_transport=True, enable_loop_guard=True,
                                   budget_guard={"max_cost_per_session": 1.50, "on_budget_exceeded": "throw"}))
patch_all(auditor)   # now Groq, OpenRouter, NVIDIA NIM, watsonx, Bedrock, vLLM, your own gateway... all guarded
```

```typescript
const auditor = AurexAuditor.getInstance({ universalTransport: true, enableLoopGuard: true });
await auditor.patchAll();   // wraps global fetch
```

- **How does it know the provider's format?** A small data file, [`dialects.json`](./sdk/python/aurex_sdk/dialects.json), says where the model, messages, tools and token counts sit for each API family (OpenAI-style, Anthropic, Gemini, Bedrock, Ollama). Anything that looks like chat messages is handled automatically.
- **A provider with an odd format?** Add one JSON entry and set `AUREX_DIALECTS_FILE`. No code. Your coding agent can do it with [`NEW_DIALECT_AGENT_INSTRUCTIONS.md`](./NEW_DIALECT_AGENT_INSTRUCTIONS.md). Run `aurex dialects` to list what is built in.
- **Is anything counted twice?** No. Calls from SDKs Aurex already patches are skipped by the transport.
- **Safe by design:** if Aurex cannot read a request, it lets it through. Only a real block (`AurexBlocked`) can stop a call.

## Check Your Code Before You Ship (for people and coding agents)

```bash
aurex lint .
```

It reads your Python, TypeScript and JavaScript and points at four cost mistakes, each with a one-line fix:

| Rule | Mistake | Fix |
| --- | --- | --- |
| `AUREX001` | A time, uuid or random value inside a system prompt (breaks the cache every call) | Keep the system prompt fixed. Put the changing value at the end of the last user message. |
| `AUREX002` | `while True` retry loop around a model call with no limit | Add a max attempts number and turn on `enable_loop_guard`. |
| `AUREX003` | Model call with no `max_tokens` | Pass an output cap. |
| `AUREX004` | Code calls a model but Aurex is not set up | Add the two-line setup above. |

**For Claude Code, Cursor, Codex and Antigravity:** this repo ships an agent plugin ([`.claude-plugin/marketplace.json`](./.claude-plugin/marketplace.json) and [`plugins/aurex`](./plugins/aurex/skills/aurex-preflight/SKILL.md)). It tells your coding agent to run `aurex lint .` while it writes LLM code and to add Aurex in two lines. You can also just point any agent at [`llms.txt`](./llms.txt).

## Get an AI Cost Report on Every Pull Request

Add this file as `.github/workflows/aurex.yml`:

```yaml
name: Aurex
on: pull_request
permissions:
  contents: read
  pull-requests: write
jobs:
  aurex:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: bhav09/aurex-sdk@main
        with:
          paths: "src"                          # folders to lint
          ledger: ".aurex/ledger.jsonl"         # optional: written by your tests or evals
          baseline: ".aurex/baseline.jsonl"     # optional: ledger from main, to show cost change
          mode: warn                            # warn = comment only, block = fail the check
```

The bot posts one comment (and updates it on every push) with the lint results, the cost-per-task change against your baseline, and the audit trail.

## Audit Trail & Compliance

Aurex keeps prompts and replies on your servers and stores only SHA-256 hashes. Every time a guardrail stops a call, it writes a zero-cost "guard event" (reason code only, never prompt text).

```bash
aurex compliance --ledger .aurex/ledger.jsonl --out aurex-report.json
aurex compliance --ledger .aurex/ledger.jsonl --verify-chain <saved chain_head>   # proves nobody edited the log
```

Read [`COMPLIANCE.md`](./COMPLIANCE.md) for what this does and does not cover (Aurex is evidence and controls, not a certification) and [`SECURITY.md`](./SECURITY.md) to report a problem.

## Send Aurex Signals to Your Existing Dashboards

Set `AurexConfig(otel_export=True)` (Python) and install `pip install "aurex-sdk[otel]"`. Each call becomes an OpenTelemetry span named `llm_call` with the standard `gen_ai.system`, `gen_ai.request.model`, `gen_ai.usage.input_tokens` and `gen_ai.usage.output_tokens`, plus `aurex.cost_usd`, `aurex.cost_type`, `aurex.outcome` and `aurex.error_code`. Datadog, Grafana, Langfuse and Arize can read it with no changes.

## Real-World Testing & Open-Source Agent Benchmarks

Aurex has been benchmarked end-to-end across **six open-source agent frameworks** (**OpenHands**, **BrowserGym**, **tau-bench**, **terminal-bench**, **SWE-agent**, and **LangGraph**) spanning **Claude**, **GPT**, **Gemini**, **NVIDIA NIM (`Nemotron`)**, **LiteLLM**, and local **Ollama (`Llama`)**, plus **110+ automated Python, Node.js, and Backend tests**:

### Cross-Benchmark Evaluation Summary

*(Full write-up: [Agent Waste Scorecards](./docs/agent-waste-scorecards.md).)*

| Benchmark | Agent Archetype | Score | Hot-Path `p50` | Key Real-World Waste Caught & Prevented |
| :--- | :--- | :---: | :---: | :--- |
| **terminal-bench** | Linux Bash (`LiteLLM` + `Terminus2` / `MCPTerminus`) | **`8.9 / 10`** | **`0.080 ms`** | Blocked `336k`-token log dump pre-call (`+\$1.01` saved), clamped `16k -> 1k` thinking budget, bypassed `3x3` `tenacity` sleep (`1.8 ms`), caught `64/64` reasoning-starvation `HTTP 200` soft failures, and failed `aurex ci` (`+9,280%` regression). |
| **tau-bench** | Multi-Actor Retail (`LiteLLM` + 15 tools + User Sim) | **`8.8 / 10`** | `< 0.50 ms` | Isolated `-agent` vs `-user` `workflow_id` caches, clamped `8k -> 1k` thinking budget, thread-isolated concurrent session caps, and caught `48/48` empty reasoning-starvation calls (`aurex ci` `+3,516%`). |
| **OpenHands** | Coding Agent (`OpenAI` + `file_editor` tools) | **`8.7 / 10`** | `0.268 ms` | Kept reordered tool schemas cache-warm, pinpointed `system` timestamp break at char `590`, blocked `360k`-token cliff pre-call (`+\$1.08` saved), and caught aborted streams + grammar loops (`aurex ci` `+861%`). |
| **SWE-agent** | Repo Issue Solver (Coding + `str_replace_editor`) | **`8.6 / 10`** | `< 0.30 ms` | Allowed multi-file path & code discovery while halting stuck non-progressive tool loops before burning `1.5M–5M+` cumulative tokens on `40k–120k`-context trajectories. |
| **BrowserGym** | Multimodal Web (`OpenAI` + Vision PNG / DOM) | **`8.4 / 10`** | `0.558 ms` | Blocked `480k`-token unpruned DOM pre-call (`+\$1.44` saved where native callback only checked post-call), boosted cacheable prefix **`64.9x`**, and halted stuck disabled-button clicks in `0.109 ms`. |

- **Live End-to-End NVIDIA NIM Verification:** Completed **4/4 (`100%` solve rate)** live tasks across **OpenHands**, **BrowserGym** (`reward=1.0`), **tau-bench** (`Pass^1=1.0`), and **terminal-bench** (`2,000`-line access-log analysis, `is_resolved=True`) for **`\$0.0074` combined (< 1 cent)** with **`\$0.00` wasted spend** and `0` SDK drift under `AUREX_STRICT_DRIFT=1`.

### SWE-agent Step-by-Step Loop Verification

Instead of blocking on the first failed file lookup, Aurex allows multi-step file discovery (`max_consecutive_same_tool=8` when arguments progress) while immediately blocking identical `(tool + arguments)` repeats or non-progressive streaks:

| Step | Agent Action | Observation | Aurex Decision |
| :--- | :--- | :--- | :--- |
| **Step 1** | `str_replace_editor view .../missing_colon.py` | File not found (wrong directory path) | **Allowed** |
| **Step 2** | `str_replace_editor view .../test-repo` | Listed folder structure to locate file | **Allowed** |
| **Step 3** | `str_replace_editor view .../tests/missing_colon.py` | Read and displayed target source file | **Allowed** |
| **Repeated Loop** | Repeated identical `(tool + args)` or stuck tool streak | Non-progressive structural repetition detected | **Blocked (`AurexBlocked`)** |

## How Can You Improve Your Setup?

1. **Keep system prompts static & cap context at `195k`:** Move changing dates or user IDs to the end of the user message so 50%–90% cache discounts stay active, and set `max_context_tokens: 195000` to avoid the `200k` 2x price cliff.
2. **Scope multi-agent runs (LangGraph / SWE-agent):** Wrap graph or task execution with `aurex_context.set({"workflow_id": run_id})` (Python) or `aurexContext.run({ workflowId }, ...)` (Node.js) so sub-agents share one session budget instead of falling back to `default_workflow`.
3. **Exclude `AurexBlocked` from external retry wrappers:** If your app uses `tenacity` or `backoff`, configure `retry=retry_if_not_exception_type(AurexBlocked)` so retry decorators do not re-fire intentionally blocked loops—and raise `loop_similarity_threshold` (e.g. `0.90`–`0.95`) when coding agents need wider exploration headroom on large repos.
4. **Share budgets across pods & gate PRs:** Set `AUREX_REDIS_URL=redis://...` for multi-worker Gunicorn or Kubernetes deployments, and run `aurex ci --fail-on-regression` on every Pull Request.

## Contributing

Contributions, bug reports, and provider adapter PRs are welcome!
1. Fork [bhav09/aurex-sdk](https://github.com/bhav09/aurex-sdk), create a feature branch, and keep Python (`sdk/python`) and Node.js (`sdk/node`) changes in lockstep.
2. Run `AUREX_STRICT_DRIFT=1 bash .agent/skills/aurex-smoke-test/scripts/run_smoke.sh` from the repo root to verify all Python, Node.js, and Backend checks pass.
3. Open a Pull Request describing the problem solved and test coverage added.

## Credits

**Author:** [Bhavishya Pandit](https://github.com/bhav09) and [Aakriti Aggarwal](https://github.com/aakriti1318)
