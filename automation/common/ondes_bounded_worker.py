"""Linux reference supervisor for a trusted, single-process collection worker.

No production caller, network policy or distributed clock conversion here.
The worker must not spawn descendants, open other origins or accept untrusted
commands. The parent bounds total elapsed time and captured stdout, not merely
socket idle time. Parent/runner death or suspension is NOT proof of termination.
"""
from __future__ import annotations

import math
import os
import selectors
import signal
import subprocess
from time import monotonic

MAX_RESULT_BYTES = 1_200_000
MAX_BUDGET_SECONDS = 120
STOP_CONFIRM_SECONDS = 2


class DeadlineExceeded(TimeoutError):
    pass


class WorkerFailed(ValueError):
    pass


class StopUnconfirmed(RuntimeError):
    """No completion acknowledgement may be issued on this error."""


def stop_worker(proc):
    """Kill the isolated process group and confirm the direct worker exited."""
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    except OSError as exc:
        raise StopUnconfirmed("Worker stop could not be requested") from exc
    try:
        proc.wait(timeout=STOP_CONFIRM_SECONDS)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise StopUnconfirmed("Worker exit not confirmed") from exc


def run_bounded(argv, *, deadline, max_output_bytes=MAX_RESULT_BYTES):
    """Return stdout only on complete success before a monotonic deadline.

    argv is trusted code configuration, not derived from source content.
    No shell, inherited stdin or captured stderr. A timed-out, failed or
    oversized operation never returns partial response bytes.
    """
    if os.name != "posix" or not hasattr(os, "killpg"):
        raise ValueError("POSIX process isolation required")
    if (not isinstance(argv, (tuple, list)) or not argv
            or not all(isinstance(arg, str) and arg and "\x00" not in arg for arg in argv)
            or not os.path.isabs(argv[0])
            or type(deadline) not in (int, float) or not math.isfinite(deadline)
            or type(max_output_bytes) is not int
            or not 1 <= max_output_bytes <= MAX_RESULT_BYTES):
        raise ValueError("Invalid bounded worker configuration")

    def remaining():
        left = deadline - monotonic()
        if left <= 0:
            raise DeadlineExceeded("Collection deadline exceeded")
        return left

    if remaining() > MAX_BUDGET_SECONDS:
        raise ValueError("Collection deadline too distant")
    proc = subprocess.Popen(
        argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True,
        shell=False)
    try:
        out = bytearray()
        with selectors.DefaultSelector() as selector:
            selector.register(proc.stdout, selectors.EVENT_READ)
            while True:
                ready = selector.select(timeout=remaining())
                if not ready:
                    continue
                remaining()
                chunk = os.read(proc.stdout.fileno(),
                                min(65536, max_output_bytes + 1 - len(out)))
                if not chunk:
                    break
                out.extend(chunk)
                if len(out) > max_output_bytes:
                    raise WorkerFailed("Collection result exceeds cap")
        try:
            status = proc.wait(timeout=remaining())
        except subprocess.TimeoutExpired as exc:
            raise DeadlineExceeded("Collection deadline exceeded") from exc
        remaining()
        if status != 0:
            raise WorkerFailed("Collection worker failed")
        return bytes(out)
    except BaseException:
        # Never signal a PID already reaped by wait(); it may be reused.
        # The trusted worker contract forbids descendant processes.
        if proc.returncode is None:
            stop_worker(proc)
        raise
    finally:
        proc.stdout.close()
