"""Draw both sandbox budget frontiers, one per dataset.

The two figures tell different stories, which is why they belong side
by side:

* on the injected set the cascade reaches the pure-dynamic baseline's
  F1 while executing only ~75% of the samples -- the static stage
  convicts a quarter of the dataset for free;
* on real model output the frontier only meets the baseline at ~99%,
  because the errors that matter are the ones the static stage cannot
  rank.

Both are written as plain SVG, because the project has no plotting
dependency and a chart that renders the same on someone else's machine
is the better artefact anyway.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

FIGURES = [
    {
        "tag": "realllm",
        "title": "Sandbox budget frontier on real LLM output",
        "subtitle": "CodeHalu benchmark, LLM-generated candidates labelled by execution",
    },
    {
        "tag": "injected",
        "title": "Sandbox budget frontier on injected defects",
        "subtitle": "CodeHalu benchmark, defects injected into reference solutions",
    },
]


def main() -> None:
    for figure in FIGURES:
        source = ROOT / "results" / f"budget_frontier_{figure['tag']}.json"
        if not source.exists():
            print(f"skipping {figure['tag']}: {source.name} does not exist")
            continue

        subprocess.run(
            [
                sys.executable,
                str(ROOT / "experiments" / "plot_budget_frontier.py"),
                "--input",
                str(source),
                "--output",
                str(ROOT / "results" / f"budget_frontier_{figure['tag']}.svg"),
                "--title",
                figure["title"],
                "--subtitle",
                figure["subtitle"],
            ],
            check=True,
        )

        payload = json.loads(source.read_text(encoding="utf-8"))
        baseline = payload["baseline"]
        match = baseline.get("min_budget_to_match")
        if match is None:
            reach = "no budget reaches the baseline"
        else:
            reach = (
                f"{match['sandbox_rate']:.4f} executed reaches the baseline "
                f"(F1={match['f1']:.4f})"
            )
        print(f"  {figure['tag']:9s} {reach}  |  dynamic: F1={baseline['f1']:.4f}")


if __name__ == "__main__":
    main()
