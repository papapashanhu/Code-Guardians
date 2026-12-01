"""Print the budget frontier of both datasets.

The budget frontier answers a question a threshold sweep cannot: given
that only a fraction of the samples may be executed, which ones should
be executed?  This prints the frontier and the baseline it is measured
against.
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    for tag in ("injected", "realllm"):
        path = ROOT / "results" / f"budget_frontier_{tag}.json"
        if not path.exists():
            print(f"{tag}: no frontier file")
            continue
        payload = json.loads(path.read_text(encoding="utf-8"))
        baseline = payload["baseline"]
        frontier = payload["frontier"]

        print("=" * 74)
        print(f"{tag}")
        print(
            f"  baseline (execute everything): "
            f"P={baseline['precision']:.4f} R={baseline['recall']:.4f} "
            f"F1={baseline['f1']:.4f}"
        )
        print()
        header = f"  {'budget':>7s} {'executed':>9s} {'P':>7s} {'R':>7s} {'F1':>7s}"
        print(header)
        print("  " + "-" * (len(header) - 2))
        for row in frontier:
            mark = ""
            if row["f1"] >= baseline["f1"] - 1e-9:
                mark = "  <- matches the baseline"
            print(
                f"  {row['budget']:7.2f} {row['sandbox_rate']:9.4f} "
                f"{row['precision']:7.4f} {row['recall']:7.4f} "
                f"{row['f1']:7.4f}{mark}"
            )
        print()


if __name__ == "__main__":
    main()
