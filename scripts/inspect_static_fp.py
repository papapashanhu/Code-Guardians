"""Print reference solutions that the static analyser wrongly convicts.

A decisive rule that fires on a *correct* reference solution is a false
positive, and because decisive findings skip the sandbox entirely, each one
is a guaranteed wrong verdict.  The new recursion / overflow rules therefore
have to be inspected by hand rather than by rate alone.
"""
from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.static_analyzer import analyze_code  # noqa: E402

BENCHMARKS = ROOT / "third_party" / "CodeHalu" / "benchmarks"
RULE = sys.argv[1] if len(sys.argv) > 1 else "unbounded_recursion"
SHOW = 8


def solutions_of(row: dict) -> list[str]:
    raw = row.get("solutions") or []
    if isinstance(raw, str):
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return []
    return list(raw)


def enclosing_function(code: str, line: int) -> str | None:
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return None
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            end = node.end_lineno or node.lineno
            if node.lineno <= line <= end:
                return ast.get_source_segment(code, node)
    return None


def main() -> None:
    shown = 0
    total = 0
    seen_codes: set[str] = set()
    for path in sorted(BENCHMARKS.glob("*.json")):
        rows = json.loads(path.read_text(encoding="utf-8"))
        for row in rows:
            for code in solutions_of(row)[:1]:
                if code in seen_codes:
                    continue
                seen_codes.add(code)
                findings = [f for f in analyze_code(code).findings if f.rule == RULE]
                if not findings:
                    continue
                total += 1
                if shown >= SHOW:
                    continue
                shown += 1
                hit = findings[0]
                print("=" * 70)
                print(f"{path.name}  task={row.get('task_id')}  line={hit.line}")
                snippet = enclosing_function(code, hit.line)
                print(snippet if snippet else code[:400])
    print("=" * 70)
    print(f"rule {RULE!r}: {total} reference solutions convicted")


if __name__ == "__main__":
    main()
