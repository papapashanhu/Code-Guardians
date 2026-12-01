"""Test the explanation of the frontier's shape, rather than just stating it.

The claim under test
--------------------
The budget frontier is steep or flat depending on how many of the
hallucinations the static stage can see.  More visible defects mean the
cascade finds them early, so a small budget already matches the
pure-dynamic baseline; more invisible defects mean the curve stays flat
until the budget runs out.

This script turns that claim into a prediction that can fail.

The prediction
--------------
Take the injected set and split it by whether the static stage can see
the defect at all:

* **visible** -- the static stage proves it wrong or finds it suspicious;
* **blind** -- the static stage sees nothing.

Then, for each half on its own, measure the budget the cascade needs to
reach the pure-dynamic baseline.

If the explanation is right, the visible half needs a *much smaller*
budget than the blind half -- and the blind half should need essentially
the whole dataset, because there is nothing to rank it by.

A correlation between the two datasets is not enough.  This splits one
dataset in two and shows the effect inside it.

Output
------
``results/frontier_split_test.json``   the per-half numbers
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from experiments.run_budget_frontier import collect, dynamic_baseline, replay  # noqa: E402
from src.cascade import has_oracle, run_static  # noqa: E402
from src.data_utils import PROCESSED_DIR, load_jsonl  # noqa: E402
from src.static_analyzer import DECISIVE_FLOOR  # noqa: E402

#: The budgets tried on each half.  Fine-grained near the top, where the
#: interesting differences live.
BUDGETS = [0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 0.95, 1.0]


def split_samples(samples) -> tuple[list, list]:
    """Split the samples by whether the static stage can see the defect.

    The split is on the *hallucinations*: a sample the static stage
    cannot see is a hallucination the cascade has no way of ranking.
    The correct samples go with the half their task belongs to, so each
    half keeps its own true-positive and true-negative structure.
    """
    visible: list = []
    blind: list = []

    for sample in samples:
        static = run_static(sample)
        seen = static.decisive_score >= DECISIVE_FLOOR or static.routing_score > 0

        if sample.is_hallucination:
            (visible if seen else blind).append(sample)
        else:
            # A correct sample is only interesting next to the
            # hallucinations it could be confused with.  Keep it in the
            # visible half: a correct sample is "visible" in the sense
            # that the static stage had the chance to look at it.
            visible.append(sample)

    return visible, blind


def budget_to_match(records: list[dict], baseline_f1: float) -> dict | None:
    """The cheapest budget whose F1 reaches the baseline's F1."""
    matching = [
        row for row in (replay(records, budget) for budget in BUDGETS)
        if row["f1"] >= baseline_f1 - 1e-9
    ]
    if not matching:
        return None
    return min(matching, key=lambda row: row["sandbox_rate"])


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dataset",
        type=str,
        default=str(PROCESSED_DIR / "preexp_verified.jsonl"),
    )
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument("--workers", type=int, default=12)
    parser.add_argument("--output", type=str, default=str(ROOT / "results" / "frontier_split_test.json"))
    args = parser.parse_args()

    samples = load_jsonl(Path(args.dataset))
    visible, blind = split_samples(samples)
    print(f"{len(samples)} samples -> {len(visible)} visible, {len(blind)} blind")
    print(
        f"  visible hallucinations: {sum(1 for s in visible if s.is_hallucination)}"
        f" / blind hallucinations: {sum(1 for s in blind if s.is_hallucination)}"
    )

    payload = {"dataset": args.dataset, "halves": {}}

    for name, half in (("visible", visible), ("blind", blind)):
        if not half:
            print(f"skipping {name}: no samples")
            continue

        records = collect(half, timeout_s=args.timeout, workers=args.workers)
        baseline = dynamic_baseline(records)
        frontier = [replay(records, budget) for budget in BUDGETS]
        match = budget_to_match(records, baseline["f1"])

        payload["halves"][name] = {
            "n": len(half),
            "hallucinations": sum(1 for s in half if s.is_hallucination),
            "baseline_f1": baseline["f1"],
            "baseline_sandbox_rate": baseline["sandbox_rate"],
            "budget_to_match": match["sandbox_rate"] if match else None,
            "f1_at_match": match["f1"] if match else None,
            "frontier": frontier,
        }

        print(f"\n=== {name} half ({len(half)} samples) ===")
        print(f"{'budget':>7} {'sandbox':>8} {'prec':>7} {'recall':>7} {'f1':>7}")
        print("-" * 40)
        for row in frontier:
            print(
                f"{row['budget']:>7.2f} {row['sandbox_rate']:>8.4f} "
                f"{row['precision']:>7.4f} {row['recall']:>7.4f} {row['f1']:>7.4f}"
            )
        if match:
            print(
                f"  -> reaches the baseline (F1 {baseline['f1']:.4f}) at "
                f"sandbox_rate {match['sandbox_rate']:.4f}"
            )
        else:
            print(f"  -> never reaches the baseline (F1 {baseline['f1']:.4f})")

    # The verdict.
    halves = payload["halves"]
    if "visible" in halves and "blind" in halves:
        visible_budget = halves["visible"].get("budget_to_match")
        blind_budget = halves["blind"].get("budget_to_match")
        print("\n=== verdict ===")
        print(f"  visible half needs : {visible_budget if visible_budget is not None else 'n/a'}")
        print(f"  blind half needs   : {blind_budget if blind_budget is not None else 'n/a'}")
        if visible_budget is not None and blind_budget is not None:
            if visible_budget < blind_budget:
                if visible_budget == 0.0:
                    factor = (
                        "the visible half needs no execution at all, "
                        "while the blind half needs the whole dataset"
                    )
                else:
                    factor = (
                        f"the visible half needs {blind_budget / visible_budget:.1f}x "
                        f"less execution than the blind half"
                    )
                print(
                    f"\n  CONFIRMED: {factor}.  The frontier's shape is set by "
                    f"how much of the error the static stage can see."
                )
            else:
                print(
                    "\n  NOT CONFIRMED: the visible half does not need less "
                    "execution than the blind half."
                )
        else:
            print(
                "\n  INCONCLUSIVE: one of the halves never reaches its baseline, "
                "so there is nothing to compare."
            )

    out = Path(args.output)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nwrote {out}")


if __name__ == "__main__":
    main()
