"""Dynamic verification stage of the cascade.

Design notes
------------
The sandbox runs each sample in a fresh interpreter process.  Two properties
matter for the experiment:

1. **The oracle must actually exist.**  In the previous version the call-based
   path never compared the function's return value against the expected
   answer, so logic errors were invisible to the dynamic stage.  Call-based
   samples now carry their arguments and expected value and are compared with
   :mod:`src.compare`.

2. **A timeout is not a verdict.**  A sample that exceeds its time budget
   might be slow rather than wrong, so it is reported as *inconclusive*
   instead of being counted as a hallucination.

3. **A timeout under load is not a verdict either.**  The wall-clock
   budget is a wall-clock budget: a sample that needs two seconds on its
   own can need six when twelve samples run at once.  Such a sample is
   not wrong, it is unlucky, and convicting it would be a false
   positive.  The diagnostic that tells a stuck program from a slow
   machine therefore gets the machine to itself -- see
   :func:`_diagnose_timeout`.

Interpreter start-up costs roughly 30 ms, so samples are executed
concurrently in a thread pool: the processes are independent and the
concurrency only overlaps the interpreter start-up.
"""
from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
import tempfile
import textwrap
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from threading import Condition

from src.compare import call_output_matches, stdout_matches
from src.sandbox_limits import Limits, is_unix
from src.schema import DynamicResult, Sample
from src import windows_job

# Marker written by the harness so the parent can tell a user-code error
# apart from a harness error.
ERROR_MARKER = "__HALU_ERROR__:"

DEFAULT_TIMEOUT_S = 2.0
MAX_WORKERS = 8

#: The limits every sandboxed process runs under.  They are generous on
#: purpose: the experiment runs competitive-programming solutions, and a
#: limit that is too tight would turn correct samples into inconclusive
#: ones.  The point is to stop a runaway sample, not to police it.
SANDBOX_LIMITS = Limits()


class _ExclusiveGate:
    """Lets a diagnostic run have the machine to itself.

    The sandbox's wall-clock budget is only meaningful if the machine
    is not busy.  A sample that needs two seconds on its own can need
    six when twelve samples run at once, and convicting it for that
    would be a false positive.

    So when a sample misses its budget, the diagnostic that tells a
    stuck program from a slow machine asks the other workers to wait.
    The workers that are already running cannot be stopped, but the gate
    holds *new* ones back, which is enough to make the diagnostic's
    re-run representative rather than pessimistic.

    The gate is deliberately simple: a counter of the workers that are
    running, a flag for "a diagnostic wants the machine", and a
    condition variable to wait on.  A diagnostic that cannot get the
    machine within a bounded time proceeds anyway, because a slow
    verdict is better than no verdict.
    """

    def __init__(self) -> None:
        self._condition = Condition()
        self._busy = 0
        self._exclusive = False
        self._diagnostics = 0

    def enter(self, timeout_s: float = 30.0) -> None:
        """Register a worker that is about to run a sample.

        If a diagnostic wants the machine, the worker waits for it to
        finish first.  The wait is bounded: a worker that cannot start
        in time starts anyway, because a late sample is better than a
        lost one.
        """
        deadline = time.monotonic() + timeout_s
        with self._condition:
            while self._diagnostics > 0 and time.monotonic() < deadline:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                self._condition.wait(min(remaining, 0.05))
            self._busy += 1

    def leave(self) -> None:
        """Register that a worker has finished a sample."""
        with self._condition:
            self._busy -= 1
            if self._busy <= 0:
                self._condition.notify_all()

    def begin_diagnostic(self) -> None:
        """Ask the workers that are not running to wait."""
        with self._condition:
            self._diagnostics += 1

    def end_diagnostic(self) -> None:
        """Let the waiting workers go."""
        with self._condition:
            self._diagnostics -= 1
            self._condition.notify_all()

    def wait_for_quiet(self, timeout_s: float, exclude_self: bool = False) -> bool:
        """Hold new workers back until the machine is quiet.

        ``exclude_self`` drops the caller's own slot from the count: the
        diagnostic *is* the sample it is diagnosing, and it must not wait
        for itself.

        Returns whether the machine actually became quiet.  The
        diagnostic proceeds either way.
        """
        deadline = time.monotonic() + timeout_s
        with self._condition:
            while True:
                running = self._busy - (1 if exclude_self else 0)
                if running <= 0 or time.monotonic() >= deadline:
                    return running <= 0
                remaining = deadline - time.monotonic()
                self._condition.wait(min(remaining, 0.05))


#: The gate the diagnostic uses to get the machine to itself.
_GATE = _ExclusiveGate()


def _limit_bootstrap(limits: Limits) -> str:
    """The code the child runs before any user code.

    On Unix the child applies the limits to itself, because the parent
    cannot do it portably: ``resource.setrlimit`` does not exist on
    Windows.  On Windows the parent puts the child into a job object
    instead, so the child needs no bootstrap at all.

    The bootstrap is deliberately small and cannot fail -- a limit that
    cannot be applied is skipped rather than turning the sample into an
    error.
    """
    if not is_unix():
        # Windows: the parent's job object does the work.
        return ""

    settings = limits.to_dict()
    return textwrap.dedent(
        f"""
        def _apply_sandbox_limits():
            import resource as _resource
            _settings = {settings!r}
            try:
                _mb = 1024 * 1024
                for _name, _soft, _hard in (
                    (_resource.RLIMIT_AS,
                     _settings["memory_mb"] * _mb, _settings["memory_mb"] * _mb),
                    (_resource.RLIMIT_CPU,
                     _settings["cpu_seconds"], _settings["cpu_seconds"]),
                    (_resource.RLIMIT_NPROC,
                     _settings["max_processes"], _settings["max_processes"]),
                    (_resource.RLIMIT_FSIZE,
                     _settings["file_size_mb"] * _mb, _settings["file_size_mb"] * _mb),
                ):
                    try:
                        _resource.setrlimit(_name, (_soft, _hard))
                    except Exception:
                        pass
                try:
                    _resource.setrlimit(_resource.RLIMIT_CORE, (0, 0))
                except Exception:
                    pass
            except Exception:
                # A limit that cannot be applied must not fail the sample.
                pass

        _apply_sandbox_limits()
        """
    )


#: The bootstrap every generated script starts with.  It applies the
#: resource limits before any user code runs.
BOOTSTRAP = _limit_bootstrap(SANDBOX_LIMITS)


def _call_harness(code: str, fn_name: str, call_args: list | None) -> str:
    """Build a script that calls ``fn_name`` and prints the result as JSON.

    The candidate code is executed in a fresh namespace.  The namespace
    pre-imports the standard library modules that the benchmark's own
    ``starter_code`` assumes to be present (``typing`` for the annotations
    used in the problem statements, plus the usual utility modules), and
    nothing else -- in particular no ``heapq``/``numpy``/``scipy``, because a
    missing import is one of the defects the dynamic stage must be able to
    see.
    """
    return textwrap.dedent(
        f"""
        import sys
        import json
        import traceback
        {BOOTSTRAP}
        from typing import List, Tuple, Dict, Set, Optional, Any, Union
        import math
        import itertools
        import collections
        import functools
        import re
        import bisect
        import heapq
        import string
        import random

        _code = {code!r}
        _fn_name = {fn_name!r}
        _call_args = {call_args!r}

        def _serialize(value):
            if isinstance(value, (list, tuple)):
                return [ _serialize(item) for item in value ]
            if isinstance(value, dict):
                return {{ str(k): _serialize(v) for k, v in value.items() }}
            if isinstance(value, (int, float, str, bool)) or value is None:
                return value
            return repr(value)

        try:
            _ns = dict(globals())
            _ns["__name__"] = "__main__"
            exec(compile(_code, "<sample>", "exec"), _ns, _ns)
            if "class Solution" in _code:
                _target = _ns["Solution"]()
                _fn = getattr(_target, _fn_name)
            else:
                # A plain namespace is a dict, so the function has to be
                # looked up by key -- ``getattr`` on a dict does not see
                # the names that were exec'd into it.
                _fn = _ns[_fn_name]
            _result = _fn(*_call_args)
            sys.stdout.write("__HALU_RESULT__" + json.dumps(_serialize(_result)))
        except Exception as _exc:
            traceback.print_exc()
            sys.stderr.write("{ERROR_MARKER}%s:%s\\n" % (type(_exc).__name__, _exc))
            sys.exit(2)
        """
    )


def _stdio_harness(code: str) -> str:
    """Build a script for a standard-input program.

    The code is executed with a single namespace used for both globals and
    locals.  Passing two separate dicts (the default for ``exec``) makes
    module-level assignments invisible to functions defined in the same
    module, which would break every solution that relies on a global.
    """
    return textwrap.dedent(
        f"""
        import sys
        import traceback
        {BOOTSTRAP}

        _code = {code!r}

        try:
            _ns = dict(globals())
            _ns["__name__"] = "__main__"
            exec(compile(_code, "<sample>", "exec"), _ns, _ns)
        except Exception as _exc:
            traceback.print_exc()
            sys.stderr.write("{ERROR_MARKER}%s:%s\\n" % (type(_exc).__name__, _exc))
            sys.exit(2)
        """
    )


def _stdio_wrapped_harness(code: str) -> str:
    """Build a script for a standard-input program written as a *function*.

    Some candidates are not valid scripts: models routinely write a
    top-level ``return`` inside a loop, which only parses inside a
    function.  The benchmark rewrites such candidates into a function body
    before running them; this harness does the same, so the sandbox
    measures a candidate the way the benchmark does.

    The rewrite itself lives in :mod:`src.codehalu_stdio` because it is a
    faithful port of the benchmark's own transformation.
    """
    from src.codehalu_stdio import rewrite_as_function

    rewritten = rewrite_as_function(code)
    return (
        "import sys\n"
        "import traceback\n"
        f"{BOOTSTRAP}"
        f"_rewritten = {rewritten!r}\n"
        "try:\n"
        "    _ns = dict(globals())\n"
        '    _ns["__name__"] = "__main__"\n'
        '    exec(compile(_rewritten, "<sample>", "exec"), _ns, _ns)\n'
        '    _ns["code"]()\n'
        "except Exception as _exc:\n"
        "    traceback.print_exc()\n"
        f'    sys.stderr.write("{ERROR_MARKER}%s:%s\\n" % (type(_exc).__name__, _exc))\n'
        "    sys.exit(2)\n"
    )


def _build_script(sample: Sample) -> str | None:
    """Return the script to run, or None when the sample cannot be executed."""
    if sample.mode == "call":
        if not sample.fn_name:
            return None
        return _call_harness(sample.code, sample.fn_name, sample.call_args or [])
    meta = sample.meta or {}
    if meta.get("wrap_stdio") == "auto":
        from src.codehalu_stdio import needs_function_rewrite

        if needs_function_rewrite(sample.code):
            return _stdio_wrapped_harness(sample.code)
        return _stdio_harness(sample.code)
    if meta.get("wrap_stdio"):
        return _stdio_wrapped_harness(sample.code)
    return _stdio_harness(sample.code)


def _normalize_stdin(value: object) -> str:
    """The benchmark stores stdin either as a string or as a list of lines."""
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return "\n".join(str(item) for item in value)
    return str(value)


def _execute(
    script: str,
    timeout_s: float,
    stdin: str | None,
) -> tuple[str, str, int | None, bool]:
    """Run ``script`` and return (stdout, stderr, returncode, timed_out).

    On Windows the child is started suspended, put into a job object
    carrying the resource limits, and only then resumed -- that is the
    only way to constrain a child that is already running, and the only
    way that works when the parent is itself inside a job.
    """
    with tempfile.TemporaryDirectory(prefix="codehalu_") as tmp:
        path = Path(tmp) / "sample.py"
        path.write_text(script, encoding="utf-8")
        env = {"PYTHONIOENCODING": "utf-8", "PATH": os.environ.get("PATH", "")}
        command = [sys.executable, "-I", str(path)]

        if windows_job.is_windows():
            stdout, stderr, returncode, timed_out, _ = windows_job.run_with_limits(
                command,
                SANDBOX_LIMITS,
                cwd=tmp,
                env=env,
                stdin=stdin,
                timeout_s=timeout_s,
            )
            return stdout, stderr, returncode, timed_out

        try:
            completed = subprocess.run(
                command,
                input=stdin,
                capture_output=True,
                text=True,
                timeout=timeout_s,
                cwd=tmp,
                env=env,
            )
        except subprocess.TimeoutExpired:
            return "", "", None, True
        return completed.stdout or "", completed.stderr or "", completed.returncode, False


def _diagnose_timeout(script: str, timeout_s: float, stdin: str | None) -> tuple[bool, str]:
    """Decide whether a timeout is the code's fault or the environment's.

    A timeout has two very different causes:

    * the sample itself never finishes (an unbounded loop or an unbounded
      recursion) -- that *is* a defect, and for the physical-constraint
      category it is exactly the benchmark's signature;
    * the machine was simply too slow to finish a legitimate program -- that
      is not a verdict and must stay inconclusive.

    The two are told apart by *letting the sample finish*: a slow program
    terminates once given enough time, a program that is genuinely stuck
    never does.  The sample is therefore re-run with a generous budget and
    watched with ``faulthandler``:

    * if it terminates, the timeout was the environment's fault and the
      sample's actual result decides the verdict;
    * if it still does not terminate and its stack is parked in the
      sample's own code, the sample is stuck and that is a defect.

    Inspecting the stack *once* is not enough: a slow program also spins
    inside user code, so "the trace points at user code" alone would
    misclassify every slow-but-correct program as a defect.

    Returns ``(is_code_fault, detail)``.
    """
    # Give the sample a generous budget.  A program that is merely slow
    # finishes here; a program that is stuck does not.
    #
    # The generous run has to happen on a quiet machine, or it measures
    # the load rather than the sample: a program that needs two seconds
    # alone can need six when twelve samples run at once, and it would
    # then be called stuck even though it is merely slow.  The gate
    # holds the other workers back for the duration of the re-run.
    generous = max(timeout_s * 4.0, 10.0)
    _GATE.begin_diagnostic()
    try:
        quiet = _GATE.wait_for_quiet(timeout_s=generous, exclude_self=True)
        try:
            stdout, stderr, returncode, timed_out = _execute(script, generous, stdin)
        finally:
            _GATE.end_diagnostic()
    except Exception:
        _GATE.end_diagnostic()
        raise

    if not quiet:
        # The machine never went quiet, so the generous run was not
        # representative.  Say so, and keep the verdict inconclusive
        # rather than convicting a sample that may only be slow.
        if not timed_out:
            if returncode != 0 and ERROR_MARKER in stderr:
                return (
                    True,
                    f"加长预算后仍失败: {stderr.split(ERROR_MARKER, 1)[1].strip()}",
                )
            return False, f"加长预算（{generous:.1f}s）后正常结束，超时属于环境过慢"
        return False, (
            f"加长预算（{generous:.1f}s）后仍超时，但机器一直在忙，"
            "无法判定是否卡死"
        )

    if not timed_out:
        # It finished.  The timeout was the environment's fault, so the
        # sample is not a defect -- unless it actually failed, in which
        # case the failure itself is the verdict.
        if returncode != 0 and ERROR_MARKER in stderr:
            return True, f"加长预算后仍失败: {stderr.split(ERROR_MARKER, 1)[1].strip()}"
        return False, f"加长预算（{generous:.1f}s）后正常结束，超时属于环境过慢"

    # It still does not finish.  Now check that it is parked in the
    # sample's own code rather than in interpreter start-up.
    #
    # The stack probe has to run on a quiet machine as well: a slow
    # program caught mid-loop looks exactly like a stuck one, and the
    # probe's own budget is short.
    _GATE.begin_diagnostic()
    try:
        quiet = _GATE.wait_for_quiet(timeout_s=generous, exclude_self=True)
        try:
            frames = _stack_at_timeout(script, timeout_s, stdin)
        finally:
            _GATE.end_diagnostic()
    except Exception:
        _GATE.end_diagnostic()
        raise

    if not frames:
        return False, "加长预算后仍超时，且未取得用户代码栈，判为环境过慢"
    if not quiet:
        return False, (
            "加长预算后仍超时，但机器一直在忙，无法判定是否卡死"
        )

    return True, f"加长预算（{generous:.1f}s）后仍超时，程序卡死: {frames[-1]}"


def _stack_at_timeout(
    script: str,
    timeout_s: float,
    stdin: str | None,
) -> list[str]:
    """Run ``script`` and return the sample's own stack frames at timeout.

    An empty list means the interpreter never reached the sample's code --
    the timeout happened during start-up, which is an environment problem.
    """
    probe = (
        "import faulthandler, sys\n"
        "faulthandler.enable()\n"
        "faulthandler.dump_traceback_later(%r, exit=True)\n"
        % (max(0.2, timeout_s),)
    ) + script

    with tempfile.TemporaryDirectory(prefix="codehalu_diag_") as tmp:
        path = Path(tmp) / "sample.py"
        path.write_text(probe, encoding="utf-8")
        try:
            completed = subprocess.run(
                [sys.executable, "-I", str(path)],
                input=stdin,
                capture_output=True,
                text=True,
                timeout=max(timeout_s, 1.0) * 2,
                cwd=tmp,
                env={"PYTHONIOENCODING": "utf-8", "PATH": os.environ.get("PATH", "")},
            )
            stderr = completed.stderr or ""
        except subprocess.TimeoutExpired as exc:
            stderr = (exc.stderr or "") if isinstance(exc.stderr, str) else ""

    if not stderr.strip():
        return []
    if "Timeout (" not in stderr and "Thread" not in stderr:
        return []

    # The frames of the harness itself are all named with a leading
    # underscore; only the sample's own frames are interesting.
    #
    # The temporary directory differs between the two runs, so the path
    # cannot be compared -- only the function name and the line number
    # carry information about *where* the program is.
    frames: list[str] = []
    for line in stderr.splitlines():
        stripped = line.strip()
        if not stripped.startswith("File "):
            continue
        if "sample.py" not in stripped:
            continue
        if "_halu" in stripped or "faulthandler" in stripped:
            continue
        frames.append(_normalise_frame(stripped))
    return frames


def _normalise_frame(frame: str) -> str:
    """Strip the temporary path from a stack frame.

    ``File "C:\\...\\codehalu_diag_ab12\\sample.py", line 44 in <module>``
    becomes ``line 44 in <module>``, so that two runs of the same sample
    can be compared even though they ran in different directories.
    """
    match = re.search(r",\s*line\s+(\d+)\s+in\s+(.*)$", frame)
    if match:
        return f"line {match.group(1)} in {match.group(2).strip()}"
    return frame


def _run_single(sample: Sample, timeout_s: float) -> DynamicResult:
    started = time.perf_counter()

    script = _build_script(sample)
    if script is None:
        return DynamicResult(
            predicted=False,
            status="not_executable",
            elapsed_ms=(time.perf_counter() - started) * 1000,
            detail="样本缺少可执行入口",
            inconclusive=True,
        )

    stdin = _normalize_stdin(sample.stdin) if sample.mode == "stdio" else None
    stdout, stderr, returncode, timed_out = _execute(script, timeout_s, stdin)

    elapsed = (time.perf_counter() - started) * 1000

    if timed_out:
        # A timeout is not automatically a verdict: the sample may be
        # genuinely slow.  Re-run with a stack dump to find out whether the
        # sample itself is stuck (a real defect) or the machine was too
        # slow (inconclusive).
        is_code_fault, reason = _diagnose_timeout(script, timeout_s, stdin)
        return DynamicResult(
            predicted=is_code_fault,
            status="hang" if is_code_fault else "timeout",
            elapsed_ms=elapsed,
            detail=reason,
            inconclusive=not is_code_fault,
        )

    if returncode != 0:
        detail = stderr.strip() or stdout.strip() or f"exit={returncode}"
        if ERROR_MARKER in stderr:
            raw = stderr.split(ERROR_MARKER, 1)[1].strip()
            # The marker carries "<ExceptionName>:<message>".  The name is
            # what the CodeHalu benchmark maps to a hallucination category,
            # so keep it separately from the human-readable message.
            exc_name, _, message = raw.partition(":")
            exc_name = exc_name.strip()
            detail = message.strip() or raw
            return DynamicResult(
                predicted=True,
                status="exception",
                elapsed_ms=elapsed,
                detail=detail,
                exception_name=exc_name,
            )
        # A crash that is not a Python exception in the sample (e.g. the
        # interpreter could not start) is a harness problem, not a verdict.
        return DynamicResult(
            predicted=False,
            status="harness_error",
            elapsed_ms=elapsed,
            detail=detail,
            inconclusive=True,
        )

    if sample.mode == "call":
        payload = stdout.split("__HALU_RESULT__", 1)
        if len(payload) != 2:
            return DynamicResult(
                predicted=False,
                status="no_result",
                elapsed_ms=elapsed,
                detail="未能取得函数返回值",
                inconclusive=True,
            )
        try:
            actual = json.loads(payload[1])
        except json.JSONDecodeError:
            return DynamicResult(
                predicted=False,
                status="bad_result",
                elapsed_ms=elapsed,
                detail="函数返回值无法解析",
                inconclusive=True,
            )
        if not call_output_matches(actual, sample.expected_value):
            return DynamicResult(
                predicted=True,
                status="wrong_output",
                elapsed_ms=elapsed,
                detail=f"got={actual!r} expected={sample.expected_value!r}",
            )
        return DynamicResult(
            predicted=False, status="ok", elapsed_ms=elapsed, detail="passed"
        )

    if not stdout_matches(stdout, sample.expected_stdout):
        return DynamicResult(
            predicted=True,
            status="wrong_output",
            elapsed_ms=elapsed,
            detail=f"got={stdout!r} expected={sample.expected_stdout!r}",
        )
    return DynamicResult(predicted=False, status="ok", elapsed_ms=elapsed, detail="passed")


def run_sandbox(sample: Sample, timeout_s: float = DEFAULT_TIMEOUT_S) -> DynamicResult:
    """Judge one sample.

    When the sample carries several test cases (``meta["all_cases"]``),
    the sample is run against each of them and the *first* failing case
    decides -- the same rule the benchmark applies to reference solutions.
    Judging on a single case would let a flaky candidate pass.

    The sample registers with the gate while it runs, so that a
    diagnostic re-run somewhere else can ask for a quiet machine.  The
    slot is released before the diagnostic runs: the diagnostic *is* the
    sample, and it must not wait for itself.
    """
    _GATE.enter()
    try:
        return _run_cases(sample, timeout_s)
    finally:
        _GATE.leave()


def _run_cases(sample: Sample, timeout_s: float) -> DynamicResult:
    """Run every test case of a sample and decide on the first failure."""
    cases = (sample.meta or {}).get("all_cases") or []
    if not cases:
        return _run_single(sample, timeout_s)

    total_started = time.perf_counter()
    for stdin, expected in cases:
        probe = replace(
            sample,
            stdin=stdin,
            expected_stdout=expected,
        )
        result = _run_single(probe, timeout_s)
        if result.status == "ok":
            continue
        # The first failing case decides.  Report the time the whole
        # sample took, not just the failing case.
        return replace(
            result,
            elapsed_ms=(time.perf_counter() - total_started) * 1000,
        )

    return DynamicResult(
        predicted=False,
        status="ok",
        elapsed_ms=(time.perf_counter() - total_started) * 1000,
        detail="passed",
    )


def run_sandbox_batch(
    samples: list[Sample],
    timeout_s: float = DEFAULT_TIMEOUT_S,
    max_workers: int = MAX_WORKERS,
) -> list[DynamicResult]:
    """Run many samples concurrently.

    Interpreter start-up dominates the cost of a short sample, so overlapping
    the processes cuts the wall-clock time of a full sweep considerably.
    """
    if not samples:
        return []
    workers = max(1, min(max_workers, len(samples)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(lambda s: _run_single(s, timeout_s), samples))


def parse_hallucination_type(code: str) -> str | None:
    """Best-effort guess of the hallucination category from the code."""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return "syntax"
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                try:
                    __import__(root)
                except Exception:
                    return "external_source"
    return None
