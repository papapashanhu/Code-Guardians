"""Is the first test case enough, or is that an artefact of the order?

The failure-depth measurement says every failure shows up in the very
first test case of a task.  If that were true, a budget of one case
would do the work of three and the whole "how much budget" question
would collapse.

But the cases of a task come in a fixed order, and a benchmark usually
puts the canonical example first.  So the measurement may be measuring
the *order*, not the defect.

This script runs each candidate against its task's cases in a **random
order** and records where the failures land.  If the failures are still
all in the first slot, then one case really is enough.  If they spread
out, then the budget has to grow and the old three-case budget was
already arbitrary.

Prints counts only.
"""

from __future__ import annotations

import argparse
import collections
import json
import random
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

    ``all_cases`` is dropped on purpose: the sandbox runs *every* case it
    finds there and decides on the first failure, so leaving it in would
    replay the label's own cases and make the measurement a no-op.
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
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()

    task_cases = {
        str(k): v for k, v in json.loads(CASES.read_text(encoding="utf-8")).items()
    }
    samples = load_jsonl(args.dataset)

    # Only the samples whose task has enough cases for the shuffle to say
    # something: with one case, "the first slot" is the only slot.
    usable = []
    for sample in samples:
        task_id = str((sample.meta or {}).get("task_id"))
        cases = task_cases.get(task_id) or []
        if len(cases) >= 4:
            usable.append((sample, cases[: args.max_cases]))

    if args.limit:
        usable = usable[: args.limit]

    print(f"dataset: {args.dataset}")
    print(f"samples with >= 4 usable cases: {len(usable)}")
    print(f"re-running each against up to {args.max_cases} cases in random order ...")

    def work(item):
        sample, cases = item
        rng = random.Random(args.seed + int(sample.id.split("_")[0][1:]))
        shuffled = list(cases)
        rng.shuffle(shuffled)
        return sample, shuffled, measure(sample, shuffled, args.timeout)

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        outcomes = list(pool.map(work, usable))

    # Where does the first failure land, in the shuffled order?
    first_failure = collections.Counter()
    # How many cases does a budget of k need to catch every defect?
    caught_by = collections.Counter()
    total_failing = 0
    missed_by_budget = collections.Counter()

    for sample, shuffled, failing in outcomes:
        if not failing:
            continue
        total_failing += 1
        first_failure[failing[0]] += 1
        # The smallest prefix that contains a failure.
        prefix = failing[0] + 1
        caught_by[prefix] += 1
        # Which budgets would have missed this defect entirely?
        for budget in range(1, args.max_cases + 1):
            if budget < prefix:
                missed_by_budget[budget] += 1

    print(f"\nsamples with at least one failing case: {total_failing}")
    print("\nposition of the first failure in the SHUFFLED order:")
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

    print(
        "\n-> if the misses are spread evenly, no small budget suffices; "
        "if only the biggest budgets miss, the budget has to grow"
    )


if __name__ == "__main__":
    main()
