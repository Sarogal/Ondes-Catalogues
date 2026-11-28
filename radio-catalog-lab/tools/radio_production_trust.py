"""Independent production trust checks; verification only, no private key access."""
import base64
import hashlib
import re

from radio_daily_baseline_verify import PUBLIC_KEY, strict_json, verify_baseline
from radio_daily_logo_plan import EXTENSIONS
from radio_production_artwork_audit import LAB_KEY_ID, PRODUCTION_BASE
from radio_artwork_negative_evidence import reject_reason

MIN_SEQUENCE = 9
BASE = PRODUCTION_BASE.removesuffix("objects/sha256/")


def validate_public_pin(public_key, key_id):
    """Require canonical raw Ed25519 public bytes and independent PROD identity."""
    if not isinstance(public_key, str) or not isinstance(key_id, str):
        raise ValueError("explicit public pin required")
    try:
        raw = base64.b64decode(public_key, validate=True)
    except (ValueError, TypeError):
        raise ValueError("invalid public key encoding") from None
    if len(raw) != 32 or base64.b64encode(raw).decode("ascii") != public_key:
        raise ValueError("invalid raw public key")
    fingerprint = hashlib.sha256(raw).hexdigest()
    if public_key == PUBLIC_KEY or "radio-lab-" + fingerprint[:24] == LAB_KEY_ID:
        raise ValueError("laboratory or TEST key cannot become production")
    if key_id != "radio-prod-" + fingerprint[:24]:
        raise ValueError("production key fingerprint mismatch")
    return fingerprint


def verify_release(pointer, body, *, public_key, key_id, expected_sha,
                   expected_sequence, minimum_sequence=MIN_SEQUENCE, previous=None):
    """Verify exact approved release, optionally enforce monotone accepted state.

    Previous is an independently accepted (sequence, digest), not untrusted
    data read from the new pointer. No endpoint or trust is inferred from it.
    """
    fingerprint = validate_public_pin(public_key, key_id)
    if (type(minimum_sequence) is not int or minimum_sequence < MIN_SEQUENCE
            or type(expected_sequence) is not int or expected_sequence < minimum_sequence
            or not isinstance(expected_sha, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_sha)):
        raise ValueError("invalid production release anchor")
    if previous is not None:
        seq, sha = previous
        if (type(seq) is not int or seq < MIN_SEQUENCE or not isinstance(sha, str)
                or not re.fullmatch(r"[0-9a-f]{64}", sha)):
            raise ValueError("invalid accepted release anchor")
        if expected_sequence < seq or (expected_sequence == seq and expected_sha != sha):
            raise ValueError("production rollback or equivocation")
    if not isinstance(pointer, bytes) or not isinstance(body, bytes) or not 0 < len(body) <= 10485760:
        raise ValueError("invalid release bytes")
    doc = verify_baseline(pointer, body, expected_sha=expected_sha,
                          expected_sequence=expected_sequence, public_key=public_key,
                          key_id=key_id)
    for s in doc["stations"]:
        logo = s["logo"]
        if logo:
            expected_url = PRODUCTION_BASE + logo["sha256"] + "." + EXTENSIONS[logo["mime_type"]]
            if logo["url"] != expected_url or reject_reason(logo["sha256"], logo["url"]):
                raise ValueError("production artwork namespace or negative evidence")
    p = strict_json(pointer)
    return {"sequence": expected_sequence, "sha256": expected_sha,
            "length": len(body), "public_key_sha256": fingerprint,
            "pointer_path": BASE+"pointer.json", "catalogue_path": BASE+p["content_path"],
            "signature_verified": True, "deployment_verified": False,
            "rights_verified": False, "publication_allowed": False}
