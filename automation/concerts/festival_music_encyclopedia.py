#!/usr/bin/env python3
"""Private, offline cross-catalogue seed + Wikidata batch staging.

Festival names, Wikidata IDs and MusicBrainz IDs are hypotheses, never
first-party artist evidence, concert evidence or Publisher authorisations.
Network fetching, SPARQL execution and release decisions belong elsewhere.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import tempfile
import os
import unicodedata
import uuid
from collections import defaultdict
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

SCHEMA = "grossesondes.music.festival-wikidata-research.v1"
ENCYCLOPEDIA = "grossesondes.concert.artist-encyclopedia.v1"
MAX_NAMES = 50_000
MAX_WIKIDATA = 25_000
MAX_BATCH_ROWS = 5_000
QID = re.compile(r"https?://www[.]wikidata[.]org/entity/(Q[1-9][0-9]{0,15})$")


def name_key(value):
    if (not isinstance(value, str) or not 1 <= len(value) <= 160
            or any(ord(c) < 32 or ord(c) == 127 for c in value)):
        return ""
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def stable_name_key(name):
    return "festival-name-" + hashlib.sha256(name_key(name).encode("utf-8")).hexdigest()[:32]


def date(value):
    try:
        x = dt.date.fromisoformat(value)
        return x.isoformat() if x.isoformat() == value else None
    except (ValueError, TypeError):
        return None


def binding(row, key):
    value = row.get(key, {})
    if not isinstance(value, dict) or value.get("type") not in {"literal", "uri"}:
        return None
    text = value.get("value")
    return text if isinstance(text, str) and len(text) <= 1000 else None


def mbid(value):
    try:
        return value if str(uuid.UUID(value)) == value else None
    except (ValueError, TypeError, AttributeError):
        return None


def website(value):
    if not isinstance(value, str) or len(value) > 1000:
        return None
    try:
        u = urlsplit(value)
        return value if (u.scheme == "https" and u.hostname and not u.username
                         and not u.password and not u.fragment) else None
    except ValueError:
        return None


def slug_ok(value):
    return isinstance(value, str) and 1 <= len(value) <= 160 and not any(
        ord(c) < 32 or ord(c) == 127 for c in value)


def history_for(fid, old, today):
    """Retain previous festival observations separately from current lineups."""
    if not isinstance(old, dict) or old.get("festivalNameId") != fid:
        return None
    first, last = date(old.get("firstSeen")), date(old.get("lastSeen"))
    if not first or not last or not first <= last <= today.isoformat():
        return None
    if old.get("publicationAllowed") is not False:
        return None
    labels = old.get("observedNames", [])
    if not isinstance(labels, list) or not labels or any(
            not name_key(x) or stable_name_key(x) != fid for x in labels):
        return None
    slugs = old.get("historicalFestivalSlugs", [])
    current = old.get("festivalSlugs", [])
    if not isinstance(slugs, list) or not isinstance(current, list):
        return None
    return first, last, set(labels), {x for x in slugs + current if slug_ok(x)}


def archive_observations(archive, today):
    """Dated archive nominations, never evidence of actual performance."""
    if archive is None:
        return
    if (not isinstance(archive, dict) or archive.get("schema") != 2
            or not isinstance(archive.get("knownFestivals"), list)
            or len(archive["knownFestivals"]) > 5000):
        raise ValueError("Invalid festival archive")
    from automation.concerts.music_specialized_archive_admissions import independent_review_rows
    seen = {}
    for festival in archive["knownFestivals"]:
        if not isinstance(festival, dict):
            raise ValueError("Invalid archived festival")
        if festival.get("schema") == "grossesondes.music.historical-list-preview.v1":
            raise ValueError("Raw documentary preview must pass its editorial gate")
        slug = festival.get("slug")
        start, end = date(festival.get("startDate")), date(festival.get("endDate"))
        source = website(festival.get("source"))
        lineup = festival.get("lineup")
        if (not slug_ok(slug) or not start or not end
                or not start <= end < today.isoformat() or not source
                or festival.get("cancelled") is True
                or festival.get("status") in {"Annulé", "Annulée", "Cancelled"}
                or not isinstance(lineup, list)):
            continue
        if len(lineup) > 1000:
            raise ValueError("Oversized archived lineup")
        edition = (slug, start, end)
        previous = seen.setdefault(edition, [])
        if previous and not independent_review_rows(previous, festival):
            raise ValueError("Duplicate archived edition")
        previous.append(festival)
        for label in lineup:
            key = name_key(label)
            if not key or key in {"tba", "tbc", "special guest", "very special guest",
                                  "à venir", "a venir", "surprise", "artistes à venir",
                                  "première partie", "premiere partie", "support act",
                                  "opening act", "à confirmer", "a confirmer"}:
                continue
            yield label, {"slug": slug, "startDate": start, "endDate": end,
                          "source": source, "performanceVerified": False}


    yield from licensed_archive_observations(archive, today)
    # Wacken is research-only: do not route it through licensed editorial
    # membership (which currently authorizes Hellfest and Motocultor).
    from automation.concerts.music_wacken_historical_nominations import FIELD, RECENT_FIELD, review_artifact, review_recent_artifact
    if FIELD in archive:
        yield from archive_observations({"schema": 2, "knownFestivals": review_artifact(archive[FIELD])}, today)
    if RECENT_FIELD in archive:
        if FIELD not in archive:
            raise ValueError("Wacken continuation requires historical base")
        yield from archive_observations({"schema": 2, "knownFestivals": review_recent_artifact(archive[RECENT_FIELD])}, today)
    from automation.concerts import music_graspop_historical_nominations as graspop
    if graspop.FIELD in archive:
        yield from archive_observations({"schema": 2, "knownFestivals": graspop.review_artifact(archive[graspop.FIELD])}, today)
    from automation.concerts import music_summer_breeze_historical_nominations as summer_history
    if summer_history.FIELD in archive:
        yield from archive_observations({"schema": 2, "knownFestivals": summer_history.review_artifact(archive[summer_history.FIELD])}, today)
    from automation.concerts import music_brutal_assault_historical_nominations as brutal_history
    if brutal_history.FIELD in archive:
        yield from archive_observations({"schema": 2, "knownFestivals": brutal_history.review_artifact(archive[brutal_history.FIELD])}, today)
    from automation.concerts import music_maryland_deathfest_historical_nominations as maryland_history
    if maryland_history.FIELD in archive:
        yield from archive_observations({"schema": 2, "knownFestivals": maryland_history.review_artifact(archive[maryland_history.FIELD])}, today)
    from automation.concerts import music_obscene_extreme_historical_nominations as obscene_history
    if obscene_history.FIELD in archive:
        yield from archive_observations({"schema": 2, "knownFestivals": obscene_history.review_artifact(archive[obscene_history.FIELD])}, today)
    from automation.concerts import music_party_san_historical_nominations as party_history
    if party_history.FIELD in archive:
        yield from archive_observations({"schema": 2, "knownFestivals": party_history.review_artifact(archive[party_history.FIELD])}, today)


def licensed_archive_observations(archive, today):
    """Only observations emitted by the reviewed Hellfest/Motocultor gates."""
    if archive is None:
        return
    # The licensed archive is an independent nomination stream. It may
    # describe an edition already present in the ordinary archive, but
    # must not overwrite that edition's source or attribute its names to
    # the Wikipedia revision. The original source rows remain untouched.
    if "licensedHistoricalReview" in archive:
        from automation.concerts.licensed_hellfest_nominations import nominations
        licensed = nominations(archive["licensedHistoricalReview"])
        yield from archive_observations({"schema": 2, "knownFestivals": licensed}, today)
    if "licensedHistoricalReview2010s" in archive:
        from automation.concerts.licensed_hellfest_2010s_nominations import review_artifact
        licensed, _ = review_artifact(archive["licensedHistoricalReview2010s"])
        yield from archive_observations({"schema": 2, "knownFestivals": licensed}, today)
    if "licensedHistoricalReview2020s" in archive:
        from automation.concerts.licensed_hellfest_2020s_nominations import review_artifact
        licensed, _ = review_artifact(archive["licensedHistoricalReview2020s"])
        yield from archive_observations({"schema": 2, "knownFestivals": licensed}, today)

    if "licensedMotocultorReview" in archive:
        from automation.concerts.licensed_motocultor_nominations import review_artifact
        licensed, _ = review_artifact(archive["licensedMotocultorReview"])
        yield from archive_observations({"schema": 2, "knownFestivals": licensed}, today)

    if "licensedMotocultorAnnualReview" in archive:
        from automation.concerts.licensed_motocultor_annual_nominations import review_artifact
        licensed, _ = review_artifact(archive["licensedMotocultorAnnualReview"])
        yield from archive_observations({"schema": 2, "knownFestivals": licensed}, today)


def prior_archive_rows(old, today):
    """Only keep bounded, dated, review-only provenance from prior memory."""
    rows = old.get("archiveObservations", []) if isinstance(old, dict) else []
    if not isinstance(rows, list) or len(rows) > 5000:
        raise ValueError("Invalid prior archive observations")
    result = {}
    for row in rows:
        if (not isinstance(row, dict)
                or set(row) != {"slug", "startDate", "endDate", "source", "performanceVerified"}
                or not slug_ok(row["slug"])
                or not date(row["startDate"]) or not date(row["endDate"])
                or not row["startDate"] <= row["endDate"] < today.isoformat()
                or not website(row["source"])
                or row["performanceVerified"] is not False):
            raise ValueError("Invalid archived observation")
        result[(row["slug"], row["startDate"], row["endDate"], row["source"])] = dict(row)
    return result


def build(encyclopedia, festivals, today, *, wikidata=None, prior=None, archive=None):
    if (type(today) is not dt.date or not isinstance(encyclopedia, dict)
            or encyclopedia.get("schema") != ENCYCLOPEDIA
            or encyclopedia.get("publicationAllowed") is not False
            or encyclopedia.get("approvalsProposed") != 0
            or not isinstance(encyclopedia.get("artists"), dict)
            or not isinstance(festivals, dict) or festivals.get("schema") != 1
            or not isinstance(festivals.get("festivals"), list)):
        raise ValueError("Invalid catalogue/encyclopedia inputs")
    previous = prior if (isinstance(prior, dict) and prior.get("schema") == SCHEMA
                         and prior.get("publicationAllowed") is False
                         and prior.get("approvalsProposed") == 0) else {}
    names_before = previous.get("festivalNames", {})
    external_before = previous.get("wikidataCandidates", {})
    if not isinstance(names_before, dict) or not isinstance(external_before, dict):
        raise ValueError("Invalid private research memory")
    matches = defaultdict(set)
    for aid, artist in encyclopedia["artists"].items():
        if (not isinstance(aid, str) or not isinstance(artist, dict)
                or artist.get("artistId") != aid
                or artist.get("status") == "retired"):
            continue
        for label in [artist.get("name")] + (artist.get("aliases") if isinstance(artist.get("aliases"), list) else []):
            key = name_key(label)
            if key:
                matches[key].add(aid)

    from automation.concerts.music_editorial_profiles import membership, manual_profiles
    from automation.concerts import festival_artist_evidence as evidence
    editorial = membership(archive, today)
    manual = manual_profiles(archive, editorial, today)
    official_facts = evidence.matched(archive, today)
    names = {}
    for festival in festivals["festivals"]:
        if not isinstance(festival, dict):
            continue
        slug, lineup = festival.get("slug"), festival.get("lineup")
        if not slug_ok(slug) or not isinstance(lineup, list):
            continue
        for name in lineup:
            key = name_key(name)
            if not key:
                continue
            fid = stable_name_key(name)
            if fid not in names:
                old = history_for(fid, names_before.get(fid), today)
                first, _, labels, slugs = old or (today.isoformat(), today.isoformat(), set(), set())
                names[fid] = {"festivalNameId": fid, "observedNames": labels,
                              "festivalSlugs": set(), "historicalFestivalSlugs": slugs, "firstSeen": first,
                              "lastSeen": today.isoformat(), "archived": False,
                              "publicationAllowed": False}
            names[fid]["observedNames"].add(name.strip())
            names[fid]["festivalSlugs"].add(slug)
            names[fid]["historicalFestivalSlugs"].add(slug)
    if len(names) > MAX_NAMES:
        raise ValueError("Too many festival names")
    for fid, old in names_before.items():
        if fid in names:
            continue
        history = history_for(fid, old, today)
        if history is None:
            continue
        first, last, labels, slugs = history
        names[fid] = {"festivalNameId": fid, "observedNames": labels,
                      "festivalSlugs": set(), "historicalFestivalSlugs": slugs, "firstSeen": first,
                      "lastSeen": last, "archived": True,
                      "publicationAllowed": False}
    # Keep historical observations separate from current festivalSlugs.
    # An archived listing is not proof that the artist actually played.
    provenance = {fid: prior_archive_rows(names_before.get(fid), today) for fid in names}
    for label, observation in archive_observations(archive, today):
        fid = stable_name_key(label)
        if fid not in names:
            names[fid] = {"festivalNameId": fid, "observedNames": set(),
                          "festivalSlugs": set(), "historicalFestivalSlugs": set(),
                          "firstSeen": today.isoformat(), "lastSeen": today.isoformat(),
                          "archived": True, "publicationAllowed": False}
            provenance[fid] = {}
        row = names[fid]
        row["observedNames"].add(label.strip())
        row["historicalFestivalSlugs"].add(observation["slug"])
        row["lastSeen"] = today.isoformat()
        identity = tuple(observation[k] for k in ("slug", "startDate", "endDate", "source"))
        provenance[fid][identity] = observation
    for fid, artist in editorial.items():
        if artist["membership"]["basis"] != "manual_editorial_decision":
            continue
        if fid not in names:
            names[fid] = {"festivalNameId": fid, "observedNames": set(),
                          "festivalSlugs": set(), "historicalFestivalSlugs": set(),
                          "firstSeen": today.isoformat(), "lastSeen": today.isoformat(),
                          "archived": True, "publicationAllowed": False}
            provenance[fid] = {}
        names[fid]["observedNames"].add(artist["name"])
    if len(names) > MAX_NAMES:
        raise ValueError("Too many historical names")
    for fid, row in names.items():
        observations = provenance[fid]
        if len(observations) > 5000:
            raise ValueError("Too many observations for one name")
        if observations:
            row["archiveObservations"] = [observations[k] for k in sorted(observations)]
        row["observedNames"] = sorted(row["observedNames"])
        row["festivalSlugs"] = sorted(row["festivalSlugs"])
        row["historicalFestivalSlugs"] = sorted(row["historicalFestivalSlugs"])
        row["possibleConcertArtistIds"] = sorted({
            aid for n in row["observedNames"] for aid in matches[name_key(n)]})
        row["identityAuthenticated"] = False
        row["genreAuthenticated"] = False
        row["concertVerified"] = False
        # The editorial universe is independent of identity, genre and event evidence.
        if fid in editorial:
            row["universeMembership"] = editorial[fid]["membership"]
            row["futureConcertResearchEnabled"] = True
        if fid in manual:
            row["manualProfile"] = manual[fid]
        # Other research-only refreshes may run without the committed blobs.
        # Preserve these assertions from the trusted previous checkpoint;
        # only a loaded dedicated registry can replace/delete manual facts.
        old = names_before.get(fid, {})
        if archive is None and old.get("universeMembership", {}).get("status") == "included":
            row["universeMembership"] = old["universeMembership"]
            row["futureConcertResearchEnabled"] = True
        if ("manualProfile" not in row and row.get("futureConcertResearchEnabled") is True
                and (archive is None or "manualEditorialProfiles" not in archive)
                and "manualProfile" in old):
            row["manualProfile"] = manual_profiles(
                {"manualEditorialProfiles": {"schema": "grossesondes.music.manual-editorial-profiles.v1",
                                             "profiles": {fid: old["manualProfile"]}}},
                {fid: True}, today)[fid]

        # Festival descriptions are source observations, not authenticated
        # cross-source identities. Manual facts remain independent.
        if fid in official_facts:
            row[evidence.FIELD] = official_facts[fid]
        elif ((archive is None or evidence.FIELD not in archive)
              and evidence.FIELD in old
              and row.get("futureConcertResearchEnabled") is True):
            row[evidence.FIELD] = evidence.preserve(
                old[evidence.FIELD], fid, row.get("archiveObservations", []), today)

    candidates = {}
    for qid, old in external_before.items():
        if (not isinstance(qid, str) or not re.fullmatch(r"Q[1-9][0-9]{0,15}", qid)
                or not isinstance(old, dict) or old.get("qid") != qid
                or old.get("publicationAllowed") is not False):
            continue
        labels = [s for s in old.get("labels", []) if name_key(s)]
        candidates[qid] = {"qid": qid, "labels": set(labels),
                           "musicbrainzIdHints": set(x for x in old.get("musicbrainzIdHints", []) if mbid(x)),
                           "websiteHints": set(x for x in old.get("websiteHints", []) if website(x)),
                           "genreHints": set(x for x in old.get("genreHints", []) if name_key(x)),
                           "firstObserved": date(old.get("firstObserved")) or today.isoformat(),
                           "lastObserved": date(old.get("lastObserved")) or today.isoformat(),
                           "publicationAllowed": False}

    if wikidata is not None:
        if (not isinstance(wikidata, dict) or not isinstance(wikidata.get("results"), dict)
                or not isinstance(wikidata["results"].get("bindings"), list)
                or len(wikidata["results"]["bindings"]) > MAX_BATCH_ROWS):
            raise ValueError("Invalid or oversized Wikidata SPARQL batch")
        for raw in wikidata["results"]["bindings"]:
            if not isinstance(raw, dict):
                continue
            uri = binding(raw, "item")
            match = QID.fullmatch(uri or "")
            label = binding(raw, "itemLabel")
            if not match or not name_key(label):
                continue
            qid = match.group(1)
            row = candidates.setdefault(qid, {
                "qid": qid, "labels": set(), "musicbrainzIdHints": set(),
                "websiteHints": set(), "genreHints": set(),
                "firstObserved": today.isoformat(), "lastObserved": today.isoformat(),
                "publicationAllowed": False})
            row["labels"].add(label.strip())
            row["lastObserved"] = today.isoformat()
            ident = mbid(binding(raw, "mbid"))
            if ident:
                row["musicbrainzIdHints"].add(ident)
            url = website(binding(raw, "officialWebsite"))
            if url:
                row["websiteHints"].add(url)
            genre = binding(raw, "genreLabel")
            if name_key(genre):
                row["genreHints"].add(genre.strip())
    if len(candidates) > MAX_WIKIDATA:
        raise ValueError("Too many Wikidata candidates for a single private document")
    festival_by_name = defaultdict(set)
    for fid, row in names.items():
        for label in row["observedNames"]:
            festival_by_name[name_key(label)].add(fid)
    # Reverse indexes make shared external identifiers and normalized-name
    # collisions explicit. They are hypotheses, never automatic merges.
    mbid_owners = defaultdict(set)
    label_owners = defaultdict(set)
    for qid, row in candidates.items():
        for ident in row["musicbrainzIdHints"]:
            mbid_owners[ident].add(qid)
        for label in row["labels"]:
            label_owners[name_key(label)].add(qid)
    for qid, row in candidates.items():
        row["possibleConcertArtistIds"] = sorted({aid for n in row["labels"] for aid in matches[name_key(n)]})
        row["possibleFestivalNameIds"] = sorted({fid for n in row["labels"] for fid in festival_by_name[name_key(n)]})
        row["identityAuthenticated"] = False
        row["genreAuthenticated"] = False
        row["officialWebsiteAuthenticated"] = False
        row["concertVerified"] = False
        row["openDataSource"] = "Wikidata structured data (CC0-1.0); not a first-party proof"
        row["entityUrl"] = "https://www.wikidata.org/wiki/" + qid
        row["sharedMusicbrainzIds"] = sorted(
            ident for ident in row["musicbrainzIdHints"] if len(mbid_owners[ident]) > 1)
        row["identifierConflict"] = len(row["musicbrainzIdHints"]) > 1 or bool(row["sharedMusicbrainzIds"])
        row["externalNameAmbiguous"] = any(len(label_owners[name_key(label)]) > 1
                                           for label in row["labels"])
        row["localNameAmbiguous"] = len(row["possibleConcertArtistIds"]) > 1
        row["identityReviewRequired"] = (row["identifierConflict"] or row["externalNameAmbiguous"]
                                         or row["localNameAmbiguous"])
        for k in ("labels", "musicbrainzIdHints", "websiteHints", "genreHints"):
            row[k] = sorted(row[k])
    return {"schema": SCHEMA, "asOf": today.isoformat(),
            "festivalCatalogueGeneratedAt": festivals.get("generatedAt"),
            "festivalNames": dict(sorted(names.items())),
            "wikidataCandidates": dict(sorted(candidates.items())),
            "counts": {"currentFestivalNames": sum(not row["archived"] for row in names.values()),
                       "archivedFestivalNames": sum(row["archived"] for row in names.values()),
                       "editoriallyIncludedFestivalNames": sum(row.get("futureConcertResearchEnabled") is True
                                                            for row in names.values()),
                       "manuallyEnrichedFestivalNames": sum("manualProfile" in row for row in names.values()),
                       "festivalNamesWithOfficialFestivalMetadata": sum(bool(row.get(evidence.FIELD)) for row in names.values()),
                       "festivalNamesWithOfficialFestivalGenre": sum(any("genreLabel" in fact for fact in row.get(evidence.FIELD, [])) for row in names.values()),
                       "festivalNamesWithOfficialFestivalLogoHints": sum(any("logoUrls" in fact for fact in row.get(evidence.FIELD, [])) for row in names.values()),
                       "festivalNamesWithDatedArchiveObservations": sum(bool(row.get("archiveObservations")) for row in names.values()),
                       "festivalNamesWithConcertNameMatch": sum(bool(row["possibleConcertArtistIds"]) and
                                                             not row["archived"] for row in names.values()),
                       "wikidataCandidateEntities": len(candidates),
                       "wikidataCandidatesWithAnyNameMatch": sum(bool(r["possibleConcertArtistIds"] or
                           r["possibleFestivalNameIds"]) for r in candidates.values()),
                       "wikidataIdentifierConflicts": sum(r["identifierConflict"] for r in candidates.values()),
                       "wikidataSharedMusicbrainzIds": sum(len(owners) > 1 for owners in mbid_owners.values()),
                       "wikidataAmbiguousNames": sum(r["externalNameAmbiguous"] or r["localNameAmbiguous"] for r in candidates.values()),
                       "wikidataIdentityReviewRequired": sum(r["identityReviewRequired"] for r in candidates.values())},
            "sourceLicenses": {"wikidataStructuredData": "CC0-1.0"},
            "publicationAllowed": False, "approvalsProposed": 0,
            "note": "Editorial membership and sourced manual profiles are separate from automatic identity hypotheses and event authorization."}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--encyclopedia", required=True, type=Path)
    parser.add_argument("--festivals", required=True, type=Path)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--wikidata-batch", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    def read(path):
        return json.loads(path.read_text(encoding="utf-8"))
    previous = read(args.out) if args.out.exists() else None
    report = build(read(args.encyclopedia), read(args.festivals),
                   dt.datetime.now(ZoneInfo("Europe/Paris")).date(), wikidata=read(args.wikidata_batch) if args.wikidata_batch else None,
                   prior=previous, archive=read(args.archive) if args.archive else None)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=args.out.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            json.dump(report, handle, sort_keys=True, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.replace(temp, args.out)
        finally:
            temp.unlink(missing_ok=True)
    print("Private musical research staged; no concert or genre approval.")


if __name__ == "__main__":
    main()
