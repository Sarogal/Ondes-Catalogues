"""Bounded independent bulk qualification of already screened artists.

One protected qualification lot: up to four serial Wikidata requests of 50
public QIDs each. A single verified MusicBrainz archive scan corroborates
up to 200 selected pairs using
fresh independently fetched Wikidata entities, with no MusicBrainz API calls.
The trusted caller owns freshness, signed-manifest verification, service
budgets and private storage. No automatic admissions, no event publication.
"""
import datetime as dt
import time
from urllib.parse import urlencode

from scripts import concert_artist_scope_contract as scope
from scripts import music_international_admission_contract as contract
from scripts import music_international_admission_client as client
from scripts import musicbrainz_artist_dump as dump
from scripts import music_logo_claims as logo_claims

WD_API = "https://www.wikidata.org/w/api.php"
MAX_REQUEST_IDS = 50
MAX_BATCH_IDS = 200
REQUEST_PAUSE_SECONDS = 5
MAX_QUALIFY = 1000
MAX_ARCHIVE_AGE = dt.timedelta(days=7)

# Fixed labels only: never emit an API response, request URL or artist identifier.
HOLD_REASONS = frozenset(("api_maxlag", "api_ratelimited", "api_error", "api_warning",
    "invalid_response", "unexpected_response", "unsupported_encoding",
    "unexpected_media_type", "network_unavailable", "other_service_hold",
    "diagnostic_unavailable", "http_400", "http_403", "http_404", "http_408",
    "http_429", "http_500", "http_502", "http_503", "http_504"))


def hold_reason(exc):
    return exc.status if (exc.source == "wikidata" and
                          isinstance(exc.status, str) and exc.status in HOLD_REASONS) else "other_service_hold"


class WikidataBatchClient(client.Client):
    """Fixed-origin read-only client, sharing the existing transport guards."""

    def fetch_entities(self, qids):
        scope.require(isinstance(qids, (list, tuple))
                      and 1 <= len(qids) <= MAX_BATCH_IDS
                      and all(contract.qid(q) for q in qids)
                      and len(set(qids)) == len(qids) and not self.used)
        self.used = True
        result = {}
        ordered = sorted(qids)
        for offset in range(0, len(ordered), MAX_REQUEST_IDS):
            if offset:
                time.sleep(REQUEST_PAUSE_SECONDS)
            # No parallel requests, retries, or partial successful report.
            # A service hold aborts the whole reserved lot immediately.
            chunk = ordered[offset:offset+MAX_REQUEST_IDS]
            result.update(self._fetch_chunk(chunk))
        scope.require(set(result) == set(qids))
        return result

    def _fetch_chunk(self, qids):
        url = WD_API + "?" + urlencode({
            "action": "wbgetentities", "ids": "|".join(sorted(qids)),
            "props": "labels|claims", "languages": "en|fr",
            "format": "json", "maxlag": "5"})
        data = self._read(url, "wikidata")
        if "error" in data:
            error = data["error"]
            code = error.get("code") if isinstance(error, dict) else None
            reason = {"maxlag": "api_maxlag", "ratelimited": "api_ratelimited"}.get(code, "api_error") if isinstance(code, str) else "api_error"
            raise client.ServiceHeld("wikidata", reason)
        if data.get("warnings"):
            raise client.ServiceHeld("wikidata", "api_warning")
        if type(data.get("success")) is not int or data["success"] != 1:
            raise client.ServiceHeld("wikidata", "invalid_response")
        entities = data.get("entities")
        if (not isinstance(entities, dict) or set(entities) != set(qids)
                or any(not isinstance(row, dict) or row.get("id") != q
                       for q, row in entities.items())):
            raise client.ServiceHeld("wikidata", "invalid_response")
        # Never follow entity redirects or silently substitute another QID.
        return entities


def qualify(pairs, entities, *, archive, expected_sha, archive_date, today,
            genre_attested, on_qualified=None):
    """Independently verify raw evidence, not the previous genre hints.

    The caller must supply independently fetched raw entity responses from
    today's bounded Wikidata requests and the authenticated date of the
    signed archive. Date is a caller trust boundary, not inferred from a hash.
    Only exact reciprocal identities surviving the complete scan qualify.
    """
    scope.require(type(today) is dt.date and type(archive_date) is dt.date
                  and dt.timedelta(0) <= today-archive_date <= MAX_ARCHIVE_AGE
                  and callable(genre_attested)
                  and (on_qualified is None or callable(on_qualified))
                  and isinstance(pairs, list) and 1 <= len(pairs) <= MAX_QUALIFY
                  and isinstance(entities, dict))
    expected = {}
    seen_q = set()
    for pair in pairs:
        scope.require(isinstance(pair, dict) and set(pair) == {"wikidataId", "musicbrainzId"})
        q, m = pair["wikidataId"], pair["musicbrainzId"]
        scope.require(contract.qid(q) and contract.mbid(m)
                      and q not in seen_q and m not in expected)
        seen_q.add(q)
        expected[m] = q
    scope.require(set(entities) == seen_q
                  and all(isinstance(row, dict) and row.get("id") == q
                          for q, row in entities.items()))
    verified = {}
    raw_cc0 = {}
    def observe(row):
        m = row["id"]
        q = expected[m]
        wd = entities[q]
        if "missing" in wd:
            return
        try:
            proof = contract.verify(wd, row, expected_qid=q, expected_mbid=m,
                                    genre_attested=genre_attested)
        except (ValueError, TypeError, KeyError):
            return
        verified[m] = proof
        if on_qualified is not None and proof["genreEvidenceLicenses"] == {"wikidata:P136":"CC0-1.0"}:
            # Keep only verified identity fields, not arbitrary archive metadata.
            raw_cc0[m] = {"id":m,"name":row["name"],"type":row["type"],
                "relations":[{"type":"wikidata","target-type":"url",
                              "url":{"resource":rel["url"]["resource"]}}
                             for rel in row["relations"] if rel.get("type")=="wikidata"
                             and rel.get("ended") is not True], "genres":[]}
    report = dump.scan(archive, set(expected), expected_sha, observe=observe)
    surviving = {x["musicbrainzId"] for x in report["identities"]
                 if expected[x["musicbrainzId"]] == x["wikidataId"]}
    proofs = [verified[m] for m in sorted(surviving & set(verified))]
    if on_qualified is not None:
        for m in sorted(surviving & set(raw_cc0)):
            on_qualified(entities[expected[m]],raw_cc0[m])
    scope.require(all(p["requiresEditorialAdmission"] is True
                      and p["eventPublicationAllowed"] is False
                      and p["commercialReuseCleared"] is False for p in proofs))
    # Reuse the exact raw entities already fetched in this reserved lot.
    # Only independently qualified groups surviving the complete archive scan.
    # Do not change any proof, admission, or public metric.
    logo_hints = []
    for proof in proofs:
        if proof["artistType"] != "Group":
            continue
        q = proof["wikidataId"]
        files = logo_claims.filenames(entities[q])
        if files:
            logo_hints.append({"wikidataId": q, "musicbrainzId": proof["musicbrainzId"],
                               "commonsFilenames": files})
    return {"schema": "grossesondes.music.private-batch-qualification.v1",
            "sourceSha256": report["sourceSha256"], "archiveDate": archive_date.isoformat(),
            "observedOn": today.isoformat(), "candidatePairs": len(pairs),
            "rowsScanned": report["rowsScanned"], "identityMatches": len(surviving),
            "qualifiedProofCount": len(proofs), "unconfirmedCount": len(pairs)-len(proofs),
            "privateProofs": proofs,
            **({"logoFileHints": sorted(logo_hints, key=lambda row: row["wikidataId"])} if logo_hints else {}),
            "requiresEditorialAdmission": True,
            "eventPublicationAllowed": False, "commercialReuseCleared": False}


def metrics(report):
    return {key: report[key] for key in ("schema", "sourceSha256", "archiveDate",
            "observedOn", "candidatePairs", "rowsScanned", "identityMatches",
            "qualifiedProofCount", "unconfirmedCount", "requiresEditorialAdmission",
            "eventPublicationAllowed", "commercialReuseCleared")}
