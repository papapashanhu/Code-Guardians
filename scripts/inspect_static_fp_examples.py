"""Show which decisive rule convicted each static false positive.

The cascade only convicts on its own when the static stage is decisive,
so the false positives of the cascade come from the *decisive* rules.  The
routing rules cannot convict: they only send a sample to the sandbox.

This script lists the decisive rules that misfired, with the code of one
example each, so the rule can be tightened on evidence rather than on
guesswork.
"""
from __future__ import annotations

import argparse
import collections
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

csv.field_size_limit(10_000_000)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rows", type=str, default="results/preexp_rows.csv")
    parser.add_argument("--samples", type=str, default="data/processed/realllm_labeled.jsonl")
    parser.add_argument("--show", type=int, default=2, help="每个规则显示几个例子")
    args = parser.parse_args()

    from src.data_utils import load_jsonl

    with Path(args.rows).open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))

    code_by_id = {s.id: s.code for s in load_jsonl(Path(args.samples))}

    cascade = [r for r in rows if r["strategy"] == "cascade"]
    fps = [
        r
        for r in cascade
        if r["y_true"] == "False"
        and r["y_pred"] == "True"
        and r["decision"] == "static_decisive"
    ]
    print(f"cascade false positives from the static stage: {len(fps)}")

    by_rule: dict[str, list[dict]] = collections.defaultdict(list)
    for row in fps:
        rules = [r.strip() for r in (row.get("detail") or "").split(",") if r.strip()]
        for rule in rules or ["(none)"]:
            by_rule[rule].append(row)

    print("\n--- decisive rules that misfired ---")
    for rule, items in sorted(by_rule.items(), key=lambda kv: -len(kv[1])):
        print(f"\n{rule}: {len(items)} false positives")
        for row in items[: args.show]:
            code = code_by_id.get(row["id"], "")
            print(f"  {row['id']}  score={row.get('static_score')}")
            for line in code.split("\n")[:8]:
                print(f"    | {line}")

    print("\n--- all decisive rules, with their severity in the analyser ---")
    from src.static_analyzer import analyze_code

    probe = "def f():\n    return undefined_name\n"
    result = analyze_code(probe)
    for finding in result.findings:
        print(f"  {finding.rule:24s} severity={finding.severity:10s} score={finding.score}")


if __name__ == "__main__":
    main()
