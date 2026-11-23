"""Show the distribution of the static decisive score.

The cascade's decisive threshold is only useful if the decisive scores
are spread out.  This script reports how many samples fall into each
decisive-score bucket, so a sweep that comes out flat can be explained
rather than just observed.

It also reports the same for the routing score, which is the other knob:
the routing threshold decides whether a sample without an oracle is
worth a sandbox run.
"""
from __future__ import annotations

import argparse
import collections
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.cascade import run_static  # noqa: E402
from src.data_utils import load_jsonl  # noqa: E402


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
    print(f"{len(samples)} samples\n")

    decisive_buckets: collections.Counter = collections.Counter()
    routing_buckets: collections.Counter = collections.Counter()
    decisive_tp: collections.Counter = collections.Counter()
    decisive_fp: collections.Counter = collections.Counter()

    for sample in samples:
        result = run_static(sample)
        decisive_buckets[round(result.decisive_score, 2)] += 1
        routing_buckets[round(result.routing_score, 2)] += 1
        if result.decisive_score >= 0.8:
            if sample.is_hallucination:
                decisive_tp[round(result.decisive_score, 2)] += 1
            else:
                decisive_fp[round(result.decisive_score, 2)] += 1

    print("=== decisive score distribution ===")
    for score, count in sorted(decisive_buckets.items(), reverse=True):
        tp = decisive_tp.get(score, 0)
        fp = decisive_fp.get(score, 0)
        extra = f"   (TP={tp} FP={fp})" if score >= 0.8 else ""
        print(f"  {score:>5.2f}  {count:>5}{extra}")

    print("\n=== routing score distribution ===")
    for score, count in sorted(routing_buckets.items(), reverse=True):
        if count:
            print(f"  {score:>5.2f}  {count:>5}")


if __name__ == "__main__":
    main()
