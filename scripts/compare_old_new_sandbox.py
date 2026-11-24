"""Compare the old and new sandbox execution on one sample.

The new Windows path is not supposed to change any verdict.  This runs
the same sample both ways and reports the difference.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data_utils import load_jsonl  # noqa: E402
from src.sandbox import _build_script  # noqa: E402


def run_old(script: str, timeout_s: float, stdin: str | None):
    """The previous implementation: subprocess.run with a timeout."""
    with tempfile.TemporaryDirectory(prefix="codehalu_") as tmp:
        path = Path(tmp) / "sample.py"
        path.write_text(script, encoding="utf-8")
        started = time.perf_counter()
        try:
            completed = subprocess.run(
                [sys.executable, "-I", str(path)],
                input=stdin,
                capture_output=True,
                text=True,
                timeout=timeout_s,
                cwd=tmp,
                env={"PYTHONIOENCODING": "utf-8", "PATH": ""},
            )
        except subprocess.TimeoutExpired:
            return "", "", None, True, (time.perf_counter() - started) * 1000
        return (
            completed.stdout or "",
            completed.stderr or "",
            completed.returncode,
            False,
            (time.perf_counter() - started) * 1000,
        )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sample", type=str, default="t3783_s1")
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument(
        "--dataset",
        type=str,
        default=str(ROOT / "data" / "processed" / "realllm_labeled.jsonl"),
    )
    args = parser.parse_args()

    samples = {s.id: s for s in load_jsonl(Path(args.dataset))}
    sample = samples[args.sample]

    cases = (sample.meta or {}).get("all_cases") or []
    if not cases:
        cases = [(sample.stdin, sample.expected_stdout)]
    stdin, expected = cases[0]

    script = _build_script(sample)
    print(f"sample={args.sample} mode={sample.mode} halu={sample.is_hallucination}")
    print(f"expected={expected!r}\n")

    print("old (subprocess.run):", flush=True)
    out, err, code, timed_out, ms = run_old(script, args.timeout, stdin)
    print(f"   code={code} timed_out={timed_out} {ms:.0f}ms "
          f"stdout={out[:40]!r} stderr={err[:120]!r}", flush=True)

    print("new (job object):", flush=True)
    from src.sandbox import _execute

    out2, err2, code2, timed_out2 = _execute(script, args.timeout, stdin)
    print(f"   code={code2} timed_out={timed_out2} "
          f"stdout={out2[:40]!r} stderr={err2[:120]!r}", flush=True)


if __name__ == "__main__":
    main()
