"""Print the Pareto frontier as a compact table.

Keeps the console output short on purpose: the sweep's real output is
``results/pareto_frontier.json``, and a table is enough to judge it.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    path = ROOT / "results" / "pareto_frontier.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    sweep = payload["sweep"]
    baseline = payload["baseline"]

    print("=== cascade threshold sweep ===")
    header = (
        f"{'thr':>6} {'sandbox':>8} {'prec':>7} {'recall':>7} {'f1':>7} "
        f"{'tp':>5} {'fp':>5} {'fn':>5} {'mean_ms':>9}"
    )
    print(header)
    print("-" * len(header))
    for row in sweep:
        print(
            f"{row['threshold']:>6} {row['sandbox_rate']:>8.4f} "
            f"{row['precision']:>7.4f} {row['recall']:>7.4f} {row['f1']:>7.4f} "
            f"{row['tp']:>5} {row['fp']:>5} {row['fn']:>5} {row['mean_ms']:>9.1f}"
        )

    print("\n=== pure-dynamic baseline ===")
    print(
        f"{'---':>6} {baseline['sandbox_rate']:>8.4f} "
        f"{baseline['precision']:>7.4f} {baseline['recall']:>7.4f} "
        f"{baseline['f1']:>7.4f} {baseline['tp']:>5} {baseline['fp']:>5} "
        f"{baseline['fn']:>5} {baseline['mean_ms']:>9.1f}"
    )


if __name__ == "__main__":
    main()
