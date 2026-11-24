"""Find the samples whose verdict changed between two experiment runs.

The comparison runs wrote per-sample rows.  Diffing two runs of the
same dataset shows exactly which samples flipped, and in which
direction, instead of leaving the difference to be inferred from the
summary numbers.
"""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

csv.field_size_limit(10_000_000)


def load(path: Path) -> dict:
    with path.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    return {(row["strategy"], row["id"]): row for row in rows}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--old", type=str, required=True)
    parser.add_argument("--new", type=str, required=True)
    parser.add_argument("--limit", type=int, default=25)
    args = parser.parse_args()

    old = load(Path(args.old))
    new = load(Path(args.new))

    shared = set(old) & set(new)
    changed = [(key, old[key], new[key]) for key in shared if old[key] != new[key]]

    print(f"{len(shared)} shared rows, {len(changed)} changed\n")

    by_strategy: dict[str, int] = {}
    for (strategy, _), _, _ in changed:
        by_strategy[strategy] = by_strategy.get(strategy, 0) + 1
    print(f"changes per strategy: {by_strategy}\n")

    for key, before, after in changed[: args.limit]:
        strategy, sample_id = key
        print(f"  {strategy:8s} {sample_id}")
        for field in ("y_true", "y_pred", "status", "detail", "elapsed_ms"):
            if before.get(field) != after.get(field):
                print(
                    f"      {field}: {before.get(field)!r} -> {after.get(field)!r}"
                )


if __name__ == "__main__":
    main()
