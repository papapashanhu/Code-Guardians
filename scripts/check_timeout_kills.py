"""Does the sandbox timeout actually kill a runaway child?

The batched runner runs several cases in one process, so a candidate
that never terminates would take the whole batch with it.  The batch is
given a budget proportional to its case count and the missing cases are
re-run individually -- but that only helps if the timeout really kills
the child.

This script starts a child that spins forever, under a short budget,
and reports whether the child was actually gone afterwards.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.sandbox import _execute  # noqa: E402

SPINNER = """
import sys
x = 0
while True:
    x += 1
"""


def main() -> None:
    print("platform:", sys.platform)

    started = time.perf_counter()
    stdout, stderr, returncode, timed_out = _execute(SPINNER, 2.0, None)
    elapsed = (time.perf_counter() - started) * 1000
    print(f"_execute on a spinner: {elapsed:.0f} ms, timed_out={timed_out}, rc={returncode}")

    # Is anything left over?
    leftovers = subprocess.run(
        ["wmic", "process", "where", "name='python.exe'", "get", "ProcessId"],
        capture_output=True,
        text=True,
    )
    ids = [
        line.strip()
        for line in leftovers.stdout.splitlines()
        if line.strip().isdigit()
    ]
    print(f"python processes visible now: {len(ids)}")
    for pid in ids:
        print("  pid", pid)


if __name__ == "__main__":
    main()
