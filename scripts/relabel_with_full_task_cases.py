"""Re-judge every sample with its task's *full* case list.

The budget of three cases was chosen from a measurement on the three
cases the labeller used.  This script widens the budget to the task's
whole case list (:data:`CASES`) and re-runs the graded verdict, to
answer a question the labels cannot: are there samples labelled
*correct* that actually fail on a case the labeller never ran?

The cases file is the task's own list, so it is a superset of the
sample's -- :mod:`scripts.compare_case_lists` showed every sample's
list is identical to, or a prefix of, the task's.

The output is a count per (label, verdict) cell.  The interesting cell
is ``correct -> fails``: it is the recall headroom the benchmark's
labels do not see.
"""

from __future__ import annotations

import argparse
import collections
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data_utils import load_jsonl  # noqa: E402
from src.graded import BudgetPlan, run_graded  # noqa: E402
from src.schema import Sample  # noqa: E402

CASES = ROOT / "data" / "processed" / "realllm_candidates_cases.json"


def _full_cases(sample: Sample, task_cases: dict) -> list:
    task_id = str((sample.meta or {}).get("task_id"))
    return list(task_cases.get(task_id) or [])


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dataset",
        type=Path,
        default=ROOT / "data" / "processed" / "realllm_subset.jsonl",
    )
    parser.add_argument("--timeout", type=float, default=6.0)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()

    import json

    task_cases = json.loads(CASES.read_text(encoding="utf-8"))
    samples = load_jsonl(args.dataset)
    if args.limit:
        samples = samples[: args.limit]

    def work(sample: Sample):
        cases = _full_cases(sample, task_cases)
        if not cases:
            return sample, None
        meta = dict(sample.meta or {})
        meta["all_cases"] = cases
        widened = Sample(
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
        plan = BudgetPlan(cases=min(6, len(cases)))
        return sample, run_graded(widened, plan, timeout_s=args.timeout)

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        outcomes = list(pool.map(work, samples))

    cells: collections.Counter = collections.Counter()
    flips: list[str] = []
    for sample, verdict in outcomes:
        if verdict is None:
            cells["no cases"] += 1
            continue
        label = "defect" if sample.is_hallucination else "correct"
        outcome = "undetermined" if verdict.inconclusive else (
            "fails" if verdict.predicted else "passes"
        )
        cells[f"{label} -> {outcome}"] += 1
        if label == "correct" and outcome == "fails":
            flips.append(sample.id)
        if label == "defect" and outcome == "passes":
            flips.append(sample.id + " (missed)")

    print(f"dataset: {args.dataset}")
    print(f"samples: {len(samples)}")
    print("\nlabel -> verdict, with the task's full case list:")
    for key, count in sorted(cells.items()):
        print(f"  {key:22s} {count:4d}")

    print(f"\nsamples whose verdict disagrees with the label: {len(flips)}")
    for item in flips[:30]:
        print(f"  {item}")


if __name__ == "__main__":
    main()
