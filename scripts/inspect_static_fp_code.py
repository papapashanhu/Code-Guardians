"""Show the code behind the static stage's remaining false positives.

After the three fixes in section 5.10 the static stage still convicts a
handful of correct samples.  Every one of them is a different shape, so
the code has to be looked at: this script prints the decisive rule and
the offending lines for each one.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.cascade import run_static  # noqa: E402
from src.data_utils import load_jsonl  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dataset",
        type=str,
        default=str(ROOT / "data" / "processed" / "realllm_labeled.jsonl"),
    )
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--context", type=int, default=2)
    args = parser.parse_args()

    samples = load_jsonl(Path(args.dataset))
    if args.limit:
        samples = samples[: args.limit]

    false_positives = []
    for sample in samples:
        if sample.is_hallucination:
            continue
        static = run_static(sample)
        if static.decisive_score >= 0.8:
            false_positives.append((sample, static))

    print(f"{len(false_positives)} false positives from the static stage\n")

    for sample, static in false_positives:
        decisive = [f for f in static.findings if f.severity == "decisive"]
        rules = ", ".join(f.rule for f in decisive)
        print("=" * 70)
        print(f"{sample.id}   rules: {rules}")
        for finding in decisive:
            print(f"  -> {finding.rule}: {finding.message} (line {finding.line})")
            lines = sample.code.split("\n")
            start = max(0, finding.line - 1 - args.context)
            end = min(len(lines), finding.line + args.context)
            for index in range(start, end):
                marker = ">>" if index == finding.line - 1 else "  "
                print(f"    {marker} {index + 1:4d}| {lines[index]}")
        print()


if __name__ == "__main__":
    main()
