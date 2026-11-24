"""Print the injected-vs-real comparison in a compact table."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    payload = json.loads(
        (ROOT / "results" / "dataset_comparison.json").read_text(encoding="utf-8")
    )

    for name, info in payload.items():
        balance = info["balance"]
        print(
            f"=== {name} ===  n={balance['n']}  "
            f"hallucinations={balance['hallucinations']} "
            f"({100 * balance['rate']:.1f}%)  "
            f"with multi-case={balance['with_cases']}"
        )
        for row in info["summaries"]:
            print(
                f"  {row['strategy']:8s} P={row['precision']:.4f} "
                f"R={row['recall']:.4f} F1={row['f1']:.4f} "
                f"sandbox={row['sandbox_rate']:.4f} p50={row['p50_ms']:.1f}ms"
            )
        print()

    if "injected" in payload and "realllm" in payload:
        header = (
            f"{'strategy':10s} {'R(inj)':>8s} {'R(real)':>9s} {'P(inj)':>8s} "
            f"{'P(real)':>9s} {'F1(inj)':>9s} {'F1(real)':>9s}"
        )
        print("=== the comparison ===")
        print(header)
        print("-" * len(header))
        inj = payload["injected"]["summaries"]
        real = payload["realllm"]["summaries"]
        for index, strategy in enumerate(("static", "dynamic", "cascade")):
            print(
                f"{strategy:10s} {inj[index]['recall']:>8.4f} {real[index]['recall']:>9.4f} "
                f"{inj[index]['precision']:>8.4f} {real[index]['precision']:>9.4f} "
                f"{inj[index]['f1']:>9.4f} {real[index]['f1']:>9.4f}"
            )
        drop = inj[0]["recall"] - real[0]["recall"]
        print()
        print(
            f"static recall drops by {drop:.3f} on real model output "
            f"({inj[0]['recall']:.3f} -> {real[0]['recall']:.3f})"
        )


if __name__ == "__main__":
    main()
