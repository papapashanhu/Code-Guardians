"""Compare the static stage's verdicts with the experiment's.

The rule-level false-positive check looks at samples the static stage
convicts on its own.  The experiment's precision counts something
slightly different: every sample the cascade convicted, including the
ones it convicted through the sandbox.

On the injected set the two disagree -- the experiment reports a
precision of 0.92 while the rule-level check finds no false positives.
This script finds out which samples are responsible.
"""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

csv.field_size_limit(10_000_000)

from src.cascade import run_static  # noqa: E402
from src.data_utils import load_jsonl  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--rows", type=str, default="results/dataset_comparison_rows.csv")
    parser.add_argument(
        "--dataset",
        type=str,
        default=str(ROOT / "data" / "processed" / "preexp_verified.jsonl"),
    )
    args = parser.parse_args()

    rows_path = Path(args.rows)
    if not rows_path.exists():
        print(f"{rows_path} does not exist; run run_dataset_comparison.py first")
        return

    with rows_path.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))

    samples = {s.id: s for s in load_jsonl(Path(args.dataset))}

    print(f"{len(rows)} rows from {rows_path}\n")

    for strategy in ("static", "cascade", "dynamic"):
        subset = [r for r in rows if r["strategy"] == strategy]
        if not subset:
            continue
        false_positives = [
            r for r in subset if r["y_true"] == "False" and r["y_pred"] == "True"
        ]
        print(f"=== {strategy}: {len(false_positives)} false positives ===")
        for row in false_positives[:8]:
            sample = samples.get(row["id"])
            decisive = ""
            if sample is not None:
                static = run_static(sample)
                rules = [f.rule for f in static.findings if f.severity == "decisive"]
                decisive = f"  static_decisive={rules}"
            print(f"  {row['id']:32s} detail={row.get('detail', '')}{decisive}")
        print()


if __name__ == "__main__":
    main()
