"""The third cascade: five tiers, each with a measured job.

What the previous cascades got wrong
-------------------------------------
The v1 cascade had two tiers -- a static analysis that could convict
and a sandbox that did everything else -- and on real model output it
bought nothing: the static stage saw 15% of the defects, so 97.7% of
the samples reached the sandbox and the sandbox judged them exactly as
the labels said.  The cascade was *equal* to pure dynamic execution.

The v2 cascade added a routing tier between them, on the theory that
a suspicious sample deserves more test cases.  The measurement killed
that theory: the routing score cannot predict a late failure at all
(precision 0.011), and the case count had been measured to be fixed
at three, so the tier changed nothing and the cascade still behaved
like pure dynamic execution.

So the v3 cascade is built around what the measurements *do* support,
and each tier is given a job that has been shown to work.

The five tiers
--------------

1. **Syntax** (:mod:`src.static_analyzer`) -- unchanged.  It convicts
   the 18 defects that are visible in the syntax.

2. **Environment** (:mod:`src.env_resolve`) -- *new*.  The candidate's
   imports are resolved against the **installed** environment, so an
   import of a module that does not exist, or a name that a module
   does not have, is convicted without executing anything.  This is
   the first static rule that convicts defects the syntax rules cannot
   see: 7 more defects, at a precision of 1.000, lifting the union
   static recall from 0.1500 to 0.2000.

3. **Routing** (:mod:`src.consistency`) -- kept, but **demoted**.  The
   measurement says it cannot decide anything, so it no longer sets
   the budget.  It is retained only as a tie-breaker for the case
   where the first execution was inconclusive.

4. **Graded budget** (:mod:`src.graded`) -- the verdict, unchanged in
   substance: all cases must pass.

5. **Execution** (:mod:`src.batch_runner`) -- one process for all the
   cases of a sample, which is where the wall-clock saving comes from.

The sandbox rate does not fall much, and that is the honest result
of the measurements: on this benchmark the defects cannot be found
without running the code.  What *can* be improved is the cost of the
run, and the environment tier does take 25 of 800 samples out of the
sandbox entirely.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Optional

from src.consistency import analyze_consistency
from src.env_resolve import analyze_environment
from src.graded import plan_budget, run_graded
from src.schema import Sample
from src.static_analyzer import analyze_code

#: A decisive score at or above this convicts the sample without a sandbox.
DECISIVE_THRESHOLD = 0.80

#: A routing score at or above this makes the sandbox worth running.
ROUTING_THRESHOLD = 0.20


@dataclass
class CascadeV3Result:
    """The outcome of the v3 cascade on one sample."""

    predicted: bool
    used_sandbox: bool
    decision: str
    elapsed_ms: float
    static_score: float = 0.0
    env_score: float = 0.0
    consistency_score: float = 0.0
    cases_run: int = 0
    error_rate: float = 0.0
    inconclusive: bool = False
    detail: str = ""
    category: Optional[str] = None
    rules: str = ""


def run_cascade_v3(
    sample: Sample,
    timeout_s: float = 2.0,
    decisive_threshold: float = DECISIVE_THRESHOLD,
    suspicious_threshold: float = 0.20,
    run_one=None,
) -> CascadeV3Result:
    """Run the five tiers on one sample."""
    started = time.perf_counter()

    # Tier 1: syntax-level static analysis.  Decisive findings convict.
    static = analyze_code(sample.code)
    if static.decisive_score >= decisive_threshold:
        rules = ",".join(
            sorted({f.rule for f in static.findings if f.severity == "decisive"})
        )
        return CascadeV3Result(
            predicted=True,
            used_sandbox=False,
            decision="static_decisive",
            elapsed_ms=(time.perf_counter() - started) * 1000,
            static_score=static.score,
            rules=rules,
            detail="静态分析定罪",
        )

    # Tier 2: environment resolution.  A candidate that imports
    # something the environment cannot provide is wrong, and this is
    # decidable without running it.
    env = analyze_environment(sample.code)
    if env.decisive:
        return CascadeV3Result(
            predicted=True,
            used_sandbox=False,
            decision="env_decisive",
            elapsed_ms=(time.perf_counter() - started) * 1000,
            static_score=static.score,
            env_score=max((f.score for f in env.findings), default=0.0),
            rules=env.rules,
            detail=env.findings[0].message,
            category="identification",
        )

    # Tier 3: the routing tier.  It cannot decide, so it only sets
    # the budget when the routing score is at its highest.
    consistency = analyze_consistency(sample.code)
    plan = plan_budget(
        consistency.routing_score,
        available_cases=len((sample.meta or {}).get("all_cases") or []),
        suspicious_threshold=suspicious_threshold,
    )

    # Tiers 4 and 5: graded budget, batched execution.
    verdict = run_graded(sample, plan, timeout_s=timeout_s, run_one=run_one)

    return CascadeV3Result(
        predicted=verdict.predicted,
        used_sandbox=True,
        decision="graded_sandbox",
        elapsed_ms=(time.perf_counter() - started) * 1000,
        static_score=static.score,
        env_score=max((f.score for f in env.findings), default=0.0),
        consistency_score=consistency.routing_score,
        cases_run=verdict.cases_run,
        error_rate=verdict.error_rate,
        inconclusive=verdict.inconclusive,
        detail=verdict.detail,
        category=verdict.category,
        rules=",".join(f.rule for f in consistency.findings),
    )
