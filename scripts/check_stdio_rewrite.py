"""Check that the stdio rewrite reproduces the benchmark's own behaviour."""
from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.codehalu_stdio import needs_function_rewrite, rewrite_as_function
from src.data_utils import load_jsonl


def main() -> None:
    path = ROOT / "data" / "processed" / "realllm_candidates.jsonl"
    samples = load_jsonl(path)

    parse_ok = 0
    parse_fail = 0
    needs = 0
    failures: list[tuple[str, str]] = []

    for sample in samples:
        rewritten = rewrite_as_function(sample.code)
        try:
            ast.parse(rewritten)
            parse_ok += 1
        except SyntaxError as exc:
            parse_fail += 1
            if len(failures) < 10:
                failures.append((sample.id, str(exc)))

        if needs_function_rewrite(sample.code):
            needs += 1

    print(f"candidates: {len(samples)}")
    print(f"need function rewrite: {needs} ({100 * needs / len(samples):.1f}%)")
    print(f"rewritten parses OK:   {parse_ok}")
    print(f"rewritten fails:       {parse_fail}")

    for sample_id, error in failures:
        print(f"  {sample_id}: {error}")

    print("\n--- sample rewrite ---")
    sample = next(s for s in samples if s.id == "t22_s5")
    for line in rewrite_as_function(sample.code).split("\n")[:14]:
        print("  |" + line)


if __name__ == "__main__":
    main()
