"""Check that a dataset carries the test cases the sandbox needs.

The real-LLM set judges each candidate against every test case of its
task and lets the first failing case decide.  The injected set was
built earlier with a single test case per sample, so a comparison
between the two has to be made on the same footing -- otherwise the
experiment compares two different judging procedures.

This script reports what each dataset actually carries.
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
    parser.add_argument("paths", nargs="+")
    args = parser.parse_args()

    for path in args.paths:
        samples = load_jsonl(Path(path))
        modes = collections.Counter(sample.mode for sample in samples)
        with_cases = sum(
            1 for sample in samples if (sample.meta or {}).get("all_cases")
        )
        case_counts = collections.Counter(
            len((sample.meta or {}).get("all_cases") or []) for sample in samples
        )
        hallucinations = sum(1 for sample in samples if sample.is_hallucination)

        print(f"\n{path}")
        print(f"  samples:            {len(samples)}")
        print(f"  hallucinations:     {hallucinations} ({100 * hallucinations / len(samples):.1f}%)")
        print(f"  modes:              {dict(modes)}")
        print(f"  with meta.all_cases: {with_cases}")
        print(f"  case counts:        {dict(sorted(case_counts.items()))}")


if __name__ == "__main__":
    main()
