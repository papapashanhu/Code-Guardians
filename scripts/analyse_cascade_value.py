"""Does the cascade earn its keep on real LLM code?

Two questions this answers
---------------------------
1. *How strong are the real-data labels?*  The dataset is labelled by
   executing each candidate against a few of its task's test cases, and the
   dynamic strategy's oracle is that same execution.  If the labels were
   weak, the dynamic strategy's perfect score would be an artefact.  So:
   re-judge the "correct" samples with far more test cases and see whether
   any of them flip.

2. *Where does the cascade's accuracy come from?*  Either the static stage
   catches what the dynamic stage would miss, or the dynamic stage already
   catches everything.  Split the dataset by the cascade's decision and
   look.

Usage:
    python scripts/measure_label_coverage.py --limit 300 --max-cases 20
    python scripts/analyse_cascade_decisions.py
"""

from __future__ import annotations

import collections
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.cascade import DECISIVE_THRESHOLD  # noqa: E402
from src.codehalu_labels import type_from_exception  # noqa: E402
from src.data_utils import load_jsonl  # noqa: E402
from src.sandbox import run_sandbox  # noqa: E402
from src.schema import Sample  # noqa: E402
from src.static_analyzer import analyze_code  # noqa: E402

LABELLED = ROOT / "data" / "processed" / "realllm_labeled.jsonl"
CASES = ROOT / "data" / "processed" / "realllm_candidates_cases.json"


def judge_cases(sample: Sample, cases: list, timeout_s: float):
    """Return the verdict using *all* given cases (first failure decides)."""
    for stdin, expected in cases:
        meta = dict(sample.meta or {})
        meta["wrap_stdio"] = "auto"
        probe = Sample(
            id=sample.id,
            code=sample.code,
            is_hallucination=False,
            halu_type=None,
            mode="stdio",
            stdin=stdin,
            expected_stdout=expected,
            fn_name=sample.fn_name,
            source=sample.source,
            task_halu_type=sample.task_halu_type,
            meta=meta,
        )
        result = run_sandbox(probe, timeout_s=timeout_s)
        if result.inconclusive:
            return "undetermined", None, result.status
        if result.status == "exception":
            return "hallucination", type_from_exception(result.exception_name), "exception"
        if result.status == "wrong_output":
            return "hallucination", "logic_deviation", "wrong_output"
    return "correct", None, "ok"


def measure_label_coverage(limit: int, max_cases: int, timeout_s: float, workers: int) -> None:
    samples = load_jsonl(LABELLED)
    task_cases = {str(k): v for k, v in json.loads(CASES.read_text(encoding="utf-8")).items()}

    clean = [s for s in samples if not s.is_hallucination]
    print(f"total samples: {len(samples)}, labelled correct: {len(clean)}")

    used = [len((s.meta or {}).get("all_cases") or []) for s in samples]
    available = [
        len(task_cases.get(str((s.meta or {}).get("task_id"))) or []) for s in samples
    ]
    print(f"\ncases used by the labeller: {dict(sorted(collections.Counter(used).items()))}")
    print(
        f"cases available per task:  min={min(available)} "
        f"median={sorted(available)[len(available) // 2]} max={max(available)}"
    )
    print(
        "samples whose task had more cases than the labeller used: "
        f"{sum(1 for u, a in zip(used, available) if a > u)}"
    )

    subset = clean[:limit]
    print(f"\nre-judging {len(subset)} 'correct' samples with up to {max_cases} cases ...")

    def work(sample: Sample):
        tid = str((sample.meta or {}).get("task_id"))
        cases = (task_cases.get(tid) or [])[:max_cases]
        return sample, judge_cases(sample, cases, timeout_s)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        outcomes = list(pool.map(work, subset))

    flipped = collections.Counter()
    inconclusive = 0
    examples = []
    for sample, (verdict, category, reason) in outcomes:
        if verdict == "undetermined":
            inconclusive += 1
            continue
        if verdict == "hallucination":
            flipped[category or "uncategorised"] += 1
            if len(examples) < 10:
                examples.append(f"  {sample.id} -> {category} ({reason})")

    print(f"\nresults for {len(subset)} 'correct' samples:")
    print(f"  still correct     : {len(subset) - sum(flipped.values()) - inconclusive}")
    print(f"  FLIPPED to halluc  : {sum(flipped.values())}")
    print(f"  undetermined      : {inconclusive}")
    if flipped:
        print("\nflipped by category:")
        for cat, n in flipped.most_common():
            print(f"  {cat:24s} {n}")
        print("\nexamples:")
        for row in examples:
            print(row)


def analyse_decisions() -> None:
    samples = load_jsonl(LABELLED)
    print(f"samples: {len(samples)}")

    per_decision = collections.defaultdict(
        lambda: {"n": 0, "hallucination": 0, "correct": 0, "rules": collections.Counter()}
    )

    for sample in samples:
        static = analyze_code(sample.code)
        if static.decisive_score >= DECISIVE_THRESHOLD:
            decision = "static_decisive"
            rules = ",".join(
                sorted({f.rule for f in static.findings if f.severity == "decisive"})
            )
        else:
            decision = "sandbox"
            rules = ""
        bucket = per_decision[decision]
        bucket["n"] += 1
        bucket["rules"][rules] += 1
        if sample.is_hallucination:
            bucket["hallucination"] += 1
        else:
            bucket["correct"] += 1

    sandbox_rate = per_decision["sandbox"]["n"] / len(samples)
    print(f"\n=== decision split (sandbox_rate = {sandbox_rate:.4f}) ===")
    for decision in ("static_decisive", "sandbox"):
        bucket = per_decision.get(decision)
        if not bucket:
            continue
        print(f"\n{decision}: {bucket['n']} samples")
        print(f"  hallucination (label): {bucket['hallucination']}")
        print(f"  correct      (label): {bucket['correct']}")
        if bucket["rules"]:
            print("  rules that convicted them:")
            for rule, n in bucket["rules"].most_common():
                print(f"    {rule:40s} {n}")

    decisive_hal = per_decision["static_decisive"]["hallucination"]
    sandbox_hal = per_decision["sandbox"]["hallucination"]
    total_hal = decisive_hal + sandbox_hal
    print("\n=== summary ===")
    print(f"hallucinations total          : {total_hal}")
    print(
        f"  convicted free by static    : {decisive_hal} "
        f"({100 * decisive_hal / max(1, total_hal):.1f}%)"
    )
    print(
        f"  needed the sandbox           : {sandbox_hal} "
        f"({100 * sandbox_hal / max(1, total_hal):.1f}%)"
    )
    print("\n-> the cascade adds no recall here: it routes what it cannot")
    print("   convict to the sandbox, and the sandbox judges it the same way")
    print("   the label was derived.  What it buys is skipped sandbox runs.")


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--mode",
        choices=["coverage", "decisions", "both"],
        default="both",
    )
    parser.add_argument("--limit", type=int, default=300)
    parser.add_argument("--max-cases", type=int, default=20)
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument("--workers", type=int, default=12)
    args = parser.parse_args()

    if args.mode in ("coverage", "both"):
        measure_label_coverage(args.limit, args.max_cases, args.timeout, args.workers)
    if args.mode in ("decisions", "both"):
        analyse_decisions()


if __name__ == "__main__":
    main()
