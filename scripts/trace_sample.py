"""Run one sample repeatedly and report how the verdict moves.

A sample whose verdict flips between runs is not a detection, it is a
flaky measurement.  The experiment has to know which of the two it is
dealing with, because a false positive that appears in one run out of
three is a very different number from one that appears every time.
"""
from __future__ import annotations

import argparse
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data_utils import load_jsonl  # noqa: E402
from src.sandbox import run_sandbox  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sample", type=str, default="t1632_s1")
    parser.add_argument(
        "--dataset",
        type=str,
        default=str(ROOT / "data" / "processed" / "realllm_labeled.jsonl"),
    )
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument("--runs", type=int, default=5)
    args = parser.parse_args()

    samples = {s.id: s for s in load_jsonl(Path(args.dataset))}
    sample = samples[args.sample]

    outcomes: Counter = Counter()
    details: Counter = Counter()
    times = []
    for index in range(args.runs):
        started = time.perf_counter()
        result = run_sandbox(sample, timeout_s=args.timeout)
        elapsed = time.perf_counter() - started
        times.append(elapsed)
        outcomes[(result.status, result.predicted)] += 1
        details[result.detail[:60]] += 1
        print(
            f"  run {index + 1}: {elapsed:5.1f}s status={result.status:12s} "
            f"predicted={result.predicted} detail={result.detail[:60]!r}",
            flush=True,
        )

    print(f"\noutcomes: {dict(outcomes)}")
    print(f"times: min={min(times):.1f}s max={max(times):.1f}s")
    print("\ndetails:")
    for detail, count in details.most_common():
        print(f"  {count}x {detail!r}")


if __name__ == "__main__":
    main()
