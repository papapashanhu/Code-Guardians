"""Consistency self-check: the middle tier of the reworked cascade.

Design
------
The static stage (``src/static_analyzer.py``) can only convict a sample
when the defect is visible in the *syntax*: a name that cannot resolve, a
module that is not installed, a syntax error.  On real model output that
covers only 13.6% of the defects, because 76.9% of them are logic
deviations -- code that runs, produces a plausible answer, and is wrong.

This module looks for the *shapes* that logic deviations tend to take.
It never convicts.  A finding here only says "this sample deserves more
verification budget than the average one", because every rule below
fires on correct code too:

* a parameter that is never read -- the constraint it carried was
  probably forgotten;
* branches that return different types -- one branch was probably not
  updated when the signature changed;
* a floor division on something that looks like a real number -- the
  author probably wanted a real division;
* a loop variable that is reassigned inside its own loop -- the
  iteration is probably not doing what it looks like it does;
* an unguarded read of the first element of a parameter -- the empty
  input is probably not handled;
* a branch that returns nothing where its sibling returns a value --
  the function probably returns ``None`` on one path.

Why this is allowed to be noisy
-------------------------------
Because it never convicts.  A false positive here costs sandbox budget,
not accuracy: the sample is verified with more test cases than it would
otherwise need, and the verdict still comes from the execution.  That
is the whole point of putting a routing-only tier between the static
ulcor and the sandbox -- the static tier's false positives were what
made the cascade *worse* than pure dynamic execution in the earlier
version of this work (see HANDOVER section 11.6), and a routing tier
cannot repeat that mistake.
"""
from __future__ import annotations

import ast
import time
from dataclasses import dataclass, field
from typing import Iterable

#: Names whose presence suggests the value is a real number rather than a
#: count.  Floor division on such a value is almost always a mistake.
_REAL_WORDS = (
    "float",
    "avg",
    "average",
    "mean",
    "median",
    "rate",
    "ratio",
    "percent",
    "ratio",
    "price",
    "cost",
    "weight",
    "duration",
    "seconds",
    "score",
    "value",
    "amount",
    "sum",
    "total",
)

#: Methods that pop from a container, i.e. need a non-empty container.
_POP_METHODS = {"pop", "popitem"}


@dataclass
class ConsistencyFinding:
    rule: str
    score: float
    line: int
    message: str


@dataclass
class ConsistencyResult:
    findings: list[ConsistencyFinding] = field(default_factory=list)
    routing_score: float = 0.0
    elapsed_ms: float = 0.0

    @property
    def suspicious(self) -> bool:
        return self.routing_score > 0.0


def _noisy_or(scores: Iterable[float]) -> float:
    """Combine independent signals without letting one dominate."""
    product = 1.0
    for score in scores:
        product *= 1.0 - min(max(score, 0.0), 0.99)
    return 1.0 - product


class _ConsistencyVisitor(ast.NodeVisitor):
    """Collects the consistency findings."""

    def __init__(self) -> None:
        self.unused_parameters: list[tuple[str, int]] = []
        self.mixed_returns: list[tuple[str, int]] = []
        self.mixed_branch_types: list[int] = []
        self.floor_division: list[int] = []
        self.loop_var_mutated: list[int] = []
        self.unguarded_empty_access: list[int] = []
        self.fallthrough_return: list[tuple[str, int]] = []
        # Names read by the function currently being visited.
        self._params_of: dict[str, set[str]] = {}
        self._read_names: set[str] = set()

    # -- function bodies -------------------------------------------------

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visit_function(node)

    visit_AsyncFunctionDef = visit_FunctionDef

    def _visit_function(self, node) -> None:
        previous_params = self._params_of
        previous_reads = self._read_names
        self._params_of = {node.name: self._parameter_names(node)}
        self._read_names = set()

        # The body is analysed with the parameter set and the reads reset,
        # so a nested function does not inherit the outer function's data.
        for statement in node.body:
            self.visit(statement)

        self._check_unused_parameters(node)
        self._check_return_consistency(node)

        self._params_of = previous_params
        self._read_names = previous_reads

    def _parameter_names(self, node) -> set[str]:
        args = node.args
        names: set[str] = set()
        for group in (
            args.posonlyargs,
            args.args,
            args.kwonlyargs,
        ):
            for arg in group:
                if arg.arg not in ("self", "cls"):
                    names.add(arg.arg)
        if args.vararg is not None:
            names.add(args.vararg.arg)
        if args.kwarg is not None:
            names.add(args.kwarg.arg)
        return names

    def _check_unused_parameters(self, node) -> None:
        params = self._params_of.get(node.name, set())
        if not params:
            return
        used = {
            child.id
            for child in ast.walk(node)
            if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Load)
        }
        for name in sorted(params - used):
            self.unused_parameters.append((name, node.lineno))

    def _check_return_consistency(self, node) -> None:
        returns = [
            child
            for child in ast.walk(node)
            if isinstance(child, ast.Return)
        ]
        # Returns that carry a value and returns that do not.
        with_value = [r for r in returns if r.value is not None]
        without_value = [r for r in returns if r.value is None]
        if with_value and without_value:
            self.mixed_returns.append((node.name, node.lineno))

        # A function whose last statement is not a return can fall off its
        # end and hand back ``None``.  That is only interesting when some
        # other branch does return a value.
        if with_value and node.body:
            last = node.body[-1]
            if not isinstance(last, ast.Return):
                self.fallthrough_return.append((node.name, node.lineno))

        # Branches of the same ``if`` that return different builtin types.
        for child in ast.walk(node):
            if not isinstance(child, ast.If):
                continue
            types = set()
            for branch in (child.body, child.orelse):
                for sub in ast.walk(ast.Module(body=branch, type_ignores=[])):
                    if isinstance(sub, ast.Return) and sub.value is not None:
                        types.add(type(sub.value).__name__)
            if len(types) > 1:
                self.mixed_branch_types.append(child.lineno)

    # -- expressions -----------------------------------------------------

    def visit_BinOp(self, node: ast.BinOp) -> None:
        if isinstance(node.op, ast.FloorDiv):
            if self._looks_real(node.left) or self._looks_real(node.right):
                self.floor_division.append(node.lineno)
        self.generic_visit(node)

    def _looks_real(self, node: ast.AST) -> bool:
        if isinstance(node, ast.Constant) and isinstance(node.value, float):
            return True
        if isinstance(node, ast.Name):
            lowered = node.id.lower()
            return any(word in lowered for word in _REAL_WORDS)
        if isinstance(node, ast.Attribute):
            lowered = node.attr.lower()
            return any(word in lowered for word in _REAL_WORDS)
        return False

    def visit_For(self, node: ast.For) -> None:
        targets = {
            child.id
            for child in ast.walk(node.target)
            if isinstance(child, ast.Name)
        }
        for statement in node.body:
            for child in ast.walk(statement):
                if (
                    isinstance(child, ast.Name)
                    and isinstance(child.ctx, ast.Store)
                    and child.id in targets
                ):
                    self.loop_var_mutated.append(node.lineno)
                    break
        self.generic_visit(node)

    visit_AsyncFor = visit_For

    def visit_Index(self, node) -> None:  # pragma: no cover - py<3.9
        self.generic_visit(node)

    def visit_Subscript(self, node: ast.Subscript) -> None:
        # A read of the first element of a parameter, with no guard.
        if isinstance(node.value, ast.Name):
            if isinstance(node.slice, ast.Constant) and node.slice.value in (0, -1):
                self._maybe_unguarded(node.value)
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        func = node.func
        if (
            isinstance(func, ast.Attribute)
            and func.attr in _POP_METHODS
            and isinstance(func.value, ast.Name)
        ):
            self._maybe_unguarded(func.value)
        self.generic_visit(node)

    def _maybe_unguarded(self, name_node: ast.Name) -> None:
        """Record a read of a container that may well be empty."""
        name = name_node.id
        for line, func_name, params, guarded in self._function_contexts:
            if name in params and not guarded:
                self.unguarded_empty_access.append(name_node.lineno)
                return

    # -- context tracking ------------------------------------------------

    _function_contexts: list[tuple[int, str, set[str], bool]] = []


def _guard_present(node) -> bool:
    """Whether the function guards against an empty container.

    A guard is an ``if`` whose test mentions emptiness -- ``not x``,
    ``len(x) == 0``, ``x == []`` -- anywhere in the function body.
    """
    for child in ast.walk(node):
        if isinstance(child, ast.If):
            test = ast.dump(child.test)
            if "not" in test or "len" in test or "0" in test:
                return True
        if isinstance(child, ast.Call):
            func = child.func
            if isinstance(func, ast.Name) and func.id in {"any", "all"}:
                return True
    return False


def _function_contexts(tree: ast.AST) -> list[tuple[int, str, set[str], bool]]:
    contexts: list[tuple[int, str, set[str], bool]] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        args = node.args
        params: set[str] = set()
        for group in (args.posonlyargs, args.args, args.kwonlyargs):
            for arg in group:
                if arg.arg not in ("self", "cls"):
                    params.add(arg.arg)
        contexts.append((node.lineno, node.name, params, _guard_present(node)))
    return contexts


def analyze_consistency(code: str) -> ConsistencyResult:
    """Look for the shapes that logic deviations tend to take."""
    started = time.perf_counter()
    findings: list[ConsistencyFinding] = []

    try:
        tree = ast.parse(code)
    except SyntaxError:
        # A syntax error is the static stage's business, not this tier's.
        return ConsistencyResult(elapsed_ms=(time.perf_counter() - started) * 1000)

    visitor = _ConsistencyVisitor()
    visitor._function_contexts = _function_contexts(tree)
    visitor.visit(tree)

    for name, line in visitor.unused_parameters:
        findings.append(
            ConsistencyFinding(
                rule="unused_parameter",
                score=0.30,
                line=line,
                message=f"参数 {name} 在函数体内从未被读取，约束可能未处理",
            )
        )

    for name, line in visitor.mixed_returns:
        findings.append(
            ConsistencyFinding(
                rule="mixed_return",
                score=0.35,
                line=line,
                message=f"函数 {name} 有的分支返回值、有的分支隐式返回 None",
            )
        )

    for name, line in visitor.fallthrough_return:
        findings.append(
            ConsistencyFinding(
                rule="fallthrough_return",
                score=0.25,
                line=line,
                message=f"函数 {name} 的末尾不是 return，可能落到 None",
            )
        )

    for line in visitor.mixed_branch_types:
        findings.append(
            ConsistencyFinding(
                rule="mixed_branch_type",
                score=0.35,
                line=line,
                message="同一 if 的不同分支返回了不同类型的值",
            )
        )

    for line in visitor.floor_division:
        findings.append(
            ConsistencyFinding(
                rule="floor_division_on_real",
                score=0.30,
                line=line,
                message="对看起来是实数的值使用整除 //，作者可能想要真除法",
            )
        )

    for line in visitor.loop_var_mutated:
        findings.append(
            ConsistencyFinding(
                rule="loop_var_mutated",
                score=0.30,
                line=line,
                message="循环变量在循环体内被重新赋值",
            )
        )

    for line in visitor.unguarded_empty_access:
        findings.append(
            ConsistencyFinding(
                rule="unguarded_empty_access",
                score=0.35,
                line=line,
                message="读取参数的首元素/弹出元素，但没有空输入的守卫",
            )
        )

    routing = _noisy_or(f.score for f in findings)
    return ConsistencyResult(
        findings=findings,
        routing_score=routing,
        elapsed_ms=(time.perf_counter() - started) * 1000,
    )
