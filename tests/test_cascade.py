from src.cascade import run_cascade
from src.data_utils import load_golden


def test_decisive_finding_skips_sandbox() -> None:
    """A decisive static finding convicts the sample without a sandbox run.

    Skipping the sandbox is the whole point of the cascade: it is where the
    cost saving comes from.
    """
    sample = next(item for item in load_golden() if item.id == "naming_undefined")
    result = run_cascade(sample, timeout_s=1.0)
    assert result.predicted is True
    assert result.used_sandbox is False
    assert result.decision == "static_decisive"


def test_logic_uses_sandbox() -> None:
    """A logic error leaves no static trace, so it has to be executed."""
    sample = next(item for item in load_golden() if item.id == "logic_wrong_op")
    result = run_cascade(sample, timeout_s=1.0)
    assert result.used_sandbox is True
    assert result.predicted is True
    assert result.decision == "sandbox"


def test_missing_module_is_decisive_not_sandbox() -> None:
    """A module that is not installed is proof of a defect, so the sandbox
    is not needed to establish it."""
    sample = next(item for item in load_golden() if item.id == "import_missing")
    result = run_cascade(sample, timeout_s=1.0, high=0.8)
    assert result.predicted is True
    assert result.used_sandbox is False
    assert result.decision == "static_decisive"


def test_correct_code_still_runs_sandbox() -> None:
    """A clean sample with an oracle has to be executed: the sandbox is the
    only thing that can prove the answer is right."""
    sample = next(item for item in load_golden() if item.id == "correct_add")
    result = run_cascade(sample, timeout_s=1.0)
    assert result.predicted is False
    assert result.used_sandbox is True
    assert result.decision == "sandbox"
