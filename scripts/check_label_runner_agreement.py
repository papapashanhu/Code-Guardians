"""Check that the labeller and the experiment runner agree on every sample.

The dataset is labelled by running each candidate against its test cases.
The experiment then judges the same candidates again.  If the two stages
disagree, the reported precision and recall are meaningless: the runner
would be measuring a different thing than the label describes.

This script re-judges every labelled sample the way the runner does and
reports the disagreements.
"""
from __future__ import annotations

import argparse
import collections
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data_utils import load_jsonl  # noqa: E402
from src.sandbox import run_sandbox  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=str, required=True)
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument("--workers", type=int, default=12)
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()

    samples = load_jsonl(Path(args.input))
    if args.limit:
        samples = samples[: args.limit]
    print(f"{len(samples)} samples")

    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        results = list(pool.map(lambda s: run_sandbox(s, timeout_s=args.timeout), samples))

    agree = 0
    disagree: collections.Counter = collections.Counter()
    examples: list[str] = []

    for sample, result in zip(samples, results):
        if result.inconclusive:
            disagree["inconclusive"] += 1
            continue
        if result.predicted == sample.is_hallucination:
            agree += 1
        else:
            key = "hallucination_but_correct" if result.predicted else "correct_but_hallucination"
            disagree[key] += 1
            if len(examples) < 8:
                examples.append(
                    f"{sample.id}: label={sample.is_hallucination} run={result.predicted} "
                    f"status={result.status} detail={(result.detail or '')[:90]}"
                )

    total = agree + sum(v for k, v in disagree.items() if k != "inconclusive")
    print(f"\nagree: {agree}/{total} ({100 * agree / max(1, total):.2f}%)")
    for key, count in disagree.most_common():
        print(f"  {key:32s} {count}")

    for line in examples:
        print(f"  {line}")


if __name__ == "__main__":
    main()
