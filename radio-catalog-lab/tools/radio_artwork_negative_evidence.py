"""Evidence-based rejection of confirmed non-station artwork.

A known bad digest is a negative assertion about image bytes, not a station
blacklist. Social link context is negative evidence even if alt text lies.
"""
import re
from urllib.parse import urlsplit, unquote

REJECTED_DIGESTS = {
    "d41bb7131896dcdf6a8bb1119465778fd488a71abb8cdb8b38b7839439585a22":
        "instagram_platform_icon_confirmed_20261128",
}
SOCIAL_HOSTS = ("instagram.com", "facebook.com", "fb.com", "twitter.com",
                "x.com", "tiktok.com", "youtube.com", "youtu.be",
                "threads.net", "linkedin.com")
SOCIAL_NAMES = {"instagram", "facebook", "twitter", "tiktok", "youtube",
                "threads", "linkedin"}


def social_link(url):
    try:
        host = (urlsplit(url).hostname or "").lower().rstrip(".")
        return any(host == h or host.endswith("." + h) for h in SOCIAL_HOSTS)
    except (ValueError, TypeError, AttributeError):
        return False


def social_icon_url(url):
    try:
        stem = unquote(urlsplit(url).path.rsplit("/", 1)[-1]).lower().rsplit(".", 1)[0]
        tokens = set(re.findall(r"[a-z0-9]+", stem))
        return bool(tokens & SOCIAL_NAMES) and tokens <= SOCIAL_NAMES | {
            "icon", "logo", "social", "button", "square", "round", "white",
            "black", "color", "colour", "32", "64", "128", "256", "512"}
    except (ValueError, TypeError, AttributeError):
        return False


def reject_reason(sha256, url=""):
    return REJECTED_DIGESTS.get(sha256) or (
        "social_platform_icon_url" if social_icon_url(url) else None)

def confirmed_logo_removals(doc):
    """Produce an unsigned, station-local correction plan, not a new release.

    Only positively identified non-station bytes justify removal. A suspicious
    filename alone must not strip a previously signed logo.
    """
    return [
        {"station_id": station["go_station_id"],
         "expected_logo_sha256": station["logo"]["sha256"],
         "replacement": None,
         "reason": REJECTED_DIGESTS[station["logo"]["sha256"]]}
        for station in doc["stations"]
        if station.get("logo") and station["logo"]["sha256"] in REJECTED_DIGESTS
    ]
