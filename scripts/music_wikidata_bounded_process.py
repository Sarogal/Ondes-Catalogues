"""Hard wall-clock limit for trusted musical lane commands on Linux runners.

No shell, no remote input as command, no output in public logs. The caller
must supply a trusted fixed command, isolated checkout and private output
file, and must validate the resulting private state before completing a lease.
A timeout or failure must leave the durable reservation held.
"""
import os
import signal
import subprocess
import time

from scripts import concert_artist_scope_contract as scope
from scripts import music_wikidata_shared_gate as gate

# Existing lane budgets, with a small allowance for the nominal soft limit
# on name research. Archive qualification may scan a large authenticated dump.
LANE_SECONDS = {"discovery": 75, "name_research": 180,
                "reciprocal_admission": 180, "batch_qualification": 1800}
COMPLETION_MARGIN = 120


def budget(lane, *, remaining):
    scope.require(lane in LANE_SECONDS and type(remaining) is int)
    seconds = min(LANE_SECONDS[lane], remaining - COMPLETION_MARGIN)
    scope.require(seconds > 0)
    return seconds


def run(argv, *, cwd, output, timeout, env=None):
    """Run a trusted argv in its own process group and kill on failure/timeout."""
    scope.require(os.name == "posix" and isinstance(argv, (list, tuple))
                  and bool(argv) and all(isinstance(s, str) and s and "\x00" not in s for s in argv)
                  and type(timeout) is int and 0 < timeout <= max(LANE_SECONDS.values()))
    # Output is an already-open private file provided by the caller.
    proc = subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL,
                            stdout=output, stderr=output, shell=False,
                            start_new_session=True, env=env)
    try:
        code = proc.wait(timeout=timeout)
        scope.require(code == 0)
    finally:
        # Even on success, never leave descendants running past the command.
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait()


def operation(receipt, lane, argv, *, cwd, output, clock, read_result,
              discovery_checkpoint=None, name_checkpoint=None, env=None):
    """Bind bounded execution to the existing one-use remote receipt.

    The validated result reader supplies (result, retry_after_seconds).
    No retry or completion on subprocess failure. A caller must use an
    authenticated checkout and trusted commands; this is not a public CLI.
    """
    scope.require(lane == receipt._ticket["lane"] and callable(read_result))
    def execute():
        deadline = receipt._ticket["reservedAt"] + gate.TTL
        remaining = deadline - clock()
        seconds = budget(lane, remaining=remaining)
        start = time.monotonic()
        run(argv, cwd=cwd, output=output, timeout=seconds, env=env)
        scope.require(time.monotonic() - start <= seconds + 1 and clock() < deadline)
        return read_result()
    scope.require(discovery_checkpoint is None or name_checkpoint is None)
    if name_checkpoint is not None:
        return receipt.execute(execute, clock=clock, name_checkpoint=name_checkpoint)
    if discovery_checkpoint is None:
        return receipt.execute(execute, clock=clock)
    return receipt.execute(execute, clock=clock, discovery_checkpoint=discovery_checkpoint)
