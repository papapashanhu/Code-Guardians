"""Run all the test cases of a sample in a single process.

Why this module exists
-----------------------
The measurement on the real-LLM data settled the budget question: a
sample needs **three** test cases to reach full recall (a one-case
budget misses 7.5% of the defects, a two-case budget 1.7%, a
three-case budget none).  So the case count cannot be cut without
losing accuracy.

The cost, however, can be cut.  Every case used to run in its own
process, and a process costs about 33ms of interpreter start-up out of
the 55ms a case takes in total -- roughly 60% of the cost of a case is
paid before the candidate's own code runs at all.

So the cases are run together: one process, one interpreter, and the
candidate is executed once per case inside it, each time with a fresh
namespace and a fresh ``sys.stdin`` / ``sys.stdout``.  The verdicts
are identical to the per-process ones -- the comparison is done by
:func:`src.compare.stdout_matches`, the same function the per-process
path uses -- but the start-up is paid once.

Fidelity
--------
Running several cases in one process is only legitimate if a case
cannot see what the previous case did.  Three things could leak, and
all three are closed:

* **namespace state** -- every case gets a fresh namespace, so a
  global the candidate set in case 0 is not visible in case 1;
* **the standard streams** -- ``sys.stdin`` and ``sys.stdout`` are
  redirected to buffers around each case and restored afterwards;
* **the interpreter's globals** -- the candidate is executed in a
  namespace holding only what the per-process harness held
  (``sys``, ``traceback``, ``__name__``, ``__file__``, the builtins),
  so a candidate that uses ``json`` without importing it still fails
  with a ``NameError``, exactly as it would in its own process.

What is *not* isolated is the module cache and the state of the
standard library: ``random`` without a seed draws different numbers
in a batch than it would in separate processes.  That affects only
candidates whose output depends on unseeded randomness, for which the
benchmark's expected output is unreliable anyway.

A case that hangs
-----------------
A case that never terminates would hang the whole batch, so the batch
is given a budget proportional to its case count and, when it is
exceeded, the cases that did not finish are re-run individually
through the ordinary per-process path -- which enforces a per-case
timeout and can tell a stuck program from a slow machine.  Hangs are
rare (one sample in eight hundred), so the fallback costs little.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Optional

from src.schema import DynamicResult, Sample

ROOT = Path(__file__).resolve().parents[1]

#: The status a case has when the candidate ran to completion and its
#: output matched the expected one.
STATUS_OK = "ok"

#: The status of a case that produced the wrong answer.
STATUS_WRONG_OUTPUT = "wrong_output"

#: The status of a case that made the candidate raise.
STATUS_EXCEPTION = "exception"

#: The status of a case the harness could not judge -- the candidate
#: exited with a non-zero status of its own, for instance.
STATUS_HARNESS_ERROR = "harness_error"

#: Counters describing how the batched runner behaved.  The batch is
#: only worth its complexity if it finishes the cases itself; every
#: case it has to re-run through the per-process path costs a separate
#: interpreter start-up and cancels the saving.
STATS = {"batches": 0, "cases_in": 0, "records_out": 0, "fallbacks": 0}


def _needs_rewrite(code: str) -> bool:
    """Whether the candidate has to be rewritten to be runnable."""
    from src.codehalu_stdio import needs_function_rewrite

    return needs_function_rewrite(code)


def _build_child_script(
    sample: Sample,
    cases: list,
    result_path: str,
    rewrite: bool,
    case_timeout: float = 5.0,
    tmpdir: str = "",
    stop_after_failures: int = 0,
) -> str:
    """Build the script that runs every case in this process.

    The candidate's source is embedded as a literal, the same way the
    per-process harness embeds it, so the child does not have to read
    anything from disk.
    """
    code = sample.code
    rewritten = None
    if rewrite:
        from src.codehalu_stdio import rewrite_as_function

        rewritten = rewrite_as_function(code)

    payload = [
        {
            "stdin": stdin if isinstance(stdin, str) else str(stdin or ""),
            "expected": expected,
        }
        for stdin, expected in cases
    ]

    return f'''
import io
import json
import os
import sys
import threading
import traceback

sys.path.insert(0, {str(ROOT)!r})
from src.compare import stdout_matches

# The status names are repeated here rather than imported: the child
# runs on its own, and a name it cannot resolve would kill the whole
# batch.
_STATUS_OK = {STATUS_OK!r}
_STATUS_WRONG_OUTPUT = {STATUS_WRONG_OUTPUT!r}
_STATUS_EXCEPTION = {STATUS_EXCEPTION!r}
_STATUS_HARNESS_ERROR = {STATUS_HARNESS_ERROR!r}

_CODE = {code!r}
_REWRITTEN = {rewritten!r}
_CASES = {payload!r}
_COMPILED = compile(_REWRITTEN if _REWRITTEN is not None else _CODE, "<sample>", "exec")
_RESULT_PATH = {result_path!r}
_SAMPLE_PATH = {str(Path(result_path).with_name("sample.py"))!r}
_CASE_TIMEOUT = {case_timeout!r}
_TMPDIR = {tmpdir!r}

# The saved descriptors, so the redirection can be undone.
_SAVED = {{}}


def _redirect(fd, handle):
    """Point a file descriptor at an open file.

    ``os.dup2`` moves the descriptor itself, so a candidate that reads
    descriptor 0 -- ``open(0).read()`` -- sees the case's input, and
    a candidate that writes to descriptor 1 writes into the case's
    output file.
    """
    if fd not in _SAVED:
        _SAVED[fd] = os.dup(fd)
    os.dup2(handle.fileno(), fd)


def _restore(fd):
    """Undo a redirection."""
    saved = _SAVED.pop(fd, None)
    if saved is not None:
        os.dup2(saved, fd)
        os.close(saved)


def _redirect_stdout(out_handle):
    """Point every way of writing output at the case's output file.

    A candidate may write through ``sys.stdout``, through descriptor 1,
    or -- the case that caught this out -- through ``sys.__stdout__``.
    The last one is what a candidate that buffers its output and
    flushes it in an ``atexit`` handler uses, so it has to follow the
    redirect as well.
    """
    _redirect(1, out_handle)
    sys.stdout = out_handle
    sys.__stdout__ = out_handle


def _flush_exit_handlers(out_handle):
    """Run the ``atexit`` handlers registered by the candidate.

    A candidate that buffers its output and writes it in an ``atexit``
    handler -- a pattern models use often -- produces its output only
    when the process exits.  In a batch the process outlives the case,
    so the handler has to be run at the end of the case instead, or
    the output would be attributed to the wrong case, or lost.
    """
    import atexit

    try:
        atexit._run_exitfuncs()
    except BaseException:
        # A failing exit handler must not turn into a verdict; the
        # output it was supposed to write is simply missing.
        pass


def _namespace():
    """A namespace that holds what the per-process harness held.

    The candidate must not be able to see the machinery of this
    harness -- a candidate that uses ``json`` without importing it has
    to fail with a ``NameError``, because that failure is one of the
    defects the dynamic stage is supposed to find.
    """
    return {{
        "__name__": "__main__",
        "__file__": _SAMPLE_PATH,
        "__builtins__": __builtins__,
        "sys": sys,
        "traceback": traceback,
    }}


def _emit(record):
    """Append one result, and flush it so a timeout still leaves it."""
    with open(_RESULT_PATH, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\\n")
        handle.flush()


def _watchdog():
    """Kill this process when the current case overruns its budget.

    The per-process path enforces a timeout on the *parent* side, and
    the parent then re-runs the sample to tell a stuck program from a
    slow machine.  In a batch the parent cannot do that for one case
    without losing the others, so the child polices itself: a watchdog
    thread ends the whole child when a case overruns, and the parent
    re-runs the missing cases one by one -- exactly the fallback the
    batch already had.
    """
    def _kill():
        os._exit(3)

    timer = threading.Timer(_CASE_TIMEOUT, _kill)
    timer.daemon = True
    timer.start()
    return timer


def _run_case(index):
    """Run one case and return its record.

    The case's input and output go through **real file descriptors**,
    not through ``sys.stdin`` / ``sys.stdout``.  A candidate that reads
    file descriptor 0 directly -- ``open(0).read()`` is common in
    competitive programming -- has to see the case's input there, and
    in the per-process path it does, because the harness pipes the
    input into the child's descriptor 0.  Redirecting ``sys.stdin``
    would leave descriptor 0 pointing at the parent's DEVNULL, and the
    candidate would read nothing.
    """
    case = _CASES[index]

    stdin_path = _TMPDIR + "/case_{0}_in.txt".format(index)
    stdout_path = _TMPDIR + "/case_{0}_out.txt".format(index)
    with open(stdin_path, "w", encoding="utf-8") as handle:
        handle.write(case["stdin"])

    status = _STATUS_OK
    exception_name = ""
    detail = ""

    timer = _watchdog()
    real_stdin = sys.stdin
    real_stdout = sys.stdout
    real_dunder_stdout = sys.__stdout__
    try:
        with open(stdin_path, "r", encoding="utf-8") as in_handle, \\
                open(stdout_path, "w", encoding="utf-8") as out_handle:
            # The descriptors *and* the stream objects are all pointed
            # at the case's files: a candidate may read the input
            # through ``sys.stdin``, through ``input()``, or through
            # descriptor 0 directly, and it may write through
            # ``sys.stdout``, through descriptor 1, or through
            # ``sys.__stdout__``.  Only redirecting the descriptors
            # would leave ``print()`` writing into the parent's pipe.
            _redirect(0, in_handle)
            _redirect_stdout(out_handle)
            sys.stdin = in_handle
            try:
                namespace = _namespace()
                if _REWRITTEN is not None:
                    exec(_COMPILED, namespace, namespace)
                    namespace["code"]()
                else:
                    exec(_COMPILED, namespace, namespace)
            finally:
                _flush_exit_handlers(out_handle)
                sys.stdout.flush()
                out_handle.flush()
                sys.stdin = real_stdin
                sys.stdout = real_stdout
                sys.__stdout__ = real_dunder_stdout
                _restore(0)
                _restore(1)
    except SystemExit as exc:
        # The per-process harness lets a SystemExit through: the process
        # exits with its code and the parent sees a non-zero exit
        # without the error marker, which is a harness problem rather
        # than a verdict.
        code = exc.code
        if code not in (0, None):
            status = _STATUS_HARNESS_ERROR
            detail = "SystemExit({0!r})".format(code)
    except BaseException as exc:
        status = _STATUS_EXCEPTION
        exception_name = type(exc).__name__
        detail = str(exc)
    finally:
        timer.cancel()

    produced = ""
    try:
        with open(stdout_path, "r", encoding="utf-8") as handle:
            produced = handle.read()
    except OSError:
        produced = ""

    if status == _STATUS_OK:
        try:
            matched = stdout_matches(produced, case["expected"])
        except Exception:
            matched = False
        if not matched:
            status = _STATUS_WRONG_OUTPUT
            detail = "output differs from the expected output"

    return {{
        "index": index,
        "status": status,
        "stdout": produced,
        "exception_name": exception_name,
        "detail": detail,
    }}


_failures = 0
for _index in range(len(_CASES)):
    _record = _run_case(_index)
    _emit(_record)
    if _record["status"] in (_STATUS_WRONG_OUTPUT, _STATUS_EXCEPTION):
        _failures += 1
    if {stop_after_failures!r} > 0 and _failures >= {stop_after_failures!r}:
        break
'''


def _read_records(path: str) -> list[dict]:
    """Read the records a child wrote, ignoring a truncated last line."""
    if not os.path.exists(path):
        return []
    records: list[dict] = []
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError:
            # A killed child can leave a half-written line.
            continue
    return records


def _fallback_case(
    sample: Sample,
    stdin: str,
    expected,
    timeout_s: float,
) -> dict:
    """Judge one case through the ordinary per-process path.

    Used for the cases a batched run could not finish -- typically
    because one of them hung.
    """
    from src.sandbox import _run_single

    meta = dict(sample.meta or {})
    meta.pop("all_cases", None)
    meta["wrap_stdio"] = "auto"
    probe = Sample(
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
    result = _run_single(probe, timeout_s)
    status = {
        "ok": STATUS_OK,
        "wrong_output": STATUS_WRONG_OUTPUT,
        "exception": STATUS_EXCEPTION,
        "hang": STATUS_EXCEPTION,
    }.get(result.status, STATUS_HARNESS_ERROR)
    return {
        "index": -1,
        "status": status,
        "stdout": "",
        "exception_name": result.exception_name,
        "detail": result.detail,
        "inconclusive": result.inconclusive,
    }


def run_cases_batched(
    sample: Sample,
    cases: list,
    timeout_s: float = 2.0,
    generous_factor: float = 4.0,
    stop_after_failures: int = 0,
) -> list[dict]:
    """Run every case of a sample in one process.

    Returns one record per case, in order.  A case that the batched
    run could not finish is judged by the per-process path instead, so
    the returned list has one entry per case unless ``stop_after_failures``
    confirmed failures have been observed.  A positive threshold enables
    intentional early termination; zero preserves full diagnostic execution.

    ``timeout_s`` is the *nominal* budget, the same one the per-process
    path uses.  The batch gives each case a generous multiple of it,
    because a candidate that merely runs slowly is not a defect and
    the batch has no second chance to decide that.
    """
    if not cases:
        return []

    from src.sandbox import _execute

    case_timeout = max(timeout_s, 1.0) * generous_factor

    tmpdir = tempfile.mkdtemp(prefix="halu_batch_")
    result_path = str(Path(tmpdir) / "results.jsonl")

    script = _build_child_script(
        sample,
        cases,
        result_path,
        _needs_rewrite(sample.code),
        case_timeout=case_timeout,
        tmpdir=tmpdir,
        stop_after_failures=stop_after_failures,
    )

    # The batch runs several cases in one process, so it gets a budget
    # proportional to their number.  The child's own watchdog enforces
    # the per-case limit, so this budget only has to cover the cases
    # plus the start-up.
    #
    # The per-case limit is *generous*, not the sample's nominal
    # timeout.  A candidate that merely runs slowly is not a defect,
    # and the per-process path decides that by re-running it with a
    # longer budget.  Inside the batch there is no second chance: the
    # case is either judged or it is handed to the per-process path,
    # where the same contention makes the diagnostic unreliable.  So
    # the batch gives a slow case the time it needs and lets the
    # comparison decide, rather than turning slowness into a verdict.
    total_timeout = case_timeout * max(1, len(cases)) + 10.0

    started = time.perf_counter()
    try:
        _execute(script, total_timeout, None)
    finally:
        elapsed = (time.perf_counter() - started) * 1000

    records = _read_records(result_path)
    shutil.rmtree(tmpdir, ignore_errors=True)

    STATS["batches"] += 1
    STATS["cases_in"] += len(cases)
    STATS["records_out"] += len(records)

    stopped = stop_after_failures > 0 and sum(
        r.get("status") in (STATUS_WRONG_OUTPUT, STATUS_EXCEPTION)
        and not r.get("inconclusive", False)
        for r in records
    ) >= stop_after_failures
    if len(records) == len(cases) or stopped:
        for index, record in enumerate(records):
            record["index"] = index
            record["elapsed_ms"] = elapsed / max(1, len(records))
        return records

    # The batch did not finish every case.  Re-run the missing ones
    # through the per-process path, which can tell a stuck program from
    # a slow machine.
    out: list[dict] = []
    for index, record in enumerate(records):
        record["index"] = index
        record["elapsed_ms"] = elapsed / max(1, len(records))
        out.append(record)

    for index in range(len(out), len(cases)):
        if stop_after_failures > 0 and sum(
            r.get("status") in (STATUS_WRONG_OUTPUT, STATUS_EXCEPTION)
            and not r.get("inconclusive", False)
            for r in out
        ) >= stop_after_failures:
            break
        stdin, expected = cases[index]
        fallback = _fallback_case(sample, stdin, expected, timeout_s)
        fallback["index"] = index
        fallback["elapsed_ms"] = fallback.get("elapsed_ms", 0.0)
        out.append(fallback)

    STATS["fallbacks"] += len(out) - len(records)

    return out


def records_to_results(records: list[dict]) -> list[DynamicResult]:
    """Turn the per-case records into the usual dynamic results."""
    results: list[DynamicResult] = []
    for record in records:
        status = record.get("status", STATUS_HARNESS_ERROR)
        failed = status in (STATUS_WRONG_OUTPUT, STATUS_EXCEPTION)
        results.append(
            DynamicResult(
                predicted=failed,
                status=status,
                elapsed_ms=record.get("elapsed_ms", 0.0),
                detail=record.get("detail", ""),
                inconclusive=bool(record.get("inconclusive", False))
                or status == STATUS_HARNESS_ERROR,
                exception_name=record.get("exception_name", ""),
            )
        )
    return results
