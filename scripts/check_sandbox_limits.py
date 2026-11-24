"""Check that the sandbox's resource limits actually bite.

A limit that is written but not enforced is worse than no limit at all,
because the paper then claims a safety property the code does not have.
This script checks each limit by running a sample that violates it.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.sandbox import _execute  # noqa: E402
from src.sandbox_limits import Limits, describe  # noqa: E402


def run(code: str, timeout_s: float = 30.0) -> tuple[str, str, int | None, bool]:
    return _execute(code, timeout_s, None)


def check_normal_code_still_works() -> None:
    """An ordinary sample must be unaffected by the limits."""
    stdout, stderr, returncode, timed_out = run("print(sum(range(1000)))\n")
    ok = stdout.strip() == "499500"
    print(
        f"  normal:  exit={returncode} stdout={stdout.strip()[:40]!r} "
        f"-> {'OK' if ok else 'BROKEN'}"
    )


def check_memory() -> None:
    """A sample that allocates without bound must die.

    The allocation has to exceed the configured limit, so it is derived
    from the limit rather than hard-coded.
    """
    from src.sandbox import SANDBOX_LIMITS

    target_mb = SANDBOX_LIMITS.memory_mb + 200
    code = f"x = bytearray({target_mb} * 1024 * 1024)\nprint(len(x))\n"
    started = time.perf_counter()
    stdout, stderr, returncode, timed_out = run(code)
    elapsed = time.perf_counter() - started
    died = returncode not in (0, None) or timed_out
    print(
        f"  memory:  limit={SANDBOX_LIMITS.memory_mb}MB asked={target_mb}MB "
        f"exit={returncode} timed_out={timed_out} elapsed={elapsed:.1f}s "
        f"-> {'DIED (limit bit)' if died else 'SURVIVED (limit did not bite)'}"
    )
    if died:
        print(f"    stderr: {stderr.strip()[:150]!r}")


def check_cpu() -> None:
    """A sample that spins must die on the CPU limit, before the timeout."""
    code = "while True:\n    pass\n"
    started = time.perf_counter()
    stdout, stderr, returncode, timed_out = run(code, timeout_s=30.0)
    elapsed = time.perf_counter() - started
    died_early = elapsed < 25.0
    print(
        f"  cpu:     exit={returncode} timed_out={timed_out} elapsed={elapsed:.1f}s "
        f"-> {'DIED EARLY (limit bit)' if died_early else 'wall-clock timeout fired'}"
    )


def main() -> None:
    print(f"platform capabilities: {describe()}\n")
    print("checks:")
    check_normal_code_still_works()
    check_memory()
    check_cpu()


if __name__ == "__main__":
    main()
