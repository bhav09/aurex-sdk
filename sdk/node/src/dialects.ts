/**
 * Provider-agnostic wire dialects (Node port of aurex_sdk/dialects.py).
 * The catalog source of truth is sdk/python/aurex_sdk/dialects.json. `npm run sync-dialects` regenerates
 * dialects_catalog.ts from it (the build does this automatically), so Python and Node never drift.
 * Add a provider by adding data, not code.
 */
import catalogJson from "./dialects_catalog";

export interface NormalizedCall {
  dialect: string;
  model: string;
  systemPrompt?: string;
  userPrompt?: string;
  messages: any[];
  tools: any;
  stream: boolean;
  mutable: boolean;
}

export interface NormalizedUsage {
  inputTokens: number;
  outputTokens: number;
  cachedTokens: number;
  cacheWriteTokens: number;
  reasoningTokens: number;
  text: string;
  finishReason?: string;
  toolNames: string[];
}

type Spec = any;
let catalog: any = JSON.parse(JSON.stringify(catalogJson));

export function loadCatalog(): any {
  return catalog;
}

export function resetCatalog(): void {
  catalog = JSON.parse(JSON.stringify(catalogJson));
}

export function registerDialect(spec: Spec): void {
  catalog.dialects = catalog.dialects.filter((d: Spec) => d.id !== spec.id);
  catalog.dialects.unshift(spec);
}

export function isSdkUserAgent(...values: Array<string | null | undefined>): boolean {
  const hay = values.filter(Boolean).join(" ").toLowerCase();
  if (!hay) return false;
  return (catalog.sdk_user_agents as string[]).some((m) => hay.includes(m.toLowerCase()));
}

/** Read 'a.b.0.c'. A '*' walks every item of a list and returns a flat list. */
export function getPath(data: any, path: string): any {
  let current: any[] = [data];
  let wildcard = false;
  for (const part of path.split(".")) {
    const next: any[] = [];
    for (const item of current) {
      if (part === "*") {
        wildcard = true;
        if (Array.isArray(item)) next.push(...item);
      } else if (Array.isArray(item) && /^\d+$/.test(part)) {
        if (Number(part) < item.length) next.push(item[Number(part)]);
      } else if (item && typeof item === "object" && !Array.isArray(item) && part in item) {
        next.push(item[part]);
      }
    }
    current = next;
    if (current.length === 0) return undefined;
  }
  return wildcard ? current : current[0];
}

function first(data: any, paths: string[] = []): any {
  for (const p of paths) {
    const v = getPath(data, p);
    if (v !== undefined && v !== null && v !== "" && !(Array.isArray(v) && v.length === 0)) return v;
  }
  return undefined;
}

export function textOf(value: any): string {
  if (value === null || value === undefined) return "";
  if (typeof value === "string") return value;
  if (Array.isArray(value)) return value.map(textOf).join("");
  if (typeof value === "object") {
    if (typeof value.text === "string") return value.text;
    if ("parts" in value) return textOf(value.parts);
    if ("content" in value) return textOf(value.content);
  }
  return "";
}

function looksLikeMessages(body: any): boolean {
  const m = body?.messages;
  return Array.isArray(m) && m.length > 0 && m.every((x: any) => x && typeof x === "object" && "role" in x);
}

export function detectDialect(urlPath: string, body: any): Spec | null {
  if (!body || typeof body !== "object" || Array.isArray(body)) return null;
  for (const spec of catalog.dialects) {
    let hit = false;
    try {
      hit = new RegExp(spec.path_regex).test(urlPath);
    } catch {
      hit = false;
    }
    if (hit && (spec.body_keys || []).every((k: string) => k in body)) return spec;
  }
  if (looksLikeMessages(body) || (Array.isArray(body.contents) && body.contents.length > 0)) return catalog.shape_fallback;
  return null;
}

function normalizeMessages(req: any, body: any): any[] {
  const fmt = req.format || "messages";
  if (fmt === "responses_input") {
    const raw = body[req.input || "input"];
    if (typeof raw === "string") return [{ role: "user", content: raw }];
    return (raw || []).filter((m: any) => m && typeof m === "object").map((m: any) => ({ role: m.role || "user", content: textOf(m.content) }));
  }
  if (fmt === "gemini_contents") {
    return (body[req.messages || "contents"] || [])
      .filter((c: any) => c && typeof c === "object")
      .map((c: any) => ({ role: c.role === "model" ? "assistant" : c.role || "user", content: textOf(c.parts) }));
  }
  return (body[req.messages || "messages"] || [])
    .filter((m: any) => m && typeof m === "object")
    .map((m: any) => ({ ...m, content: typeof m.content === "string" ? m.content : textOf(m.content) }));
}

export function normalizeRequest(spec: Spec, urlPath: string, body: any): NormalizedCall {
  let req = spec.request;
  if ("contents" in body && !looksLikeMessages(body) && spec.id === "generic_messages") {
    req = { ...req, format: "gemini_contents", messages: "contents", system: "systemInstruction" };
  }
  let model: any = req.model ? body[req.model] : undefined;
  if (!model && req.model_from_path) {
    const m = new RegExp(req.model_from_path).exec(urlPath);
    model = m ? m[1] : undefined;
  }
  let stream = req.stream ? Boolean(body[req.stream]) : false;
  if (req.stream_from_path && urlPath.toLowerCase().includes(String(req.stream_from_path).toLowerCase())) stream = true;
  const messages = normalizeMessages(req, body);
  const sys: string[] = [];
  if (req.system && body[req.system]) sys.push(textOf(body[req.system]));
  for (const m of messages) if ((m.role === "system" || m.role === "developer") && m.content) sys.push(m.content);
  const users = messages.filter((m) => m.role === "user" && m.content).map((m) => m.content);
  return {
    dialect: spec.id,
    model: String(model || "unknown"),
    systemPrompt: sys.filter(Boolean).join("\n") || undefined,
    userPrompt: users.length ? users[users.length - 1] : undefined,
    messages,
    tools: req.tools ? body[req.tools] : undefined,
    stream,
    mutable: Boolean(spec.mutable),
  };
}

const asInt = (v: any): number => {
  const n = Math.trunc(Number(v || 0));
  return Number.isFinite(n) ? n : 0;
};

export function parseResponse(spec: Spec, payload: any): NormalizedUsage {
  const empty: NormalizedUsage = { inputTokens: 0, outputTokens: 0, cachedTokens: 0, cacheWriteTokens: 0, reasoningTokens: 0, text: "", toolNames: [] };
  if (!payload || typeof payload !== "object") return empty;
  const r = spec.response || {};
  const text = first(payload, r.text);
  const names = first(payload, r.tool_names);
  const finish = first(payload, r.finish_reason);
  return {
    inputTokens: asInt(first(payload, r.input_tokens)),
    outputTokens: asInt(first(payload, r.output_tokens)),
    cachedTokens: asInt(first(payload, r.cached_tokens)),
    cacheWriteTokens: asInt(first(payload, r.cache_write_tokens)),
    reasoningTokens: asInt(first(payload, r.reasoning_tokens)),
    text: Array.isArray(text) ? text.filter((t) => typeof t === "string").join("") : typeof text === "string" ? text : "",
    finishReason: finish !== undefined ? String(finish) : undefined,
    toolNames: Array.isArray(names) ? names.filter((n) => typeof n === "string") : typeof names === "string" ? [names] : [],
  };
}

export function parseSseUsage(spec: Spec, raw: string): NormalizedUsage {
  const merged: NormalizedUsage = { inputTokens: 0, outputTokens: 0, cachedTokens: 0, cacheWriteTokens: 0, reasoningTokens: 0, text: "", toolNames: [] };
  const texts: string[] = [];
  for (const rawLine of raw.split("\n")) {
    const line = rawLine.trim();
    if (!line.startsWith("data:") || line.endsWith("[DONE]")) continue;
    let evt: any;
    try {
      evt = JSON.parse(line.slice(5).trim());
    } catch {
      continue;
    }
    const u = parseResponse(spec, evt);
    if (u.inputTokens) merged.inputTokens = u.inputTokens;
    if (u.outputTokens) merged.outputTokens = u.outputTokens;
    if (u.cachedTokens) merged.cachedTokens = u.cachedTokens;
    if (u.cacheWriteTokens) merged.cacheWriteTokens = u.cacheWriteTokens;
    if (u.reasoningTokens) merged.reasoningTokens = u.reasoningTokens;
    if (u.finishReason) merged.finishReason = u.finishReason;
    if (u.text) texts.push(u.text);
    merged.toolNames.push(...u.toolNames);
    const delta = getPath(evt, "choices.0.delta.content");
    if (typeof delta === "string") texts.push(delta);
  }
  merged.text = texts.join("");
  return merged;
}
