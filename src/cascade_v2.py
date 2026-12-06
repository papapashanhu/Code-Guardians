"""The reworked cascade: four tiers instead of two.

The cascade this project started with had two tiers -- a static
analysis that could convict, and a sandbox that did everything else.
On real model output that design bought nothing: the static stage can
see 13.6% of the defects, so 86.4% of the samples reached the sandbox,
and the sandbox judged them the same way the labels were derived.  The
cascade was therefore *equal* to pure dynamic execution, not better.

This module adds two tiers between the static analysis and the sandbox:

``consistency`` (:mod:`src.consistency`)
    A routing-only tier.  It looks for the shapes that logic deviations
    tend to take -- a parameter that is never read, branches that return
    different types, an unguarded read of a container.  It never
    convicts, because every one of those shapes also occurs in correct
    code; it only says the sample deserves more verification budget.

``graded budget and statistical verdict`` (:mod:`src.graded`)
    The sandbox tier no longer spends the same budget on every sample.
    The suspiciousness from the tier above sets how many test cases the
    sample is worth, and the verdict is a count of failing cases rather
    than "the first failure decides".

The static tier is unchanged, and for the same reason it was built that
way: a routing tier cannot repeat the mistake that made the old
cascade *worse* than pure dynamic execution, but a convicting tier can,
and the static stage's precision is what decides that.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Optional

from src.consistency import analyze_consistency
from src.graded import plan_budget, run_graded
from src.schema import Sample
from src.static_analyzer import analyze_code

#: A decisive score at or above this convicts the sample without a sandbox.
DECISIVE_THRESHOLD = 0.80
#: A routing score at or above this makes the sandbox worth running.
ROUTING_THRESHOLD = 0.20


@dataclass
class ReworkedCascadeResult:
    """The outcome of the reworked cascade on one sample."""

    predicted: bool
    used_sandbox: bool
    decision: str
    elapsed_ms: float
    static_score: float = 0.0
    consistency_score: float = 0.0
    cases_run: int = 0
    error_rate: float = 0.0
    inconclusive: bool = False
    detail: str = ""
    category: Optional[str] = None
    rules: str = ""


def run_reworked_cascade(
    sample: Sample,
    timeout_s: float = 2.0,
    decisive_threshold: float = DECISIVE_THRESHOLD,
    suspicious_threshold: float = 0.20,
    run_one=None,
) -> ReworkedCascadeResult:
    """Run the four tiers on one sample."""
    started = time.perf_counter()

    # Tier 1: static analysis.  Decisive findings convict on their own.
    static = analyze_code(sample.code)
    if static.decisive_score >= decisive_threshold:
        rules = ",".join(
            sorted({f.rule for f in static.findings if f.severity == "decisive"})
        )
        return ReworkedCascadeResult(
            predicted=True,
            used_sandbox=False,
            decision="static_decisive",
            elapsed_ms=(time.perf_counter() - started) * 1000,
            static_score=static.score,
            rules=rules,
            detail="静态分析定罪",
        )

    # Tier 2: consistency self-check.  Routing only.
    consistency = analyze_consistency(sample.code)
    plan = plan_budget(
        consistency.routing_score,
        available_cases=len((sample.meta or {}).get("all_cases") or []),
        suspicious_threshold=suspicious_threshold,
    )

    # Tier 3 and 4: graded sandbox budget, statistical verdict.
    verdict = run_graded(sample, plan, timeout_s=timeout_s, run_one=run_one)

    return ReworkedCascadeResult(
        predicted=verdict.predicted,
        used_sandbox=True,
        decision="graded_sandbox",
        elapsed_ms=(time.perf_counter() - started) * 1000,
        static_score=static.score,
        consistency_score=consistency.routing_score,
        cases_run=verdict.cases_run,
        error_rate=verdict.error_rate,
        inconclusive=verdict.inconclusive,
        detail=verdict.detail,
        category=verdict.category,
        rules=",".join(f.rule for f in consistency.findings),
    )
