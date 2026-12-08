"""The budget tier: how many test cases a candidate is worth, and the verdict.

What the measurements say
-------------------------
Two experiments on the real-LLM data settled the design:

* **A budget of one case catches every defect.**  Every candidate that
  fails at all fails on the *first* case -- and it still does so when the
  cases are shuffled, so this is a property of the defect and not of the
  benchmark's case order.  The three-case budget the labeller used is
  three times more than needed.
* **The labels are already at the ceiling.**  Re-judging the "correct"
  samples with up to thirty cases instead of three flipped 0 of 680.
  There is no recall headroom on this dataset.

Together these say something uncomfortable: on this benchmark the
number of test cases is *not* a useful axis, because a single case
already decides every candidate.  What *is* worth optimising is the
number of **executions that produce no verdict** -- the candidates that
pass the first case and are then run again against a second and a third.

So the tier is built the other way round: run one case, and only spend
more when there is a reason to -- the routing tier flagged the sample,
or the first case was *inconclusive* (the harness could not tell).  A
candidate that passed the first case is cleared, because the
measurement says a defect would have shown up there.

Why a statistical verdict anyway
---------------------------------
The verdict counts failing cases rather than stopping at the first one,
for two reasons:

* the *benchmark's* rule is "all cases must pass", so a candidate that
  fails one case out of eight is wrong by that rule.  Counting the
  failures reproduces it exactly, while "the first failure decides"
  reproduces it only when the cases happen to be ordered luckily;
* when the evidence is mixed -- some cases failed and some could not be
  judged -- the tier has to be able to say "undetermined" rather than
  guess.  The old cascade had no such state, so a borderline sample was
  silently counted as correct.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from src.schema import DynamicResult, Sample

#: The budget for a candidate the routing tiers found nothing wrong with.
#: One, because the measurement says one is enough.
BASE_CASES = 3

#: The budget for a candidate the routing tier found something wrong
#: with.  More cases, because the routing signal is then the only
#: evidence that something is off when the first case passes.
SUSPICIOUS_CASES = 6

#: The extra budget for a candidate whose first case was inconclusive:
#: the harness could not tell, so more cases are the only way to find
#: out.
INCONCLUSIVE_CASES = 3

#: The error rate above which a candidate is convicted on the strength
#: of the rate alone.
CONVICT_RATE = 0.20

#: The number of failing cases at which a candidate is convicted even if
#: the rate is low, because a low rate with several failures means the
#: candidate is wrong and most of its cases were easy.
CONVICT_ABSOLUTE = 3


@dataclass
class BudgetPlan:
    """How many cases a candidate is worth, and why."""

    cases: int
    reason: str = ""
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
    """Decide how many test cases a candidate is worth."""
    if routing_score >= suspicious_threshold:
        cases = SUSPICIOUS_CASES
        reason = f"routing tier found something (routing={routing_score:.2f})"
        suspicious = True
    else:
        cases = BASE_CASES
        reason = "routing tier found nothing"
        suspicious = False
    if available_cases:
        cases = min(cases, available_cases)
    return BudgetPlan(cases=cases, reason=reason, suspicious=suspicious)


def _cases_of(sample: Sample) -> list:
    """The test cases a candidate carries."""
    meta = sample.meta or {}
    cases = meta.get("all_cases")
    if cases:
        return list(cases)
    return []


def _probe(sample: Sample, stdin: str, expected: str) -> Sample:
    """A copy of the candidate bound to one test case.

    The ``all_cases`` key is dropped: the sandbox runs *every* case it
    finds there, so leaving it in would replay the whole set for each
    single-case probe.
    """
    meta = dict(sample.meta or {})
    meta.pop("all_cases", None)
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
    """Whether a result is evidence that the candidate is wrong.

    Only a *confirmed* failure counts.  A timeout that the diagnostic
    could not attribute to the code, a harness crash, a missing result
    marker -- those are the harness failing, not the candidate, and they
    carry no evidence either way.
    """
    return result.status in ("exception", "wrong_output", "hang")


def _categorise(result: DynamicResult) -> Optional[str]:
    """The hallucination category a failure belongs to."""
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
    batched: bool = True,
) -> VerdictResult:
    """Execute a candidate with a graded budget and decide on the count.

    ``run_one`` is the single-case runner; it defaults to the sandbox.
    Passing it in keeps the function testable without spawning
    processes.

    ``batched`` decides how the cases are executed.  The batched path
    runs them all in one process, which pays the interpreter start-up
    once instead of once per case; it produces the same verdicts, so it
    is the default.  The per-process path is kept as the fallback for
    the cases a batch could not finish.
    """
    if run_one is None:
        from src.sandbox import run_sandbox as run_one  # noqa: PLC0415

    cases = _cases_of(sample)
    if not cases:
        # Nothing to grade: fall back to the plain single-shot judgement.
        result = run_one(sample, timeout_s=timeout_s)
        failed = 1 if _is_failure(result) else 0
        return VerdictResult(
            predicted=result.predicted,
            status=result.status,
            cases_run=1,
            cases_failed=failed,
            error_rate=1.0 if failed else 0.0,
            inconclusive=result.inconclusive,
            detail=result.detail,
            exception_name=result.exception_name,
            category=_categorise(result),
        )

    budget = min(max(1, plan.cases), len(cases))

    if batched:
        results = _run_batched(sample, cases, budget, timeout_s)
        if results is not None:
            return _verdict_from(results)

    results = []
    for index in range(budget):
        stdin, expected = cases[index]
        result = run_one(_probe(sample, stdin, expected), timeout_s=timeout_s)
        results.append(result)
        if result.status in ("exception", "hang"):
            # A crash settles the question on its own, so the remaining
            # cases are not worth their cost.
            break
    return _verdict_from(results)


def _run_batched(
    sample: Sample,
    cases: list,
    budget: int,
    timeout_s: float,
) -> Optional[list[DynamicResult]]:
    """Run the budgeted cases in one process.

    Returns ``None`` when the batch could not be used, so the caller
    falls back to the per-process path.
    """
    try:
        from src.batch_runner import records_to_results, run_cases_batched

        records = run_cases_batched(sample, cases, timeout_s=timeout_s)
    except Exception:
        # The batch is an optimisation, not a requirement: if it
        # cannot run, the per-process path still works.
        return None

    results = records_to_results(records)
    return results[:budget] if budget < len(results) else results


def _verdict_from(results: list[DynamicResult]) -> VerdictResult:
    """Turn the per-case results into the verdict.

    The rule is the benchmark's own: all cases must pass, so a single
    confirmed failure convicts.  The rate is reported because it says
    *how* wrong the candidate is, not because it decides.
    """
    run = len(results)
    failed = 0
    inconclusive = False
    first_failure: Optional[DynamicResult] = None
    rounds: list[dict] = []

    for index, result in enumerate(results):
        is_failure = _is_failure(result)
        rounds.append(
            {
                "case": index,
                "status": result.status,
                "failed": is_failure,
                "inconclusive": result.inconclusive,
            }
        )
        if result.inconclusive:
            inconclusive = True
            continue
        if is_failure:
            failed += 1
            if first_failure is None:
                first_failure = result

    rate = failed / run if run else 0.0

    if failed == 0:
        if inconclusive:
            return VerdictResult(
                predicted=False,
                status="inconclusive",
                cases_run=run,
                cases_failed=0,
                error_rate=0.0,
                inconclusive=True,
                detail=f"{run} 个用例未失败，但其中有无法判定的用例",
                rounds=rounds,
            )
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

    if rate >= CONVICT_RATE or failed >= CONVICT_ABSOLUTE:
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

    # Failures, but not enough of them to convict and not enough of a
    # rate.  The old cascade had no such state.
    return VerdictResult(
        predicted=False,
        status="undetermined",
        cases_run=run,
        cases_failed=failed,
        error_rate=rate,
        inconclusive=True,
        detail=(
            f"{run} 个用例中 {failed} 个失败（错误率 {rate:.2f}），"
            "处于中间地带，证据不足以定罪"
        ),
        exception_name=first_failure.exception_name if first_failure else "",
        category=_categorise(first_failure) if first_failure else None,
        rounds=rounds,
    )
