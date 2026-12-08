"""Where do the defects actually fail, in the original case order?

The failure-depth measurement said every defect fails on the first
case, even when the cases are shuffled.  But the cascade evaluation
showed that a one-case budget misses 9 of 120 defects.  One of the two
must be wrong, and the difference matters: it decides whether a budget
of one is safe or whether the tier has to escalate.

This script measures the same thing in the **original** order, with
both case lists side by side:

* the cases the sample carries (``meta["all_cases"]``) -- the ones the
  label was derived from;
* the full case list of the task -- up to ``--max-cases`` cases, which
  is what the shuffled measurement used.

It prints the distribution of the first failing index, so the two
measurements can be compared directly.
"""

from __future__ import annotations

import argparse
import collections
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data_utils import load_jsonl  # noqa: E402
from src.sandbox import run_sandbox  # noqa: E402
from src.schema import Sample  # noqa: E402

CASES = ROOT / "data" / "processed" / "realllm_candidates_cases.json"


def _probe(sample: Sample, stdin: str, expected: str) -> Sample:
    """Bind a candidate to one case.

    ``all_cases`` is dropped on purpose: the sandbox runs *every* case
    it finds there and decides on the first failure, so leaving it in
    would replay the label's own cases and make the measurement a no-op.
    """
    meta = dict(sample.meta or {})
    meta.pop("all_cases", None)
    meta["wrap_stdio"] = "auto"
    return Sample(
        id=sample.id,
        code=sample.code,
        is_hallucination=False,
        halu_type=None,
        mode="stdio",
        stdin=stdin,
        expected_stdout=expected,
        fn_name=sample.fn_name,
        source=sample.source,
        task_halu_type=sample.task_halu_type,
        meta=meta,
    )


def measure(sample: Sample, cases: list, timeout_s: float) -> list[int]:
    """Return the indices (in the given order) of the failing cases."""
    failing: list[int] = []
    for index, (stdin, expected) in enumerate(cases):
        result = run_sandbox(_probe(sample, stdin, expected), timeout_s=timeout_s)
        if result.status in ("exception", "wrong_output", "hang"):
            failing.append(index)
            if result.status in ("exception", "hang"):
                # A crash is decisive; the remaining cases add nothing.
                break
    return failing


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dataset",
        type=Path,
        default=ROOT / "data" / "processed" / "realllm_subset.jsonl",
    )
    parser.add_argument("--max-cases", type=int, default=8)
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument("--workers", type=int, default=12)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument(
        "--case-list",
        choices=("sample", "task"),
        default="sample",
        help=(
            "'sample': the cases the sample carries; "
            "'task': the full case list of the task"
        ),
    )
    args = parser.parse_args()

    task_cases = {
        str(k): v for k, v in json.loads(CASES.read_text(encoding="utf-8")).items()
    }
    samples = load_jsonl(args.dataset)
    if args.limit:
        samples = samples[: args.limit]

    usable = []
    for sample in samples:
        if args.case_list == "task":
            task_id = str((sample.meta or {}).get("task_id"))
            cases = task_cases.get(task_id) or []
        else:
            cases = (sample.meta or {}).get("all_cases") or []
        if cases:
            usable.append((sample, list(cases)[: args.max_cases]))

    print(f"dataset: {args.dataset}")
    print(f"case list: {args.case_list}")
    print(f"samples with at least one case: {len(usable)}")

    def work(item):
        sample, cases = item
        return sample, cases, measure(sample, cases, args.timeout)

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        outcomes = list(pool.map(work, usable))

    first_failure = collections.Counter()
    caught_by = collections.Counter()
    missed_by_budget = collections.Counter()
    total_failing = 0
    failing_samples = []

    for sample, cases, failing in outcomes:
        if not failing:
            continue
        total_failing += 1
        failing_samples.append((sample, failing, len(cases)))
        first_failure[failing[0]] += 1
        prefix = failing[0] + 1
        caught_by[prefix] += 1
        for budget in range(1, args.max_cases + 1):
            if budget < prefix:
                missed_by_budget[budget] += 1

    print(f"\nsamples with at least one failing case: {total_failing}")
    print("\nposition of the first failure in the ORIGINAL order:")
    for index, count in sorted(first_failure.items()):
        print(f"  case {index:>2}: {count}")

    print("\nsmallest prefix that contains a failure:")
    for prefix, count in sorted(caught_by.items()):
        print(f"  need {prefix:>2} cases: {count}")

    print("\nhow many defects a budget of k cases would MISS:")
    for budget in range(1, args.max_cases + 1):
        missed = missed_by_budget[budget]
        rate = missed / max(1, total_failing)
        print(f"  budget {budget:>2}: misses {missed:>3} ({rate:.3f})")

    print("\nthe samples a budget of 1 would miss:")
    for sample, failing, n_cases in failing_samples:
        if failing[0] > 0:
            print(
                f"  {sample.id:16s} first_fail={failing[0]} "
                f"of {n_cases} cases, failing at {failing[:4]}"
            )


if __name__ == "__main__":
    main()
