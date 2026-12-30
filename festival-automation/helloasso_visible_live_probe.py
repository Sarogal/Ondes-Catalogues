"""Read-only live diagnostic: prove fresh organizer link and review ticket HTML.

No publication, no private input, no guessed destination, no retry. Inability
to read either page is an explicit hold rather than a verified empty roster.
"""
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit
from urllib.error import HTTPError, URLError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "automation" / "concerts"))
import discover
from official_watch import permitted_url
from official_ticket_offer_links import visible_dated_reservation_links
from helloasso_visible_review import review_visible_campaign
from ticket_provider_probe import provider_snapshot

SOURCE = "https://www.nuclearfest.fr/"
SLUG = "nuclear-fest-2027"


def run(catalogue, *, fetch=discover.download, robots=discover.robots_allow):
    rows = [r for r in catalogue["festivals"] if r.get("slug") == SLUG
            and r.get("officialSite") == SOURCE]
    if len(rows) != 1:
        raise ValueError("Signed catalogue edition unavailable")
    edition = rows[0]
    result = {"slug": SLUG, "publication_authorized": False, "result": "ROOT_HELD"}
    cache = {}
    try:
        if not robots(SOURCE, cache):
            return dict(result, result="ROOT_ROBOTS_HELD")
        html, final = fetch(SOURCE, timeout=12, cap=650_000)
        if final != SOURCE:
            return dict(result, result="ROOT_REDIRECT_HELD")
        links = visible_dated_reservation_links(html, SOURCE, edition, permitted_url)
        result["freshLinks"] = len(links)
        if len(links) != 1 or urlsplit(links[0]).netloc != "www.helloasso.com":
            return dict(result, result="ROOT_LINK_NOT_PROVEN")
        target = links[0]
        if not robots(target, cache):
            return dict(result, result="VENDOR_ROBOTS_HELD")
        result["result"] = "VENDOR_HELD"
        body, final = fetch(target, timeout=12, cap=650_000)
        if final != target:
            return dict(result, result="VENDOR_REDIRECT_HELD")
        snapshot = provider_snapshot(body, edition)
        result["structuredResult"] = snapshot.get("result")
        if snapshot.get("result") in ("CONFLICT", "SENSITIVE_REVIEW"):
            return dict(result, result="STRUCTURED_CONFLICT_HELD")
        review = review_visible_campaign(body, edition, target)
        if not review:
            return dict(result, result="VISIBLE_EVIDENCE_HELD")
        result.update(result="VISIBLE_REVIEW_ONLY",
                      venueHint=bool(review.get("venueHint")),
                      artistNameHints=len(review.get("announcedArtistNameHints", [])),
                      announcedCountHint=review.get("announcedCountHint"))
        return result
    except HTTPError as error:
        # Never retry, bypass a denied request, or expose response contents.
        result["failureKind"] = "HTTP_STATUS"
        result["httpStatus"] = error.code
        error.close()
        return result
    except TimeoutError:
        return dict(result, failureKind="TIMEOUT")
    except URLError as error:
        kind = "TIMEOUT" if isinstance(error.reason, TimeoutError) else "TRANSPORT"
        return dict(result, failureKind=kind)
    except UnicodeError:
        return dict(result, failureKind="ENCODING")
    except ValueError as error:
        kind = "SIZE_LIMIT" if str(error) == "Document trop volumineux" else "REJECTED_RESPONSE"
        return dict(result, failureKind=kind)
    except (OSError, RecursionError):
        return dict(result, failureKind="TRANSPORT_OR_PARSER")


if __name__ == "__main__":
    catalogue = json.loads((ROOT / "docs/grossesondes/festivals.json").read_text(encoding="utf-8"))
    report = run(catalogue)
    print(json.dumps(report, ensure_ascii=False))
    if report["result"] != "VISIBLE_REVIEW_ONLY":
        raise SystemExit("Live confrontation held; no publication")
