"""How cascade v3 degrades as the sandbox budget shrinks.

The cascade's value is that it keeps the dynamic verdict while spending
less than pure execution.  This measures that claim along the one axis
that matters operationally: the per-sample case budget.  For each budget
it runs the same 800 samples through the graded path with the budget
capped, and reports recall, the sandbox rate and the case count.

``budget=0`` means "no sandbox at all": the cascade's static tiers
(gate, analyzer, environment) decide, and everything they do not convict
is judged correct -- the pessimistic floor.

The result is written as JSON so the numbers in the HANDOVER can be
checked instead of trusted.
"""

from __future__ import annotations

import argparse
import collections
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.cascade_v3 import run_cascade_v3  # noqa: E402
from src.data_utils import load_jsonl  # noqa: E402
from src.graded import BudgetPlan, run_graded  # noqa: E402
from src.metrics import binary_scores  # noqa: E402
from src.schema import Sample  # noqa: E402


def _one(strategy: str, sample: Sample, budget: int, timeout_s: float) -> dict:
    if strategy == "static":
        result = run_cascade_v3(sample, timeout_s=timeout_s)
        # The static tiers are everything before the sandbox.
        predicted = result.predicted if not result.used_sandbox else False
        return {"predicted": predicted, "used_sandbox": False, "cases_run": 0}
    if budget == 0:
        result = run_cascade_v3(sample, timeout_s=timeout_s)
        predicted = result.predicted if not result.used_sandbox else False
        return {"predicted": predicted, "used_sandbox": False, "cases_run": 0}
    available = len((sample.meta or {}).get("all_cases") or [])
    plan = BudgetPlan(cases=min(budget, available) or 1)
    verdict = run_graded(sample, plan, timeout_s=timeout_s)
    return {
        "predicted": verdict.predicted,
        "used_sandbox": True,
        "cases_run": verdict.cases_run,
        "inconclusive": verdict.inconclusive,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dataset",
        type=Path,
        default=ROOT / "data" / "processed" / "realllm_subset.jsonl",
    )
    parser.add_argument("--timeout", type=float, default=6.0)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--budgets", default="0,1,2,3")
    parser.add_argument(
        "--out", type=Path, default=ROOT / "data" / "processed" / "budget_frontier_v3.json"
    )
    args = parser.parse_args()

    samples = load_jsonl(args.dataset)
    budgets = [int(b) for b in args.budgets.split(",") if b.strip()]
    print(f"dataset: {args.dataset}")
    print(f"samples: {len(samples)}")

    rows = []
    for budget in budgets:
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            outcomes = list(
                pool.map(
                    lambda s: _one("cascade", s, budget, args.timeout), samples
                )
            )
        y_true = [s.is_hallucination for s in samples]
        y_pred = [o["predicted"] for o in outcomes]
        scores = binary_scores(y_true, y_pred)
        sandbox = sum(1 for o in outcomes if o["used_sandbox"]) / max(1, len(samples))
        cases = sum(o["cases_run"] for o in outcomes) / max(1, len(samples))
        row = {
            "budget": budget,
            "precision": round(scores["precision"], 4),
            "recall": round(scores["recall"], 4),
            "f1": round(scores["f1"], 4),
            "sandbox_rate": round(sandbox, 4),
            "mean_cases": round(cases, 2),
        }
        rows.append(row)
        print(
            f"  budget={budget}: P={row['precision']:.4f} R={row['recall']:.4f} "
            f"F1={row['f1']:.4f} sandbox={row['sandbox_rate']:.4f} "
            f"cases={row['mean_cases']:.2f}"
        )

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(rows, indent=2), encoding="utf-8")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
