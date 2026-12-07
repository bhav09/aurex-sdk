"""`aurex lint`: static pre-flight check coding agents (and humans) run BEFORE a PR is opened.

Finds the 4 mistakes that silently cost money in LLM code (Python, TypeScript, JavaScript):
  AUREX001  dynamic value (time, uuid, random) inside a system prompt -> breaks the prompt cache
  AUREX002  `while True` retry loop around an LLM call with no attempt cap -> runaway spend
  AUREX003  LLM call with no output cap (max_tokens) -> unbounded output / reasoning bill
  AUREX004  LLM calls exist but Aurex is never initialised anywhere in the scanned code
Plain regex rules on purpose: fast, no dependencies, easy to read and extend.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable, List

EXTENSIONS = {".py", ".ts", ".tsx", ".js", ".jsx", ".mjs"}
SKIP_DIRS = {"node_modules", ".git", ".venv", "venv", "dist", "build", "__pycache__", ".next", "site-packages"}

_LLM_CALL = re.compile(
    r"(chat\.completions\.create|\.messages\.(create|stream)|responses\.create|generate_content|generateContent|"
    r"litellm\.(a)?completion|\.chat\(\s*model)"
)
_DYNAMIC = re.compile(r"(datetime\.(now|utcnow)|time\.time\(|uuid\.?uuid[14]|uuid4\(|random\.|new Date\(|Date\.now\(|crypto\.randomUUID|Math\.random)")
_SYSTEM_HINT = re.compile(r"(system|SYSTEM_PROMPT|instructions)", re.IGNORECASE)
_OUTPUT_CAP = re.compile(r"(max_tokens|max_completion_tokens|max_output_tokens|maxOutputTokens|maxTokens|max_new_tokens)")
_RETRY_CAP = re.compile(r"(attempt|retries|retry|max_retries|max_attempts|MAX_|range\(|tries|\bi\s*[<+]=?|\bbreak\b)")
_AUREX = re.compile(r"(aurex_sdk|aurex-sdk|AurexAuditor)")


@dataclass
class Finding:
    rule: str
    path: str
    line: int
    message: str
    fix: str


def _iter_files(paths: Iterable[str]) -> Iterable[Path]:
    for raw in paths:
        p = Path(raw)
        if p.is_file() and p.suffix in EXTENSIONS:
            yield p
        elif p.is_dir():
            for f in sorted(p.rglob("*")):
                if f.suffix in EXTENSIONS and f.is_file() and not (set(f.parts) & SKIP_DIRS):
                    yield f


def _call_block(lines: List[str], start: int, span: int = 20) -> str:
    """Text of one call: from its first line until parentheses balance (capped)."""
    depth, out = 0, []
    for ln in lines[start : start + span]:
        out.append(ln)
        depth += ln.count("(") - ln.count(")")
        if depth <= 0 and "(" in "".join(out):
            break
    return "\n".join(out)


_ROLE_SPLIT = re.compile(r"""role["']?\s*[:=]\s*["']""")


def _dynamic_in_system(lines: List[str], i: int) -> bool:
    """True when the changing value sits in a system/developer prompt (not in a user message)."""
    line = lines[i]
    if "role" in line:
        segments = _ROLE_SPLIT.split(line)[1:]
        return any(seg.startswith(("system", "developer")) and _DYNAMIC.search(seg) for seg in segments)
    window = "\n".join(lines[max(0, i - 2) : i + 1])
    return bool(_SYSTEM_HINT.search(window)) and '"user"' not in window and "'user'" not in window


def lint_text(path: str, text: str) -> List[Finding]:
    lines = text.splitlines()
    found: List[Finding] = []
    for i, line in enumerate(lines):
        if _DYNAMIC.search(line) and _dynamic_in_system(lines, i):
            found.append(Finding(
                "AUREX001", path, i + 1,
                "Changing value (time/uuid/random) inside a system prompt. Every call gets a new prefix, so the provider cache never hits.",
                "Keep the system prompt fixed. Put the date or id at the END of the last user message instead.",
            ))
        if re.search(r"\bwhile\s+(True|true|1)\b|for\s*\(\s*;\s*;\s*\)", line):
            body = "\n".join(lines[i + 1 : i + 16])
            if _LLM_CALL.search(body) and not _RETRY_CAP.search(body):
                found.append(Finding(
                    "AUREX002", path, i + 1,
                    "Endless loop around an LLM call with no attempt counter. A stuck agent will keep paying.",
                    "Add a max attempts number, or set AurexConfig(enable_loop_guard=True, budget_guard={...}).",
                ))
        if _LLM_CALL.search(line) and not line.lstrip().startswith(("#", "//", "import", "from")):
            block = _call_block(lines, i)
            if "(" in block and not _OUTPUT_CAP.search(block):
                found.append(Finding(
                    "AUREX003", path, i + 1,
                    "LLM call has no output cap. Long answers or hidden reasoning can bill far more than expected.",
                    "Pass max_tokens (or max_completion_tokens / max_output_tokens), and set budget_guard max_thinking_tokens.",
                ))
    return found


def lint_paths(paths: Iterable[str]) -> List[Finding]:
    findings: List[Finding] = []
    llm_files, aurex_seen = [], False
    for f in _iter_files(paths):
        try:
            text = f.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if _AUREX.search(text):
            aurex_seen = True
        if _LLM_CALL.search(text):
            llm_files.append(f)
        findings.extend(lint_text(str(f), text))
    if llm_files and not aurex_seen:
        findings.append(Finding(
            "AUREX004", str(llm_files[0]), 1,
            "This code calls an LLM but Aurex is not set up anywhere in the scanned files.",
            "Add 2 lines at startup: `auditor = AurexAuditor(AurexConfig(...)); patch_all(auditor)` (Python) or `AurexAuditor.getInstance(...); await auditor.patchAll()` (Node).",
        ))
    return findings


def format_findings(findings: List[Finding], as_json: bool = False) -> str:
    if as_json:
        return json.dumps([asdict(f) for f in findings], indent=2)
    if not findings:
        return "Aurex lint: no cost problems found."
    rows = [f"{f.path}:{f.line}  {f.rule}  {f.message}\n    fix: {f.fix}" for f in findings]
    return "\n".join(rows) + f"\n\nAurex lint: {len(findings)} issue(s) found."
