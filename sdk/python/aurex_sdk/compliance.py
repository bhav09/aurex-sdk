"""`aurex compliance`: PII-free, tamper-evident audit report built only from the local ledger.

Answers an auditor's 4 questions with evidence:
  1. What was spent, on which providers/models?            -> totals + breakdowns
  2. Which guardrail stopped which call, and why?          -> guard_events (reason codes only)
  3. Did any raw prompt/response text get stored?          -> content_check (must be clean)
  4. Has the log been edited after the fact?               -> chain_head (SHA-256 hash chain; re-run to verify)
It never reads or prints prompt text. No network calls.
"""

from __future__ import annotations

import glob
import hashlib
import json
import os
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

RAW_TEXT_KEYS = ("prompt", "response", "messages", "prompt_text", "response_text", "system_prompt", "content")
GENESIS = "0" * 64


def find_ledger_files(ledger_path: str) -> List[str]:
    """The ledger can be one file or per-process files (ledger.123.jsonl). Return them in stable order."""
    if os.path.isfile(ledger_path):
        base, ext = os.path.splitext(ledger_path)
        return sorted({ledger_path, *glob.glob(f"{base}.*{ext}")})
    base, ext = os.path.splitext(ledger_path)
    return sorted(glob.glob(f"{base}.*{ext}"))


def _read_lines(files: List[str]) -> List[str]:
    lines: List[str] = []
    for f in files:
        with open(f, "r", encoding="utf-8") as fh:
            lines.extend(l.rstrip("\n") for l in fh if l.strip())
    return lines


def chain_head(lines: List[str]) -> str:
    """Hash chain: each line is hashed together with the previous hash. Editing any line changes the head."""
    head = GENESIS
    for line in lines:
        head = hashlib.sha256((head + line).encode("utf-8")).hexdigest()
    return head


def build_report(ledger_path: str, sdk_version: str = "unknown") -> Dict[str, Any]:
    files = find_ledger_files(ledger_path)
    lines = _read_lines(files)
    events: List[Dict[str, Any]] = []
    bad_lines = 0
    for line in lines:
        try:
            ev = json.loads(line)
            if isinstance(ev, dict):
                events.append(ev)
        except ValueError:
            bad_lines += 1

    guard = [e for e in events if e.get("cost_type") == "guard_block"]
    spend = [e for e in events if e.get("cost_type") != "guard_block"]
    leaks = Counter(k for e in events for k in RAW_TEXT_KEYS if isinstance(e.get(k), str) and e.get(k))
    stamps = sorted(e["timestamp"] for e in events if e.get("timestamp"))
    return {
        "report": "aurex-compliance",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "sdk_version": sdk_version,
        "ledger_files": [os.path.basename(f) for f in files],
        "period": {"from": stamps[0] if stamps else None, "to": stamps[-1] if stamps else None},
        "events": len(events),
        "unreadable_lines": bad_lines,
        "spend": {
            "total_usd": round(sum(float(e.get("cost") or 0) for e in spend), 6),
            "wasted_usd": round(sum(float(e.get("cost") or 0) for e in spend if e.get("cost_type") == "unfulfilled_spend"), 6),
            "by_provider": dict(Counter(e.get("provider", "unknown") for e in spend)),
            "by_model": dict(Counter(e.get("model", "unknown") for e in spend)),
            "outcomes": dict(Counter(e.get("outcome") or "unlabeled" for e in spend)),
        },
        "guard_events": {
            "count": len(guard),
            "by_reason": dict(Counter(e.get("error_code", "unknown") for e in guard)),
            "recent": [
                {
                    "time": e.get("timestamp"),
                    "workflow_id": e.get("workflow_id"),
                    "blocked_model": (e.get("extra_metadata") or {}).get("blocked_model"),
                    "reason": (e.get("extra_metadata") or {}).get("reason"),
                }
                for e in guard[-10:]
            ],
        },
        "content_check": {
            "raw_text_fields_found": dict(leaks),
            "status": "pass" if not leaks else "fail",
            "note": "Aurex stores SHA-256 hashes of prompts, never raw text. 'pass' means no raw text field was found.",
        },
        "tamper_evidence": {"algorithm": "sha256-chain", "lines": len(lines), "chain_head": chain_head(lines)},
        "data_residency": "Local ledger files only. Nothing is sent anywhere unless cloud_sync is turned on.",
    }


def verify_chain(ledger_path: str, expected_head: str) -> bool:
    return chain_head(_read_lines(find_ledger_files(ledger_path))) == expected_head


def format_report(report: Dict[str, Any]) -> str:
    g, s, c = report["guard_events"], report["spend"], report["content_check"]
    return "\n".join([
        "Aurex Compliance Report",
        f"  Period:        {report['period']['from']} -> {report['period']['to']}",
        f"  Events:        {report['events']} (unreadable lines: {report['unreadable_lines']})",
        f"  Total spend:   ${s['total_usd']:.4f}   Wasted: ${s['wasted_usd']:.4f}",
        f"  Guard blocks:  {g['count']}  {g['by_reason'] or ''}",
        f"  Raw text:      {c['status'].upper()}  {c['raw_text_fields_found'] or ''}",
        f"  Chain head:    {report['tamper_evidence']['chain_head']}",
        f"  Residency:     {report['data_residency']}",
    ])


def run(ledger: str, out: Optional[str], as_json: bool, verify: Optional[str], sdk_version: str) -> int:
    if verify:
        ok = verify_chain(ledger, verify)
        print("Chain OK: ledger matches the recorded head." if ok else "CHAIN MISMATCH: ledger was changed.")
        return 0 if ok else 1
    if not find_ledger_files(ledger):
        print(f"No ledger found at {ledger}. Run your app with Aurex first.")
        return 1
    report = build_report(ledger, sdk_version)
    if out:
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2)
    print(json.dumps(report, indent=2) if as_json else format_report(report))
    return 0 if report["content_check"]["status"] == "pass" else 2
