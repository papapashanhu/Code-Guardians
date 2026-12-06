"""Build a stratified subset of the real-LLM dataset for fast iteration.

The full dataset is 390 MB and takes ten minutes to load, which is too
slow to iterate on.  This writes a stratified subset: every
hallucination is kept, and the correct samples are sampled so that the
hallucination rate of the subset matches the full dataset.

The subset keeps the *same* metadata, so the same scripts work on it.
"""

from __future__ import annotations

import argparse
import json
import random
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "data" / "processed" / "realllm_labeled.jsonl"
TARGET = ROOT / "data" / "processed" / "realllm_subset.jsonl"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--size", type=int, default=800)
    parser.add_argument("--seed", type=int, default=20261206)
    parser.add_argument("--output", type=Path, default=TARGET)
    args = parser.parse_args()

    rng = random.Random(args.seed)

    negatives: list[dict] = []
    positives: list[dict] = []
    with SOURCE.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            record = json.loads(line)
            (positives if record["is_hallucination"] else negatives).append(record)

    total = len(positives) + len(negatives)
    rate = len(positives) / total
    want_pos = int(args.size * rate)
    want_neg = args.size - want_pos

    picked_pos = positives if len(positives) <= want_pos else rng.sample(positives, want_pos)
    picked_neg = negatives if len(negatives) <= want_neg else rng.sample(negatives, want_neg)

    rows = picked_pos + picked_neg
    rng.shuffle(rows)

    with args.output.open("w", encoding="utf-8") as handle:
        for record in rows:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")

    print(f"full dataset : {total} ({len(positives)} hallucinations)")
    print(f"subset       : {len(rows)} ({len(picked_pos)} hallucinations)")
    print(f"rate         : {len(picked_pos) / len(rows):.4f} (full: {rate:.4f})")
    print(f"-> {args.output}")

    # The task mix matters: a subset that samples whole tasks would make
    # the cross-candidate comparison meaningless, so report the spread.
    tasks = Counter(str((r.get("meta") or {}).get("task_id")) for r in rows)
    print(f"tasks in subset: {len(tasks)}")
    print(f"candidates per task: {dict(sorted(Counter(tasks.values()).items()))}")


if __name__ == "__main__":
    main()
