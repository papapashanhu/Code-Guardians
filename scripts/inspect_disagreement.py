"""Why does one sample get convicted while the label says it is correct?

The scan leaves two false positives, both from the same task.  This
script runs that sample through the cascade's own path and through the
per-process path, with the same timeout, and prints every case's
status -- so the difference is visible rather than inferred.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.batch_runner import records_to_results, run_cases_batched  # noqa: E402
from src.data_utils import load_jsonl  # noqa: E402
from src.sandbox import _run_single  # noqa: E402


def _probe(sample, stdin, expected):
    meta = dict(sample.meta or {})
    meta.pop("all_cases", None)
    meta["wrap_stdio"] = "auto"
    return sample.__class__(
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


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dataset",
        type=Path,
        default=ROOT / "data" / "processed" / "realllm_subset.jsonl",
    )
    parser.add_argument("--sample-id", default="t3783_s1")
    parser.add_argument("--timeout", type=float, default=3.0)
    args = parser.parse_args()

    samples = load_jsonl(args.dataset)
    sample = next(s for s in samples if s.id == args.sample_id)
    cases = list(sample.meta["all_cases"])

    print(f"sample {sample.id}, timeout={args.timeout}")
    print("=" * 70)

    for index, (stdin, expected) in enumerate(cases):
        started = time.perf_counter()
        result = _run_single(_probe(sample, stdin, expected), args.timeout)
        elapsed = (time.perf_counter() - started) * 1000
        print(
            f"per-process case {index}: status={result.status} "
            f"predicted={result.predicted} inconclusive={result.inconclusive} "
            f"exc={result.exception_name!r} {elapsed:.0f} ms"
        )
        print(f"    detail: {result.detail[:200]}")

    print()
    started = time.perf_counter()
    records = run_cases_batched(sample, cases, timeout_s=args.timeout)
    elapsed = (time.perf_counter() - started) * 1000
    print(f"batched: {elapsed:.0f} ms")
    for record in records:
        print(
            f"  case {record.get('index')}: status={record.get('status')} "
            f"exc={record.get('exception_name')!r} "
            f"detail={record.get('detail', '')[:160]!r}"
        )
    for result in records_to_results(records):
        print(
            f"  -> {result.status} predicted={result.predicted} "
            f"inconclusive={result.inconclusive}"
        )


if __name__ == "__main__":
    main()
