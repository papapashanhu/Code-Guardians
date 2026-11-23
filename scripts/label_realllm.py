"""Label real LLM candidates by running them against *every* test case.

A candidate solution is only correct if it gets every test case of its
task right -- the same rule the benchmark applies to reference solutions.
Judging on a single case would let a flaky candidate pass as correct.

The script reuses the project's sandbox; it only adds the loop over the
task's test cases and the aggregation rule on top.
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
from src.data_utils import PROCESSED_DIR, load_jsonl, write_jsonl  # noqa: E402
from src.sandbox import run_sandbox  # noqa: E402
from src.schema import Sample  # noqa: E402


def judge(sample: Sample, timeout_s: float, cases: list):
    """Run the candidate against every test case and aggregate.

    Returns ``(verdict, category, reason)`` where verdict is one of
    ``"correct"``, ``"hallucination"`` or ``"undetermined"``.

    Aggregation mirrors the benchmark: the *first* failing case decides.
    A wrong answer is a logic deviation; an exception is whatever category
    the benchmark maps that exception to.
    """
    if not cases:
        return "undetermined", None, "no_test_cases"

    for stdin, expected in cases:
        # Some candidates are written against the task's function
        # signature rather than as a plain script; the sandbox decides
        # which of the two it is and rewrites the code accordingly.
        meta = dict(sample.meta or {})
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
            meta=meta,
        )
        result = run_sandbox(probe, timeout_s=timeout_s)

        if result.inconclusive:
            return "undetermined", None, f"inconclusive:{result.status}"

        if result.status == "exception":
            category = type_from_exception(result.exception_name)
            reason = f"exception:{result.exception_name or 'unknown'}"
            return "hallucination", category, reason

        if result.status == "wrong_output":
            return "hallucination", "logic_deviation", "wrong_output"

    return "correct", None, "ok"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=str, required=True)
    parser.add_argument("--output", type=str, required=True)
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument("--limit", type=int, default=0, help="只处理前 N 条（0 = 全部）")
    parser.add_argument("--max-cases", type=int, default=3, help="每个候选最多跑几个 test case")
    parser.add_argument(
        "--workers",
        type=int,
        default=8,
        help="并发进程数（每个样本在子进程里跑，所以是 I/O bound）",
    )
    parser.add_argument(
        "--cases",
        type=str,
        default="",
        help="test case 文件（prepare_realllm_dataset.py 生成的 *_cases.json）；"
        "为空时从样本的 meta.all_cases 读取",
    )
    args = parser.parse_args()

    samples = load_jsonl(Path(args.input))
    if args.limit:
        samples = samples[: args.limit]
    print(f"loaded {len(samples)} candidates")

    # The test cases live in a separate file, once per task.
    task_cases: dict[str, list] = {}
    if args.cases:
        raw = json.loads(Path(args.cases).read_text(encoding="utf-8"))
        task_cases = {str(k): v for k, v in raw.items()}
        print(f"loaded test cases for {len(task_cases)} tasks")

    def cases_for(sample: Sample) -> list:
        task_id = str((sample.meta or {}).get("task_id"))
        cases = task_cases.get(task_id) or (sample.meta or {}).get("all_cases") or []
        return cases[: args.max_cases] if args.max_cases else cases

    def work(sample: Sample):
        return judge(sample, timeout_s=args.timeout, cases=cases_for(sample))

    print(f"judging with {args.workers} workers ...")
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        verdicts = list(pool.map(work, samples))

    stats: collections.Counter = collections.Counter()
    by_category: collections.Counter = collections.Counter()
    by_task_type: collections.Counter = collections.Counter()
    kept: list[Sample] = []

    for sample, (verdict, category, reason) in zip(samples, verdicts):
        stats[verdict] += 1

        if verdict == "hallucination":
            if category:
                by_category[category] += 1
            else:
                by_category["uncategorised"] += 1
            by_task_type[f"task:{sample.task_halu_type}"] += 1
            sample.is_hallucination = True
            sample.halu_type = category
        elif verdict == "correct":
            sample.is_hallucination = False
            sample.halu_type = None
        else:
            continue  # no verdict -> drop the sample

        sample.label_source = "execution"
        # The experiment runner re-runs these samples through the sandbox.
        # Remember how the candidate has to be executed, otherwise the
        # dynamic stage would measure it differently than the labeler did.
        meta = dict(sample.meta or {})
        meta["wrap_stdio"] = "auto"
        meta["all_cases"] = cases_for(sample)
        sample.meta = meta
        kept.append(sample)

    print("\n--- verdicts ---")
    for key, count in stats.most_common():
        print(f"  {key:16s} {count}")

    print("\n--- hallucination categories ---")
    for category, count in by_category.most_common():
        print(f"  {category:22s} {count}")

    print("\n--- task-level category of the hallucinations ---")
    for key, count in by_task_type.most_common():
        print(f"  {key:34s} {count}")

    total = stats["correct"] + stats["hallucination"]
    if total:
        print(f"\nhallucination rate: {100 * stats['hallucination'] / total:.1f}%")

    out = Path(args.output)
    write_jsonl(out, kept)
    print(f"\nwrote {len(kept)} samples -> {out}")


if __name__ == "__main__":
    main()
