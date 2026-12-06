"""Graded sandbox budget and statistical verdict: tiers 3 and 4.

Why the budget has to be graded
-------------------------------
The old cascade spent the *same* budget on every sample that reached the
sandbox: one execution per test case, first failure decides.  That is
wasteful in two directions at once:

* a sample that is obviously wrong (a syntax error the static stage
  missed, an undefined name) is executed against every case even though
  the first execution already answers the question;
* a sample that is *subtly* wrong -- a logic deviation that produces a
  plausible answer -- gets the same budget as one, even though it needs
  many more cases before the error shows up.

So the budget has to follow the evidence.  The consistency tier
(:mod:`src.consistency`) says how suspicious a sample is, and the
suspiciousness sets how many cases the sample is worth.

Why the verdict has to be statistical
-------------------------------------
"First failure decides" is a biased rule.  A candidate that fails one
case out of 250 is judged exactly as harshly as one that fails all of
them, and a candidate whose first case happens to be an unusual input is
judged on that single case.  The verdict therefore depends on the *order*
of the cases rather than on the evidence.

The alternative is to count how many cases fail and to let the count
decide, with a middle band that buys more cases before committing.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from src.schema import DynamicResult, Sample

#: The smallest budget: one case is enough to see a crash.
MIN_CASES = 1

#: The budget for a sample the consistency tier found nothing wrong with.
#: Three is what the old cascade used for every sample.
BASE_CASES = 3

#: The budget for a sample the consistency tier found something wrong with.
SUSPICIOUS_CASES = 8

#: The budget for a sample whose error rate lands in the middle band, where
#: the first few cases were not conclusive.
MAX_CASES = 24

#: The error rate above which a sample is convicted without more cases.
#: Above this rate the sample is wrong no matter how many more cases ran.
CONVICT_RATE = 0.34

#: The error rate below which a sample is cleared without more cases.
CLEAR_RATE = 0.05

#: The number of failing cases at which the middle band is left, even if
#: the rate is still below ``CONVICT_RATE``.  A sample that fails this
#: many cases is wrong; the rate is low only because there were many
#: cases and most of them passed.
CONVICT_ABSOLUTE = 3


@dataclass
class BudgetPlan:
    """How many cases a sample is worth, and why."""

    cases: int
    reason: str
    suspicious: bool = False


@dataclass
class VerdictResult:
    """The outcome of the graded execution."""

    predicted: bool
    status: str
    cases_run: int = 0
    cases_failed: int = 0
    error_rate: float = 0.0
    inconclusive: bool = False
    detail: str = ""
    exception_name: str = ""
    category: Optional[str] = None
    rounds: list[dict] = field(default_factory=list)


def plan_budget(
    routing_score: float,
    available_cases: int,
    suspicious_threshold: float = 0.20,
) -> BudgetPlan:
    """Decide how many test cases a sample is worth.

    ``routing_score`` comes from the consistency tier; it is zero when
    nothing suspicious was found.
    """
    if routing_score >= suspicious_threshold:
        cases = SUSPICIOUS_CASES
        reason = f"consistency tier found something (routing={routing_score:.2f})"
        suspicious = True
    else:
        cases = BASE_CASES
        reason = "consistency tier found nothing"
        suspicious = False
    if available_cases:
        cases = min(cases, available_cases)
    return BudgetPlan(cases=cases, reason=reason, suspicious=suspicious)


def _cases_of(sample: Sample) -> list:
    """The test cases a sample carries."""
    meta = sample.meta or {}
    cases = meta.get("all_cases")
    if cases:
        return list(cases)
    return []


def _probe(sample: Sample, stdin: str, expected: str) -> Sample:
    """A copy of the sample bound to one test case."""
    meta = dict(sample.meta or {})
    meta["wrap_stdio"] = "auto"
    return Sample(
        id=sample.id,
        code=sample.code,
        is_hallucination=sample.is_hallucination,
        halu_type=sample.halu_type,
        mode="stdio",
        stdin=stdin,
        expected_stdout=expected,
        fn_name=sample.fn_name,
        source=sample.source,
        task_halu_type=sample.task_halu_type,
        label_source=sample.label_source,
        meta=meta,
    )


def _is_failure(result: DynamicResult) -> bool:
    return result.status in ("exception", "wrong_output", "hang")


def _categorise(result: DynamicResult) -> Optional[str]:
    from src.codehalu_labels import type_from_exception

    if result.status == "wrong_output":
        return "logic_deviation"
    if result.status == "hang":
        return "physical_constraint"
    return type_from_exception(result.exception_name)


def run_graded(
    sample: Sample,
    plan: BudgetPlan,
    timeout_s: float = 2.0,
    run_one=None,
) -> VerdictResult:
    """Execute a sample with a graded budget and decide statistically.

    ``run_one`` is the single-case runner; it defaults to the sandbox.
    Passing it in keeps the function testable without spawning
    processes.
    """
    if run_one is None:
        from src.sandbox import run_sandbox as run_one  # noqa: PLC0415

    cases = _cases_of(sample)
    if not cases:
        result = run_one(sample, timeout_s=timeout_s)
        verdict = VerdictResult(
            predicted=result.predicted,
            status=result.status,
            cases_run=1,
            cases_failed=1 if result.predicted else 0,
            error_rate=1.0 if result.predicted else 0.0,
            inconclusive=result.inconclusive,
            detail=result.detail,
            exception_name=result.exception_name,
            category=_categorise(result),
        )
        return verdict

    budget = min(plan.cases, len(cases))
    failed = 0
    run = 0
    inconclusive = False
    first_failure: Optional[DynamicResult] = None
    rounds: list[dict] = []

    for index, (stdin, expected) in enumerate(cases[:budget]):
        probe = _probe(sample, stdin, expected)
        result = run_one(probe, timeout_s=timeout_s)
        run += 1
        rounds.append(
            {
                "case": index,
                "status": result.status,
                "failed": _is_failure(result),
                "inconclusive": result.inconclusive,
            }
        )
        if result.inconclusive:
            inconclusive = True
            continue
        if _is_failure(result):
            failed += 1
            if first_failure is None:
                first_failure = result
            # A decisive error (a crash) settles the question regardless
            # of the rate, so stop immediately.
            if result.status in ("exception", "hang"):
                break
        # The rate is already past the conviction threshold.
        if run >= MIN_CASES and failed / run > CONVICT_RATE:
            break

    rate = failed / run if run else 0.0

    # A crash is decisive on its own.
    if first_failure is not None and first_failure.status in ("exception", "hang"):
        return VerdictResult(
            predicted=True,
            status=first_failure.status,
            cases_run=run,
            cases_failed=failed,
            error_rate=rate,
            inconclusive=inconclusive and failed == 0,
            detail=first_failure.detail,
            exception_name=first_failure.exception_name,
            category=_categorise(first_failure),
            rounds=rounds,
        )

    if inconclusive and failed == 0:
        return VerdictResult(
            predicted=False,
            status="inconclusive",
            cases_run=run,
            cases_failed=failed,
            error_rate=rate,
            inconclusive=True,
            detail="所有用例都没有得出结论",
            rounds=rounds,
        )

    # The middle band: not clearly right, not clearly wrong.  Buy more
    # cases before committing.
    if (
        run < budget
        and run < len(cases)
        and CLEAR_RATE < rate <= CONVICT_RATE
        and failed < CONVICT_ABSOLUTE
    ):
        extra = min(budget - run, len(cases) - run)
        for index in range(run, run + extra):
            stdin, expected = cases[index]
            probe = _probe(sample, stdin, expected)
            result = run_one(probe, timeout_s=timeout_s)
            run += 1
            rounds.append(
                {
                    "case": index,
                    "status": result.status,
                    "failed": _is_failure(result),
                    "inconclusive": result.inconclusive,
                }
            )
            if result.inconclusive:
                inconclusive = True
                continue
            if _is_failure(result):
                failed += 1
                if first_failure is None:
                    first_failure = result
                if result.status in ("exception", "hang"):
                    break
        rate = failed / run if run else 0.0

    if failed == 0:
        return VerdictResult(
            predicted=False,
            status="ok",
            cases_run=run,
            cases_failed=0,
            error_rate=0.0,
            inconclusive=False,
            detail=f"{run} 个用例全部通过",
            rounds=rounds,
        )

    if rate > CONVICT_RATE or failed >= CONVICT_ABSOLUTE:
        return VerdictResult(
            predicted=True,
            status="wrong_output",
            cases_run=run,
            cases_failed=failed,
            error_rate=rate,
            inconclusive=False,
            detail=f"{run} 个用例中 {failed} 个失败（错误率 {rate:.2f}）",
            exception_name=first_failure.exception_name if first_failure else "",
            category=_categorise(first_failure) if first_failure else "logic_deviation",
            rounds=rounds,
        )

    # Still in the middle band and out of budget: not convicted, but not
    # cleared either.  This is the case the old cascade never had.
    return VerdictResult(
        predicted=False,
        status="undetermined",
        cases_run=run,
        cases_failed=failed,
        error_rate=rate,
        inconclusive=True,
        detail=(
            f"{run} 个用例中 {failed} 个失败（错误率 {rate:.2f}），"
            "处于中间地带，用例预算已用尽"
        ),
        exception_name=first_failure.exception_name if first_failure else "",
        category=_categorise(first_failure) if first_failure else None,
        rounds=rounds,
    )
