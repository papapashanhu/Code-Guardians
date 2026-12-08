"""Dump the batch child's script and run it directly.

The batched runner never finishes, so every case falls back to the
per-process path -- which is where the time goes.  Rather than guess
why, this writes the child's script to a file, runs it directly, and
shows what it printed and what it wrote.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.batch_runner import _build_child_script, _needs_rewrite  # noqa: E402
from src.data_utils import load_jsonl  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dataset",
        type=Path,
        default=ROOT / "data" / "processed" / "realllm_subset.jsonl",
    )
    parser.add_argument("--out", type=Path, default=ROOT / "results" / "child_sample.py")
    parser.add_argument("--index", type=int, default=0)
    args = parser.parse_args()

    samples = load_jsonl(args.dataset)
    usable = [s for s in samples if (s.meta or {}).get("all_cases")]
    sample = usable[args.index]
    cases = list(sample.meta["all_cases"])

    out = args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    result_path = str(out.with_name("child_result.jsonl"))
    if out.with_name("child_result.jsonl").exists():
        out.with_name("child_result.jsonl").unlink()

    script = _build_child_script(sample, cases, result_path, _needs_rewrite(sample.code))
    out.write_text(script, encoding="utf-8")

    print(f"sample: {sample.id}, {len(cases)} cases")
    print(f"script written to {out} ({len(script)} chars)")

    print("\n--- script head ---")
    print(script[:1200])
    print("--- script tail ---")
    print(script[-800:])

    print("\n--- running it directly ---")
    completed = subprocess.run(
        [sys.executable, str(out)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    print(f"returncode: {completed.returncode}")
    print(f"stdout: {completed.stdout[-1500:]}")
    print(f"stderr: {completed.stderr[-3000:]}")

    result_file = out.with_name("child_result.jsonl")
    if result_file.exists():
        text = result_file.read_text(encoding="utf-8")
        print(f"\n--- result file ({len(text)} chars) ---")
        print(text[:3000])
    else:
        print("\nresult file was NOT created")


if __name__ == "__main__":
    main()
