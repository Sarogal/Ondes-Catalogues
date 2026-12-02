"""Reviewed exact genre crosswalk for the international admission contract.

Source: Wikidata WikiProject Music / Lists / Music genres by external identifiers
https://www.wikidata.org/wiki/Wikidata:WikiProject_Music/Lists/Music_genres_by_external_identifiers
and Lists/Instance_of_music_genre. Reviewed 2026-12-02.
Labels represent editorial scope, not an automatic artist admission.
No inference from broad rock, electronic hardcore, or arbitrary subclasses.
"""
import re
import unicodedata

GENRES = {
    "Q38848": "heavy metal",
    "Q83270": "hard rock",
    "Q3071": "punk rock",
    "Q132438": "black metal",
    "Q483251": "death metal",
    "Q483352": "thrash metal",
    "Q186170": "doom metal",
    "Q484179": "folk metal",
    "Q484344": "progressive metal",
    "Q486415": "symphonic metal",
    "Q57143": "power metal",
    "Q188539": "glam metal",
    "Q263734": "nu metal",
    "Q720959": "sludge metal",
    "Q725011": "neoclassical metal",
    "Q183862": "metalcore",
    "Q475221": "deathcore",
    "Q188534": "grindcore",
    "Q616679": "mathcore",
    "Q10922": "hardcore punk",
    "Q377910": "post-hardcore",
    "Q542703": "melodic hardcore",
    "Q383615": "street punk",
    "Q825769": "crust punk",
    "Q828305": "skate punk",
    "Q486365": "anarcho-punk",
    "Q487914": "pop punk",
    "Q542971": "progressive death metal",
    "Q2089511": "death-doom metal",
    "Q2738113": "funeral doom metal",
    "Q617240": "stoner rock",
    "Q11363": "screamo",
    "Q11365": "grunge",
    "Q181861": "noise rock",
    # Reviewed additional fusion genres. Keep existing rotation positions.
    "Q20378": "alternative metal",
    "Q856872": "rap metal",
    "Q667659": "funk metal",
}

# Explicit spelling equivalence only; no generic ancestor matching.
ALIASES = {
    "heavy metal": ("heavy metal music",),
    "nu metal": ("nü metal",),
    "neoclassical metal": ("neo-classical metal", "neo classical metal"),
    "hardcore punk": ("hardcore punk rock",),
    "screamo": ("skramz",),
    "stoner rock": ("stoner metal",),
}


def label_key(label):
    if not isinstance(label, str):
        return ""
    return " ".join(re.sub(r"[-‐‑–]", " ", unicodedata.normalize("NFC", label).casefold()).split())


def matches(genre, labels):
    allowed = {label_key(genre), *(label_key(x) for x in ALIASES.get(genre, ()))}
    return bool(allowed.intersection(label_key(x) for x in labels))
