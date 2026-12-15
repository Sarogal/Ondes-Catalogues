"""Bounded extraction of Commons filenames from explicit Wikidata logo claims.

A filename is only a research hint, not a downloaded or licensed logo.
No network access and no artist or event admission decisions.
"""
MAX_LOGOS = 12


def valid_filename(value):
    return (isinstance(value, str) and 1 <= len(value) <= 255
            and value == value.strip() and value not in {".", ".."}
            and not any(ord(c) < 32 or ord(c) == 127 or 0xD800 <= ord(c) <= 0xDFFF
                        for c in value)
            and not any(c in value for c in "/\\:#?"))


def filenames(entity):
    claims = entity.get("claims") if isinstance(entity, dict) else None
    rows = claims.get("P154", []) if isinstance(claims, dict) else None
    if not isinstance(rows, list) or len(rows) > 100:
        return []
    found = set()
    for claim in rows:
        if not isinstance(claim, dict) or claim.get("rank") not in ("normal", "preferred"):
            continue
        snak = claim.get("mainsnak")
        if not isinstance(snak, dict) or (snak.get("property"), snak.get("snaktype"),
                snak.get("datatype")) != ("P154", "value", "commonsMedia"):
            continue
        data = snak.get("datavalue")
        if isinstance(data, dict) and data.get("type") == "string" and valid_filename(data.get("value")):
            found.add(data["value"])
    return sorted(found) if len(found) <= MAX_LOGOS else []
