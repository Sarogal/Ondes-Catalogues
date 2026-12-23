"""Read-only booking roster discovery pilot. Never admits artists or events.

The caller supplies observed name/profile pairs from the reviewed roster.
This contract does not authenticate a remote page or fetch URLs. Its output
is private candidate material, not proof of identity, genre, or publication.
"""
from collections import defaultdict
import datetime as dt
import re

from scripts import concert_artist_scope_contract as scope

ROSTER_URL = "https://www.necrofuryagency.com/roster.html"
PROFILE = re.compile(r"https://www\.necrofuryagency\.com/bands/[a-z0-9]+(?:-[a-z0-9]+)*\.html")
MAX_ROWS = 100
SCHEMA = "grossesondes.music.booking-roster-discovery.v1"


def build_plan(rows, *, source_url, observed_on, today, name_index):
    """Deduplicate observations, never merge artist identities or write facts.

    Source is explicitly pinned for the first pilot. A new producer requires
    separate review and adapter, not an arbitrary additional domain.
    """
    scope.require(source_url == ROSTER_URL
                  and type(today) is dt.date and type(observed_on) is dt.date
                  and observed_on <= today
                  and isinstance(rows, list) and 1 <= len(rows) <= MAX_ROWS
                  and callable(getattr(name_index, "lookup", None)))
    by_url = {}
    folded_urls = defaultdict(set)
    for row in rows:
        scope.require(isinstance(row, dict) and set(row) == {"name", "profileUrl"})
        name,url = row["name"],row["profileUrl"]
        scope.require(bool(scope.exact(name)) and bool(scope.folded(name))
                      and isinstance(url,str) and len(url) <= 240
                      and PROFILE.fullmatch(url) is not None)
        if url in by_url:
            # Even a variant label needs review; never silently replace it.
            scope.require(by_url[url] == name)
        by_url[url] = name
        folded_urls[scope.folded(name)].add(url)

    candidates = []
    counts = dict.fromkeys(("qualification_candidate","existing_admission_candidate",
                            "identity_review"), 0)
    for url,name in sorted(by_url.items()):
        status = "identity_review"
        hint = None
        if len(folded_urls[scope.folded(name)]) == 1:
            match = name_index.lookup(name)
            scope.require(isinstance(match,dict)
                          and match.get("requiresIndependentEventIdentity") is True
                          and match.get("eventPublicationAllowed") is False
                          and match.get("status") in ("accepted_identity_candidate",
                              "known_not_accepted","unknown","ambiguous","needs_identity_review","invalid"))
            if match["status"] == "accepted_identity_candidate":
                hint = match.get("identityKey")
                scope.require(isinstance(hint,str) and bool(hint))
                status = "existing_admission_candidate"
            elif match["status"] in ("unknown","known_not_accepted"):
                status = "qualification_candidate"
        counts[status] += 1
        candidates.append({"name":name,"profileUrl":url,"status":status,
                           "identityHint":hint,"requiresIndependentArtistIdentity":True,
                           "eventPublicationAllowed":False})
    return {"schema":SCHEMA,"sourceUrl":source_url,"observedOn":observed_on.isoformat(),
            "observationsReceived":len(rows),"distinctProfileUrls":len(by_url),
            "duplicateObservations":len(rows)-len(by_url),"counts":counts,
            "candidates":candidates,"admissionsAdded":0,"publicationAllowed":False,
            "eventPublicationAllowed":False}
