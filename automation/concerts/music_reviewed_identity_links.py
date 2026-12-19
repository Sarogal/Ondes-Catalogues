"""Reviewed equivalences between admitted references, never event credentials."""
from festival_music_encyclopedia import name_key

FESTIVAL = "https://www.motocultor-festival.com/en_en/laffiche-finale-de-ledition-2025/"
# Editorial decisions are pinned to BOTH references and a specific solo bill.
# No clustering by label, style, country or possibleConcertArtistIds.
REVIEWS = (
    ("Klone", "klone", "festival-name-d2ea6e1a815b67e01364221bd6e451bc",
     "go-c-20270422-paris-klone", "FRANCE", "Metal Progressif",
     "https://www.base-productions.com/concerts/klone/",
     "Poitiers, métal progressif, quatre Hellfest et date parisienne du 22 avril."),
    ("MØL", "m-l", "festival-name-51906fb52ca147ca4b452341dc532574",
     "go-c-20270305-nantes-m-l", "DANEMARK", "Post Black, Shoegaze",
     "https://www.leferrailleur.fr/evenement/mol/5333",
     "Groupe danois de post-black, Nantes le 5 mars, shoegaze confirmé à Cenon."),
)


def resolve(index, concerts, festivals, revoked_events, today):
    buckets = index["nameBuckets"]
    pending = {key: refs for key, refs in buckets.items() if len(refs) > 1}
    linked = {}
    for label, aid, fid, eid, country, genre, url, reason in REVIEWS:
        key = name_key(label)
        pair = {("concert", aid), ("festival_name", fid)}
        if (today.isoformat() < "2026-12-19" or eid in revoked_events
                or {(r["source"], r["reference"]) for r in pending.get(key, [])} != pair):
            continue
        artist, archive = concerts[aid], festivals[fid]
        if (name_key(artist["name"]) != key
                or eid not in artist["editorialEligibility"].get("publishedSoloEventIds", [])
                or "motocultor-festival" not in archive["universeMembership"]["festivals"]
                or not any(o.get("slug") == "motocultor-festival" and o.get("source")
                           and o.get("startDate") == "2025-08-14"
                           and o.get("endDate") == "2025-08-17"
                           for o in archive.get("archiveObservations", []))
                or not any(e.get("festivalSlug") == "motocultor-festival"
                           and e.get("editionYear") == 2025
                           and name_key(e.get("artistName")) == key
                           and e.get("countryLabel") == country and e.get("genreLabel") == genre
                           and e.get("sourceUrl") == FESTIVAL.replace("/en_en/", "/")
                           for e in archive.get("festivalArtistEvidence", []))):
            continue
        sources = [FESTIVAL, url]
        if aid == "m-l":
            sources.append("https://lerocherdepalmer.fr/agenda/mol")
        linked[key] = {"identityKey": "catalogue:" + aid, "references": pending.pop(key),
                       "reviewedAt": "2026-12-19", "eventId": eid,
                       "sources": sources, "reason": reason}
    return {"reviewedLinks": linked, "unresolvedNames": pending,
            "eventPublicationAllowed": False}
