import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { AurexAuditor, AurexBlocked } from "../src/index";
import { detectDialect, getPath, loadCatalog, isSdkUserAgent, normalizeRequest, parseResponse, parseSseUsage, registerDialect, resetCatalog } from "../src/dialects";
import { alreadyHandled, awaitTransportLogs } from "../src/transport";
import fs from "node:fs";
import path from "node:path";

const realFetch = globalThis.fetch;
let seenBody: any = null;

function mockFetch(reply: any) {
  globalThis.fetch = (async (_url: any, init?: any) => {
    try {
      seenBody = JSON.parse(init?.body);
    } catch {
      seenBody = null;
    }
    return new Response(JSON.stringify(reply), { status: 200, headers: { "content-type": "application/json" } });
  }) as typeof fetch;
}

const CASES: Record<string, { url: string; body: any; reply: any; tin: number; tout: number; provider: string }> = {
  openai_chat: {
    url: "https://api.groq.com/openai/v1/chat/completions",
    body: { model: "llama-3.3-70b", messages: [{ role: "system", content: "Be brief." }, { role: "user", content: "hi" }] },
    reply: { choices: [{ message: { content: "hello" }, finish_reason: "stop" }], usage: { prompt_tokens: 11, completion_tokens: 3 } },
    tin: 11, tout: 3, provider: "groq",
  },
  anthropic_messages: {
    url: "https://api.anthropic.com/v1/messages",
    body: { model: "claude-sonnet-4-5", max_tokens: 50, system: "Be brief.", messages: [{ role: "user", content: [{ type: "text", text: "hi" }] }] },
    reply: { content: [{ type: "text", text: "hello" }], stop_reason: "end_turn", usage: { input_tokens: 12, output_tokens: 4 } },
    tin: 12, tout: 4, provider: "anthropic",
  },
  gemini_generate_content: {
    url: "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent",
    body: { systemInstruction: { parts: [{ text: "Be brief." }] }, contents: [{ role: "user", parts: [{ text: "hi" }] }] },
    reply: { candidates: [{ content: { parts: [{ text: "hello" }] }, finishReason: "STOP" }], usageMetadata: { promptTokenCount: 9, candidatesTokenCount: 2 } },
    tin: 9, tout: 2, provider: "google",
  },
  bedrock_converse: {
    url: "https://bedrock-runtime.us-east-1.amazonaws.com/model/anthropic.claude-3-haiku/converse",
    body: { system: [{ text: "Be brief." }], messages: [{ role: "user", content: [{ text: "hi" }] }] },
    reply: { output: { message: { content: [{ text: "hello" }] } }, stopReason: "end_turn", usage: { inputTokens: 8, outputTokens: 2 } },
    tin: 8, tout: 2, provider: "bedrock",
  },
  openai_responses: {
    url: "https://api.openai.com/v1/responses",
    body: { model: "gpt-4o-mini", instructions: "Be brief.", input: "hi" },
    reply: { output_text: "hello", status: "completed", usage: { input_tokens: 6, output_tokens: 2 } },
    tin: 6, tout: 2, provider: "openai",
  },
  ollama_chat: {
    url: "http://localhost:11434/api/chat",
    body: { model: "llama3", messages: [{ role: "user", content: "hi" }] },
    reply: { message: { content: "hello" }, done_reason: "stop", prompt_eval_count: 4, eval_count: 2 },
    tin: 4, tout: 2, provider: "ollama",
  },
};

async function events(aud: AurexAuditor) {
  await awaitTransportLogs();
  await aud.flushAndWait();
  return aud.getLocalEvents();
}

async function setup(cfg: any = {}) {
  const aud = AurexAuditor.getInstance({ storageMode: "memory", localOnly: true, universalTransport: true, ...cfg } as any);
  await aud.patchAll();
  return aud;
}

describe("Universal transport + dialect catalog (Node)", () => {
  beforeEach(() => {
    seenBody = null;
    AurexAuditor.reset();
    resetCatalog();
  });
  afterEach(() => {
    AurexAuditor.reset();
    globalThis.fetch = realFetch;
    resetCatalog();
  });

  for (const [id, c] of Object.entries(CASES)) {
    it(`detects, normalizes and logs ${id}`, async () => {
      const p = new URL(c.url).pathname;
      const spec = detectDialect(p, c.body);
      expect(spec?.id).toBe(id);
      expect(normalizeRequest(spec, p, c.body).userPrompt).toBe("hi");
      const u = parseResponse(spec, c.reply);
      expect([u.inputTokens, u.outputTokens, u.text]).toEqual([c.tin, c.tout, "hello"]);

      mockFetch(c.reply);
      const aud = await setup();
      const r = await fetch(c.url, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(c.body) });
      expect(r.status).toBe(200);
      const ev = await events(aud);
      expect(ev).toHaveLength(1);
      expect(ev[0].input_tokens).toBe(c.tin);
      expect(ev[0].output_tokens).toBe(c.tout);
      expect(ev[0].provider).toBe(c.provider);
      expect((ev[0].extra_metadata as any).aurex_transport).toBe(id);
    });
  }

  it("catches an unknown private gateway by payload shape", async () => {
    mockFetch({ choices: [{ message: { content: "ok" } }], usage: { prompt_tokens: 5, completion_tokens: 1 } });
    const aud = await setup();
    await fetch("https://llm.internal.bank.example/v7/generate", {
      method: "POST",
      body: JSON.stringify({ model: "corp-llm-v2", messages: [{ role: "user", content: "hello" }] }),
    });
    const ev = await events(aud);
    expect((ev[0].extra_metadata as any).aurex_transport).toBe("generic_messages");
    expect(ev[0].input_tokens).toBe(5);
  });

  it("ignores non-LLM JSON and GET requests", async () => {
    mockFetch({ ok: true });
    const aud = await setup();
    await fetch("https://example.com/api/orders", { method: "POST", body: JSON.stringify({ order_id: 7 }) });
    await fetch("https://example.com/health");
    expect(await events(aud)).toHaveLength(0);
  });

  it("skips known SDK user agents and already-handled scopes (no double counting)", async () => {
    mockFetch(CASES.openai_chat.reply);
    const aud = await setup();
    const c = CASES.openai_chat;
    await fetch(c.url, { method: "POST", headers: { "User-Agent": "OpenAI/JS 4.0" }, body: JSON.stringify(c.body) });
    await alreadyHandled(() => fetch(c.url, { method: "POST", body: JSON.stringify(c.body) }));
    expect(await events(aud)).toHaveLength(0);
    expect(isSdkUserAgent("Anthropic/JS 0.3")).toBe(true);
    expect(isSdkUserAgent("node-fetch")).toBe(false);
  });

  it("sorts tool JSON keys on the wire so prompt caches stay warm", async () => {
    mockFetch(CASES.openai_chat.reply);
    await setup();
    const c = CASES.openai_chat;
    const body = { ...c.body, tools: [{ type: "function", function: { parameters: { z: 1, a: 2 }, name: "t" } }] };
    await fetch(c.url, { method: "POST", body: JSON.stringify(body) });
    const fn = seenBody.tools[0].function;
    expect(Object.keys(fn)).toEqual(["name", "parameters"]);
    expect(Object.keys(fn.parameters)).toEqual(["a", "z"]);
  });

  it("blocks a raw HTTP call before it leaves the process when budget is blown", async () => {
    mockFetch(CASES.openai_chat.reply);
    await setup({ budgetGuard: { maxCostPerSession: 0.0001, onBudgetExceeded: "throw" } });
    const body = { model: "gpt-4o", messages: [{ role: "user", content: "x ".repeat(60000) }] };
    await expect(
      fetch(CASES.openai_chat.url, { method: "POST", body: JSON.stringify(body) }),
    ).rejects.toBeInstanceOf(AurexBlocked);
    expect(seenBody).toBeNull();
  });

  it("parses streamed SSE usage and supports runtime dialects", () => {
    const spec = detectDialect("/v1/chat/completions", { messages: [{ role: "user", content: "x" }] });
    const raw = 'data: {"choices":[{"delta":{"content":"he"}}]}\n\ndata: {"choices":[{"delta":{"content":"llo"}}],"usage":{"prompt_tokens":3,"completion_tokens":2}}\n\ndata: [DONE]\n';
    const u = parseSseUsage(spec, raw);
    expect([u.inputTokens, u.outputTokens, u.text]).toEqual([3, 2, "hello"]);

    registerDialect({
      id: "acme_llm", path_regex: "/acme/chat$", body_keys: ["prompt_text"], mutable: false,
      request: { model: "engine", format: "messages", messages: "turns" },
      response: { input_tokens: ["meta.in"], output_tokens: ["meta.out"], text: ["answer"] },
    });
    const body = { engine: "acme-1", prompt_text: "x", turns: [{ role: "user", content: "yo" }] };
    const s2 = detectDialect("/acme/chat", body);
    expect(s2.id).toBe("acme_llm");
    expect(normalizeRequest(s2, "/acme/chat", body).model).toBe("acme-1");
    expect(getPath({ a: [{ t: "x" }, { t: "y" }] }, "a.*.t")).toEqual(["x", "y"]);
  });

  it("fails open on a garbage body and records blocks as zero-cost guard events", async () => {
    mockFetch({ ok: 1 });
    const aud = await setup({ budgetGuard: { maxCostPerSession: 0.0001, onBudgetExceeded: "throw" } });
    const r = await fetch("https://x.example/v1/chat/completions", { method: "POST", body: "{not json" });
    expect(r.status).toBe(200);
    expect(() => aud.preCallCheck({ model: "gpt-4o", prompt: "SECRET ".repeat(60000), workflowId: "w" })).toThrow();
    await aud.flushAndWait();
    const guard = aud.getLocalEvents().filter((e: any) => e.cost_type === "guard_block");
    expect(guard).toHaveLength(1);
    expect(JSON.stringify(guard)).not.toContain("SECRET");
  });

  it("keeps the Python and Node dialect catalogs identical", () => {
    const py = JSON.parse(fs.readFileSync(path.resolve(__dirname, "../../python/aurex_sdk/dialects.json"), "utf-8"));
    expect(loadCatalog()).toEqual(py);
  });
});
