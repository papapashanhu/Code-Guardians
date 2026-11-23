"""Verify the labels of the pre-experiment set.

The "correct" side of the injected set is the first reference solution
shipped with the CodeHalu benchmark.  Those solutions are *not* guaranteed
to be correct: some are Python-2 era code, some rely on names the benchmark
harness does not provide, and some simply do not pass the benchmark's own
test cases.  Using them as ground truth without checking would poison every
precision and recall number in the experiment.

This script runs the reference solution of every task against *all* of its
test cases and keeps only the tasks whose reference passes every case.  A
task that fails is dropped entirely, because an injected defect on top of an
already-broken reference is not a meaningful sample either.
"""
from __future__ import annotations

import argparse
import collections
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data_utils import PROCESSED_DIR, load_jsonl, write_jsonl  # noqa: E402
from src.sandbox import run_sandbox_batch  # noqa: E402


def task_key(sample_id: str) -> str:
    """``<type>-<task_id>-<case>-<ok|bad>`` -> ``<type>-<task_id>``."""
    parts = sample_id.rsplit("-", 2)
    if len(parts) == 3:
        return f"{parts[0]}-{parts[1]}"
    return sample_id


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=str, default=str(PROCESSED_DIR / "preexp_injected.jsonl"))
    parser.add_argument("--output", type=str, default=str(PROCESSED_DIR / "preexp_verified.jsonl"))
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument("--keep-ok", type=int, default=0,
                        help="1 = 保留校验失败的正确样本（仅用于诊断）")
    args = parser.parse_args()

    samples = load_jsonl(Path(args.input))
    print(f"loaded {len(samples)} samples")

    # Only the reference ("ok") samples decide whether a task is trustworthy.
    ok_samples = [s for s in samples if not s.is_hallucination]
    results = run_sandbox_batch(ok_samples, timeout_s=args.timeout)

    passed_cases: set[str] = set()
    failed_cases: set[str] = set()
    reasons: collections.Counter = collections.Counter()
    for sample, result in zip(ok_samples, results):
        key = f"{task_key(sample.id)}#{sample.id.rsplit('-', 1)[-1]}"
        if result.status == "ok":
            passed_cases.add(key)
        else:
            failed_cases.add(key)
            reasons[result.status] += 1

    # A task survives only if every one of its cases passed.
    task_cases: dict[str, list[str]] = collections.defaultdict(list)
    for sample in ok_samples:
        task_cases[task_key(sample.id)].append(
            f"{task_key(sample.id)}#{sample.id.rsplit('-', 1)[-1]}"
        )

    good_tasks = {
        task for task, cases in task_cases.items()
        if all(case in passed_cases for case in cases)
    }
    print(f"tasks: {len(task_cases)}, fully passing: {len(good_tasks)}")
    print(f"reference failure reasons: {dict(reasons)}")

    kept: list = []
    dropped_tasks: set[str] = set()
    for sample in samples:
        task = task_key(sample.id)
        if task in good_tasks:
            kept.append(sample)
            continue
        dropped_tasks.add(task)
        # A task whose reference solution does not pass its own test cases is
        # unreliable.  Its *negative* sample must be dropped as well: the
        # injected defect is layered on top of an already-broken reference,
        # so the sample would be wrong for the reference's reason rather than
        # for the injected defect's reason.  Keeping it would poison the
        # per-category detection rates.
        if not sample.is_hallucination and args.keep_ok:
            kept.append(sample)

    # Report what was dropped.
    dropped_correct = sum(1 for s in ok_samples if task_key(s.id) not in good_tasks)
    dropped_negative = sum(
        1 for s in samples if s.is_hallucination and task_key(s.id) not in good_tasks
    )
    print(
        f"kept {len(kept)} samples "
        f"(dropped {dropped_correct} unreliable reference cases "
        f"and {dropped_negative} negatives built on them, "
        f"across {len(dropped_tasks)} tasks)"
    )

    modes: collections.Counter = collections.Counter(s.mode for s in kept)
    print(f"modes: {dict(modes)}")

    out = Path(args.output)
    write_jsonl(out, kept)
    print(f"wrote -> {out}")


if __name__ == "__main__":
    main()
