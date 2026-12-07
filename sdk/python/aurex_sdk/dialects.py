"""Provider-agnostic wire dialects: read any LLM HTTP payload through a data catalog (dialects.json).

A dialect only describes WHERE things live in a request/response. Aurex turns every
request into one neutral view (NormalizedCall) so the guardrails never care about the vendor.
"""

from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

_CATALOG: Optional[Dict[str, Any]] = None
_WARNED = False


@dataclass
class NormalizedCall:
    dialect: str
    model: str
    system_prompt: Optional[str]
    user_prompt: Optional[str]
    messages: List[Dict[str, Any]]
    tools: Any
    stream: bool
    mutable: bool


@dataclass
class NormalizedUsage:
    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    cache_write_tokens: int = 0
    reasoning_tokens: int = 0
    text: str = ""
    finish_reason: Optional[str] = None
    tool_names: List[str] = field(default_factory=list)


def _warn_once(msg: str) -> None:
    global _WARNED
    if not _WARNED:
        _WARNED = True
        print(f"[Aurex Dialects] {msg}", file=sys.stderr)


def _load_builtin() -> Dict[str, Any]:
    return json.loads((Path(__file__).parent / "dialects.json").read_text(encoding="utf-8"))


def load_catalog(force: bool = False) -> Dict[str, Any]:
    """Return the dialect catalog: built-in file plus optional AUREX_DIALECTS_FILE additions."""
    global _CATALOG
    if _CATALOG is not None and not force:
        return _CATALOG
    catalog = _load_builtin()
    extra_path = os.getenv("AUREX_DIALECTS_FILE")
    if extra_path:
        try:
            extra = json.loads(Path(extra_path).read_text(encoding="utf-8"))
            for spec in reversed(extra.get("dialects", [])):
                catalog["dialects"] = [d for d in catalog["dialects"] if d.get("id") != spec.get("id")]
                catalog["dialects"].insert(0, spec)
            catalog["sdk_user_agents"] = list(catalog["sdk_user_agents"]) + list(extra.get("sdk_user_agents", []))
        except Exception as exc:  # fail open: a bad extra file must never break the app
            _warn_once(f"Ignoring AUREX_DIALECTS_FILE ({exc})")
    _CATALOG = catalog
    return catalog


def register_dialect(spec: Dict[str, Any]) -> None:
    """Add or replace a dialect at runtime (highest priority)."""
    catalog = load_catalog()
    catalog["dialects"] = [d for d in catalog["dialects"] if d.get("id") != spec.get("id")]
    catalog["dialects"].insert(0, spec)


def is_sdk_user_agent(user_agent: Optional[str]) -> bool:
    """True when a known SDK (already patched by Aurex) made the call, so transport must skip it."""
    if not user_agent:
        return False
    ua = user_agent.lower()
    return any(marker.lower() in ua for marker in load_catalog().get("sdk_user_agents", []))


def get_path(data: Any, path: str) -> Any:
    """Read 'a.b.0.c'. A '*' walks every item of a list and returns a flat list."""
    parts = path.split(".")
    current: List[Any] = [data]
    wildcard = False
    for part in parts:
        nxt: List[Any] = []
        for item in current:
            if part == "*":
                wildcard = True
                if isinstance(item, list):
                    nxt.extend(item)
            elif isinstance(item, dict):
                if part in item:
                    nxt.append(item[part])
            elif isinstance(item, list) and part.isdigit():
                idx = int(part)
                if idx < len(item):
                    nxt.append(item[idx])
        current = nxt
        if not current:
            return None
    return current if wildcard else current[0]


def _first(data: Any, paths: List[str]) -> Any:
    for p in paths or []:
        val = get_path(data, p)
        if val not in (None, [], ""):
            return val
    return None


def text_of(value: Any) -> str:
    """Flatten any provider content shape (str, blocks, Gemini parts) into plain text."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "".join(text_of(v) for v in value)
    if isinstance(value, dict):
        if isinstance(value.get("text"), str):
            return value["text"]
        if "parts" in value:
            return text_of(value["parts"])
        if "content" in value:
            return text_of(value["content"])
    return ""


def _looks_like_messages(body: Dict[str, Any]) -> bool:
    msgs = body.get("messages")
    return isinstance(msgs, list) and bool(msgs) and all(isinstance(m, dict) and "role" in m for m in msgs)


def detect_dialect(url_path: str, body: Any) -> Optional[Dict[str, Any]]:
    """Pick the dialect for a request. Known path first, then shape-based fallback. None = not an LLM call."""
    if not isinstance(body, dict):
        return None
    catalog = load_catalog()
    for spec in catalog["dialects"]:
        try:
            if not re.search(spec["path_regex"], url_path):
                continue
        except re.error:
            continue
        if all(k in body for k in spec.get("body_keys", [])):
            return spec
    if _looks_like_messages(body) or (isinstance(body.get("contents"), list) and body["contents"]):
        return catalog.get("shape_fallback")
    return None


def _normalize_messages(spec: Dict[str, Any], body: Dict[str, Any]) -> List[Dict[str, Any]]:
    req = spec["request"]
    fmt = req.get("format", "messages")
    if fmt == "responses_input":
        raw = body.get(req.get("input", "input"))
        if isinstance(raw, str):
            return [{"role": "user", "content": raw}]
        return [
            {"role": m.get("role", "user"), "content": text_of(m.get("content"))}
            for m in (raw or [])
            if isinstance(m, dict)
        ]
    if fmt == "gemini_contents":
        out = []
        for c in body.get(req.get("messages", "contents")) or []:
            if isinstance(c, dict):
                role = "assistant" if c.get("role") == "model" else c.get("role", "user")
                out.append({"role": role, "content": text_of(c.get("parts"))})
        return out
    out = []
    for m in body.get(req.get("messages", "messages")) or []:
        if isinstance(m, dict):
            msg = dict(m)
            msg["content"] = m.get("content") if isinstance(m.get("content"), str) else text_of(m.get("content"))
            out.append(msg)
    return out


def normalize_request(spec: Dict[str, Any], url_path: str, body: Dict[str, Any]) -> NormalizedCall:
    """Turn a provider payload into the one neutral shape Aurex guardrails understand."""
    req = spec["request"]
    if "contents" in body and not _looks_like_messages(body) and spec.get("id") == "generic_messages":
        req = {**req, "format": "gemini_contents", "messages": "contents", "system": "systemInstruction"}
    model = body.get(req.get("model", "model")) if req.get("model") else None
    if not model and req.get("model_from_path"):
        m = re.search(req["model_from_path"], url_path)
        model = m.group(1) if m else None
    stream = bool(body.get(req.get("stream", "stream"))) if req.get("stream") else False
    if req.get("stream_from_path") and req["stream_from_path"].lower() in url_path.lower():
        stream = True
    messages = _normalize_messages({**spec, "request": req}, body)
    system_parts = [text_of(body.get(req["system"]))] if req.get("system") and body.get(req["system"]) else []
    system_parts += [m["content"] for m in messages if m.get("role") in ("system", "developer") and m.get("content")]
    users = [m["content"] for m in messages if m.get("role") == "user" and m.get("content")]
    return NormalizedCall(
        dialect=spec["id"],
        model=str(model or "unknown"),
        system_prompt="\n".join(p for p in system_parts if p) or None,
        user_prompt=users[-1] if users else None,
        messages=messages,
        tools=body.get(req.get("tools", "tools")) if req.get("tools") else None,
        stream=stream,
        mutable=bool(spec.get("mutable")),
    )


def _as_int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def parse_response(spec: Dict[str, Any], payload: Any) -> NormalizedUsage:
    """Read tokens, text, finish reason and tool names from any provider response."""
    if not isinstance(payload, dict):
        return NormalizedUsage()
    rsp = spec.get("response", {})
    text = _first(payload, rsp.get("text", []))
    names = _first(payload, rsp.get("tool_names", []))
    finish = _first(payload, rsp.get("finish_reason", []))
    return NormalizedUsage(
        input_tokens=_as_int(_first(payload, rsp.get("input_tokens", []))),
        output_tokens=_as_int(_first(payload, rsp.get("output_tokens", []))),
        cached_tokens=_as_int(_first(payload, rsp.get("cached_tokens", []))),
        cache_write_tokens=_as_int(_first(payload, rsp.get("cache_write_tokens", []))),
        reasoning_tokens=_as_int(_first(payload, rsp.get("reasoning_tokens", []))),
        text="".join(text) if isinstance(text, list) else (text if isinstance(text, str) else ""),
        finish_reason=str(finish) if finish is not None else None,
        tool_names=[str(n) for n in names if isinstance(n, str)] if isinstance(names, list) else ([names] if isinstance(names, str) else []),
    )


def parse_sse_usage(spec: Dict[str, Any], raw_text: str) -> NormalizedUsage:
    """Best effort for streamed replies: merge usage from every 'data: {...}' event."""
    merged = NormalizedUsage()
    texts: List[str] = []
    for line in raw_text.splitlines():
        line = line.strip()
        if not line.startswith("data:") or line.endswith("[DONE]"):
            continue
        try:
            evt = json.loads(line[5:].strip())
        except ValueError:
            continue
        u = parse_response(spec, evt)
        for attr in ("input_tokens", "output_tokens", "cached_tokens", "cache_write_tokens", "reasoning_tokens"):
            if getattr(u, attr):
                setattr(merged, attr, getattr(u, attr))
        if u.finish_reason:
            merged.finish_reason = u.finish_reason
        if u.text:
            texts.append(u.text)
        merged.tool_names.extend(u.tool_names)
        delta = get_path(evt, "choices.0.delta.content")
        if isinstance(delta, str):
            texts.append(delta)
    merged.text = "".join(texts)
    return merged
