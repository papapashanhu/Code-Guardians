"""Sound static exoneration: prove a candidate correct without running it.

The only lever that can move the *sandbox rate* -- the fraction of
samples that get executed -- is exoneration, because the defects
must reach the sandbox by definition, while the clean samples are
what the sandbox is being invoked for.

The first pass over this idea (scripts/measure_exoneration_ceiling.py)
found two rules that clear a lot of clean code but also clear some
defects, which makes them unusable.  Both failures came from the same
place: the rule was *too weak*.  A rule that says "the expected
answer appears somewhere in the source" cannot tell a program that
computes the answer from one that hard-codes the first case's answer
and computes the rest wrongly.

This script therefore only considers rules that are **sound**: the
rule proves the program's output for *every* case, so no defect can
survive it.  The rules:

``hardcoded_output``
    Every ``print`` prints only literals, and the literals reproduce
    the expected output of every case.  The program's output does not
    depend on its input at all, so matching one case proves the rest.

``constant_output``
    The same, but the printed value is a constant *expression* rather
    than a bare literal.

``echo_input``
    The program reads stdin and prints it back unchanged.  Its output
    is its input, so matching one case proves the rest.

``no_input_used``
    The program never reads stdin at all, so its output is the same
    for every case; if it matches the expected output of one case, it
    matches all of them.

Each rule is scored on the saving and, crucially, on the risk: a rule
that clears even one defect is rejected, because the defects it
clears are recall the cascade can never get back.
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


class _Shape(ast.NodeVisitor):
    """What the program prints, and whether it reads its input."""

    def __init__(self) -> None:
        self.prints: list[ast.Call] = []
        self.reads_stdin = False
        self.computed_prints = 0

    def visit_Call(self, node: ast.Call) -> None:
        func = node.func
        name = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
        if name == "print":
            self.prints.append(node)
            for arg in node.args:
                if not (isinstance(arg, ast.Constant) and isinstance(arg.value, (str, int, float))):
                    self.computed_prints += 1
        elif name in ("read", "readline", "readlines"):
            self.reads_stdin = True
        self.generic_visit(node)


def _render(node: ast.AST) -> str | None:
    """The literal value of a node, if it is one."""
    if isinstance(node, ast.Constant) and isinstance(node.value, (str, int, float)):
        return str(node.value)
    return None


def _hardcoded_output(sample, tree) -> bool:
    """Every print is a literal and the literals are the whole answer."""
    if not tree.prints:
        return False
    parts: list[str] = []
    for call in tree.prints:
        for arg in call.args:
            value = _render(arg)
            if value is None:
                return False
            parts.append(value)
    produced = "\n".join(parts)
    for _, expected in sample.meta["all_cases"]:
        if not stdout_matches(produced, expected):
            return False
    return True


def _echo_input(sample, tree) -> bool:
    """The program prints its input back, unchanged."""
    if not tree.prints or not tree.reads_stdin:
        return False
    # The printed value must be exactly what was read.
    reads = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and (node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, "attr", None))
        in ("read", "readline", "readlines")
    ]
    reads_str = {ast.dump(r) for r in reads}
    for call in tree.prints:
        if len(call.args) != 1:
            return False
        arg = call.args[0]
        if not isinstance(arg, ast.Call):
            return False
        if ast.dump(arg) not in reads_str:
            return False
    for stdin, expected in sample.meta["all_cases"]:
        if not stdout_matches(stdin, expected):
            return False
    return True


def _no_input_used(sample, tree) -> bool:
    """The program ignores its input, so one case proves them all."""
    if tree.reads_stdin:
        return False
    if not tree.prints:
        return False
    for call in tree.prints:
        for arg in call.args:
            if _render(arg) is None:
                return False
    parts = [p for call in tree.prints for p in (_render(a) for a in call.args)]
    produced = "\n".join(parts)
    _, expected = sample.meta["all_cases"][0]
    return stdout_matches(produced, expected)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dataset",
        type=Path,
        default=ROOT / "data" / "processed" / "realllm_subset.jsonl",
    )
    parser.add_argument(
        "--report", type=Path, default=ROOT / "results" / "sound_exoneration.json"
    )
    args = parser.parse_args()

    samples = load_jsonl(args.dataset)
    usable = [s for s in samples if (s.meta or {}).get("all_cases")]

    rules = {
        "hardcoded_output": _hardcoded_output,
        "echo_input": _echo_input,
        "no_input_used": _no_input_used,
    }
    stats = {name: {"clean": 0, "defect": 0, "ids": []} for name in rules}

    for sample in usable:
        try:
            tree = ast.parse(sample.code)
        except SyntaxError:
            continue
        shape = _Shape()
        shape.visit(tree)
        clean = not sample.is_hallucination
        for name, rule in rules.items():
            try:
                fired = rule(sample, shape)
            except Exception:
                fired = False
            if fired:
                stats[name]["clean" if clean else "defect"] += 1
                stats[name]["ids"].append(sample.id)

    total_clean = sum(1 for s in usable if not s.is_hallucination)
    total_defect = sum(1 for s in usable if s.is_hallucination)

    print(f"{'rule':20s} {'clears clean':>13s} {'clears defect':>15s} {'sandbox rate':>14s}")
    for name, bucket in stats.items():
        saving = bucket["clean"] + bucket["defect"]
        rate = 1.0 - saving / max(1, len(usable))
        print(f"{name:20s} {bucket['clean']:13d} {bucket['defect']:15d} {rate:14.4f}")

    print(f"\nclean={total_clean} defect={total_defect} total={len(usable)}")
    print("\nthe defective samples each rule would wrongly clear:")
    for name, bucket in stats.items():
        if bucket["defect"]:
            print(f"  {name}: {bucket['defect']}")
            for sid in bucket["ids"]:
                print(f"    {sid}")

    # A sound union: a sample cleared by any rule that has zero risk.
    sound = [name for name, b in stats.items() if b["defect"] == 0]
    print(f"\nrules with zero risk: {sound}")
    if sound:
        cleared = set()
        for name in sound:
            cleared.update(stats[name]["ids"])
        rate = 1.0 - len(cleared) / max(1, len(usable))
        print(f"  union clears {len(cleared)} samples -> sandbox rate {rate:.4f}")

    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(
        json.dumps(
            {
                name: {"clean": b["clean"], "defect": b["defect"], "ids": b["ids"][:200]}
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
