"""Read-only observation of the protected music workflow. Never dispatch."""
import datetime as dt
import json
import os
from urllib.request import Request, urlopen

REPO = "Sarogal/Ondes-Catalogues"
TARGET = "music-wikidata-autonomous-production-pilot.yml"
ACTIVE = {"requested", "queued", "in_progress", "pending", "waiting"}
GRACE = dt.timedelta(minutes=45)
RECENT = dt.timedelta(minutes=90)
SOURCE = "Ondes — rattrapage autonome Festivals et Sorties enfants"
INTAKE_SOURCE = "Grosses Ondes — Concerts nationaux sur runner public, revue privée"
FESTIVAL_PUBLISHER_SOURCE = "Grosses Ondes — synchronisation cloud securisee"
# Only successful main runs from fixed same-repository workflows may wake
# the observer. Intake may run after merges and manual catch-up; a successful
# festival publisher push is another existing independent wakeup when cron
# is missing. These are observation-only, never an additional music slot.
# No upstream artifacts or outputs are consumed.
SOURCES = frozenset((SOURCE, INTAKE_SOURCE,
    "Grosses Ondes — concerts, synchronisation cloud sécurisée",
    FESTIVAL_PUBLISHER_SOURCE,
    "P'tites Ondes — lieux, prévalidation publique indépendante",
    "P'tites Ondes — prévalidation indépendante des sorties",
))

def timestamp(value):
    if not isinstance(value, str):
        raise ValueError("Invalid timestamp")
    parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("Timezone required")
    return parsed.astimezone(dt.timezone.utc)

def observe(rows, now):
    if not isinstance(rows, list) or not isinstance(now, dt.datetime) or now.tzinfo is None:
        raise ValueError("Invalid run history or clock")
    now = now.astimezone(dt.timezone.utc)
    slot = now.replace(hour=now.hour // 2 * 2, minute=49, second=0, microsecond=0)
    if slot > now:
        slot -= dt.timedelta(hours=2)
    entries = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Malformed run")
        if row.get("head_branch") != "main" or row.get("event") not in {"schedule", "workflow_dispatch"}:
            continue
        created = timestamp(row.get("created_at"))
        if created > now + dt.timedelta(minutes=3):
            return "clock_skew"
        status = row.get("status")
        if status in ACTIVE:
            return "active_cycle"
        if status != "completed" or not isinstance(row.get("conclusion"), str):
            return "unknown_status"
        updated = timestamp(row.get("updated_at"))
        if updated < created or updated > now + dt.timedelta(minutes=3):
            return "clock_skew"
        entries.append((created, updated, row["event"], row["conclusion"]))
    if any(c >= slot and event == "schedule" for c, u, event, result in entries):
        return "scheduled_cycle_observed"
    if now - slot < GRACE:
        return "within_grace"
    if any(u > now - RECENT for c, u, event, result in entries):
        return "recent_cycle"
    return "missing_schedule_candidate"

def trusted(payload):
    if not isinstance(payload, dict):
        return False
    run = payload.get("workflow_run")
    repo = payload.get("repository")
    if not isinstance(run, dict) or not isinstance(repo, dict):
        return False
    head = run.get("head_repository")
    return (repo.get("full_name") == REPO and isinstance(head, dict)
            and head.get("full_name") == REPO and isinstance(run.get("name"), str)
            and run["name"] in SOURCES
            and run.get("head_branch") == "main"
            and (run.get("event") == "schedule" or
                 (run["name"] == INTAKE_SOURCE and run.get("event") in ("push", "workflow_dispatch")) or
                 (run["name"] == FESTIVAL_PUBLISHER_SOURCE and run.get("event") == "push"))
            and run.get("status") == "completed" and run.get("conclusion") == "success")

def main():
    if os.getenv("GITHUB_REPOSITORY") != REPO or os.getenv("GITHUB_REF") != "refs/heads/main":
        raise ValueError("Untrusted repository/ref")
    event = os.getenv("GITHUB_EVENT_NAME")
    if event == "workflow_run":
        with open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8") as stream:
            if not trusted(json.load(stream)):
                raise ValueError("Untrusted wakeup")
    elif event != "schedule":
        raise ValueError("Untrusted event")
    if (os.getenv("MUSIC_MODE") != "autonomous"
            or os.getenv("MUSIC_SCHEDULE_ENABLED") != "enabled"):
        print("Music schedule observation: disabled")
        return
    token = os.environ["GH_TOKEN"]
    url = ("https://api.github.com/repos/" + REPO + "/actions/workflows/"
           + TARGET + "/runs?branch=main&per_page=60")
    req = Request(url, headers={"Authorization": "Bearer " + token,
                  "Accept": "application/vnd.github+json",
                  "X-GitHub-Api-Version": "2022-11-28",
                  "User-Agent": "Ondes-music-schedule-observation"}, method="GET")
    with urlopen(req, timeout=20) as response:
        raw = response.read(2_000_001)
        if response.status != 200 or len(raw) > 2_000_000:
            raise ValueError("Unavailable history")
    data = json.loads(raw)
    if not isinstance(data, dict) or not isinstance(data.get("workflow_runs"), list):
        raise ValueError("Invalid run history")
    outcome = observe(data["workflow_runs"], dt.datetime.now(dt.timezone.utc))
    print("Music schedule observation: " + outcome)
    if outcome == "missing_schedule_candidate":
        print("::warning::Protected music schedule not observed; no dispatch performed.")

if __name__ == "__main__":
    main()
