"""Universal transport guard: protects ANY provider by watching outbound HTTP, no per-vendor wrapper.

How it works (plain English):
1. Hook the 2 HTTP engines almost every Python LLM client uses (httpx, requests).
2. For each JSON POST, ask the dialect catalog "is this an LLM call, and where is the model/prompt/tools?"
3. Run the same 3-stage Aurex checks, then log tokens and cost from the reply.
Calls from SDKs Aurex already patches (OpenAI, Anthropic, Gemini, LiteLLM, Ollama, HF) are skipped so nothing is counted twice.
Everything fails open: a bug here never breaks the caller. Only AurexBlocked / budget errors can stop a call.
"""

from __future__ import annotations

import contextvars
import json
import sys
from contextlib import contextmanager
from typing import Any, Dict, Iterator, Optional
from urllib.parse import urlsplit

from aurex_sdk.dialects import (
    NormalizedCall,
    detect_dialect,
    is_sdk_user_agent,
    normalize_request,
    parse_response,
    parse_sse_usage,
)
from aurex_sdk.exceptions import AurexBlocked, AurexBudgetExceeded

MAX_BODY_BYTES = 8 * 1024 * 1024
_HANDLED: contextvars.ContextVar[bool] = contextvars.ContextVar("aurex_transport_handled", default=False)
_ORIGINALS: Dict[str, Any] = {}


@contextmanager
def already_handled() -> Iterator[None]:
    """Wrap calls that an Aurex SDK patcher already guards, so transport does not double count them."""
    token = _HANDLED.set(True)
    try:
        yield
    finally:
        _HANDLED.reset(token)


class _Seen:
    """What we learned about one outbound LLM call before it left the process."""

    def __init__(self, call: NormalizedCall, spec: Dict[str, Any], url: str, workflow_id: str, new_body: Optional[bytes]):
        self.call = call
        self.spec = spec
        self.url = url
        self.workflow_id = workflow_id
        self.new_body = new_body


def _decode_body(body: Any) -> Optional[bytes]:
    if body is None:
        return None
    raw = body.encode("utf-8") if isinstance(body, str) else body
    if not isinstance(raw, (bytes, bytearray)) or not raw or len(raw) > MAX_BODY_BYTES:
        return None
    return bytes(raw) if bytes(raw).lstrip()[:1] == b"{" else None


def _inspect(auditor: Any, method: str, url: str, headers: Any, body: Any) -> Optional[_Seen]:
    from aurex_sdk.auditor import aurex_context
    from aurex_sdk.decisions import apply_decision_to_call_params
    from aurex_sdk.patchers import _active, _should_rethrow
    from aurex_sdk.state_store import resolve_workflow_id

    decision = None
    aud = _active(auditor)
    try:
        if method.upper() != "POST" or _HANDLED.get():
            return None
        if is_sdk_user_agent(headers.get("user-agent") if headers is not None else None):
            return None
        raw = _decode_body(body)
        if raw is None:
            return None
        payload = json.loads(raw)
        parsed = urlsplit(url)
        spec = detect_dialect(parsed.path, payload)
        if spec is None:
            return None
        call = normalize_request(spec, parsed.path, payload)
        wf = resolve_workflow_id(None, aurex_context.get())
        decision = aud.pre_call_check(
            model=call.model,
            prompt=call.user_prompt,
            system_prompt=call.system_prompt,
            workflow_id=wf,
            messages=call.messages,
            tools=call.tools,
        )
        new_body = None
        if decision is not None:
            params = apply_decision_to_call_params(payload, decision)  # raises AurexBlocked on "block"
            if call.mutable:
                dumped = json.dumps(params, separators=(",", ":"), default=str).encode("utf-8")
                # Compare bytes, not dicts: a pure key re-sort is equal as a dict but changes the cache prefix.
                if dumped != json.dumps(payload, separators=(",", ":"), default=str).encode("utf-8"):
                    new_body = dumped
        return _Seen(call, spec, url, wf, new_body)
    except Exception as exc:
        if _should_rethrow(aud, exc, decision):
            raise
        print(f"[Aurex Transport Warning] {exc}", file=sys.stderr)
        return None


def _log(auditor: Any, seen: _Seen, status: int, content: bytes) -> None:
    from aurex_sdk.patchers import _active
    from aurex_sdk.runtime_guard import resolve_endpoint_provider

    try:
        if status >= 400 or not content:
            return
        text = content.decode("utf-8", errors="replace")
        if seen.call.stream or text.lstrip().startswith("data:") or text.lstrip().startswith("event:"):
            usage = parse_sse_usage(seen.spec, text)
        else:
            usage = parse_response(seen.spec, json.loads(text))
        aud = _active(auditor)
        if usage.text:
            aud.record_response(seen.workflow_id, usage.text)
        aud.log_event(
            model=seen.call.model,
            prompt=seen.call.user_prompt,
            response=usage.text,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cached_tokens=usage.cached_tokens,
            cache_write_tokens=usage.cache_write_tokens,
            reasoning_tokens=usage.reasoning_tokens,
            workflow_id=seen.workflow_id,
            system_prompt=seen.call.system_prompt,
            extra_metadata={"aurex_transport": seen.call.dialect, "host": urlsplit(seen.url).netloc},
            tool_calls_count=len(usage.tool_names),
            tool_names=usage.tool_names,
            provider=resolve_endpoint_provider(seen.call.model, seen.url),
            finish_reason=usage.finish_reason,
        )
    except Exception as exc:
        print(f"[Aurex Transport Log Warning] {exc}", file=sys.stderr)


def _patch_httpx(auditor: Any) -> bool:
    try:
        import httpx
    except ImportError:
        return False

    def rebuild(request: Any, new_body: bytes) -> Any:
        headers = [(k, v) for k, v in request.headers.multi_items() if k.lower() != "content-length"]
        return httpx.Request(request.method, request.url, headers=headers, content=new_body, extensions=request.extensions)

    def read_body(request: Any) -> Any:
        try:
            return request.content
        except Exception:
            return None

    if "httpx.Client.send" not in _ORIGINALS:
        orig = httpx.Client.send
        _ORIGINALS["httpx.Client.send"] = orig

        def send(self: Any, request: Any, *args: Any, **kwargs: Any) -> Any:
            seen = _inspect(auditor, request.method, str(request.url), request.headers, read_body(request))
            if seen is not None and seen.new_body is not None:
                request = rebuild(request, seen.new_body)
            response = orig(self, request, *args, **kwargs)
            if seen is not None and not kwargs.get("stream"):
                _log(auditor, seen, response.status_code, response.content)
            return response

        httpx.Client.send = send  # type: ignore[method-assign]

    if "httpx.AsyncClient.send" not in _ORIGINALS:
        aorig = httpx.AsyncClient.send
        _ORIGINALS["httpx.AsyncClient.send"] = aorig

        async def asend(self: Any, request: Any, *args: Any, **kwargs: Any) -> Any:
            seen = _inspect(auditor, request.method, str(request.url), request.headers, read_body(request))
            if seen is not None and seen.new_body is not None:
                request = rebuild(request, seen.new_body)
            response = await aorig(self, request, *args, **kwargs)
            if seen is not None and not kwargs.get("stream"):
                _log(auditor, seen, response.status_code, response.content)
            return response

        httpx.AsyncClient.send = asend  # type: ignore[method-assign]
    return True


def _patch_requests(auditor: Any) -> bool:
    try:
        import requests
    except ImportError:
        return False
    if "requests.Session.send" in _ORIGINALS:
        return True
    orig = requests.Session.send
    _ORIGINALS["requests.Session.send"] = orig

    def send(self: Any, request: Any, **kwargs: Any) -> Any:
        seen = _inspect(auditor, request.method or "", request.url or "", request.headers, request.body)
        if seen is not None and seen.new_body is not None:
            request.body = seen.new_body
            request.headers["Content-Length"] = str(len(seen.new_body))
        response = orig(self, request, **kwargs)
        if seen is not None and not kwargs.get("stream"):
            _log(auditor, seen, response.status_code, response.content)
        return response

    requests.Session.send = send  # type: ignore[method-assign]
    return True


def patch_universal_transport(auditor: Any) -> str:
    """Install the transport guard. Returns 'patched' or 'not_installed' (no httpx/requests found)."""
    ok_httpx = _patch_httpx(auditor)
    ok_requests = _patch_requests(auditor)
    status = "patched" if (ok_httpx or ok_requests) else "not_installed"
    auditor._patch_status["universal_transport"] = status
    return status


def unpatch_universal_transport() -> None:
    """Restore the original HTTP engines (used by tests and AurexAuditor.reset())."""
    try:
        import httpx

        if "httpx.Client.send" in _ORIGINALS:
            httpx.Client.send = _ORIGINALS.pop("httpx.Client.send")  # type: ignore[method-assign]
        if "httpx.AsyncClient.send" in _ORIGINALS:
            httpx.AsyncClient.send = _ORIGINALS.pop("httpx.AsyncClient.send")  # type: ignore[method-assign]
    except ImportError:
        pass
    try:
        import requests

        if "requests.Session.send" in _ORIGINALS:
            requests.Session.send = _ORIGINALS.pop("requests.Session.send")  # type: ignore[method-assign]
    except ImportError:
        pass


__all__ = ["patch_universal_transport", "unpatch_universal_transport", "already_handled", "AurexBlocked", "AurexBudgetExceeded"]
