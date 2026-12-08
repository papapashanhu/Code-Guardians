"""Which samples does the reworked cascade judge differently from the label?

The evaluation shows one false positive: a sample the label calls
correct that the cascade convicts.  A false positive of that kind is
the most damaging kind of error for this system -- it accuses a
correct candidate -- so it is worth knowing exactly which sample it is
and why.
"""

from __future__ import annotations

import argparse
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.cascade_v2 import run_reworked_cascade  # noqa: E402
from src.data_utils import load_jsonl  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dataset",
        type=Path,
        default=ROOT / "data" / "processed" / "realllm_subset.jsonl",
    )
    parser.add_argument("--timeout", type=float, default=3.0)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument(
        "--report", type=Path, default=ROOT / "results" / "cascade_v2_disagreements.txt"
    )
    args = parser.parse_args()

    samples = load_jsonl(args.dataset)
    if args.limit:
        samples = samples[: args.limit]
    print(f"samples: {len(samples)}", flush=True)

    def work(sample):
        result = run_reworked_cascade(sample, timeout_s=args.timeout)
        return sample, result

    lines: list[str] = []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for index, (sample, result) in enumerate(pool.map(work, samples)):
            if result.predicted == sample.is_hallucination:
                continue
            kind = "FALSE POSITIVE" if result.predicted else "FALSE NEGATIVE"
            lines.append(
                f"{kind} {sample.id} label={sample.is_hallucination} "
                f"predicted={result.predicted} decision={result.decision} "
                f"cases={result.cases_run} rate={result.error_rate:.2f} "
                f"category={result.category} detail={result.detail[:200]}"
            )
            print(lines[-1], flush=True)
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_text("\n".join(lines), encoding="utf-8")
            if index % 50 == 0:
                print(f"  {index}/{len(samples)}", flush=True)

    print(f"\ndisagreements: {len(lines)}")
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text("\n".join(lines), encoding="utf-8")
    print(f"report written to {args.report}")


if __name__ == "__main__":
    main()
