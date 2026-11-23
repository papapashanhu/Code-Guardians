from __future__ import annotations

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from src.cascade import run_cascade, run_dynamic, run_static
from src.data_utils import GOLDEN_PATH, PROCESSED_DIR, load_jsonl
from src.metrics import binary_scores, percentile
from src.schema import Sample


def load_samples(use_injected: bool, injected_path: str | None = None) -> list[Sample]:
    """Load the golden set plus (optionally) the CodeHalu sample set.

    The verified file is preferred over the raw injected one: it has the
    tasks whose reference solution does not pass its own test cases
    removed.  Using the unverified file inflates the false-positive count,
    because those broken references make even the static stage look worse
    than it is.

    Passing ``injected_path`` implies ``use_injected``: naming a dataset
    explicitly is a clear enough signal that the caller wants it loaded.
    """
    samples = load_jsonl(GOLDEN_PATH)
    if use_injected or injected_path:
        candidates = []
        if injected_path:
            candidates.append(Path(injected_path))
        else:
            candidates.append(PROCESSED_DIR / "preexp_verified.jsonl")
            candidates.append(PROCESSED_DIR / "preexp_injected.jsonl")
        for candidate in candidates:
            if candidate.exists():
                print(f"dataset: {candidate}")
                samples.extend(load_jsonl(candidate))
                break
        else:
            print("no CodeHalu dataset found; running on golden samples only")
    return samples


def _judge_one(
    name: str,
    sample: Sample,
    timeout_s: float,
    high: float,
    low: float,
) -> tuple[bool, float, dict, bool]:
    """Run one strategy on one sample.

    Returns ``(predicted, elapsed_ms, extra, inconclusive)``.  Kept
    separate from :func:`evaluate` so the samples can be judged
    concurrently.
    """
    if name == "static":
        static = run_static(sample)
        pred = static.predicts(high)
        elapsed = static.elapsed_ms
        extra = {
            "decision": "static_only",
            "static_score": static.score,
            "used_sandbox": False,
            "detail": ",".join(f.rule for f in static.findings),
        }
        return pred, elapsed, extra, False

    if name == "dynamic":
        dynamic = run_dynamic(sample, timeout_s=timeout_s)
        extra = {
            "decision": dynamic.status,
            "static_score": None,
            "used_sandbox": True,
            "detail": dynamic.detail,
        }
        return dynamic.predicted, dynamic.elapsed_ms, extra, dynamic.inconclusive

    cascade = run_cascade(sample, timeout_s=timeout_s, high=high, low=low)
    extra = {
        "decision": cascade.decision,
        "static_score": cascade.static.score,
        "used_sandbox": cascade.used_sandbox,
        "detail": cascade.dynamic.detail
        if cascade.dynamic
        else ",".join(f.rule for f in cascade.static.findings),
    }
    return cascade.predicted, cascade.elapsed_ms, extra, cascade.inconclusive


def evaluate(
    name: str,
    samples: list[Sample],
    timeout_s: float,
    high: float = 0.8,
    low: float = 0.2,
    workers: int = 1,
) -> dict:
    """Judge every sample with one strategy and summarise the outcome.

    ``workers`` > 1 judges the samples concurrently.  Every sample runs in
    its own subprocess, so the work is I/O bound and threads overlap the
    interpreter start-up that dominates a short sample.
    """
    y_true: list[bool] = []
    y_pred: list[bool] = []
    times: list[float] = []
    sandbox_used = 0
    rows = []
    inconclusive = 0
    # Per-category detection counts: {category: {tp, fp, fn, tn}}
    per_type: dict[str, dict[str, int]] = defaultdict(
        lambda: {"tp": 0, "fp": 0, "fn": 0, "tn": 0}
    )

    def work(sample: Sample):
        return _judge_one(name, sample, timeout_s, high, low)

    if workers > 1 and len(samples) > 1:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            outcomes = list(pool.map(work, samples))
    else:
        outcomes = [work(sample) for sample in samples]

    for sample, (pred, elapsed, extra, is_inconclusive) in zip(samples, outcomes):
        if extra.get("used_sandbox"):
            sandbox_used += 1
        if is_inconclusive:
            inconclusive += 1

        y_true.append(sample.is_hallucination)
        y_pred.append(pred)
        times.append(elapsed)

        # Category of the sample: the hallucination type for negatives,
        # "correct" for positives.
        category = sample.halu_type or "correct"
        if sample.is_hallucination and pred:
            per_type[category]["tp"] += 1
        elif sample.is_hallucination:
            per_type[category]["fn"] += 1
        elif pred:
            per_type[category]["fp"] += 1
        else:
            per_type[category]["tn"] += 1

        rows.append(
            {
                "strategy": name,
                "timeout_s": timeout_s,
                "high": high,
                "id": sample.id,
                "halu_type": sample.halu_type or "correct",
                "task_halu_type": sample.task_halu_type or "",
                "label_source": sample.label_source,
                "y_true": sample.is_hallucination,
                "y_pred": pred,
                "elapsed_ms": round(elapsed, 4),
                **extra,
            }
        )

    scores = binary_scores(y_true, y_pred)
    summary = {
        "strategy": name,
        "timeout_s": timeout_s,
        "high": high,
        "n": int(scores["n"]),
        "precision": round(scores["precision"], 4),
        "recall": round(scores["recall"], 4),
        "f1": round(scores["f1"], 4),
        "accuracy": round(scores["accuracy"], 4),
        "p50_ms": round(percentile(times, 50), 3),
        "p95_ms": round(percentile(times, 95), 3),
        "mean_ms": round(sum(times) / max(1, len(times)), 3),
        "sandbox_rate": round(sandbox_used / max(1, len(samples)), 4),
        "inconclusive": inconclusive,
    }
    return {"summary": summary, "rows": rows, "per_type": dict(per_type)}


def print_per_type(result: dict) -> None:
    """Print the per-category detection breakdown.

    This is the breakdown the cascade study needs: the logic categories are
    exactly where the static stage cannot help, so the gain of the cascade
    has to be reported per category rather than as a single number.
    """
    per_type = result.get("per_type") or {}
    if not per_type:
        return
    print("\n=== 按幻觉类型分解 ===")
    print("category             tp   fp   fn   tn   recall  precision")
    print("-" * 62)
    for category in sorted(per_type):
        counts = per_type[category]
        tp, fp, fn, tn = counts["tp"], counts["fp"], counts["fn"], counts["tn"]
        recall = tp / (tp + fn) if tp + fn else 0.0
        precision = tp / (tp + fp) if tp + fp else 0.0
        print(
            f"{category:20s} {tp:4d} {fp:4d} {fn:4d} {tn:4d}"
            f"   {recall:.3f}    {precision:.3f}"
        )


def print_table(summaries: list[dict], keys: list[str] | None = None) -> None:
    if not summaries:
        return
    keys = keys or [
        "strategy",
        "timeout_s",
        "high",
        "n",
        "precision",
        "recall",
        "f1",
        "p50_ms",
        "p95_ms",
        "sandbox_rate",
    ]
    keys = [key for key in keys if key in summaries[0]]
    widths = {key: max(len(key), max(len(str(item[key])) for item in summaries)) for key in keys}
    header = "  ".join(key.ljust(widths[key]) for key in keys)
    print(header)
    print("-" * len(header))
    for item in summaries:
        print("  ".join(str(item[key]).ljust(widths[key]) for key in keys))
