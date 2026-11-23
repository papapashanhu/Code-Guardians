"""The cascade policy: cheap static analysis first, sandbox only when needed.

Design
------
The static analyser reports two independent scores:

``decisive_score``
    Signals that *prove* the code is wrong on their own (a syntax error, a
    name that does not exist, a division by zero, a module that is not
    installed).  A high decisive score convicts the sample on its own, so
    the sandbox can be skipped entirely.

``routing_score``
    Signals that are merely *suspicious* (a third-party import, an ``open()``
    without ``with``, a ``while True`` without a ``break``).  They cannot
    convict, but they do justify spending sandbox time.

The budget axis of the study is the **sandbox rate** -- the fraction of
samples that actually get executed -- so the cascade is parameterised by the
two thresholds that decide when the sandbox is worth its cost.
"""
from __future__ import annotations

import time

from src.sandbox import run_sandbox
from src.schema import CascadeResult, DynamicResult, Sample, StaticResult
from src.static_analyzer import analyze_code

#: A decisive score at or above this convicts the sample without a sandbox.
DECISIVE_THRESHOLD = 0.80
#: A routing score at or above this makes the sandbox worth running.
#: Below it, a sample with no oracle is let through as clean.
ROUTING_THRESHOLD = 0.20

# Kept for backwards compatibility with the old two-ended threshold API.
HIGH = DECISIVE_THRESHOLD
LOW = ROUTING_THRESHOLD


def run_static(sample: Sample) -> StaticResult:
    return analyze_code(sample.code)


def run_dynamic(sample: Sample, timeout_s: float = 2.0) -> DynamicResult:
    return run_sandbox(sample, timeout_s=timeout_s)


def has_oracle(sample: Sample) -> bool:
    """Whether the sample carries an answer the sandbox can check against.

    Without an oracle the sandbox can only notice that the code *raised* an
    exception; it cannot notice a wrong answer.  Such a sample is therefore
    not worth a sandbox run unless the static stage is already suspicious.
    """
    if sample.mode == "call":
        return bool(sample.fn_name)
    return sample.expected_stdout is not None


def run_cascade(
    sample: Sample,
    timeout_s: float = 2.0,
    high: float = DECISIVE_THRESHOLD,
    low: float = ROUTING_THRESHOLD,
) -> CascadeResult:
    started = time.perf_counter()
    static = analyze_code(sample.code)

    # The static stage takes well under a millisecond, so subtracting it
    # from the sandbox budget would be a no-op with a misleading name.  The
    # sandbox simply gets the full budget.
    if static.decisive_score >= high:
        # Provably wrong: no need to spend a sandbox run on it.
        return CascadeResult(
            predicted=True,
            used_sandbox=False,
            static=static,
            dynamic=None,
            elapsed_ms=(time.perf_counter() - started) * 1000,
            decision="static_decisive",
        )

    oracle = has_oracle(sample)
    if not oracle and static.routing_score < low:
        # Nothing suspicious and no way to check the answer: let it pass.
        return CascadeResult(
            predicted=False,
            used_sandbox=False,
            static=static,
            dynamic=None,
            elapsed_ms=(time.perf_counter() - started) * 1000,
            decision="static_clear",
        )

    dynamic = run_sandbox(sample, timeout_s=timeout_s)
    return CascadeResult(
        predicted=dynamic.predicted,
        used_sandbox=True,
        static=static,
        dynamic=dynamic,
        elapsed_ms=(time.perf_counter() - started) * 1000,
        decision="sandbox",
        inconclusive=dynamic.inconclusive,
    )
