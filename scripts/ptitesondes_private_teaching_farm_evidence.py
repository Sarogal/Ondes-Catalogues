"""Private, network-free farm qualification from independently fetched inputs.

Reuse the Lieux exact-node, website-host, administrative and visible main
content primitives. No publication category change, schedule or catalogue
write. DATAtourisme's TeachingFarm type is a lead, not proof of access.
"""
from datetime import date
import re

from ptitesondes_open_world_permanent_place_draft import (
    MainBlocks, RESTRICTED, administrative_identity,
)
from ptitesondes_open_world_permanent_place_evidence import (
    CLOSED, private_teaching_farm_location,
)
from ptitesondes_family_national_source_preflight import norm_text
from ptitesondes_datatourisme_family_place_discovery import FLAGS

VOCATION = re.compile(
    r"\b(?:notre ferme pedagogique|est une ferme pedagogique|"
    r"la ferme pedagogique accueille|ferme pedagogique ouverte)\b"
)
FARM_NAME = re.compile(r"\bferme pedagogique\b")
FAMILY_VISIT = re.compile(
    r"\b(?:ouvert(?:e)? aux (?:familles|particuliers)|"
    r"accueill(?:e|ent|ons) (?:les|des) familles|"
    r"visites? (?:(?:libres?|guidees?) )?(?:en famille|pour (?:les )?familles|"
    r"pour (?:les )?particuliers)|"
    r"accueil (?:des|de) familles)\b"
)
REGULAR_VISIT = re.compile(
    r"\b(?:toute l annee|tout au long de l annee|horaires? d ouverture|"
    r"chaque (?:jour|semaine|mercredi|samedi|dimanche|week end)|"
    r"tous les (?:jours|mercredis|samedis|dimanches|week ends)|"
    r"du (?:lundi|mardi|mercredi|jeudi|vendredi|samedi) au "
    r"(?:mardi|mercredi|jeudi|vendredi|samedi|dimanche))\b"
)
FARM_ACTIVITIES = (
    (re.compile(r"\b(?:decouverte|rencontre|observation) (?:des|avec les) animaux\b"),
     "découverte des animaux"),
    (re.compile(r"\b(?:visites? (?:guidees? |libres? )?(?:de la ferme|de notre ferme)|"
                r"decouverte de la vie a la ferme)\b"), "visite de la ferme"),
    (re.compile(r"\b(?:nourrissage des animaux|nourrir les animaux)\b"), "nourrissage des animaux"),
    (re.compile(r"\b(?:ateliers? pedagogiques? (?:pour (?:les )?enfants|"
                r"en famille|sur les animaux)|soins aux animaux pour les enfants)\b"),
     "ateliers pédagogiques"),
)
FARM_RESTRICTED = re.compile(
    r"\b(?:ancienne ferme pedagogique|ferme pedagogique itinerante|"
    r"ferme pedagogique temporaire|ferme non ouverte au public|"
    r"reserve(?:e|s|es)? (?:aux|a des) (?:groupes scolaires|ecoles|scolaires)|"
    r"uniquement (?:pour |aux |des |les )?(?:groupes scolaires|ecoles|scolaires)|"
    r"accueil uniquement (?:de |des )?(?:groupes|scolaires)|"
    r"visites? (?:de |en )?groupes? uniquement|"
    r"pas (?:de ferme pedagogique|de visites? individuelles?|d accueil (?:des|de) familles|"
    r"d accueil (?:des|de) particuliers|de visite en famille)|"
    r"ferme(?:e)? aux (?:familles|particuliers)|non ouverte aux (?:familles|particuliers)|"
    r"uniquement (?:lors|a l occasion|aux groupes)|"
    r"reserve(?:e|s|es)? uniquement aux (?:groupes|scolaires)|"
    r"ni familles ni particuliers|"
    r"n accueille pas (?:les|de) (?:familles|particuliers)|"
    r"ne (?:recoit|propose|accueille) que (?:des|les) (?:groupes|scolaires|ecoles)|"
    r"ne propose pas de visites?|"
    r"ne sommes pas une ferme pedagogique|n est pas une ferme pedagogique)\b"
)
ONE_OFF = re.compile(
    r"^(?:journee portes ouvertes|animation ponctuelle|"
    r"evenement exceptionnel|ferme itinerante|festival de la ferme)\b"
)


def qualify_private_teaching_farm(city, venue, postcode, insee, official_url, html,
                                  osm, admin, today):
    """Return a private proof hint only after independent evidence agrees.

    The input URL must be independently associated with the exact OSM node.
    Its page must state the farm vocation, recurring public family visits,
    a farm activity and the complete address in visible main content. Require
    the administrative provider to confirm the same INSEE municipality.
    """
    try:
        if (type(today) is not date or not isinstance(insee, str)
                or not re.fullmatch(r"(?:[0-9]{5}|2[AB][0-9]{3})", insee)):
            return None
        location = private_teaching_farm_location(city, venue, postcode,
                                                  official_url, html, osm)
        if location is None:
            return None
        identity = administrative_identity(admin, city, postcode)
        if identity is None or admin[0].get("code") != insee:
            return None
        node_id = int(location["osm_object"].split("/")[1])
        nodes = [n for n in osm["elements"] if isinstance(n, dict)
                 and n.get("type") == "node" and n.get("id") == node_id]
        if len(nodes) != 1:
            return None
        tags = nodes[0]["tags"]
        street, number = tags.get("addr:street"), tags.get("addr:housenumber")
        if (not isinstance(street, str) or not 3 <= len(street) <= 160
                or (number is not None and (not isinstance(number, str)
                    or not re.fullmatch(r"[0-9]{1,5}(?:[ -]?(?:bis|ter|quater|[a-z]))?",
                                        number, re.I)))):
            return None
        address = " ".join(x for x in (number, street) if x)
        expected = norm_text(address + " " + postcode + " " + city)
        parser = MainBlocks()
        parser.feed(html)
        parser.close()
        blocks = parser.blocks
        if (not parser.seen_main or expected not in blocks
                or any(RESTRICTED.search(b) or CLOSED.search(b) or FARM_RESTRICTED.search(b)
                       for b in blocks)
                or ONE_OFF.search(norm_text(venue))):
            return None
        # Keep recurring access and family access in the same visible block;
        # separate shop hours are not proof of farm visits.
        if (not (FARM_NAME.search(norm_text(venue))
                 or any(VOCATION.search(b) for b in blocks))
                or not any(FAMILY_VISIT.search(b) and REGULAR_VISIT.search(b)
                           for b in blocks)):
            return None
        activities = [label for pattern, label in FARM_ACTIVITIES
                      if any(pattern.search(b) for b in blocks)]
        if not activities:
            return None
        # Explicit proofs are kept private; no ages, prices or sessions guessed.
        return {**location, "status": "private_teaching_farm_evidence_found",
                "category_hint_only": "ferme-pedagogique",
                "kind": "permanent_place", "insee": insee,
                "address_claim": address + ", " + postcode + " " + city,
                "department": identity[0], "region": identity[1],
                "activities_claims": activities, "reviewed_at": today.isoformat(),
                "family_visit_claim_confirmed": True,
                "recurring_visit_claim_confirmed": True,
                "independent_location_evidence_found": True,
                **FLAGS}
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError, UnicodeError):
        return None
