"""Draw both Pareto frontiers, one per dataset.

The two figures tell opposite stories, which is the point of showing
them together:

* on the injected set the cascade beats the pure-dynamic baseline,
  because the static stage convicts a sample the sandbox lets through;
* on real model output the two are level, and the cascade gets there
  with fewer sandbox runs.

Both are written as plain SVG, because the project has no plotting
dependency and matplotlib cannot be installed here -- and a chart that
renders the same on someone else's machine is the better artefact
anyway.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

FIGSURES = [
    {
        "tag": "realllm",
        "title": "Cascade trade-off on real LLM output",
        "subtitle": "CodeHalu benchmark, LLM-generated candidates labelled by execution",
    },
    {
        "tag": "injected",
        "title": "Cascade trade-off on injected defects",
        "subtitle": "CodeHalu benchmark, defects injected into reference solutions",
    },
]


def main() -> None:
    for figure in FIGSURES:
        source = ROOT / "results" / f"pareto_frontier_{figure['tag']}.json"
        if not source.exists():
            print(f"skipping {figure['tag']}: {source.name} does not exist")
            continue
        payload = json.loads(source.read_text(encoding="utf-8"))

        subprocess.run(
            [
                sys.executable,
                str(ROOT / "experiments" / "plot_pareto.py"),
                "--input",
                str(source),
                "--output",
                str(ROOT / "results" / f"pareto_frontier_{figure['tag']}.svg"),
                "--title",
                figure["title"],
                "--subtitle",
                figure["subtitle"],
            ],
            check=True,
        )

        baseline = payload["baseline"]
        best = min(
            payload["sweep"],
            key=lambda row: (row["sandbox_rate"], -row["f1"]),
        )
        print(
            f"  {figure['tag']:9s} cascade best: f1={best['f1']:.4f} "
            f"sandbox_rate={best['sandbox_rate']:.4f}  |  "
            f"dynamic: f1={baseline['f1']:.4f} sandbox_rate=1.0000"
        )


if __name__ == "__main__":
    main()
