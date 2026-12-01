"""Explain why the two budget frontiers have different shapes.

The frontier on the injected set reaches the pure-dynamic baseline at
70% of the dataset; the frontier on real model output needs 98.6%.
That difference is not a curiosity -- it is the whole point of the
study, and it deserves an explanation rather than just a picture.

The explanation
---------------
The frontier's shape is set by how well the static stage can *rank* the
errors.  If a defect is statically detectable, the cascade finds it
early and the curve climbs steeply.  If it is invisible to the static
stage, the cascade only finds it by executing everything, so the curve
stays flat until the budget runs out.

So the question reduces to a countable one: **how many of the
hallucinations carry any static signal at all?**

This script measures that, per dataset, and puts it next to the budget
each dataset needs to match the baseline.  When the numbers line up,
the shape difference is explained rather than merely observed.

Output
------
``results/frontier_explanation.json``   the numbers behind the comparison
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.cascade import has_oracle, run_static  # noqa: E402
from src.data_utils import PROCESSED_DIR, load_jsonl  # noqa: E402
from src.static_analyzer import DECISIVE_FLOOR  # noqa: E402

DATASETS = [
    ("injected", PROCESSED_DIR / "preexp_verified.jsonl", "budget_frontier_injected.json"),
    ("realllm", PROCESSED_DIR / "realllm_labeled.jsonl", "budget_frontier_realllm.json"),
]


def analyse(samples) -> dict:
    """Count how the static stage sees the hallucinations.

    A hallucination can be:
    * **decisive** -- the static stage proves it wrong, so the cascade
      convicts it without executing anything;
    * **routed** -- the static stage finds it merely suspicious, so the
      cascade has a reason to spend budget on it early;
    * **blind** -- the static stage sees nothing at all, so the cascade
      has no way of finding it except by executing the whole dataset.
    """
    counts = {"decisive": 0, "routed": 0, "blind": 0}
    correct_decisive = 0
    correct_total = 0

    for sample in samples:
        static = run_static(sample)
        decisive = static.decisive_score >= DECISIVE_FLOOR
        routed = static.routing_score > 0

        if sample.is_hallucination:
            if decisive:
                counts["decisive"] += 1
            elif routed:
                counts["routed"] += 1
            else:
                counts["blind"] += 1
        else:
            correct_total += 1
            if decisive:
                correct_decisive += 1

    hallucinations = sum(counts.values())
    return {
        "n": len(samples),
        "hallucinations": hallucinations,
        "correct": correct_total,
        **counts,
        "decisive_share": round(counts["decisive"] / hallucinations, 4) if hallucinations else 0.0,
        "routed_share": round(counts["routed"] / hallucinations, 4) if hallucinations else 0.0,
        "blind_share": round(counts["blind"] / hallucinations, 4) if hallucinations else 0.0,
        "correct_decisive": correct_decisive,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=str, default=str(ROOT / "results" / "frontier_explanation.json"))
    args = parser.parse_args()

    payload = {}
    for tag, dataset_path, frontier_name in DATASETS:
        if not dataset_path.exists():
            print(f"skipping {tag}: {dataset_path.name} does not exist")
            continue

        samples = load_jsonl(dataset_path)
        stats = analyse(samples)

        frontier_path = ROOT / "results" / frontier_name
        if frontier_path.exists():
            frontier = json.loads(frontier_path.read_text(encoding="utf-8"))
            baseline = frontier["baseline"]
            match = baseline.get("min_budget_to_match")
            stats["baseline_f1"] = baseline["f1"]
            stats["baseline_sandbox_rate"] = baseline["sandbox_rate"]
            stats["budget_to_match"] = match["sandbox_rate"] if match else None
            stats["f1_at_that_budget"] = match["f1"] if match else None

        payload[tag] = stats

    print(f"{'dataset':10s} {'n':>6} {'hallu':>6} {'decisive':>9} {'routed':>7} "
          f"{'blind':>6} {'blind%':>7} {'budget':>7} {'base f1':>8}")
    print("-" * 76)
    for tag, stats in payload.items():
        budget = stats.get("budget_to_match")
        print(
            f"{tag:10s} {stats['n']:>6} {stats['hallucinations']:>6} "
            f"{stats['decisive']:>9} {stats['routed']:>7} {stats['blind']:>6} "
            f"{stats['blind_share']:>7.1%} "
            f"{(f'{budget:.4f}' if budget is not None else 'n/a'):>7} "
            f"{stats.get('baseline_f1', 0):>8.4f}"
        )

    print("\n=== reading the table ===")
    for tag, stats in payload.items():
        budget = stats.get("budget_to_match")
        print(f"\n{tag}:")
        print(
            f"  {stats['decisive_share']:.1%} of the hallucinations are statically "
            f"provable, {stats['routed_share']:.1%} are merely suspicious, "
            f"and {stats['blind_share']:.1%} are invisible to the static stage."
        )
        if budget is not None:
            print(
                f"  The cascade needs {budget:.1%} of the dataset executed to reach "
                f"the pure-dynamic baseline (F1 {stats.get('f1_at_that_budget', 0):.4f})."
            )
        print(
            f"  The static stage convicts {stats['correct_decisive']} correct samples "
            f"(false positives) out of {stats['correct']}."
        )

    out = Path(args.output)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nwrote {out}")


if __name__ == "__main__":
    main()
