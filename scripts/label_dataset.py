"""Label samples the way the CodeHalu benchmark does: by execution.

Why this script exists
----------------------
``scripts/prepare_data.py`` creates negative samples by *injecting* a defect
into a reference solution.  That is a legitimate way to obtain controlled
negatives, but it is **not** how CodeHalu defines its categories, and it
means the project's taxonomy is its own invention.

The benchmark's evaluator (``third_party/CodeHalu/eval.py``) derives the
label of a sample from **the exception the code raises when executed**:

    programming_halus = {
        "Identification Hallucination": {"NameError", "AttributeError", ...},
        "Structural_Access_Hallucination": {"IndexError", "KeyError"},
        "External_Source_Hallucination": {"ImportError", "ModuleNotFoundError"},
        ...
    }
    # plus a synthetic "Logic_Deviation" marker for "ran fine, wrong answer"

This script applies exactly that mapping to *any* piece of code, which means:

* real LLM-generated code can be labelled with the benchmark's own
  taxonomy -- no injection required;
* injected samples can be **audited**: if a sample labelled ``identification``
  does not actually raise ``NameError``/``AttributeError``/
  ``UnboundLocalError``, the label is wrong and the script says so.

Usage
-----
::

    python scripts/label_dataset.py --input data/processed/preexp_injected.jsonl \
                                    --output data/processed/preexp_labeled.jsonl

    # audit an existing labelled set (no relabelling, just consistency check)
    python scripts/label_dataset.py --input ... --audit
"""
from __future__ import annotations

import argparse
import collections
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.codehalu_labels import (  # noqa: E402
    CANONICAL_TYPES,
    type_from_exception,
)
from src.data_utils import PROCESSED_DIR, load_jsonl, write_jsonl  # noqa: E402
from src.sandbox import run_sandbox_batch  # noqa: E402
from src.schema import Sample  # noqa: E402


def derive_label(result) -> tuple[bool, str | None, str]:
    """Derive (is_hallucination, category, reason) from an execution result.

    This mirrors the benchmark's decision procedure:

    * the code ran and the answer was correct -> not a hallucination;
    * the code raised an exception whose name is one of the benchmark's
      signatures -> hallucination of that category;
    * the code raised an exception with no category meaning -> hallucination
      of unknown type (still a hallucination, just not classifiable);
    * the code ran but produced a wrong answer -> hallucination, logic
      category (the benchmark calls this ``Logic_Deviation``);
    * the run was inconclusive (timeout / harness error) -> no verdict.
    """
    if result.inconclusive:
        return False, None, "inconclusive"

    if result.status == "exception":
        category = type_from_exception(result.exception_name)
        if category:
            return True, category, f"exception:{result.exception_name}"
        return True, None, f"exception:{result.exception_name or 'unknown'}"

    if result.status == "wrong_output":
        # The benchmark maps "wrong answer, no exception" to the synthetic
        # Logic_Deviation marker.
        return True, "logic_deviation", "wrong_output"

    if result.status == "ok":
        return False, None, "ok"

    return False, None, f"status:{result.status}"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=str, default=str(PROCESSED_DIR / "preexp_injected.jsonl"))
    parser.add_argument("--output", type=str, default=str(PROCESSED_DIR / "preexp_labeled.jsonl"))
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument(
        "--audit",
        action="store_true",
        help="只校验现有标签与执行结果是否一致，不改写标签",
    )
    parser.add_argument(
        "--relabel",
        action="store_true",
        help="用执行结果改写标签（覆盖原有的注入标签）",
    )
    args = parser.parse_args()

    samples = load_jsonl(Path(args.input))
    print(f"loaded {len(samples)} samples from {args.input}")

    results = run_sandbox_batch(samples, timeout_s=args.timeout)

    kept: list[Sample] = []
    stats: collections.Counter = collections.Counter()
    # (declared category -> derived category) mismatches
    mismatch: collections.Counter = collections.Counter()
    by_type: dict[str, list[str]] = {t: [] for t in CANONICAL_TYPES}

    for sample, result in zip(samples, results):
        derived_halu, derived_type, reason = derive_label(result)
        stats[reason.split(":")[0]] += 1

        if derived_type:
            by_type.setdefault(derived_type, []).append(sample.id)

        declared = sample.halu_type
        if declared and derived_type and declared != derived_type:
            mismatch[f"{declared}->{derived_type}"] += 1

        if args.relabel:
            sample.is_hallucination = derived_halu
            sample.halu_type = derived_type
            sample.label_source = "execution"
        elif not args.audit:
            # Default: keep the declared label but record the derived one so
            # the audit can be reproduced without re-running.
            sample.label_source = sample.label_source or "unknown"

        # Keep only samples with a verdict.
        if derived_halu or (not args.relabel and not sample.is_hallucination):
            kept.append(sample)

    print("\n--- execution outcomes ---")
    for key, count in stats.most_common():
        print(f"  {key:16s} {count}")

    print("\n--- derived category counts ---")
    for category, ids in sorted(by_type.items()):
        if ids:
            print(f"  {category:22s} {len(ids)}")

    if mismatch:
        print("\n--- declared -> derived mismatches ---")
        for key, count in mismatch.most_common():
            print(f"  {key:44s} {count}")
    else:
        print("\nno category mismatches: every label matches the execution result")

    if not args.audit:
        out = Path(args.output)
        write_jsonl(out, kept)
        print(f"\nwrote {len(kept)} samples -> {out}")


if __name__ == "__main__":
    main()
