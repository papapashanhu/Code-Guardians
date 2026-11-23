"""Show which exceptions the real-LLM candidates actually raise.

``src/codehalu_labels.py`` maps the benchmark's exception signatures onto
the eight categories.  This script reports every exception the candidates
raise, so it is visible which ones the taxonomy covers and which ones fall
outside it.
"""
from __future__ import annotations

import collections
import json
import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore", category=SyntaxWarning)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.codehalu_labels import EXCEPTION_TO_TYPE  # noqa: E402
from src.data_utils import load_jsonl  # noqa: E402
from src.sandbox import run_sandbox  # noqa: E402
from src.schema import Sample  # noqa: E402


def main() -> None:
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 200

    samples = load_jsonl(ROOT / "data" / "processed" / "realllm_candidates.jsonl")[:limit]
    raw_cases = json.loads(
        (ROOT / "data" / "processed" / "realllm_candidates_cases.json").read_text(encoding="utf-8")
    )

    counts: collections.Counter = collections.Counter()
    mapped: collections.Counter = collections.Counter()
    examples: dict[str, str] = {}

    for sample in samples:
        meta = sample.meta or {}
        cases = raw_cases.get(str(meta.get("task_id"))) or []
        if not cases:
            continue
        probe_meta = dict(meta)
        probe_meta["wrap_stdio"] = "auto"
        probe = Sample(
            id=sample.id,
            code=sample.code,
            is_hallucination=False,
            halu_type=None,
            mode="stdio",
            stdin=cases[0][0],
            expected_stdout=cases[0][1],
            meta=probe_meta,
        )
        result = run_sandbox(probe, timeout_s=5.0)
        if result.status != "exception":
            continue
        name = result.exception_name or "unknown"
        counts[name] += 1
        category = EXCEPTION_TO_TYPE.get(name)
        if category:
            mapped[category] += 1
        examples.setdefault(name, f"{sample.id}: {result.detail[:90]}")

    print(f"examined {len(samples)} candidates\n")
    print("--- exceptions raised ---")
    for name, count in counts.most_common():
        category = EXCEPTION_TO_TYPE.get(name)
        tag = category if category else "NOT IN TAXONOMY"
        print(f"  {name:24s} {count:4d}   {tag}")
        print(f"      {examples[name]}")

    print("\n--- covered by the taxonomy ---")
    total = sum(counts.values())
    covered = sum(counts[n] for n in counts if n in EXCEPTION_TO_TYPE)
    print(f"  {covered}/{total} ({100 * covered / total if total else 0:.1f}%)")


if __name__ == "__main__":
    main()
