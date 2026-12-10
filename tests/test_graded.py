"""Tests for the reworked cascade's budget and verdict tier.

The behaviour these tests pin down is not a matter of taste: it comes
from a measurement on the real-LLM data (see :mod:`src.graded`).  A
budget of three cases catches every defect; one case misses 7.5% of
them.  The tier therefore spends three cases by default and more only
when the routing tier asks for it.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.graded import (  # noqa: E402
    BASE_CASES,
    SUSPICIOUS_CASES,
    BudgetPlan,
    plan_budget,
    run_graded,
)
from src.schema import DynamicResult, Sample  # noqa: E402


def _sample(cases: list[tuple[str, str]] | None = None) -> Sample:
    meta = {"all_cases": cases} if cases else None
    return Sample(
        id="s1",
        code="print(1)",
        is_hallucination=False,
        halu_type=None,
        mode="stdio",
        stdin="1\n",
        expected_stdout="1\n",
        meta=meta,
    )


def _result(
    status: str = "ok",
    predicted: bool = False,
    inconclusive: bool = False,
    exception_name: str = "",
) -> DynamicResult:
    return DynamicResult(
        predicted=predicted,
        status=status,
        elapsed_ms=1.0,
        detail=status,
        inconclusive=inconclusive,
        exception_name=exception_name,
    )


class _Runner:
    """A stand-in for the sandbox that replays a fixed script."""

    def __init__(self, script: list[DynamicResult]):
        self.script = list(script)
        self.calls: list[str] = []

    def __call__(self, sample: Sample, timeout_s: float = 2.0) -> DynamicResult:
        self.calls.append(sample.stdin or "")
        if not self.script:
            return _result()
        return self.script.pop(0)


# ---------------------------------------------------------------------------
# Budget planning
# ---------------------------------------------------------------------------


def test_clean_sample_is_worth_three_cases():
    """One case misses 7.5% of the defects, so the floor is three."""
    plan = plan_budget(0.0, available_cases=8)
    assert plan.cases == BASE_CASES == 3
    assert plan.suspicious is False


def test_suspicious_sample_gets_more_cases():
    plan = plan_budget(0.9, available_cases=8)
    assert plan.cases == SUSPICIOUS_CASES
    assert plan.suspicious is True


def test_budget_never_exceeds_the_available_cases():
    plan = plan_budget(0.9, available_cases=2)
    assert plan.cases == 2


# ---------------------------------------------------------------------------
# The verdict
# ---------------------------------------------------------------------------


def test_a_single_failure_convicts():
    runner = _Runner([_result("wrong_output", predicted=True)])
    verdict = run_graded(
        _sample([("a", "b"), ("c", "d")]), BudgetPlan(1), run_one=runner, batched=False
    )
    assert verdict.predicted is True
    assert verdict.cases_run == 1
    assert verdict.cases_failed == 1


def test_a_passing_first_case_does_not_clear_the_candidate():
    """A single pass is not enough: the measurement says a defect can
    hide behind the first case."""
    runner = _Runner([_result("ok")])
    verdict = run_graded(
        _sample([("a", "b"), ("c", "d")]), BudgetPlan(1), run_one=runner, batched=False
    )
    assert verdict.cases_run == 1
    assert verdict.predicted is False


def test_a_passing_case_does_not_stop_a_larger_budget():
    runner = _Runner([_result("ok"), _result("ok"), _result("ok")])
    verdict = run_graded(
        _sample([("a", "b"), ("c", "d"), ("e", "f")]),
        BudgetPlan(3),
        run_one=runner,
        batched=False,
    )
    assert verdict.cases_run == 3
    assert verdict.predicted is False


def test_an_exception_stops_the_budget_early():
    runner = _Runner([_result("exception", predicted=True, exception_name="ValueError")])
    verdict = run_graded(
        _sample([("a", "b"), ("c", "d"), ("e", "f")]),
        BudgetPlan(3),
        run_one=runner,
        batched=False,
    )
    assert verdict.cases_run == 1
    assert verdict.predicted is True
    assert verdict.category == "data_compliance"


def test_an_inconclusive_case_is_reported_as_inconclusive():
    runner = _Runner([_result("timeout", inconclusive=True)] * 4)
    verdict = run_graded(
        _sample([("a", "b"), ("c", "d"), ("e", "f")]),
        BudgetPlan(1),
        run_one=runner,
        batched=False,
    )
    assert verdict.predicted is False
    assert verdict.inconclusive is True
    assert verdict.status == "inconclusive"


def test_the_probe_carries_only_one_case():
    """A probe must not carry the whole case list, or the sandbox would
    replay every case for every probe."""
    seen: list[Sample] = []

    def spy(sample: Sample, timeout_s: float = 2.0) -> DynamicResult:
        seen.append(sample)
        return _result("ok")

    sample = _sample([("a", "b"), ("c", "d")])
    run_graded(sample, BudgetPlan(1), run_one=spy, batched=False)
    assert seen
    assert "all_cases" not in (seen[0].meta or {})
    assert seen[0].stdin == "a"


def test_batched_budget_excludes_unrequested_cases(monkeypatch):
    import src.batch_runner as batch

    seen = {}

    def fake(sample, cases, **kwargs):
        seen.update(cases=cases, **kwargs)
        return [{"status": "ok"} for _ in cases]

    monkeypatch.setattr(batch, "run_cases_batched", fake)
    verdict = run_graded(_sample([("a", "b")] * 8), BudgetPlan(3))
    assert len(seen["cases"]) == 3
    assert seen["stop_after_failures"] == 1
    assert verdict.cases_run == 3


def test_six_case_budget_requires_two_failures_before_stopping(monkeypatch):
    import src.batch_runner as batch

    def fake(sample, cases, **kwargs):
        assert len(cases) == 6
        assert kwargs["stop_after_failures"] == 2
        return [{"status": "wrong_output"}] + [{"status": "ok"}] * 5

    monkeypatch.setattr(batch, "run_cases_batched", fake)
    verdict = run_graded(_sample([("a", "b")] * 6), BudgetPlan(6))
    assert not verdict.predicted
    # A single failure in six is below both conviction rules, so the
    # verdict is "undetermined" (reported via ``inconclusive``) rather
    # than a pass: the caller can tell it from a clean sample.
    assert verdict.inconclusive
    assert verdict.status == "undetermined"
    assert verdict.cases_run == 6


def test_a_single_failure_at_three_cases_convicts():
    """The rate rule: one failure in three is 0.33, above CONVICT_RATE,
    so it convicts even though it is below the absolute rule."""
    runner = _Runner([_result("ok"), _result("wrong_output", predicted=True), _result("ok")])
    verdict = run_graded(
        _sample([("a", "b"), ("c", "d"), ("e", "f")]),
        BudgetPlan(3),
        run_one=runner,
        batched=False,
    )
    assert verdict.predicted is True


def test_a_single_failure_in_six_is_undetermined():
    """One failure in six is a 0.17 rate: below the rate rule and below
    the absolute rule, so the evidence does not justify a conviction."""
    runner = _Runner(
        [_result("wrong_output", predicted=True)] + [_result("ok")] * 5
    )
    verdict = run_graded(
        _sample([("a", "b")] * 6),
        BudgetPlan(6),
        run_one=runner,
        batched=False,
    )
    assert verdict.predicted is False
    assert verdict.status == "undetermined"
    assert verdict.cases_failed == 1


def test_a_sample_without_cases_falls_back_to_one_shot():
    runner = _Runner([_result("wrong_output", predicted=True)])
    verdict = run_graded(_sample(None), BudgetPlan(1), run_one=runner, batched=False)
    assert verdict.predicted is True
    assert verdict.cases_run == 1
