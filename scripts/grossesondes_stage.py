"""Grosses Ondes : premier lot candidat strictement vérifié, jamais publié.

Constitue un JSON de prévisualisation à partir du miroir et du patch privé.
Le certificat par source externe est requis pour les changements acceptés.
Les autres modifications sont exclues du lot, pas oubliées de la collecte.
"""
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo
import json
import re
import unicodedata

from grossesondes_preview import (
    ROOT,CAL_URL,HIS_URL,fetch_json,load_patch,audit,require
)
from grossesondes_generic_roster import validate_roster
from grossesondes_admin_marker import valid_commune_marker_identity
from grossesondes_structured_roster import PROOF_MODE, validate_structured_roster
from grossesondes_structured_tickets import (
    PROOF_MODE as TICKET_PROOF_MODE, validate_structured_tickets,
)
from grossesondes_structured_edition import (
    PROOF_MODE as EDITION_PROOF_MODE,
    ARCHIVED_PROOF_MODE, HTML_PROOF_MODE, ARCHIVED_HTML_PROOF_MODE,
    ARCHIVED_BROWSER_PROOF_MODE,
    validate_structured_edition,
    validate_archived_structured_edition, conflicts_with_existing,
)
from grossesondes_institutional_edition import (
    PROOF_MODE as INSTITUTIONAL_PROOF_MODE,
    validate_independent as validate_institutional_independent,
    conflicts_with_signed_catalogue as institutional_conflicts,
)
from grossesondes_signed_institutional_renewal import (
    PROOF_MODE as SIGNED_TOURISM_PROOF_MODE,
    validate_verified_row as validate_signed_tourism_row,
)
from grossesondes_institutional_linked_edition import (
    PROOF_MODE as INSTITUTIONAL_LINKED_PROOF_MODE,
    validate_verified_row as validate_institutional_linked_row,
)
from grossesondes_reviewed_ticket_edition import (
    PROOF_MODE as REVIEWED_TICKET_MODE,
    validate_verified_row as validate_reviewed_ticket_row,
    conflicts_with_catalogue as reviewed_ticket_conflicts,
)
from grossesondes_undated_edition import (
    PROOF_MODE as ARCHIVED_UNDATED_PROOF_MODE,
    validate_verified_row as validate_archived_undated_row,
    conflicting_undated_edition,
)
from grossesondes_generic_directory_edition import (
    PROOF_MODE as DIRECTORY_PROOF_MODE,
    validate_verified_row as validate_directory_verified_row,
)
from grossesondes_openagenda_linked_edition import (
    PROOF_MODE as OPENAGENDA_LINKED_PROOF_MODE,
    validate_verified_row as validate_openagenda_linked_row,
)
from grossesondes_venue_reciprocal_edition import (
    PROOF_MODE as VENUE_RECIPROCAL_PROOF_MODE,
    validate_verified_row as validate_venue_reciprocal_row,
)
from grossesondes_first_party_direct_edition import (
    PROOF_MODE as DIRECT_FIRST_PARTY_PROOF_MODE,
    validate_verified_row as validate_direct_first_party_row,
)
from grossesondes_first_party_undated_edition import (
    PROOF_MODE as DIRECT_UNDATED_PROOF_MODE,
    validate_verified_row as validate_direct_undated_row,
)
from grossesondes_history_guard import validate_history_extension
from grossesondes_noel_2026 import (
    PROOF_MODE as NOEL_PROOF_MODE, PROOF_SOURCES as NOEL_PROOF_SOURCES,
    noel_2026_update,
)
from grossesondes_cernunnos_running_order import RUNNING_ORDER_URL
# The frozen 2026-10-30 certificate remains tested separately; the live
# preview is reconciled against the integrity-pinned published head.
from grossesondes_field_proof import (
    cernunnos_update, fantasmagorik_update, in_your_face_sold_out,
    IN_YOUR_FACE_TICKET_URL,
    CERNUNNOS_HOME_URL, CERNUNNOS_GROUPS_URL, CERNUNNOS_INFO_URL,
    FANTASMAGORIK_TICKET_URL, FANTASMAGORIK_DATE_URL
)

OUT=Path("/tmp/grossesondes_stage")
ALLOWED={
    "https://muscadeath.fr/",
    "https://www.billetweb.fr/autfest-anniversaire",
    "https://www.sudardennes.fr/fete-manifestation/festival-metal-vouziers/",
    CERNUNNOS_HOME_URL, CERNUNNOS_GROUPS_URL, CERNUNNOS_INFO_URL,
    RUNNING_ORDER_URL,
    FANTASMAGORIK_TICKET_URL, FANTASMAGORIK_DATE_URL,
    IN_YOUR_FACE_TICKET_URL,
    *NOEL_PROOF_SOURCES.values(),
}

class TextOnly(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts=[]
        self.hidden=0
    def handle_starttag(self,tag,attrs):
        if tag in ("script","style","noscript","svg"):self.hidden+=1
    def handle_endtag(self,tag):
        if tag in ("script","style","noscript","svg"):self.hidden=max(0,self.hidden-1)
    def handle_data(self,text):
        if not self.hidden:self.parts.append(text)

def norm(t):
    s=unicodedata.normalize("NFKD",str(t).casefold())
    s="".join(c for c in s if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z0-9]+"," ",s).split())

def official_text(url, registered=False, raw=False):
    p=urlparse(url)
    host=(p.hostname or "").lower()
    safe_registered=(registered and p.scheme=="https" and p.port is None and
        p.username is None and p.password is None and p.query=="" and p.fragment=="" and
        "." in host and not host.endswith((".local",".internal",".localhost")) and
        all(part.isascii() and part.replace("-","").isalnum() for part in host.split(".")) and
        not any(part.isdigit() for part in host.split(".")))
    require(url in ALLOWED or safe_registered,"URL non approuvée")
    p=urlparse(url)
    require(p.scheme=="https" and p.hostname and not p.username and not p.password,
            "URL non sûre")
    req=Request(url,headers={"User-Agent":"GrossesOndesAudit/1.0",
                            "Accept":"text/html"})
    with urlopen(req,timeout=25) as r:
        require(r.status==200,"source officielle inaccessible")
        require(urlparse(r.geturl()).hostname==p.hostname,"redirection vers un autre domaine")
        body=r.read(1_400_001)
    require(len(body)<=1_400_000,"source trop volumineuse")
    html=body.decode("utf-8",errors="replace")
    # The parameter controls the representation; do not shadow it with
    # response bytes. Structured edition/roster proofs need raw JSON-LD,
    # while text-only checks must ignore scripts, styles and markup.
    if raw:
        return html
    parser=TextOnly()
    parser.feed(html)
    return norm(" ".join(parser.parts))

def can_add_muscadeath(entry,source):
    if entry.get("slug")!="muscadeath-2027":return False
    absent=("startDate","endDate","city","department","region","venue","lat","lon","price")
    if any(entry.get(k) is not None for k in absent):return False
    if (entry.get("status"),entry.get("showOnMap"),entry.get("source"))!=(
        "Dates à venir",False,"https://muscadeath.fr/"):return False
    return "muscadeath" in source and "rendez vous en 2027" in source

def eligible_autfest(changes,body):
    needed=["ultra vomit","septicflesh","tagada jones","vanaheim",
            "hope as a weapon","2027","lievin"]
    if not all(s in body for s in needed):return False
    fields={c.get("field"):c for c in changes}
    if not all(k in fields for k in ("lineup","notes","verificationStatus","lastVerified")):
        return False
    # Refuse une modification d'autres champs pendant ce lot.
    if set(fields)-{"lineup","notes","verificationStatus","lastVerified"}:return False
    return fields["lineup"]["after"]==[
        "Ultra Vomit","Septicflesh","Tagada Jones","Vanaheim","Hope as a weapon"
    ]

def eligible_vouziers(changes,body):
    fields={c.get("field"):c for c in changes}
    required={"notes","sourceConfidence","verificationStatus","auditSources","lastVerified"}
    if set(fields)!=required:return False
    return all(t in body for t in ("festival metal vouziers","31 octobre 2026",
                  "prevente","50","sur place","55"))

def apply_changes(entry,changes,slug,today):
    updated=dict(entry)
    for ch in changes:
        name=ch["field"]
        require(name not in ("slug","name") and name in entry,
                "champ interdit à modifier : "+slug+"."+name)
        require(entry[name]==ch["before"],
                "ancienne valeur discordante : "+slug+"."+name)
    for ch in changes:
        updated[ch["field"]]=ch["after"]
    if slug=="autfest-2027":
        # Le patch contient un vieux paragraphe contradictoire « trois à annoncer » :
        # ne pas publier ce texte libre sans neutralisation.
        updated["notes"]=(
            "Édition anniversaire caritative le 2 octobre 2027 à l'Arena Stade "
            "Couvert de Liévin. Cinq groupes nommés sur la billetterie officielle "
            "(Ultra Vomit, Septicflesh, Tagada Jones, Vanaheim, Hope as a weapon) ; "
            "sixième groupe encore à annoncer. Aucun tarif chiffré vérifié."
        )
    # Conserver la date de vérification de la source dans le patch ;
    # ne pas la renouveler artificiellement à chaque exécution quotidienne.
    updated["lastVerified"]=next((c["after"] for c in changes if c["field"]=="lastVerified"),entry.get("lastVerified",today))
    return updated

# Reporting only. A cumulative private patch may contain editions already in
# the independently signed public calendar. Do not spend source-validation
# budget on an exact published identity; nevertheless reject mismatched fields
# rather than letting a forged same-slug row disguise a conflicting proposal.
_PUBLISHED_IDENTITY_FIELDS = (
    "slug", "name", "startDate", "endDate", "officialSite", "source",
    "city", "department", "region", "venue", "lat", "lon",
    "showOnMap", "status",
)


def published_patch_duplicate(proposal, published_calendar):
    if (not isinstance(proposal, dict) or not isinstance(published_calendar, dict)
            or not isinstance(published_calendar.get("festivals"), list)):
        return "NOT_PUBLISHED"
    slug = proposal.get("slug")
    rows = [item for item in published_calendar["festivals"]
            if isinstance(item, dict) and item.get("slug") == slug]
    if not rows:
        return "NOT_PUBLISHED"
    if len(rows) != 1:
        return "PUBLISHED_COLLISION"
    signed = rows[0]
    if all(proposal.get(key, None) == signed.get(key, None)
           for key in _PUBLISHED_IDENTITY_FIELDS):
        return "ALREADY_PUBLISHED"
    # A later, separately verified CURRENT-EDITION venue correction must not
    # look like a forged re-insertion of the older cumulative private addition.
    # This exception is limited to an explicitly certified signed geo delta.
    geo_keys = {"city", "venue", "lat", "lon", "showOnMap"}
    record = signed.get("geoVerification")
    if (
        isinstance(record, dict)
        and set(record) == {
            "proofMode", "firstObserved", "verifiedAt", "officialSite"}
        and record.get("proofMode") == "current-edition-geo-two-day.v1"
        and record.get("officialSite") == signed.get("officialSite")
        and isinstance(record.get("firstObserved"), str)
        and isinstance(record.get("verifiedAt"), str)
        and record["firstObserved"] < record["verifiedAt"]
        and proposal.get("showOnMap") is False
        and all(proposal.get(k) is None for k in
                ("city", "venue", "lat", "lon"))
        and signed.get("showOnMap") is True
        and signed.get("futureVenueConfirmed") is True
        and signed.get("geoPrecision") == "lieu"
        and signed.get("geoCity") == signed.get("city")
        and signed.get("geoSource") == signed.get("officialSite")
        and all(proposal.get(key, None) == signed.get(key, None)
                for key in _PUBLISHED_IDENTITY_FIELDS if key not in geo_keys)
    ):
        return "ALREADY_PUBLISHED"
    # The signed publisher may also add a verified MUNICIPALITY CENTRE.
    # Never confuse that coarse marker with this edition's precise venue.
    if (
        isinstance(record, dict)
        and valid_commune_marker_identity(signed)
        and record.get("proofMode") == "current-edition-commune-two-day.v1"
        and record.get("markerMeaning") == "centre_indicatif_de_commune"
        and record.get("officialSite") == signed.get("officialSite")
        and isinstance(record.get("firstObserved"), str)
        and isinstance(record.get("verifiedAt"), str)
        and record["firstObserved"] < record["verifiedAt"]
        and proposal.get("showOnMap") is not True
        and proposal.get("lat") is None and proposal.get("lon") is None
        and proposal.get("venue") == signed.get("venue")
        and signed.get("showOnMap") is True
        and signed.get("futureVenueConfirmed") is not True
        and signed.get("geoPrecision") == "commune"
        and isinstance(signed.get("geoInsee"), str)
        and re.fullmatch(r"[0-9AB]{5}", signed["geoInsee"])
        and (proposal.get("city") is None
             or norm(proposal["city"]) == norm(signed["city"]))
        and all(proposal.get(key) == signed.get(key)
                for key in _PUBLISHED_IDENTITY_FIELDS
                if key not in {"city", "lat", "lon", "showOnMap"})
    ):
        return "ALREADY_PUBLISHED"
    return "PUBLISHED_COLLISION"


def stage(calendar,history,patch,sources,today,production_calendar=None,production_history=None,
          published_calendar=None,published_history=None):
    # Lors d'une prévisualisation autonome, les JSON publics historiques
    # restent la référence du patch même après extension du miroir Pages.
    audit(calendar,history,patch,
          production_calendar if production_calendar is not None else calendar,
          production_history if production_history is not None else history)
    existing={e["slug"]:e for e in calendar["festivals"]}
    produced=dict(calendar)
    rows=list(calendar["festivals"])
    report={"original":len(rows),"history":len(history["knownFestivals"]),
            "accepted_additions":[],"accepted_updates":[],
            "already_published":[],
            "held":[],"source_proofs":[],"automatic_publication":False}
    for e in patch["additions"]:
        slug=e["slug"]
        duplicate = published_patch_duplicate(e, published_calendar)
        if duplicate == "ALREADY_PUBLISHED":
            report["already_published"].append(slug)
            continue
        if duplicate == "PUBLISHED_COLLISION":
            report["held"].append({
                "slug": slug, "reason": "conflit avec l'édition déjà publiée"})
            continue
        if e.get("proofMode") == DIRECTORY_PROOF_MODE:
            known_rows = rows + (
                published_calendar.get("festivals", []) if published_calendar else [])
            known_history = history["knownFestivals"] + (
                published_history.get("knownFestivals", []) if published_history else [])
            independently_checked = sources.get("registered-directory:" + slug)
            accepted = validate_directory_verified_row(
                e, independently_checked, today)
            if (sources.get("registered-directory-verified:" + slug) is not True
                    or accepted is None
                    or institutional_conflicts(e, known_rows, known_history)):
                report["held"].append({
                    "slug": slug,
                    "reason": "nouveau festival sans annuaire et dates primaires independants"})
                continue
            rows.append(accepted)
            report["accepted_additions"].append(slug)
            report["source_proofs"].extend(
                [e["originSlug"], accepted["officialSite"]])
        elif e.get("proofMode") == OPENAGENDA_LINKED_PROOF_MODE:
            known_rows = rows + (
                published_calendar.get("festivals", [])
                if published_calendar else [])
            known_history = history["knownFestivals"] + (
                published_history.get("knownFestivals", [])
                if published_history else [])
            proven = validate_openagenda_linked_row(
                e, sources.get("registered-openagenda:" + slug), today)
            if (sources.get("registered-openagenda-verified:" + slug) is not True
                    or proven is None
                    or institutional_conflicts(e, known_rows, known_history)):
                report["held"].append({
                    "slug": slug,
                    "reason": "site OpenAgenda ou dates officielles non revérifiés"})
                continue
            rows.append(proven)
            report["accepted_additions"].append(slug)
            report["source_proofs"].extend(
                [e["originSlug"], proven["officialSite"]])
        elif e.get("proofMode") == DIRECT_UNDATED_PROOF_MODE:
            known_rows = rows + (
                published_calendar.get("festivals", [])
                if published_calendar else [])
            known_history = history["knownFestivals"] + (
                published_history.get("knownFestivals", [])
                if published_history else [])
            validated = validate_direct_undated_row(
                e, sources.get("registered-direct-undated:" + slug), today)
            if (sources.get("registered-direct-undated-verified:" + slug)
                    is not True or validated is None
                    or conflicting_undated_edition(
                        e, known_rows, known_history)):
                report["held"].append({
                    "slug": slug,
                    "reason": "édition future sans dates non confirmée "
                              "par le site officiel ou doublon"})
                continue
            rows.append(validated)
            report["accepted_additions"].append(slug)
            report["source_proofs"].append(validated["officialSite"])
        elif e.get("proofMode") == DIRECT_FIRST_PARTY_PROOF_MODE:
            known_rows = rows + (
                published_calendar.get("festivals", [])
                if published_calendar else [])
            known_history = history["knownFestivals"] + (
                published_history.get("knownFestivals", [])
                if published_history else [])
            verified = validate_direct_first_party_row(
                e, sources.get("registered-direct-first-party:" + slug),
                today)
            if (sources.get("registered-direct-first-party-verified:" + slug)
                    is not True or verified is None
                    or institutional_conflicts(e, known_rows, known_history)):
                report["held"].append({
                    "slug": slug,
                    "reason": "annonce du site officiel non revérifiée indépendamment"})
                continue
            rows.append(verified)
            report["accepted_additions"].append(slug)
            report["source_proofs"].append(verified["officialSite"])
        elif e.get("proofMode") == VENUE_RECIPROCAL_PROOF_MODE:
            known_rows = rows + (
                published_calendar.get("festivals", [])
                if published_calendar else [])
            known_history = history["knownFestivals"] + (
                published_history.get("knownFestivals", [])
                if published_history else [])
            proven = validate_venue_reciprocal_row(
                e, sources.get("registered-venue-reciprocal:" + slug),
                today)
            if (sources.get("registered-venue-reciprocal-verified:" + slug)
                    is not True or proven is None
                    or institutional_conflicts(e, known_rows, known_history)):
                report["held"].append({
                    "slug": slug,
                    "reason": "festival ou annonce de salle independante non revérifié"})
                continue
            rows.append(proven)
            report["accepted_additions"].append(slug)
            report["source_proofs"].extend(
                [e["originSlug"], proven["officialSite"]])
        elif e.get("proofMode") == REVIEWED_TICKET_MODE:
            known_rows = rows + (published_calendar.get("festivals", []) if published_calendar else [])
            known_history = history["knownFestivals"] + (published_history.get("knownFestivals", []) if published_history else [])
            verified = validate_reviewed_ticket_row(
                e, sources.get("registered-reviewed-ticket:" + slug), today)
            if (sources.get("registered-reviewed-ticket-verified:" + slug) is not True
                    or verified is None
                    or reviewed_ticket_conflicts(e, known_rows, known_history)):
                report["held"].append({"slug": slug, "reason": "couple institution/billetterie non revérifié ou doublon"})
                continue
            rows.append(verified)
            report["accepted_additions"].append(slug)
            report["source_proofs"].extend(e["evidence"])
        elif e.get("proofMode") == INSTITUTIONAL_LINKED_PROOF_MODE:
            known_rows = rows + (
                published_calendar.get("festivals", []) if published_calendar else [])
            known_history = history["knownFestivals"] + (
                published_history.get("knownFestivals", []) if published_history else [])
            independently_checked = sources.get("registered-linked:"+slug)
            accepted = validate_institutional_linked_row(
                e, independently_checked, today)
            if (sources.get("registered-linked-verified:"+slug) is not True
                    or accepted is None
                    or institutional_conflicts(e, known_rows, known_history)):
                report["held"].append({
                    "slug": slug,
                    "reason": "nouveau festival sans lien institutionnel et dates indépendants"})
                continue
            rows.append(accepted)
            report["accepted_additions"].append(slug)
            report["source_proofs"].extend(e["evidence"][:3] + [accepted["officialSite"]])
        elif e.get("proofMode") == SIGNED_TOURISM_PROOF_MODE:
            # The sole network destination was taken from an already signed
            # historical tourism reference, never from this proposed row.
            signed_history = history["knownFestivals"] + (
                published_history.get("knownFestivals", [])
                if published_history else [])
            parent = next((
                h for h in signed_history
                if h.get("slug") == e.get("originSlug")), None)
            known_rows = rows + (
                published_calendar.get("festivals", [])
                if published_calendar else [])
            verified = (validate_signed_tourism_row(
                e, parent, sources.get("registered-tourism:" + slug), today)
                if parent is not None else None)
            if (sources.get("registered-tourism-verified:" + slug) is not True
                    or verified is None
                    or institutional_conflicts(e, known_rows, signed_history)):
                report["held"].append({
                    "slug": slug,
                    "reason": "édition touristique sans preuve signée revérifiée "
                              "ou collision avec l'édition publiée"})
                continue
            rows.append(verified)
            report["accepted_additions"].append(slug)
            report["source_proofs"].append(verified["source"])
        elif e.get("proofMode") == INSTITUTIONAL_PROOF_MODE:
            known_rows = rows + (
                published_calendar.get("festivals", []) if published_calendar else [])
            known_history = history["knownFestivals"] + (
                published_history.get("knownFestivals", []) if published_history else [])
            if (sources.get("registered-institutional-verified:"+slug) is not True
                    or institutional_conflicts(e, known_rows, known_history)):
                report["held"].append({
                    "slug":slug, "reason":"agenda institutionnel non revérifié ou doublon"})
                continue
            independent_html = sources.get("registered-institutional:"+slug,"")
            proposed = validate_institutional_independent(
                e, independent_html, today)
            if proposed is None:
                report["held"].append({
                    "slug":slug, "reason":"date institutionnelle indépendante insuffisante"})
                continue
            rows.append(proposed)
            report["accepted_additions"].append(slug)
            report["source_proofs"].append(
                sources.get("registered-institutional-proof-url:"+slug,
                            proposed["source"]))
            # This receipt is derived only after independent acceptance.
            # It is observational, and no private URL is included in it.
            try:
                from grossesondes_institutional_receipts import accepted_proof
                proof = accepted_proof(e, proposed)
                report.setdefault("institutional_accepted_proofs", []).append(proof)
            except (ImportError, ValueError, TypeError, KeyError, AttributeError):
                pass
        elif e.get("proofMode") == ARCHIVED_UNDATED_PROOF_MODE:
            origin = e.get("originSlug")
            parent = next(
                (h for h in history["knownFestivals"]
                 if h.get("slug") == origin), None)
            known_rows = rows + (
                published_calendar.get("festivals", [])
                if published_calendar else [])
            known_history = history["knownFestivals"] + (
                published_history.get("knownFestivals", [])
                if published_history else [])
            if (parent is None or conflicting_undated_edition(
                    e, known_rows, known_history)):
                report["held"].append({
                    "slug": slug, "reason": "édition future sans date déjà connue ou parente absente"})
                continue
            proven = validate_archived_undated_row(
                e, parent, sources.get("registered-edition:" + slug, ""),
                today)
            if proven is None:
                report["held"].append({
                    "slug": slug, "reason": "annonce future sans dates non revérifiée par l'organisateur"})
                continue
            rows.append(proven)
            report["accepted_additions"].append(slug)
            report["source_proofs"].append(parent["officialSite"])
        elif e.get("proofMode") in (
                EDITION_PROOF_MODE, ARCHIVED_PROOF_MODE,
                HTML_PROOF_MODE, ARCHIVED_HTML_PROOF_MODE,
                ARCHIVED_BROWSER_PROOF_MODE):
            archived_parent = e["proofMode"] in (
                ARCHIVED_PROOF_MODE, ARCHIVED_HTML_PROOF_MODE,
                ARCHIVED_BROWSER_PROOF_MODE)
            origin = e.get("originSlug")
            parent = (next((h for h in history["knownFestivals"]
                            if h.get("slug") == origin), None)
                      if archived_parent else existing.get(origin))
            known_rows=rows + (
                published_calendar.get("festivals",[]) if published_calendar else [])
            known_history=history["knownFestivals"] + (
                published_history.get("knownFestivals",[]) if published_history else [])
            if parent is None or conflicts_with_existing(
                    e,known_rows,known_history):
                report["held"].append({"slug":slug,"reason":"édition parente absente ou doublon"})
                continue
            # The new browser mode must be independently fetched and verified
            # by the publisher itself. A private patch, a raw HTML fetch, or
            # synthetic caller supplied rendered text cannot set this marker.
            if (e["proofMode"] == ARCHIVED_BROWSER_PROOF_MODE
                    and sources.get("registered-edition-browser-verified:"+slug)
                        is not True):
                report["held"].append({
                    "slug": slug, "reason": "rendu navigateur indépendant manquant"})
                continue
            validator = (validate_archived_structured_edition
                         if archived_parent else validate_structured_edition)
            proposed=validator(
                e,parent,sources.get("registered-edition:"+slug,""),today,
                proof_mode=e["proofMode"])
            if proposed is None:
                report["held"].append({"slug":slug,
                                       "reason":"nouvelle édition sans preuve officielle indépendante"})
                continue
            rows.append(proposed)
            report["accepted_additions"].append(slug)
            report["source_proofs"].append(
                sources.get("registered-edition-proof-url:"+slug,
                            parent["officialSite"]))
        elif e.get("proofMode") is not None:
            report["held"].append({"slug":slug,"reason":"mode d'ajout non pris en charge"})
        elif slug=="muscadeath-2027" and can_add_muscadeath(e,sources.get("muscadeath","")):
            require(slug not in existing and all(x.get("slug")!=slug for x in history["knownFestivals"]),
                    "édition déjà connue")
            rows.append(e)
            report["accepted_additions"].append(slug)
            report["source_proofs"].append("https://muscadeath.fr/")
        else:
            report["held"].append({"slug":slug,"reason":"preuve indépendante insuffisante"})
    for up in patch["updates"]:
        slug=up["slug"]
        current=existing[slug]
        partial=None
        proof_mode=up.get("proofMode")
        if proof_mode == PROOF_MODE:
            partial=validate_structured_roster(
                current,up,sources.get("registered-schema:"+slug,""),today)
        elif proof_mode == TICKET_PROOF_MODE:
            partial=validate_structured_tickets(
                current,up,sources.get("registered-ticket:"+slug,""),today)
        elif proof_mode == NOEL_PROOF_MODE:
            partial=noel_2026_update(current,up,sources,today)
        elif proof_mode is not None:
            report["held"].append({"slug":slug,"reason":"mode de preuve non pris en charge"})
            continue
        else:
            if slug=="cernunnos-pagan-fest":
                partial=cernunnos_update(current,up,sources,today)
            elif slug=="fantasmagorik-fest-2026":
                partial=fantasmagorik_update(current,up,sources,today)
            elif slug=="in-your-face-6-2026":
                partial=in_your_face_sold_out(current,up,sources,today)
            if partial is None and sources.get("registered:"+slug):
                partial=validate_roster(current,up,sources["registered:"+slug])
        if partial is not None:
            revised,fields,uncorroborated=partial
            rows[rows.index(current)]=revised
            report["accepted_updates"].append({"slug":slug,"fields":fields})
            if proof_mode == NOEL_PROOF_MODE:
                report["source_proofs"].extend(NOEL_PROOF_SOURCES.values())
            else:
                report["source_proofs"].extend(
                    [current["officialSite"]] if proof_mode in (PROOF_MODE, TICKET_PROOF_MODE)
                    else ([CERNUNNOS_HOME_URL,CERNUNNOS_GROUPS_URL,CERNUNNOS_INFO_URL]
                          if slug=="cernunnos-pagan-fest"
                          else ([FANTASMAGORIK_TICKET_URL,FANTASMAGORIK_DATE_URL]
                                if slug=="fantasmagorik-fest-2026"
                                else ([IN_YOUR_FACE_TICKET_URL]
                                      if slug=="in-your-face-6-2026"
                                      else [current["officialSite"]])))
                )
            if uncorroborated:
                report["held"].append({
                    "slug":slug,"reason":"Noms non présents sur le site officiel",
                    "pending_names":uncorroborated
                })
            continue
        passed=(
            slug=="autfest-2027" and eligible_autfest(up["changes"],sources.get("autfest",""))
            or slug=="festival-metal-vouziers-2026" and eligible_vouziers(up["changes"],sources.get("vouziers",""))
        )
        if not passed:
            report["held"].append({"slug":slug,"reason":"changement non entièrement prouvé"})
            continue
        revised=apply_changes(current,up["changes"],slug,today)
        rows[rows.index(current)]=revised
        report["accepted_updates"].append({"slug":slug,"fields":[x["field"] for x in up["changes"]]})
        report["source_proofs"].append(
            "https://www.billetweb.fr/autfest-anniversaire" if slug=="autfest-2027"
            else "https://www.sudardennes.fr/fete-manifestation/festival-metal-vouziers/"
        )
    produced["festivals"]=rows
    if report["accepted_additions"] or report["accepted_updates"]:
        produced["generatedAt"]=today
    report["candidate_total"]=len(rows)
    report["unchanged_history"]=True
    report["unmodified_festivals"]=sum(
        1 for e in calendar["festivals"] if next(
            (x for x in rows if x["slug"]==e["slug"]),None
        )==e)
    return produced,report

def main():
    today=datetime.now(ZoneInfo("Europe/Paris")).date().isoformat()
    token=__import__("os").environ.get("GROSSES_ONDES_INTAKE_READ_TOKEN","")
    patch,path=load_patch(token,__import__("datetime").date.fromisoformat(today),
                          allow_stale_for_reproof=True)
    cal=json.loads((ROOT/"festivals.json").read_text(encoding="utf-8"))
    history=json.loads((ROOT/"festival-history.json").read_text(encoding="utf-8"))
    # Reuse the same pinned Infomaniak snapshot and signed published-head
    # validation as the production cloud synchronizer. The frozen 30/10
    # certificate alone cannot describe later independently verified releases.
    # Import within main because cloud_sync imports stage() from this module.
    from grossesondes_cloud_sync import (
        MANIFEST, load_production, verify_published_head, build_candidate,
        collect_registered_edition_sources,
        collect_registered_institutional_sources,
    )
    snapshot=load_production(json.loads(MANIFEST.read_text(encoding="utf-8")))
    production_calendar=snapshot["festivals.json"]
    production_history=snapshot["festival-history.json"]
    verify_published_head(cal)
    validate_history_extension(production_history,history)
    audit(production_calendar,production_history,patch,
          production_calendar,production_history)
    evidence={}
    for key,url in (
        ("muscadeath","https://muscadeath.fr/"),
        ("autfest","https://www.billetweb.fr/autfest-anniversaire"),
        ("vouziers","https://www.sudardennes.fr/fete-manifestation/festival-metal-vouziers/"),
        ("cernunnos_home",CERNUNNOS_HOME_URL),
        ("cernunnos_groups",CERNUNNOS_GROUPS_URL),
        ("cernunnos_info",CERNUNNOS_INFO_URL),
        ("fantasmagorik_ticket",FANTASMAGORIK_TICKET_URL),
        ("fantasmagorik_date",FANTASMAGORIK_DATE_URL),
        ("in_your_face_ticket",IN_YOUR_FACE_TICKET_URL),
    ):
        try:evidence[key]=official_text(url)
        except Exception as error:
            evidence[key]=""
            print(key+": preuve non disponible ; changement maintenu en attente")
    # Also re-fetch registered official HTML for explicitly typed roster
    # candidates. Their private source text is never accepted as proof.
    registered={row["slug"]:row for row in production_calendar["festivals"]}
    for proposed in patch.get("updates",[])[:15]:
        if proposed.get("proofMode") != PROOF_MODE:
            continue
        slug=proposed.get("slug")
        url=registered.get(slug,{}).get("officialSite")
        if not isinstance(url,str):
            continue
        try:
            evidence["registered-schema:"+slug]=official_text(
                url,registered=True,raw=True)
        except Exception:
            evidence["registered-schema:"+slug]=""
            print("Preuve JSON-LD indisponible pour "+slug+" ; modification différée.")
    # The independently fetched parent URL, never the private candidate's
    # evidence URL, is the only eligible source for a new edition.
    archive_registered={row["slug"]: row for row in production_history["knownFestivals"]}
    evidence.update(collect_registered_edition_sources(
        patch, registered, archived=archive_registered))
    signed_published_slugs = {
        x["slug"] for x in cal["festivals"]
        if isinstance(x, dict) and isinstance(x.get("slug"), str)}
    evidence.update(collect_registered_institutional_sources(
        patch, signed_published_slugs, today))
    # Identical merge, history protection and anti-regression checks to
    # grossesondes_cloud_sync.py. Preview never writes the public JSON.
    out,report=build_candidate(
        snapshot,
        {"festivals.json":cal, "festival-history.json":history},
        patch,evidence,today,trusted_published=True
    )
    report["candidate_total"] = len(out["festivals"])
    report["current_published_count"] = len(cal["festivals"])
    report["patch"]=path
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/"festivals-candidat.json").write_text(
        json.dumps(out,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    (OUT/"rapport.json").write_text(
        json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(report,ensure_ascii=False,indent=2))

if __name__=="__main__":
    main()

