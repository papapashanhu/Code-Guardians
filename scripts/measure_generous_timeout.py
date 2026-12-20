"""Is the generous per-case timeout in the batch actually needed?

The batch child gives every case ``generous_factor`` times the nominal
timeout (4x by default), because a candidate that is merely slow is not
a defect and the batch has no second chance to decide that.  The cost
of the generosity is paid by the samples that *hang*: the watchdog only
fires after the generous limit, so a hanging case holds the child for
``4 * timeout`` seconds before the parent re-runs it.

This measures both sides on the same samples:

* how many records differ between the default factor and 1x -- a
  difference means the generous limit changed a verdict;
* how much wall clock each factor costs.

A factor is only worth keeping if it changes verdicts.  If 1x produces
the same records, the extra wait is pure cost.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.batch_runner import run_cases_batched  # noqa: E402
from src.data_utils import load_jsonl  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dataset",
        type=Path,
        default=ROOT / "data" / "processed" / "realllm_subset.jsonl",
    )
    parser.add_argument("--limit", type=int, default=200)
    parser.add_argument("--timeout", type=float, default=6.0)
    parser.add_argument("--factors", default="4,1")
    args = parser.parse_args()

    samples = [s for s in load_jsonl(args.dataset) if (s.meta or {}).get("all_cases")]
    samples = samples[: args.limit]
    factors = [float(f) for f in args.factors.split(",")]

    outcomes: dict[float, list] = {}
    timings: dict[float, float] = {}
    for factor in factors:
        started = time.perf_counter()
        rows = []
        for sample in samples:
            cases = sample.meta["all_cases"][:3]
            records = run_cases_batched(
                sample, cases, timeout_s=args.timeout, generous_factor=factor
            )
            rows.append([(r.get("status"), r.get("exception_name")) for r in records])
        timings[factor] = time.perf_counter() - started
        outcomes[factor] = rows
        print(f"factor {factor}: {timings[factor]:.1f}s")

    reference = factors[0]
    for factor in factors[1:]:
        differing = [
            samples[i].id
            for i in range(len(samples))
            if outcomes[factor][i] != outcomes[reference][i]
        ]
        print(
            f"\nfactor {factor} vs {reference}: {len(differing)} differing samples"
            f"  ({timings[factor]:.1f}s vs {timings[reference]:.1f}s)"
        )
        for sample_id in differing[:20]:
            print("  ", sample_id)


if __name__ == "__main__":
    main()
