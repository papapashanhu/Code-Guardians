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

The tiers
---------

1. **Syntax gate** (:mod:`src.syntax_gate`) -- *new*.  A candidate
   that does not parse cannot be correct for any input, so a failed
   parse is a complete proof of incorrectness.  It runs *first*: the
   analyzer parses too and returns on failure, so a gate placed after
   it could never fire.

2. **Syntax analysis** (:mod:`src.static_analyzer`) -- unchanged.  It
   convicts the defects that are visible to name resolution and
   control-flow rules.  Its own ``syntax_error`` rule is kept as a
   safety net for callers that use the analyzer alone.

3. **Environment** (:mod:`src.env_resolve`).  The candidate's imports
   are resolved against the **installed** environment, so an import of
   a module that does not exist, or a name that a module does not
   have, is convicted without executing anything: 6 defects in the
   cascade run (7 when the tier is measured alone, one of which the
   analyzer had already caught), at a precision of 1.000.

4. **Routing** (:mod:`src.consistency`) -- kept, but **demoted**.  The
   measurement says it cannot decide anything, so it no longer sets
   the budget.  It is retained only as a tie-breaker for the case
   where the first execution was inconclusive.

5. **Graded budget** (:mod:`src.graded`) -- the verdict: all cases
   must pass, and execution stops once a failure is certain.

6. **Execution** (:mod:`src.batch_runner`) -- one process for all the
   cases of a sample, which is where the wall-clock saving comes from.

The sandbox rate does not fall much, and that is the honest result
of the measurements: on this benchmark most defects cannot be found
without running the code.  What *can* be improved is the cost of the
run, and the static tiers together do take 24 of 800 samples out of
the sandbox entirely (18 by the analyzer, 6 by the environment tier
beyond that).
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
from src.syntax_gate import analyze_syntax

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
    cases_planned: int = 0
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
    """Run the tiers on one sample."""
    started = time.perf_counter()

    # Tier 1: the syntax gate.  A candidate that does not parse cannot
    # be correct for any input, so this is a complete proof.  It runs
    # before the analyzer on purpose: the analyzer parses too and
    # returns on failure, which would make this tier unreachable and
    # the conviction unattributable.
    syntax = analyze_syntax(sample.code)
    if syntax.decisive:
        return CascadeV3Result(
            predicted=True,
            used_sandbox=False,
            decision="syntax_decisive",
            elapsed_ms=(time.perf_counter() - started) * 1000,
            rules=",".join(syntax.rules),
            detail=syntax.message,
            category="syntax",
        )

    # Tier 2: syntax-level static analysis.  Decisive findings convict.
    # Its own ``syntax_error`` rule stays as a safety net for callers
    # that use the analyzer alone.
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

    # Tier 3: environment resolution.  A candidate that imports
    # something the environment cannot provide is wrong, and this is
    # decidable without running it.  (Numbered after the analyzer;
    # see the comment at the top of this function.)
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

    # Tier 4: the routing tier.  It cannot decide, so it only sets
    # the budget when the routing score is at its highest.
    consistency = analyze_consistency(sample.code)
    plan = plan_budget(
        consistency.routing_score,
        available_cases=len((sample.meta or {}).get("all_cases") or []),
        suspicious_threshold=suspicious_threshold,
    )

    # Tiers 5 and 6: graded budget, batched execution.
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
        cases_planned=plan.cases,
        error_rate=verdict.error_rate,
        inconclusive=verdict.inconclusive,
        detail=verdict.detail,
        category=verdict.category,
        rules=",".join(f.rule for f in consistency.findings),
    )
