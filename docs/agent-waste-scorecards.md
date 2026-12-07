# Agent Waste Scorecards

We run Aurex on popular open-source agent projects, then publish what it finds. The goal is simple:
**show where real agents waste money, and what to change.** Every row below was measured with Aurex `v0.5.4` or later in our own benchmark runs. Scores are out of 10.

## How to read a scorecard

Each project gets the same 4 checks:

1. **Cache:** Does the prompt prefix stay the same, so the provider cache keeps working?
2. **Spend:** Are big or looping calls stopped before they are paid for?
3. **Loops:** Does the agent get stuck repeating the same tool call?
4. **Outcome:** Does `HTTP 200` always mean useful work?

## Scorecards

| Project | Kind of agent | Aurex score | What Aurex found |
| --- | --- | :---: | --- |
| terminal-bench | Linux shell agent | **8.9** | The agent falls back to a `1,000,000`-token limit on unknown models, drops the cached prefix on episode 2, retries blocked calls `3 x 3` times, and returns empty replies when thinking uses all tokens (`64/64` calls). |
| tau-bench | Retail support agent with a simulated user | **8.8** | The user simulator fires wasted LLM calls before any task starts. Empty "thinking used everything" replies on `48/48` calls. |
| OpenHands | Coding agent | **8.7** | A `360k`-token request crossed the `200k` price cliff. A system-prompt timestamp broke the cache at character `590`. |
| SWE-agent | Repo issue solver | **8.6** | Long runs reach millions of tokens in total. Stuck tool loops were stopped while real file exploration was allowed. |
| BrowserGym | Web agent with screenshots | **8.4** | The built-in budget check runs only after the call returns, so a `480k`-token page is paid in full. Static instructions were left uncached in the user message (`64.9x` more cacheable prefix after moving them). |

## Fixed because of these runs

- **0.6.0:** Same tool called many times with **different** arguments is now treated as progress, not a loop. Identical repeats are still blocked.
- **0.6.0:** Any provider is covered through the universal transport, so you do not wait for a new wrapper.
- **0.5.5:** `extra_body.reasoning_budget` (NVIDIA NIM and other OpenAI-compatible hosts) is capped by `max_thinking_tokens`.

## Run the same check on your own agent

```bash
pip install aurex-sdk
aurex lint .          # finds cache-breaking prompts, endless retries, missing output caps
aurex ci --ledger .aurex/ledger.jsonl
```

Want your project scored? Open an issue on https://github.com/bhav09/aurex-sdk with a link to the repo.
