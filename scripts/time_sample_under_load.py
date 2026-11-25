"""Time a sample under the load the experiment actually creates.

The experiment's wall-clock timeout is a wall-clock timeout: a sample
that needs two seconds can miss a five-second budget when the machine
is busy, and the sandbox then re-runs it with a twenty-second budget
under the same load.

This measures how long the sample really takes, and how much of that is
contention, by running it alone and then inside a window of the
experiment's own workload.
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
from src.sandbox import _build_script, _execute  # noqa: E402


def time_it(sample, timeout_s: float) -> tuple[float, bool]:
    """How long the sample takes until it produces its output."""
    script = _build_script(sample)
    cases = (sample.meta or {}).get("all_cases") or []
    if not cases:
        cases = [(sample.stdin, sample.expected_stdout)]
    stdin, _expected = cases[0]
    started = time.perf_counter()
    _out, _err, _code, timed_out = _execute(script, timeout_s, stdin)
    return time.perf_counter() - started, timed_out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sample", type=str, default="t1632_s1")
    parser.add_argument(
        "--dataset",
        type=str,
        default=str(ROOT / "data" / "processed" / "realllm_labeled.jsonl"),
    )
    parser.add_argument("--workers", type=int, default=12)
    parser.add_argument("--rounds", type=int, default=3)
    args = parser.parse_args()

    samples = load_jsonl(Path(args.dataset))
    by_id = {s.id: s for s in samples}
    target = by_id[args.sample]

    print(f"{args.sample} alone:")
    for _ in range(3):
        elapsed, timed_out = time_it(target, 30.0)
        print(f"   {elapsed:5.2f}s timed_out={timed_out}", flush=True)

    index = next(i for i, s in enumerate(samples) if s.id == args.sample)
    window = samples[max(0, index - 200) : index + 200]

    print(f"\n{args.sample} inside a window of {len(window)} samples "
          f"({args.workers} workers):")
    for round_index in range(args.rounds):
        started = time.perf_counter()
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            futures = [
                pool.submit(time_it, s, 30.0) for s in window
            ]
            elapsed, timed_out = time_it(target, 30.0)
            for future in futures:
                future.result()
        print(
            f"   round {round_index + 1}: sample took {elapsed:5.2f}s "
            f"(window {time.perf_counter() - started:.1f}s) timed_out={timed_out}",
            flush=True,
        )


if __name__ == "__main__":
    main()
