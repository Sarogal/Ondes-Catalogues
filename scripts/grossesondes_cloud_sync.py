"""Grosses Ondes: synchronisation cloud à sécurité stricte.

Compare la production Infomaniak à son empreinte initiale, revalide les
preuves officielles, fusionne le patch privé sans suppression ni régression.
Le mode preview ne modifie aucun fichier; le mode publish ne valide que le
catalogue issu de cette preuve et de cet instantané.
"""
import argparse
from copy import deepcopy
from contextlib import contextmanager
from datetime import datetime, date
from math import isfinite
from hashlib import sha1, sha256
import json
import re
import os
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from time import sleep
from zoneinfo import ZoneInfo

from urllib.parse import urlsplit
import sys
_AUTOMATION_DIR = str(Path(__file__).resolve().parents[1] / "festival-automation")
if _AUTOMATION_DIR not in sys.path:
    sys.path.insert(0, _AUTOMATION_DIR)
from dns_pinned_https import fetch_public_html
from ondes_robots_policy import retire_catalogue_links

from grossesondes_preview import (
    ROOT, CAL_URL, HIS_URL, load_patch, require, index
)
from grossesondes_stage import official_text, stage, PROOF_MODE, norm
from grossesondes_official_status import CANCELLED, POSTPONED, valid_status_delta
from grossesondes_linked_edition_publisher import apply_linked_editions
from grossesondes_admin_marker import valid_commune_marker_identity
from grossesondes_admin_metadata import apply as apply_admin_metadata, fetch_metadata
from grossesondes_future_geo_publisher import (
    apply_independently_verified_geo, private_geo_report,
)
from grossesondes_future_city_publisher import (
    apply_independently_verified_city, private_city_report,
)
from grossesondes_dated_ticket_tables import parse_dated_ticket_summary
from grossesondes_announced_tariffs import parse_announced_tariffs
from grossesondes_existing_official_updates import (
    apply_independently_verified_updates, CHANGEABLE as OFFICIAL_UPDATE_FIELDS,
    COMMUNE_FIELDS as COMMUNE_UPDATE_FIELDS,
    clean_obsolete_date_notes, verified_artist_alias_cleanup,
    expected_ticket_notes_after_official_sale,
    parsed_seasonal_ticket_summary, valid_municipal_venue_label, municipal_venue_note,
    municipal_lineup_note, reconciled_split_edition_notes,
    reconciled_archive_commune_metadata, reconciled_reviewed_venue_metadata,
    reconciled_signed_roster_metadata,
)
from grossesondes_structured_edition import (
    PROOF_MODE as EDITION_PROOF_MODE, ARCHIVED_PROOF_MODE,
    HTML_PROOF_MODE, ARCHIVED_HTML_PROOF_MODE,
    ARCHIVED_BROWSER_PROOF_MODE, alternate_archived_parent,
)
from grossesondes_archived_html_intake import (
    PINNED_ARCHIVED_HTML_SOURCES, pinned_first_party, organizer_homepage,
    official_date, private_date_rejection_reason,
)
from grossesondes_institutional_edition import (
    PROOF_MODE as INSTITUTIONAL_PROOF_MODE,
    independently_fetch as independently_fetch_institutional,
    validate_independent as validate_independent_institutional,
    validate_private_proposal as validate_private_institutional,
)
from grossesondes_signed_institutional_renewal import (
    candidates_from_signed_history as signed_tourism_rotation,
    private_proposal as signed_tourism_proposal,
    validate_verified_row as validate_signed_tourism_row,
)
from grossesondes_institutional_linked_edition import (
    PROOF_MODE as LINKED_PROOF_MODE,
    independently_verify as independently_verify_linked,
    validate_private_proposal as validate_private_linked,
)
from grossesondes_reviewed_ticket_edition import (
    PROOF_MODE as REVIEWED_TICKET_MODE,
    independently_verify as independently_verify_reviewed_ticket,
    validate_private_proposal as validate_private_reviewed_ticket,
)
from grossesondes_generic_directory_edition import (
    PROOF_MODE as DIRECTORY_PROOF_MODE,
    independently_verify as independently_verify_directory,
    validate_private_proposal as validate_private_directory,
)
from grossesondes_openagenda_linked_edition import (
    PROOF_MODE as OPENAGENDA_LINKED_PROOF_MODE,
    independently_verify as independently_verify_openagenda_linked,
    validate_private_proposal as validate_private_openagenda_linked,
)
from grossesondes_venue_reciprocal_edition import (
    PROOF_MODE as VENUE_RECIPROCAL_PROOF_MODE,
    independently_verify as independently_verify_venue_reciprocal,
    validate_private_proposal as validate_private_venue_reciprocal,
)
from grossesondes_first_party_direct_edition import (
    PROOF_MODE as DIRECT_FIRST_PARTY_PROOF_MODE,
    independently_verify as independently_verify_direct_first_party,
    validate_private_proposal as validate_private_direct_first_party,
)
from grossesondes_first_party_undated_edition import (
    PROOF_MODE as DIRECT_UNDATED_PROOF_MODE,
    independently_verify as independently_verify_direct_undated,
    validate_private_proposal as validate_private_direct_undated,
)
from grossesondes_structured_tickets import PROOF_MODE as TICKET_PROOF_MODE
from grossesondes_field_proof import (
    CERNUNNOS_HOME_URL,CERNUNNOS_GROUPS_URL,CERNUNNOS_INFO_URL,
    FANTASMAGORIK_TICKET_URL,FANTASMAGORIK_DATE_URL,
    IN_YOUR_FACE_TICKET_URL, verified_2026_11_01_ticket_snapshot
)

from grossesondes_history_guard import validate_history_extension
from grossesondes_noel_2026 import (
    PROOF_MODE as NOEL_PROOF_MODE, PROOF_SOURCES as NOEL_PROOF_SOURCES,
    SLUG as NOEL_SLUG,
)
from grossesondes_undated_edition import PROOF_MODE as ARCHIVED_UNDATED_PROOF_MODE
from grossesondes_calendar_approval import approved_calendar, merge_staged_with_approved
from grossesondes_cernunnos_running_order import (
    RUNNING_ORDER_URL, GROUPS_URL, FIELDS as CERNUNNOS_LIVE_FIELDS,
    revalidate as revalidate_cernunnos_running_order,
)

MANIFEST=ROOT/"reference-manifest.json"
HISTORICAL_REFERENCE = Path(__file__).resolve().parents[1] / "references/grossesondes/2026-10-29"
PUBLISHED_HEAD=Path("reviews/grossesondes-published-head.json")
GENESIS_BLOB_SHA="7fca36caba870d327ec5aadb504c46c251956c6d"


def signed_tourism_scan_limit(event_name):
    """One trusted push rechecks the signed history; normal cycles stay small."""
    return 20 if event_name == "push" else 4


def official_update_scan_limit(event_name, retry_limit=None):
    """Keep normal rotation, or repeat the original bounded retry budget."""
    if retry_limit is not None:
        if event_name != "workflow_dispatch" or type(retry_limit) is not int or retry_limit not in (24, 48):
            raise ValueError("Invalid publication retry scan budget")
        return retry_limit
    return 48 if event_name == "push" else 24


def resolve_retry_scan(event_name, default_tick, retry_once, tick, limit):
    """Only numeric scheduling selectors, never stale proof or private URLs.

    Preserve both dimensions of the original scan, even across a Paris
    half-day boundary. The fresh signed catalogue and live proof remain
    mandatory; a stale/invalid retry selector fails closed.
    """
    if retry_once == "false" and not tick and not limit:
        return default_tick, None
    if event_name != "workflow_dispatch" or retry_once != "true":
        raise ValueError("Retry scan selectors outside independent retry")
    # Compatibility with already queued old dispatches. A new retry always
    # supplies both values. The old retry used 24 even after a 48-site push.
    if not tick and not limit:
        return default_tick, 48
    if (not re.fullmatch(r"[1-9][0-9]{0,11}", tick)
            or limit not in ("24", "48")
            or not 0 <= default_tick - int(tick) <= 14):
        raise ValueError("Invalid or stale publication retry scan")
    return int(tick), int(limit)


def git_blob_sha(data):
    return sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()


def verify_published_head(published):
    """Anchor each public generation to the last successfully committed artifact.

    This prevents accidental drift from passing as approved, while allowing
    legitimately verified daily changes to survive tomorrow's sync even
    if the original source is temporarily unavailable.
    """
    record=json.loads(PUBLISHED_HEAD.read_text(encoding="utf-8"))
    require(record.get("schema")=="grossesondes.published-head.v1"
            and record.get("genesisBlobSha")==GENESIS_BLOB_SHA,
            "registre de publication manquant ou origine altérée")
    data=ROOT.joinpath("festivals.json").read_bytes()
    require(record.get("currentBlobSha")==git_blob_sha(data),
            "calendrier Git modifié hors synchroniseur")
    # The JSON object supplied to the validator must be the EXACT pinned
    # on-disk publication, not a modified in-memory object with unchanged
    # schema/count/date metadata.
    require(published==json.loads(data.decode("utf-8-sig")),
            "calendrier fourni divergent de sa version Git signée")
    require(record.get("calendarCount")==len(published.get("festivals",[]))
            and record.get("generatedAt")==published.get("generatedAt"),
            "métadonnées du calendrier divergent du registre")
    return record


def record_published_head(candidate, previous, *, previous_calendar=None, institutional_proofs=None):
    data=ROOT.joinpath("festivals.json").read_bytes()
    record=dict(previous)
    record["currentBlobSha"]=git_blob_sha(data)
    record["calendarCount"]=len(candidate["festivals"])
    record["generatedAt"]=candidate["generatedAt"]
    # Optional observation only. The existing pinned calendar is still the
    # authority, and an unavailable observer cannot permit or block publication.
    if previous_calendar is not None:
        try:
            from grossesondes_institutional_receipts import KEY, advance
            if institutional_proofs or KEY in previous:
                require(candidate == json.loads(data.decode("utf-8-sig")),
                        "receipt candidate differs from pinned calendar")
                record[KEY] = advance(previous, record, previous_calendar, candidate,
                                      institutional_proofs or [])
        except (ImportError, ValueError, TypeError, KeyError, AttributeError, OSError):
            # Preserve the old journal rather than erasing it or creating
            # false credit. Its older head binding will fail closed downstream.
            print("Journal de reçus institutionnels indisponible ; publication inchangée.")
    PUBLISHED_HEAD.write_text(json.dumps(record,ensure_ascii=False,indent=2)+"\n",
                              encoding="utf-8")

SOURCES=[
    ("festivals.json", CAL_URL, "festivals", 1),
    ("festival-history.json", HIS_URL, "knownFestivals", 2),
]

@contextmanager
def _origin_stage(code):
    """Attach a closed diagnostic category without changing the guard's exception."""
    try:
        yield
    except Exception as exc:
        if not hasattr(exc, "festivals_origin_stage"):
            exc.festivals_origin_stage = code
        raise


def read_production_bytes(url, *, opener=None, sleeper=None):
    """Retry only transient 5xx responses; never bypass the pinned reference."""
    opener = opener or urlopen
    sleeper = sleeper or sleep
    req = Request(url, headers={"User-Agent": "GrossesOndesCloudSync/1.0",
                                "Accept": "application/json"})
    for attempt in range(3):
        try:
            with opener(req, timeout=30) as res:
                with _origin_stage("ORIGIN_RESPONSE_INVALID"):
                    require(res.status == 200 and res.geturl() == url,
                            "source de production redirigée ou inaccessible")
                return res.read(2_000_001)
        except HTTPError as exc:
            if exc.code not in {500, 502, 503, 504} or attempt == 2:
                raise
            sleeper((2, 5)[attempt])


def load_production(reference_manifest, reader=None, *, reference_reader=None):
    """Keep the original patch authority, recognize only a reviewed site deployment.

    The legacy source SHA-256 values are immutable. A newer site snapshot may
    be acknowledged only through a separately reviewed exact byte hash and
    Git blob. It never becomes the baseline used for historical patch proofs.
    Unknown changes still require manual review; no learning from live data.
    """
    if reader is None:
        reader = read_production_bytes
    if reference_reader is None:
        reference_reader = lambda filename: (HISTORICAL_REFERENCE / filename).read_bytes()
    with _origin_stage("ORIGIN_MANIFEST_INVALID"):
        approved = reference_manifest.get("approvedSiteDeployment", {})
        allowed = approved.get("sources", {}) if isinstance(approved, dict) else {}
    data = {}
    generations = set()
    for filename,url,key,version in SOURCES:
        with _origin_stage("ORIGIN_MANIFEST_INVALID"):
            expected = reference_manifest["sources"][filename]
            require(expected["url"] == url, "URL de référence divergente")
            expected_digest, expected_count = expected["sha256"], expected["count"]
        try:
            raw = reader(url)
        except HTTPError:
            with _origin_stage("ORIGIN_HTTP_ERROR"):
                raise
        except (URLError, OSError):
            with _origin_stage("ORIGIN_TRANSPORT_ERROR"):
                raise
        except Exception:
            with _origin_stage("ORIGIN_FETCH_ERROR"):
                raise
        with _origin_stage("ORIGIN_RESPONSE_INVALID"):
            require(isinstance(raw,bytes) and len(raw)<=2_000_000,
                    "octets JSON non valides ou trop volumineux")
        digest = sha256(raw).hexdigest()
        if digest == expected_digest:
            generations.add("original")
            baseline_raw = raw
        else:
            deployment = allowed.get(filename) if isinstance(allowed, dict) else None
            with _origin_stage("ORIGIN_HASH_MISMATCH"):
                require(isinstance(deployment,dict)
                        and digest == deployment.get("sha256")
                        and git_blob_sha(raw) == deployment.get("gitBlobSha"),
                        "SOURCE INFOMANIAK MODIFIÉE : "+filename+" ; rebasage manuel nécessaire")
            with _origin_stage("ORIGIN_DEPLOYMENT_INVALID"):
                live = json.loads(raw.decode("utf-8-sig"))
                require(len(index(live,key,version)) == deployment.get("count"),
                        "volume du déploiement Infomaniak approuvé divergent")
            generations.add("approved_deployment")
            with _origin_stage("ORIGIN_LOCAL_REFERENCE_INVALID"):
                baseline_raw = reference_reader(filename)
                require(isinstance(baseline_raw,bytes) and len(baseline_raw)<=2_000_000
                        and sha256(baseline_raw).hexdigest() == expected_digest,
                        "référence historique locale altérée : "+filename)
        with _origin_stage("ORIGIN_LOCAL_REFERENCE_INVALID"):
            obj = json.loads(baseline_raw.decode("utf-8-sig"))
            require(len(index(obj,key,version)) == expected_count,
                    "volume de référence inattendu")
        data[filename] = obj
    with _origin_stage("ORIGIN_MIXED_GENERATIONS"):
        require(len(generations) == 1, "déploiement Infomaniak partiel : générations mélangées")
    return data


def _certified_new_commune_delta(old, new, *, allow_direct=False):
    """Safely retain independent town-centre pins on post-baseline editions.

    Non-baseline rows were previously required byte-identical, which prevented
    the already-validated independent city Publisher from ever geocoding a
    newly published future edition, including one with dates unknown.
    """
    if not isinstance(old, dict) or not isinstance(new, dict):
        return False
    geo = {
        "city", "lat", "lon", "showOnMap", "geoCity",
        "geoPrecision", "geoInsee", "geoSource", "geoVerification",
    }
    if any(old.get(k) != new.get(k)
           for k in set(old) | set(new) if k not in geo):
        return False
    proof = new.get("geoVerification")
    if (not isinstance(proof, dict)
            or not valid_commune_marker_identity(new)
            or proof.get("proofMode") not in (
                ("current-edition-commune-two-day.v1",) +
                (("current-edition-commune-direct-official.v1",
                  "signed-city-current-edition-centre.v1",
                  "current-edition-commune-linked-ticket.v1",
                  "current-edition-commune-billetweb-calendar.v1")
                 if allow_direct else ())
            )
            or proof.get("markerMeaning") != "centre_indicatif_de_commune"
            or proof.get("officialSite") != old.get("officialSite")
            or not isinstance(proof.get("firstObserved"), str)
            or not isinstance(proof.get("verifiedAt"), str)
            or (proof["firstObserved"] >= proof["verifiedAt"]
                if proof.get("proofMode") == "current-edition-commune-two-day.v1"
                else proof["firstObserved"] != proof["verifiedAt"])
            or old.get("showOnMap") is True
            or old.get("lat") is not None or old.get("lon") is not None
            or old.get("geoVerification") is not None
            or old.get("futureVenueConfirmed") is True
            or new.get("showOnMap") is not True
            or new.get("geoPrecision") != "commune"
            or not isinstance(new.get("city"), str)
            or not 2 <= len(new["city"]) <= 160
            or (old.get("city") is not None
                and norm(old["city"]) != norm(new["city"]))
            or not isinstance(new.get("geoInsee"), str)
            or re.fullmatch(r"[0-9AB]{5}", new["geoInsee"]) is None):
        return False
    if proof["proofMode"] == "current-edition-commune-billetweb-calendar.v1":
        if (not allow_direct or old.get("cancelled") is True
                or old.get("status") in (CANCELLED, POSTPONED)
                or old.get("geoPrecision") is not None):
            return False
    if proof["proofMode"] == "current-edition-commune-linked-ticket.v1":
        if (not allow_direct or not isinstance(old.get("startDate"), str)
                or not isinstance(old.get("endDate"), str)
                or not isinstance(old.get("officialSite"), str)):
            return False
    if proof["proofMode"] == "signed-city-current-edition-centre.v1":
        # This special direct route can only locate an ALREADY signed town
        # of a dated edition. It cannot invent or replace the municipality,
        # extrapolate one from an archive, or claim an exact venue entrance.
        if (not allow_direct
                or not isinstance(old.get("city"), str)
                or not old["city"].strip()
                or not isinstance(old.get("department"), str)
                or re.fullmatch(r"(?:\d{2,3}|2[AB])",
                                 old["department"].upper()) is None
                or not isinstance(old.get("startDate"), str)
                or not isinstance(old.get("endDate"), str)
                or norm(new.get("city")) != norm(old["city"])):
            return False
    for key, lower, upper in (("lat", -90, 90), ("lon", -180, 180)):
        value = new.get(key)
        if type(value) not in (int, float) or not isfinite(value):
            return False
        if not lower <= value <= upper:
            return False
    # No direct assertion of the exact festival entrance.
    if old.get("venue") != new.get("venue"):
        return False
    return True


def _valid_direct_ticket_note_delta(old, new):
    # The source and date must be the same signed direct ticket route.
    # This authorizes only the deterministic reconciliation of the stale
    # one-headliner note after a freshly validated additive bill.
    from grossesondes_signed_daily_ticket_roster import (
        direct_single_day_ticket_url, direct_ticket_note)
    if not direct_single_day_ticket_url(old, new.get("lastVerified", "")):
        return False
    names = new.get("lineup")
    return (isinstance(names, list)
            and new.get("notes") == direct_ticket_note(old, names)
            and new["notes"] != old.get("notes"))


def _verified_official_update_delta(old, new):
    """Authorize ONLY a Publisher-revalidated additive lineup or sale price."""
    if not isinstance(old, dict) or not isinstance(new, dict):
        return False
    changed = {k for k in set(old) | set(new)
               if (k not in old) != (k not in new) or old.get(k) != new.get(k)}
    if new.get("status") in (CANCELLED, POSTPONED) and "status" in changed:
        return valid_status_delta(old, new)
    # Exact deterministic normalization from previously signed artist names.
    # Do not let this exception authorize a lineup or any other field change.
    roster_metadata = reconciled_signed_roster_metadata(old)
    if roster_metadata and changed == set(roster_metadata) and new == {**old, **roster_metadata}:
        return True
    # Only strip a deterministic count refresh from the delta. The full
    # additive roster, audit sources and every other field still need checks.
    if "lineup" in changed and changed & {"notes", "verificationStatus"}:
        original_text = {k: old.get(k) for k in ("notes", "verificationStatus")}
        counts = reconciled_signed_roster_metadata(
            {**new, **original_text}, counts_only=True)
        if (counts and set(counts) == changed & {"notes", "verificationStatus"}
                and all(new.get(k) == v for k, v in counts.items())):
            changed -= set(counts)
    # Exact editorial normalization of an already signed certified marker.
    # No unrelated field, verification timestamp or source change is allowed.
    if changed == {"notes", "verificationStatus"}:
        expected = (reconciled_reviewed_venue_metadata(old)
                    or reconciled_archive_commune_metadata(old))
        if expected and all(new.get(k) == v for k, v in expected.items()):
            return True
    newly_dated = {"startDate", "endDate"} <= changed
    if (not changed or not changed <= OFFICIAL_UPDATE_FIELDS or
            not ({"lineup", "price"} & changed)
            and not (COMMUNE_UPDATE_FIELDS & changed)
            and not newly_dated and "notes" not in changed and "venue" not in changed):
        return False
    date_fields = {"startDate", "endDate", "days", "dateRangeIsContinuous",
                   "status", "verificationStatus"}
    if newly_dated:
        # Only an independently rechecked, signed, future unknown-date edition
        # may gain exact dates; it must keep all non-date editorial fields.
        if (not changed <= date_fields | {"lastVerified", "auditSources"}
                or old.get("startDate") is not None
                or old.get("endDate") is not None
                or old.get("status") != "Dates à venir"
                or not isinstance(old.get("name"), str)):
            return False
        matched = re.fullmatch(r"(.+)\s+(20[2-4]\d)", old["name"])
        if (not matched or not str(old.get("slug", "")).endswith("-" + matched[2])
                or not isinstance(new.get("startDate"), str)
                or not isinstance(new.get("endDate"), str)):
            return False
        try:
            begin = date.fromisoformat(new["startDate"])
            end = date.fromisoformat(new["endDate"])
        except ValueError:
            return False
        if (begin.year != int(matched[2]) or end.year != begin.year
                or not 1 <= (end - begin).days <= 7
                or new.get("days") != str((end - begin).days + 1)
                or new.get("dateRangeIsContinuous") is not True
                or new.get("status") != "Annoncé"
                or new.get("verificationStatus") !=
                    "Dates confirmées sur le site officiel"):
            return False
    elif changed & date_fields:
        return False
    from grossesondes_shared_concert_venue_geo import valid_shared_venue_delta
    shared_geo = valid_shared_venue_delta(old, new)
    if "futureVenueConfirmed" in changed and not shared_geo:
        return False
    if "venue" in changed and not shared_geo:
        from grossesondes_openagenda_linked_edition import MUNICIPAL_PUBLIC_CONFIDENCE
        geo = old.get("geoVerification")
        site = old.get("officialSite")
        if (old.get("venue") is not None
                or old.get("sourceConfidence") != MUNICIPAL_PUBLIC_CONFIDENCE
                or not isinstance(site, str) or old.get("source") != site
                or not valid_municipal_venue_label(new.get("venue"))
                or old.get("geoPrecision") != "commune"
                or old.get("showOnMap") is not True
                or not isinstance(geo, dict)
                or geo.get("proofMode") != "current-edition-commune-direct-official.v1"
                or geo.get("markerMeaning") != "centre_indicatif_de_commune"
                or changed & COMMUNE_UPDATE_FIELDS
                or not isinstance(new.get("auditSources"), list)
                or not any(u != site and isinstance(u, str)
                           and urlsplit(u).hostname == urlsplit(site).hostname
                           for u in new["auditSources"])):
            return False
    if "notes" in changed:
        # A Publisher may remove an obsolete undated claim OR reconcile a
        # specifically superseded ticket-status sentence. This guard verifies
        # an exact deterministic text delta, NOT its factual authority:
        # the Publisher must still independently fetch live first-party proof
        # and explicitly whitelist this slug as a verified official update.
        if (not isinstance(old.get("startDate"), str)
                or not isinstance(old.get("endDate"), str)
                or not isinstance(old.get("notes"), str)
                or not isinstance(new.get("notes"), str)
                or new["notes"] == old["notes"]):
            return False
        current_price = new.get("price")
        match = (re.search(r"(?:^| ; )Pass 4 jours : (\d{2,4}(?:,\d{2})?) €",
                           current_price)
                 if isinstance(current_price, str) else None)
        ticket_note = (expected_ticket_notes_after_official_sale(
            old["notes"], match.group(1) + " €")
            if match else old["notes"])
        if (new["notes"] != clean_obsolete_date_notes(old["notes"])
                and new["notes"] != ticket_note
                and new["notes"] != reconciled_split_edition_notes(old)
                and not ("venue" in changed and new["notes"] == municipal_venue_note(
                    dict(new, notes=old["notes"])))
                and not ("lineup" in changed and new["notes"] == municipal_lineup_note(
                    dict(new, notes=old["notes"])))
                and not ("lineup" in changed and _valid_direct_ticket_note_delta(old, new))):
            return False
    if COMMUNE_UPDATE_FIELDS & changed and not shared_geo:
        # Verify the certified marker IN ISOLATION so a price/roster update
        # cannot mask an unproved venue, arbitrary coordinate or fake source.
        commune_only = dict(old)
        for field in COMMUNE_UPDATE_FIELDS:
            if field in new:
                commune_only[field] = new[field]
            else:
                commune_only.pop(field, None)
        if not _certified_new_commune_delta(old, commune_only, allow_direct=True):
            return False
    old_names, new_names = old.get("lineup"), new.get("lineup")
    if "lineup" in changed:
        if old_names is None and old.get("bands") is None:
            # A legacy signed edition may not yet have a roster at all.
            # Independent current-edition proof can initialize it, never
            # infer names from the absence of a count.
            old_names = []
        if not isinstance(old_names, list) or not isinstance(new_names, list):
            return False
        # A Publisher-verified current-edition roster may collapse the same
        # solo artist recorded twice, once with its "celebrating the songs
        # of" performance description. No arbitrary deletion is allowed.
        cleaned = verified_artist_alias_cleanup(old_names, old_names)
        additive = (new_names[:len(old_names)] == old_names
                    and len(new_names) > len(old_names))
        cleaned_plus_additive = (
            cleaned != old_names and
            new_names[:len(cleaned)] == cleaned and
            len(new_names) >= len(cleaned))
        if (not (additive or cleaned_plus_additive)
                or (old.get("bands") is not None and
                    (type(old.get("bands")) is not int or old["bands"] != len(old_names)))
                or type(new.get("bands")) is not int
                or new["bands"] != len(new_names)):
            return False
    elif "bands" in changed:
        return False
    if "price" in changed:
        price = new.get("price")
        if not isinstance(price, str) or len(price) > 350:
            return False
        old_grid = parse_dated_ticket_summary(old.get("price"))
        new_grid = parse_dated_ticket_summary(price)
        if old_grid and (not new_grid or not set(old_grid[1]) <= set(new_grid[1])):
            return False
        if new_grid:
            try:
                if (new_grid[0] > date.fromisoformat(old["startDate"])
                        or (old.get("price") is not None and not old_grid)):
                    return False
            except (ValueError, TypeError, KeyError):
                return False
        old_tiers = parsed_seasonal_ticket_summary(old.get("price"))
        new_tiers = parsed_seasonal_ticket_summary(price)
        if old_tiers and (not new_tiers or not set(old_tiers) <= set(new_tiers)):
            return False
        old_announced = parse_announced_tariffs(old.get("price"), old)
        new_announced = parse_announced_tariffs(price, old)
        if old_announced and (not new_announced
                or not set(old_announced[0]) <= set(new_announced[0])
                or old_announced[1] not in (None, new_announced[1])):
            return False
        if new_announced and old.get("price") is not None and not old_announced:
            return False
        if ("billetterie officielle ouverte" not in price
                and not new_tiers and not new_grid and not new_announced):
            return False
        if new_tiers and old.get("price") is not None and not old_tiers:
            return False
    if "lastVerified" in changed and (
            not isinstance(new.get("lastVerified"), str)
            or new["lastVerified"] < old.get("lastVerified", "")):
        return False
    if "auditSources" in changed:
        before, after = old.get("auditSources") or [], new.get("auditSources")
        if (not isinstance(before, list) or not isinstance(after, list)
                or after[:len(before)] != before
                or len(after) > 20 or not old.get("officialSite")):
            return False
        site = urlsplit(old["officialSite"]).hostname
        # The independently re-read address of a reviewed venue edition
        # can live on its official tourism partner's exact event page.
        # This is not a general external-audit or private-URL exception.
        from grossesondes_reviewed_venue_city import reviewed_venue_route
        route = reviewed_venue_route(old)
        location_url = (route.get("locationUrl") if route
                        and COMMUNE_UPDATE_FIELDS & changed else None)
        if any(not isinstance(u, str) or
               (urlsplit(u).hostname != site and u != location_url)
               for u in after[len(before):]):
            return False
    return True

def safe_target(baseline, candidate, currently_published,
                verified_official_updates=frozenset()):
    """Le catalogue cloud courant doit être exactement la base ou une version
    précédemment validée de la nouvelle cible; jamais une variante imprévue.
    """
    original=index(baseline,"festivals",1)
    target=index(candidate,"festivals",1)
    live=index(currently_published,"festivals",1)
    require(len(original)<=len(target),"la fusion retirerait des fiches")
    require(set(original).issubset(set(target)),"édition de référence supprimée")
    require(set(original).issubset(set(live)),"édition publique supprimée")
    require(set(live).issubset(set(target)),"édition publique absente du patch cumulatif")
    require(list(original)==list(target)[:len(original)],
            "ordre ou identité des anciennes éditions altéré")
    # A legacy baseline or private patch is not authority for status transitions.
    for slug, current in live.items():
        new = target[slug]
        if (current.get("status") != new.get("status") or
                current.get("cancelled") != new.get("cancelled")) and (
                current.get("status") in (CANCELLED, POSTPONED) or
                new.get("status") in (CANCELLED, POSTPONED) or
                current.get("cancelled") is True or new.get("cancelled") is True):
            require(slug in verified_official_updates and valid_status_delta(current, new),
                    "statut officiel sans preuve independante : " + slug)
    for slug, old in original.items():
        new=target[slug]
        current=live[slug]
        # The legacy baseline alone cannot authorize an unproven switch from
        # a future unknown-date edition to arbitrary supplied dates.
        if ((current.get("startDate") is None or current.get("endDate") is None)
                and (new.get("startDate") != current.get("startDate")
                     or new.get("endDate") != current.get("endDate"))):
            require(slug in verified_official_updates and
                    _verified_official_update_delta(current, new),
                    "dates futures sans preuve officielle independante : " + slug)
            continue
        if (slug in verified_official_updates and current != new):
            require(_verified_official_update_delta(current, new),
                    "mise a jour officielle non prouvee : "+slug)
            continue
        keys=set(old)|set(new)|set(current)
        for k in keys:
            if old.get(k)==new.get(k):
                require(k in current and current[k]==old.get(k) if k in old else k not in current,
                        "champ non prévu modifié : "+slug+"."+k)
            else:
                # Une valeur publique déjà modifiée doit être soit la valeur de
                # référence, soit la valeur exacte admissible du patch.
                require(
                    (k in old and k in current and current[k]==old[k]) or
                    (k in new and k in current and current[k]==new[k]) or
                    (k not in current and k not in old),
                    "champ public modifié hors du périmètre autorisé : "+slug+"."+k
                )
    for slug in set(live)-set(original):
        require(
            live[slug] == target[slug] or
            _certified_new_commune_delta(live[slug], target[slug]) or
            (slug in verified_official_updates and
             _verified_official_update_delta(live[slug], target[slug])),
            "ancienne édition ajoutée devenue incohérente : " + slug
        )
    # On n'accepte pas un glissement silencieux de métadonnées de schéma.
    require(baseline.get("schema")==currently_published.get("schema")==candidate.get("schema")==1,
            "version de schéma différente")
    return currently_published["festivals"]!=candidate["festivals"]

def future_map_coverage(calendar, today):
    """Count real future editions and their geocoding gaps, never assign pins.

    An absent showOnMap flag is UNKNOWN (not proof the frontend displays it).
    A geographic coordinate is only 'present', not proof of this year's venue.
    This report is observational and cannot enable a publication or map pin.
    """
    current = date.fromisoformat(today)
    if (not isinstance(calendar, dict) or calendar.get("schema") != 1
            or not isinstance(calendar.get("festivals"), list)):
        raise ValueError("Invalid future map coverage catalogue")
    upcoming = []
    undated = 0
    for row in calendar["festivals"]:
        if not isinstance(row, dict):
            raise ValueError("Invalid festival in future map coverage")
        raw = row.get("startDate")
        if raw is None:
            undated += 1
            continue
        if not isinstance(raw, str):
            raise ValueError("Invalid festival start date for map coverage")
        if date.fromisoformat(raw) > current:
            upcoming.append(row)
    def has_coords(row):
        lat, lon = row.get("lat"), row.get("lon")
        return (type(lat) in (int, float) and type(lon) in (int, float)
                and isfinite(lat) and isfinite(lon)
                and -90 <= lat <= 90 and -180 <= lon <= 180)
    geocoded = [row for row in upcoming if has_coords(row)]
    return {
        "dated_future_editions": len(upcoming),
        "undated_catalogue_editions": undated,
        "coordinates_present": len(geocoded),
        "coordinates_missing": len(upcoming) - len(geocoded),
        "explicitly_hidden": sum(row.get("showOnMap") is False
                                 for row in upcoming),
        "explicitly_visible_flag": sum(row.get("showOnMap") is True
                                       for row in upcoming),
        "visibility_flag_absent": sum(row.get("showOnMap") is None
                                      for row in upcoming),
        "coordinates_present_not_explicitly_hidden": sum(
            has_coords(row) and row.get("showOnMap") is not False
            for row in upcoming),
        "city_missing": sum(
            not isinstance(row.get("city"), str) or
            not row.get("city", "").strip() for row in upcoming),
    }


def build_candidate(snapshot, published, patch, official_sources, today, trusted_published=False,
                    geo_review=None, geo_fetcher=None, city_review=None,
                    city_fetcher=None, city_admin_reader=None,
                    official_update_fetcher=None, official_update_tick=None,
                    official_update_limit=8, official_update_browser_fetcher=None,
                    official_update_browser_sites=(), admin_metadata_reader=None,
                    official_update_poster_reader=None, official_update_sitemap_reader=None,
                    official_update_external_poster_reader=None,
                    linked_edition_fetcher=None):
    proven,report=stage(
        snapshot["festivals.json"],snapshot["festival-history.json"],
        patch,official_sources,today,
        published_calendar=published["festivals.json"],
        published_history=published["festival-history.json"],
    )
    # Une seule extension historique approuvée est admissible, sans toucher
    # à l'empreinte immuable des 170 archives sur Infomaniak.
    validate_history_extension(
        snapshot["festival-history.json"], published["festival-history.json"]
    )
    if trusted_published:
        # The signed Git blob of the last published calendar was checked by
        # verify_published_head(). Preserve already validated later changes.
        # New changes can still enter ONLY through independently proven stage().
        reference = published["festivals.json"]
        target = merge_staged_with_approved(snapshot["festivals.json"], proven, reference)
        report["trusted_calendar_base"] = "publication_precedente_signee"
    elif published["festivals.json"] == snapshot["festivals.json"]:
        reference = snapshot["festivals.json"]
        target = proven
        report["trusted_calendar_base"] = "production_initiale_123"
    else:
        reference = approved_calendar(snapshot["festivals.json"])
        target = merge_staged_with_approved(snapshot["festivals.json"], proven, reference)
        report["trusted_calendar_base"] = "publication_approuvee_124"
    # Distinct same-year editions require fresh independent root + detail
    # evidence, not a private proposal or a relaxation of annual dedup.
    if trusted_published and linked_edition_fetcher is not None:
        target, linked_report = apply_linked_editions(
            target, published["festivals.json"], published["festival-history.json"],
            patch, today, linked_edition_fetcher,
            tick=official_update_tick if type(official_update_tick) is int else 0)
        report["accepted_additions"].extend(linked_report["accepted"])
        report["source_proofs"].extend(linked_report["source_proofs"])
        report["linked_edition_publisher"] = linked_report
    # Only two pinned current-edition organizer pages can add the verified
    # Cernunnos 2027 daily running order. The private cumulative patch is
    # never trusted as proof of any new band or appearance date.
    for position, row in enumerate(target["festivals"]):
        if row.get("slug") != "cernunnos-pagan-fest":
            continue
        updated = revalidate_cernunnos_running_order(
            row, official_sources.get("cernunnos_running_order", ""),
            official_sources.get("cernunnos_groups", ""), today
        )
        if updated is not None:
            target["festivals"][position] = updated
            # This is a real, independently rechecked content change.
            # Do not leave generatedAt at the previous publication date.
            target["generatedAt"] = today
            report["accepted_updates"].append({
                "slug": "cernunnos-pagan-fest",
                "fields": list(CERNUNNOS_LIVE_FIELDS),
            })
            report["source_proofs"].extend([GROUPS_URL, RUNNING_ORDER_URL])
        break
    # Geographical updates are orthogonal to the cumulative archive patch:
    # they apply ONLY to entries already present in the signed live calendar.
    # Fresh, independently re-fetched venue proof is mandatory each time.
    if trusted_published:
        extra = {"fetcher": geo_fetcher} if geo_fetcher is not None else {}
        target, geo_report = apply_independently_verified_geo(
            target, published["festivals.json"], geo_review, today, **extra)
    else:
        geo_report = {
            "private_report": "signed_head_not_verified",
            "private_two_day_candidates": 0,
            "independent_rechecks": 0,
            "accepted_geo_updates": [], "held_geo": 0,
            "publication_authorized_by_private_report": False,
        }
    report["future_geo_publisher"] = geo_report
    if trusted_published:
        extra = {}
        if city_fetcher is not None:
            extra["fetcher"] = city_fetcher
        if city_admin_reader is not None:
            extra["admin_reader"] = city_admin_reader
        target, city_report = apply_independently_verified_city(
            target, published["festivals.json"], city_review, today, **extra)
    else:
        city_report = {
            "private_report": "signed_head_not_verified",
            "private_two_day_candidates": 0,
            "independent_rechecks": 0,
            "accepted_city_updates": [],
            "held_city": 0,
            "publication_authorized_by_private_report": False,
        }
    report["future_city_publisher"] = city_report
    # Two independently validated update stages may concern ONE signed row:
    # first the qualified ticket status, then the verified official ticket
    # price/lineup. Freeze and validate the earlier stage separately rather
    # than rejecting it or treating its unrelated fields as official proof.
    before_official = deepcopy(target)
    if trusted_published and official_update_fetcher is not None:
        target, first_party_report = apply_independently_verified_updates(
            target, published["festivals.json"], today,
            fetch=official_update_fetcher, limit=official_update_limit,
            tick=official_update_tick, browser_fetch=official_update_browser_fetcher,
            browser_sites=official_update_browser_sites,
            poster_reader=official_update_poster_reader,
            external_poster_reader=official_update_external_poster_reader,
            sitemap_reader=official_update_sitemap_reader)
        report["accepted_updates"].extend(
            {"slug": record["slug"], "fields": record["fields"]}
            for record in first_party_report["accepted_changes"])
        published_by_slug = {
            r["slug"]: r for r in published["festivals.json"]["festivals"]}
        report["source_proofs"].extend(
            published_by_slug[slug]["officialSite"]
            for slug in first_party_report["accepted"])
    else:
        first_party_report = {"checked_official_hosts": 0,
                              "rechecked_pages": 0, "accepted": [],
                              "accepted_changes": [], "unavailable": 0,
                              "private_proposal_is_authority": False}
    report["existing_first_party_updates"] = first_party_report
    if first_party_report["accepted"]:
        # Phase 1: all pre-existing stage/geo/ticket changes must ALREADY
        # pass the original signed publication guard without this official
        # update granting any additional authority to those earlier fields.
        safe_target(reference, before_official, published["festivals.json"])
        # Phase 2: the official recheck may change only its proven fields
        # relative to the independently validated intermediate catalogue.
        safe_target(
            before_official, target, before_official,
            verified_official_updates=frozenset(first_party_report["accepted"]))
        changed = (published["festivals.json"]["festivals"] != target["festivals"])
    else:
        # Keep the original three-argument contract for existing security
        # instrumentation and all no-new-update situations.
        changed = safe_target(reference, target, published["festivals.json"])
    # Keep the independent administrative enrichment AFTER both existing
    # publication guards. It is not authority for any other field or stage.
    if trusted_published and admin_metadata_reader is not None:
        target, admin_report = apply_admin_metadata(
            target, published["festivals.json"], today, reader=admin_metadata_reader)
        report["accepted_updates"].extend(
            {"slug": item["slug"], "fields": list(item["fields"])}
            for item in admin_report["accepted"])
        report["source_proofs"].extend(item["source"] for item in admin_report["accepted"])
        report["administrative_metadata"] = admin_report
        changed = changed or bool(admin_report["accepted"])
    # Editorial withdrawal is a distinct, removal-only authorization.
    # Run after every independent proof guard; never infer a replacement
    # source or rewrite the immutable historical reference. The normal
    # Publisher commits the result and its exact published-head digest.
    retired_links = []
    if trusted_published:
        target, retired_links = retire_catalogue_links(target)
        if retired_links:
            target["generatedAt"] = today
            report["accepted_updates"].extend(retired_links)
            changed = True
    report["retired_public_links"] = retired_links
    report["candidate_total"] = len(target["festivals"])
    report["future_map_coverage"] = future_map_coverage(target, today)
    if not changed:
        target["generatedAt"]=published["festivals.json"]["generatedAt"]
    report["changed"]=changed
    report["publication"]="PREVIEW" if not changed else "EN ATTENTE AUTORISATION"
    return target,report

def collect_registered_update_sources(patch, original, fetcher=official_text):
    """Re-fetch original officialSite, never the private patch's evidence URLs.

    Legacy festival-specific validations keep their existing dedicated sources.
    Typed JSON-LD proposals require an independent HTML fetch even for those
    festivals. Cache per (URL, representation) so editions sharing a site each
    receive the same re-fetched proof, without making redundant requests.
    """
    known_legacy={"cernunnos-pagan-fest","fantasmagorik-fest-2026",
                  "autfest-2027","festival-metal-vouziers-2026",
                  "winter-rising-fest-2026"}
    sources={}
    fetched={}
    for update in patch.get("updates",[])[:15]:
        slug=update.get("slug")
        item=original.get(slug,{})
        url=item.get("officialSite")
        if not isinstance(url,str):
            continue
        mode=update.get("proofMode")
        if mode == PROOF_MODE:
            key,raw="registered-schema:"+slug,True
        elif mode == TICKET_PROOF_MODE:
            key,raw="registered-ticket:"+slug,True
        elif mode is None and slug not in known_legacy:
            key,raw="registered:"+slug,False
        else:
            # Unsupported proof modes may not trigger arbitrary network reads.
            continue
        cache_key=(url,raw)
        if cache_key not in fetched:
            try:
                fetched[cache_key]=fetcher(url,registered=True,raw=raw)
            except Exception:
                fetched[cache_key]=""
                print("Site officiel enregistré inaccessible pour "+slug+
                      " : modifications différées.")
        sources[key]=fetched[cache_key]
    return sources


def collect_registered_edition_sources(patch, original, fetcher=official_text,
                                       archived=None, published_slugs=None,
                                       browser_fetcher=None,
                                       alternate_fetcher=fetch_public_html):
    """Fetch only registered first-party parents (published or archived).

    Both parent registries come from the immutable Infomaniak snapshots;
    never fetch a URL supplied by the private proposal. The archive path
    needs its separate proof mode and cannot silently borrow old metadata.
    """
    sources={}
    cached={}
    browser_checks = 0
    # Ten fresh first-party fetches per run protect latency and remote sites.
    # Crucially, skip editions ALREADY on the signed published calendar before
    # applying this batch limit. Otherwise the first ten private additions
    # are checked forever and later editions starve.
    if published_slugs is None:
        published_slugs = set()
    if (not isinstance(published_slugs, (set, frozenset))
            or any(not isinstance(x, str) for x in published_slugs)):
        raise ValueError("Invalid signed published edition identities")
    ready = []
    for addition in patch.get("additions", []):
        if not isinstance(addition, dict):
            continue
        if (addition.get("slug") not in published_slugs
                and addition.get("proofMode") in (
                    EDITION_PROOF_MODE, ARCHIVED_PROOF_MODE,
                    HTML_PROOF_MODE, ARCHIVED_HTML_PROOF_MODE,
                    ARCHIVED_BROWSER_PROOF_MODE, ARCHIVED_UNDATED_PROOF_MODE)):
            ready.append(addition)
        if len(ready) == 10:
            break
    for proposed in ready:
        mode=proposed.get("proofMode")
        if mode not in (EDITION_PROOF_MODE, ARCHIVED_PROOF_MODE,
                        HTML_PROOF_MODE, ARCHIVED_HTML_PROOF_MODE,
                        ARCHIVED_BROWSER_PROOF_MODE, ARCHIVED_UNDATED_PROOF_MODE):
            continue
        slug=proposed.get("slug")
        registered = (archived if mode in (
            ARCHIVED_PROOF_MODE, ARCHIVED_HTML_PROOF_MODE,
            ARCHIVED_BROWSER_PROOF_MODE, ARCHIVED_UNDATED_PROOF_MODE) else original)
        if not isinstance(registered, dict):
            continue
        parent=registered.get(proposed.get("originSlug"),{})
        if not isinstance(parent, dict):
            continue
        url=parent.get("officialSite")
        proof_url=url
        alternate = None
        if mode == ARCHIVED_HTML_PROOF_MODE:
            try:
                year = date.fromisoformat(proposed.get("startDate")).year
                alternate = alternate_archived_parent(parent, year)
            except (TypeError, ValueError):
                alternate = None
            if (alternate is not None
                    and proposed.get("officialSite") == alternate["officialSite"]
                    and proposed.get("source") == alternate["officialSite"]
                    and proposed.get("evidence") == [alternate["officialSite"]]):
                proof_url = alternate["officialSite"]
            else:
                alternate = None
            pinned = PINNED_ARCHIVED_HTML_SOURCES.get(proposed.get("originSlug"))
            if (isinstance(pinned,dict)
                    and pinned["officialSite"] == url
                    and proposed.get("startDate","")[:4] == str(pinned["year"])
                    and proposed.get("endDate","")[:4] == str(pinned["year"])
                    and pinned_first_party(url, pinned["proofUrl"])):
                # A pre-reviewed fixed first-party page; NEVER from the patch.
                proof_url=pinned["proofUrl"]
        if not isinstance(proof_url, str):
            continue
        browser_mode = mode == ARCHIVED_BROWSER_PROOF_MODE
        # Browser mode is never inferred from raw HTML and cannot be
        # satisfied by a URL, HTML, or marker carried in the private patch.
        if browser_mode:
            if browser_checks >= 2 or not organizer_homepage(url):
                continue
            browser_checks += 1
        cache_key = (proof_url, "rendered" if browser_mode else
                     "alternate" if alternate is not None else "raw")
        if cache_key not in cached:
            if browser_mode:
                try:
                    # The browser re-fetches the IMMUTABLE archived origin in
                    # a fresh public runner, with same-host request isolation.
                    # Never run untrusted JavaScript with the private token
                    # or repository write credentials. Browser HTML is handed
                    # off by the secretless read-only job of this SAME run.
                    if browser_fetcher is None:
                        raise ValueError("Isolated browser evidence unavailable")
                    raw = None
                    try:
                        raw = fetcher(url, registered=True, raw=True)
                    except (OSError, TimeoutError, ValueError, UnicodeError):
                        # HTTP unavailable != HTTP contradictory. Rendered
                        # official DOM may still independently prove the date.
                        pass
                    rendered = browser_fetcher(url)
                    if (not isinstance(rendered, str)
                            or not 0 < len(rendered.encode("utf-8")) <= 1_400_000):
                        raise ValueError("Invalid isolated browser HTML")
                    year = int(str(proposed.get("startDate", ""))[:4])
                    actual = official_date(rendered, parent, year)
                    raw_dates = official_date(raw, parent, year) if raw is not None else None
                    conflicting_raw = (
                        raw is not None and
                        private_date_rejection_reason(raw, parent, year)
                        == "official_html_conflicting_future_ranges")
                    if (actual is None or conflicting_raw
                            or (raw_dates is not None and raw_dates != actual)):
                        raise ValueError("Conflicting browser and raw official dates")
                    cached[cache_key] = rendered
                except Exception:
                    cached[cache_key] = ""
                    print("Contre-preuve navigateur indisponible pour "+str(slug))
            else:
                try:
                    cached[cache_key] = (alternate_fetcher(proof_url)
                                         if alternate is not None else fetcher(
                                             proof_url, registered=True, raw=True))
                except Exception:
                    cached[cache_key] = ""
                    print("Preuve officielle de nouvelle édition indisponible pour "+str(slug))
        sources["registered-edition:"+str(slug)] = cached[cache_key]
        if browser_mode and cached[cache_key]:
            sources["registered-edition-browser-verified:"+str(slug)] = True
        if proof_url != url:
            sources["registered-edition-proof-url:"+str(slug)]=proof_url
    return sources


def collect_signed_tourism_renewals(history, published, today, *,
                                    fetcher=fetch_public_html, tick=0,
                                    limit=4):
    """Publisher-owned candidates from immutable signed historical sources.

    A private dossier does not supply a network target, source status, place,
    lineup, price or publication authority. Each HTTPS URL was already signed
    in a historical audit, and the publisher fetches and reproves the current
    edition itself before it can reach the normal stage() collision gate.
    """
    selected = signed_tourism_rotation(
        history, published, today, limit=limit, tick=tick)
    additions, sources = [], {}
    for parent, url, year in selected:
        try:
            html = fetcher(url)
            row = signed_tourism_proposal(parent, url, year, html, today)
            if row is None or validate_signed_tourism_row(
                    row, parent, html, today) is None:
                continue
        except (OSError, TypeError, ValueError, UnicodeError, KeyError):
            continue
        slug = row["slug"]
        additions.append(row)
        sources["registered-tourism:" + slug] = html
        sources["registered-tourism-verified:" + slug] = True
    return additions, sources, len(selected)


def collect_registered_institutional_sources(patch, published_slugs,
                                             today, fetcher=None):
    """Independent first-party index recheck for never-before-published events.

    Strict two-request chain per candidate: approved institution index first,
    live title+same-origin festival link second. Never fetch untrusted private
    addresses without an index independently resolving them.
    """
    sources = {}
    if not isinstance(published_slugs, (set, frozenset)):
        raise ValueError("Signed catalogue identities required")
    try:
        ordinal = datetime.fromisoformat(today).toordinal()
    except (TypeError, ValueError) as exc:
        raise ValueError("Actual publisher date required") from exc
    eligible = sorted((
        row for row in patch.get("additions", [])
        if (isinstance(row, dict)
            and row.get("proofMode") == INSTITUTIONAL_PROOF_MODE
            and row.get("slug") not in published_slugs
            and validate_private_institutional(row, today) is not None)
    ), key=lambda row: row["slug"])
    if not eligible:
        return sources
    # Daily round-robin keeps a permanently inaccessible first source from
    # starving later institutions, without widening the two-probe budget.
    begin = (ordinal * 2) % len(eligible)
    selected = [
        eligible[(begin+i) % len(eligible)]
        for i in range(min(2, len(eligible)))
    ]
    for row in selected:
        slug = row["slug"]
        try:
            html = independently_fetch_institutional(
                row, today, **({"fetch": fetcher} if fetcher is not None else {}))
            verified = validate_independent_institutional(row, html, today)
            if verified is None:
                continue
            sources["registered-institutional:"+slug] = html
            sources["registered-institutional-verified:"+slug] = True
            sources["registered-institutional-proof-url:"+slug] = verified["source"]
        except (ValueError, OSError, UnicodeError, TypeError, KeyError):
            # No raw URL or HTML is copied to the public publisher summary.
            print("Date institutionnelle non revérifiée, candidate conservée en attente.")
    return sources


def collect_registered_linked_sources(patch, published_slugs, today,
                                      institution_fetch=None, organizer_fetch=None, reviewed_ticket_fetch=None):
    """Independently rederive a newly trusted website from an approved agenda.

    A private link, URL, signature, dates, or favorable flag never expands
    the network allowlist. The destination must first be rediscovered by a
    fresh approved institutional index -> exact detail -> visible festival
    website link. Then safe pinned HTTPS verifies complete organizer dates.
    """
    if not isinstance(published_slugs, (set, frozenset)):
        raise ValueError("Signed catalogue identities required")
    try:
        ordinal = datetime.fromisoformat(today).toordinal()
    except (TypeError, ValueError) as exc:
        raise ValueError("Publisher date required") from exc
    eligible = sorted((
        row for row in patch.get("additions", [])
        if (isinstance(row, dict)
            and row.get("slug") not in published_slugs
            and ((row.get("proofMode") == LINKED_PROOF_MODE
                  and validate_private_linked(row, today) is not None)
                 or (row.get("proofMode") == REVIEWED_TICKET_MODE
                     and validate_private_reviewed_ticket(row, today) is not None)))
    ), key=lambda r: r["slug"])
    if not eligible:
        return {}
    # Share the existing bounded slot. A reviewed ticket pair consumes
    # the whole slot (two pages plus two robots reads). When present, each
    # candidate can be first on a distinct day; no second-position starvation.
    paired = any(row.get("proofMode") == REVIEWED_TICKET_MODE for row in eligible)
    begin = (ordinal if paired else ordinal * 2) % len(eligible)
    selected = [eligible[(begin+i) % len(eligible)]
                for i in range(min(2, len(eligible)))]
    if selected[0].get("proofMode") == REVIEWED_TICKET_MODE:
        selected = selected[:1]
    elif len(selected) > 1 and selected[1].get("proofMode") == REVIEWED_TICKET_MODE:
        selected = selected[:1]
    result = {}
    for row in selected:
        slug = row["slug"]
        try:
            kwargs = {}
            if row.get("proofMode") == REVIEWED_TICKET_MODE:
                if reviewed_ticket_fetch is not None:
                    kwargs["fetch"] = reviewed_ticket_fetch
                checked = independently_verify_reviewed_ticket(row, today, **kwargs)
                if checked is not None:
                    result["registered-reviewed-ticket:" + slug] = checked
                    result["registered-reviewed-ticket-verified:" + slug] = True
                continue
            if institution_fetch is not None:
                kwargs["institution_fetch"] = institution_fetch
            if organizer_fetch is not None:
                kwargs["organizer_fetch"] = organizer_fetch
            checked = independently_verify_linked(row, today, **kwargs)
            if checked is None:
                continue
            result["registered-linked:"+slug] = checked
            result["registered-linked-verified:"+slug] = True
        except (OSError, TypeError, ValueError, UnicodeError, KeyError):
            print("Lien institutionnel / site festival non revérifié ; nouvelle édition retenue.")
    return result


def collect_registered_directory_sources(
        patch, published_slugs, today, directory_fetch=None,
        organizer_fetch=None):
    """Publisher independently rederives directory -> festival -> exact dates.

    The candidate URL comes only from a fixed-name-derived directory path.
    The official domain is NEVER fetched just because it appears in a private
    patch; the independent directory must first identify that exact domain.
    """
    if not isinstance(published_slugs, (set, frozenset)):
        raise ValueError("Signed published catalogue identities required")
    try:
        ordinal = date.fromisoformat(today).toordinal()
    except (TypeError, ValueError) as exc:
        raise ValueError("Actual publisher day required") from exc
    candidates = sorted((
        row for row in patch.get("additions", [])
        if (isinstance(row, dict)
            and row.get("proofMode") == DIRECTORY_PROOF_MODE
            and row.get("slug") not in published_slugs
            and validate_private_directory(row, today) is not None)
    ), key=lambda row: row["slug"])
    if not candidates:
        return {}
    start = (ordinal * 2) % len(candidates)
    chosen = [candidates[(start + i) % len(candidates)]
              for i in range(min(2, len(candidates)))]
    sources = {}
    for row in chosen:
        try:
            kwargs = {}
            if directory_fetch is not None:
                kwargs["directory_fetch"] = directory_fetch
            if organizer_fetch is not None:
                kwargs["organizer_fetch"] = organizer_fetch
            verified = independently_verify_directory(row, today, **kwargs)
            if verified is None:
                continue
            slug = row["slug"]
            sources["registered-directory:" + slug] = verified
            sources["registered-directory-verified:" + slug] = True
        except (OSError, ValueError, TypeError, UnicodeError, KeyError):
            print("Nouvelle édition sans preuve annuaire/site indépendante.")
    return sources



def collect_registered_openagenda_sources(
        patch, published_slugs, today, event_fetch=None,
        organizer_fetch=None):
    """Re-fetch public OpenAgenda attribution BEFORE any proposed website.

    An untrusted private event URL must be a canonical openagenda.com event;
    the independent LIVE page alone chooses the eligible first-party site.
    Website/date/genre proofs are independently recovered on this runner.
    """
    if not isinstance(published_slugs, (set, frozenset)):
        raise ValueError("Signed published identities required")
    try:
        ordinal = date.fromisoformat(today).toordinal()
    except (TypeError, ValueError) as exc:
        raise ValueError("Actual publisher date required") from exc
    candidates = sorted((
        row for row in patch.get("additions", [])
        if (isinstance(row, dict)
            and row.get("proofMode") == OPENAGENDA_LINKED_PROOF_MODE
            and row.get("slug") not in published_slugs
            and validate_private_openagenda_linked(row, today) is not None)
    ), key=lambda row: row["slug"])
    if not candidates:
        return {}
    start = (ordinal * 2) % len(candidates)
    selected = [candidates[(start + n) % len(candidates)]
                for n in range(min(2, len(candidates)))]
    sources = {}
    for row in selected:
        try:
            opts = {}
            if event_fetch is not None:
                opts["event_fetch"] = event_fetch
            if organizer_fetch is not None:
                opts["organizer_fetch"] = organizer_fetch
            proven = independently_verify_openagenda_linked(
                row, today, **opts)
            if proven is None:
                continue
            slug = row["slug"]
            sources["registered-openagenda:" + slug] = proven
            sources["registered-openagenda-verified:" + slug] = True
        except (OSError, ValueError, TypeError, UnicodeError, KeyError):
            print("OpenAgenda/organizer festival evidence not re-confirmed.")
    return sources


def collect_registered_direct_first_party_sources(
        patch, published_slugs, today, fetch=None):
    """Current official edition facts, reread exclusively at official domain.

    A private proposal may nominate any canonical branded festival domain.
    Its date/location claim remains untrusted; no third-party event source,
    fixed festival registry or external repetition of dates is required.
    """
    if not isinstance(published_slugs, (set, frozenset)):
        raise ValueError("Signed catalogue identities required")
    try:
        ordinal = date.fromisoformat(today).toordinal()
    except (TypeError, ValueError) as exc:
        raise ValueError("Actual Publisher day required") from exc
    candidates = sorted((
        row for row in patch.get("additions", [])
        if (isinstance(row, dict)
            and row.get("proofMode") == DIRECT_FIRST_PARTY_PROOF_MODE
            and row.get("slug") not in published_slugs
            and validate_private_direct_first_party(row, today) is not None)
    ), key=lambda row: row["slug"])
    if not candidates:
        return {}
    offset = (ordinal * 2) % len(candidates)
    selected = [candidates[(offset + i) % len(candidates)]
                for i in range(min(2, len(candidates)))]
    sources = {}
    for row in selected:
        try:
            opts = {"fetch": fetch} if fetch is not None else {}
            proven = independently_verify_direct_first_party(
                row, today, **opts)
            if proven is None:
                continue
            slug = row["slug"]
            sources["registered-direct-first-party:" + slug] = proven
            sources["registered-direct-first-party-verified:" + slug] = True
        except (OSError, ValueError, TypeError, UnicodeError, KeyError):
            print("Festival first-party edition not reconfirmed by Publisher.")
    return sources




def collect_registered_direct_undated_sources(
        patch, published_slugs, today, fetch=None):
    """Publisher re-check for a NEW officially announced undated edition.

    Patch data does not authorize a new host by itself; it must match the
    deterministic exact first-party proposal contract. The Publisher then
    independently downloads the festival root, checks its open-world
    branded identity, genre, future-edition announcement and missing dates.
    """
    if not isinstance(published_slugs, (set, frozenset)):
        raise ValueError("Signed published festival identities required")
    try:
        ordinal = date.fromisoformat(today).toordinal()
    except (TypeError, ValueError) as exc:
        raise ValueError("Actual Publisher date required") from exc
    candidates = sorted((
        row for row in patch.get("additions", [])
        if (isinstance(row, dict)
            and row.get("proofMode") == DIRECT_UNDATED_PROOF_MODE
            and row.get("slug") not in published_slugs
            and validate_private_direct_undated(row, today) is not None)
    ), key=lambda row: row["slug"])
    if not candidates:
        return {}
    offset = ordinal % len(candidates)
    selected = [candidates[(offset + i) % len(candidates)]
                for i in range(min(4, len(candidates)))]
    sources = {}
    for row in selected:
        try:
            opts = {"fetch": fetch} if fetch is not None else {}
            checked = independently_verify_direct_undated(
                row, today, **opts)
            if checked is None:
                continue
            slug = row["slug"]
            sources["registered-direct-undated:" + slug] = checked
            sources["registered-direct-undated-verified:" + slug] = True
        except (OSError, TimeoutError, ValueError, TypeError, UnicodeError):
            print("First-party undated festival edition not confirmed.")
    return sources


def collect_registered_venue_reciprocal_sources(
        patch, published_slugs, today, fetch=None):
    """Independently recheck two-site reciprocal festival proof on Publisher.

    The nominated HTTPS festival root may only produce a source AFTER its
    own edition and a real venue site's exact-title, dated event page and
    organizer-site backlink agree. Venue host is newly rederived today.
    No private URL is granted a trusted-host role by patch membership.
    """
    if not isinstance(published_slugs, (set, frozenset)):
        raise ValueError("Signed catalogue identities required")
    try:
        ordinal = date.fromisoformat(today).toordinal()
    except (TypeError, ValueError) as exc:
        raise ValueError("Actual Publisher date required") from exc
    candidates = sorted((
        row for row in patch.get("additions", [])
        if (isinstance(row, dict)
            and row.get("proofMode") == VENUE_RECIPROCAL_PROOF_MODE
            and row.get("slug") not in published_slugs
            and validate_private_venue_reciprocal(row, today) is not None)
    ), key=lambda r: r["slug"])
    if not candidates:
        return {}
    shift = (ordinal * 2) % len(candidates)
    chosen = [candidates[(shift + i) % len(candidates)]
              for i in range(min(2, len(candidates)))]
    sources = {}
    for row in chosen:
        try:
            kwargs = {"fetch": fetch} if fetch is not None else {}
            approved = independently_verify_venue_reciprocal(
                row, today, **kwargs)
            if approved is None:
                continue
            slug = row["slug"]
            sources["registered-venue-reciprocal:" + slug] = approved
            sources["registered-venue-reciprocal-verified:" + slug] = True
        except (OSError, ValueError, TypeError, UnicodeError, KeyError):
            print("Reciprocal venue/festival proof failed independently.")
    return sources


def collect_noel_independent_sources(patch, fetcher=official_text, sleeper=sleep):
    """Fetch only pinned organizer/municipal URLs; retry transient server errors.

    Retry never changes a proof result. HTTP 403 and non-HTTP failures remain
    unknown. All data stays untrusted until noel_2026_update revalidates it.
    """
    needs_proof = any(
        isinstance(up, dict) and up.get("slug") == NOEL_SLUG
        and up.get("proofMode") == NOEL_PROOF_MODE
        for up in patch.get("updates", [])
    )
    if not needs_proof:
        return {}
    result = {}
    for key, url in NOEL_PROOF_SOURCES.items():
        body = ""
        for attempt in range(2):
            try:
                body = fetcher(url)
                break
            except HTTPError as exc:
                if exc.code in {429, 500, 502, 503, 504} and attempt == 0:
                    sleeper(1)
                    continue
                print(key + ": source inaccessible, code HTTP " +
                      str(exc.code) + " ; preuve différée.")
            except Exception as exc:
                print(key + ": preuve inaccessible (" +
                      type(exc).__name__ + "), modification différée.")
            break
        result[key] = body
    return result


def load_isolated_browser_evidence(path, published, archive, today):
    """Read only same-run public-job DOM, validated against signed origin URLs.

    The browser job has no private secrets or write permissions. Artifact
    transport NEVER makes HTML a trusted claim: the existing independent
    publisher parsers still check identity, year, conflicting ranges and fields.
    """
    p = Path(path)
    if not p.is_file() or p.stat().st_size > 36_000_000:
        return {}
    data = json.loads(p.read_text(encoding="utf-8"))
    if (not isinstance(data, dict)
            or data.get("schema") != "grossesondes.browser-official-evidence.v1"
            or data.get("date") != today
            or not isinstance(data.get("entries"), list)
            or len(data["entries"]) > 24):
        raise ValueError("Invalid isolated browser report")
    allowed = {
        row["officialSite"] for batch in
        (published.get("festivals", []), archive.get("knownFestivals", []))
        for row in batch
        if isinstance(row, dict) and isinstance(row.get("officialSite"), str)
    }
    from grossesondes_archived_html_intake import organizer_homepage
    from grossesondes_existing_official_updates import (
        linked_pages, page, signed_historical_programme_audit, historical_programme_links,
    )
    from dns_pinned_https import safe_public_url
    result = {}
    for item in data["entries"]:
        if not isinstance(item, dict) or set(item) != {"officialSite", "sha256", "html"}:
            raise ValueError("Invalid browser entry")
        url, html = item["officialSite"], item["html"]
        if (not isinstance(url, str) or safe_public_url(url) is None
                or not organizer_homepage(url) or url in result
                or not isinstance(html, str)
                or not 0 < len(html.encode("utf-8")) <= 1_400_000
                or sha256(html.encode("utf-8")).hexdigest() != item["sha256"]):
            raise ValueError("Unverified browser entry")
        result[url] = html
    # Sources that are not themselves signed roots must be directly linked
    # in the SAME artifact's signed home DOM and pass the signed code's
    # strict same-host link filter. No private patch may supply a URL.
    admissible_links = set()
    historical_navigation = set()
    historical_links = set()
    # Only the eligible evening half-day of this signed date can have
    # produced a historical navigation pair. The actual Publisher still
    # re-fetches the audit page and verifies the programme link in real time.
    audit_tick = date.fromisoformat(today).toordinal() * 2 + 1
    for home in allowed.intersection(result):
        try:
            parsed = page(result[home], rendered=True)
            admissible_links.update(linked_pages(home, parsed, prefer_programme=True)[:2])
            if parsed.links:
                continue
            audit = signed_historical_programme_audit(
                home, published.get("festivals", []), today, audit_tick)
            if audit and audit in result:
                links = historical_programme_links(audit, result[audit])[:1]
                if links:
                    # The programme render may have failed; retain ordinary
                    # root proofs while excluding this navigation-only entry.
                    historical_navigation.add(audit)
                    historical_links.update(links)
        except (ValueError, TypeError, UnicodeError):
            continue
    if len(historical_navigation) > 1:
        raise ValueError("Historical browser navigation budget exceeded")
    if any(url not in allowed and url not in admissible_links
           and url not in historical_navigation and url not in historical_links
           for url in result):
        raise ValueError("Unsigned browser link not anchored to official DOM")
    # The extra audit page is navigation-only, not independently admissible
    # field evidence or a new browser root.
    return {url: html for url, html in result.items()
            if url not in historical_navigation or url in allowed or url in admissible_links}


def browser_needed_for_pending_patch(patch, published_slugs):
    """Match the publisher's ten-item queue, excluding already released rows.

    A cumulative private patch may retain last week's browser proposals.
    Once they are published, do not install Chromium again on every cron.
    """
    if not isinstance(published_slugs, (set, frozenset)):
        raise ValueError("Untrusted published identities")
    eligible = []
    for row in patch.get("additions", []):
        if (isinstance(row, dict) and row.get("slug") not in published_slugs
                and row.get("proofMode") in (
                    EDITION_PROOF_MODE, ARCHIVED_PROOF_MODE, HTML_PROOF_MODE,
                    ARCHIVED_HTML_PROOF_MODE, ARCHIVED_BROWSER_PROOF_MODE,
                     ARCHIVED_UNDATED_PROOF_MODE)):
            eligible.append(row)
        if len(eligible) >= 10:
            break
    return any(row["proofMode"] == ARCHIVED_BROWSER_PROOF_MODE
               for row in eligible)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--mode",choices=("preview","publish"))
    parser.add_argument("--browser-needed-only", action="store_true")
    args=parser.parse_args()
    token=os.environ.get("GROSSES_ONDES_INTAKE_READ_TOKEN","")
    require(bool(token),"jeton privé absent")
    if args.browser_needed_only:
        # Output only a boolean; never expose private dossier fields, dates,
        # organizer URLs, or authentication details to GitHub Action logs.
        patch, _ = load_patch(
            token, datetime.now(ZoneInfo("Europe/Paris")).date(),
            allow_stale_for_reproof=True)
        published = json.loads((ROOT / "festivals.json").read_text(encoding="utf-8"))
        verify_published_head(published)
        published_slugs = {row["slug"] for row in published["festivals"]
                           if isinstance(row, dict) and isinstance(row.get("slug"), str)}
        required = browser_needed_for_pending_patch(patch, published_slugs)
        print("browser_required=" + ("true" if required else "false"))
        return
    require(args.mode is not None, "mode de synchronisation absent")
    manifest=json.loads(MANIFEST.read_text(encoding="utf-8"))
    today=datetime.now(ZoneInfo("Europe/Paris")).date()
    snapshot=load_production(manifest)
    published={
      key:json.loads((ROOT/key).read_text(encoding="utf-8"))
      for key in ("festivals.json","festival-history.json")
    }
    head=verify_published_head(published["festivals.json"])
    # Un patch ancien reste une proposition : chaque champ est reverifie
    # dans stage() avec des sources officielles telechargees aujourd'hui.
    patch,path=load_patch(token,today,allow_stale_for_reproof=True)
    sources={}
    for key,url in [
       ("muscadeath","https://muscadeath.fr/"),
       ("autfest","https://www.billetweb.fr/autfest-anniversaire"),
       ("vouziers","https://www.sudardennes.fr/fete-manifestation/festival-metal-vouziers/"),
       ("cernunnos_home",CERNUNNOS_HOME_URL),
       ("cernunnos_groups",CERNUNNOS_GROUPS_URL),
       ("cernunnos_running_order",RUNNING_ORDER_URL),
       ("cernunnos_info",CERNUNNOS_INFO_URL),
       ("fantasmagorik_ticket",FANTASMAGORIK_TICKET_URL),
       ("fantasmagorik_date",FANTASMAGORIK_DATE_URL),
       ("in_your_face_ticket",IN_YOUR_FACE_TICKET_URL)
    ]:
        try:sources[key]=official_text(
            url, raw=(key=="cernunnos_running_order"))
        except Exception as exc:
            if key=="in_your_face_ticket":
                # This is a PINNED observation dated 2026-11-01 only;
                # it cannot prove any later availability.
                sources[key]=verified_2026_11_01_ticket_snapshot()
                print("in_your_face_ticket: page inaccessible; preuve officielle historique du 01/11 utilisée")
            else:
                sources[key]=""
                print(key+": source inaccessible : changement exclu ("+type(exc).__name__+")")
    # Fixed proofs never use any URL supplied by the private patch.
    sources.update(collect_noel_independent_sources(patch))
    # Only re-fetch registered officialSite URLs from the immutable production.
    original={e["slug"]:e for e in snapshot["festivals.json"]["festivals"]}
    sources.update(collect_registered_update_sources(patch,original))
    registered_archives={
        e["slug"]:e for e in snapshot["festival-history.json"]["knownFestivals"]
    }
    signed_published_slugs = {
        row["slug"] for row in published["festivals.json"]["festivals"]
        if isinstance(row, dict) and isinstance(row.get("slug"), str)
    }
    # The isolated job supplies no private inputs, and has no write tokens.
    # GitHub Actions downloads this run's artifact to this fixed path only.
    try:
        isolated_pages = load_isolated_browser_evidence(
            "/tmp/grossesondes_browser/evidence.json",
            published["festivals.json"], published["festival-history.json"],
            today.isoformat())
    except (OSError, ValueError, TypeError, KeyError, UnicodeError):
        isolated_pages = {}
        print("Isolated browser evidence rejected; raw HTTPS only")
    def isolated_browser_fetch(url):
        if url not in isolated_pages:
            raise OSError("No signed same-run browser proof")
        return isolated_pages[url]

    sources.update(collect_registered_edition_sources(
        patch, original, archived=registered_archives,
        published_slugs=signed_published_slugs,
        browser_fetcher=isolated_browser_fetch))
    # Current editions on previously signed tourism pages are independently
    # rechecked by this publisher, even if the organizer still shows last
    # year's edition. These are not private discoveries or arbitrary URLs.
    tourism_tick = (today.toordinal() * 2 +
                    (1 if datetime.now(ZoneInfo("Europe/Paris")).hour >= 15 else 0))
    tourism_additions, tourism_sources, tourism_probes = (
        collect_signed_tourism_renewals(
            published["festival-history.json"],
            published["festivals.json"], today.isoformat(),
            tick=tourism_tick,
            limit=signed_tourism_scan_limit(
                os.environ.get("GITHUB_EVENT_NAME", ""))))
    existing_additions = {
        r.get("slug") for r in patch["additions"] if isinstance(r, dict)}
    if len(patch["additions"]) < 100:
        for addition in tourism_additions:
            if addition["slug"] not in existing_additions:
                patch["additions"].append(addition)
                existing_additions.add(addition["slug"])
                sources["registered-tourism:" + addition["slug"]] = (
                    tourism_sources["registered-tourism:" + addition["slug"]])
                sources["registered-tourism-verified:" + addition["slug"]] = True
    print("signed_tourism_checked=" + str(tourism_probes))
    print("signed_tourism_candidates=" + str(len(tourism_additions)))
    sources.update(collect_registered_institutional_sources(
        patch, signed_published_slugs, today.isoformat()))
    sources.update(collect_registered_linked_sources(
        patch, signed_published_slugs, today.isoformat()))
    sources.update(collect_registered_directory_sources(
        patch, signed_published_slugs, today.isoformat()))
    sources.update(collect_registered_openagenda_sources(
        patch, signed_published_slugs, today.isoformat()))
    sources.update(collect_registered_direct_first_party_sources(
        patch, signed_published_slugs, today.isoformat()))
    sources.update(collect_registered_direct_undated_sources(
        patch, signed_published_slugs, today.isoformat()))
    sources.update(collect_registered_venue_reciprocal_sources(
        patch, signed_published_slugs, today.isoformat()))
    geo_review = private_geo_report(token)
    city_review = private_city_report(token)
    raw_rotation = os.environ.get("GROSSES_ONDES_OFFICIAL_UPDATE_RUN", "")
    require(not raw_rotation or bool(re.fullmatch(r"[1-9][0-9]{0,11}", raw_rotation)),
            "numéro de rotation GitHub invalide")
    rotation_tick = (int(raw_rotation) if raw_rotation else
                     today.toordinal() * 2 +
                     (1 if datetime.now(ZoneInfo("Europe/Paris")).hour >= 15 else 0))
    event_name = os.environ.get("GITHUB_EVENT_NAME", "")
    rotation_tick, retry_limit = resolve_retry_scan(
        event_name, rotation_tick,
        os.environ.get("GROSSES_ONDES_RETRY_ONCE", "false"),
        os.environ.get("GROSSES_ONDES_RETRY_SCAN_TICK", ""),
        os.environ.get("GROSSES_ONDES_RETRY_SCAN_LIMIT", ""))
    poster_reader = None
    external_poster_reader = None
    if os.environ.get('GROSSES_ONDES_FRESH_POSTER_OCR') == 'enabled':
        from grossesondes_official_poster_ocr import read_official_poster
        poster_reader = read_official_poster
        from grossesondes_external_poster_review import read_external_poster
        external_poster_reader = read_external_poster
    from official_programme_sitemap import read_sitemap
    out,report=build_candidate(
        snapshot,published,patch,sources,today.isoformat(),
        trusted_published=True, geo_review=geo_review,
        admin_metadata_reader=fetch_metadata,
        city_review=city_review,
        official_update_fetcher=fetch_public_html,
        linked_edition_fetcher=fetch_public_html,
        official_update_browser_fetcher=isolated_browser_fetch,
        official_update_browser_sites=tuple(isolated_pages),
        official_update_poster_reader=poster_reader,
        official_update_external_poster_reader=external_poster_reader,
        official_update_sitemap_reader=read_sitemap,
        official_update_tick=rotation_tick,
        official_update_limit=official_update_scan_limit(event_name, retry_limit))
    # Keep observational proof digests out of the preview/report artifact.
    institutional_proofs = report.pop("institutional_accepted_proofs", [])
    report["official_update_scan_tick"] = rotation_tick
    report["official_update_scan_limit"] = official_update_scan_limit(event_name, retry_limit)
    report["patch"]=path
    report["patch_age_days"]=(today-datetime.strptime(patch["generated_at"],"%Y-%m-%d").date()).days
    report["stale_patch_reproved_live"]=report["patch_age_days"]>7
    report["mode"]=args.mode
    report["non_deployed_updates"]=len(report["held"])
    Path("/tmp/grossesondes_cloud").mkdir(exist_ok=True)
    Path("/tmp/grossesondes_cloud/candidate.json").write_text(
        json.dumps(out,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    Path("/tmp/grossesondes_cloud/report.json").write_text(
        json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(report,ensure_ascii=False,indent=2))
    if args.mode=="publish" and report["changed"]:
        require(os.environ.get("GROSSES_ONDES_CLOUD_SYNC")=="enabled",
                "variable GROSSES_ONDES_CLOUD_SYNC différente de enabled")
        ROOT.joinpath("festivals.json").write_text(
            json.dumps(out,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        record_published_head(out,head,previous_calendar=published["festivals.json"],
                              institutional_proofs=institutional_proofs)
        print("Calendrier et registre de publication préparés pour commit atomique.")
    elif args.mode=="preview":
        print("PREVIEW : aucune donnée publique modifiée.")
    else:
        print("Aucune différence de contenu à publier.")

if __name__=="__main__":
    main()


