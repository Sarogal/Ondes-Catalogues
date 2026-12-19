"""Small rotating batch of official Hellfest artist profiles for private research."""
import datetime as dt
import http.client
import re

from automation.concerts import festival_live_artists as live
from automation.concerts.festival_music_encyclopedia import name_key
from scripts import grossesondes_linked_stage_roster_audit as audit

CURSOR = "hellfestArtistResearch"
DAYS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")


def profile(html, name, url, start, end, today):
    if audit.profile_url(url) != url or not name_key(name):
        return None
    nodes = audit.parse(html)
    titles = [i for i, n in enumerate(nodes) if n.tag == "h1"]
    if len(titles) != 1 or name_key(nodes[titles[0]].text()) != name_key(name):
        return None
    values = []
    logos = set()
    for node in nodes[titles[0]+1:]:
        if node.tag in ("h1", "h2", "h3", "h4"):
            break
        if node.tag == "img" and name_key(node.attrs.get("alt")) in {
                "logo " + name_key(name), name_key(name) + " logo", "logo de " + name_key(name)}:
            target = live.url_hint(node.attrs.get("src"), url)
            if target:
                logos.add(target)
        if node.tag in ("p", "span", "div") and not node.children and node.text():
            values.append(node.text())
    days = {DAYS[d.weekday()] + " " + str(d.day) + " juin"
            for d in (start + dt.timedelta(days=i) for i in range((end-start).days+1))
            if d.month == 6}
    if (len(values) < 4 or name_key(values[2]) not in days
            or values[3].upper() not in audit.STAGES):
        return None
    genre, country = values[:2]
    if (not name_key(genre) or len(genre) > 85 or not genre.isupper()
            or not country.isupper() or not re.fullmatch(r"[^\W\d_][^\d<>:]{1,39}", country)):
        return None
    row = dict(artistName=name, festivalSlug="hellfest", editionYear=start.year,
               sourceUrl=url, observedOn=today.isoformat(), genreLabel=genre, countryLabel=country)
    if logos:
        row["logoUrls"] = sorted(logos)[:5]
    return live.evidence.validate_row(row, today)


def batch(state, festival, today, fetch):
    """One index and at most three linked profiles per day, stopping on failure."""
    if (festival.get("slug") != "hellfest" or festival.get("officialSite") != "https://hellfest.fr/"
            or festival.get("status") not in ("Confirmé", "Annoncé")):
        return 0
    count = 0
    cursor = None
    stage = "inputs"
    try:
        start, end = (dt.date.fromisoformat(festival[k]) for k in ("startDate", "endDate"))
        if not today <= start <= end <= start + dt.timedelta(days=7):
            return 0
        prior = state.get(CURSOR, {})
        if prior.get("attemptedOn", "") >= today.isoformat():
            return 0
        offset = prior.get("offset", 0)
        if type(offset) is not int or offset < 0:
            return 0
        state[CURSOR] = cursor = {"attemptedOn": today.isoformat(), "offset": offset,
                                   "status": "index_unavailable", "found": 0}
        roster = {name_key(n) for n in festival["lineup"] if name_key(n)}
        stage = "index_transport"
        html = fetch(audit.PROGRAMME, max_redirects=1)
        stage = "index_structure"
        links = audit.index_links(html, year=start.year)
        cursor["indexLinks"] = len(links)
        available = sorted((url, name) for url, name in links.items() if name_key(name) in roster)
        cursor["matchingLinks"] = len(available)
        if not available:
            cursor["status"] = "no_matching_links"
            return 0
        cursor["status"] = "profile_unavailable"
        for i in range(min(3, len(available))):
            url, name = available[(offset + i) % len(available)]
            cursor["offset"] = (offset + i + 1) % len(available)
            stage = "profile_transport"
            html = fetch(url, max_redirects=0)
            stage = "profile_structure"
            row = profile(html, name, url, start, end, today)
            if row:
                state[live.FIELD] = live.merge(state.get(live.FIELD, []), [row], today)
                count += 1
                cursor["found"] = count
        cursor["status"] = "observations_ready" if count else "unrecognized_profiles"
    except (ValueError, KeyError, TypeError, RecursionError, OSError, http.client.HTTPException) as exc:
        if cursor is not None:
            cursor["failedStage"] = stage
            if isinstance(exc, audit.BrowserAuditHold):
                cursor["reason"] = "http_429" if exc.status_code == 429 else "http_rejected"
            elif stage.endswith("_transport"):
                cursor["reason"] = audit.transport_reason(exc)
            else:
                cursor["reason"] = "unrecognized_structure"
    return count
