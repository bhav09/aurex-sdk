"""Agent pre-flight lint, compliance report, and guard-block audit trail."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from aurex_sdk import AurexAuditor, AurexBlocked, AurexBudgetExceeded, AurexConfig
from aurex_sdk.compliance import build_report, chain_head, verify_chain
from aurex_sdk.lint import lint_paths, lint_text


@pytest.fixture(autouse=True)
def _clean():
    AurexAuditor.reset()
    yield
    AurexAuditor.reset()


def test_lint_flags_dynamic_system_prompt():
    code = 'msgs = [{"role": "system", "content": f"Today is {datetime.now()}. Be helpful."}]\n'
    assert [f.rule for f in lint_text("a.py", code)] == ["AUREX001"]


def test_lint_clean_system_prompt_is_ok():
    code = 'msgs = [{"role": "system", "content": "Be helpful."}, {"role": "user", "content": f"Date {datetime.now()}"}]\n'
    assert "AUREX001" not in [f.rule for f in lint_text("a.py", code)]


def test_lint_flags_endless_retry_loop():
    code = "while True:\n    r = client.chat.completions.create(model='m', max_tokens=5, messages=m)\n"
    assert "AUREX002" in [f.rule for f in lint_text("a.py", code)]


def test_lint_allows_capped_retry_loop():
    code = "while attempt < 3:\n    r = client.chat.completions.create(model='m', max_tokens=5, messages=m)\n"
    assert "AUREX002" not in [f.rule for f in lint_text("a.py", code)]


def test_lint_flags_missing_output_cap_multiline():
    code = "r = client.chat.completions.create(\n    model='m',\n    messages=m,\n)\n"
    assert "AUREX003" in [f.rule for f in lint_text("a.py", code)]
    ok = "r = client.chat.completions.create(\n    model='m',\n    max_tokens=100,\n    messages=m,\n)\n"
    assert "AUREX003" not in [f.rule for f in lint_text("a.py", ok)]


def test_lint_typescript_and_project_level_rule(tmp_path: Path):
    (tmp_path / "agent.ts").write_text("const r = await client.messages.create({ model: 'x', messages });\n")
    rules = {f.rule for f in lint_paths([str(tmp_path)])}
    assert {"AUREX003", "AUREX004"} <= rules
    (tmp_path / "boot.ts").write_text("import { AurexAuditor } from 'aurex-sdk';\n")
    assert "AUREX004" not in {f.rule for f in lint_paths([str(tmp_path)])}


def test_lint_skips_node_modules(tmp_path: Path):
    nm = tmp_path / "node_modules" / "x"
    nm.mkdir(parents=True)
    (nm / "a.js").write_text("client.chat.completions.create({})\n")
    assert lint_paths([str(tmp_path)]) == []


def _ledger_auditor(tmp_path: Path, **kw):
    path = tmp_path / "ledger.jsonl"
    cfg = dict(ledger_path=str(path), per_process_ledger=False, local_only=True)
    cfg.update(kw)
    return AurexAuditor(AurexConfig(**cfg)), path


def test_block_is_recorded_as_guard_event_without_prompt_text(tmp_path: Path):
    aud, path = _ledger_auditor(tmp_path, budget_guard={"max_cost_per_session": 0.0001, "on_budget_exceeded": "throw"})
    with pytest.raises((AurexBlocked, AurexBudgetExceeded)):
        aud.pre_call_check(model="gpt-4o", prompt="SECRET-CUSTOMER-TEXT " * 4000, workflow_id="wf-1")
    aud.flush()
    text = path.read_text()
    assert "guard_block" in text
    assert "SECRET-CUSTOMER-TEXT" not in text
    report = build_report(str(path))
    assert report["guard_events"]["count"] == 1
    assert report["content_check"]["status"] == "pass"


def test_chain_head_detects_tampering(tmp_path: Path):
    aud, path = _ledger_auditor(tmp_path)
    for i in range(3):
        aud.log_event(model="gpt-4o-mini", input_tokens=10 + i, output_tokens=2, workflow_id="w")
    aud.flush()
    head = build_report(str(path))["tamper_evidence"]["chain_head"]
    assert verify_chain(str(path), head)
    path.write_text(path.read_text().replace('"input_tokens": 10', '"input_tokens": 99', 1).replace('"input_tokens":10', '"input_tokens":99', 1))
    assert not verify_chain(str(path), head)


def test_content_check_fails_if_raw_text_present(tmp_path: Path):
    p = tmp_path / "l.jsonl"
    p.write_text(json.dumps({"model": "m", "cost": 0.1, "prompt": "my private data"}) + "\n")
    assert build_report(str(p))["content_check"]["status"] == "fail"
    assert chain_head([]) == "0" * 64


def test_cli_lint_and_compliance_commands(tmp_path: Path):
    src = tmp_path / "bad.py"
    src.write_text("while True:\n    client.chat.completions.create(model='m', messages=m)\n")
    root = Path(__file__).resolve().parents[1]
    env = {"PYTHONPATH": str(root), "PATH": "/usr/bin:/bin"}
    out = subprocess.run([sys.executable, "-m", "aurex_sdk.cli", "lint", str(src), "--fail-on-findings"], capture_output=True, text=True, env=env)
    assert out.returncode == 1 and "AUREX002" in out.stdout
    out = subprocess.run([sys.executable, "-m", "aurex_sdk.cli", "dialects"], capture_output=True, text=True, env=env)
    assert "anthropic_messages" in out.stdout and out.returncode == 0
    out = subprocess.run([sys.executable, "-m", "aurex_sdk.cli", "compliance", "--ledger", str(tmp_path / "none.jsonl")], capture_output=True, text=True, env=env)
    assert out.returncode == 1


def _tool_turn(i: int, args: str):
    return [
        {"role": "user", "content": "fix it"},
        {"role": "assistant", "content": None, "tool_calls": [{"id": str(i), "type": "function", "function": {"name": "file_editor", "arguments": args}}]},
    ]


def test_same_tool_with_different_arguments_is_progress_not_a_loop():
    aud = AurexAuditor(AurexConfig(storage_mode="memory", local_only=True, enable_loop_guard=True))
    for i in range(6):
        d = aud.pre_call_check(model="gpt-4o-mini", messages=_tool_turn(i, f'{{"path":"f{i}.py","cmd":"view"}}'), workflow_id="wf-diff")
        assert d.action == "proceed", f"false positive at call {i}"


def test_same_tool_with_identical_arguments_is_still_blocked():
    aud = AurexAuditor(AurexConfig(storage_mode="memory", local_only=True, enable_loop_guard=True))
    actions = [
        aud.pre_call_check(model="gpt-4o-mini", messages=_tool_turn(i, '{"path":"f.py","cmd":"view"}'), workflow_id="wf-same").action
        for i in range(4)
    ]
    assert "block" in actions


def test_otel_span_carries_standard_gen_ai_attributes():
    pytest.importorskip("opentelemetry.sdk.trace")
    from opentelemetry import trace
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    trace.set_tracer_provider(provider)
    aud = AurexAuditor(AurexConfig(storage_mode="memory", local_only=True, otel_export=True))
    aud.log_event(model="gpt-4o-mini", input_tokens=100, output_tokens=20, workflow_id="otel-wf", provider="openai")
    attrs = [dict(s.attributes) for s in exporter.get_finished_spans() if s.name == "llm_call"]
    assert attrs, "no llm_call span exported"
    a = attrs[-1]
    assert a["gen_ai.system"] == "openai" and a["gen_ai.usage.input_tokens"] == 100
    assert a["gen_ai.request.model"] == "gpt-4o-mini" and "aurex.cost_usd" in a
