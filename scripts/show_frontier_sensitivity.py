"""Show what the sensitivity sweep found.

The risk score mixes a decisive score with a routing score, scaling
the routing part down by a factor that was picked to look reasonable.
This prints the sweep so the movement -- or the absence of it -- can be
seen rather than asserted.
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SWEEP_FILES = [
    "frontier_sensitivity_injected.json",
    "frontier_sensitivity.json",
]


def main() -> None:
    for name in SWEEP_FILES:
        path = ROOT / "results" / name
        if not path.exists():
            print(f"{name}: does not exist")
            continue
        payload = json.loads(path.read_text(encoding="utf-8"))
        print("=" * 74)
        print(name)
        for row in payload["sweep"]:
            weight = row["uncertain_weight"]
            frontier = row["frontier"]
            rates = [point["sandbox_rate"] for point in frontier]
            f1s = [point["f1"] for point in frontier]
            print(f"  weight={weight:<6} budget_to_match={row['budget_to_match']}")
            print(f"      sandbox_rate: {min(rates):.4f} .. {max(rates):.4f}")
            print(f"      f1:           {min(f1s):.4f} .. {max(f1s):.4f}")
        print()

    # Which points actually differ across the sweep?
    for name in SWEEP_FILES:
        path = ROOT / "results" / name
        if not path.exists():
            continue
        payload = json.loads(path.read_text(encoding="utf-8"))
        rows = payload["sweep"]
        signature = lambda row: tuple(
            (point["budget"], point["sandbox_rate"], point["f1"])
            for point in row["frontier"]
        )

        print(f"--- {name}: which weights give the same frontier ---")
        groups: dict[tuple, list[float]] = {}
        for row in rows:
            groups.setdefault(signature(row), []).append(row["uncertain_weight"])
        for key, weights in groups.items():
            label = ", ".join(f"{w:g}" for w in weights)
            print(f"  weights [{label}]")
            print(
                f"      budget_to_match="
                f"{next(r['budget_to_match'] for r in rows if r['uncertain_weight'] in weights):g}"
            )
            print(f"      f1 at the first budget: {key[0][2]:.4f}")
        print()


if __name__ == "__main__":
    main()
