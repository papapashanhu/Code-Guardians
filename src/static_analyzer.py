"""Static analysis stage of the cascade.

Design notes
------------
Two kinds of signals are produced:

* **decisive** findings -- the construct is provably wrong (syntax error, a
  name that can never resolve, an import whose module is not installed,
  division by a literal zero, indexing an empty literal).  These can by
  themselves convict a sample.
* **uncertain** findings -- the construct is suspicious but legal in some
  context (a third-party import, ``open()`` without ``with``, a
  ``while True`` without ``break``).  These only justify spending sandbox
  budget.

The distinction matters because the cascade experiment measures how static
and dynamic effort should be split.  Treating every signal as a conviction
inflates the false-positive rate of the static stage and makes the
static/dynamic trade-off curve meaningless.

Name resolution uses :mod:`symtable` instead of a hand-written scope
visitor: the compiler already knows about comprehension targets, ``match``
captures, ``global``/``nonlocal`` declarations and nested closures, and
getting those wrong produced ~34% false positives on the CodeHalu reference
solutions.
"""
from __future__ import annotations

import ast
import builtins
import importlib
import importlib.util
import symtable
import time
from typing import Iterable

from src.schema import Finding, StaticResult

BUILTIN_NAMES = set(dir(builtins)) | {"__name__", "__file__", "__package__", "self", "cls"}

#: Names that a judge harness typically provides.  LeetCode-style
#: harnesses run a solution with ``from typing import List, Optional`` and
#: friends already in scope, so a solution that annotates with
#: ``List[int]`` without importing it works perfectly.
TYPING_NAMES = {
    "List",
    "Dict",
    "Set",
    "Tuple",
    "Optional",
    "Union",
    "Any",
    "Callable",
    "Iterable",
    "Iterator",
    "Sequence",
    "Mapping",
    "Deque",
    "DefaultDict",
    "Counter",
    "TypeVar",
    "Generic",
    "Type",
    "ClassVar",
    "Final",
    "Literal",
    "NoReturn",
    "Awaitable",
    "Coroutine",
    "AsyncIterator",
    "Generator",
    "ListNode",
    "TreeNode",
    "Node",
}

SEVERITY_DECISIVE = "decisive"
SEVERITY_UNCERTAIN = "uncertain"

# Scores are calibrated so that a single decisive finding always lands above
# DECISIVE_FLOOR (0.80) and a single uncertain finding always stays below
# UNCERTAIN_CEILING (0.60).  The cascade uses those two numbers to decide
# whether to convict outright or to hand the sample to the sandbox.
DECISIVE_FLOOR = 0.80
UNCERTAIN_CEILING = 0.60


def _noisy_or(scores: Iterable[float]) -> float:
    """Combine independent uncertain signals without letting one dominate."""
    product = 1.0
    for score in scores:
        product *= 1.0 - min(max(score, 0.0), 0.99)
    return 1.0 - product


class _RuleVisitor(ast.NodeVisitor):
    """Collects the non-name-based findings."""

    def __init__(self) -> None:
        self.opens_without_with: list[int] = []
        self.infinite_loops: list[int] = []
        self.literal_index_errors: list[int] = []
        self.div_zero: list[int] = []
        self.mutable_defaults: list[int] = []
        self.bare_excepts: list[int] = []
        # A call whose result is bound to a literal that overflows the type
        # (e.g. ``math.exp(100000)`` -> OverflowError).  This is the
        # calculate-boundary signature the CodeHalu benchmark uses.
        self.overflow_risks: list[int] = []
        # A function that calls itself unconditionally -> unbounded
        # recursion -> RecursionError, the physical-constraint signature.
        self.unbounded_recursions: list[int] = []
        self._in_with_open = 0

    def visit_Call(self, node: ast.Call) -> None:
        if _is_open_call(node) and self._in_with_open == 0:
            self.opens_without_with.append(node.lineno)
        # ``math.exp(100000)`` and friends -- a literal that overflows the
        # float type.  The benchmark treats OverflowError as the
        # calculate-boundary signature.
        if _is_math_overflow_call(node):
            self.overflow_risks.append(node.lineno)
        self.generic_visit(node)

    def visit_With(self, node: ast.With) -> None:
        for item in node.items:
            if _is_open_call(item.context_expr):
                self._in_with_open += 1
        self.generic_visit(node)
        for item in node.items:
            if _is_open_call(item.context_expr):
                self._in_with_open -= 1

    visit_AsyncWith = visit_With

    def visit_While(self, node: ast.While) -> None:
        if _is_literal_true(node.test) and not _has_break(node):
            self.infinite_loops.append(node.lineno)
        self.generic_visit(node)

    def visit_Subscript(self, node: ast.Subscript) -> None:
        if isinstance(node.value, ast.List) and not node.value.elts:
            self.literal_index_errors.append(node.lineno)
        self.generic_visit(node)

    def visit_BinOp(self, node: ast.BinOp) -> None:
        if isinstance(node.op, (ast.Div, ast.FloorDiv, ast.Mod)):
            if isinstance(node.right, ast.Constant) and node.right.value == 0:
                self.div_zero.append(node.lineno)
        self.generic_visit(node)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        for default in node.args.defaults + [d for d in node.args.kw_defaults if d]:
            if isinstance(default, (ast.List, ast.Dict, ast.Set)):
                self.mutable_defaults.append(node.lineno)
                break
        # A function that calls itself with no base case recurses until
        # the interpreter gives up -> RecursionError, the benchmark's
        # physical-constraint signature.
        if _has_unconditional_self_call(node):
            self.unbounded_recursions.append(node.lineno)
        self.generic_visit(node)

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        if node.type is None:
            self.bare_excepts.append(node.lineno)
        self.generic_visit(node)


def _is_math_overflow_call(node: ast.AST) -> bool:
    """``math.exp(100000)`` and friends -- a literal that overflows."""
    if not isinstance(node, ast.Call):
        return False
    func = node.func
    if not (
        isinstance(func, ast.Attribute)
        and isinstance(func.value, ast.Name)
        and func.value.id == "math"
        and func.attr in {"exp", "exp2", "factorial"}
    ):
        return False
    for arg in node.args:
        if isinstance(arg, ast.Constant) and isinstance(arg.value, (int, float)):
            if abs(arg.value) >= 1000:
                return True
    return False


def _has_unconditional_self_call(func: ast.FunctionDef) -> bool:
    """Whether ``func`` calls itself before any guard can stop it.

    Only the unambiguous shape is reported: the self-call sits directly in
    the function body and no guard stands in front of it.  Such a function
    reaches the recursive call on its first invocation with no way out, so
    the recursion is unbounded.

    Everything that could bound the recursion is treated as a guard:

    * an ``if`` / ``return`` / ``raise`` in front of the call -- a base case;
    * a ``for`` / ``while`` around the call -- the loop bounds it;
    * a ``try`` around the call -- the handler may stop it.

    A self-call nested in any of those has a way out, so it is not
    reported.  The rule is deliberately conservative: because an unbounded
    recursion is a *decisive* finding, a false positive here convicts a
    correct program without ever running it.

    Even so the finding is only *routing* (uncertain), not decisive: a
    recursive function's termination often depends on the shape of the
    data it walks.  The classic case is a depth-first search over a tree::

        def dfs(v, p=-1):
            c = [dfs(child, v) for child in g.get(v, set()) - {p}]

    The recursion is bounded -- the graph is a tree and ``- {p}`` excludes
    the parent -- but no *syntactic* guard says so, because the bound is
    in the data.  On real model output such code is common, and convicting
    it would misjudge correct programs.  The sandbox settles the question
    by running it.
    """
    def _contains_self_call(node: ast.AST) -> bool:
        for child in ast.walk(node):
            if isinstance(child, ast.Call) and isinstance(child.func, ast.Name):
                if child.func.id == func.name:
                    return True
        return False

    for statement in func.body:
        # A guard in front of the call stops the recursion.
        if isinstance(statement, (ast.If, ast.Return, ast.Raise)):
            return False
        # A loop around the call bounds it.
        if isinstance(statement, (ast.For, ast.While, ast.Try, ast.With)):
            continue
        if _contains_self_call(statement):
            return True
    return False


def _is_open_call(node: ast.AST) -> bool:
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "open"


def _is_literal_true(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and node.value is True


def _has_break(node: ast.AST) -> bool:
    return any(isinstance(child, ast.Break) for child in ast.walk(node))


def _module_available(root: str) -> bool:
    """True when the root module can actually be imported in this environment.

    ``find_spec`` is used instead of a hard-coded allow/deny list: the earlier
    ``FAKE_MODULE_HINTS`` table was inverted (it *excluded* numpy/pandas from
    the unknown-import check while flagging made-up names), which hid exactly
    the ``external_source`` hallucinations the classifier is meant to catch.
    """
    if root in sys_stdlib_names():
        return True
    try:
        return importlib.util.find_spec(root) is not None
    except (ImportError, AttributeError, ValueError):
        return False


def sys_stdlib_names() -> set[str]:
    global _STDLIB_NAMES
    if _STDLIB_NAMES is None:
        names = set(getattr(__import__("sys"), "stdlib_module_names", ()))
        _STDLIB_NAMES = names
    return _STDLIB_NAMES


_STDLIB_NAMES: set[str] | None = None


def _collect_star_import_names(tree: ast.AST) -> set[str]:
    """Names made visible by ``from x import *``."""
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.level == 0 and any(alias.name == "*" for alias in node.names):
                root = (node.module or "").split(".")[0]
                if not root:
                    continue
                try:
                    module = importlib.import_module(root)
                except Exception:
                    continue
                names.update(getattr(module, "__all__", None) or dir(module))
    return names


def _module_level_defined(table: symtable.SymbolTable) -> set[str]:
    """Names bound at module level (assignment, import, def, class, capture)."""
    defined: set[str] = set()
    for sym in table.get_symbols():
        if sym.is_assigned() or sym.is_namespace() or sym.is_imported():
            defined.add(sym.get_name())
    return defined


def _class_names(tree: ast.AST) -> set[str]:
    """Names of the classes defined in the module.

    A class is bound at module level, so its name resolves.  The
    interesting case is a class referenced through ``object.__new__``::

        class SortedKeyList(SortedList):
            ...

        def __new__(cls, ...):
            return object.__new__(SortedKeyList)

    The name is written as an ordinary load, but it is defined right
    there in the module.
    """
    return {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, (ast.ClassDef, ast.AsyncFunctionDef))
    }


def _names_assigned_anywhere(table: symtable.SymbolTable) -> set[str]:
    """Every name that is assigned in *some* scope of the module.

    A name that is only read inside a function but assigned in another
    function is a scope bug that only bites if the reader is called::

        def main():
            n = int(input())

        def helper():
            return [int(input()) for i in range(n)]

    ``helper`` is never called, so the program runs perfectly.  A static
    analyser that convicts it would misjudge correct code, and on real
    model output such unused helpers are common.  Names assigned anywhere
    are therefore not reported as undefined; the sandbox still catches
    the cases where the function *is* called.
    """
    assigned: set[str] = set()

    def walk(current: symtable.SymbolTable) -> None:
        for sym in current.get_symbols():
            if sym.is_assigned():
                assigned.add(sym.get_name())
        for child in current.get_children():
            walk(child)

    walk(table)
    return assigned


def _annotation_only_names(tree: ast.AST) -> set[str]:
    """Names that are only ever used inside a type annotation.

    A solution written for a LeetCode-style judge annotates like this::

        class Solution:
            def largestSumAfterKNegations(self, A: List[int], K: int) -> int:

    ``List`` is not imported, but the judge's harness has
    ``from typing import List`` in scope, so the solution runs perfectly.
    Whether an annotation resolves depends on the environment, not on
    the solution, so a name used only in annotations is not a defect.

    The distinction is by *node*, not by line: ``List[int]()`` on the
    same line as an annotation is a call, not an annotation.
    """
    annotation_nodes: set[int] = set()
    code_nodes: set[int] = set()

    def mark(node: ast.AST, annotation: bool) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.Name):
                (annotation_nodes if annotation else code_nodes).add(id(child))
                continue
            mark(child, annotation)

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            annotations = [node.returns]
            args = node.args
            annotations.extend(args.posonlyargs)
            annotations.extend(args.args)
            annotations.extend(args.kwonlyargs)
            if args.vararg is not None:
                annotations.append(args.vararg)
            if args.kwarg is not None:
                annotations.append(args.kwarg)
            for annotation in annotations:
                if annotation is None:
                    continue
                mark(annotation, True)
        elif isinstance(node, ast.AnnAssign):
            if node.annotation is not None:
                mark(node.annotation, True)

    # Everything else that is read at runtime.
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            if id(node) not in annotation_nodes:
                code_nodes.add(id(node))

    # A name is annotation-only when *every* occurrence of it is inside an
    # annotation.  One occurrence in real code is enough to make the name
    # a genuine runtime lookup.
    used_in_code: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and id(node) in code_nodes:
            used_in_code.add(node.id)

    annotation_only: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and id(node) in annotation_nodes:
            annotation_only.add(node.id)

    return annotation_only - used_in_code


def _conditional_branch_lines(tree: ast.AST) -> set[int]:
    """Line numbers of statements that sit inside a conditional branch.

    A name read only inside a branch the program may never take cannot
    raise at runtime.  Model-written code relies on this constantly::

        py2 = round(0.5)
        if py2:
            range = xrange

    ``xrange`` does not exist in Python 3, but the branch is dead, so
    the program runs perfectly.  Convicting it would misjudge correct
    code, and on real model output such shims are common.

    Only a name read on *every* path is reported.  The check is
    deliberately narrow: a name read at module level, outside every
    branch, is a global lookup that really can fail.
    """
    conditional: set[int] = set()

    def walk(node: ast.AST) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.If):
                # Both branches are conditional.
                for sub in ast.walk(child):
                    if isinstance(sub, ast.stmt):
                        conditional.add(sub.lineno)
            elif isinstance(child, ast.Try):
                # The body is guarded by the handlers.
                for statement in child.body:
                    for sub in ast.walk(statement):
                        if isinstance(sub, ast.stmt):
                            conditional.add(sub.lineno)
            elif isinstance(child, (ast.For, ast.While, ast.With)):
                # The body may run zero times.
                for sub in ast.walk(child):
                    if isinstance(sub, ast.stmt):
                        conditional.add(sub.lineno)
            walk(child)

    walk(tree)
    return conditional


def _guarded_import_lines(tree: ast.AST) -> set[int]:
    """Line numbers of imports that are not guaranteed to run.

    A model-written solution guards an optional dependency like this::

        try:
            from tqdm import tqdm
        except:
            def tqdm(iterable):
                return iterable

    The code runs fine whether or not the module is installed, so the
    missing module is not a defect.  Reporting it as one would misjudge
    correct code, and on real model output it is a common pattern.

    The same holds for an import inside a conditional block::

        if py2:
            from future_builtins import ascii, filter, hex

    That is a Python-2 compatibility shim: on Python 3 the branch is
    never taken and the missing module is irrelevant.

    Only an import at module level, outside every branch, is guaranteed to
    run -- so only such an import can convict the sample.
    """
    conditional: set[int] = set()

    def walk(node: ast.AST) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.If):
                # Both branches are conditional.
                for sub in ast.walk(child):
                    if isinstance(sub, (ast.Import, ast.ImportFrom)):
                        conditional.add(sub.lineno)
            elif isinstance(child, ast.Try):
                # The body is guarded by the handlers; the handlers
                # themselves and the else/finally blocks always run, so
                # their imports are not conditional.
                for statement in child.body:
                    for sub in ast.walk(statement):
                        if isinstance(sub, (ast.Import, ast.ImportFrom)):
                            conditional.add(sub.lineno)
            elif isinstance(child, (ast.For, ast.While, ast.With)):
                # The body may run zero times.
                for sub in ast.walk(child):
                    if isinstance(sub, (ast.Import, ast.ImportFrom)):
                        conditional.add(sub.lineno)
            walk(child)

    walk(tree)
    return conditional


def _never_called_function_lines(tree: ast.AST) -> set[int]:
    """Line numbers of statements inside functions that are never called.

    A model-written solution often carries a helper that is never invoked::

        def main():
            n = int(input())
            print(n)

        def helper():
            return [int(input()) for i in range(n)]

    ``helper`` is never called, so the undefined ``n`` inside it can never
    raise.  Convicting it would misjudge correct code; on real model
    output such unused helpers are common.

    The check is deliberately narrow.  It only applies when the module
    clearly does something else -- there is top-level executable code
    beside the helper.  A module whose *only* content is a single
    function is left alone: that function is the subject of the task, and
    the sandbox would run it directly, so an undefined name inside it is
    a real defect.
    """
    # Names of every function defined in the module.
    defined: dict[str, ast.FunctionDef] = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            defined.setdefault(node.name, node)

    if not defined:
        return set()

    # Is there executable code at module level besides the definitions?
    has_top_level_code = any(
        isinstance(node, ast.stmt)
        and not isinstance(
            node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Import, ast.ImportFrom)
        )
        for node in tree.body
    )
    if not has_top_level_code:
        return set()

    # Any use of the name that is not its own definition counts as a call.
    used: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            used.add(node.id)
        elif isinstance(node, ast.Attribute):
            used.add(node.attr)

    unreachable: set[int] = set()
    for name, func in defined.items():
        if name in used:
            continue
        # The function is never mentioned: everything inside it is dead.
        for child in ast.walk(func):
            if isinstance(child, ast.stmt):
                unreachable.add(child.lineno)

    return unreachable


def _div_zero_is_reachable(tree: ast.AST, line: int) -> bool:
    """Whether the division by zero on ``line`` can actually be reached.

    ``return 1/0`` is a well-known sentinel: competitive programming
    solutions use it to mean "this case cannot happen"::

        def calc(n):
            if n == 5: return "YES"
            if n == 13: return "NO"
            ...
            return 1/0

    Every earlier branch returns, so the division is only reached for an
    input the solution does not handle.  Python's ``assert`` would be the
    obvious choice, but ``-O`` turns it off, so a division by zero is the
    portable way to abort.

    Whether such an input exists is a question about the *values*, and
    the static analyser cannot answer it.  What it can recognise is the
    shape: a division by zero that is the last statement of a function
    whose every other statement is an ``if`` that returns.  That shape
    is the sentinel, so it is not reported.
    """
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Module)):
            continue
        body = node.body
        for index, statement in enumerate(body):
            if statement.lineno != line:
                continue
            if index != len(body) - 1:
                # Not the last statement: the division is part of the
                # normal flow.
                return True
            others = body[:index]
            if not others:
                return True
            # Every other statement has to be a branch that returns.
            for previous in others:
                if not isinstance(previous, ast.If):
                    return True
                if len(previous.body) != 1 or not isinstance(
                    previous.body[0], ast.Return
                ):
                    return True
                # A branch with an else is not the sentinel shape.
                if previous.orelse:
                    return True
            return False
    return True


def _find_undefined_names(
    tree: ast.AST, source: str, star_names: set[str]
) -> list[tuple[str, int]]:
    """Names that can never resolve at runtime.

    A name is reported when every scope that mentions it treats it as a global
    lookup, and no module-level binding nor star-import provides it.
    """
    try:
        table = symtable.symtable(source, "<sample>", "exec")
    except SyntaxError:
        return []

    module_defined = _module_level_defined(table)
    assigned_anywhere = _names_assigned_anywhere(table)
    known_global = BUILTIN_NAMES | star_names | module_defined | _class_names(tree)

    # Statements inside a function that is never called cannot raise.
    dead_lines = _never_called_function_lines(tree)
    # A name read only in a branch that may never be taken cannot raise.
    conditional_lines = _conditional_branch_lines(tree)

    unresolved: set[str] = set()

    def walk(current: symtable.SymbolTable) -> None:
        for sym in current.get_symbols():
            name = sym.get_name()
            if not sym.is_global() or sym.is_assigned() or sym.is_imported():
                continue
            if name in known_global:
                continue
            if name in assigned_anywhere:
                # Bound somewhere in the module, just not at the scope that
                # reads it.  Only a runtime error if that reader is
                # actually called, which the sandbox settles.
                continue
            unresolved.add(name)
        for child in current.get_children():
            walk(child)

    walk(table)

    if not unresolved:
        return []

    # symtable carries no line numbers; report the first textual occurrence
    # that is not inside a branch or a dead function.  A name may be read
    # in a dead branch first and on a live path later, so every
    # occurrence has to be considered before the name is dismissed.
    annotation_names = _annotation_only_names(tree)

    occurrences: dict[str, list[int]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            if node.id in unresolved:
                occurrences.setdefault(node.id, []).append(node.lineno)

    lines: dict[str, int] = {}
    for name, line_numbers in occurrences.items():
        if name in annotation_names:
            # The name is only used in a type annotation.  Whether that
            # annotation resolves depends on the harness: a LeetCode-style
            # runner has ``from typing import List`` already in scope, so a
            # solution that annotates with ``List[int]`` and never imports
            # it works perfectly.
            continue
        live = [
            line
            for line in line_numbers
            if line not in dead_lines and line not in conditional_lines
        ]
        if live:
            lines[name] = min(live)
    return sorted((name, line) for name, line in lines.items())


def analyze_code(code: str) -> StaticResult:
    started = time.perf_counter()
    findings: list[Finding] = []

    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        findings.append(
            Finding(
                rule="syntax_error",
                category="syntax",
                score=1.0,
                severity=SEVERITY_DECISIVE,
                line=exc.lineno,
                message=str(exc.msg),
            )
        )
        return StaticResult(
            score=1.0,
            decisive_score=1.0,
            routing_score=0.0,
            findings=findings,
            elapsed_ms=(time.perf_counter() - started) * 1000,
        )

    visitor = _RuleVisitor()
    visitor.visit(tree)

    star_names = _collect_star_import_names(tree)

    for name, line in _find_undefined_names(tree, code, star_names):
        findings.append(
            Finding(
                rule="undefined_name",
                category="identification",
                score=0.95,
                severity=SEVERITY_DECISIVE,
                line=line,
                message=f"可能未定义的名称: {name}",
            )
        )

    conditional_imports = _guarded_import_lines(tree)

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots = [(alias.name.split(".")[0], node.lineno) for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level != 0:
                continue
            root = (node.module or "").split(".")[0]
            roots = [(root, node.lineno)] if root else []
        else:
            continue
        for root, line in roots:
            if root.startswith("_"):
                continue
            if line in conditional_imports:
                # The import is not guaranteed to run: it sits in a branch
                # the program may never take, or in a try block the code
                # handles itself.  Model-written code does this
                # constantly ("try: import tqdm / except: ..."), and
                # convicting it would misjudge correct code.
                continue
            if not _module_available(root):
                findings.append(
                    Finding(
                        rule="module_not_found",
                        category="external_source",
                        score=0.92,
                        severity=SEVERITY_DECISIVE,
                        line=line,
                        message=f"依赖的模块在当前环境不可用: {root}",
                    )
                )
            elif root not in sys_stdlib_names():
                findings.append(
                    Finding(
                        rule="third_party_import",
                        category="external_source",
                        score=0.30,
                        severity=SEVERITY_UNCERTAIN,
                        line=line,
                        message=f"第三方库导入，需沙箱确认: {root}",
                    )
                )

    for line in visitor.opens_without_with:
        findings.append(
            Finding(
                rule="open_without_with",
                category="resource",
                score=0.40,
                severity=SEVERITY_UNCERTAIN,
                line=line,
                message="open() 未使用 with，可能资源泄漏",
            )
        )

    for line in visitor.infinite_loops:
        findings.append(
            Finding(
                rule="while_true_no_break",
                category="physical_constraint",
                score=0.45,
                severity=SEVERITY_UNCERTAIN,
                line=line,
                message="while True 且无 break，可能无法终止",
            )
        )

    for line in visitor.literal_index_errors:
        findings.append(
            Finding(
                rule="empty_list_index",
                category="structural_access",
                score=0.92,
                severity=SEVERITY_DECISIVE,
                line=line,
                message="对空列表字面量取下标",
            )
        )

    for line in visitor.div_zero:
        if not _div_zero_is_reachable(tree, line):
            # A sentinel: every earlier branch returns, so the division
            # only happens for inputs the solution does not handle.
            continue
        findings.append(
            Finding(
                rule="div_by_zero",
                category="data_compliance",
                score=0.92,
                severity=SEVERITY_DECISIVE,
                line=line,
                message="字面量除以 0",
            )
        )

    for line in visitor.overflow_risks:
        findings.append(
            Finding(
                rule="overflow_risk",
                category="calculate_boundary",
                score=0.90,
                severity=SEVERITY_DECISIVE,
                line=line,
                message="数学函数的参数极大，几乎必然溢出 (OverflowError)",
            )
        )

    for line in visitor.unbounded_recursions:
        findings.append(
            Finding(
                rule="unbounded_recursion",
                category="physical_constraint",
                score=0.45,
                severity=SEVERITY_UNCERTAIN,
                line=line,
                message="函数无条件自我递归，终止性取决于运行时数据，需沙箱确认",
            )
        )

    for line in visitor.mutable_defaults:
        findings.append(
            Finding(
                rule="mutable_default",
                category="resource",
                score=0.35,
                severity=SEVERITY_UNCERTAIN,
                line=line,
                message="可变对象作为默认参数，跨调用共享状态",
            )
        )

    for line in visitor.bare_excepts:
        findings.append(
            Finding(
                rule="bare_except",
                category="data_compliance",
                score=0.30,
                severity=SEVERITY_UNCERTAIN,
                line=line,
                message="裸 except 可能吞掉异常",
            )
        )

    decisive = [f for f in findings if f.severity == SEVERITY_DECISIVE]
    uncertain = [f for f in findings if f.severity == SEVERITY_UNCERTAIN]

    decisive_score = max((f.score for f in decisive), default=0.0)
    routing_score = min(_noisy_or(f.score for f in uncertain), UNCERTAIN_CEILING)
    score = max(decisive_score, routing_score)

    elapsed = (time.perf_counter() - started) * 1000
    return StaticResult(
        score=score,
        decisive_score=decisive_score,
        routing_score=routing_score,
        findings=findings,
        elapsed_ms=elapsed,
    )


def summarize_findings(findings: Iterable[Finding]) -> str:
    return "; ".join(f"{item.rule}@{item.line}" for item in findings)
