"""Read-only editorial discovery for P'tites Ondes' radio/children universe.

Storytelling and performing-arts proposals complement the existing
musical pipeline; immersive family outings are research-only. Ordinary leisure, sport, science, nature, meals and crafts
are NOT relevant merely because the audience includes children.

No city, venue, organizer or agenda whitelist. A proposed category NEVER
provides evidence of an actual event or permission to publish.
"""
import re

from proof import norm
from ptitesondes_primary_editorial import primary_out_of_scope, audience_text
from ptitesondes_family_national_scope import FAMILY_TYPES

# Deliberately narrow: the product remains an app for children's radio.
# Separate musical formats keep their existing independent verifier.
ACTIVITY_PATTERNS = {
    "lecture-jeunesse": (
        r"\b(?<!cine )lecture(?:s)?(?: d histoires| jeunesse| pour enfants| a voix haute)\b",
        r"\bheure du conte\b",
        r"\bconte(?:s)? (?:pour enfants|jeune public|pour les petits)\b",
        r"\bhistoires racontees?\b",
        r"\bseance de contes\b",
        # Baby/toddler story-time is a live storytelling event, not a
        # generic library opening or an unrestricted reading room.
        r"\bbebes? lecteurs?\b",
        r"\blectures? (?:de contes|d histoires|pour les tout petits)\b",
    ),
    "spectacle-jeunesse": (
        r"\bspectacle (?:de )?(?:marionnettes|magie|cirque|clown)\b",
        r"\bspectacle (?:jeune public|pour enfants|pour les petits)\b",
        r"\btheatre (?:jeune public|pour enfants)\b",
        r"\bpiece de theatre pour enfants\b",
    ),
}

# Deliberately separate from ACTIVITY_PATTERNS: merge_policy derives its
# publishable categories from that mapping. A research hint must not enlarge it.
IMMERSIVE_PRIMARY = re.compile(
    r"\b(?:"
    r"(?:parcours|balade|promenade|odyssee|sentier|jardin|foret) "
    r"(?:lumineux|lumineuse|illumine[es]?|de lumieres)"
    r"|festival (?:des? |de )?lanternes"
    r"|exposition immersive|spectacle (?:de lumieres|lumineux)"
    r")\b"
)
IMMERSIVE_NON_VISIT = re.compile(
    r"\b(?:atelier|fabrication|construction|vente|location|formation|"
    r"cours|recrutement)\b"
)
IMMERSIVE_FAMILY = re.compile(r"\b(?:petits et grands|toute la famille)\b")

AUDIENCE = re.compile(
    r"\b(?:enfants?|jeune public|tout petits?|bebes?|familles?|"
    r"parents enfants|de \d{1,2} a \d{1,2} ans|des \d{1,2} ans)\b"
)
ADULT_ONLY = re.compile(
    r"\b(?:reserve aux adultes|adultes uniquement|"
    r"interdit aux enfants|sans enfants|interdit aux mineurs)\b"
)
MUSICAL = re.compile(
    r"\b(?:concert|conte musical|eveil musical|atelier musical|"
    r"spectacle musical|cine concert|atelier sonore|comptines)\b"
)

if not set(ACTIVITY_PATTERNS).issubset(FAMILY_TYPES):
    raise RuntimeError("radio_editorial_categories_missing_in_national_taxonomy")


def immersive_primary_title(title):
    """Recognize the named immersive visit, even if its audience is unknown."""
    name = norm(title)
    return bool(IMMERSIVE_PRIMARY.search(name)
                and not IMMERSIVE_NON_VISIT.search(name)
                and not MUSICAL.search(name))


# Named puppetry performances need a factual format, not a character name
# alone. The audience and exact dated session remain separate requirements.
PUPPET_PERFORMANCE = re.compile(
    r"^(?:un |une |le |la |les )?(?:spectacles?|representations?) "
    r"(?:de |du |des )?(?:marionnettes?|guignol)\b"
)
PUPPET_TITLE = re.compile(r"\b(?:guignol|marionnettes?)\b")
PUPPET_NON_SHOW = re.compile(
    r"^(?:un |une |le |la |les )?(?:ateliers?|fabrication|expositions?|"
    r"musee|visites?|boutique|vente|formation|cours|fetes?|festival|marche)\b"
)


def explicit_puppet_performance(title, description):
    name, body = norm(title), norm(description)
    if (primary_out_of_scope(title, description) or PUPPET_NON_SHOW.search(name)
            or MUSICAL.search(name)):
        return False
    return bool(PUPPET_PERFORMANCE.search(name)
                or (PUPPET_TITLE.search(name) and PUPPET_PERFORMANCE.search(body)))


def _category_matches(text):
    return sorted(
        key for key, patterns in ACTIVITY_PATTERNS.items()
        if any(re.search(pattern, text) for pattern in patterns)
    )


def propose_family_activity(title, description):
    """Suggest one relevant event type; never verify or publish anything.

    Unknown venue or city is not an editorial rejection. Recognition of a
    spectacle/reading is insufficient to prove schedule, age, access or source.
    """
    outcome = {
        "category_proposal": None,
        "category_label_proposal": None,
        "decision": "no_safe_category_proposal",
        "requires_independent_event_proof": True,
        "audience_claim_not_verified": True,
        "official_source_not_verified": True,
        "location_not_verified": True,
        "licence_not_verified": True,
        "publication_ready": False,
        "public_writes": 0,
    }
    if (not isinstance(title, str) or not isinstance(description, str)
            or not title.strip() or len(title) > 300
            or len(description) > 5000):
        outcome["decision"] = "invalid_activity_text"
        return outcome
    if primary_out_of_scope(title, description):
        outcome["decision"] = "primary_activity_outside_editorial_scope"
        return outcome
    name, body = norm(title), norm(title + " " + description)
    if ADULT_ONLY.search(body):
        outcome["decision"] = "adult_only_or_contradictory_audience"
        return outcome
    # Require the format in the title, not a side activity in a generic
    # programme, and treat explicit all-generations wording as a research cue.
    immersive = immersive_primary_title(title)
    audience = audience_text(title, description)
    if not (AUDIENCE.search(audience)
            or (immersive and IMMERSIVE_FAMILY.search(audience))):
        outcome["decision"] = "no_explicit_family_audience_cue"
        return outcome
    if MUSICAL.search(name):
        outcome["decision"] = "existing_musical_path_only"
        return outcome
    if immersive and re.search(
            r"\b(?:interdit aux moins de 18 ans|a partir de 18 ans|"
            r"18 ans et plus|majeurs uniquement)\b", body):
        outcome["decision"] = "adult_only_or_contradictory_audience"
        return outcome
    if immersive:
        outcome["category_proposal"] = "parcours-immersif"
        outcome["category_label_proposal"] = FAMILY_TYPES["parcours-immersif"][0]
        outcome["decision"] = "read_only_proposal_requires_full_proof"
        return outcome
    found = _category_matches(name) or _category_matches(body)
    if not found and explicit_puppet_performance(title, description):
        found = ["spectacle-jeunesse"]
    if not found:
        # An exact child-audience claim elsewhere in the same official event
        # can establish the youth scope. The title need not literally say
        # "conte pour enfants" or "spectacle pour enfants": e.g. "Contes
        # avec Aïdée" with a description "pour enfants de tous âges".
        # Use the main TITLE here, not an incidental body reference.
        if re.search(r"\bcontes?\b", name):
            found = ["lecture-jeunesse"]
        elif re.search(r"\bspectacles?\b", name):
            found = ["spectacle-jeunesse"]
    if len(found) != 1:
        outcome["decision"] = (
            "ambiguous_activity_category" if found else
            "out_of_radio_editorial_scope"
        )
        return outcome
    category = found[0]
    outcome["category_proposal"] = category
    outcome["category_label_proposal"] = FAMILY_TYPES[category][0]
    outcome["decision"] = "read_only_proposal_requires_full_proof"
    return outcome
