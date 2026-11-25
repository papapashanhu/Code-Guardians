"""Print the Pareto frontier of both datasets.

The sweep asks a practical question: how low can the threshold go --
that is, how few sandbox runs can the cascade afford -- while still
matching the pure-dynamic baseline's F1?
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    for tag in ("realllm", "injected"):
        path = ROOT / "results" / f"pareto_frontier_{tag}.json"
        if not path.exists():
            print(f"{tag}: no frontier file")
            continue
        payload = json.loads(path.read_text(encoding="utf-8"))
        baseline = payload["baseline"]
        sweep = payload["sweep"]

        print("=" * 74)
        print(f"{tag}")
        print(
            f"  baseline (pure dynamic): P={baseline['precision']:.4f} "
            f"R={baseline['recall']:.4f} F1={baseline['f1']:.4f} "
            f"sandbox={baseline['sandbox_rate']:.4f}"
        )
        print()
        header = f"  {'thr':>6s} {'sandbox':>8s} {'P':>7s} {'R':>7s} {'F1':>7s}"
        print(header)
        print("  " + "-" * (len(header) - 2))
        for row in sweep:
            mark = ""
            if row["f1"] >= baseline["f1"] - 1e-9:
                mark = "  <- matches the baseline"
            print(
                f"  {row['threshold']:6.2f} {row['sandbox_rate']:8.4f} "
                f"{row['precision']:7.4f} {row['recall']:7.4f} "
                f"{row['f1']:7.4f}{mark}"
            )
        print()


if __name__ == "__main__":
    main()
