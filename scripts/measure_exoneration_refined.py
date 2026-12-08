"""Refined exoneration: fix the false clears found by the first pass.

The first pass of ``scripts/measure_exoneration_ceiling.py`` found
two ideas that clear a lot of clean code:

* ``contains_expected`` -- the expected output appears verbatim in the
  source.  300 clean samples, but 17 defective ones too.
* ``identical_code`` -- another sample carries byte-identical code.
  18 clean, 4 defective.

Both false clears have the same cause and the same fix.

For ``contains_expected`` the check was "does *some* case's expected
output appear in the source".  But a candidate may hard-code the
answer of the *first* case only -- and then be wrong on the others.
That is exactly what a defect looks like.  The rule is only sound if
*every* case's expected output is present, and the program prints
them in the right order.

For ``identical_code`` the group was formed by code equality alone.
Two samples with the same code but *different* expected outputs are
different problems; the code cannot be judged by one of them.  The
group is only sound if the members share their expected outputs too.

Both refined rules are scored here on the risk side, because a rule
that saves 300 sandbox runs but loses 17 defects is a bad trade.
"""

from __future__ import annotations

import argparse
import ast
import collections
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.compare import stdout_matches  # noqa: E402
from src.data_utils import load_jsonl  # noqa: E402


def _printed_literals(tree: ast.AST) -> list[str] | None:
    """The literal strings the program prints, or None if it prints
    anything that is not a literal."""
    printed: list[str] = []
    seen_print = False
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
        if name != "print":
            continue
        seen_print = True
        for arg in node.args:
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                printed.append(arg.value)
            elif isinstance(arg, ast.Constant) and isinstance(arg.value, (int, float)):
                printed.append(str(arg.value))
            else:
                return None
    return printed if seen_print else None


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dataset",
        type=Path,
        default=ROOT / "data" / "processed" / "realllm_subset.jsonl",
    )
    parser.add_argument(
        "--report", type=Path, default=ROOT / "results" / "exoneration_refined.json"
    )
    args = parser.parse_args()

    samples = load_jsonl(args.dataset)
    usable = [s for s in samples if (s.meta or {}).get("all_cases")]

    stats = {
        name: {"clean": 0, "defect": 0, "ids": []}
        for name in ("contains_all_cases", "contains_first_case", "identical_code_same_cases")
    }

    # -- contains_expected, refined -----------------------------------
    for sample in usable:
        clean = not sample.is_hallucination
        cases = sample.meta["all_cases"]
        code = sample.code

        all_present = all(
            expected and expected.strip() and expected.strip() in code
            for _, expected in cases
        )
        if all_present:
            stats["contains_all_cases"]["clean" if clean else "defect"] += 1
            stats["contains_all_cases"]["ids"].append(sample.id)

        first = cases[0][1]
        if first and first.strip() and first.strip() in code:
            stats["contains_first_case"]["clean" if clean else "defect"] += 1
            stats["contains_first_case"]["ids"].append(sample.id)

    # -- identical_code, refined -------------------------------------
    groups: dict[tuple[str, str], list] = collections.defaultdict(list)
    for sample in usable:
        cases = sample.meta["all_cases"]
        key = (sample.code.strip(), json.dumps(cases, sort_keys=True))
        groups[key].append(sample)

    for (code, _), group in groups.items():
        if len(group) < 2:
            continue
        for sample in group:
            clean = not sample.is_hallucination
            stats["identical_code_same_cases"]["clean" if clean else "defect"] += 1
            stats["identical_code_same_cases"]["ids"].append(sample.id)

    # A further group: identical code, and the group members disagree
    # on the verdict.  That is a label inconsistency worth reporting.
    by_code: dict[str, list] = collections.defaultdict(list)
    for sample in usable:
        by_code[sample.code.strip()].append(sample)

    print(f"{'rule':32s} {'clears clean':>13s} {'also clears defect':>19s} {'risk':>8s}")
    for name, bucket in stats.items():
        risk = bucket["defect"] / max(1, bucket["clean"] + bucket["defect"])
        print(f"{name:32s} {bucket['clean']:13d} {bucket['defect']:19d} {risk:8.4f}")

    print("\n=== identical code, disagreeing verdict (label noise) ===")
    noisy = 0
    for code, group in by_code.items():
        if len(group) < 2:
            continue
        labels = {s.is_hallucination for s in group}
        if len(labels) > 1:
            noisy += 1
            cases = {json.dumps(s.meta["all_cases"], sort_keys=True) for s in group}
            print(
                f"  {[s.id for s in group]}  same_cases={len(cases) == 1}"
            )
    print(f"  groups with a disagreeing verdict: {noisy}")

    print("\n=== the defective samples each rule would wrongly clear ===")
    for name, bucket in stats.items():
        if bucket["defect"]:
            print(f"  {name}: {bucket['defect']}")
            for sid in bucket["ids"][:10]:
                print(f"    {sid}")

    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(
        json.dumps(
            {
                name: {
                    "clean": b["clean"],
                    "defect": b["defect"],
                    "ids": b["ids"][:200],
                }
                for name, b in stats.items()
            }
            | {"noisy_groups": noisy},
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    print(f"\nreport written to {args.report}")


if __name__ == "__main__":
    main()
