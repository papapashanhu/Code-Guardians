"""What is the ceiling of static exoneration?

The question the cascade keeps failing to answer
------------------------------------------------
The static stage can only *convict*.  It reaches a recall of 0.15 on
the real-LLM data, and every one of the 18 convictions comes from a
rule that sees syntax (``syntax_error`` 15, ``undefined_name`` 2,
``module_not_found`` 1).  The other 102 defects are semantically
wrong code that parses perfectly -- a wrong formula, a wrong index, a
wrong output format.  No amount of AST work will see those.

So the other direction has to be tried: prove a candidate *correct*
without running it, and skip the sandbox for it.  That is the only
lever that can move the sandbox *rate*, because the 680 clean
samples are the ones the sandbox is being invoked for; the 120
defects are the ones it is being invoked to convict.

Every exoneration idea worth trying is measured here, on all 800
samples, and each one is scored on both sides:

* how many *clean* samples it would clear (the saving), and
* how many *defective* samples it would also clear (the risk).

An exoneration rule that also clears a defect is not merely useless,
it is worse than useless: it destroys recall.  So the number that
matters is the saving at *zero* risk.

The ideas measured:

``constant_output``
    The program prints only literals.  Its output can be read off the
    source without running it.
``echo``
    The program prints its input unchanged.
``contains_expected``
    The expected output appears verbatim in the source -- the model
    hard-coded the answer.
``identical_code``
    Another sample in the same dataset carries the same code, so one
    execution of one of them settles both.
``straight_line``
    The program has no loop and no branch, so its output is a pure
    function of its input that a symbolic evaluator can compute.
"""

from __future__ import annotations

import argparse
import ast
import collections
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.data_utils import load_jsonl  # noqa: E402
from src.compare import stdout_matches  # noqa: E402


def _literals(tree: ast.AST) -> list[str] | None:
    """The strings the program prints, if it prints nothing else."""
    printed: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = None
        if isinstance(func, ast.Name):
            name = func.id
        elif isinstance(func, ast.Attribute):
            name = func.attr
        if name != "print":
            continue
        for arg in node.args:
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                printed.append(arg.value)
            elif isinstance(arg, ast.Constant) and isinstance(arg.value, (int, float)):
                printed.append(str(arg.value))
            else:
                return None
    return printed


def _is_echo(tree: ast.AST) -> bool:
    """Whether the program prints exactly what it reads."""
    printed = False
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
            if name == "print":
                printed = True
        if isinstance(node, ast.Call):
            func = node.func
            name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
            if name in ("read", "readline"):
                # A read whose result is printed directly.
                if isinstance(node.func, ast.Attribute):
                    return True
    return printed and any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in ("read", "readline")
        for node in ast.walk(tree)
    )


def _has_loop_or_branch(tree: ast.AST) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, (ast.For, ast.While, ast.If, ast.IfExp, ast.Try)):
            return True
    return False


def _straight_line(tree: ast.AST) -> bool:
    """No loop, no branch, and only arithmetic on the input."""
    if _has_loop_or_branch(tree):
        return False
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
            if name not in ("print", "int", "map", "list", "split", "str", "len"):
                return False
    return True


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dataset",
        type=Path,
        default=ROOT / "data" / "processed" / "realllm_subset.jsonl",
    )
    parser.add_argument(
        "--report", type=Path, default=ROOT / "results" / "exoneration_ceiling.json"
    )
    args = parser.parse_args()

    samples = load_jsonl(args.dataset)
    usable = [s for s in samples if (s.meta or {}).get("all_cases")]

    # Identical code across samples: one execution settles all of them.
    by_code: dict[str, list] = collections.defaultdict(list)
    for sample in usable:
        by_code[sample.code.strip()].append(sample)
    identical_groups = {k: v for k, v in by_code.items() if len(v) > 1}

    print(f"samples: {len(usable)}")
    print(f"identical-code groups: {len(identical_groups)} "
          f"(covering {sum(len(v) for v in identical_groups.values())} samples)")

    stats = {
        name: {"clean": 0, "defect": 0, "ids": []}
        for name in (
            "constant_output",
            "echo",
            "contains_expected",
            "identical_code",
            "straight_line",
        )
    }
    verified_identical: dict[str, bool] = {}

    for sample in usable:
        clean = not sample.is_hallucination
        code = sample.code
        try:
            tree = ast.parse(code)
            parsed = True
        except SyntaxError:
            tree = None
            parsed = False

        # constant_output: every print is a literal, and the literals
        # match the expected output.
        if parsed:
            literals = _literals(tree)
            if literals is not None and literals:
                expected = sample.meta["all_cases"][0][1]
                if stdout_matches("\n".join(literals) + "\n", expected):
                    key = "constant_output"
                    stats[key]["clean" if clean else "defect"] += 1
                    stats[key]["ids"].append(sample.id)

        # echo: prints the input unchanged.
        if parsed and _is_echo(tree):
            stdin, expected = sample.meta["all_cases"][0]
            if stdout_matches(stdin, expected):
                stats["echo"]["clean" if clean else "defect"] += 1
                stats["echo"]["ids"].append(sample.id)

        # contains_expected: the answer is written into the source.
        for stdin, expected in sample.meta["all_cases"]:
            if expected and expected.strip() and expected.strip() in code:
                stats["contains_expected"]["clean" if clean else "defect"] += 1
                stats["contains_expected"]["ids"].append(sample.id)
                break

        # straight_line: shape only, no verdict -- reported separately
        # because without a symbolic evaluator it exonerates nobody.
        if parsed and _straight_line(tree):
            stats["straight_line"]["clean" if clean else "defect"] += 1
            stats["straight_line"]["ids"].append(sample.id)

    # identical_code: a group whose members are byte-identical.  If any
    # member is clean, the whole group can be cleared after one run.
    for code, group in identical_groups.items():
        all_clean = all(not s.is_hallucination for s in group)
        for sample in group:
            stats["identical_code"]["clean" if not sample.is_hallucination else "defect"] += 1
            stats["identical_code"]["ids"].append(sample.id)
        verified_identical[code[:80]] = all_clean

    print(f"\n{'exoneration idea':22s} {'clears clean':>13s} {'also clears defect':>19s} {'risk':>8s}")
    for name, bucket in stats.items():
        risk = bucket["defect"] / max(1, bucket["clean"] + bucket["defect"])
        print(f"{name:22s} {bucket['clean']:13d} {bucket['defect']:19d} {risk:8.4f}")

    print("\nthe risky ones, in detail:")
    for name, bucket in stats.items():
        if not bucket["defect"]:
            continue
        print(f"  {name}: {bucket['defect']} defective samples would be wrongly cleared")
        for sid in bucket["ids"][:8]:
            print(f"    {sid}")

    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(
        json.dumps(
            {
                name: {
                    "clean": b["clean"],
                    "defect": b["defect"],
                    "ids": b["ids"][:100],
                }
                for name, b in stats.items()
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    print(f"\nreport written to {args.report}")


if __name__ == "__main__":
    main()
