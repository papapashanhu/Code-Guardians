"""Check that the frontier's conclusion does not depend on an arbitrary constant.

The budget frontier ranks samples by a risk score that mixes the
decisive score with a discounted routing score.  The discount
(``UNCERTAIN_WEIGHT``) is a constant nobody derived, so the result must
not depend on it.

This script re-runs the frontier for several values of the discount and
checks that the reported conclusion -- the budget needed to reach the
pure-dynamic baseline -- does not move.

A result that only holds for one hand-picked constant is not a result.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from experiments import run_budget_frontier as frontier  # noqa: E402
from src.data_utils import PROCESSED_DIR, load_jsonl  # noqa: E402

WEIGHTS = [0.0, 0.25, 0.5, 0.75, 1.0]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dataset",
        type=str,
        default=str(PROCESSED_DIR / "preexp_verified.jsonl"),
    )
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument("--workers", type=int, default=12)
    args = parser.parse_args()

    samples = load_jsonl(Path(args.dataset))
    print(f"{len(samples)} samples from {args.dataset}")

    original = frontier.UNCERTAIN_WEIGHT
    results = []
    try:
        for weight in WEIGHTS:
            frontier.UNCERTAIN_WEIGHT = weight
            records = frontier.collect(samples, timeout_s=args.timeout, workers=args.workers)
            baseline = frontier.dynamic_baseline(records)
            rows = [frontier.replay(records, budget) for budget in frontier.DEFAULT_BUDGETS]
            matching = [row for row in rows if row["f1"] >= baseline["f1"] - 1e-9]
            best = min(matching, key=lambda row: row["sandbox_rate"]) if matching else None
            results.append(
                {
                    "weight": weight,
                    "budget_to_match": best["sandbox_rate"] if best else None,
                    "f1_at_match": best["f1"] if best else None,
                    "zero_budget_f1": rows[0]["f1"],
                    "baseline_f1": baseline["f1"],
                }
            )
            print(
                f"  weight={weight:<5} budget_to_match="
                f"{results[-1]['budget_to_match']} "
                f"zero_budget_f1={results[-1]['zero_budget_f1']:.4f}"
            )
    finally:
        frontier.UNCERTAIN_WEIGHT = original

    budgets = {row["budget_to_match"] for row in results}
    print("\n=== verdict ===")
    if len(budgets) == 1:
        print(
            f"  ROBUST: the budget needed to reach the baseline is "
            f"{budgets.pop():.4f} for every discount factor."
        )
    else:
        print(
            f"  SENSITIVE: the budget moves between {min(budgets):.4f} and "
            f"{max(budgets):.4f} depending on the discount."
        )

    out = ROOT / "results" / "frontier_weight_sensitivity.json"
    out.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nwrote {out}")


if __name__ == "__main__":
    main()
