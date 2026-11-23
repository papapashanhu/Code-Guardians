"""Smoke-test the golden sample set.

The golden set is the hand-written sanity check of the whole pipeline: a
sample whose label does not match what the dynamic stage observes means the
harness, not the code under test, is broken.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data_utils import load_golden  # noqa: E402
from src.sandbox import run_sandbox  # noqa: E402


def main() -> int:
    failures = 0
    for sample in load_golden():
        result = run_sandbox(sample, timeout_s=2.0)
        match = result.predicted == sample.is_hallucination
        if not match:
            failures += 1
        verdict = "OK " if match else "BAD"
        print(
            f"{verdict} {sample.id:20s} truth={str(sample.is_hallucination):5s} "
            f"pred={str(result.predicted):5s} status={result.status:16s} "
            f"exc={result.exception_name!r}"
        )
        if not match:
            print(f"      detail: {result.detail}")
    print(f"\n{len(load_golden()) - failures}/{len(load_golden())} golden samples behave as labelled")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
