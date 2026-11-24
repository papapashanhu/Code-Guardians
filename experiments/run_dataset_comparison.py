"""Compare the strategies on both datasets, on equal footing.

The injected set and the real-LLM set were built for different purposes
and are not comparable as they stand:

* the injected set is *paired* -- every task contributes a correct
  reference and an injected copy -- and is balanced 50/50, so its
  hallucination rate is an artefact of the design;
* the real-LLM set is *natural* -- the candidates an LLM actually
  produced -- and lands at 15.1% hallucinations;
* the injected samples carry a single test case, the real-LLM samples
  carry up to three.

A comparison between the two therefore has to answer two questions
first: are both judged the same way, and what is the class balance.

This script reports the balance and then runs the same three strategies
over both sets, so the numbers can be compared directly.

The headline comparison is the static stage's recall: the injected
defects were chosen to be the kind a static analyser can see, so a high
recall there says nothing about real model output.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.runner import evaluate  # noqa: E402
from src.data_utils import load_jsonl  # noqa: E402

DATASETS = {
    "injected": ROOT / "data" / "processed" / "preexp_verified.jsonl",
    "realllm": ROOT / "data" / "processed" / "realllm_labeled.jsonl",
}


def balance(samples) -> dict:
    hallucinations = sum(1 for sample in samples if sample.is_hallucination)
    n = len(samples)
    return {
        "n": n,
        "hallucinations": hallucinations,
        "rate": round(hallucinations / n, 4) if n else 0.0,
        "with_cases": sum(1 for sample in samples if (sample.meta or {}).get("all_cases")),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument("--workers", type=int, default=12)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument(
        "--datasets",
        type=str,
        default="injected,realllm",
        help="要跑的数据集",
    )
    args = parser.parse_args()

    results: dict[str, dict] = {}
    all_rows: list[dict] = []

    for name in args.datasets.split(","):
        name = name.strip()
        path = DATASETS.get(name)
        if path is None or not path.exists():
            print(f"skipping {name}: no dataset")
            continue

        samples = load_jsonl(path)
        if args.limit:
            samples = samples[: args.limit]

        info = balance(samples)
        print(f"\n=== {name} ===")
        print(
            f"  n={info['n']}  hallucinations={info['hallucinations']} "
            f"({100 * info['rate']:.1f}%)  with multi-case={info['with_cases']}"
        )

        summaries = []
        rows: list[dict] = []
        for strategy in ("static", "dynamic", "cascade"):
            outcome = evaluate(
                strategy, samples, timeout_s=args.timeout, workers=args.workers
            )
            summary = outcome["summary"]
            summaries.append(summary)
            rows.extend(outcome["rows"])
            print(
                f"  {strategy:8s} P={summary['precision']:.4f} "
                f"R={summary['recall']:.4f} F1={summary['f1']:.4f} "
                f"sandbox={summary['sandbox_rate']:.4f} "
                f"p50={summary['p50_ms']:.1f}ms"
            )

        results[name] = {"balance": info, "summaries": summaries}
        all_rows.extend(rows)

    # The comparison itself.
    if "injected" in results and "realllm" in results:
        print("\n=== the comparison ===")
        header = (
            f"{'strategy':10s} {'R(inj)':>8s} {'R(real)':>9s} {'P(inj)':>8s} "
            f"{'P(real)':>9s} {'F1(inj)':>9s} {'F1(real)':>9s}"
        )
        print(header)
        print("-" * len(header))
        for index, strategy in enumerate(("static", "dynamic", "cascade")):
            inj = results["injected"]["summaries"][index]
            real = results["realllm"]["summaries"][index]
            print(
                f"{strategy:10s} {inj['recall']:>8.4f} {real['recall']:>9.4f} "
                f"{inj['precision']:>8.4f} {real['precision']:>9.4f} "
                f"{inj['f1']:>9.4f} {real['f1']:>9.4f}"
            )

        static_inj = results["injected"]["summaries"][0]
        static_real = results["realllm"]["summaries"][0]
        drop = static_inj["recall"] - static_real["recall"]
        print()
        print(f"static recall drops by {drop:.3f} on real model output")
        print(
            f"  ({static_inj['recall']:.3f} on injected defects -> "
            f"{static_real['recall']:.3f} on real ones)"
        )

    out_dir = ROOT / "results"
    out_dir.mkdir(exist_ok=True)
    out_path = out_dir / "dataset_comparison.json"
    out_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nwrote {out_path}")

    if all_rows:
        rows_path = out_dir / "dataset_comparison_rows.csv"
        with rows_path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(all_rows[0].keys()))
            writer.writeheader()
            writer.writerows(all_rows)
        print(f"{rows_path}")


if __name__ == "__main__":
    main()
