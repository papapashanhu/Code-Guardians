"""Simulate dropping the static rules that only produce false positives.

The attribution shows three rules that convict nothing on the real-LLM
set but still produce false positives: ``open_without_with``,
``while_true_no_break`` and ``unbounded_recursion``.  They are all
*routing* signals -- suspicious but legal -- and on real model output
"legal but sloppy" is the common case.

Dropping a rule changes what the cascade does: a sample that the static
stage convicted on its own is sent to the sandbox instead, and the
sandbox then decides.  This script replays the sweep with that
behaviour and reports what the cascade would look like.

The replay assumes the sandbox would have reached the same verdict it
reached for the samples the cascade already sent there -- that is the
measured behaviour of the dynamic stage, not an assumption about the
code.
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

#: Routing signals that never convicted a real hallucination but did
#: misjudge correct code.
DEFAULT_DROP = (
    "open_without_with",
    "while_true_no_break",
    "unbounded_recursion",
)


def _rules(row: dict) -> set[str]:
    return {r.strip() for r in (row.get("detail") or "").split(",") if r.strip()}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rows", type=str, default="results/preexp_rows.csv")
    parser.add_argument("--drop", type=str, default=",".join(DEFAULT_DROP))
    args = parser.parse_args()

    drop = {r.strip() for r in args.drop.split(",") if r.strip()}

    with Path(args.rows).open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))

    cascade = [r for r in rows if r["strategy"] == "cascade"]
    dynamic = {r["id"]: r for r in rows if r["strategy"] == "dynamic"}

    def replay(dropped: set[str], label: str) -> None:
        tp = fp = fn = tn = 0
        sandbox_needed = 0
        for row in cascade:
            id_ = row["id"]
            truth = row["y_true"] == "True"

            if row["decision"] == "static_decisive" and (_rules(row) & dropped):
                # The decisive finding is gone.  The cascade would fall
                # back to the sandbox, and the sandbox's verdict for this
                # sample is the one the dynamic strategy recorded.
                dyn = dynamic.get(id_)
                if dyn is None:
                    convicted = row["y_pred"] == "True"
                else:
                    convicted = dyn["y_pred"] == "True"
                sandbox_needed += 1
            else:
                convicted = row["y_pred"] == "True"

            if truth:
                if convicted:
                    tp += 1
                else:
                    fn += 1
            else:
                if convicted:
                    fp += 1
                else:
                    tn += 1

        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = (
            2 * precision * recall / (precision + recall)
            if precision + recall
            else 0.0
        )
        print(
            f"  {label:7s} TP={tp:4d} FP={fp:3d} FN={fn:3d} TN={tn:4d} "
            f"P={precision:.4f} R={recall:.4f} F1={f1:.4f}  "
            f"sandbox={sandbox_needed}"
        )

    print("=== cascade ===")
    replay(set(), "before")
    replay(drop, "after")

    print("\n=== static stage (rules disabled entirely) ===")
    static = [r for r in rows if r["strategy"] == "static"]
    for label, dropped in (("before", set()), ("after", drop)):
        tp = fp = fn = tn = 0
        for row in static:
            truth = row["y_true"] == "True"
            rules = _rules(row)
            convicted = row["y_pred"] == "True"
            if convicted and (rules & dropped):
                # The rule that convicted it is gone; the remaining rules
                # have to carry the verdict on their own.
                remaining = rules - dropped
                score = float(row.get("static_score") or 0.0)
                convicted = bool(remaining) and score >= 0.8
            if truth:
                if convicted:
                    tp += 1
                else:
                    fn += 1
            else:
                if convicted:
                    fp += 1
                else:
                    tn += 1

        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = (
            2 * precision * recall / (precision + recall)
            if precision + recall
            else 0.0
        )
        print(
            f"  {label:7s} TP={tp:4d} FP={fp:3d} FN={fn:3d} TN={tn:4d} "
            f"P={precision:.4f} R={recall:.4f} F1={f1:.4f}"
        )

    print(f"\ndropped rules: {sorted(drop)}")


if __name__ == "__main__":
    main()
