"""Check that judging samples in parallel gives the same numbers as judging
them one at a time.

The runner can overlap the samples because each one runs in its own
subprocess.  This script makes sure the overlap does not change any
verdict -- if it did, the experiment numbers would depend on how many
workers happened to be available.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.runner import evaluate, load_samples  # noqa: E402


def main() -> None:
    dataset = sys.argv[1] if len(sys.argv) > 1 else "data/processed/realllm_labeled.jsonl"
    limit = int(sys.argv[2]) if len(sys.argv) > 2 else 60

    samples = load_samples(False, dataset)[:limit]
    print(f"{len(samples)} samples from {dataset}")

    ok = True
    for strategy in ("static", "dynamic", "cascade"):
        results = []
        for workers in (1, 8):
            summary = evaluate(
                strategy, samples, timeout_s=5.0, workers=workers
            )["summary"]
            results.append(summary)

        first, second = results
        same = (
            first["precision"] == second["precision"]
            and first["recall"] == second["recall"]
            and first["f1"] == second["f1"]
            and first["sandbox_rate"] == second["sandbox_rate"]
            and first["inconclusive"] == second["inconclusive"]
        )
        ok = ok and same
        print(
            f"{strategy:8s} sequential P={first['precision']:.4f} R={first['recall']:.4f} "
            f"F1={first['f1']:.4f} | parallel P={second['precision']:.4f} "
            f"R={second['recall']:.4f} F1={second['f1']:.4f} | match={same}"
        )

    print("\nall strategies agree:", ok)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
