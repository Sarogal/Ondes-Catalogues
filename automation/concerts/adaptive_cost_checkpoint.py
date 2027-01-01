"""Private natural-cycle bridge for measured Concerts transport costs only."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
from zoneinfo import ZoneInfo

from . import adaptive_result_journal as journal
from .adaptive_candidate_origins import stamp
from .intake_metrics import describe_venue

INTAKE = Path("automation/concerts/intake")
CHECKPOINT = INTAKE / "adaptive-result-journal.json"
METRICS = INTAKE / "daily-metrics.json"


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def private_path(root, relative):
    root = root.resolve(strict=True)
    target = root / relative
    for part in (target, *target.parents):
        if part == root:
            break
        journal.require(not part.is_symlink(), "Private path is a symlink")
    journal.require(target.parent.is_dir() and target.resolve().is_relative_to(root),
                    "Private intake unavailable")
    return target


def capture(root, discovery, registry, now):
    """Only matching freshly produced metrics may reach the private journal."""
    metrics = read(private_path(root, METRICS))
    target = private_path(root, CHECKPOINT)
    # The lock must not follow a symlink out of the private checkout either.
    private_path(root, Path(str(CHECKPOINT) + ".lock"))
    journal.require(isinstance(discovery, dict)
                    and discovery.get("schema") == "grossesondes.concert.discovery.v1"
                    and isinstance(discovery.get("venueChecks"), list)
                    and isinstance(metrics, dict), "Invalid current discovery")
    observed = stamp(discovery.get("generatedAt"))
    generated = stamp(metrics.get("generatedAt"))
    slot = discovery.get("scanSlot")
    journal.require(observed is not None and generated is not None
                    and observed <= generated <= now
                    and type(slot) is int and slot in (0, 1, 2)
                    and type(metrics.get("venueScanSlot")) is int
                    and metrics["venueScanSlot"] == slot
                    and stamp(metrics.get("venueObservationAt")) == observed,
                    "Metrics do not identify the current discovery")
    journal.require(metrics.get("venueSources") == [describe_venue(row)
                    for row in discovery["venueChecks"]], "Metrics source evidence differs")
    rows = journal._metric_rows(metrics, journal._sources(registry))
    if not rows:
        return False
    journal.update_private(target, [metrics], [], registry,
                           now.astimezone(ZoneInfo("Europe/Paris")).date())
    return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--private-checkout", type=Path, required=True)
    parser.add_argument("--discovery", type=Path, required=True)
    parser.add_argument("--sources", type=Path, required=True)
    args = parser.parse_args()
    try:
        changed = capture(args.private_checkout, read(args.discovery), read(args.sources),
                          datetime.now(timezone.utc))
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
        # Exception messages may contain private paths, evidence or identifiers.
        print("Adaptive cost checkpoint held; existing state preserved.")
        return 1
    print("Adaptive cost checkpoint recorded." if changed else "No measured attempts to record.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
