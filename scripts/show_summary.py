"""Print the experiment summary in a readable table."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "results" / "preexp_summary.json"
    summaries = json.loads(path.read_text(encoding="utf-8"))

    print(
        f"{'strategy':10s} {'n':>6s} {'prec':>7s} {'recall':>7s} {'f1':>7s} "
        f"{'p50_ms':>9s} {'p95_ms':>10s} {'sandbox':>8s} {'incon':>6s}"
    )
    print("-" * 78)
    for s in summaries:
        print(
            f"{s['strategy']:10s} {s['n']:6d} {s['precision']:7.4f} {s['recall']:7.4f} "
            f"{s['f1']:7.4f} {s['p50_ms']:9.1f} {s['p95_ms']:10.1f} "
            f"{s['sandbox_rate']:8.4f} {s['inconclusive']:6d}"
        )


if __name__ == "__main__":
    main()
