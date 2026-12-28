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


HELLFEST = (
    ("Ayron Jones", "ayron-jones", "festival-name-92bfef826f36946d63cdb551c1e96bb3",
     "go-c-20270320-strasbourg-ayron-jones", "2022-06-23", "2022-06-26",
     "https://fr.wikipedia.org/w/index.php?oldid=242136769",
     ["https://loudtv.net/interviews/interview-de-ayron-jones-au-hellfest-2022/",
      "https://www.artefact.org/la-laiterie/evenements/ayron-jones2027/"],
     "Chanteur et guitariste de Seattle, blues rock et grunge."),
    ("Black Flag", "black-flag", "festival-name-d08dc742ed99cdf82fd1975eaf2e4055",
     "go-c-20270606-paris-black-flag", "2023-06-15", "2023-06-18",
     "https://fr.wikipedia.org/w/index.php?oldid=242136769",
     ["https://www.visual-music.org/hellfest-2023-samedi-17-juin-clisson/",
      "https://www.letrabendo.net/programmation/black-flag/"],
     "Même fondateur et guitariste, Greg Ginn."),
    ("Comeback Kid", "comeback-kid", "festival-name-815cfe18dc1dec915acc3d12687bd378",
     "go-c-20270119-paris-comeback-kid", "2022-06-23", "2022-06-26",
     "https://fr.wikipedia.org/w/index.php?oldid=242136769",
     ["https://www.nuclearblast.com/blogs/news/comeback-kid-announce-run-of-uk-and-european-shows-31261",
      "https://www.letrabendo.net/programmation/comeback-kid/",
      "https://www.parisbouge.com/events/334138"],
     "Hardcore canadien de Winnipeg, tournée du label à Clisson et concert parisien."),
    ("Eisbrecher", "eisbrecher", "festival-name-21e81d1258979cf2b7d262ab7fc4d998",
     "go-c-20270915-rennes-eisbrecher", "2025-06-19", "2025-06-22",
     "https://fr.wikipedia.org/w/index.php?oldid=242136769",
     ["https://obliveon.de/eisbrecher-hellfest-show-2025-ist-online/",
      "https://antipode-rennes.fr/agenda/eisbrecher-2027"],
     "Groupe allemand de metal industriel mené par Alexx Wesselsky."),
    ("Europe", "europe", "festival-name-b11f203e8e6ce90d0ab5a01a37ac2486",
     "go-c-20271010-strasbourg-europe", "2018-06-22", "2018-06-24",
     "https://fr.wikipedia.org/w/index.php?oldid=241679087",
     ["https://www.unitedrocknations.com/live-report-europe-sur-main-stage-1-au-hellfest-2018-1572",
      "https://www.artefact.org/la-laiterie/evenements/europe-2027/"],
     "Hard rock suédois, Joey Tempest et The Final Countdown."),
    ("PLEYMO", "pleymo", "festival-name-e2a40bc16487e654e1d138254dcc7918",
     "go-c-20271118-strasbourg-pleymo", "2018-06-22", "2018-06-24",
     "https://fr.wikipedia.org/w/index.php?oldid=241679087",
     ["https://www.unitedrocknations.com/live-report-pleymo-sur-main-stage-2-au-hellfest-2018-1621",
      "https://www.artefact.org/la-laiterie/evenements/pleymo-2027/"],
     "Formation française de néo-metal réunie en 2018 puis en 2027 avec ses membres historiques."),
    ("THE RUMJACKS", "the-rumjacks", "festival-name-33a18d17a073b42b075cac7b6f1feb33",
     "go-c-20270331-wasquehal-the-rumjacks", "2022-06-23", "2022-06-26",
     "https://fr.wikipedia.org/w/index.php?oldid=242136769",
     ["https://www.unitedrocknations.com/live-reports.php?voir=2612",
      "https://theblacklab.fr/agenda/the-rumjacks-2/"],
     "Punk celtique australien, même groupe sur la Warzone et à Wasquehal."),
    ("WITCH CLUB SATAN", "witch-club-satan", "festival-name-5733d6f4cc31b291083d90d513205a6d",
     "go-c-20270428-paris-witch-club-satan", "2025-06-19", "2025-06-22",
     "https://fr.wikipedia.org/w/index.php?oldid=242136769",
     ["https://www.metalorgie.com/live-report/2347-hellfest-2025-samedi",
      "https://www.letrabendo.net/programmation/witch-club-satan/"],
     "Trio féminin norvégien de black metal."),
)


HELLFEST_20261228 = (
    ("Burning Heads", "burning-heads", "festival-name-78fc9d91ba479228433426f729b45d64",
     "go-c-20270320-paris-burning-heads", "2022-06-17", "2022-06-19",
     "https://fr.wikipedia.org/w/index.php?oldid=242136769",
     ["https://www.unitedrocknations.com/live-reports.php?voir=2606",
      "https://hellfest.fr/artiste/burning-heads",
      "https://billetterie.seetickets.fr/burning-heads-concert-la-maroquinerie-paris-20-mars-2027-css5-billetterie3ctour-pg101-ri11794851.html"],
     "Groupe punk rock orléanais, Hellfest 2022 et date parisienne des quarante ans."),
    ("Tagada Jones", "tagada-jones", "festival-name-4e5e5bb54846a5893a68eef2a7c07a71",
     "go-c-20270515-rouen-tagada-jones", "2017-06-16", "2017-06-18",
     "https://fr.wikipedia.org/w/index.php?oldid=241679087",
     ["https://www.unitedrocknations.com/live-report-tagada-jones-au-hellfest-2017-990",
      "https://hellfest.fr/artiste/tagada-jones",
      "https://le106.com/agenda/tagada-jones"],
     "Formation punk hardcore bretonne menée par Niko, Hellfest 2017 et Rouen 2027."),
    ("Mass Hysteria", "mass-hysteria", "festival-name-1b2ef9abdb7b99cb3eb7fd01ec37dc5a",
     "go-c-20261113-strasbourg-mass-hysteria", "2024-06-27", "2024-06-30",
     "https://fr.wikipedia.org/w/index.php?oldid=242136769",
     ["https://verygroup.fr/verycords/artists/mass-hysteria/",
      "https://www.artefact.org/la-laiterie/evenements/mass-hysteria-sans-detour/"],
     "Groupe français de metal, tournée Tenace et Hellfest 2024 confirmés par le label et la salle."),
    ("Greenleaf", "greenleaf", "festival-name-57cdc044e88cb6bd97fbb681881c14e8",
     "go-c-20261214-paris-greenleaf", "2022-06-17", "2022-06-19",
     "https://fr.wikipedia.org/w/index.php?oldid=242136769",
     ["https://www.unitedrocknations.com/live-reports.php?voir=2606",
      "https://greenleaf-music.com/greenleaf-the-band",
      "https://www.backstage-btm.com/agenda/greenleaf-2/"],
     "Groupe suédois de stoner rock avec Arvid Hällagård, Hellfest 2022 et Paris 2026."),
    ("The Ocean", "the-ocean", "festival-name-d8c5d79d03114d51aa1342598caa222d",
     "go-c-20270129-paris-the-ocean", "2025-06-19", "2025-06-22",
     "https://fr.wikipedia.org/w/index.php?oldid=242136769",
     ["https://www.spirit-of-metal.com/fr/live/Hellfest_2025_Samedi/1246",
      "https://pelagic-records.com/artist/the-ocean/",
      "https://www.lamachinedumoulinrouge.com/evenement/the-ocean/",
      "https://billetterie.seetickets.fr/the-ocean-a-a-williams-concert-la-machine-du-moulin-rouge-paris-29-janvier-2027-css5-garmonbozia-pg101-ri11984295.html"],
     "Collectif de metal progressif et post-metal fondé par Robin Staps, Hellfest 2025 et Paris 2027."),
    ("Ultra Vomit", "ultra-vomit", "festival-name-77d00b51c8b5523fb1706a472dac8888",
     "go-c-20270130-saint-etienne-ultra-vomit", "2026-06-18", "2026-06-21",
     "https://fr.wikipedia.org/w/index.php?oldid=242136769",
     ["https://ultravomit.bandcamp.com/album/hellfest-2026-la-quatri-me-bataille-de-clisson",
      "https://www.le-fil.com/evenement/ultra-vomit/",
      "https://mennecy-metal-fest.fr/groupes/item/ultra-vomit"],
     "Groupe nantais de metal parodique, Hellfest 2026 et Saint-Étienne 2027. Référence Roubaix non utilisée."),
)


def dated_hellfest_reviews():
    for reviewed_at, reviews in (("2026-12-19", HELLFEST),
                                 ("2026-12-28", HELLFEST_20261228)):
        for review in reviews:
            yield reviewed_at, review


# Additional identity reviewed separately; never infer a third reference from
# the shared spelling or a genre. The original two-reference review survives.
INTERNATIONAL_EXTENSIONS = {
    "pleymo": ("2026-12-28", "Q2004676", "71280101-265e-48ad-a1b4-983f386ef2e8",
               ["https://musicbrainz.org/artist/71280101-265e-48ad-a1b4-983f386ef2e8",
                "https://teamnowhere.org/pleymo", "https://hellfest.fr/artiste/pleymo"]),
}


def resolve(index, concerts, festivals, revoked_events, today, *, international=None):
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
                or "motocultor-festival" not in archive["universeMembership"].get("festivals", [])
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
    for reviewed_at, review in dated_hellfest_reviews():
        label, aid, fid, eid, start, end, source, sources, reason = review
        key = name_key(label)
        pair = {("concert", aid), ("festival_name", fid)}
        bucket = {(r["source"], r["reference"]) for r in pending.get(key, [])}
        extension = INTERNATIONAL_EXTENSIONS.get(aid)
        pair_reviewed_at = reviewed_at
        extra = {}
        if bucket != pair:
            if not extension or not isinstance(international, dict):
                continue
            extended_on, qid, mbid, extra_sources = extension
            artists = international.get("artists")
            row = artists.get(qid) if isinstance(artists, dict) else None
            if (not isinstance(row, dict)
                    or bucket != pair | {("international", qid)}
                    or today.isoformat() < extended_on
                    or qid in international.get("revokedWikidataIds", [])
                    or mbid in international.get("revokedMusicBrainzIds", [])
                    or row.get("status") != "accepted"
                    or row.get("scope") != "artist_music_only"
                    or row.get("eventPublicationAllowed") is not False
                    or row.get("artistType") != "Group"
                    or name_key(row.get("name")) != key
                    or row.get("wikidataId") != qid or row.get("musicbrainzId") != mbid):
                continue
            from festival_music_encyclopedia import date
            if not date(row.get("admittedAt")) or row["admittedAt"] > today.isoformat():
                continue
            reviewed_at = extended_on
            sources = [*sources, *extra_sources]
            extra = {"basePairReviewedAt": pair_reviewed_at,
                     "internationalIdentity": {"wikidataId": qid, "musicbrainzId": mbid}}
        if today.isoformat() < reviewed_at or eid in revoked_events:
            continue
        artist, archive = concerts[aid], festivals[fid]
        if (name_key(artist["name"]) != key
                or eid not in artist["editorialEligibility"].get("publishedSoloEventIds", [])
                or "hellfest" not in archive["universeMembership"].get("festivals", [])
                or not any(o.get("slug") == "hellfest" and o.get("source") == source
                           and o.get("startDate") == start and o.get("endDate") == end
                           for o in archive.get("archiveObservations", []))):
            continue
        linked[key] = {"identityKey": "catalogue:" + aid, "references": pending.pop(key),
                       "reviewedAt": reviewed_at, "eventId": eid,
                       "sources": [source, *sources], "reason": reason, **extra}
    return {"reviewedLinks": linked, "unresolvedNames": pending,
            "eventPublicationAllowed": False}


def shared_festival_metadata(identity_review, festivals, today):
    """Reuse official metadata only for the precise edition of a reviewed pair.

    These are source observations, not a new identity, admission, effective
    genre, logo clearance or event approval. Manual facts stay in their owner.
    """
    from automation.concerts.festival_artist_evidence import validate_row
    from festival_music_encyclopedia import stable_name_key

    editions = {name_key(label): (fid, "motocultor-festival", 2025)
                for label, _, fid, *_ in REVIEWS}
    editions.update({name_key(label): (fid, "hellfest", int(start[:4]))
                     for _, (label, _, fid, _, start, *_) in dated_hellfest_reviews()})
    result = {}
    for key, link in identity_review["reviewedLinks"].items():
        if key not in editions:
            continue
        fid, slug, year = editions[key]
        archive = festivals[fid]
        facts = []
        for raw in archive.get("festivalArtistEvidence", []):
            try:
                row = validate_row(raw, today)
            except (TypeError, ValueError, KeyError):
                continue
            if (stable_name_key(row["artistName"]) != fid
                    or row["festivalSlug"] != slug or row["editionYear"] != year):
                continue
            # A logo URL is not visual clearance; don't transfer it here.
            fact = {k: v for k, v in row.items() if k != "logoUrls"}
            if "genreLabel" in fact or "countryLabel" in fact:
                facts.append(fact)
        if facts:
            result[link["identityKey"]] = {
                "references": [dict(ref) for ref in link["references"]],
                "identityReviewedAt": link["reviewedAt"],
                "observations": sorted(facts, key=lambda row: row["sourceUrl"]),
                "eventPublicationAllowed": False}
    return result
