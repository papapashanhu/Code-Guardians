"""Check that the budget frontier does not depend on an arbitrary constant.

The risk score that decides which samples get the budget mixes two
sources: a decisive score (which is on a 0.90-1.00 scale) and a routing
score (which is on a 0.30-0.60 scale).  The routing score is scaled down
first, by a factor chosen to look reasonable.

A number chosen to look reasonable is not evidence.  This script sweeps
the factor over a wide range -- including the two extremes, where the
factor is 0 (uncertain findings are ignored) and 1 (they count as much
as a decisive finding) -- and reports how much the frontier moves.

If the frontier barely moves, the constant does not matter and the
result is not an artefact of the choice.

Output
------
``results/frontier_sensitivity.json``   the sweep
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from experiments.run_budget_frontier import collect, dynamic_baseline, replay  # noqa: E402
from src.data_utils import PROCESSED_DIR, load_jsonl  # noqa: E402

#: The factor is swept from "uncertain findings are ignored" to
#: "uncertain findings count as much as a decisive one".
WEIGHTS = [0.0, 0.1, 0.25, 0.5, 0.75, 1.0, 2.0, 5.0]

BUDGETS = [0.0, 0.1, 0.2, 0.4, 0.6, 0.8, 0.9, 1.0]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dataset",
        type=str,
        default=str(PROCESSED_DIR / "realllm_labeled.jsonl"),
    )
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument("--workers", type=int, default=12)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument(
        "--output",
        type=str,
        default=str(ROOT / "results" / "frontier_sensitivity.json"),
    )
    args = parser.parse_args()

    samples = load_jsonl(Path(args.dataset))
    if args.limit:
        samples = samples[: args.limit]
    print(f"{len(samples)} samples from {args.dataset}")

    payload = {"dataset": args.dataset, "sweep": []}

    print("\n=== uncertain-weight sensitivity ===")
    print(f"{'weight':>7} {'budget':>7} {'sandbox':>8} {'prec':>7} {'recall':>7} {'f1':>7}")
    print("-" * 52)

    for weight in WEIGHTS:
        records = collect(samples, timeout_s=args.timeout, workers=args.workers, uncertain_weight=weight)
        baseline = dynamic_baseline(records)
        frontier = [replay(records, budget) for budget in BUDGETS]
        matching = [row for row in frontier if row["f1"] >= baseline["f1"] - 1e-9]
        budget_to_match = min(matching, key=lambda row: row["sandbox_rate"]) if matching else None

        payload["sweep"].append(
            {
                "uncertain_weight": weight,
                "baseline_f1": baseline["f1"],
                "budget_to_match": budget_to_match["sandbox_rate"] if budget_to_match else None,
                "frontier": frontier,
            }
        )

        for row in frontier:
            print(
                f"{weight:>7.2f} {row['budget']:>7.2f} {row['sandbox_rate']:>8.4f} "
                f"{row['precision']:>7.4f} {row['recall']:>7.4f} {row['f1']:>7.4f}"
            )
        print()

    # How much does the frontier actually move?
    budgets = [row["budget_to_match"] for row in payload["sweep"]]
    present = [b for b in budgets if b is not None]
    if present:
        spread = max(present) - min(present)
        print("=== verdict ===")
        print(f"  budget-to-match ranges from {min(present):.4f} to {max(present):.4f}")
        print(f"  spread: {spread:.4f}")
        if spread <= 0.02:
            print(
                "  ROBUST: the frontier barely moves.  The result is not an "
                "artefact of the weight, and the constant does not need "
                "justifying."
            )
        else:
            print(
                "  SENSITIVE: the frontier moves with the weight.  The "
                "constant would have to be justified, or the result "
                "reported with its range."
            )
    else:
        print("=== verdict ===")
        print("  no weight reaches the baseline's F1")

    out = Path(args.output)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nwrote {out}")


if __name__ == "__main__":
    main()
