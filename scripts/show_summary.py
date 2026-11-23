"""Print the main experiment summary in a compact table."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    payload = json.loads(
        (ROOT / "results" / "preexp_summary.json").read_text(encoding="utf-8")
    )
    header = (
        f"{'strategy':10s} {'n':>6s} {'prec':>7s} {'recall':>7s} {'f1':>7s} "
        f"{'acc':>7s} {'p50_ms':>9s} {'sandbox':>8s} {'inconc':>7s}"
    )
    print(header)
    print("-" * len(header))
    for row in payload:
        print(
            f"{row['strategy']:10s} {row['n']:>6d} {row['precision']:>7.4f} "
            f"{row['recall']:>7.4f} {row['f1']:>7.4f} {row['accuracy']:>7.4f} "
            f"{row['p50_ms']:>9.1f} {row['sandbox_rate']:>8.4f} "
            f"{row['inconclusive']:>7d}"
        )


if __name__ == "__main__":
    main()
