"""Bind an official performer to a currently admitted festival reference.

Only the Publisher supplies the pinned public checkout. Never read a proposed
ID, a candidate website hint or private research output as an admission.
"""
from collections import Counter
from urllib.parse import urlsplit

from automation.concerts import music_editorial_profiles as editorial
from scripts import concert_artist_scope_contract as scope
from scripts import music_publisher_registry_git as storage
from scripts.music_targeted_admission_plan import committed_archive


def current_profiles(repo, base, today):
    archive = committed_archive(repo, base)
    if not archive:
        return {}
    scope.require("manualEditorialProfiles" not in archive)
    oid = storage.blob_at(repo, base, storage.MANUAL_EDITORIAL_PROFILES_PATH)
    if not oid:
        return {}
    members = editorial.membership(archive, today)
    doc = storage.read_blob(repo, oid)
    return editorial.manual_profiles({"manualEditorialProfiles": doc}, members, today)


def matched(raw, official_url, profiles, blocked_names):
    scope.require(raw.get("@type") in ("MusicEvent", ["MusicEvent"])
                  and raw.get("url") == official_url and official_url.startswith("https://")
                  and raw.get("genre") in (None, "", []))
    people = raw.get("performer")
    people = people if isinstance(people, list) else [people]
    scope.require(1 <= len(people) <= 30
                  and all(isinstance(p, dict) and scope.folded(p.get("name"))
                          and p.get("genre") in (None, "", []) for p in people)
                  and len({scope.folded(p["name"]) for p in people}) == len(people))
    sites = Counter(p["facts"].get("officialWebsite", {}).get("value")
                    for p in profiles.values())
    for person in people:
        name = person["name"]
        if (person.get("@type") not in ("MusicGroup", ["MusicGroup"])
                or set(person) - {"@type", "name", "url"}
                or scope.folded(name) in blocked_names):
            continue
        key = editorial.stable_name_key(name)
        profile = profiles.get(key)
        if not profile:
            continue
        facts = profile["facts"]
        site = facts.get("officialWebsite", {}).get("value")
        if (not site or not site.startswith("https://") or sites[site] != 1
                or person.get("url") != site or not urlsplit(site).hostname
                or urlsplit(site).username is not None
                or "wikidataId" in facts or "musicbrainzId" in facts):
            continue
        return key
    return None
