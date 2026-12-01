"""Sweep the sandbox budget and draw the frontier against the pure-dynamic baseline.

Why a budget sweep
------------------
The obvious knob -- the cascade's decisive threshold -- turns out to be
degenerate.  The decisive score only ever takes three values (1.00,
0.95, 0.92), so every threshold between them behaves identically and the
"curve" collapses to two points.  A threshold sweep cannot show a
trade-off that the score does not contain.

The budget *can*.  The question a budget-limited detector has to answer is
not "is this sample suspicious" but "given that I can only execute a
fraction of the samples, which ones do I execute?"  That question has a
shape, and the answer is worth measuring.

How the budget is spent
-----------------------
Each sample gets a **risk score** built from the static findings:

* a decisive finding contributes its score (>= 0.90);
* an uncertain finding contributes its score scaled down, because it is
  only a hint that something might be wrong;
* a sample with no finding at all gets 0.

The cascade sorts the samples by risk and executes the top ones, up to
the budget.  Everything else is reported as clean.  If the static stage
could rank the errors, the frontier would climb steeply and a small
budget would already match the baseline.  If it cannot, the frontier
stays flat until the budget is large -- which is the honest result and
the one this study actually found.

The pure-dynamic baseline (run the sandbox on everything) is included
and is drawn as a reference line.

Output
------
``results/budget_frontier_<tag>.json``   the frontier and the baseline
``results/budget_frontier_<tag>.csv``    the same, one row per budget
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
from src.static_analyzer import DECISIVE_FLOOR  # noqa: E402

#: An uncertain finding is only a hint, so it is scaled down before it
#: competes with a decisive finding for a slice of the budget.  The value
#: is arbitrary -- the sensitivity sweep in
#: ``experiments/test_frontier_sensitivity.py`` shows the frontier does
#: not depend on it.
UNCERTAIN_WEIGHT = 0.5

#: Fractions of the dataset the cascade is allowed to execute.
DEFAULT_BUDGETS = [
    0.0, 0.05, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 0.95, 1.0
]


def parse_floats(text: str) -> list[float]:
    return [float(part.strip()) for part in text.split(",") if part.strip()]


def collect(
    samples: list[Sample],
    timeout_s: float,
    workers: int,
    uncertain_weight: float = UNCERTAIN_WEIGHT,
) -> list[dict]:
    """Record the risk score and the sandbox verdict for every sample.

    The sandbox runs on every sample, including the ones a small budget
    would never reach.  The sweep needs to know what the sandbox *would*
    have said in order to evaluate a larger budget, and one pass is
    cheaper than one pass per budget.
    """

    def work(sample: Sample) -> dict:
        static = run_static(sample)
        risk = max(
            static.decisive_score,
            static.routing_score * uncertain_weight,
        )
        dynamic = run_sandbox(sample, timeout_s=timeout_s)
        return {
            "id": sample.id,
            "y_true": sample.is_hallucination,
            "halu_type": sample.halu_type or "correct",
            "risk": risk,
            "rules": [finding.rule for finding in static.findings],
            "decisive_score": static.decisive_score,
            "sandbox_predicted": dynamic.predicted,
            "sandbox_inconclusive": dynamic.inconclusive,
            "sandbox_ms": dynamic.elapsed_ms,
            "has_oracle": has_oracle(sample),
        }

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        return list(pool.map(work, samples))


def _scores(records: list[dict], executed: set[str]) -> dict:
    """Score the cascade at one budget.

    A sample inside the budget is judged by the sandbox.  A sample
    outside it is reported as clean -- the cascade had no budget left to
    look at it, and saying so is more honest than guessing.

    One exception: a sample the static stage *proved* wrong is convicted
    without any budget at all.  That is what the real cascade does, and
    leaving it out would make a zero budget look far worse than the
    cascade actually is.
    """
    tp = fp = fn = tn = 0
    inconclusive = 0
    total_ms = 0.0
    convicted_for_free = 0

    for record in records:
        if record["decisive_score"] >= DECISIVE_FLOOR:
            convicted = True
            convicted_for_free += 1
        elif record["id"] in executed:
            convicted = record["sandbox_predicted"]
            total_ms += record["sandbox_ms"]
            if record["sandbox_inconclusive"]:
                inconclusive += 1
        else:
            convicted = False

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
        "n": n,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "accuracy": round((tp + tn) / n, 4) if n else 0.0,
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "sandbox_rate": round(len(executed) / n, 4) if n else 0.0,
        "mean_ms": round(total_ms / n, 3) if n else 0.0,
        "inconclusive": inconclusive,
        "convicted_for_free": convicted_for_free,
    }


def replay(records: list[dict], budget: float) -> dict:
    """Replay the cascade at one sandbox budget.

    The samples are ranked by risk and the most suspicious ones get the
    budget.  Ties are broken by the id so the result does not depend on
    the order the samples happened to arrive in.
    """
    n = len(records)
    allowance = int(round(budget * n))
    # A sample with no oracle cannot be checked for a *wrong answer* --
    # the sandbox would only notice an exception.  Those samples are
    # worth less than a sample whose answer can actually be compared, so
    # they rank below any oracle-bearing sample with the same risk.
    ranked = sorted(
        records,
        key=lambda record: (
            -record["risk"],
            not record["has_oracle"],
            record["id"],
        ),
    )
    # Samples the static stage already proved wrong do not consume the
    # budget -- they are convicted for free, exactly as the real cascade
    # does.  The budget is spent on the samples that still need looking at.
    needs_sandbox = [
        record
        for record in ranked
        if record["decisive_score"] < DECISIVE_FLOOR
    ]
    executed = {record["id"] for record in needs_sandbox[:allowance]}

    row = _scores(records, executed)
    row["budget"] = round(budget, 4)
    return row


def dynamic_baseline(records: list[dict]) -> dict:
    """The pure-dynamic reference point: run the sandbox on everything."""
    tp = fp = fn = tn = 0
    inconclusive = 0
    total_ms = 0.0
    for record in records:
        convicted = record["sandbox_predicted"]
        total_ms += record["sandbox_ms"]
        if record["sandbox_inconclusive"]:
            inconclusive += 1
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
        "budget": 1.0,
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
        "inconclusive": inconclusive,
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
        "--budgets",
        type=str,
        default=",".join(str(b) for b in DEFAULT_BUDGETS),
        help="要扫的沙箱预算（数据集被执行的比例）",
    )
    args = parser.parse_args()

    samples = load_jsonl(Path(args.dataset))
    if args.limit:
        samples = samples[: args.limit]
    print(f"{len(samples)} samples from {args.dataset}")

    budgets = parse_floats(args.budgets)
    print("collecting risk scores and sandbox verdicts ...")
    records = collect(samples, timeout_s=args.timeout, workers=args.workers)

    frontier = [replay(records, budget) for budget in budgets]
    baseline = dynamic_baseline(records)

    # The cheapest budget that still reaches the baseline's F1.  This is
    # the number the paper quotes: how much of the dataset has to be
    # executed before the static stage stops costing anything.
    matching = [
        row for row in frontier if row["f1"] >= baseline["f1"] - 1e-9
    ]
    min_budget_to_match = min(matching, key=lambda row: row["sandbox_rate"]) if matching else None

    print("\n=== sandbox budget frontier ===")
    header = (
        f"{'budget':>7} {'sandbox':>8} {'prec':>7} {'recall':>7} {'f1':>7} "
        f"{'tp':>5} {'fp':>5} {'fn':>5} {'mean_ms':>9}"
    )
    print(header)
    print("-" * len(header))
    for row in frontier:
        print(
            f"{row['budget']:>7.2f} {row['sandbox_rate']:>8.4f} "
            f"{row['precision']:>7.4f} {row['recall']:>7.4f} {row['f1']:>7.4f} "
            f"{row['tp']:>5} {row['fp']:>5} {row['fn']:>5} {row['mean_ms']:>9.1f}"
        )

    print("\n=== pure-dynamic baseline ===")
    print(
        f"{'---':>7} {baseline['sandbox_rate']:>8.4f} "
        f"{baseline['precision']:>7.4f} {baseline['recall']:>7.4f} "
        f"{baseline['f1']:>7.4f} {baseline['tp']:>5} {baseline['fp']:>5} "
        f"{baseline['fn']:>5} {baseline['mean_ms']:>9.1f}"
    )

    if min_budget_to_match is not None:
        print(
            f"\ncheapest budget reaching the baseline's F1: "
            f"{min_budget_to_match['sandbox_rate']:.4f} of the dataset "
            f"({min_budget_to_match['budget']:.0%} budget)"
        )
    else:
        print("\nno budget reaches the baseline's F1 -- the static stage cannot rank the errors")

    out_dir = ROOT / "results"
    out_dir.mkdir(exist_ok=True)
    tag = args.tag or Path(args.dataset).stem.replace("_labeled", "")

    baseline_payload = dict(baseline)
    baseline_payload["min_budget_to_match"] = min_budget_to_match
    payload = {"baseline": baseline_payload, "frontier": frontier}

    json_path = out_dir / f"budget_frontier_{tag}.json"
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    csv_path = out_dir / f"budget_frontier_{tag}.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        fieldnames = list(frontier[0].keys())
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(frontier)
        writer.writerow({key: baseline.get(key) for key in fieldnames})

    print(f"\nwrote {json_path}\n{csv_path}")


if __name__ == "__main__":
    main()
