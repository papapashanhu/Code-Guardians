"""Break the static stage's verdicts down by rule and by truth.

The static stage reaches a recall of 0.094 on real model output against
0.508 on injected defects.  This says which rules fire on which kind
of sample, so the gap can be described rather than merely reported.
"""
from __future__ import annotations

import argparse
import collections
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data_utils import load_jsonl  # noqa: E402
from src.cascade import run_static  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dataset",
        type=str,
        default=str(ROOT / "data" / "processed" / "realllm_labeled.jsonl"),
    )
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()

    samples = load_jsonl(Path(args.dataset))
    if args.limit:
        samples = samples[: args.limit]

    caught: list[tuple] = []
    missed: list[tuple] = []
    rule_counts = collections.Counter()
    type_counts = collections.Counter()

    for sample in samples:
        static = run_static(sample)
        decisive = [f.rule for f in static.findings if f.severity == "decisive"]
        if decisive:
            rule_counts.update(decisive)
            if sample.is_hallucination:
                caught.append((sample, decisive))
                type_counts[sample.halu_type or "correct"] += 1
            else:
                missed.append((sample, decisive))
        elif sample.is_hallucination:
            missed.append((sample, []))

    total_bad = sum(1 for s in samples if s.is_hallucination)
    print(f"{len(samples)} samples, {total_bad} hallucinations\n")

    print(f"caught:   {len(caught)}")
    print(f"missed:   {len(missed)}")
    print(f"recall:   {len(caught) / max(1, total_bad):.4f}\n")

    print("=== which rules convicted the hallucinations ===")
    for rule, count in rule_counts.most_common():
        print(f"  {rule:28s} {count}")

    print("\n=== hallucination types the static stage catches ===")
    for category, count in type_counts.most_common():
        print(f"  {category:28s} {count}")

    print("\n=== hallucination types it misses ===")
    missed_types = collections.Counter(
        s.halu_type or "correct" for s, _ in missed if s.is_hallucination
    )
    for category, count in missed_types.most_common():
        print(f"  {category:28s} {count}")


if __name__ == "__main__":
    main()
