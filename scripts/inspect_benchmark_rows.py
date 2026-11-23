"""Inspect the structure of the CodeHalu benchmark rows.

The benchmark rows carry everything needed to build a real-LLM dataset:
the task statement, the test cases, the LLM-generated candidate solutions
and the task-level hallucination category.  This script just prints the
shape of one row so the extraction code can be written against the truth.
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BENCHMARKS = ROOT / "third_party" / "CodeHalu" / "benchmarks"


def parse_solutions(raw: object) -> list[str]:
    """Return the candidate solutions as a list of code strings.

    Rows store ``solutions`` in one of two shapes: a JSON-encoded list of
    strings, or (rarely) a bare code string.  Both are normalised here so
    downstream code never has to care.
    """
    if isinstance(raw, list):
        return [str(item) for item in raw]
    if isinstance(raw, str):
        text = raw.strip()
        if text.startswith("["):
            try:
                return [str(item) for item in json.loads(text)]
            except json.JSONDecodeError:
                pass
        return [raw]
    return []


def parse_solutions(raw: object) -> list[str]:
    """Return the candidate solutions as a list of code strings.

    Rows store ``solutions`` in one of two shapes: a JSON-encoded list of
    strings, or (rarely) a bare code string.  Both are normalised here so
    downstream code never has to care.
    """
    if isinstance(raw, list):
        return [str(item) for item in raw]
    if isinstance(raw, str):
        text = raw.strip()
        if text.startswith("["):
            try:
                return [str(item) for item in json.loads(text)]
            except json.JSONDecodeError:
                pass
        return [raw]
    return []


def main() -> None:
    path = sorted(BENCHMARKS.glob("*.json"))[0]
    rows = json.loads(path.read_text(encoding="utf-8"))
    print(f"file: {path.name}  rows: {len(rows)}")

    row = rows[0]
    for key in row:
        value = row[key]
        text = str(value)
        if len(text) > 160:
            text = text[:160] + " ..."
        print(f"  {key:16s} = {text}")

    print("\n--- solutions detail ---")
    solutions = parse_solutions(row["solutions"])
    print(f"count: {len(solutions)}")

    print("\n--- distinct task_ids ---")
    task_ids = {r["task_id"] for r in rows}
    print(f"unique task_ids: {len(task_ids)}")

    print("\n--- solutions per task (first 5 tasks) ---")
    by_task: dict[int, int] = {}
    for r in rows:
        by_task.setdefault(r["task_id"], len(parse_solutions(r["solutions"])))
    for task_id, count in list(by_task.items())[:5]:
        print(f"  task {task_id}: {count} solutions")

    print("\n--- halu_type values in this file ---")
    types = {r.get("halu_type") for r in rows}
    for t in sorted(types, key=str):
        count = sum(1 for r in rows if r.get("halu_type") == t)
        print(f"  {t!r}: {count}")


if __name__ == "__main__":
    main()
