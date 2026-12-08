"""Re-label a sample with many more test cases than the labeller used.

Why this matters
----------------
The labels of the real-LLM dataset were derived by executing each
candidate against **three** test cases of its task, and the dynamic
strategy judges a candidate by executing the **same three** cases.  So
the dynamic strategy's perfect score is partly circular: it cannot
disagree with the label about a defect that only shows up on case 47.

This script re-judges a stratified sample with many more cases and
reports how many labels flip.  A flip means the original label missed a
real defect, and the three-case budget is not enough.

The result decides whether "improve recall" is even available as a
goal on this dataset, or whether the honest comparison has to be made
at a fixed budget instead.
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

from src.codehalu_labels import type_from_exception  # noqa: E402
from src.data_utils import load_jsonl  # noqa: E402
from src.sandbox import run_sandbox  # noqa: E402
from src.schema import Sample  # noqa: E402

CASES = ROOT / "data" / "processed" / "realllm_candidates_cases.json"


def judge(sample: Sample, cases: list, timeout_s: float) -> tuple[str, str | None, str]:
    """Judge a candidate against the given cases; the first failure decides."""
    for stdin, expected in cases:
        meta = dict(sample.meta or {})
        # Drop the label's own case list: the sandbox would otherwise run
        # *those* cases and decide on the first failure, which makes the
        # measurement a no-op -- it would just reproduce the label.
        meta.pop("all_cases", None)
        meta["wrap_stdio"] = "auto"
        probe = Sample(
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
            label_source=sample.label_source,
            meta=meta,
        )
        result = run_sandbox(probe, timeout_s=timeout_s)
        if result.inconclusive:
            return "undetermined", None, result.status
        if result.status == "exception":
            return "hallucination", type_from_exception(result.exception_name), "exception"
        if result.status == "wrong_output":
            return "hallucination", "logic_deviation", "wrong_output"
    return "correct", None, "ok"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dataset",
        type=Path,
        default=ROOT / "data" / "processed" / "realllm_subset.jsonl",
    )
    parser.add_argument("--max-cases", type=int, default=30)
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument("--workers", type=int, default=12)
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()

    task_cases = {
        str(k): v for k, v in json.loads(CASES.read_text(encoding="utf-8")).items()
    }
    samples = load_jsonl(args.dataset)
    if args.limit:
        samples = samples[: args.limit]

    print(f"dataset: {args.dataset}")
    print(f"samples: {len(samples)}")

    # How many cases each sample could have been judged with.
    used = collections.Counter()
    available = []
    for sample in samples:
        meta = sample.meta or {}
        used[len(meta.get("all_cases") or [])] += 1
        cases = task_cases.get(str(meta.get("task_id"))) or []
        available.append(len(cases))
    available.sort()
    print(f"cases the labeller used : {dict(sorted(used.items()))}")
    print(
        f"cases available per task: min={available[0]} "
        f"median={available[len(available) // 2]} max={available[-1]}"
    )

    # Only the samples that were labelled correct can flip into
    # hallucinations; a sample already labelled wrong stays wrong.
    to_judge = [s for s in samples if not s.is_hallucination]
    print(f"\nre-judging {len(to_judge)} 'correct' samples with up to {args.max_cases} cases ...")

    def work(sample: Sample):
        task_id = str((sample.meta or {}).get("task_id"))
        cases = (task_cases.get(task_id) or [])[: args.max_cases]
        return sample, judge(sample, cases, args.timeout)

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        outcomes = list(pool.map(work, to_judge))

    flipped = collections.Counter()
    inconclusive = 0
    examples = []
    for sample, (verdict, category, reason) in outcomes:
        if verdict == "undetermined":
            inconclusive += 1
            continue
        if verdict == "hallucination":
            flipped[category or "uncategorised"] += 1
            if len(examples) < 8:
                examples.append(
                    f"  {sample.id} task={sample.meta.get('task_id')} "
                    f"-> {category} ({reason})"
                )

    print(f"\nresults:")
    print(f"  still correct : {len(to_judge) - sum(flipped.values()) - inconclusive}")
    print(f"  FLIPPED       : {sum(flipped.values())}")
    print(f"  undetermined  : {inconclusive}")
    if flipped:
        print("\nflipped by category:")
        for category, count in flipped.most_common():
            print(f"  {category:24s} {count}")
        print("\nexamples:")
        for row in examples:
            print(row)

    rate = sum(flipped.values()) / max(1, len(to_judge))
    print(f"\nflip rate among 'correct' samples: {rate:.4f}")
    print(
        "-> the three-case budget misses this fraction of the real "
        "defects; the dynamic strategy cannot see them either"
    )


if __name__ == "__main__":
    main()
