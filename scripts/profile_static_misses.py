"""Where do the defects the static stage misses actually live?

The dataset records two different notions of "type":

* ``halu_type`` -- the category the *execution* deduced (mostly
  ``logic_deviation``, meaning the answer was simply wrong);
* ``task_halu_type`` -- the category of the **injection** that was
  performed on the code before it was handed to the model.

The second one is the actionable one: it says what was *done* to the
code, so it names the kind of edit a static rule could look for.  The
breakdown measured earlier is:

    identification          63 defects / 112 candidates  (56%)
    data_compliance         20 / 119                   (17%)
    structural_access       16 / 173                   ( 9%)
    logic_deviation         10 / 175                   ( 6%)

So more than half of all defects come from a single injection
category.  If the static stage cannot see them, understanding *why*
is the prerequisite for any new rule.

This script reports, per injection category, which static rules fire
on the defective candidates, and dumps examples of the defects that
no rule catches at all.
"""

from __future__ import annotations

import argparse
import collections
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.cascade import run_static  # noqa: E402
from src.data_utils import load_jsonl  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dataset",
        type=Path,
        default=ROOT / "data" / "processed" / "realllm_subset.jsonl",
    )
    parser.add_argument("--examples", type=int, default=3)
    parser.add_argument(
        "--report", type=Path, default=ROOT / "results" / "static_miss_profile.json"
    )
    args = parser.parse_args()

    samples = load_jsonl(args.dataset)
    usable = [s for s in samples if (s.meta or {}).get("all_cases")]

    per_type: dict[str, dict] = collections.defaultdict(
        lambda: {"defect": 0, "caught": 0, "rules": collections.Counter(), "missed": []}
    )

    for sample in usable:
        key = sample.task_halu_type or "none"
        bucket = per_type[key]
        if not sample.is_hallucination:
            continue
        bucket["defect"] += 1
        static = run_static(sample)
        decisive = [f.rule for f in static.findings if f.severity == "decisive"]
        if decisive:
            bucket["caught"] += 1
            bucket["rules"].update(decisive)
        else:
            bucket["missed"].append(sample.id)

    print(f"{'injection type':22s} {'defects':>8s} {'caught':>7s} {'recall':>8s}")
    for key, bucket in sorted(
        per_type.items(), key=lambda kv: -kv[1]["defect"]
    ):
        recall = bucket["caught"] / max(1, bucket["defect"])
        print(
            f"{key:22s} {bucket['defect']:8d} {bucket['caught']:7d} {recall:8.3f}"
        )

    total_defects = sum(b["defect"] for b in per_type.values())
    total_caught = sum(b["caught"] for b in per_type.values())
    print(f"\noverall static recall: {total_caught}/{total_defects} = "
          f"{total_caught / max(1, total_defects):.4f}")

    print("\n=== which rules carry the recall, per type ===")
    for key, bucket in per_type.items():
        if bucket["caught"]:
            print(f"  {key:22s} {dict(bucket['rules'])}")

    # Examples of the biggest missed group.
    biggest = max(per_type.items(), key=lambda kv: len(kv[1]["missed"]))
    key, bucket = biggest
    print(f"\n=== examples of '{key}' defects no rule catches ({len(bucket['missed'])}) ===")
    wanted = set(bucket["missed"][: args.examples])
    for sample in usable:
        if sample.id not in wanted:
            continue
        code_lines = sample.code.splitlines()
        print(f"\n--- {sample.id} (halu_type={sample.halu_type}) ---")
        for line in code_lines[:45]:
            print(f"  {line}")
        if len(code_lines) > 45:
            print(f"  ... ({len(code_lines) - 45} more lines)")

    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(
        json.dumps(
            {
                key: {
                    "defects": b["defect"],
                    "caught": b["caught"],
                    "rules": dict(b["rules"]),
                    "missed": b["missed"],
                }
                for key, b in per_type.items()
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    print(f"\nreport written to {args.report}")


if __name__ == "__main__":
    main()
