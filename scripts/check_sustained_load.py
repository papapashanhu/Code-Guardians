"""Run one sample under sustained load and report how the verdict moves.

The sandbox's verdict for a slow-but-correct sample depends on how much
CPU it gets.  Under the experiment's load a two-second program can miss
a five-second budget, and the sandbox then re-runs it with a
twenty-second budget -- still under load -- to tell a stuck program
from a slow machine.

When even that re-run misses the budget the sample is called stuck,
which is a false positive.  The question is how often that happens, and
whether the answer changes with the load.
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
    parser.add_argument("--rounds", type=int, default=4)
    args = parser.parse_args()

    samples = load_jsonl(Path(args.dataset))
    by_id = {s.id: s for s in samples}
    target = by_id[args.sample]

    # A pool of background workers that keeps the machine busy the way
    # the experiment does, plus one slot for the sample under test.
    background = [s for s in samples if s.id != args.sample][: args.workers * 4]

    outcomes: Counter = Counter()
    details: Counter = Counter()

    for round_index in range(args.rounds):
        started = time.perf_counter()
        state = {"cursor": 0}
        with ThreadPoolExecutor(max_workers=args.workers + 1) as pool:
            # Keep the background busy for the whole round.
            def churn() -> None:
                while state["cursor"] < len(background):
                    run_sandbox(background[state["cursor"]], timeout_s=args.timeout)
                    state["cursor"] += 1

            churners = [pool.submit(churn) for _ in range(args.workers)]
            result = run_sandbox(target, timeout_s=args.timeout)
            for churner in churners:
                churner.cancel()
        elapsed = time.perf_counter() - started
        outcomes[(result.status, result.predicted)] += 1
        details[result.detail[:70]] += 1
        print(
            f"  round {round_index + 1}: {elapsed:5.1f}s status={result.status:10s} "
            f"predicted={result.predicted} detail={result.detail[:70]!r}",
            flush=True,
        )

    print(f"\noutcomes: {dict(outcomes)}")
    for detail, count in details.most_common():
        print(f"  {count}x {detail!r}")


if __name__ == "__main__":
    main()
