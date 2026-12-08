"""Are the sample's cases the task's cases, or a different set?

The failure-depth measurements disagree with the cascade evaluation:

* shuffling the **task's** cases put every one of the 52 failures in
  slot 0;
* but a one-case budget missed 9 of the 120 defects.

Both can hold if the two measurements do not use the same cases.  The
sample carries ``meta["all_cases"]`` -- the cases the labeller used --
and the task carries its own full list.  If those are different sets, or
the same set in a different order, the two numbers are measuring
different things.

This script compares them without executing anything.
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

CASES = ROOT / "data" / "processed" / "realllm_candidates_cases.json"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dataset",
        type=Path,
        default=ROOT / "data" / "processed" / "realllm_subset.jsonl",
    )
    args = parser.parse_args()

    task_cases = {
        str(k): v for k, v in json.loads(CASES.read_text(encoding="utf-8")).items()
    }
    samples = load_jsonl(args.dataset)

    relation = collections.Counter()
    sizes = collections.Counter()
    position = collections.Counter()
    examples: list[str] = []

    for sample in samples:
        meta = sample.meta or {}
        task_id = str(meta.get("task_id"))
        mine = list(meta.get("all_cases") or [])
        theirs = list(task_cases.get(task_id) or [])
        sizes[len(mine)] += 1
        if not theirs:
            relation["no task list"] += 1
            continue
        if not mine:
            relation["no sample cases"] += 1
            continue

        if mine == theirs:
            relation["identical (sample == task, whole list)"] += 1
            continue
        if mine == theirs[: len(mine)]:
            relation["prefix of the task list"] += 1
            continue
        if mine == theirs[-len(mine) :]:
            relation["suffix of the task list"] += 1
            continue

        mine_set = {tuple(c) for c in mine}
        task_set = {tuple(c) for c in theirs}
        if mine_set <= task_set:
            relation["a subset of the task list, different order"] += 1
            # Where in the task list does the sample's first case sit?
            for index, case in enumerate(theirs):
                if tuple(case) == tuple(mine[0]):
                    position[index] += 1
                    if len(examples) < 10:
                        examples.append(
                            f"  {sample.id:14s} task={task_id:>6s} "
                            f"sample_cases={len(mine)} task_cases={len(theirs)} "
                            f"sample_first_case_is_task_case_{index}"
                        )
                    break
        else:
            relation["different cases altogether"] += 1

    print(f"dataset: {args.dataset}")
    print(f"samples: {len(samples)}")
    print("\nhow the sample's cases relate to the task's cases:")
    for key, count in relation.most_common():
        print(f"  {count:>5}  {key}")

    print("\nhow many cases the sample carries:")
    for count, number in sorted(sizes.items()):
        print(f"  {count} case(s): {number}")

    if position:
        print("\nwhere the sample's first case sits in the task's list:")
        for index, count in sorted(position.items())[:12]:
            print(f"  task case {index:>3}: {count}")
        print("\nexamples:")
        for line in examples:
            print(line)


if __name__ == "__main__":
    main()
