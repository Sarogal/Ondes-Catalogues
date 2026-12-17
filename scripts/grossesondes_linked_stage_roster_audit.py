"""Bounded read-only audit of a festival's related artist profile links.

First live target: Hellfest's 2027 programme and "sur la même scène" cards.
An explicit programme link or related-stage card nominates an artist page;
it never proves an identity, genre, performance or publication authority.
The caller supplies independently obtained HTML, under existing HTTPS rules.
"""
import datetime as dt
import re
from urllib.parse import urljoin, urlsplit

from scripts import concert_artist_scope_contract as scope
from scripts.grossesondes_visible_artist_cards import Parser, clean_name, key, MAX_HTML

PROGRAMME = "https://hellfest.fr/line-up"
PROFILE = re.compile(r"/artiste/[a-z0-9][a-z0-9-]{0,100}/?")
RELATED = {"sur la même scène", "on the same stage"}
STAGES = {"MAINSTAGE 1", "MAINSTAGE 2", "WARZONE", "RIOT", "VALLEY",
          "ABYSS", "ALTAR", "FORGE", "TEMPLE", "CRYPT"}
PLACEHOLDERS = {"very special guest", "special guest", "tba", "tbc", "à venir"}


def parse(html):
    scope.require(isinstance(html, str) and 0 < len(html) <= MAX_HTML)
    p = Parser()
    p.feed(html)
    p.close()
    return list(p.root.walk())


def profile_url(raw):
    if not isinstance(raw, str) or not 0 < len(raw) <= 500:
        return None
    if any(c in raw for c in ("%", "\\", "?", "#")):
        return None
    if ".." in urlsplit(raw).path.split("/"):
        return None
    url = urljoin(PROGRAMME, raw)
    parts = urlsplit(url)
    return url if (parts.scheme == "https" and parts.netloc == "hellfest.fr"
                   and PROFILE.fullmatch(parts.path)) else None


def index_links(html, *, year):
    nodes = parse(html)
    headings = [scope.exact(n.text()) for n in nodes if n.tag in ("h1","h2")]
    scope.require(headings.count("line-up") == 1
                  and any(scope.exact(n.text()) == "hellfest "+str(year)
                          for n in nodes if n.tag in ("p","span","div","h2","h3")))
    rows = {}
    for n in nodes:
        if n.tag != "a":
            continue
        target = profile_url(n.attrs.get("href"))
        name = clean_name(n.text())
        if not target or not name or scope.exact(name) in PLACEHOLDERS:
            continue
        if target in rows:
            scope.require(scope.exact(rows[target]) == scope.exact(name))
        rows[target] = name
    scope.require(2 <= len(rows) <= 350)
    return rows


def related_links(html, *, name, url, start, end):
    """Only explicit same-stage cards after the unique related section.
    
    Candidate names must be separated by a known stage and a valid day label.
    All results are hints: a detail page must independently prove inclusion.
    """
    scope.require(profile_url(url) == url and type(start) is dt.date
                  and type(end) is dt.date and start <= end)
    nodes = parse(html)
    titles = [scope.exact(n.text()) for n in nodes if n.tag == "h1"]
    scope.require(titles == [scope.exact(name)])
    markers = [i for i,n in enumerate(nodes) if n.tag in ("h2","h3","h4")
               and scope.exact(n.text()) in RELATED]
    scope.require(len(markers) == 1)
    marker = markers[0]
    prefix = nodes[:marker]
    stage_set = {n.text().upper() for n in prefix
                 if n.tag in ("p","span","div","h2","h3") and n.text().upper() in STAGES}
    scope.require(len(stage_set) == 1)
    stage = next(iter(stage_set))
    days = set()
    for offset in range((end-start).days+1):
        day = start + dt.timedelta(days=offset)
        scope.require(day.month == 6)
        days.add(("lundi","mardi","mercredi","jeudi","vendredi","samedi","dimanche")[day.weekday()]
                 + " " + str(day.day) + " juin")
    scope.require(any(scope.exact(n.text()) in days for n in prefix))
    pattern = re.compile(r"^(.{1,120}?)\s+"+re.escape(stage)
                         +r"\s+("+"|".join(sorted(days))+r")\s+.{1,120}$", re.I)
    rows = {}
    for n in nodes[marker+1:]:
        if n.tag in ("h1","h2","h3","h4"):
            break
        if n.tag != "a":
            continue
        target = profile_url(n.attrs.get("href"))
        match = pattern.fullmatch(n.text())
        label = clean_name(match[1]) if match else None
        if not target or not label or target == url or scope.exact(label) in PLACEHOLDERS:
            continue
        if target in rows:
            scope.require(scope.exact(rows[target]) == scope.exact(label))
        rows[target] = label
    scope.require(len(rows) <= 80)
    return rows


def audit(index_html, profile_pages, published_names, *, start, end):
    """One bounded batch, no network and no automatic new seed traversal."""
    scope.require(type(start) is dt.date and type(end) is dt.date
                  and start.year == end.year and 0 <= (end-start).days <= 7
                  and isinstance(profile_pages, dict) and len(profile_pages) <= 10
                  and isinstance(published_names, list)
                  and all(scope.exact(n) for n in published_names))
    seeds = index_links(index_html, year=start.year)
    known = {key(n) for n in published_names}
    leads = {}
    for url, html in sorted(profile_pages.items()):
        scope.require(url in seeds)
        for target, name in related_links(html, name=seeds[url], url=url,
                                          start=start, end=end).items():
            if target in leads:
                scope.require(scope.exact(leads[target]["name"]) == scope.exact(name))
            else:
                leads[target] = {"name": name, "profileUrl": target,
                                 "observedOnProfile": url,
                                 "alreadyPublishedByName": key(name) in known,
                                 "requiresIndependentVerification": True,
                                 "publicationAllowed": False}
    return {"schema":"grossesondes.festival.linked-stage-audit.v1",
            "indexProfiles":len(seeds), "seedProfilesRead":len(profile_pages),
            "relatedProfiles":len(leads),
            "newNameHints":sum(not r["alreadyPublishedByName"] for r in leads.values()),
            "leads":[leads[k] for k in sorted(leads)],
            "publicationAllowed":False, "eventPublicationAllowed":False}
