"""Where does the batched runner spend its time, sample by sample?

``run_cases_batched`` was measured slower than the per-process path,
even though a child running three cases costs about as much as a child
running one.  The only way both are true is that the batch does not
finish and the missing cases are re-run individually -- which pays the
interpreter start-up again.

This script reports, per sample: how many cases went in, how many
records came back, how many had to be re-run, and how long the whole
thing took.  It writes to a file so the output survives even when the
run is long.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import batch_runner  # noqa: E402
from src.data_utils import load_jsonl  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dataset",
        type=Path,
        default=ROOT / "data" / "processed" / "realllm_subset.jsonl",
    )
    parser.add_argument("--report", type=Path, default=ROOT / "results" / "batch_timing.txt")
    parser.add_argument("--timeout", type=float, default=3.0)
    parser.add_argument("--limit", type=int, default=20)
    args = parser.parse_args()

    samples = load_jsonl(args.dataset)
    usable = [s for s in samples if (s.meta or {}).get("all_cases")][: args.limit]

    lines = [f"samples: {len(usable)}", ""]
    print(f"samples: {len(usable)}", flush=True)

    for sample in usable:
        cases = list(sample.meta["all_cases"])
        before = dict(batch_runner.STATS)
        started = time.perf_counter()
        records = batch_runner.run_cases_batched(sample, cases, timeout_s=args.timeout)
        elapsed = (time.perf_counter() - started) * 1000
        fallbacks = batch_runner.STATS["fallbacks"] - before["fallbacks"]
        statuses = ",".join(str(r.get("status")) for r in records)
        line = (
            f"{sample.id:14s} cases={len(cases)} records={len(records)} "
            f"fallbacks={fallbacks} {elapsed:8.0f} ms  [{statuses}]"
        )
        lines.append(line)
        print(line, flush=True)
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text("\n".join(lines), encoding="utf-8")

    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text("\n".join(lines), encoding="utf-8")
    print(f"\nreport written to {args.report}")


if __name__ == "__main__":
    main()
