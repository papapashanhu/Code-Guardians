"""Print the rule-subset sweep, best first."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    payload = json.loads(
        (ROOT / "results" / "rule_subset_sweep.json").read_text(encoding="utf-8")
    )
    rows = sorted(payload["sweep"], key=lambda r: (-r["f1"], r["sandbox_rate"]))
    baseline = payload["baseline"]

    header = (
        f"{'rules':50s} {'sandbox':>8} {'prec':>7} {'recall':>7} {'f1':>7} {'fp':>4}"
    )
    print(header)
    print("-" * len(header))
    for row in rows:
        label = ",".join(row["rules"]) or "(none)"
        print(
            f"{label:50s} {row['sandbox_rate']:>8.4f} {row['precision']:>7.4f} "
            f"{row['recall']:>7.4f} {row['f1']:>7.4f} {row['fp']:>4}"
        )

    print("\n--- pure-dynamic baseline ---")
    print(
        f"{'<all sandbox>':50s} {baseline['sandbox_rate']:>8.4f} "
        f"{baseline['precision']:>7.4f} {baseline['recall']:>7.4f} "
        f"{baseline['f1']:>7.4f} {baseline['fp']:>4}"
    )


if __name__ == "__main__":
    main()
