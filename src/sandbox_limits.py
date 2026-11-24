"""Resource limits for the sandbox, applied inside the child process.

Why limits have to be applied in the child
------------------------------------------
The parent process cannot limit the child's memory or CPU on Windows:
``resource.setrlimit`` does not exist there, and the Windows job-object
API needs ctypes and a lot of ceremony.  The portable way is to let the
child limit *itself*, before it runs any user code:

* on Unix the child calls ``resource.setrlimit``;
* on Windows the child installs a job object through ``kernel32``.

Every limit is best-effort.  When the platform cannot express a limit,
the limit is skipped and the fact is reported, so a run never silently
claims to be safer than it is.

What is limited
---------------
memory
    Address space (``RLIMIT_AS``) on Unix, a job-object memory cap on
    Windows.  A sample that allocates without bound should die rather
    than take the machine down with it.

cpu time
    ``RLIMIT_CPU`` on Unix, a job-object CPU cap on Windows.  A sample
    that spins burns a bounded amount of CPU instead of running until the
    wall-clock timeout.

processes
    ``RLIMIT_NPROC`` on Unix, an active-process cap on Windows.  A sample
    that forks must not be able to flood the machine.

file size
    ``RLIMIT_FSIZE`` on Unix.

The wall-clock timeout stays in the parent: it is the only limit that
works everywhere, and it is what the experiment's time budget is
measured against.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass

#: Default limits.  They are deliberately generous: the experiment runs
#: competitive-programming solutions, and a limit that is too tight would
#: turn correct samples into inconclusive ones.
DEFAULT_MEMORY_MB = 1024
DEFAULT_CPU_SECONDS = 10
DEFAULT_MAX_PROCESSES = 64
DEFAULT_FILE_SIZE_MB = 64


@dataclass(frozen=True)
class Limits:
    """The limits applied to a sandboxed process."""

    memory_mb: int = DEFAULT_MEMORY_MB
    cpu_seconds: int = DEFAULT_CPU_SECONDS
    max_processes: int = DEFAULT_MAX_PROCESSES
    file_size_mb: int = DEFAULT_FILE_SIZE_MB

    def to_dict(self) -> dict:
        return {
            "memory_mb": self.memory_mb,
            "cpu_seconds": self.cpu_seconds,
            "max_processes": self.max_processes,
            "file_size_mb": self.file_size_mb,
        }


def is_unix() -> bool:
    return sys.platform != "win32"


def apply_unix_limits(limits: Limits) -> list[str]:
    """Apply the limits with ``resource.setrlimit``.

    Returns the names of the limits that were actually applied.  An empty
    list means the platform cannot express them and the caller should say
    so rather than pretend the run was limited.
    """
    try:
        import resource
    except ImportError:
        return []

    applied: list[str] = []
    megabyte = 1024 * 1024

    def set_limit(name: int, soft: int, hard: int, label: str) -> None:
        try:
            resource.setrlimit(name, (soft, hard))
        except (ValueError, OSError):
            # The hard limit may already be lower than what we ask for,
            # which is fine: the process is still limited.
            try:
                current_soft, _ = resource.getrlimit(name)
            except (ValueError, OSError):
                return
            if current_soft == resource.RLIM_INFINITY:
                return
        applied.append(label)

    set_limit(
        resource.RLIMIT_AS,
        limits.memory_mb * megabyte,
        limits.memory_mb * megabyte,
        "memory",
    )
    set_limit(
        resource.RLIMIT_CPU, limits.cpu_seconds, limits.cpu_seconds, "cpu"
    )
    set_limit(
        resource.RLIMIT_NPROC, limits.max_processes, limits.max_processes, "processes"
    )
    set_limit(
        resource.RLIMIT_FSIZE,
        limits.file_size_mb * megabyte,
        limits.file_size_mb * megabyte,
        "file_size",
    )
    # Do not let the sample write core dumps.
    try:
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    except (ValueError, OSError, AttributeError):
        pass

    return applied


def apply_windows_limits(limits: Limits) -> list[str]:
    """Apply the limits through the Windows job-object API.

    A job object applies the limit to the whole process tree, which is
    what is wanted here: a sample that spawns children must not be able
    to escape the cap.  Everything is best-effort -- a machine without
    the API available still runs, and the caller is told the limit was
    not applied.
    """
    applied: list[str] = []

    try:
        import ctypes
        from ctypes import wintypes
    except ImportError:
        return applied

    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    except (OSError, AttributeError):
        return applied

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

    JOB_OBJECT_LIMIT_ACTIVE_PROCESS = 0x00000008
    JOB_OBJECT_LIMIT_PROCESS_TIME = 0x00000010
    JOB_OBJECT_LIMIT_PROCESS_MEMORY = 0x00000100
    JOB_OBJECT_LIMIT_JOB_MEMORY = 0x00000200
    JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
    JobObjectExtendedLimitInformation = 9

    try:
        kernel32.CreateJobObjectW.restype = wintypes.HANDLE
        job = kernel32.CreateJobObjectW(None, None)
        if not job:
            return applied
    except (AttributeError, OSError):
        return applied

    info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
    megabyte = 1024 * 1024
    info.BasicLimitInformation.LimitFlags = (
        JOB_OBJECT_LIMIT_PROCESS_MEMORY
        | JOB_OBJECT_LIMIT_JOB_MEMORY
        | JOB_OBJECT_LIMIT_PROCESS_TIME
        | JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        | JOB_OBJECT_LIMIT_ACTIVE_PROCESS
    )
    info.ProcessMemoryLimit = limits.memory_mb * megabyte
    info.JobMemoryLimit = limits.memory_mb * megabyte
    info.BasicLimitInformation.PerProcessUserTimeLimit = limits.cpu_seconds * 10_000_000
    info.BasicLimitInformation.PerJobUserTimeLimit = limits.cpu_seconds * 10_000_000
    info.BasicLimitInformation.ActiveProcessLimit = limits.max_processes

    try:
        ok = kernel32.SetInformationJobObject(
            job,
            JobObjectExtendedLimitInformation,
            ctypes.byref(info),
            ctypes.sizeof(info),
        )
        if ok:
            applied.extend(["memory", "cpu", "processes"])
    except (AttributeError, OSError):
        pass

    try:
        kernel32.AssignProcessToJobObject(job, kernel32.GetCurrentProcess())
    except (AttributeError, OSError):
        pass

    return applied


def apply_limits(limits: Limits) -> list[str]:
    """Apply the limits for the current platform.

    Returns the names of the limits that were actually applied.  The
    caller records this so the experiment can say how constrained the
    sandbox really was.
    """
    if is_unix():
        return apply_unix_limits(limits)
    return apply_windows_limits(limits)


def describe() -> dict:
    """What this platform is able to limit."""
    if is_unix():
        return {
            "platform": sys.platform,
            "memory": True,
            "cpu": True,
            "processes": True,
            "file_size": True,
        }
    return {
        "platform": sys.platform,
        "memory": True,
        "cpu": True,
        "processes": True,
        "file_size": False,
    }
