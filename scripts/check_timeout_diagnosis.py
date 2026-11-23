"""Check that the timeout diagnosis separates hangs from slow-but-correct code.

The sandbox has to tell two things apart:

* a sample that never finishes (an unbounded loop) -- a real defect;
* a sample that is merely slow on this machine -- no verdict at all.

If the second case were reported as a defect, every slow-but-correct program
would become a false positive.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.sandbox import run_sandbox  # noqa: E402
from src.schema import Sample  # noqa: E402

#: Burns CPU for a while and then returns the right answer.  It should be
#: reported as inconclusive, not as a hallucination.
SLOW_BUT_CORRECT = """
def spin(seconds):
    import time
    end = time.time() + seconds
    while time.time() < end:
        pass
    return 42
"""

#: Never returns.  It should be reported as a hang (a real defect).
NEVER_ENDS = """
def spin():
    while True:
        pass
"""


def main() -> int:
    cases = [
        (
            "slow_but_correct",
            Sample(
                id="slow_but_correct",
                code=SLOW_BUT_CORRECT,
                is_hallucination=False,
                halu_type=None,
                mode="call",
                fn_name="spin",
                call_args=[3.0],
                expected_value=42,
            ),
            False,  # must NOT be flagged as a hallucination
        ),
        (
            "never_ends",
            Sample(
                id="never_ends",
                code=NEVER_ENDS,
                is_hallucination=True,
                halu_type="physical_constraint",
                mode="call",
                fn_name="spin",
                call_args=[],
                expected_value=None,
            ),
            True,  # must be flagged as a hallucination
        ),
    ]

    failures = 0
    for name, sample, expect_hallucination in cases:
        # A short budget so the test does not take long: the "slow" case is
        # given a budget it cannot meet.
        result = run_sandbox(sample, timeout_s=1.0)
        ok = result.predicted == expect_hallucination
        if not ok:
            failures += 1
        verdict = "OK " if ok else "BAD"
        print(
            f"{verdict} {name:20s} status={result.status:12s} "
            f"pred={str(result.predicted):5s} expect={str(expect_hallucination):5s} "
            f"inconclusive={str(result.inconclusive):5s}"
        )
        print(f"      detail: {result.detail}")

    print(f"\n{len(cases) - failures}/{len(cases)} timeout classifications correct")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
