"""Attribute the static stage's false positives to individual rules.

On the real-LLM set the cascade's precision is *below* the dynamic
stage's, and every false positive comes from the static stage.  This
script says which rule is responsible, and how many hallucinations each
rule convicts on its own -- the two numbers have to be weighed together
before a rule is kept, tightened or dropped.
"""
from __future__ import annotations

import collections
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# The rows carry code snippets, so a field can be far longer than the
# default 128 kB limit allows.
csv.field_size_limit(10_000_000)


def main() -> None:
    path = ROOT / "results" / "preexp_rows.csv"
    with path.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))

    cascade = [r for r in rows if r["strategy"] == "cascade"]
    static = [r for r in rows if r["strategy"] == "static"]

    # False positives: the cascade convicted a correct sample.
    fps = [r for r in cascade if r["y_true"] == "False" and r["y_pred"] == "True"]
    static_fp = [r for r in fps if r["decision"] == "static_decisive"]
    print(f"cascade false positives: {len(fps)}")
    print(f"  from the static stage: {len(static_fp)}")
    print(f"  from the sandbox:      {len(fps) - len(static_fp)}")

    # Which rule convicted each false positive?
    print("\n--- rules responsible for the static false positives ---")
    by_rule = collections.Counter()
    for row in static_fp:
        rules = [r.strip() for r in (row.get("detail") or "").split(",") if r.strip()]
        for rule in rules or ["(none)"]:
            by_rule[rule] += 1
    for rule, count in by_rule.most_common():
        print(f"  {rule:24s} {count}")

    # How many hallucinations does each rule convict on its own?
    print("\n--- what each rule buys us (static stage, real LLM data) ---")
    tp_by_rule = collections.Counter()
    fp_by_rule = collections.Counter()
    for row in static:
        if row["y_pred"] != "True":
            continue
        rules = [r.strip() for r in (row.get("detail") or "").split(",") if r.strip()]
        for rule in rules or ["(none)"]:
            if row["y_true"] == "True":
                tp_by_rule[rule] += 1
            else:
                fp_by_rule[rule] += 1

    print(f"  {'rule':24s} {'TP':>5s} {'FP':>5s}   verdict")
    for rule in sorted(set(tp_by_rule) | set(fp_by_rule)):
        tp = tp_by_rule.get(rule, 0)
        fp = fp_by_rule.get(rule, 0)
        if fp == 0:
            verdict = "keep (no false positives)"
        elif tp == 0:
            verdict = "DROP (only false positives)"
        elif tp >= fp:
            verdict = "keep (net positive)"
        else:
            verdict = "tighten (costs more than it saves)"
        print(f"  {rule:24s} {tp:5d} {fp:5d}   {verdict}")

    total_tp = sum(tp_by_rule.values())
    total_fp = sum(fp_by_rule.values())
    print(f"\n  static stage totals: TP={total_tp} FP={total_fp}")
    if total_tp + total_fp:
        print(f"  precision={total_tp / (total_tp + total_fp):.3f}")


if __name__ == "__main__":
    main()
