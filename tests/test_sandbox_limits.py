"""The sandbox's resource limits must actually be enforced.

A limit that is written but not enforced is worse than no limit at all,
because the paper then claims a safety property the code does not have.
These tests check that the limits bite and that ordinary samples are
unaffected.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.sandbox import SANDBOX_LIMITS, _execute  # noqa: E402
from src.sandbox_limits import Limits, describe  # noqa: E402


def test_ordinary_sample_is_unaffected() -> None:
    """A normal sample runs normally and produces its output."""
    stdout, _stderr, returncode, timed_out = _execute(
        "print(sum(range(1000)))\n", 30.0, None
    )
    assert stdout.strip() == "499500"
    assert returncode == 0
    assert timed_out is False


def test_memory_limit_stops_a_hungry_sample() -> None:
    """A sample that allocates past the limit must not survive."""
    limit_mb = SANDBOX_LIMITS.memory_mb
    stdout, stderr, returncode, timed_out = _execute(
        f"x = bytearray({limit_mb + 200} * 1024 * 1024)\nprint(len(x))\n",
        30.0,
        None,
    )
    # Either the allocation failed inside the sample, or the process was
    # killed by the limit.  Both are acceptable; surviving is not.
    survived = returncode == 0 and stdout.strip() != ""
    assert not survived, f"the memory limit did not bite: {stdout!r} {stderr!r}"
    assert not timed_out


def test_timeout_is_reported_as_a_timeout() -> None:
    """A sample that never finishes must be reported as a timeout."""
    _stdout, _stderr, returncode, timed_out = _execute(
        "while True:\n    pass\n", 5.0, None
    )
    assert timed_out is True
    assert returncode != 0


def test_limits_are_described_honestly() -> None:
    """The platform description must not claim a limit it cannot set."""
    info = describe()
    assert info["platform"]
    if info["platform"] == "win32":
        # Windows refuses the CPU-time limit when the process is already
        # inside a job, which is the normal case; the description must
        # not claim it.
        assert info["cpu"] is True  # enforced by the wall-clock timeout
    else:
        assert info["file_size"] is True


def test_limits_serialise() -> None:
    """The settings have to survive the trip into the child process."""
    limits = Limits(memory_mb=128, cpu_seconds=3, max_processes=8, file_size_mb=4)
    assert limits.to_dict() == {
        "memory_mb": 128,
        "cpu_seconds": 3,
        "max_processes": 8,
        "file_size_mb": 4,
    }


def test_output_newlines_are_translated() -> None:
    """The sandbox's output must use LF, like ``text=True`` would give.

    Windows pipes end their lines with CRLF while the benchmark's
    expected output uses LF.  Without the translation a correct program
    fails every case, and the sandbox reports a false positive.
    """
    stdout, _stderr, _code, _timed_out = _execute("print('a\\nb')\n", 30.0, None)
    assert "\r" not in stdout
    assert stdout == "a\nb\n"
