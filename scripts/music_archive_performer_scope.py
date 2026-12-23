"""Bind an official performer to a currently admitted festival reference.

Only the Publisher supplies the pinned public checkout. Never read a proposed
ID, a candidate website hint or private research output as an admission.
"""
from collections import Counter
import hashlib
from urllib.parse import urlsplit

from automation.concerts import music_editorial_profiles as editorial
from scripts import concert_artist_scope_contract as scope
from scripts import music_publisher_directory_scope as directory
from scripts import music_publisher_registry_git as storage
from scripts.music_targeted_admission_plan import committed_archive


def current_profiles(repo, base, today, *, membership_basis=None):
    archive = committed_archive(repo, base)
    if not archive:
        return {}
    scope.require("manualEditorialProfiles" not in archive)
    oid = storage.blob_at(repo, base, storage.MANUAL_EDITORIAL_PROFILES_PATH)
    if not oid:
        return {}
    members = editorial.membership(archive, today)
    doc = storage.read_blob(repo, oid)
    profiles = editorial.manual_profiles({"manualEditorialProfiles": doc}, members, today)
    if membership_basis is None:
        return profiles
    scope.require(membership_basis in ("validated_festival_archives", "manual_editorial_decision"))
    # Website uniqueness is global to the admitted universe, not to the
    # origin of the membership. Keep the official URL as a reviewed fact,
    # but never let filtering the profiles turn a shared URL into identity
    # evidence. This marker is derived only from the pinned registry.
    site_counts = Counter(profile["facts"].get("officialWebsite", {}).get("value")
                          for profile in profiles.values())
    selected = {}
    for key, profile in profiles.items():
        if members[key]["membership"]["basis"] != membership_basis:
            continue
        site = profile["facts"].get("officialWebsite", {}).get("value")
        selected[key] = (dict(profile, sharedOfficialWebsite=True)
                         if site and site_counts[site] > 1 else profile)
    return selected


def matched(raw, official_url, profiles, blocked_names, *, blocked_keys=()):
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
                or set(person) - {"@type", "name", "url", "sameAs"}
                or scope.folded(name) in blocked_names):
            continue
        key = editorial.stable_name_key(name)
        profile = profiles.get(key)
        if not profile or (profile.get("archiveName") is not None
                           and scope.exact(profile["archiveName"]) != scope.exact(name)):
            continue
        facts = profile["facts"]
        site = facts.get("officialWebsite", {}).get("value")
        # Reviewed identifiers are optional corroboration, not a second
        # musical admission. Never ignore a conflicting identifier just
        # because a website happens to match.
        expected = {source: facts.get(field, {}).get("value")
                    for source, field in (("wikidata", "wikidataId"),
                                          ("musicbrainz", "musicbrainzId"))}
        try:
            actual = directory.identifiers(person)
        except (ValueError, TypeError):
            continue
        keys = {source + ":" + value for source, value in expected.items() if value}
        if site:
            keys.add("official_site:" + hashlib.sha256(site.encode("utf-8")).hexdigest())
        if keys.intersection(blocked_keys):
            continue
        if ("sameAs" in person and not any(actual.values())) or any(
                value and value != expected[source] for source, value in actual.items()):
            continue
        if person.get("url") is not None and person["url"] != site:
            continue
        site_match = bool(site and site.startswith("https://") and sites[site] == 1
                          and not profile.get("sharedOfficialWebsite", False)
                          and person.get("url") == site and urlsplit(site).hostname
                          and urlsplit(site).username is None)
        id_match = any(actual.values())
        if site_match or id_match:
            return key
    return None
