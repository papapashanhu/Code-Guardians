"""How many cases does a candidate actually fail?

The reworked cascade needs to know whether a candidate that fails a few
cases out of many is wrong.  The benchmark's own rule is "all cases must
pass" (``np.all(curr_res)`` in ``third_party/CodeHalu/eval.py``), so a
candidate that fails one case out of eight is wrong by the benchmark's
standards.

This script measures the distribution of failing-case counts on the real
LLM data, using *all* the cases of each task rather than the three the
labeller used.  It answers two questions:

1. do the labels agree with "all cases must pass"?  A sample the
   labeller called correct but that fails on some case would mean the
   label was produced by a weaker rule than the benchmark's;
2. how deep into the case list does the first failure usually sit?  That
   is the number of cases a graded budget needs before it can see it.

Prints counts only.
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

from src.data_utils import load_jsonl  # noqa: E402
from src.sandbox import run_sandbox  # noqa: E402
from src.schema import Sample  # noqa: E402

LABELLED = ROOT / "data" / "processed" / "realllm_labeled.jsonl"
CASES = ROOT / "data" / "processed" / "realllm_candidates_cases.json"


def _probe(sample: Sample, stdin: str, expected: str) -> Sample:
    """Bind a candidate to one case.

    ``all_cases`` is dropped on purpose: the sandbox runs *every* case it
    finds there and decides on the first failure, so leaving it in would
    replay the label's own cases and make the measurement a no-op.
    """
    meta = dict(sample.meta or {})
    meta.pop("all_cases", None)
    meta["wrap_stdio"] = "auto"
    return Sample(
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


def measure(sample: Sample, cases: list, timeout_s: float) -> tuple[int, int, int]:
    """Return (cases run, cases failed, index of first failure)."""
    run = 0
    failed = 0
    first = -1
    for index, (stdin, expected) in enumerate(cases):
        result = run_sandbox(_probe(sample, stdin, expected), timeout_s=timeout_s)
        run += 1
        if result.status in ("exception", "wrong_output", "hang"):
            failed += 1
            if first < 0:
                first = index
        if result.status in ("exception", "hang"):
            break
    return run, failed, first


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=200)
    parser.add_argument("--max-cases", type=int, default=10)
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument("--workers", type=int, default=12)
    parser.add_argument(
        "--dataset",
        type=Path,
        default=LABELLED,
        help="Dataset to measure on; the stratified subset loads much faster.",
    )
    args = parser.parse_args()

    samples = load_jsonl(args.dataset)
    task_cases = {
        str(k): v
        for k, v in json.loads(CASES.read_text(encoding="utf-8")).items()
    }

    # Samples whose task has more cases than the labeller used.
    interesting = []
    for sample in samples:
        task_id = str((sample.meta or {}).get("task_id"))
        available = task_cases.get(task_id) or []
        used = len((sample.meta or {}).get("all_cases") or [])
        if len(available) > used:
            interesting.append((sample, available[: args.max_cases]))
    print(f"samples whose task has more cases than the labeller used: {len(interesting)}")

    subset = interesting[: args.limit]
    print(f"re-measuring {len(subset)} samples with up to {args.max_cases} cases ...")

    def work(item):
        sample, cases = item
        return sample, measure(sample, cases, args.timeout)

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        outcomes = list(pool.map(work, subset))

    depth = collections.Counter()
    agree = collections.Counter()
    disagreements = []
    for sample, (run, failed, first) in outcomes:
        label_hal = sample.is_hallucination
        # The benchmark's rule: every case must pass.
        verdict_hal = failed > 0
        if label_hal == verdict_hal:
            agree["agree"] += 1
        else:
            agree["disagree"] += 1
            if len(disagreements) < 15:
                disagreements.append(
                    f"  {sample.id}: label={'H' if label_hal else 'C'} "
                    f"verdict={'H' if verdict_hal else 'C'} "
                    f"run={run} failed={failed} first={first}"
                )
        depth[first if first >= 0 else -1] += 1

    print("\nlabel vs 'all cases must pass':")
    for key, count in agree.most_common():
        print(f"  {key:12s} {count}")
    if disagreements:
        print("\ndisagreements:")
        for row in disagreements:
            print(row)

    print("\nindex of the first failing case (per sample):")
    for index, count in sorted(depth.items()):
        label = "no failure" if index < 0 else str(index)
        print(f"  {label:>12s}  {count}")

    print(
        "\na sample whose first failure is deeper than 3 cases is invisible "
        "to a budget of 3"
    )


if __name__ == "__main__":
    main()
