"""Check that the stdio rewrite makes the benchmark's candidates runnable.

The candidates in the CodeHalu benchmark are frequently not valid
scripts: models write a top-level ``return`` inside a loop, which only
parses inside a function.  The benchmark rewrites such candidates into a
function body before running them (see
``third_party/CodeHalu/testing_utils.py``); this script checks that our
rewrite (``src/codehalu_stdio.py``) produces parseable code for the same
candidates, and reports how many need the rewrite at all.
"""
from __future__ import annotations

import ast
import sys
import warnings
from collections import Counter
from pathlib import Path

# The benchmark candidates are frequently not valid scripts, and parsing
# them produces a SyntaxWarning each time.  The warnings drown the report.
warnings.filterwarnings("ignore", category=SyntaxWarning)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.codehalu_stdio import needs_function_rewrite, rewrite_as_function  # noqa: E402
from src.data_utils import load_jsonl  # noqa: E402


def main() -> None:
    path = ROOT / "data" / "processed" / "realllm_candidates.jsonl"
    samples = load_jsonl(path)
    print(f"candidates: {len(samples)}")

    stats: Counter = Counter()
    failures: list[str] = []

    for sample in samples:
        code = sample.code
        try:
            ast.parse(code)
            parses_alone = True
        except SyntaxError:
            parses_alone = False

        needs = needs_function_rewrite(code)
        stats["needs_rewrite" if needs else "plain_script"] += 1
        stats["parses_alone" if parses_alone else "broken_alone"] += 1

        if needs:
            rewritten = rewrite_as_function(code)
            try:
                ast.parse(rewritten)
                stats["rewrite_ok"] += 1
            except SyntaxError as exc:
                stats["rewrite_failed"] += 1
                if len(failures) < 8:
                    failures.append(f"{sample.id}: {exc}")

    print("\n--- counts ---")
    for key, count in sorted(stats.items()):
        print(f"  {key:20s} {count}")

    if failures:
        print("\n--- rewrite failures (first 8) ---")
        for line in failures:
            print(f"  {line}")

    # Show one rewritten example so the shape can be eyeballed.
    for sample in samples:
        if needs_function_rewrite(sample.code):
            print("\n--- example rewrite ---")
            print(f"id: {sample.id}")
            print("original head:")
            for line in sample.code.splitlines()[:10]:
                print(f"  |{line}")
            print("rewritten head:")
            for line in rewrite_as_function(sample.code).splitlines()[:12]:
                print(f"  |{line}")
            break


if __name__ == "__main__":
    main()
