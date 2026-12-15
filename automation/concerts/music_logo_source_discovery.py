"""Plan and extract scoped logo URL observations without fetching images.

Network acquisition and persistence are deliberately separate. Callers must
retrieve official pages and directory entities through the existing trusted
transport and rate limits. These are candidate references, not verified logos.
"""
from __future__ import annotations

import json
from urllib.parse import quote, urljoin, urlsplit

import artist_genre_knowledge as knowledge
from festival_music_encyclopedia import name_key
import music_visual_reference_inventory as inventory
from scripts import music_international_admission_contract as contract


def plan(encyclopedia, international, *, today):
    eligible = inventory.eligible_artist_refs(encyclopedia, international, today=today)
    tasks = []
    without_source = 0
    for kind, ident in sorted(eligible):
        if kind == "concert":
            row = encyclopedia["artists"][ident]
            urls = row.get("officialSourceUrls", [])
            if not isinstance(urls, list):
                raise ValueError("Invalid official artist sources")
            urls = sorted(set(url for url in urls if inventory._https(url)))
            without_source += not bool(urls)
            for url in urls:
                tasks.append({"artistSource": kind, "artistReference": ident,
                              "sourcePage": url, "method": "official_profile"})
        else:
            row = international["artists"][ident]
            tasks.append({"artistSource": kind, "artistReference": ident,
                          "musicbrainzId": row["musicbrainzId"], "method": "wikidata_logo_claim"})
    return {"tasks": tasks, "eligibleArtistReferences": len(eligible),
            "localArtistsWithoutOfficialSource": without_source,
            "publicationAllowed": False, "eventPublicationAllowed": False}


def _observation(kind, ident, page, image, today, source_kind):
    return {"artistSource": kind, "artistReference": ident,
            "sourceKind": source_kind, "sourcePage": page, "imageUrl": image,
            "observedAt": today.isoformat(), "variant": "unknown", "sha256": None,
            "rightsStatus": "unknown", "rightsEvidenceUrl": None}


def _logo_urls(value, source_page):
    if not isinstance(value, list):
        value = [value]
    if len(value) > 12:
        raise ValueError("Too many logo values")
    urls = set()
    for item in value:
        if isinstance(item, dict):
            if "ImageObject" not in knowledge._node_types(item):
                continue
            item = item.get("contentUrl") or item.get("url")
        if not isinstance(item, str) or not item or len(item) > 2048:
            continue
        url = urljoin(source_page, item)
        if inventory._https(url):
            urls.add(url)
    return sorted(urls)


def official_logo_candidates(encyclopedia, international, *, artist_id, actual_url, html, today):
    """Only explicit logo fields of a uniquely named official MusicGroup."""
    eligible = inventory.eligible_artist_refs(encyclopedia, international, today=today)
    if ("concert", artist_id) not in eligible:
        raise ValueError("Artist outside visual collection scope")
    artist = encyclopedia["artists"][artist_id]
    if (not inventory._https(actual_url)
            or actual_url not in artist.get("officialSourceUrls", [])
            or not isinstance(html, str) or not 0 < len(html) <= 900_000):
        raise ValueError("Unregistered official profile or invalid page")
    labels = {name_key(n) for n in [artist["name"], *artist.get("aliases", [])]} - {""}
    parser = knowledge._StructuredScripts()
    parser.feed(html)
    if len(parser.scripts) > 30:
        raise ValueError("Too many structured data blocks")
    matches = []
    try:
        for script in parser.scripts:
            try:
                raw = json.loads(script)
            except ValueError:
                continue
            for node in knowledge._nodes(raw):
                if ("MusicGroup" in knowledge._node_types(node)
                        and name_key(node.get("name")) in labels):
                    matches.append(node)
    except RecursionError:
        raise ValueError("Invalid nested artist profile") from None
    if len(matches) != 1:
        return []
    return [_observation("concert", artist_id, actual_url, image, today, "artist_official")
            for image in _logo_urls(matches[0].get("logo"), actual_url)]


def wikidata_logo_candidates(encyclopedia, international, *, qid, entity, today):
    """Read only P154 of a currently admitted group with matching MBID.

    P18 is a photo, not necessarily a logo; never treat it as one.
    File rights require a separate Commons file review.
    """
    eligible = inventory.eligible_artist_refs(encyclopedia, international, today=today)
    if ("international", qid) not in eligible:
        raise ValueError("Artist outside visual collection scope")
    artist = international["artists"][qid]
    if (not isinstance(entity, dict) or entity.get("id") != qid or "missing" in entity
            or contract.claim_values(entity, "P434", "external-id") != {artist["musicbrainzId"]}):
        raise ValueError("Directory identity mismatch")
    rows = entity["claims"].get("P154", [])
    if not isinstance(rows, list) or len(rows) > 100:
        raise ValueError("Invalid logo claims")
    names = set()
    for claim in rows:
        if not isinstance(claim, dict):
            continue
        if claim.get("rank") not in {"normal", "preferred"}:
            continue
        snak = claim.get("mainsnak")
        if not isinstance(snak, dict) or (snak.get("property"), snak.get("snaktype"),
                snak.get("datatype")) != ("P154", "value", "commonsMedia"):
            continue
        data = snak.get("datavalue")
        if not isinstance(data, dict) or data.get("type") != "string":
            continue
        name = data.get("value")
        if (not isinstance(name, str) or not 1 <= len(name) <= 255 or name != name.strip()
                or any(ord(c) < 32 or ord(c) == 127 for c in name)
                or any(c in name for c in "/\\:#?")
                or name in {".", ".."}):
            continue
        names.add(name)
    return [_observation("international", qid, "https://www.wikidata.org/wiki/" + qid,
                         "https://commons.wikimedia.org/wiki/Special:FilePath/" + quote(name.replace(" ", "_"), safe=""),
                         today, "wikimedia_commons") for name in sorted(names)]
