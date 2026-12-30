"""Read-only visible HelloAsso evidence for one precisely linked edition."""
import re
from html.parser import HTMLParser
from urllib.parse import urlsplit
from structured_evidence import normalize, root_name, event_date

VOID = frozenset("area base br col embed hr img input link meta param source track wbr".split())
SCOPES = {"CampaignHeader--Title": "title", "CampaignHeader--Subtitle": "organizer",
          "CampaignHeader--Description": "description", "CampaignPresentation": "presentation",
          "CardAddress--Location": "location"}
MONTHS = "janvier fevrier mars avril mai juin juillet aout septembre octobre novembre decembre".split()

class VisibleCampaign(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.blocks = {k: [] for k in SCOPES.values()}
        self.headings = []
        self.organizer_links = []
        self.locations = []
        self.counts = {k: 0 for k in SCOPES.values()}

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        hidden = (bool(self.stack and self.stack[-1][1]) or tag in
                  ("script", "style", "svg", "noscript", "template", "iframe", "nav", "footer")
                  or "hidden" in a or a.get("aria-hidden") == "true"
                  or bool(re.search(r"display\s*:\s*none|visibility\s*:\s*hidden",
                                    a.get("style") or "", re.I)))
        inherited = self.stack[-1][2] if self.stack else None
        scope = inherited
        classes = (a.get("class") or "").split()
        if not hidden:
            for cls in classes:
                if cls in SCOPES:
                    scope = SCOPES[cls]
                    self.counts[scope] += 1
            if scope == "organizer" and tag == "a":
                self.organizer_links.append(a.get("href"))
            if scope == "presentation" and tag == "h3":
                scope = "heading"
                self.headings.append([])
            if scope == "location" and "CardOrganization--Title" in classes:
                scope = "venue"
                self.locations.append([])
        if tag not in VOID:
            self.stack.append((tag, hidden, scope))

    def handle_data(self, data):
        if not self.stack or self.stack[-1][1]:
            return
        scope = self.stack[-1][2]
        if scope in self.blocks:
            self.blocks[scope].append(data)
        elif scope == "heading" and self.headings:
            self.headings[-1].append(data)
        elif scope == "venue" and self.locations:
            self.locations[-1].append(data)

    def handle_endtag(self, tag):
        for i in range(len(self.stack)-1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break

def review_visible_campaign(html, edition, ticket_url):
    """Hints only. Caller must independently establish fresh root-link provenance."""
    if not isinstance(html, str) or not 0 < len(html) <= 650_000:
        return None
    if not isinstance(edition, dict) or not isinstance(ticket_url, str):
        return None
    try:
        parts = urlsplit(ticket_url)
        path = re.fullmatch(r"/associations/([a-z0-9-]+)/evenements/([a-z0-9-]+)", parts.path)
        if parts.scheme != "https" or parts.netloc != "www.helloasso.com" or parts.query or parts.fragment or not path:
            return None
        day = event_date(edition.get("startDate"))
        if not day or day != event_date(edition.get("endDate")) or edition.get("cancelled") is True or edition.get("status") in ("Annulé", "Reporté"):
            return None
        p = VisibleCampaign()
        p.feed(html)
        p.close()
        if any(p.counts[k] != 1 for k in ("title", "organizer", "description")) or any(v > 1 for v in p.counts.values()):
            return None
        brand = root_name(edition.get("name", ""))
        if len(brand.replace(" ", "")) < 8:
            return None
        expected = re.escape(brand) + " " + str(day.year) + r"(?: [1-9]\d{0,2}(?:e|eme) edition)?"
        if not re.fullmatch(expected, normalize(" ".join(p.blocks["title"]))):
            return None
        if not re.fullmatch(expected, normalize(path[2])):
            return None
        org_path = "/associations/" + path[1]
        if p.organizer_links not in ([org_path], ["https://www.helloasso.com" + org_path]):
            return None
        desc = " ".join(p.blocks["description"])
        norm = normalize(desc)
        dates = set(re.findall(r"\b\d{1,2} (?:" + "|".join(MONTHS) + r") 20\d\d\b", norm))
        if dates != {f"{day.day} {MONTHS[day.month-1]} {day.year}"}:
            return None
        if re.search(r"\b(?:annule|annulee|reporte|reportee|cancelled|postponed)\b", norm):
            return None
        result = {"dateHint": day.isoformat(), "associationPath": org_path,
                  "publication_authorized": False, "safe_to_publish": False}
        if len(p.locations) == 1:
            venue = " ".join(" ".join(p.locations[0]).split())
            if 3 <= len(venue) <= 160 and normalize(venue) in norm:
                result["venueHint"] = venue
        counts = set(re.findall(r"\b([1-9]\d?) groupes?\b", norm))
        if len(counts) == 1:
            count = int(next(iter(counts)))
            result["announcedCountHint"] = count
            names = [re.sub(r"\s*\([\U0001F1E6-\U0001F1FF]{2}\)\s*$", "", " ".join(h)).strip() for h in p.headings]
            if len(names) == count <= 30 and len({normalize(n) for n in names}) == count and all(2 <= len(n) <= 100 for n in names):
                # Exact ordered enumeration in the short description must agree with headings.
                listing = re.search(r"\b" + str(count) + r" groupes?[^:.]{0,100}:\s*([^.!?\n]+)", desc, re.I)
                if listing:
                    labels = re.split(r"\s*,\s*|\s+et\s+", listing[1].strip(), flags=re.I)
                    if list(map(normalize, labels)) == list(map(normalize, names)):
                        result["announcedArtistNameHints"] = names
        return result
    except (ValueError, TypeError, RecursionError):
        return None
