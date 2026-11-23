"""Add the execution hints the runner needs to a labelled dataset.

The labeller decides a candidate with the benchmark's stdio rewrite
applied; the experiment runner has to judge the very same candidate the
same way, or the two stages disagree about the same code.  The hints live
in the sample's ``meta``:

``wrap_stdio``
    ``"auto"`` -- let the sandbox decide whether the candidate has to be
    rewritten into a function body.
``all_cases``
    the test cases of the task, so the runner can judge against all of
    them rather than just the first.

This script patches an existing labelled file in place; it does not
re-execute anything.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data_utils import load_jsonl, write_jsonl  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=str, required=True)
    parser.add_argument("--output", type=str, default="")
    parser.add_argument("--cases", type=str, required=True)
    parser.add_argument("--max-cases", type=int, default=3)
    args = parser.parse_args()

    task_cases = json.loads(Path(args.cases).read_text(encoding="utf-8"))
    samples = load_jsonl(Path(args.input))
    print(f"loaded {len(samples)} samples, {len(task_cases)} tasks with test cases")

    patched = 0
    for sample in samples:
        meta = dict(sample.meta or {})
        task_id = str(meta.get("task_id"))
        cases = task_cases.get(task_id) or meta.get("all_cases") or []
        if args.max_cases:
            cases = cases[: args.max_cases]
        meta["wrap_stdio"] = "auto"
        meta["all_cases"] = cases
        sample.meta = meta
        patched += 1

    out = Path(args.output or args.input)
    write_jsonl(out, samples)
    print(f"patched {patched} samples -> {out}")


if __name__ == "__main__":
    main()
