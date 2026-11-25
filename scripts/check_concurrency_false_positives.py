"""Reproduce the sandbox's false positives under the experiment's own load.

The experiment runs twelve samples at once, and the samples have very
different costs.  A sample that is slow on its own can be pushed past
its budget by the other eleven, and the sandbox then re-runs it with a
generous budget -- under the same load -- and concludes the program is
stuck.

This measures a sample alone, then with the experiment's real mix of
samples running around it.
"""
from __future__ import annotations

import argparse
import sys
import time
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
    args = parser.parse_args()

    samples = load_jsonl(Path(args.dataset))
    by_id = {s.id: s for s in samples}
    target = by_id[args.sample]

    print(f"1. {args.sample} alone")
    started = time.perf_counter()
    result = run_sandbox(target, timeout_s=args.timeout)
    print(
        f"   {time.perf_counter() - started:5.1f}s status={result.status} "
        f"predicted={result.predicted} detail={result.detail[:70]!r}\n",
        flush=True,
    )

    # The neighbours are the samples the experiment would have running at
    # the same time.  The slowest ones matter most, so take the ones
    # with the most test cases.
    neighbours = sorted(
        (s for s in samples if s.id != args.sample),
        key=lambda s: -len((s.meta or {}).get("all_cases") or []),
    )[: args.workers]

    print(f"2. {args.sample} with {len(neighbours)} neighbours "
          f"(the slowest ones in the set)")
    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=args.workers + 1) as pool:
        futures = [pool.submit(run_sandbox, s, timeout_s=args.timeout)
                   for s in neighbours]
        result = run_sandbox(target, timeout_s=args.timeout)
        for future in futures:
            future.result()
    elapsed = time.perf_counter() - started
    print(
        f"   {elapsed:5.1f}s status={result.status} "
        f"predicted={result.predicted} detail={result.detail[:70]!r}",
        flush=True,
    )


if __name__ == "__main__":
    main()
