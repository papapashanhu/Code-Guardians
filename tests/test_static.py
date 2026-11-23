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
