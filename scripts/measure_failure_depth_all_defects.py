"""Find the defects a budget of one case misses.

The shuffled-order experiment said every defect fails on the first
case, and that was measured on the samples that carry *at least four*
usable test cases.  That subset is not neutral: a task with many cases
is a task whose solution is easy to get right on its first case.

This script asks the question without that restriction.  For every
defective sample it runs the full case list in a random order and
records the position of the first failure, so the distribution can be
read off directly.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data_utils import load_jsonl  # noqa: E402
from src.schema import Sample  # noqa: E402


def _probe(sample: Sample, stdin: str, expected: str) -> Sample:
    meta = dict(sample.meta or {})
    meta.pop("all_cases", None)
    meta["wrap_stdio"] = "auto"
    return Sample(
        id=sample.id,
        code=sample.code,
        is_hallucination=sample.is_hallucination,
        halu_type=sample.halu_type,
        mode="stdio",
        stdin=stdin,
        expected_stdout=expected,
        fn_name=sample.fn_name,
        source=sample.source,
        task_halu_type=sample.task_halu_type,
        label_source=sample.label_source,
        meta=meta,
    )


def _first_failure_index(sample: Sample, rng: random.Random, max_cases: int) -> int | None:
    """The position of the first failing case in a shuffled case order.

    Returns ``None`` when no case failed (the sample is not a defect, or
    the defect is not visible in these cases).
    """
    from src.sandbox import run_sandbox

    cases = list((sample.meta or {}).get("all_cases") or [])
    if not cases:
        return None
    order = list(range(len(cases)))
    rng.shuffle(order)
    order = order[:max_cases]

    for position, index in enumerate(order):
        stdin, expected = cases[index]
        result = run_sandbox(_probe(sample, stdin, expected), timeout_s=2.0)
        if result.status in ("exception", "wrong_output", "hang"):
            return position
        if result.inconclusive:
            # The harness could not tell.  Skip it rather than count it
            # as a pass, so the position is a lower bound.
            continue
    return None


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dataset",
        type=Path,
        default=ROOT / "data" / "processed" / "realllm_subset.jsonl",
    )
    parser.add_argument("--max-cases", type=int, default=8)
    parser.add_argument("--workers", type=int, default=12)
    parser.add_argument("--seed", type=int, default=12345)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    samples = load_jsonl(args.dataset)
    defects = [s for s in samples if s.is_hallucination]
    print(f"dataset: {args.dataset}")
    print(f"defective samples: {len(defects)}")

    def work(sample: Sample):
        rng = random.Random(args.seed + hash(sample.id) % 100000)
        return sample, _first_failure_index(sample, rng, args.max_cases)

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        outcomes = list(pool.map(work, defects))

    positions: list[int] = []
    missed: list[tuple[Sample, int | None]] = []
    case_counts: Counter = Counter()
    for sample, position in outcomes:
        n_cases = len((sample.meta or {}).get("all_cases") or [])
        case_counts[min(n_cases, 9)] += 1
        if position is None:
            missed.append((sample, position))
            continue
        positions.append(position)

    print(f"defects with a failing case: {len(positions)}")
    print(f"defects with no failing case: {len(missed)}")
    print("\nhow many cases each defective sample carries:")
    for n, count in sorted(case_counts.items()):
        label = f"{n}+" if n == 9 else str(n)
        print(f"  {label:>4s} cases: {count:4d}")

    print("\nposition of the first failure in the SHUFFLED order:")
    dist = Counter(positions)
    for position in sorted(dist):
        print(f"  case {position}: {dist[position]}")

    print("\nsmallest prefix that contains a failure:")
    for k in range(1, args.max_cases + 1):
        caught = sum(1 for p in positions if p < k)
        print(f"  need {k} cases: {caught}")

    print("\nhow many defects a budget of k cases would MISS:")
    for k in range(1, args.max_cases + 1):
        missed_count = sum(1 for p in positions if p >= k)
        print(
            f"  budget {k}: misses {missed_count} "
            f"({missed_count / max(1, len(defects)):.3f})"
        )

    if missed:
        print(f"\ndefects no case exposes ({len(missed)}):")
        for sample, _ in missed[:20]:
            n = len((sample.meta or {}).get("all_cases") or [])
            print(f"  {sample.id}  task={sample.id}  cases={n}  type={sample.halu_type}")

    if args.out:
        payload = {
            "dataset": str(args.dataset),
            "defects": len(defects),
            "with_failure": len(positions),
            "no_failure": len(missed),
            "positions": {str(k): v for k, v in sorted(dist.items())},
            "missed_ids": [s.id for s, _ in missed],
        }
        args.out.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        print(f"\nwrote {args.out}")


if __name__ == "__main__":
    main()
