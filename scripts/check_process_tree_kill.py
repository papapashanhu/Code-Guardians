"""Check that a timeout kills the whole process tree, not just the child.

A sample that spawns children must not be able to leave them running
after the sandbox gives up on it.  The job object is what makes that
work: closing it kills every process in the tree.
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import windows_job
from src.sandbox_limits import Limits

CHILD_MARKER = "codehalu_grandchild_marker"


def count_marker_processes() -> int:
    """How many processes are running the marker command line."""
    try:
        output = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                f"(Get-CimInstance Win32_Process -Filter "
                f"\"Name='python.exe'\").CommandLine | "
                f"Select-String -SimpleMatch '{CHILD_MARKER}' | "
                "Measure-Object | Select-Object -ExpandProperty Count",
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        return int(output.stdout.strip() or 0)
    except Exception:
        return -1


def main() -> None:
    limits = Limits(memory_mb=512, cpu_seconds=5, max_processes=32)

    with tempfile.TemporaryDirectory() as tmp:
        script = Path(tmp) / "spawner.py"
        # The sample spawns a child that would run for a long time.
        script.write_text(
            "import subprocess, sys\n"
            f"subprocess.Popen([sys.executable, '-c', "
            f"\"import time; time.sleep(600); print('{CHILD_MARKER}')\"], "
            "stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
            "print('spawned')\n"
            "import time\n"
            "time.sleep(600)\n",
            encoding="utf-8",
        )

        before = count_marker_processes()
        print(f"marker processes before: {before}", flush=True)

        started = time.perf_counter()
        out, err, code, timed_out, applied = windows_job.run_with_limits(
            [sys.executable, "-I", str(script)], limits, cwd=tmp, timeout_s=6.0
        )
        elapsed = time.perf_counter() - started
        print(
            f"out={out.strip()[:40]!r} code={code} timed_out={timed_out} "
            f"elapsed={elapsed:.1f}s applied={applied}",
            flush=True,
        )

        time.sleep(2.0)
        after = count_marker_processes()
        print(f"marker processes after: {after}", flush=True)

        if after <= before:
            print("-> the tree was cleaned up", flush=True)
        else:
            print("-> a child SURVIVED the timeout", flush=True)


if __name__ == "__main__":
    main()
