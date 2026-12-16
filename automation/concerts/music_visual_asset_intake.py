"""Bridge current scoped logo references to caller-supplied private raster bytes.

No network, filesystem writes, rights clearance, or artist/event approval.
A trusted acquisition controller must establish the actual response URL,
provenance and lawful private processing before supplying any bytes.
"""
import music_visual_library_view as view
from scripts import music_logo_raster_fingerprint as raster

SCHEMA = "grossesondes.music.private-logo-fingerprint.v1"


def _require(condition):
    if not condition:
        raise ValueError("Invalid private visual asset intake")


def bind(encyclopedia, official, batch, admissions, *, today, reference,
         actual_url, mime, body, private_use_authorized, names=None):
    """Fingerprint a single observed image against freshly rebuilt scope.

    The caller's authorization is a precondition, not a licence determination.
    References not present in the current derived library (including revoked
    artists and removed official sources) cannot bind any image.
    """
    _require(private_use_authorized is True and isinstance(reference, dict))
    current = view.build(encyclopedia, official, batch, admissions,
                         today=today, names=names)
    _require(reference in current["inventory"]["references"]
             and actual_url == reference["imageUrl"])
    fingerprint = raster.fingerprint(mime, body)
    _require(reference["sha256"] is None
             or reference["sha256"] == fingerprint["sha256"])
    return {"schema": SCHEMA, "asOf": today.isoformat(),
            "reference": dict(reference), "mime": mime,
            "byteCount": len(body), "fingerprint": fingerprint,
            "reviewOnly": True, "rightsClearedByIntake": False,
            "artistIdentityVerified": False, "recognitionAllowed": False,
            "publicationAllowed": False, "eventPublicationAllowed": False}
