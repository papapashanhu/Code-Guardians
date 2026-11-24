"""Windows job objects: the parent's half of the sandbox's resource limits.

Why the parent has to do this on Windows
----------------------------------------
On Unix the child can limit itself with ``resource.setrlimit`` before it
runs any user code.  On Windows there is no such facility: the limits
live in a *job object*, and a process is put into one by the parent.

The interesting part is *when* the child can be put into the job:

* Assigning a process that is already running is refused on Windows 7
  and earlier, but Windows 8 and later allow it -- including a process
  that is itself already inside a job, which is the normal case when
  the experiment runs from a terminal, an editor, or a CI agent.
* Starting the child suspended and assigning it before it runs also
  works, but then the parent has to drive ``CreateProcessW`` by hand,
  which means reimplementing handle inheritance and command-line
  quoting.  That is a lot of surface for very little gain.

So the parent uses ``subprocess.Popen`` and assigns the child to the job
right after it starts.  There is a small window in which the child
could allocate before the assignment lands, which does not matter for
the limits this experiment needs: a memory hog is stopped within
milliseconds, long before it can take the machine down.

What is limited
---------------
memory
    ``JOB_OBJECT_LIMIT_PROCESS_MEMORY`` and ``JOB_OBJECT_LIMIT_JOB_MEMORY``.
    A sample that allocates without bound is killed instead of taking
    the machine down with it.

processes
    ``JOB_OBJECT_LIMIT_ACTIVE_PROCESS``.  A sample that forks cannot
    flood the machine.

cpu time
    Not a job-object limit on Windows: ``JOB_OBJECT_LIMIT_PROCESS_TIME``
    is rejected with ERROR_INVALID_PARAMETER whenever the process is
    already inside a job, which is the normal case.  The CPU limit is
    enforced by the parent's wall-clock timeout, which closes the job
    and with it kills the whole process tree.

On Unix this module does nothing: the child limits itself.
"""
from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass

from src.sandbox_limits import Limits

#: Job-object limit flags.
JOB_OBJECT_LIMIT_ACTIVE_PROCESS = 0x00000008
JOB_OBJECT_LIMIT_JOB_MEMORY = 0x00000200
JOB_OBJECT_LIMIT_PROCESS_MEMORY = 0x00000100
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION = 0x00000400

#: ``JOB_OBJECT_LIMIT_PROCESS_TIME`` is deliberately *not* used; see the
#: module docstring.
JOB_OBJECT_LIMIT_PROCESS_TIME = 0x00000010

JobObjectExtendedLimitInformation = 9


def is_windows() -> bool:
    return sys.platform == "win32"


@dataclass
class _JobInfo:
    handle: object
    applied: list[str]
    failed: str = ""


def _build_structures():
    import ctypes
    from ctypes import wintypes

    class IO_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("ReadOperationCount", ctypes.c_ulonglong),
            ("WriteOperationCount", ctypes.c_ulonglong),
            ("OtherOperationCount", ctypes.c_ulonglong),
            ("ReadTransferCount", ctypes.c_ulonglong),
            ("WriteTransferCount", ctypes.c_ulonglong),
            ("OtherTransferCount", ctypes.c_ulonglong),
        ]

    class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
            ("IoInfo", IO_COUNTERS),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    return JOBOBJECT_EXTENDED_LIMIT_INFORMATION, wintypes


def _create_job(limits: Limits) -> _JobInfo:
    """Create a job object carrying the limits."""
    try:
        import ctypes

        extended, wintypes = _build_structures()
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    except Exception as exc:  # pragma: no cover - platform dependent
        return _JobInfo(handle=None, applied=[], failed=f"no ctypes: {exc}")

    megabyte = 1024 * 1024
    info = extended()
    info.BasicLimitInformation.LimitFlags = (
        JOB_OBJECT_LIMIT_PROCESS_MEMORY
        | JOB_OBJECT_LIMIT_JOB_MEMORY
        | JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        | JOB_OBJECT_LIMIT_ACTIVE_PROCESS
        | JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION
    )
    info.ProcessMemoryLimit = limits.memory_mb * megabyte
    info.JobMemoryLimit = limits.memory_mb * megabyte
    info.BasicLimitInformation.ActiveProcessLimit = limits.max_processes

    try:
        kernel32.CreateJobObjectW.restype = wintypes.HANDLE
        job = kernel32.CreateJobObjectW(None, None)
        if not job:
            return _JobInfo(handle=None, applied=[], failed="CreateJobObjectW failed")
        ok = kernel32.SetInformationJobObject(
            job,
            JobObjectExtendedLimitInformation,
            ctypes.byref(info),
            ctypes.sizeof(info),
        )
        if not ok:
            code = ctypes.get_last_error()
            return _JobInfo(
                handle=None,
                applied=[],
                failed=f"SetInformationJobObject failed (Win32 error {code})",
            )
    except Exception as exc:  # pragma: no cover - platform dependent
        return _JobInfo(handle=None, applied=[], failed=str(exc))

    # The CPU limit is not among the applied ones: Windows rejects
    # JOB_OBJECT_LIMIT_PROCESS_TIME when the process is already inside a
    # job, which is the normal case.  The parent's wall-clock timeout
    # and the job's kill-on-close cover it instead.
    return _JobInfo(handle=job, applied=["memory", "processes"])


def run_with_limits(
    command: list[str],
    limits: Limits,
    cwd: str | None = None,
    env: dict | None = None,
    stdin: str | None = None,
    timeout_s: float = 30.0,
) -> tuple[str, str, int | None, bool, list[str]]:
    """Run ``command`` under the resource limits.

    Returns ``(stdout, stderr, returncode, timed_out, applied_limits)``.
    On Unix the child limits itself and this is a plain ``subprocess.run``.
    """
    if not is_windows():
        try:
            completed = subprocess.run(
                command,
                input=stdin,
                capture_output=True,
                text=True,
                timeout=timeout_s,
                cwd=cwd,
                env=env,
            )
        except subprocess.TimeoutExpired:
            return "", "", None, True, []
        return (
            completed.stdout or "",
            completed.stderr or "",
            completed.returncode,
            False,
            [],
        )

    return _run_windows(command, limits, cwd, env, stdin, timeout_s)


def _run_windows(
    command: list[str],
    limits: Limits,
    cwd: str | None,
    env: dict | None,
    stdin: str | None,
    timeout_s: float,
) -> tuple[str, str, int | None, bool, list[str]]:
    """Start the child and put it into a job object with the limits."""
    import ctypes
    from ctypes import wintypes

    job = _create_job(limits)
    applied = list(job.applied)

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    popen = subprocess.Popen(
        command,
        stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=cwd,
        env=env,
    )

    if job.handle is not None:
        try:
            assigned = bool(
                kernel32.AssignProcessToJobObject(
                    job.handle, wintypes.HANDLE(popen._handle)
                )
            )
        except Exception:
            assigned = False
        if not assigned:
            # Without the job the sample runs unconstrained.  Say so
            # rather than pretend it was limited.
            applied = []

    try:
        # The pipes are binary, so the input has to be bytes.
        payload = stdin.encode("utf-8") if isinstance(stdin, str) else stdin
        out, err = popen.communicate(input=payload, timeout=timeout_s)
        timed_out = False
    except subprocess.TimeoutExpired:
        # Closing the job kills the whole process tree, which is what a
        # timeout has to do: a sample that spawned children must not
        # leave them running.
        if job.handle is not None:
            kernel32.TerminateJobObject(job.handle, 1)
        popen.kill()
        try:
            out, err = popen.communicate(timeout=5)
        except Exception:
            out, err = b"", b""
        timed_out = True

    if job.handle is not None:
        kernel32.CloseHandle(job.handle)

    return (
        _as_text(out),
        _as_text(err),
        popen.returncode,
        timed_out,
        applied,
    )


def _as_text(data) -> str:
    """Decode a pipe's bytes the way ``subprocess.run(text=True)`` would.

    Windows pipes end their lines with CRLF, while the benchmark's
    expected output uses LF.  ``text=True`` translates the newlines on
    the way out, and the comparison depends on that: a program whose
    output is otherwise correct would otherwise fail every case.
    """
    if data is None:
        return ""
    if isinstance(data, str):
        return data
    return data.decode("utf-8", errors="replace").replace("\r\n", "\n")
