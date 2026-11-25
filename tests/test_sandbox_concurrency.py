"""A slow but correct sample must not be convicted under load.

The sandbox's wall-clock budget is a wall-clock budget.  A sample that
needs two seconds on its own can need six when twelve samples run at
once, and the sandbox then re-runs it with a generous budget to tell a
stuck program from a slow machine.

If that re-run happens under the same load, a merely slow program is
called stuck -- a false positive that depends on how busy the machine
happens to be.  These tests pin the behaviour.
"""
from __future__ import annotations

import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.sandbox import _GATE, run_sandbox  # noqa: E402
from src.schema import Sample  # noqa: E402


def _slow_sample(seconds: float) -> Sample:
    """A sample that burns some CPU and then prints the right answer."""
    code = (
        "import time\n"
        f"end = time.time() + {seconds}\n"
        "total = 0\n"
        "while time.time() < end:\n"
        "    total += 1\n"
        "print('done')\n"
    )
    return Sample(
        id="slow",
        code=code,
        mode="stdio",
        is_hallucination=False,
        halu_type="correct",
        expected_stdout="done\n",
    )


def test_a_slow_sample_passes_when_it_is_alone() -> None:
    """The baseline: without load, the sample finishes inside its budget."""
    result = run_sandbox(_slow_sample(1.0), timeout_s=10.0)
    assert result.status == "ok"
    assert result.predicted is False


def test_a_slow_sample_is_not_convicted_under_load() -> None:
    """Under load the sample may miss its budget, but must not be convicted.

    The diagnostic that tells a stuck program from a slow machine gets
    the machine to itself, so the sample is given the time it needs and
    is judged on what it does, not on how busy the machine was.
    """
    sample = _slow_sample(1.0)

    def neighbour(_index: int) -> None:
        run_sandbox(_slow_sample(1.5), timeout_s=10.0)

    with ThreadPoolExecutor(max_workers=12) as pool:
        futures = [pool.submit(neighbour, index) for index in range(12)]
        result = run_sandbox(sample, timeout_s=10.0)
        for future in futures:
            future.result()

    assert result.predicted is False, (
        f"the sample was convicted: status={result.status} detail={result.detail!r}"
    )


def test_the_gate_reports_a_quiet_machine() -> None:
    """The gate has to notice when the machine is free."""
    _GATE.enter()
    try:
        assert _GATE.wait_for_quiet(timeout_s=0.2, exclude_self=True) is True
    finally:
        _GATE.leave()


def test_the_gate_sees_a_busy_machine() -> None:
    """The gate has to notice when the machine is not free."""
    _GATE.enter()
    _GATE.enter()
    try:
        started = time.monotonic()
        quiet = _GATE.wait_for_quiet(timeout_s=0.3, exclude_self=False)
        elapsed = time.monotonic() - started
        assert quiet is False
        # It must give up rather than wait forever.
        assert elapsed < 2.0
    finally:
        _GATE.leave()
        _GATE.leave()
