"""Measure the static stage's false-positive rate on real reference solutions.

The static stage may only convict a sample on a *decisive* finding.  This
script measures, over every unique task in the CodeHalu benchmark, how often
the static stage would have rejected a known-good reference solution.
"""
from __future__ import annotations

import argparse
import collections
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.static_analyzer import analyze_code  # noqa: E402


def iter_reference_solutions() -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    bench = ROOT / "third_party" / "CodeHalu" / "benchmarks"
    for path in sorted(bench.glob("*.json")):
        with path.open(encoding="utf-8") as handle:
            rows = json.load(handle)
        seen: set = set()
        for row in rows:
            task_id = row.get("task_id")
            if task_id in seen:
                continue
            seen.add(task_id)
            solutions = row.get("solutions")
            if isinstance(solutions, str):
                try:
                    solutions = json.loads(solutions)
                except json.JSONDecodeError:
                    solutions = None
            if not solutions:
                continue
            out.append((path.name, str(solutions[0])))
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", type=str, default="")
    args = parser.parse_args()

    rule_counts: collections.Counter = collections.Counter()
    total = 0
    convicted = 0
    per_file: dict = {}

    for filename, code in iter_reference_solutions():
        total += 1
        result = analyze_code(code)
        for finding in result.findings:
            rule_counts[finding.rule] += 1
        entry = per_file.setdefault(filename, [0, 0])
        entry[0] += 1
        if result.decisive:
            convicted += 1
            entry[1] += 1

    print(f"unique reference solutions : {total}")
    print(f"statically convicted (FP)   : {convicted} ({100.0 * convicted / max(1, total):.1f}%)")
    print("\nrule hit counts:")
    for rule, count in rule_counts.most_common():
        print(f"  {rule:24s} {count:5d} ({100.0 * count / max(1, total):.1f}%)")
    print("\nper benchmark file (convicted / total):")
    for filename, (n, bad) in sorted(per_file.items()):
        print(f"  {filename:44s} {bad:4d} / {n:4d}")

    if args.json:
        Path(args.json).write_text(
            json.dumps(
                {
                    "total": total,
                    "convicted": convicted,
                    "fp_rate": convicted / max(1, total),
                    "rule_counts": dict(rule_counts),
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )


if __name__ == "__main__":
    main()
