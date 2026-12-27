"""Capture the exact rendered Wacken artist-list fragment, no navigation.

Only a caller-owned, already rendered and isolated page is accepted. Launch,
DNS pinning, HTTP status, resource budgets, slot ownership and locks belong
to the trusted caller. This module never opens URLs or claims authentication.
"""
from scripts import music_wacken_lineup_preview as reader

RENDERED_URLS = frozenset((reader.SOURCE, reader.SOURCE + "#/bandfilter"))

# Read the list, link order and heading counts together in one DOM observation.
# Do not read application state, follow profile links or fetch missing data.
CAPTURE = """({maxBytes, maxRows}) => {
    const roots = document.querySelectorAll('#page-content #artistlist');
    if (roots.length !== 1) return null;
    const root = roots[0];
    const links = Array.from(root.querySelectorAll('a[href^="#/bandfilter/"]'));
    if (!links.length || links.length > maxRows) return null;
    if (links.some(a => a.querySelectorAll('h5.card-title.text-center').length !== 1))
        return null;
    const html = root.outerHTML;
    if (!html.length || html.length > maxBytes) return null;
    let bytes = 0;
    for (const ch of html) {
        const n = ch.codePointAt(0);
        bytes += n < 128 ? 1 : n < 2048 ? 2 : n < 65536 ? 3 : 4;
        if (bytes > maxBytes) return null;
    }
    return {url: document.location.href, html: html,
            hrefs: links.map(a => a.getAttribute('href'))};
}"""


def require(condition):
    if not condition:
        raise ValueError("Invalid rendered Wacken artist list")


def capture(page, *, edition, observed_on, today):
    """Return exact fragment bytes and its offline report, never a proof."""
    before = page.url
    require(before in RENDERED_URLS)
    result = page.evaluate(CAPTURE, {"maxBytes": reader.MAX_BYTES,
                                    "maxRows": reader.MAX_ROWS})
    require(isinstance(result, dict) and set(result) == {"url", "html", "hrefs"}
            and result["url"] == before == page.url
            and isinstance(result["html"], str)
            and 0 < len(result["html"]) <= reader.MAX_BYTES
            and isinstance(result["hrefs"], list)
            and 0 < len(result["hrefs"]) <= reader.MAX_ROWS
            and all(isinstance(href, str) and reader.CARD.fullmatch(href)
                    for href in result["hrefs"]))
    expected = [reader.CARD.fullmatch(href).group(1) for href in result["hrefs"]]
    require(len(expected) == len(set(expected)))
    document = result["html"].encode("utf-8")
    report = reader.preview_lineup(reader.SOURCE, edition, observed_on, today, document)
    # Reject partial, reordered or duplicate DOM readings rather than losing
    # a visible artist. Hash refers to the fragment, not HTTP response bytes.
    require([row["sourceArtistSlug"] for row in report["rows"]] == expected)
    return document, report


def capture_and_stage(page, repo, base, *, edition, observed_on, today, mode="preview"):
    """Prepare local private storage only; never commit/push or schedule a job."""
    from scripts import music_wacken_research_storage as storage

    document, report = capture(page, edition=edition, observed_on=observed_on, today=today)
    result = storage.run(repo, base, source=reader.SOURCE, edition=edition,
                         observed_on=observed_on, today=today, document=document, mode=mode)
    return dict(result, capturedCards=len(report["rows"]),
                fragmentSha256=report["documentSha256"])
