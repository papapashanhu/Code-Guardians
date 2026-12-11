"""The cross-candidate test: a defect that only shows on *other* inputs.

The 800-sample subset cannot show this by construction: its budget is the
three cases the labeller used, and the labeller judged a candidate by
exactly those cases.  So a candidate that is wrong only on an input the
labeller never ran is labelled correct, and no strategy can be rewarded
for finding it.

The task's *full* case list is the answer.  For the tasks that ship both
correct and defective candidates -- 64 of 448 tasks -- a correct
candidate that fails some case beyond the first three reveals a defect
the labels do not see.  This script counts those cases:

* per candidate: the first failing case index on the full case list;
* how much of that list the 3-case budget covers;
* what a larger budget would buy.

It reuses the graded verdict path, so the numbers are the same ones the
cascade would produce.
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
from src.graded import BudgetPlan, run_graded  # noqa: E402
from src.schema import Sample  # noqa: E402

CASES = ROOT / "data" / "processed" / "realllm_candidates_cases.json"


def _widened(sample: Sample, cases: list, budget: int) -> Sample:
    meta = dict(sample.meta or {})
    meta["all_cases"] = cases
    return Sample(
        id=sample.id,
        code=sample.code,
        is_hallucination=sample.is_hallucination,
        halu_type=sample.halu_type,
        mode=sample.mode,
        stdin=sample.stdin,
        expected_stdout=sample.expected_stdout,
        fn_name=sample.fn_name,
        source=sample.source,
        task_halu_type=sample.task_halu_type,
        label_source=sample.label_source,
        meta=meta,
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dataset",
        type=Path,
        default=ROOT / "data" / "processed" / "realllm_subset.jsonl",
    )
    parser.add_argument("--timeout", type=float, default=6.0)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument(
        "--budgets", default="3,6,10",
        help="case budgets to compare (the first is the current default)",
    )
    args = parser.parse_args()

    task_cases = json.loads(CASES.read_text(encoding="utf-8"))
    samples = load_jsonl(args.dataset)
    budgets = [int(b) for b in args.budgets.split(",")]

    # Only the samples labelled correct can reveal a hidden defect; the
    # labelled defects are already caught.
    correct = [s for s in samples if not s.is_hallucination]
    print(f"samples: {len(samples)}  labelled correct: {len(correct)}")
    print(f"budgets compared: {budgets}")

    def work(sample: Sample):
        cases = list(task_cases.get(str((sample.meta or {}).get("task_id"))) or [])
        if len(cases) <= budgets[0]:
            return sample.id, {b: None for b in budgets}, len(cases)
        outcomes = {}
        for budget in budgets:
            if len(cases) <= budget:
                outcomes[budget] = None
                continue
            verdict = run_graded(
                _widened(sample, cases, budget),
                BudgetPlan(cases=budget),
                timeout_s=args.timeout,
            )
            outcomes[budget] = (
                "undetermined"
                if verdict.inconclusive
                else ("fails" if verdict.predicted else "passes")
            )
        return sample.id, outcomes, len(cases)

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        results = list(pool.map(work, correct))

    covered = [r for r in results if r[2] > budgets[0]]
    print(f"\ncorrect samples whose task has more than {budgets[0]} cases: {len(covered)}")

    for budget in budgets:
        counts = collections.Counter(
            out[budget] for _, out, _ in covered if out[budget] is not None
        )
        print(f"  budget {budget:2d}: {dict(counts)}")

    flips = [
        (sample_id, out)
        for sample_id, out, _ in covered
        if out[budgets[0]] == "passes"
        and any(out[b] == "fails" for b in budgets[1:])
    ]
    print(f"\ncorrect-labelled samples that FAIL only with a larger budget: {len(flips)}")
    for sample_id, out in flips[:20]:
        print("  ", sample_id, out)


if __name__ == "__main__":
    main()
