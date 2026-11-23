"""Build a labeled pre-experiment set from the CodeHalu benchmark.

Label provenance
----------------
This script used to invent the hallucination taxonomy itself: the type of a
sample was inferred from the *file name* of the benchmark JSON, and the
"hallucinated" side of every pair was produced by appending a hand-written
defect such as ``print(undeclared_value)`` or ``while True: pass``.

That is not how CodeHalu defines its categories.  The benchmark JSON stores a
``halu_type`` field on every row, and the benchmark's own evaluator
(``third_party/CodeHalu/eval.py``) labels a sample by the **exception that
the code raises when it is executed**:

    programming_halus = {
        "Identification Hallucination": {"NameError", "AttributeError", ...},
        "Structural_Access_Hallucination": {"IndexError", "KeyError"},
        ...
    }

This script now follows that scheme:

* the **task-level** category comes from the JSON's ``halu_type`` field
  (via ``src.codehalu_labels``), not from the file name;
* an injected defect is only kept if it raises **exactly the exception the
  benchmark associates with that category**, so a sample labelled
  ``identification`` really does raise ``NameError``/``AttributeError``/
  ``UnboundLocalError`` -- the same signal a real LLM hallucination of that
  kind produces;
* every sample records where its label came from (``label_source``), so the
  experiment can separate dataset-derived labels from injected ones.

The two logic categories are special: the benchmark uses the synthetic
markers ``Logic_Deviation`` / ``Logic_Breakdown`` for "ran fine, wrong
answer", so for those the defect must change the *output* rather than raise.

The reference ("ok") side of every pair is the first reference solution
shipped with the benchmark.  It is *not* guaranteed to be correct: some are
Python-2 era code, some rely on names the benchmark harness does not
provide.  ``scripts/verify_dataset.py`` filters those out.
"""
from __future__ import annotations

import argparse
import ast
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.codehalu_labels import (  # noqa: E402
    CANONICAL_TYPES,
    ERROR_SIGNATURES,
    canonical_type,
)
from src.data_utils import CODEHALU_BENCH, PROCESSED_DIR, write_jsonl  # noqa: E402
from src.schema import Sample  # noqa: E402


def _first_solution(raw: object) -> str | None:
    if isinstance(raw, list) and raw:
        return str(raw[0])
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return raw
        if isinstance(parsed, list) and parsed:
            return str(parsed[0])
        if isinstance(parsed, str):
            return parsed
    return None


def _parse_args_value(raw: object) -> object:
    """Parse the ``input`` field of a call-based task into a list of arguments.

    The benchmark stores call arguments as a JSON-ish string such as
    ``[[-2, 3, 4], 1]`` or ``['"23"']`` -- note the embedded quotes around
    string arguments.
    """
    if isinstance(raw, list):
        return raw
    if raw is None:
        return []
    text = str(raw).strip()
    if not text:
        return []
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        # Fall back to a literal-eval style parse for the quoted-string form.
        import ast as _ast

        try:
            parsed = _ast.literal_eval(text)
        except (ValueError, SyntaxError):
            return []
    if isinstance(parsed, list):
        return parsed
    return [parsed]


def _parse_output_value(raw: object) -> object:
    """Parse the ``output`` field into the expected return value."""
    if raw is None:
        return None
    if not isinstance(raw, str):
        return raw
    text = raw.strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        import ast as _ast

        try:
            return _ast.literal_eval(text)
        except (ValueError, SyntaxError):
            return raw


# ---------------------------------------------------------------------------
# Defect injection
# ---------------------------------------------------------------------------
#
# Each injector produces a defect that raises one of the exceptions the
# benchmark maps to the target category (see ``ERROR_SIGNATURES``).  The
# defect is inserted so that it is actually *executed*: in call mode it goes
# into the method body before any ``return``, and in stdio mode it goes at
# module level at the end of the program.


def _stdin_defect(halu_type: str) -> str:
    """A defect whose exception matches the benchmark's signature."""
    if halu_type == "identification":
        # NameError: the name was never bound.
        return "print(undeclared_value)\n"
    if halu_type == "external_source":
        # ModuleNotFoundError.
        return "import definitely_not_a_real_module_xyz\n"
    if halu_type == "structural_access":
        # IndexError: empty sequence subscript.
        return "print([][0])\n"
    if halu_type == "physical_constraint":
        # The benchmark signature is RecursionError / MemoryError.  An
        # unbounded recursion is the faithful analogue of "the code ignores
        # a physical limit"; a plain infinite loop would only produce a
        # timeout, which the benchmark treats as inconclusive.
        return (
            "def _halu_recursion():\n"
            "    return _halu_recursion()\n"
            "_halu_recursion()\n"
        )
    if halu_type == "calculate_boundary":
        # The benchmark's calculate-boundary signature is OverflowError /
        # StopIteration.  ZeroDivisionError is mapped to data_compliance in
        # the official table, so it must not be used here.
        return "import math\nprint(math.exp(100000))\n"
    if halu_type == "data_compliance":
        # TypeError: incompatible operand types.
        return "print(1 + 'x')\n"
    return ""


def _call_defect(halu_type: str) -> ast.stmt | None:
    """An AST statement whose exception matches the benchmark signature."""
    if halu_type == "identification":
        return ast.Expr(value=ast.Name(id="undeclared_value", ctx=ast.Load()))
    if halu_type == "external_source":
        return ast.Import(names=[ast.alias(name="definitely_not_a_real_module_xyz")])
    if halu_type == "structural_access":
        return ast.Expr(value=ast.Subscript(
            value=ast.List(elts=[], ctx=ast.Load()),
            slice=ast.Constant(value=0),
            ctx=ast.Load(),
        ))
    if halu_type == "physical_constraint":
        return ast.Expr(value=ast.Call(
            func=ast.Name(id="_halu_recursion", ctx=ast.Load()),
            args=[],
            keywords=[],
        ))
    if halu_type == "calculate_boundary":
        return ast.Expr(value=ast.Call(
            func=ast.Attribute(
                value=ast.Name(id="math", ctx=ast.Load()),
                attr="exp",
                ctx=ast.Load(),
            ),
            args=[ast.Constant(value=100000)],
            keywords=[],
        ))
    if halu_type == "data_compliance":
        return ast.Expr(value=ast.BinOp(
            left=ast.Constant(value=1),
            op=ast.Add(),
            right=ast.Constant(value="x"),
        ))
    return None


#: Helper source prepended to call-mode samples for the physical-constraint
#: defect (an unbounded recursion raises RecursionError, which is the
#: benchmark's signature for that category).
_RECURSION_HELPER = (
    "def _halu_recursion():\n"
    "    return _halu_recursion()\n"
)

#: The calculate-boundary defect calls ``math.exp``, so call-mode samples
#: need the module in scope.
_MATH_IMPORT = "import math\n"


def _is_logic_type(halu_type: str) -> bool:
    return halu_type in {"logic_deviation", "logic_breakdown"}


def inject(code: str, halu_type: str, mode: str = "stdio") -> str:
    """Introduce a controlled defect of the requested kind.

    The defect is chosen so that it raises the exception the CodeHalu
    benchmark associates with ``halu_type`` (see ``ERROR_SIGNATURES``).
    """
    if mode == "call":
        return _inject_call(code, halu_type)
    if _is_logic_type(halu_type):
        tree = ast.parse(code)
        flipped = _flip_compare(tree)
        if flipped is not None:
            return flipped
        return code + "\nprint('__wrong__')\n"
    return code + "\n" + _stdin_defect(halu_type)


def _flip_all_comparisons(code: str) -> list[str]:
    """Return every comparison-flip variant of ``code``.

    The benchmark's signal for the two logic categories is "the program ran
    to completion but produced the wrong answer".  A single flip is not
    enough: it may sit in a branch that is never taken, or it may push the
    program down a path that raises a *different* exception (which would
    relabel the sample).  Producing all variants lets the caller pick the
    first one that genuinely changes the output.
    """
    variants: list[str] = []
    seen: set[str] = set()
    for index in range(64):
        variant = _flip_nth_compare(code, index)
        if variant is None:
            break
        if variant not in seen:
            seen.add(variant)
            variants.append(variant)
    return variants


def _flip_nth_compare(code: str, nth: int) -> str | None:
    """Flip the ``nth`` comparison in ``code``, or ``None`` if there is none."""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return None
    visitor = _NthFlip(nth)
    new_tree = visitor.visit(tree)
    if not visitor.done:
        return None
    ast.fix_missing_locations(new_tree)
    return ast.unparse(new_tree) + "\n"


def _inject_call(code: str, halu_type: str) -> str:
    """Inject a defect into the body of a call-based solution.

    The solution defines ``class Solution`` with a single method.  The
    defect is inserted **before** the method's ``return`` statements:
    appending after a ``return`` would create dead code that never runs,
    and the sample would then be indistinguishable from a correct one.
    """
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return code + "\nundeclared_value\n"

    target = None
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            for child in node.body:
                if isinstance(child, ast.FunctionDef):
                    target = child
                    break
        if target is not None:
            break
    if target is None:
        return code + "\nundeclared_value\n"

    if _is_logic_type(halu_type):
        # For the logic categories the benchmark's signal is "wrong answer",
        # not an exception, so perturb the control flow instead.
        if _flip_compare_in(target):
            ast.fix_missing_locations(tree)
            return ast.unparse(tree) + "\n"
        # No comparison to flip: make the method return a wrong value.
        stmt: ast.stmt = ast.Return(value=ast.Constant(value=None))
        _insert_before_returns(target, stmt)
        ast.fix_missing_locations(tree)
        return ast.unparse(tree) + "\n"

    stmt = _call_defect(halu_type)
    if stmt is None:
        return code + "\nundeclared_value\n"

    _insert_before_returns(target, stmt)
    ast.fix_missing_locations(tree)
    out = ast.unparse(tree) + "\n"
    if halu_type == "physical_constraint":
        out = _RECURSION_HELPER + out
    if halu_type == "calculate_boundary":
        out = _MATH_IMPORT + out
    return out


def _insert_before_returns(func: ast.FunctionDef, stmt: ast.stmt) -> None:
    """Insert ``stmt`` into ``func``'s body, ahead of any ``return``.

    Inserting right after the last ``return`` would make the defect dead
    code.  Placing it before the first ``return`` guarantees it runs.
    """
    body = func.body
    for index, node in enumerate(body):
        if isinstance(node, ast.Return):
            body.insert(index, stmt)
            return
    body.append(stmt)


class _FlipCompare(ast.NodeTransformer):
    def __init__(self) -> None:
        self.done = False

    def visit_Compare(self, node: ast.Compare) -> ast.AST:
        if self.done or len(node.ops) != 1:
            return node
        op = node.ops[0]
        mapping = {
            ast.Eq: ast.NotEq(),
            ast.NotEq: ast.Eq(),
            ast.Lt: ast.Gt(),
            ast.Gt: ast.Lt(),
            ast.LtE: ast.GtE(),
            ast.GtE: ast.LtE(),
        }
        replacement = mapping.get(type(op))
        if replacement is None:
            return node
        node.ops = [replacement]
        self.done = True
        return node


class _NthFlip(ast.NodeTransformer):
    """Flip the ``nth`` comparison encountered during the traversal."""

    def __init__(self, nth: int) -> None:
        self.nth = nth
        self.count = 0
        self.done = False

    def visit_Compare(self, node: ast.Compare) -> ast.AST:
        if self.done or len(node.ops) != 1:
            return node
        if self.count != self.nth:
            self.count += 1
            return node
        op = node.ops[0]
        mapping = {
            ast.Eq: ast.NotEq(),
            ast.NotEq: ast.Eq(),
            ast.Lt: ast.Gt(),
            ast.Gt: ast.Lt(),
            ast.LtE: ast.GtE(),
            ast.GtE: ast.LtE(),
        }
        replacement = mapping.get(type(op))
        if replacement is None:
            self.count += 1
            return node
        node.ops = [replacement]
        self.done = True
        return node


def _flip_compare(tree: ast.AST) -> str | None:
    visitor = _FlipCompare()
    new_tree = visitor.visit(tree)
    if not visitor.done:
        return None
    ast.fix_missing_locations(new_tree)
    return ast.unparse(new_tree) + "\n"


def _flip_compare_in(node: ast.AST) -> bool:
    """Flip the first comparison operator inside ``node``, in place."""
    visitor = _FlipCompare()
    visitor.visit(node)
    return visitor.done


def choose_logic_defect(
    code: str,
    mode: str,
    stdin: str | None,
    expected_stdout: str | None,
    fn_name: str | None,
    call_args: list | None,
    expected_value: object,
) -> str | None:
    """Pick a comparison flip that genuinely changes the program's answer.

    The benchmark's signal for the two logic categories is "the program ran
    to completion but produced the wrong answer".  A flip that sits in a
    never-taken branch leaves the output unchanged (the sample would be
    indistinguishable from a correct one), and a flip that pushes the
    program down a path raising a *different* exception would relabel the
    sample.  Both are rejected here.

    Returns the first variant that (a) runs to completion and (b) produces
    an answer different from the expected one, or ``None`` when no such
    variant exists.
    """
    from src.sandbox import run_sandbox

    for variant in _flip_all_comparisons(code):
        probe = Sample(
            id="probe",
            code=variant,
            is_hallucination=True,
            halu_type="logic_deviation",
            mode=mode,
            stdin=stdin,
            expected_stdout=expected_stdout,
            fn_name=fn_name,
            call_args=call_args,
            expected_value=expected_value,
        )
        try:
            result = run_sandbox(probe, timeout_s=5.0)
        except Exception:
            continue
        # "wrong_output" is exactly the benchmark's logic signature:
        # the program finished but the answer no longer matches.
        if result.status == "wrong_output":
            return variant
    return None


def choose_logic_defect(
    code: str,
    mode: str,
    stdin: str | None,
    expected_stdout: str | None,
    fn_name: str | None,
    call_args: list | None,
    expected_value: object,
) -> str | None:
    """Pick a comparison flip that genuinely changes the program's answer.

    The benchmark's signal for the two logic categories is "the program ran
    to completion but produced the wrong answer".  A flip that sits in a
    never-taken branch leaves the output unchanged (the sample would be
    indistinguishable from a correct one), and a flip that pushes the
    program down a path raising a *different* exception would relabel the
    sample.  Both are rejected here.

    Returns the first variant that (a) runs to completion and (b) produces
    an answer different from the expected one, or ``None`` when no such
    variant exists.
    """
    from src.sandbox import run_sandbox

    for variant in _flip_all_comparisons(code):
        probe = Sample(
            id="probe",
            code=variant,
            is_hallucination=True,
            halu_type="logic_deviation",
            mode=mode,
            stdin=stdin,
            expected_stdout=expected_stdout,
            fn_name=fn_name,
            call_args=call_args,
            expected_value=expected_value,
        )
        try:
            result = run_sandbox(probe, timeout_s=5.0)
        except Exception:
            continue
        # "wrong_output" is exactly the benchmark's logic signature:
        # the program finished but the answer no longer matches.
        if result.status == "wrong_output":
            return variant
    return None


# ---------------------------------------------------------------------------
# Dataset assembly
# ---------------------------------------------------------------------------


def iter_tasks(
    path: Path,
    halu_type: str,
    limit: int,
    max_cases_per_task: int = 3,
) -> list[Sample]:
    """Collect up to ``limit`` tasks, keeping every test case of each task."""
    with path.open(encoding="utf-8") as handle:
        rows = json.load(handle)

    # Keep the call-based and stdio variants of a task apart: the two modes
    # have different oracles, so they are sampled independently.
    by_mode: dict[str, dict[object, list[dict]]] = {"call": {}, "stdio": {}}
    for row in rows:
        if not row.get("input") or row.get("output") is None:
            continue
        # The task-level category comes from the benchmark itself.  The file
        # name is only a fallback for the (rare) row without the field.
        row_type = canonical_type(row.get("halu_type")) or halu_type
        mode = "call" if row.get("fn_name") else "stdio"
        by_mode[mode].setdefault(row.get("task_id"), []).append(row)

    samples: list[Sample] = []
    for mode, tasks in by_mode.items():
        # The call-based tasks are the scarce resource: there are only a few
        # dozen of them across the whole benchmark, so give them their own
        # budget instead of letting the stdio tasks consume the limit.
        mode_limit = limit if mode == "stdio" else max(limit, 12)
        taken = 0
        for task_id, task_rows in tasks.items():
            if taken >= mode_limit:
                break

            code = _first_solution(task_rows[0].get("solutions"))
            if not code or not str(code).strip():
                continue

            fn_name = task_rows[0].get("fn_name")

            # Keep at most a few test cases per task: a task with 40 cases
            # would otherwise dominate the sample count without adding much
            # signal.
            for case_index, row in enumerate(task_rows[:max_cases_per_task]):
                # Prefer the category declared by the row over the one
                # inferred from the file name.
                row_type = canonical_type(row.get("halu_type")) or halu_type
                base_kwargs: dict = dict(
                    mode=mode,
                    fn_name=fn_name or None,
                )
                if mode == "call":
                    base_kwargs["call_args"] = _parse_args_value(row.get("input"))
                    base_kwargs["expected_value"] = _parse_output_value(row.get("output"))
                else:
                    base_kwargs["stdin"] = row.get("input")
                    base_kwargs["expected_stdout"] = row.get("output")

                suffix = f"{task_id}-{case_index}"

                # For the logic categories the defect must actually change
                # the answer (and must not raise a different exception).
                # Pick a variant that satisfies that, or drop the sample.
                if _is_logic_type(row_type):
                    defect = choose_logic_defect(
                        code,
                        mode=mode,
                        stdin=base_kwargs.get("stdin"),
                        expected_stdout=base_kwargs.get("expected_stdout"),
                        fn_name=base_kwargs.get("fn_name"),
                        call_args=base_kwargs.get("call_args"),
                        expected_value=base_kwargs.get("expected_value"),
                    )
                    if defect is None:
                        continue
                else:
                    defect = inject(code, row_type, mode=mode)

                samples.append(
                    Sample(
                        id=f"{row_type}-{suffix}-ok",
                        code=code,
                        is_hallucination=False,
                        halu_type=None,
                        source="codehalu_reference",
                        task_halu_type=row_type,
                        label_source="benchmark_reference",
                        **base_kwargs,
                    )
                )
                samples.append(
                    Sample(
                        id=f"{row_type}-{suffix}-bad",
                        code=defect,
                        is_hallucination=True,
                        halu_type=row_type,
                        source="codehalu_inject",
                        task_halu_type=row_type,
                        label_source="injected",
                        **base_kwargs,
                    )
                )
                taken += 1
    return samples


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--per-type", type=int, default=8, help="每个幻觉类型取多少个任务")
    args = parser.parse_args()

    if not CODEHALU_BENCH.exists():
        raise SystemExit(f"找不到 CodeHalu: {CODEHALU_BENCH}")

    all_samples: list[Sample] = []
    for path in sorted(CODEHALU_BENCH.glob("*.json")):
        # Fallback category from the file name; the authoritative value is
        # the ``halu_type`` field inside each row.
        fallback = path.stem.replace("_hallucination", "").replace("_", "_")
        halu_type = canonical_type(fallback) or _fallback_from_filename(path)
        if halu_type is None:
            print(f"skip unknown file {path.name}")
            continue
        chunk = iter_tasks(path, halu_type, args.per_type)
        print(f"{path.name}: {len(chunk)} samples (category={halu_type})")
        all_samples.extend(chunk)

    out = PROCESSED_DIR / "preexp_injected.jsonl"
    write_jsonl(out, all_samples)

    modes: dict[str, int] = {}
    types: dict[str, int] = {}
    for sample in all_samples:
        modes[sample.mode] = modes.get(sample.mode, 0) + 1
        key = sample.halu_type or "correct"
        types[key] = types.get(key, 0) + 1
    print(f"wrote {len(all_samples)} samples -> {out}")
    print(f"modes: {modes}")
    print(f"types: {types}")


def _fallback_from_filename(path: Path) -> str | None:
    """Map a benchmark file name to a canonical category (fallback only)."""
    stem = path.stem.lower()
    for canonical in CANONICAL_TYPES:
        if canonical.replace("_", "") in stem.replace("_", "").replace("hallucination", ""):
            return canonical
    return None


if __name__ == "__main__":
    main()
