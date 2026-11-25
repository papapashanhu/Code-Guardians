"""Look at the samples the static stage convicts, by rule.

The static stage reaches a recall of 0.094 on real model output, and
almost half of what it catches is a syntax error.  This shows the
samples themselves, so the number can be checked rather than trusted.
"""
from __future__ import annotations

import argparse
import sys
from collections import defaultdict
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
    parser.add_argument("--rule", type=str, default="syntax_error")
    parser.add_argument("--limit", type=int, default=6)
    parser.add_argument("--lines", type=int, default=25)
    args = parser.parse_args()

    samples = load_jsonl(Path(args.dataset))

    grouped = defaultdict(list)
    for sample in samples:
        static = run_static(sample)
        decisive = [f.rule for f in static.findings if f.severity == "decisive"]
        if decisive:
            grouped[decisive[0]].append((sample, static))

    print("samples per rule:")
    for rule, entries in sorted(grouped.items(), key=lambda kv: -len(kv[1])):
        bad = sum(1 for s, _ in entries if s.is_hallucination)
        print(f"  {rule:28s} {len(entries):4d} ({bad} hallucinations)")

    entries = grouped.get(args.rule, [])
    print(f"\n=== {args.rule}: {len(entries)} samples ===\n")

    for sample, static in entries[: args.limit]:
        findings = [f for f in static.findings if f.rule == args.rule]
        print(f"--- {sample.id} (hallucination={sample.is_hallucination}) ---")
        for finding in findings[:2]:
            print(f"    {finding.rule} (line {finding.line}): {finding.message[:150]}")
        print(f"    code:")
        for line in sample.code.splitlines()[: args.lines]:
            print(f"      {line}")
        print()


if __name__ == "__main__":
    main()
