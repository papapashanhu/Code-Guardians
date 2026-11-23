"""Rebuild a stdio candidate the way the CodeHalu benchmark does.

The benchmark's evaluator (``third_party/CodeHalu/testing_utils.py``) does
not run a candidate as a plain script.  It rewrites the candidate into a
function body and calls it with a mocked stdin.  That is what makes the
benchmark's stdio tasks work at all: models routinely write a top-level
``return`` inside a loop, which is a syntax error in a script but perfectly
legal inside a function.

The rewrite rule the benchmark uses:

* every line is indented with a **tab**, except ``import``/``from`` lines;
* the first indented line opens ``def code():``;
* ``import``/``from`` lines that appear *after* that point stay inside the
  function body.

This module reimplements that rewrite so the project's sandbox measures a
candidate exactly the way the benchmark does.
"""
from __future__ import annotations

import ast


def rewrite_as_function(code: str) -> str:
    """Return ``code`` rewritten into a ``def code():`` body.

    The result is a module that defines ``code``; the caller is expected
    to invoke it.
    """
    lines = code.split("\n")

    # Step 1: indent everything that is not an import with a tab.
    tabbed: list[str] = []
    for line in lines:
        if line.startswith("from ") or line.startswith("import "):
            tabbed.append(line + "\n")
        else:
            tabbed.append("\t" + line + "\n")

    # Step 2: open the function at the first indented line, and pull any
    # later import back inside it (the benchmark keeps imports that follow
    # the first statement inside the function body).
    out: list[str] = []
    started = False
    for line in tabbed:
        is_import = line.startswith("from ") or line.startswith("import ")
        if not started and not is_import:
            out.append("stdin = sys.stdin\n")
            out.append("stdout = sys.stdout\n")
            out.append("def code():\n")
            started = True
        elif started and is_import:
            # An import after the function opened: keep it inside.
            out.append("\t" + line)
            continue
        out.append(line)

    if not started:
        # The candidate was nothing but imports; wrap them anyway so the
        # call below does not fail with a NameError.
        out.append("def code():\n")
        out.append("\tpass\n")

    return "".join(out)


def needs_function_rewrite(code: str) -> bool:
    """Whether the candidate has to be rewritten to be runnable.

    A candidate that is a valid script *and* has no ``return`` outside a
    function runs fine as-is; rewriting it would change the order in which
    its statements execute, which is not what the benchmark does for such
    solutions.

    The check has to look *inside* compound statements: a ``return`` in the
    body of a top-level ``for`` loop is a module-level ``return``, which
    Python rejects with ``'return' outside function``.  Walking only the
    direct children of the module would miss exactly those.
    """
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return True

    def has_module_level_return(node: ast.AST) -> bool:
        """Whether ``node`` contains a ``return`` outside any function."""
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                # A ``return`` inside a nested function is fine.
                continue
            if isinstance(child, ast.Return):
                return True
            if has_module_level_return(child):
                return True
        return False

    for node in tree.body:
        if isinstance(node, ast.Return):
            return True
        if has_module_level_return(node):
            return True
    return False
