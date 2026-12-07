/**
 * Universal transport guard (Node port of aurex_sdk/transport.py).
 * Wraps global fetch so ANY provider is guarded: raw REST, community wrappers, private gateways.
 * Calls from SDKs Aurex already patches are skipped (no double counting). Everything fails open;
 * only AurexBlocked / budget errors can stop a call.
 */
import { AsyncLocalStorage } from "node:async_hooks";
import { detectDialect, isSdkUserAgent, normalizeRequest, parseResponse, parseSseUsage } from "./dialects";
import type { NormalizedCall } from "./dialects";
import { applyDecisionToCallParams } from "./decisions";
import { AurexBlocked, AurexBudgetExceeded, AurexProviderDriftError } from "./exceptions";
import { resolveEndpointProvider } from "./runtime_guard";
import { aurexContext } from "./index";
import { resolveWorkflowId } from "./state_store";

const handled = new AsyncLocalStorage<boolean>();
const pendingLogs = new Set<Promise<void>>();
const MAX_BODY_BYTES = 8 * 1024 * 1024;
let originalFetch: typeof fetch | null = null;

/** Wrap calls that an Aurex SDK patcher already guards, so transport does not double count them. */
export function alreadyHandled<T>(fn: () => T): T {
  return handled.run(true, fn);
}

/** Resolve when every background response log has been written (useful in tests and before exit). */
export async function awaitTransportLogs(): Promise<void> {
  await Promise.all([...pendingLogs]);
}

function headerGet(headers: any, name: string): string | undefined {
  if (!headers) return undefined;
  if (typeof headers.get === "function") return headers.get(name) ?? undefined;
  if (Array.isArray(headers)) return headers.find(([k]: string[]) => k.toLowerCase() === name)?.[1];
  const key = Object.keys(headers).find((k) => k.toLowerCase() === name);
  return key ? String(headers[key]) : undefined;
}

async function readRequest(input: any, init: any): Promise<{ url: string; method: string; headers: any; body: string | null }> {
  const isReq = typeof Request !== "undefined" && input instanceof Request;
  const url = isReq ? input.url : String(input?.href ?? input);
  const method = String(init?.method ?? (isReq ? input.method : "GET")).toUpperCase();
  const headers = init?.headers ?? (isReq ? input.headers : undefined);
  let body: string | null = null;
  if (typeof init?.body === "string") body = init.body;
  else if (init?.body === undefined && isReq && method === "POST") body = await input.clone().text();
  return { url, method, headers, body };
}

interface Seen {
  call: NormalizedCall;
  spec: any;
  url: string;
  workflowId: string;
  newBody?: string;
}

function shouldRethrow(err: unknown): boolean {
  return err instanceof AurexBlocked || err instanceof AurexBudgetExceeded || err instanceof AurexProviderDriftError;
}

async function inspect(auditor: any, input: any, init: any): Promise<Seen | null> {
  const aud = (auditor.constructor as any).instance || auditor;
  try {
    if (handled.getStore()) return null;
    const { url, method, headers, body } = await readRequest(input, init);
    if (method !== "POST" || !body || body.length > MAX_BODY_BYTES || body.trimStart()[0] !== "{") return null;
    if (isSdkUserAgent(headerGet(headers, "user-agent"), headerGet(headers, "x-goog-api-client"))) return null;
    const payload = JSON.parse(body);
    const path = new URL(url).pathname;
    const spec = detectDialect(path, payload);
    if (!spec) return null;
    const call = normalizeRequest(spec, path, payload);
    const workflowId = resolveWorkflowId(undefined, aurexContext.getStore() || {});
    const decision = aud.preCallCheck({
      model: call.model,
      prompt: call.userPrompt,
      systemPrompt: call.systemPrompt,
      workflowId,
      messages: call.messages,
      tools: call.tools,
    });
    let newBody: string | undefined;
    if (decision) {
      const params = applyDecisionToCallParams(payload, decision); // throws AurexBlocked on "block"
      if (call.mutable) {
        const dumped = JSON.stringify(params);
        if (dumped !== JSON.stringify(payload)) newBody = dumped;
      }
    }
    return { call, spec, url, workflowId, newBody };
  } catch (err) {
    if (shouldRethrow(err)) throw err;
    console.warn(`[Aurex Transport Warning] ${(err as Error)?.message ?? err}`);
    return null;
  }
}

async function logResponse(auditor: any, seen: Seen, response: Response): Promise<void> {
  try {
    if (response.status >= 400) return;
    const text = await response.text();
    if (!text) return;
    const aud = (auditor.constructor as any).instance || auditor;
    const trimmed = text.trimStart();
    const usage =
      seen.call.stream || trimmed.startsWith("data:") || trimmed.startsWith("event:")
        ? parseSseUsage(seen.spec, text)
        : parseResponse(seen.spec, JSON.parse(text));
    if (usage.text) aud.recordResponse(seen.workflowId, usage.text);
    aud.logEvent({
      model: seen.call.model,
      prompt: seen.call.userPrompt,
      response: usage.text,
      inputTokens: usage.inputTokens,
      outputTokens: usage.outputTokens,
      cachedTokens: usage.cachedTokens,
      cacheWriteTokens: usage.cacheWriteTokens,
      reasoningTokens: usage.reasoningTokens,
      workflowId: seen.workflowId,
      systemPrompt: seen.call.systemPrompt,
      extraMetadata: { aurex_transport: seen.call.dialect, host: new URL(seen.url).host },
      toolCallsCount: usage.toolNames.length,
      toolNames: usage.toolNames,
      provider: resolveEndpointProvider(seen.call.model, seen.url),
      finishReason: usage.finishReason,
    });
  } catch (err) {
    console.warn(`[Aurex Transport Log Warning] ${(err as Error)?.message ?? err}`);
  }
}

/** Install the guard on global fetch. Returns "patched" or "not_installed" (no global fetch). */
export function patchUniversalTransport(auditor: any): string {
  if (typeof globalThis.fetch !== "function") {
    auditor.patchStatus.universal_transport = "not_installed";
    return "not_installed";
  }
  if (!originalFetch) {
    originalFetch = globalThis.fetch;
    const orig = originalFetch;
    globalThis.fetch = (async (input: any, init?: any) => {
      const seen = await inspect(auditor, input, init);
      let nextInput = input;
      let nextInit = init;
      if (seen?.newBody !== undefined) {
        if (typeof Request !== "undefined" && input instanceof Request) {
          nextInput = new Request(input, { body: seen.newBody });
        } else {
          const headers = new Headers(init?.headers);
          headers.delete("content-length");
          nextInit = { ...init, headers, body: seen.newBody };
        }
      }
      const response = await orig(nextInput, nextInit);
      if (seen) {
        const p = logResponse(auditor, seen, response.clone()).finally(() => pendingLogs.delete(p));
        pendingLogs.add(p);
      }
      return response;
    }) as typeof fetch;
  }
  auditor.patchStatus.universal_transport = "patched";
  return "patched";
}

/** Restore the original fetch (used by tests and AurexAuditor.reset()). */
export function unpatchUniversalTransport(): void {
  if (originalFetch) {
    globalThis.fetch = originalFetch;
    originalFetch = null;
  }
}
