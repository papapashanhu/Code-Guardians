"""Characterise the nine defects that the first test case does not catch.

The routing signal cannot find them (8 of 9 trigger no rule) and
neither can any signal derived from the first case's output (all 9
produce a *perfectly* correct first output).  The question left is
whether they share a *shape* that a targeted static rule could look
for.

This script reports, for every sample:

* the hallucination type and the injection type;
* how many test cases the sample carries;
* the size of each case's input -- because a plausible mechanism is
  that the first case is a degenerate small input and the defect only
  shows up on larger ones;
* whether *other* candidates of the same task are also defective.

The last point matters: if the defects cluster inside a task, then a
single task's candidates can be judged together, and one execution
can convict several candidates at once.
"""

from __future__ import annotations

import argparse
import collections
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data_utils import load_jsonl  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dataset",
        type=Path,
        default=ROOT / "data" / "processed" / "realllm_subset.jsonl",
    )
    parser.add_argument(
        "--report", type=Path, default=ROOT / "results" / "silent_defect_profile.json"
    )
    args = parser.parse_args()

    samples = load_jsonl(args.dataset)
    usable = [s for s in samples if (s.meta or {}).get("all_cases")]

    silent_ids = {
        "t1431_s6",
        "t2230_s3",
        "t1062_s9",
        "t1062_s4",
        "t75_s5",
        "t1496_s1",
        "t3780_s11",
        "t914_s10",
        "t914_s12",
    }

    print("=== the nine silent defects ===")
    for sample in usable:
        if sample.id not in silent_ids:
            continue
        cases = sample.meta["all_cases"]
        sizes = [len(stdin) for stdin, _ in cases]
        print(
            f"  {sample.id:14s} task={sample.meta.get('task_id'):>6} "
            f"halu={str(sample.halu_type):26s} task_halu={str(sample.task_halu_type):22s} "
            f"cases={len(cases)} input_sizes={sizes}"
        )

    print("\n=== how the injection type distributes ===")
    by_type = collections.Counter()
    by_type_defect = collections.Counter()
    for sample in usable:
        key = (sample.task_halu_type or "none", sample.is_hallucination)
        by_type[key] += 1
    types = sorted({k[0] for k in by_type})
    print(f"  {'type':24s} {'defect':>8s} {'clean':>8s} {'defect%':>9s}")
    for key in types:
        defect = by_type[(key, True)]
        clean = by_type[(key, False)]
        share = defect / max(1, defect + clean)
        print(f"  {key:24s} {defect:8d} {clean:8d} {share:9.3f}")

    print("\n=== do defects cluster inside a task? ===")
    task_total = collections.Counter()
    task_defect = collections.Counter()
    for sample in usable:
        task = sample.meta.get("task_id")
        task_total[task] += 1
        if sample.is_hallucination:
            task_defect[task] += 1
    multi = {t: d for t, d in task_defect.items() if d > 1}
    print(f"  tasks with more than one defect: {len(multi)}")
    print(f"  tasks total: {len(task_total)}")
    biggest = sorted(task_defect.items(), key=lambda kv: -kv[1])[:10]
    for task, count in biggest:
        print(f"    task {task:>6}: {count}/{task_total[task]} candidates defective")

    print("\n=== case count distribution ===")
    print(
        "  ",
        dict(collections.Counter(len(s.meta["all_cases"]) for s in usable)),
    )
    print("\n=== first-case input size: defect vs clean ===")
    for label, group in (
        ("defect", [s for s in usable if s.is_hallucination]),
        ("clean", [s for s in usable if not s.is_hallucination]),
    ):
        sizes = sorted(len(s.meta["all_cases"][0][0]) for s in group)
        if not sizes:
            continue
        print(
            f"  {label:8s} n={len(group):4d} min={sizes[0]} "
            f"median={sizes[len(sizes)//2]} max={sizes[-1]}"
        )

    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(
        json.dumps(
            {
                "silent": sorted(silent_ids),
                "type_distribution": {
                    f"{k[0]}|{'defect' if k[1] else 'clean'}": v
                    for k, v in by_type.items()
                },
                "tasks_with_multiple_defects": len(multi),
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    print(f"\nreport written to {args.report}")


if __name__ == "__main__":
    main()
