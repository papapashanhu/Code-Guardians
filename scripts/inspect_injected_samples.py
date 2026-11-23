"""Show what an injected sample carries, and how it was labelled.

The injected set and the real-LLM set are not comparable as they stand:
the injected samples carry no test cases and were labelled by the
injection process, while the real-LLM samples were labelled by running
them.  A comparison between the two needs both sides on the same
footing.

This script prints the shape of an injected sample so the difference is
concrete rather than a claim.
"""
from __future__ import annotations

import argparse
import collections
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data_utils import load_jsonl  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dataset",
        type=str,
        default=str(ROOT / "data" / "processed" / "preexp_verified.jsonl"),
    )
    parser.add_argument("--count", type=int, default=3)
    args = parser.parse_args()

    samples = load_jsonl(Path(args.dataset))
    print(f"{len(samples)} samples\n")

    print("=== label sources ===")
    for source, count in collections.Counter(
        sample.label_source for sample in samples
    ).most_common():
        print(f"  {source or '(none)':16s} {count}")

    print("\n=== modes and oracles ===")
    print(
        f"  with expected_stdout: "
        f"{sum(1 for s in samples if s.expected_stdout is not None)}"
    )
    print(f"  with expected_value:  {sum(1 for s in samples if s.expected_value is not None)}")
    print(f"  with fn_name:         {sum(1 for s in samples if s.fn_name)}")

    print("\n=== sample headers ===")
    for sample in samples[: args.count]:
        print(f"\n--- {sample.id} ---")
        print(f"  mode={sample.mode}  halu={sample.is_hallucination}  type={sample.halu_type}")
        print(f"  task_halu_type={sample.task_halu_type}  label_source={sample.label_source}")
        print(f"  meta keys: {sorted((sample.meta or {}).keys())}")
        print(f"  expected_stdout={sample.expected_stdout!r}")
        print(f"  code:\n{indent(sample.code, '    ')}")


def indent(text: str, prefix: str) -> str:
    return "\n".join(prefix + line for line in (text or "").split("\n")[:14])


if __name__ == "__main__":
    main()
