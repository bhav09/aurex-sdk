"""Universal transport + dialect catalog: any provider, no per-vendor wrapper."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import httpx
import pytest

from aurex_sdk import AurexAuditor, AurexBlocked, AurexConfig
from aurex_sdk.dialects import (
    detect_dialect,
    get_path,
    is_sdk_user_agent,
    load_catalog,
    normalize_request,
    parse_response,
    parse_sse_usage,
    register_dialect,
)
from aurex_sdk.transport import already_handled


@pytest.fixture(autouse=True)
def _clean():
    AurexAuditor.reset()
    load_catalog(force=True)
    yield
    AurexAuditor.reset()
    load_catalog(force=True)


def _auditor(**kw):
    cfg = dict(storage_mode="memory", local_only=True, universal_transport=True)
    cfg.update(kw)
    a = AurexAuditor(AurexConfig(**cfg))
    a.patch_all()
    return a


def _events(aud):
    aud.flush()
    return aud.get_local_events()


def _mock(reply):
    def handler(request: httpx.Request) -> httpx.Response:
        try:
            handler.seen = json.loads(request.content)
        except ValueError:
            handler.seen = None
        return httpx.Response(200, json=reply)
    handler.seen = None
    return handler


CASES = {
    "openai_chat": (
        "https://api.groq.com/openai/v1/chat/completions",
        {"model": "llama-3.3-70b", "messages": [{"role": "system", "content": "Be brief."}, {"role": "user", "content": "hi"}]},
        {"choices": [{"message": {"content": "hello"}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 11, "completion_tokens": 3}},
        (11, 3, "groq"),
    ),
    "anthropic_messages": (
        "https://api.anthropic.com/v1/messages",
        {"model": "claude-sonnet-4-5", "max_tokens": 50, "system": "Be brief.", "messages": [{"role": "user", "content": [{"type": "text", "text": "hi"}]}]},
        {"content": [{"type": "text", "text": "hello"}], "stop_reason": "end_turn", "usage": {"input_tokens": 12, "output_tokens": 4, "cache_read_input_tokens": 5}},
        (12, 4, "anthropic"),
    ),
    "gemini_generate_content": (
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent",
        {"systemInstruction": {"parts": [{"text": "Be brief."}]}, "contents": [{"role": "user", "parts": [{"text": "hi"}]}]},
        {"candidates": [{"content": {"parts": [{"text": "hello"}]}, "finishReason": "STOP"}], "usageMetadata": {"promptTokenCount": 9, "candidatesTokenCount": 2, "thoughtsTokenCount": 7}},
        (9, 2, "google"),
    ),
    "bedrock_converse": (
        "https://bedrock-runtime.us-east-1.amazonaws.com/model/anthropic.claude-3-haiku/converse",
        {"system": [{"text": "Be brief."}], "messages": [{"role": "user", "content": [{"text": "hi"}]}]},
        {"output": {"message": {"content": [{"text": "hello"}]}}, "stopReason": "end_turn", "usage": {"inputTokens": 8, "outputTokens": 2}},
        (8, 2, "bedrock"),
    ),
    "openai_responses": (
        "https://api.openai.com/v1/responses",
        {"model": "gpt-4o-mini", "instructions": "Be brief.", "input": "hi"},
        {"output_text": "hello", "status": "completed", "usage": {"input_tokens": 6, "output_tokens": 2}},
        (6, 2, "openai"),
    ),
    "ollama_chat": (
        "http://localhost:11434/api/chat",
        {"model": "llama3", "messages": [{"role": "user", "content": "hi"}]},
        {"message": {"content": "hello"}, "done_reason": "stop", "prompt_eval_count": 4, "eval_count": 2},
        (4, 2, "ollama"),
    ),
}


@pytest.mark.parametrize("dialect_id", list(CASES))
def test_every_builtin_dialect_is_detected_normalized_and_logged(dialect_id):
    url, body, reply, (tin, tout, provider) = CASES[dialect_id]
    spec = detect_dialect(httpx.URL(url).path, body)
    assert spec and spec["id"] == dialect_id
    call = normalize_request(spec, httpx.URL(url).path, body)
    assert call.user_prompt == "hi"
    usage = parse_response(spec, reply)
    assert (usage.input_tokens, usage.output_tokens) == (tin, tout)
    assert usage.text == "hello"

    aud = _auditor()
    handler = _mock(reply)
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        r = client.post(url, json=body)
    assert r.status_code == 200
    events = _events(aud)
    assert len(events) == 1
    ev = events[0]
    assert ev["input_tokens"] == tin and ev["output_tokens"] == tout
    assert ev["provider"] == provider
    assert ev["extra_metadata"]["aurex_transport"] == dialect_id


def test_unknown_private_gateway_is_caught_by_shape():
    aud = _auditor()
    body = {"model": "corp-llm-v2", "messages": [{"role": "user", "content": "hello"}]}
    reply = {"choices": [{"message": {"content": "ok"}}], "usage": {"prompt_tokens": 5, "completion_tokens": 1}}
    with httpx.Client(transport=httpx.MockTransport(_mock(reply))) as c:
        c.post("https://llm.internal.bank.example/v7/generate", json=body)
    ev = _events(aud)[0]
    assert ev["extra_metadata"]["aurex_transport"] == "generic_messages"
    assert ev["input_tokens"] == 5


def test_non_llm_json_post_is_ignored():
    aud = _auditor()
    with httpx.Client(transport=httpx.MockTransport(_mock({"ok": True}))) as c:
        c.post("https://example.com/api/orders", json={"order_id": 7})
        c.get("https://example.com/health")
    assert _events(aud) == []


def test_known_sdk_user_agent_is_skipped_to_avoid_double_counting():
    aud = _auditor()
    url, body, reply, _ = CASES["openai_chat"]
    with httpx.Client(transport=httpx.MockTransport(_mock(reply))) as c:
        c.post(url, json=body, headers={"User-Agent": "OpenAI/Python 1.50.0"})
    assert _events(aud) == []
    assert is_sdk_user_agent("Anthropic/Python 0.40")
    assert not is_sdk_user_agent("python-httpx/0.28")


def test_already_handled_scope_skips_transport():
    aud = _auditor()
    url, body, reply, _ = CASES["openai_chat"]
    with already_handled(), httpx.Client(transport=httpx.MockTransport(_mock(reply))) as c:
        c.post(url, json=body)
    assert _events(aud) == []


def test_budget_block_stops_raw_http_call_before_network():
    aud = _auditor(budget_guard={"max_cost_per_session": 0.0001, "on_budget_exceeded": "throw"}, enable_loop_guard=True)
    url, body, reply, _ = CASES["openai_chat"]
    body = {**body, "model": "gpt-4o"}
    handler = _mock({**reply, "usage": {"prompt_tokens": 100000, "completion_tokens": 50000}})
    with httpx.Client(transport=httpx.MockTransport(handler)) as c:
        try:
            c.post(url, json=body)
        except Exception:
            pass
        with pytest.raises(Exception) as exc:
            for _ in range(3):
                c.post(url, json=body)
    assert "Aurex" in type(exc.value).__name__ or "Blocked" in str(exc.value) or "budget" in str(exc.value).lower()


def test_tools_are_sorted_on_the_wire_for_cache_stability():
    _auditor()
    url, body, reply, _ = CASES["openai_chat"]
    body = {**body, "tools": [{"type": "function", "function": {"parameters": {"z": 1, "a": 2}, "name": "t"}}]}
    handler = _mock(reply)
    with httpx.Client(transport=httpx.MockTransport(handler)) as c:
        c.post(url, json=body)
    fn = handler.seen["tools"][0]["function"]
    assert list(fn.keys()) == sorted(fn.keys())
    assert list(fn["parameters"].keys()) == ["a", "z"]


def test_streaming_sse_usage_is_parsed():
    spec = load_catalog()["dialects"][1]
    assert spec["id"] == "openai_chat"
    raw = 'data: {"choices":[{"delta":{"content":"he"}}]}\n\ndata: {"choices":[{"delta":{"content":"llo"}}],"usage":{"prompt_tokens":3,"completion_tokens":2}}\n\ndata: [DONE]\n'
    u = parse_sse_usage(spec, raw)
    assert (u.input_tokens, u.output_tokens, u.text) == (3, 2, "hello")


def test_register_custom_dialect_at_runtime():
    register_dialect({
        "id": "acme_llm", "path_regex": "/acme/chat$", "body_keys": ["prompt_text"], "mutable": False,
        "request": {"model": "engine", "format": "messages", "messages": "turns"},
        "response": {"input_tokens": ["meta.in"], "output_tokens": ["meta.out"], "text": ["answer"]},
    })
    body = {"engine": "acme-1", "prompt_text": "x", "turns": [{"role": "user", "content": "yo"}]}
    spec = detect_dialect("/acme/chat", body)
    assert spec["id"] == "acme_llm"
    assert normalize_request(spec, "/acme/chat", body).model == "acme-1"
    assert parse_response(spec, {"meta": {"in": 2, "out": 1}, "answer": "hey"}).output_tokens == 1


def test_get_path_wildcard():
    assert get_path({"a": [{"t": "x"}, {"t": "y"}]}, "a.*.t") == ["x", "y"]
    assert get_path({"a": []}, "a.0.t") is None


def test_requests_library_is_guarded_too():
    pytest.importorskip("requests")
    import requests

    class H(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            out = json.dumps({"choices": [{"message": {"content": "ok"}}], "usage": {"prompt_tokens": 7, "completion_tokens": 1}}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        aud = _auditor()
        requests.post(f"http://127.0.0.1:{srv.server_port}/v1/chat/completions", json={"model": "m", "messages": [{"role": "user", "content": "hi"}]}, timeout=5)
        ev = _events(aud)[0]
        assert ev["input_tokens"] == 7
    finally:
        srv.shutdown()


def test_fail_open_on_garbage_body():
    aud = _auditor()
    with httpx.Client(transport=httpx.MockTransport(_mock({"ok": 1}))) as c:
        r = c.post("https://x.example/v1/chat/completions", content=b"{not json", headers={"Content-Type": "application/json"})
    assert r.status_code == 200
    assert _events(aud) == []
    assert AurexBlocked  # imported for clarity of exception family
