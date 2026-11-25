"""Measure the sandbox's verdict under the experiment's real load.

The experiment judges 4458 samples twelve at a time, and the samples
differ enormously in cost.  A sample that takes two seconds on its own
can be pushed past a five-second budget by the eleven other workers.

This runs the experiment's own workload -- the same samples, the same
concurrency -- and then re-judges the samples the run flagged as
false positives, one at a time, to see whether they were genuinely wrong
or merely unlucky.
"""
from __future__ import annotations

import argparse
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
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
    parser.add_argument("--workers", type=int, default=12)
    parser.add_argument("--window", type=int, default=120)
    args = parser.parse_args()

    samples = load_jsonl(Path(args.dataset))
    by_id = {s.id: s for s in samples}

    # Find the sample's neighbours in the order the experiment meets
    # them, so the load around it is the load it actually saw.
    index = next(i for i, s in enumerate(samples) if s.id == args.sample)
    start = max(0, index - args.window // 2)
    window = samples[start : start + args.window]

    print(
        f"{args.sample} sits at index {index}; the window is "
        f"{start}..{start + len(window)}",
        flush=True,
    )
    print(f"running {len(window)} samples with {args.workers} workers\n", flush=True)

    started = time.perf_counter()
    outcomes: Counter = Counter()
    target_result = None
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(run_sandbox, s, timeout_s=args.timeout): s for s in window}
        for future, sample in futures.items():
            result = future.result()
            outcomes[(result.status, result.predicted)] += 1
            if sample.id == args.sample:
                target_result = result
    elapsed = time.perf_counter() - started

    print(f"window took {elapsed:.1f}s")
    print(f"outcomes: {dict(outcomes)}")
    print(
        f"{args.sample}: status={target_result.status} "
        f"predicted={target_result.predicted} "
        f"detail={target_result.detail[:70]!r}",
        flush=True,
    )

    print("\nre-judging the target alone:")
    for attempt in range(3):
        started = time.perf_counter()
        result = run_sandbox(by_id[args.sample], timeout_s=args.timeout)
        print(
            f"  attempt {attempt + 1}: {time.perf_counter() - started:5.1f}s "
            f"status={result.status} predicted={result.predicted} "
            f"detail={result.detail[:60]!r}",
            flush=True,
        )


if __name__ == "__main__":
    main()
