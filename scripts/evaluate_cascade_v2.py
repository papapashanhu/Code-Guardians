"""Evaluate the reworked cascade against the old one.

Runs three strategies on the same dataset and reports them side by
side, with the sandbox budget as the axis that matters:

* ``static`` -- pure static analysis, no sandbox;
* ``dynamic`` -- pure dynamic execution, the baseline;
* ``cascade`` -- the old two-tier cascade;
* ``cascade_v2`` -- the reworked four-tier cascade.

The reworked cascade is reported with the *number of test cases it
spent* as well as the sandbox rate, because its whole point is to spend
the budget where the evidence says it is needed.
"""

from __future__ import annotations

import argparse
import collections
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.cascade import run_cascade  # noqa: E402
from src.cascade_v2 import run_reworked_cascade  # noqa: E402
from src.data_utils import load_jsonl  # noqa: E402
from src.metrics import binary_scores  # noqa: E402
from src.sandbox import run_sandbox  # noqa: E402
from src.schema import Sample  # noqa: E402
from src.static_analyzer import analyze_code  # noqa: E402


def _judge(strategy: str, sample: Sample, timeout_s: float, suspicious: float):
    """Judge one sample with one strategy."""
    if strategy == "static":
        static = analyze_code(sample.code)
        return {
            "predicted": static.predicts(0.8),
            "used_sandbox": False,
            "cases_run": 0,
            "decision": "static_only",
            "inconclusive": False,
            "category": None,
        }

    if strategy == "dynamic":
        result = run_sandbox(sample, timeout_s=timeout_s)
        return {
            "predicted": result.predicted,
            "used_sandbox": True,
            "cases_run": len((sample.meta or {}).get("all_cases") or []) or 1,
            "decision": result.status,
            "inconclusive": result.inconclusive,
            "category": None,
        }

    if strategy == "cascade":
        result = run_cascade(sample, timeout_s=timeout_s)
        return {
            "predicted": result.predicted,
            "used_sandbox": result.used_sandbox,
            "cases_run": len((sample.meta or {}).get("all_cases") or []) if result.used_sandbox else 0,
            "decision": result.decision,
            "inconclusive": result.inconclusive,
            "category": None,
        }

    if strategy == "cascade_v3":
        from src.cascade_v3 import run_cascade_v3

        result = run_cascade_v3(
            sample, timeout_s=timeout_s, suspicious_threshold=suspicious
        )
        return {
            "predicted": result.predicted,
            "used_sandbox": result.used_sandbox,
            "cases_run": result.cases_run,
            "cases_planned": result.cases_planned,
            "decision": result.decision,
            "inconclusive": result.inconclusive,
            "category": result.category,
        }

    result = run_reworked_cascade(
        sample, timeout_s=timeout_s, suspicious_threshold=suspicious
    )
    return {
        "predicted": result.predicted,
        "used_sandbox": result.used_sandbox,
        "cases_run": result.cases_run,
        "decision": result.decision,
        "inconclusive": result.inconclusive,
        "category": result.category,
    }


def evaluate(
    strategy: str,
    samples: list[Sample],
    timeout_s: float,
    suspicious: float,
    workers: int,
) -> dict:
    """Judge every sample with one strategy and summarise."""

    def work(sample: Sample):
        return sample, _judge(strategy, sample, timeout_s, suspicious)

    if workers > 1 and len(samples) > 1:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            outcomes = list(pool.map(work, samples))
    else:
        outcomes = [work(sample) for sample in samples]

    y_true: list[bool] = []
    y_pred: list[bool] = []
    sandbox_used = 0
    cases_total = 0
    cases_planned_total = 0
    inconclusive = 0
    decisions: collections.Counter = collections.Counter()
    per_type: dict[str, dict[str, int]] = collections.defaultdict(
        lambda: {"tp": 0, "fp": 0, "fn": 0, "tn": 0}
    )

    for sample, out in outcomes:
        y_true.append(sample.is_hallucination)
        y_pred.append(out["predicted"])
        if out["used_sandbox"]:
            sandbox_used += 1
        cases_total += out["cases_run"]
        cases_planned_total += out.get("cases_planned", out["cases_run"])
        if out["inconclusive"]:
            inconclusive += 1
        decisions[out["decision"]] += 1

        category = sample.halu_type or "correct"
        if sample.is_hallucination and out["predicted"]:
            per_type[category]["tp"] += 1
        elif sample.is_hallucination:
            per_type[category]["fn"] += 1
        elif out["predicted"]:
            per_type[category]["fp"] += 1
        else:
            per_type[category]["tn"] += 1

    scores = binary_scores(y_true, y_pred)
    summary = {
        "strategy": strategy,
        "n": int(scores["n"]),
        "precision": round(scores["precision"], 4),
        "recall": round(scores["recall"], 4),
        "f1": round(scores["f1"], 4),
        "accuracy": round(scores["accuracy"], 4),
        "sandbox_rate": round(sandbox_used / max(1, len(samples)), 4),
        "mean_cases": round(cases_total / max(1, len(samples)), 2),
        "mean_cases_planned": round(cases_planned_total / max(1, len(samples)), 2),
        "total_cases": cases_total,
        "inconclusive": inconclusive,
    }
    return {
        "summary": summary,
        "decisions": dict(decisions),
        "per_type": dict(per_type),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dataset",
        type=Path,
        default=ROOT / "data" / "processed" / "preexp_verified.jsonl",
    )
    parser.add_argument("--timeout", type=float, default=2.0)
    parser.add_argument("--workers", type=int, default=12)
    parser.add_argument("--suspicious", type=float, default=0.20)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument(
        "--cases-file",
        type=Path,
        default=None,
        help=(
            "Task-level test cases (task_id -> cases).  When given, every "
            "sample's budget is widened from the 3 cases the labeller used "
            "to the full case list of its task."
        ),
    )
    parser.add_argument(
        "--strategies",
        default="static,dynamic,cascade,cascade_v2,cascade_v3",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Write the full per-strategy results (summary, decisions, per type) as JSON.",
    )
    args = parser.parse_args()

    samples = load_jsonl(args.dataset)
    if args.cases_file and args.cases_file.exists():
        task_cases = json.loads(args.cases_file.read_text(encoding="utf-8"))
        widened = 0
        for sample in samples:
            meta = dict(sample.meta or {})
            task_id = str(meta.get("task_id"))
            cases = task_cases.get(task_id)
            if cases:
                meta["all_cases"] = cases
                sample.meta = meta
                widened += 1
        print(f"cases file: {args.cases_file} ({len(task_cases)} tasks)")
        print(f"samples given the full case list: {widened}")
    if args.limit:
        samples = samples[: args.limit]
    print(f"dataset: {args.dataset}")
    print(f"samples: {len(samples)}")

    results = []
    for strategy in args.strategies.split(","):
        strategy = strategy.strip()
        if not strategy:
            continue
        print(f"\nrunning {strategy} ...")
        result = evaluate(strategy, samples, args.timeout, args.suspicious, args.workers)
        results.append(result)
        summary = result["summary"]
        print(
            f"  P={summary['precision']:.4f} R={summary['recall']:.4f} "
            f"F1={summary['f1']:.4f} sandbox={summary['sandbox_rate']:.4f} "
            f"mean_cases={summary['mean_cases']:.2f} "
            f"planned={summary['mean_cases_planned']:.2f} "
            f"inconclusive={summary['inconclusive']}"
        )
        for decision, count in sorted(result["decisions"].items()):
            print(f"    {decision:24s} {count}")

    print("\n" + "=" * 78)
    header = (
        f"{'strategy':12s} {'P':>7s} {'R':>7s} {'F1':>7s} "
        f"{'sandbox':>8s} {'cases':>7s} {'undet':>6s}"
    )
    print(header)
    print("-" * 78)
    for result in results:
        s = result["summary"]
        print(
            f"{s['strategy']:12s} {s['precision']:7.4f} {s['recall']:7.4f} "
            f"{s['f1']:7.4f} {s['sandbox_rate']:8.4f} {s['mean_cases']:7.2f} "
            f"{s['inconclusive']:6d}"
        )
    print("=" * 78)

    if args.out:
        payload = [
            {
                "strategy": r["summary"]["strategy"],
                "summary": r["summary"],
                "decisions": r["decisions"],
                "per_type": {
                    k: v for k, v in sorted(r["per_type"].items())
                },
            }
            for r in results
        ]
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
