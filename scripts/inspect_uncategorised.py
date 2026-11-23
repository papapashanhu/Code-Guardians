"""Show the exceptions behind the 'uncategorised' hallucinations."""
from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data_utils import load_jsonl
from src.sandbox import run_sandbox
from src.schema import Sample


def main() -> None:
    labeled = load_jsonl(ROOT / "data" / "processed" / "realllm_labeled_test.jsonl")
    cases = json.loads(
        (ROOT / "data" / "processed" / "realllm_candidates_cases.json").read_text(
            encoding="utf-8"
        )
    )

    counts: collections.Counter = collections.Counter()
    shown = 0

    for sample in labeled:
        if not sample.is_hallucination or sample.halu_type is not None:
            continue
        task_id = str((sample.meta or {}).get("task_id"))
        task_cases = cases.get(task_id) or []
        if not task_cases:
            continue
        meta = dict(sample.meta or {})
        meta["wrap_stdio"] = "auto"
        probe = Sample(
            id=sample.id,
            code=sample.code,
            is_hallucination=False,
            halu_type=None,
            mode="stdio",
            stdin=task_cases[0][0],
            expected_stdout=task_cases[0][1],
            meta=meta,
        )
        result = run_sandbox(probe, timeout_s=5.0)
        counts[result.exception_name or result.status] += 1
        if shown < 5:
            shown += 1
            print(f"{sample.id}: {result.status} {result.exception_name!r}")
            print(f"   {result.detail[:150]}")

    print("\n--- exception names of uncategorised hallucinations ---")
    for name, count in counts.most_common():
        print(f"  {name:24s} {count}")


if __name__ == "__main__":
    main()
