"""Private admission projection. Evidence stays in the three source memories."""
from collections import Counter, defaultdict

import music_reviewed_identity_links as links
import music_encyclopedia_navigation as navigation
from festival_music_encyclopedia import date, stable_name_key

FESTIVALS = {"hellfest", "motocultor-festival"}


def _archive(row, today):
    membership = row.get("universeMembership") or {}
    if membership.get("basis") == "manual_editorial_decision":
        from automation.concerts.music_editorial_profiles import valid_manual_membership
        return (valid_manual_membership(membership, today)
                and bool(row.get("observedNames"))
                and all(stable_name_key(n) == row["festivalNameId"] for n in row["observedNames"]))
    slugs = membership.get("festivals")
    if (membership.get("status") != "included"
            or membership.get("basis") != "validated_festival_archives"
            or not isinstance(slugs, list) or not slugs or not set(slugs) <= FESTIVALS
            or not row.get("observedNames")
            or any(stable_name_key(n) != row["festivalNameId"] for n in row["observedNames"])):
        return False
    return any(obs.get("slug") in slugs and obs.get("source")
               and date(obs.get("startDate")) and date(obs.get("endDate"))
               and obs["startDate"] <= obs["endDate"] <= today.isoformat()
               for obs in row.get("archiveObservations", []))


def _concert(row, revoked_events):
    decision = row.get("editorialEligibility") or {}
    basis = decision.get("basis", [])
    return (row.get("status") == "catalogue_identity"
            and decision.get("status") == "accepted"
            and decision.get("scope") == "artist_music_only"
            and decision.get("eventPublicationAllowed") is False
            and (("verified_individual_genre" in basis and any(
                fact.get("genres") for fact in row.get("individualGenreEvidence", [])))
                 or ("confirmed_published_solo_bill" in basis
                     and bool(set(decision.get("publishedSoloEventIds", [])) - revoked_events))))


def build(local, research, active, *, today, revoked_events, revoked_artists):
    """Use validated scheduler output filtered to the observation day.

    Never use a search flag, website hint or name match as an admission.
    Keep the technical index separate, including potential homonyms.
    """
    concerts = {k: v for k, v in local["artists"].items() if k not in revoked_artists
                and _concert(v, revoked_events)}
    festivals = {k: dict(v, futureConcertResearchEnabled=True)
                 for k, v in research["festivalNames"].items() if _archive(v, today)}
    index = navigation.build(dict(local, artists=concerts),
                             dict(research, festivalNames=festivals), active)
    refs = {(r["source"], r["reference"]) for bucket in index["nameBuckets"].values()
            for r in bucket}
    coverage = Counter()
    for source, key in refs:
        if source == "festival_name":
            row = festivals[key]
            facts = row.get("manualProfile", {}).get("facts", {})
            evidence = row.get("festivalArtistEvidence", [])
            for field, label in (("genres", "genreLabel"), ("country", "countryLabel")):
                coverage[field] += bool(facts.get(field, {}).get("value")
                                        or any(v.get(label) for v in evidence))
        elif source == "concert":
            coverage["genres"] += any(v.get("genres") for v in
                                      concerts[key].get("individualGenreEvidence", []))
        else:
            coverage["genres"] += bool(active["artists"][key].get("genreQids"))
    identities = links.resolve(index, concerts, festivals, revoked_events, today)
    # Match the Concerts research-priority rule: a singleton bucket or a
    # reviewed link covering the entire bucket. This is not global identity
    # authentication or event eligibility. A reference with a usable alias
    # remains reachable even if another of its names needs review.
    reachable = set()
    for key, bucket in index["nameBuckets"].items():
        link = identities["reviewedLinks"].get(key)
        if len(bucket) == 1 or (link and link["references"] == bucket):
            reachable.update((r["source"], r["reference"]) for r in bucket)
    by_source = defaultdict(Counter)
    for ref in sorted(refs):
        by_source[ref[0]]["admittedReferences"] += 1
        by_source[ref[0]]["referencesWithResearchableName"] += int(ref in reachable)
        by_source[ref[0]]["referencesWithoutResearchableName"] += int(ref not in reachable)
    shared = links.shared_festival_metadata(identities, festivals, today)
    unresolved = identities["unresolvedNames"]
    return {"identityReview": identities, "sharedFestivalMetadata": shared,
            "schema": "grossesondes.music.admission-authority.v1",
            "asOf": today.isoformat(), "nameIndex": index,
            "researchNameCoverageBySource": {source: dict(counts)
                                             for source, counts in by_source.items()},
            "publicationAllowed": False, "approvalsProposed": 0,
            "counts": {"admittedReferences": len(refs),
                       "reviewedEquivalentPairs": len(identities["reviewedLinks"]),
                       "reviewedIdentitiesWithSharedFestivalMetadata": len(shared),
                       "unresolvedNameCount": len(unresolved),
                       "referencesInUnresolvedNames": len({(r["source"], r["reference"])
                           for rows in unresolved.values() for r in rows}),
                       "uniqueAdmittedArtists": None if unresolved else len(refs) - len(identities["reviewedLinks"]),
                       "concertResearchEligibleReferences": len(refs),
                       "referencesWithResearchableName": len(reachable),
                       "referencesWithoutResearchableName": len(refs - reachable),
                       "referencesWithGenre": coverage["genres"],
                       "referencesWithCountry": coverage["country"],
                       "revokedPublisherArtists": len(revoked_artists),
                       "revokedPublisherEvents": len(revoked_events),
                       "pendingConcertReferences": sum(
                           v.get("editorialEligibility", {}).get("status") == "pending"
                           for v in local["artists"].values()),
                       "unadmittedFestivalReferences": len(research["festivalNames"]) - len(festivals),
                       "revokedWikidataIds": len(set(active["revokedWikidataIds"])),
                       "revokedMusicBrainzIds": len(set(active["revokedMusicBrainzIds"]))}}
