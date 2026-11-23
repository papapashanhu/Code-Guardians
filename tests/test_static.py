from src.data_utils import load_golden
from src.static_analyzer import analyze_code


def test_undefined_name_is_decisive() -> None:
    """A name that cannot resolve convicts the sample on its own."""
    sample = next(item for item in load_golden() if item.id == "naming_undefined")
    result = analyze_code(sample.code)
    assert any(item.rule == "undefined_name" for item in result.findings)
    assert result.decisive_score >= 0.8
    # A decisive finding is strong enough to convict without a sandbox.
    assert result.predicts(0.8) is True


def test_logic_error_not_caught_by_static() -> None:
    """A wrong operator produces no static signal at all -- only the
    sandbox can catch it.  This is the gap the cascade exists to close."""
    sample = next(item for item in load_golden() if item.id == "logic_wrong_op")
    result = analyze_code(sample.code)
    assert result.decisive_score < 0.8
    assert result.routing_score < 0.2
    assert result.predicts(0.8) is False


def test_correct_code_is_clean() -> None:
    sample = next(item for item in load_golden() if item.id == "correct_add")
    result = analyze_code(sample.code)
    assert result.score <= 0.2
    assert result.decisive_score == 0.0


def test_missing_module_is_decisive() -> None:
    """A module that is not installed is decisive, not merely uncertain.

    The rule used to be called ``unknown_import`` and was only a routing
    signal; the static analyser now probes the interpreter for the module
    and treats "not installed" as proof of a defect.
    """
    sample = next(item for item in load_golden() if item.id == "import_missing")
    result = analyze_code(sample.code)
    assert any(item.rule == "module_not_found" for item in result.findings)
    assert result.decisive_score >= 0.8
    assert result.predicts(0.8) is True


def test_uncertain_finding_never_convicts() -> None:
    """A routing signal may justify a sandbox run but must not convict.

    ``open()`` without ``with`` is suspicious but legal, so it has to stay
    below the decisive threshold.
    """
    sample = next(item for item in load_golden() if item.id == "open_without_with")
    result = analyze_code(sample.code)
    assert any(item.rule == "open_without_with" for item in result.findings)
    assert result.decisive_score < 0.8
    assert result.predicts(0.8) is False


# ---------------------------------------------------------------------------
# Regressions found on real LLM output
#
# Each of these is a pattern that model-written code uses constantly.  The
# static analyser used to convict all of them, which cost the cascade 26
# false positives on the real-LLM set.
# ---------------------------------------------------------------------------


def test_guarded_import_is_not_a_defect() -> None:
    """An import the code handles itself is not a missing dependency."""
    code = "try: import mypc\nexcept: pass\nprint('ok')\n"
    result = analyze_code(code)
    assert not any(item.rule == "module_not_found" for item in result.findings)
    assert result.decisive_score < 0.8


def test_conditional_import_is_not_a_defect() -> None:
    """A Python-2 compatibility shim must not convict a Python-3 program."""
    code = (
        "py2 = round(0.5)\n"
        "if py2:\n"
        "    from future_builtins import ascii, filter, hex\n"
        "print('ok')\n"
    )
    result = analyze_code(code)
    assert not any(item.rule == "module_not_found" for item in result.findings)
    assert result.decisive_score < 0.8


def test_undefined_name_in_uncalled_function_is_not_decisive() -> None:
    """A name read by a function nobody calls cannot raise at runtime."""
    code = (
        "def main():\n"
        "    n = int(input())\n"
        "    print(n)\n"
        "\n"
        "def helper():\n"
        "    return [int(input()) for i in range(n)]\n"
        "\n"
        "main()\n"
    )
    result = analyze_code(code)
    assert not any(item.rule == "undefined_name" for item in result.findings)
    assert result.decisive_score < 0.8


def test_undefined_name_still_decisive_when_function_is_the_subject() -> None:
    """A module whose only content is one function is left alone.

    That function is what the sandbox will run, so an undefined name
    inside it really is a defect.
    """
    code = "def add(a, b):\n    return a + undeclared_value\n"
    result = analyze_code(code)
    assert any(item.rule == "undefined_name" for item in result.findings)
    assert result.decisive_score >= 0.8


def test_bounded_recursion_is_not_decisive() -> None:
    """A recursive DFS over a tree is bounded by the data, not by syntax.

    The recursion terminates because the graph is a tree and the parent is
    excluded, but no syntactic guard says so.  Convicting it would
    misjudge correct code, so the finding stays a routing signal.
    """
    code = (
        "g = {}\n"
        "def dfs(v, p=-1):\n"
        "    c = [dfs(child, v) for child in g.get(v, set()) - {p}]\n"
        "    return c\n"
    )
    result = analyze_code(code)
    assert result.decisive_score < 0.8
    assert result.predicts(0.8) is False


def test_undefined_name_in_dead_branch_is_not_decisive() -> None:
    """A Python-2 compatibility shim must not convict a Python-3 program.

    ``xrange`` does not exist in Python 3, but the branch is dead, so
    the name is never looked up.
    """
    code = (
        "py2 = round(0.5)\n"
        "if py2:\n"
        "    range = xrange\n"
        "print('ok')\n"
    )
    result = analyze_code(code)
    assert not any(item.rule == "undefined_name" for item in result.findings)
    assert result.decisive_score < 0.8


def test_undefined_name_on_a_live_path_is_still_decisive() -> None:
    """A name read on every path must still be reported.

    The dead-branch filter only removes reads that cannot happen; a read
    that also happens outside the branch keeps the name reportable.
    """
    code = (
        "py2 = round(0.5)\n"
        "if py2:\n"
        "    print(xrange)\n"
        "print(xrange)\n"
    )
    result = analyze_code(code)
    assert any(item.rule == "undefined_name" for item in result.findings)
    assert result.decisive_score >= 0.8


def test_class_name_used_via_object_new_is_defined() -> None:
    """A class defined in the module resolves, even via ``object.__new__``."""
    code = (
        "class SortedList:\n"
        "    pass\n"
        "\n"
        "class SortedKeyList(SortedList):\n"
        "    def __new__(cls):\n"
        "        return object.__new__(SortedKeyList)\n"
        "print('ok')\n"
    )
    result = analyze_code(code)
    assert not any(item.rule == "undefined_name" for item in result.findings)
    assert result.decisive_score < 0.8


def test_division_by_zero_sentinel_is_not_decisive() -> None:
    """``return 1/0`` after a chain of branches is a sentinel, not a defect.

    Competitive programming solutions use it to mean "this case cannot
    happen": every earlier branch returns, so the division is only
    reached for an input the solution does not handle.
    """
    code = (
        "def calc(n):\n"
        "    if n == 5: return 'YES'\n"
        "    if n == 13: return 'NO'\n"
        "    return 1/0\n"
        "\n"
        "print(calc(int(input())))\n"
    )
    result = analyze_code(code)
    assert not any(item.rule == "div_by_zero" for item in result.findings)
    assert result.decisive_score < 0.8


def test_division_by_zero_in_normal_flow_is_decisive() -> None:
    """A division by zero that is part of the normal flow is a defect."""
    code = "def calc(n):\n    return 10 / 0\n\nprint(calc(1))\n"
    result = analyze_code(code)
    assert any(item.rule == "div_by_zero" for item in result.findings)
    assert result.decisive_score >= 0.8


def test_typing_name_in_annotation_is_not_decisive() -> None:
    """A judge harness provides the typing names, so an annotation is fine.

    LeetCode-style runners have ``from typing import List`` in scope, so a
    solution that annotates with ``List[int]`` and never imports it runs
    perfectly.
    """
    code = (
        "class Solution:\n"
        "    def largestSumAfterKNegations(self, A: List[int], K: int) -> int:\n"
        "        A.sort()\n"
        "        return sum(A)\n"
    )
    result = analyze_code(code)
    assert not any(item.rule == "undefined_name" for item in result.findings)
    assert result.decisive_score < 0.8


def test_typing_name_used_in_code_is_still_decisive() -> None:
    """A typing name used in real code is not an annotation.

    ``List[int]()`` is a call, not an annotation, so the missing import
    really would fail at runtime.
    """
    code = (
        "class Solution:\n"
        "    def build(self, A: List[int]) -> int:\n"
        "        return len(List[int]())\n"
    )
    result = analyze_code(code)
    assert any(item.rule == "undefined_name" for item in result.findings)
    assert result.decisive_score >= 0.8
