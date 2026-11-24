"""Sweep the cascade's decisive threshold and draw the Pareto frontier.

What this measures
-------------------
The cascade has one knob that decides whether a sample is worth a
sandbox run: the *decisive threshold*.  A sample whose static decisive
score reaches the threshold is convicted without running it; everything
else goes to the sandbox.

Sweeping that threshold gives a trade-off curve:

* a **low** threshold convicts more samples for free, but also convicts
  more correct ones;
* a **high** threshold sends more samples to the sandbox, which is
  slower but harder to fool.

The script records, for every sample, the two things a cascade run
depends on -- the static decisive score and the sandbox's verdict -- and
then replays the whole sweep offline.  That way the cost is one sandbox
pass, not one per threshold.

The pure-dynamic baseline is included as a reference line.  It is the
honest comparison: the static stage is only worth its place if it buys
something over running the sandbox on everything.

Output
------
``results/pareto_frontier.json``   the full sweep
``results/pareto_frontier.csv``    the same, one row per threshold
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.cascade import has_oracle, run_static  # noqa: E402
from src.data_utils import PROCESSED_DIR, load_jsonl  # noqa: E402
from src.sandbox import run_sandbox  # noqa: E402
from src.schema import Sample  # noqa: E402

DEFAULT_THRESHOLDS = [0.0, 0.3, 0.5, 0.7, 0.8, 0.85, 0.9, 0.92, 0.95, 1.01]


def parse_floats(text: str) -> list[float]:
    return [float(part.strip()) for part in text.split(",") if part.strip()]


def collect(samples: list[Sample], timeout_s: float, workers: int) -> list[dict]:
    """Record the static score and the sandbox verdict for every sample.

    The sandbox runs on every sample, even the ones the static stage
    would convict, because the sweep needs to know what the sandbox
    *would* have said in order to evaluate a higher threshold.
    """

    def work(sample: Sample) -> dict:
        static = run_static(sample)
        dynamic = run_sandbox(sample, timeout_s=timeout_s)
        return {
            "id": sample.id,
            "y_true": sample.is_hallucination,
            "halu_type": sample.halu_type or "correct",
            "decisive_score": static.decisive_score,
            "routing_score": static.routing_score,
            "static_ms": static.elapsed_ms,
            "sandbox_predicted": dynamic.predicted,
            "sandbox_inconclusive": dynamic.inconclusive,
            "sandbox_ms": dynamic.elapsed_ms,
            "has_oracle": has_oracle(sample),
        }

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        return list(pool.map(work, samples))


def replay(records: list[dict], threshold: float) -> dict:
    """Replay the cascade at one decisive threshold.

    A sample is convicted without a sandbox when its decisive score
    reaches the threshold.  Otherwise the sandbox decides -- unless the
    sample carries no oracle and nothing about it is suspicious, in which
    case the cascade lets it pass without running it.
    """
    tp = fp = fn = tn = 0
    sandbox_used = 0
    total_ms = 0.0

    for record in records:
        truth = record["y_true"]
        decisive = record["decisive_score"] >= threshold
        routing = record["routing_score"]

        if decisive:
            convicted = True
            cost = record["static_ms"]
        elif not record["has_oracle"] and routing < 0.20:
            # Nothing to check and nothing suspicious: let it pass.
            convicted = False
            cost = record["static_ms"]
        else:
            convicted = record["sandbox_predicted"]
            sandbox_used += 1
            cost = record["static_ms"] + record["sandbox_ms"]

        total_ms += cost

        if truth:
            if convicted:
                tp += 1
            else:
                fn += 1
        else:
            if convicted:
                fp += 1
            else:
                tn += 1

    n = len(records)
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0

    return {
        "threshold": threshold,
        "n": n,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "accuracy": round((tp + tn) / n, 4) if n else 0.0,
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "sandbox_rate": round(sandbox_used / n, 4) if n else 0.0,
        "mean_ms": round(total_ms / n, 3) if n else 0.0,
    }


def dynamic_baseline(records: list[dict]) -> dict:
    """The pure-dynamic reference point: run the sandbox on everything."""
    tp = fp = fn = tn = 0
    total_ms = 0.0
    for record in records:
        convicted = record["sandbox_predicted"]
        total_ms += record["static_ms"] + record["sandbox_ms"]
        if record["y_true"]:
            if convicted:
                tp += 1
            else:
                fn += 1
        else:
            if convicted:
                fp += 1
            else:
                tn += 1
    n = len(records)
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "strategy": "dynamic",
        "threshold": None,
        "n": n,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "accuracy": round((tp + tn) / n, 4) if n else 0.0,
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "sandbox_rate": 1.0,
        "mean_ms": round(total_ms / n, 3) if n else 0.0,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dataset",
        type=str,
        default=str(PROCESSED_DIR / "realllm_labeled.jsonl"),
        help="数据集路径",
    )
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument("--workers", type=int, default=12)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument(
        "--tag",
        type=str,
        default="",
        help="输出文件的后缀；默认由数据集文件名推导",
    )
    parser.add_argument(
        "--thresholds",
        type=str,
        default=",".join(str(t) for t in DEFAULT_THRESHOLDS),
        help="要扫的 decisive 阈值",
    )
    args = parser.parse_args()

    samples = load_jsonl(Path(args.dataset))
    if args.limit:
        samples = samples[: args.limit]
    print(f"{len(samples)} samples from {args.dataset}")

    thresholds = parse_floats(args.thresholds)
    print(f"collecting static scores and sandbox verdicts ...")
    records = collect(samples, timeout_s=args.timeout, workers=args.workers)

    sweep = [replay(records, threshold) for threshold in thresholds]
    baseline = dynamic_baseline(records)

    print("\n=== cascade threshold sweep ===")
    header = (
        f"{'thr':>6} {'sandbox':>8} {'prec':>7} {'recall':>7} {'f1':>7} "
        f"{'tp':>5} {'fp':>5} {'fn':>5} {'mean_ms':>9}"
    )
    print(header)
    print("-" * len(header))
    for row in sweep:
        print(
            f"{row['threshold']:>6} {row['sandbox_rate']:>8.4f} "
            f"{row['precision']:>7.4f} {row['recall']:>7.4f} {row['f1']:>7.4f} "
            f"{row['tp']:>5} {row['fp']:>5} {row['fn']:>5} {row['mean_ms']:>9.1f}"
        )

    print("\n=== pure-dynamic baseline ===")
    print(
        f"{'---':>6} {baseline['sandbox_rate']:>8.4f} "
        f"{baseline['precision']:>7.4f} {baseline['recall']:>7.4f} "
        f"{baseline['f1']:>7.4f} {baseline['tp']:>5} {baseline['fp']:>5} "
        f"{baseline['fn']:>5} {baseline['mean_ms']:>9.1f}"
    )

    # Which thresholds beat the baseline on f1 while running fewer
    # sandbox executions?
    better = [
        row
        for row in sweep
        if row["f1"] >= baseline["f1"] and row["sandbox_rate"] < baseline["sandbox_rate"]
    ]
    print("\n=== thresholds that match the baseline's f1 with fewer sandbox runs ===")
    if better:
        for row in better:
            print(
                f"  thr={row['threshold']}: f1={row['f1']} "
                f"precision={row['precision']} recall={row['recall']} "
                f"sandbox_rate={row['sandbox_rate']}"
            )
    else:
        print("  none -- no threshold matches the baseline's f1 while saving sandbox runs")

    out_dir = ROOT / "results"
    out_dir.mkdir(exist_ok=True)

    # The two datasets get their own files, so both frontiers can be
    # kept and plotted side by side.
    tag = args.tag or Path(args.dataset).stem.replace("_labeled", "")

    payload = {"baseline": baseline, "sweep": sweep}
    json_path = out_dir / f"pareto_frontier_{tag}.json"
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    csv_path = out_dir / f"pareto_frontier_{tag}.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        fieldnames = list(sweep[0].keys())
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(sweep)
        # The baseline row carries one extra key, which the shared
        # fieldnames do not have.
        writer.writerow({key: baseline.get(key) for key in fieldnames})

    print(f"\nwrote {json_path}\n{csv_path}")


if __name__ == "__main__":
    main()
