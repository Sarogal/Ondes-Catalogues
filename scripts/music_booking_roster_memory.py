"""Private NecroFury observations, deliberately independent of current admission.

Only candidate hints are retained. The source hash is an observation identifier,
not authentication. Re-evaluate name matches against the current authority.
No admission, rights verification, event approval, network or file I/O.
"""
import copy
from datetime import date
import re

from scripts import concert_artist_scope_contract as scope
from scripts import music_booking_roster_discovery as discovery
from scripts import music_booking_roster_html as reader

SCHEMA = "grossesondes.music.necrofury-roster-research.v1"
MAX_SNAPSHOTS = 64
HASH = re.compile(r"[0-9a-f]{64}")
FIELDS = {"observedOn", "documentSha256", "observationsReceived", "profileHints"}
ROW_FIELDS = {"name", "profileUrl", "genreHintText", "countryHints", "logoCandidateUrl"}


def empty():
    return {"schema": SCHEMA, "sourceUrl": discovery.ROSTER_URL, "snapshots": {},
            "publicationAllowed": False}


def require(condition):
    if not condition:
        raise ValueError("Invalid private roster observation")


def validate_snapshot(snapshot, *, today):
    require(type(today) is date and isinstance(snapshot, dict) and set(snapshot) == FIELDS)
    day = snapshot["observedOn"]
    digest = snapshot["documentSha256"]
    rows = snapshot["profileHints"]
    count = snapshot["observationsReceived"]
    require(isinstance(day, str) and isinstance(digest, str) and HASH.fullmatch(digest)
            and isinstance(rows, list) and type(count) is int
            and 1 <= len(rows) <= count <= discovery.MAX_ROWS)
    parsed = date.fromisoformat(day)
    require(parsed.isoformat() == day and parsed <= today)
    urls = []
    for row in rows:
        require(isinstance(row, dict) and set(row) == ROW_FIELDS)
        name, url, genre, countries, logo = (row[k] for k in (
            "name", "profileUrl", "genreHintText", "countryHints", "logoCandidateUrl"))
        require(bool(scope.exact(name)) and bool(scope.folded(name))
                and name == " ".join(name.split())
                and isinstance(url, str) and len(url) <= 240
                and discovery.PROFILE.fullmatch(url)
                and (genre is None or (isinstance(genre, str) and 1 <= len(genre) <= 400
                                       and genre == " ".join(genre.split())))
                and isinstance(countries, list) and len(countries) <= 8
                and all(scope.exact(c) and len(c) <= 80 for c in countries)
                and len(set(countries)) == len(countries)
                and (logo is None or (isinstance(logo, str) and len(logo) <= 240
                                      and reader.LOGO.fullmatch(logo))))
        urls.append(url)
    require(urls == sorted(set(urls)))
    return day + ":" + digest


def validate(state, *, today):
    require(type(today) is date and isinstance(state, dict) and set(state) == set(empty())
            and state["schema"] == SCHEMA and state["sourceUrl"] == discovery.ROSTER_URL
            and state["publicationAllowed"] is False
            and isinstance(state["snapshots"], dict)
            and len(state["snapshots"]) <= MAX_SNAPSHOTS)
    for key, snapshot in state["snapshots"].items():
        require(key == validate_snapshot(snapshot, today=today))


def observation(report, *, today):
    require(isinstance(report, dict)
            and set(report) == {"schema", "sourceSha256", "plan", "profileHints",
                                "artistIdentityVerified", "rightsCleared",
                                "publicationAllowed", "eventPublicationAllowed"}
            and report["schema"] == "grossesondes.music.booking-roster-html-preview.v1"
            and all(report[k] is False for k in ("artistIdentityVerified", "rightsCleared",
                     "publicationAllowed", "eventPublicationAllowed")))
    plan = report["plan"]
    require(isinstance(plan, dict) and plan.get("schema") == discovery.SCHEMA
            and plan.get("sourceUrl") == discovery.ROSTER_URL
            and type(plan.get("admissionsAdded")) is int and plan["admissionsAdded"] == 0
            and plan.get("publicationAllowed") is False
            and plan.get("eventPublicationAllowed") is False)
    snapshot = {"observedOn": plan.get("observedOn"), "documentSha256": report["sourceSha256"],
                "observationsReceived": plan.get("observationsReceived"),
                "profileHints": copy.deepcopy(report["profileHints"])}
    key = validate_snapshot(snapshot, today=today)
    rows = snapshot["profileHints"]
    require(type(plan.get("distinctProfileUrls")) is int
            and plan["distinctProfileUrls"] == len(rows)
            and type(plan.get("duplicateObservations")) is int
            and plan["duplicateObservations"] == snapshot["observationsReceived"] - len(rows))
    return key, snapshot


def observe(prior, report, *, today):
    validate(prior, today=today)
    key, snapshot = observation(report, today=today)
    result = copy.deepcopy(prior)
    if key in prior["snapshots"]:
        require(prior["snapshots"][key] == snapshot)
    else:
        require(len(prior["snapshots"]) < MAX_SNAPSHOTS)
        result["snapshots"][key] = snapshot
    return result


def current_plan(snapshot, *, today, name_index):
    """Recompute candidate classifications; stored hints never authorize concerts."""
    validate_snapshot(snapshot, today=today)
    return discovery.build_plan(
        [{"name": r["name"], "profileUrl": r["profileUrl"]} for r in snapshot["profileHints"]],
        source_url=discovery.ROSTER_URL, observed_on=date.fromisoformat(snapshot["observedOn"]),
        today=today, name_index=name_index)
