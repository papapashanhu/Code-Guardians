"""List the false positives in a strategy's rows.

The summary says how many there are; this says which samples they are
and what the sandbox reported about each, which is what tells a genuine
detection from a limit that fired on a correct program.
"""
from __future__ import annotations

import argparse
import csv
import collections
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

csv.field_size_limit(10_000_000)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--rows", type=str, default=str(ROOT / "results" / "dataset_comparison_rows.csv")
    )
    parser.add_argument("--strategy", type=str, default="dynamic")
    parser.add_argument("--limit", type=int, default=25)
    args = parser.parse_args()

    with Path(args.rows).open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))

    subset = [r for r in rows if r["strategy"] == args.strategy]
    false_positives = [
        r for r in subset if r["y_true"] == "False" and r["y_pred"] == "True"
    ]
    false_negatives = [
        r for r in subset if r["y_true"] == "True" and r["y_pred"] == "False"
    ]
    print(f"{args.strategy}: {len(false_positives)} false positives, "
          f"{len(false_negatives)} false negatives\n")

    print("=== by status ===")
    for status, count in collections.Counter(
        r.get("status", "") for r in false_positives
    ).most_common():
        print(f"  {status or '(none)':20s} {count}")

    print("\n=== false positives ===")
    for row in false_positives[: args.limit]:
        print(f"  {row['id']:30s} status={row.get('status', ''):12s} "
              f"detail={row.get('detail', '')[:80]!r}")

    if false_negatives:
        print("\n=== false negatives ===")
        for row in false_negatives[: args.limit]:
            print(f"  {row['id']:30s} status={row.get('status', ''):12s} "
                  f"detail={row.get('detail', '')[:80]!r}")


if __name__ == "__main__":
    main()
