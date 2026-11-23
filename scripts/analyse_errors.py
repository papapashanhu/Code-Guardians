"""Break down where the dynamic and cascade stages go wrong.

On the real-LLM set the hallucination rate is only 15%, so a stage that
flags too much turns many correct samples into false positives.  This
script groups the false positives by the reason the sandbox gave, which
says whether the problem is a real defect in the detector or a labelling
convention that disagrees with the runtime behaviour.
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

    for strategy in ("dynamic", "cascade"):
        subset = [r for r in rows if r["strategy"] == strategy]
        if not subset:
            continue

        print(f"\n=== {strategy} ===")
        print(f"rows: {len(subset)}")

        fp = [r for r in subset if r["y_true"] == "False" and r["y_pred"] == "True"]
        fn = [r for r in subset if r["y_true"] == "True" and r["y_pred"] == "False"]

        print(f"false positives: {len(fp)}")
        reasons = collections.Counter(r["decision"] for r in fp)
        for reason, count in reasons.most_common():
            print(f"  {reason:22s} {count}")

        print(f"false negatives: {len(fn)}")
        fn_reasons = collections.Counter(r["decision"] for r in fn)
        for reason, count in fn_reasons.most_common():
            print(f"  {reason:22s} {count}")

        if fp:
            print("\nsample false positives:")
            for row in fp[:6]:
                detail = (row.get("detail") or "")[:110]
                print(f"  {row['id']:14s} {row['decision']:16s} {detail}")


if __name__ == "__main__":
    main()
