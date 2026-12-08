"""A sound version of the hardcoding rule: what does a hard-coder look like?

The population that matters
---------------------------
The first exoneration pass found that 300 of the 680 clean samples
contain their expected output *verbatim* in the source.  That is 37%
of the clean samples -- a large enough population that a sound rule
over it would move the sandbox rate.

The unsound version of the rule ("the expected output appears in the
source") wrongly cleared 17 defective samples.  The reason is
structural, not incidental: a candidate that hard-codes the answer of
the *first* case and computes the rest wrongly contains that first
answer, so the rule fires on exactly the samples it must not.

What makes a hard-coding rule sound
-----------------------------------
A program that *prints the answer without computing it* is exonerated,
provided the printed text reproduces the expected output of **every**
case.  The pieces that have to be true:

1. the program prints at least once;
2. the printed text is a **complete line** of the source -- not a
   substring.  A substring match is what let the defective samples
   through: "0 -1 1 -1" appears inside a longer expected string by
   accident;
3. the set of printed lines, read in order, reproduces the expected
   output of every case.  Every case, not one -- because a program
   that hard-codes only the first case is precisely the defect shape
   the rule must survive;
4. the program's output does not otherwise depend on its input -- the
   rule assumes the printed text is the whole output.

This script measures the rule under those conditions, and reports
both the saving and the risk.  It also reports a *coverage* figure:
how many of the 300 candidates that contain their answer are excluded
by each condition, so the reason for any loss is visible.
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


def _source_lines(code: str) -> set[str]:
    """The stripped, non-empty lines of the source."""
    return {line.strip() for line in code.splitlines() if line.strip()}


def _printed_lines(tree: ast.AST) -> list[str] | None:
    """The literal lines the program prints, or None if it prints
    anything that is not a literal."""
    printed: list[str] = []
    seen = False
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
        if name != "print":
            continue
        seen = True
        parts: list[str] = []
        for arg in node.args:
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                parts.append(arg.value)
            elif isinstance(arg, ast.Constant) and isinstance(arg.value, (int, float)):
                parts.append(str(arg.value))
            elif isinstance(arg, ast.BinOp):
                # ``print("a" + "b")`` -- evaluate the concatenation of
                # literals only.
                value = _const_fold(arg)
                if value is None:
                    return None
                parts.append(value)
            else:
                return None
        printed.append(" ".join(parts))
    return printed if seen else None


def _const_fold(node: ast.AST) -> str | None:
    """Fold a constant string expression, if it is one."""
    if isinstance(node, ast.Constant) and isinstance(node.value, (str, int, float)):
        return str(node.value)
    if isinstance(node, ast.BinOp):
        left = _const_fold(node.left)
        right = _const_fold(node.right)
        if left is None or right is None:
            return None
        try:
            if isinstance(node.op, ast.Add):
                return left + right
        except TypeError:
            return None
    if isinstance(node, ast.JoinedStr):
        parts: list[str] = []
        for value in node.values:
            if isinstance(value, ast.Constant) and isinstance(value.value, str):
                parts.append(value.value)
            elif isinstance(value, ast.FormattedValue):
                folded = _const_fold(value.value)
                if folded is None:
                    return None
                parts.append(folded)
            else:
                return None
        return "".join(parts)
    return None


def _reads_stdin(tree: ast.AST) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
            if name in ("read", "readline", "readlines", "input"):
                return True
    return False


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dataset",
        type=Path,
        default=ROOT / "data" / "processed" / "realllm_subset.jsonl",
    )
    parser.add_argument(
        "--report", type=Path, default=ROOT / "results" / "hardcoding_rule.json"
    )
    args = parser.parse_args()

    samples = load_jsonl(args.dataset)
    usable = [s for s in samples if (s.meta or {}).get("all_cases")]

    stats = {
        "substring_any_case": {"clean": 0, "defect": 0},
        "substring_all_cases": {"clean": 0, "defect": 0},
        "full_line_all_cases": {"clean": 0, "defect": 0},
        "full_line_all_cases_no_read": {"clean": 0, "defect": 0},
        "printed_letters_match_all": {"clean": 0, "defect": 0},
    }
    defects_cleared: list[str] = []

    for sample in usable:
        clean = not sample.is_hallucination
        code = sample.code
        cases = sample.meta["all_cases"]

        # -- condition 1: the answer appears somewhere in the source --
        if any(e and e.strip() and e.strip() in code for _, e in cases):
            stats["substring_any_case"]["clean" if clean else "defect"] += 1
        if all(e and e.strip() and e.strip() in code for _, e in cases):
            stats["substring_all_cases"]["clean" if clean else "defect"] += 1

        # -- condition 2: the answer appears as a complete source line --
        src_lines = _source_lines(code)
        if all(
            e and e.strip() and all(part.strip() in src_lines for part in e.strip().splitlines() if part.strip())
            for _, e in cases
        ):
            stats["full_line_all_cases"]["clean" if clean else "defect"] += 1

        try:
            tree = ast.parse(code)
        except SyntaxError:
            tree = None

        if tree is not None:
            # -- condition 3: the printed literals are the answer --
            printed = _printed_lines(tree)
            if printed is not None and printed:
                produced = "\n".join(printed)
                if all(stdout_matches(produced, e) for _, e in cases):
                    stats["printed_letters_match_all"]["clean" if clean else "defect"] += 1
                    if not clean:
                        defects_cleared.append(sample.id)
                # -- condition 4: and the program ignores its input --
                if not _reads_stdin(tree):
                    stats["full_line_all_cases_no_read"]["clean" if clean else "defect"] += 1

    print(f"{'rule':38s} {'clears clean':>13s} {'clears defect':>15s} {'risk':>8s}")
    for name, bucket in stats.items():
        risk = bucket["defect"] / max(1, bucket["clean"] + bucket["defect"])
        print(f"{name:38s} {bucket['clean']:13d} {bucket['defect']:15d} {risk:8.4f}")

    print(f"\ndefective samples cleared by the strongest rule: {defects_cleared}")

    # How much of the 300-sample population survives each condition?
    print("\n=== coverage of the substring population ===")
    base = stats["substring_any_case"]["clean"] + stats["substring_any_case"]["defect"]
    print(f"  contains the answer at all:              {base}")
    print(f"  ... and for every case:                  {stats['substring_all_cases']['clean'] + stats['substring_all_cases']['defect']}")
    print(f"  ... and as a complete source line:       {stats['full_line_all_cases']['clean'] + stats['full_line_all_cases']['defect']}")
    print(f"  ... and the program ignores its input:   {stats['full_line_all_cases_no_read']['clean'] + stats['full_line_all_cases_no_read']['defect']}")

    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(
        json.dumps(
            {name: dict(bucket) for name, bucket in stats.items()}
            | {"defects_cleared": defects_cleared},
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    print(f"\nreport written to {args.report}")


if __name__ == "__main__":
    main()
