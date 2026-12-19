"""End-to-end no-network test: official venue + OSM, NO second website."""
import copy
import datetime as dt
import html
import unittest
import json
import tempfile
from pathlib import Path
from unittest import mock

from automation.concerts import dynamic_osm_official_proposals as pipeline
from scripts import concert_dynamic_existing_venue as identity
from scripts import concerts_cloud_sync as publisher
from automation.concerts import approval_preflight
import test_concerts_dynamic_existing_venue as fixture

TODAY = dt.date(2026, 11, 21)
BASE = fixture.BASE
URL = fixture.EVENT


def registry(stable=2, *, source="agenda_officiel_structuré",
             venue="Le Bikini", city="Ramonville-Saint-Agne",
             bucket="genre_tag_review", url=URL):
    return {"schema": "grossesondes.concert.intake.v1",
            "items": {"new-unique": {
                "status": "pending_review", "stableObservations": stable,
                "candidate": {
                    "candidateId": "new-unique", "source": source,
                    "sourceUrl": url, "sourcePage": url,
                    "eventDetailUrl": url,
                    "date": "2027-03-05", "name": "Groupe Libre 1",
                    "leadArtist": "Groupe Libre 1",
                    "venue": venue, "city": city, "department": "31",
                    "reviewBucket": bucket, "possibleExistingConcert": False,
                    "publicationAllowed": False, "reviewRequired": True,
                }}}
            }



def html_microdata_event():
    venue = next(v for v in BASE["venues"] if v["id"] == fixture.VENUE_ID)
    bill = "".join(
        '<div itemprop="performer" itemscope '
        'itemtype="https://schema.org/MusicGroup">'
        '<span itemprop="name">' + html.escape(name) + '</span></div>'
        for name in fixture.NAMES)
    return (
        '<html><article itemscope itemtype="https://schema.org/Event">'
        '<h1 itemprop="name">' + html.escape(" + ".join(fixture.NAMES)) + '</h1>'
        '<a itemprop="url" href="' + html.escape(URL, quote=True) + '">Concert</a>'
        '<time itemprop="startDate" datetime="2027-03-05">5 March 2027</time>'
        '<meta itemprop="genre" content="Black Metal">'
        + bill + '<div itemprop="location" itemscope '
        'itemtype="https://schema.org/Place"><span itemprop="name">Le Bikini</span>'
        '<div itemprop="address" itemscope '
        'itemtype="https://schema.org/PostalAddress">'
        '<span itemprop="streetAddress">' + html.escape(venue["address"]) + '</span>'
        '<span itemprop="postalCode">31520</span>'
        '<span itemprop="addressLocality">Ramonville-Saint-Agne</span>'
        '<meta itemprop="addressCountry" content="FR">'
        '</div></div></article></html>'
    )


class SingleOSMOfficialPublisherTests(unittest.TestCase):
    def setUp(self):
        # The reference fixture has a historical location migration, which
        # is unrelated to this new admission contract and checked elsewhere.
        old = publisher.NEW_REFERENCE_GEO_SOURCES.pop(
            fixture.VENUE_ID, None)
        self.assertIsNotNone(old)
        self.addCleanup(lambda: publisher.NEW_REFERENCE_GEO_SOURCES.__setitem__(
            fixture.VENUE_ID, old))

    def test_dated_credit_without_heading_keeps_unnamed_guest_out(self):
        page = ("<html><head><title>05.03.27 – Concert : Groupe Libre 1 → Le Bikini</title></head>"
                "<body><p>Tourneur présente :</p><p>□ Groupe Libre 1 (death doom)<br>"
                "<a href='/band'>www.band.example</a><br>□ + guest</p>"
                "<p>Ramonville-Saint-Agne, Le Bikini<br>vendredi 05 mars 2027</p></body></html>")
        before = {"schema": publisher.SCHEMA, "approvals": []}
        with mock.patch.object(identity.official_source, "official_origin", return_value=URL), \
             mock.patch.object(pipeline.official_source, "official_origin", return_value=URL):
            def fetch(url, cache):
                return page
            result, report = pipeline.build(registry(bucket="genre_unknown"), BASE, before,
                                            TODAY, limit=1, fetch=fetch)
            self.assertEqual(len(result["approvals"]), 1, report)
            with mock.patch.object(identity, "safe_fetch", side_effect=fetch):
                merged, stats = publisher.merge(BASE, BASE, result, TODAY)
            self.assertEqual(stats["newEvents"], 1, stats["held"])
            self.assertEqual(merged["events"][-1]["artistIds"], fixture.IDS[:1])
            self.assertEqual(merged["events"][-1]["genres"], ["death doom"])
            for wrong in (page.replace("05 mars", "06 mars"), page.replace("05.03", "06.03"),
                          page.replace("vendredi", "samedi"), page.replace("□ + guest", "□ + Act"),
                          page.replace("□ + guest", "□ Other<br>□ + guest"),
                          page.replace("death doom", "jazz"), page.replace("1 (death", "2 (death"),
                          page.replace(", Le Bikini", ", Other"), page.replace("<p>□", "<p hidden>□"),
                          page.replace("</body>", "<p>Concert annulé</p></body>")):
                out, _ = pipeline.build(registry(), BASE, before, TODAY,
                                        limit=1, fetch=lambda *_: wrong)
                self.assertEqual(out, before, wrong)

    def test_empty_place_with_repeated_dated_support_credit(self):
        venue = next(v for v in BASE["venues"] if v["id"] == fixture.VENUE_ID)
        raw = identity.individual_event_nodes(
            fixture.page(URL, names=fixture.NAMES[:1], genres=False), accept_generic=True)[0]
        raw["location"] = {}
        def render(node):
            return ("<html><body><li>Concert</li><li>Rock</li><h1>Groupe Libre 1</h1>"
                    "<li>ven. 5 mars 2027</li><p>Artiste</p><p>Groupe Libre 1</p>"
                    "<p>Première partie</p><p>Groupe Libre 2</p>"
                    "<p>Groupe Libre 1 donnera un concert au Bikini le 5 mars 2027 "
                    "avec Groupe Libre 2 en première partie !</p>"
                    "<footer>" + venue["address"] + ", 31520 Ramonville-Saint-Agne</footer>"
                    "<script type='application/ld+json'>" + json.dumps(node) + "</script></body></html>")
        before = {"schema": publisher.SCHEMA, "approvals": []}
        with mock.patch.object(identity.official_source, "official_origin", return_value=URL), \
             mock.patch.object(pipeline.official_source, "official_origin", return_value=URL):
            for node in (raw, dict(raw, performer=None)):
                page = render(node)
                def fetch(url, cache):
                    return page
                result, report = pipeline.build(registry(bucket="genre_unknown"), BASE, before,
                                                TODAY, limit=1, fetch=fetch)
                self.assertEqual(len(result["approvals"]), 1, report)
                with mock.patch.object(identity, "safe_fetch", side_effect=fetch):
                    merged, stats = publisher.merge(BASE, BASE, result, TODAY)
                self.assertEqual(stats["newEvents"], 1, stats["held"])
                self.assertEqual(merged["events"][-1]["artistIds"], fixture.IDS[:2])
            # With no structured performer the legacy place fallback used
            # to accept the room and then recover a conflicting opening act.
            blank = render(dict(raw, performer=None))
            for wrong in (blank.replace("avec Groupe Libre 2", "avec Other"),
                          blank.replace("<p>Groupe Libre 2</p>", "<p>Other</p>"),
                          blank.replace("<p>Artiste", "<p>Lieu</p><p>Autre salle</p><p>Artiste"),
                          blank.replace("<footer>", "<footer hidden>"),
                          blank.replace("31520", "31000")):
                out, _ = pipeline.build(registry(), BASE, before, TODAY,
                                        limit=1, fetch=lambda *_: wrong)
                self.assertEqual(out, before)
            for bad in (render(raw).replace("avec Groupe Libre 2", "avec Other"),
                        render(raw).replace("au Bikini", "au Club"),
                        render(raw).replace("le 5 mars", "le 6 mars"),
                        render(dict(raw, performer=[{"@type":"MusicGroup", "name":"Other"}])),
                        render(raw).replace("<p>Artiste", "<p>Concert annulé</p><p>Artiste")):
                node = identity.individual_event_nodes(bad, accept_generic=True)[0]
                self.assertIsNone(identity._dated_support_place(
                    node, [node], bad, URL, "2027-03-05", venue))

    def test_exact_first_party_bill_versions_share_one_fresh_review(self):
        from collections import Counter
        reg = registry()
        first = reg["items"]["new-unique"]
        first["candidate"].update(leadArtist=fixture.NAMES[0],
                                  name=fixture.NAMES[0])
        for i in (2, 3):
            alias = copy.deepcopy(first)
            alias["candidate"].update(candidateId="version-" + str(i),
                                      name=" + ".join(fixture.NAMES[:i]))
            reg["items"]["version-" + str(i)] = alias
        pristine = copy.deepcopy(reg)
        diagnostics = Counter()
        rows = pipeline.eligible(reg, BASE, TODAY, diagnostics=diagnostics)
        self.assertEqual(len(rows), 1)
        self.assertEqual(diagnostics["exact_first_party_review_alias"], 2)
        self.assertEqual(reg, pristine)
        before = {"schema": publisher.SCHEMA, "approvals": []}
        fetch = fixture.fake_fetch()
        proposed, report = pipeline.build(reg, BASE, before, TODAY,
                                          limit=8, fetch=fetch)
        self.assertEqual(report["examined"], 1)
        self.assertEqual(len(proposed["approvals"]), 1, report)
        self.assertEqual(proposed["approvals"][0]["event"]["artistIds"], fixture.IDS)
        self.assertEqual(reg, pristine)
        with mock.patch.object(identity, "safe_fetch", side_effect=fetch):
            published, counts = publisher.merge(BASE, BASE, proposed, TODAY)
        self.assertEqual(counts["newEvents"], 1, counts["held"])
        self.assertEqual(published["events"][-1]["artistIds"], fixture.IDS)
        # Keep distinct date, lead and navigation lane. No inference from
        # title length, partial historical roster, or a similar URL.
        for key, changes in (
                ("day", {"date": "2027-03-06"}),
                ("lead", {"leadArtist": fixture.NAMES[1]}),
                ("lane", {"reviewBucket": "genre_unknown"}),
                ("url", {"eventDetailUrl": fixture.WITNESS,
                         "sourceUrl": fixture.WITNESS, "sourcePage": fixture.WITNESS})):
            alias = copy.deepcopy(first)
            alias["candidate"].update(candidateId=key, **changes)
            reg["items"][key] = alias
        self.assertEqual(len(pipeline.eligible(reg, BASE, TODAY)), 5)

    def test_structured_rejection_diagnostics_are_bounded_and_do_not_approve(self):
        from automation.concerts import dynamic_first_party_venue_proposals as official
        venue = next(v for v in BASE["venues"] if v["id"] == fixture.VENUE_ID)
        before = {"schema": publisher.SCHEMA, "approvals": []}
        node = identity.individual_event_nodes(fixture.page(URL), accept_generic=True)[0]
        cases = (
            ({"location": None}, "location_missing"),
            ({"location": "PRIVATE UNTRUSTED PLACE"}, "location_text"),
            ({"location": [{"name": venue["name"]}]}, "location_multiple_or_list"),
            ({"location": {"@type": "Place"}}, "location_name_missing"),
            ({"location": {"@type": "Place", "name": "PRIVATE UNTRUSTED PLACE"}},
             "location_name_conflict"),
            ({"performer": None}, "bill_absent"),
            ({"performer": []}, "bill_empty"),
        )
        for changes, code in cases:
            with self.subTest(code=code):
                altered = dict(node, **changes)
                with mock.patch.object(identity,"individual_event_nodes",return_value=[altered]), \
                     mock.patch.object(identity,"sparse_visible_event_detail",return_value=None), \
                     mock.patch.object(official.pairs,"_visible_artist_genres_from_this_event",return_value=None), \
                     mock.patch.object(identity,"visible_named_bill",return_value=None):
                    result, report = pipeline.build(
                        registry(), BASE, before, TODAY, limit=1, fetch=fixture.fake_fetch())
                self.assertEqual(result,before)
                self.assertEqual(report["structuredEventDiagnostics"],{code:1},report)
                self.assertEqual(report["candidateChecks"][0]["structuredEventDiagnostics"],[code])
                self.assertNotIn("PRIVATE UNTRUSTED PLACE",str(report))

    def test_missing_place_name_recovered_only_from_exact_bound_event_address(self):
        venue = next(v for v in BASE["venues"] if v["id"] == fixture.VENUE_ID)
        before = {"schema": publisher.SCHEMA, "approvals": []}
        with tempfile.TemporaryDirectory() as directory:
            sources = Path(directory) / "sources.json"
            source = {"kind": "official_venue_agenda_candidate",
                      "name": venue["name"], "city": venue["city"],
                      "url": "https://nouveau-domaine-independant.fr/"}
            def write(rows):
                sources.write_text(json.dumps({
                    "schema": "grossesondes.concert.sourcelist.v1",
                    "venues": rows}), encoding="utf-8")
            write([source])
            def only_official(body):
                def fetch(url, cache):
                    self.assertEqual(url, URL)
                    return body
                return fetch
            with mock.patch.object(pipeline.official_source, "SOURCES", sources), \
                 mock.patch.object(identity.official_source, "SOURCES", sources):
                body = fixture.page(URL, venue_name=None)
                fetch = only_official(body)
                proposals, report = pipeline.build(registry(), BASE, before, TODAY,
                                                   fetch=fetch)
                self.assertEqual(len(proposals["approvals"]), 1, report)
                signed = proposals["approvals"][0]
                self.assertEqual(signed["officialEvidence"][0]["proofType"],
                                 identity.OFFICIAL_SOURCE_PROFILE)
                with mock.patch.object(identity, "safe_fetch", side_effect=fetch):
                    merged, outcome = publisher.merge(BASE, BASE, proposals, TODAY)
                self.assertEqual(outcome["newEvents"], 1, outcome["held"])
                self.assertEqual(outcome["newVenues"], 0)
                self.assertEqual(merged["venues"], BASE["venues"])
                node = identity.individual_event_nodes(body, accept_generic=True)[0]
                corrected = identity.complete_missing_official_place_name(
                    node, [node], URL, venue)
                self.assertEqual(corrected["location"]["name"], venue["name"])
                self.assertIsNone(node["location"]["name"])
                self.assertEqual(corrected["performer"], node["performer"])
                self.assertEqual(corrected["genre"], node["genre"])
                for wrong in (
                    fixture.page(URL, venue_name="Autre salle"),
                    fixture.page(URL, venue_name=None, postal="75001"),
                    fixture.page(URL, venue_name=None, country="BE"),
                    body.replace(json.dumps(venue["address"]), json.dumps("12 rue Fausse")),
                ):
                    result, _report = pipeline.build(registry(), BASE, before, TODAY,
                                                      fetch=only_official(wrong))
                    self.assertEqual(result, before)
                    with self.assertRaises(ValueError):
                        identity.validate(signed, {v["id"]: v for v in BASE["venues"]},
                                          {a["id"]: a for a in BASE["artists"]},
                                          TODAY, fetch=only_official(wrong))
                write([source, dict(source, name="Autre salle")])
                self.assertIs(identity.complete_missing_official_place_name(
                    node, [node], URL, venue), node)
                result, _ = pipeline.build(registry(), BASE, before, TODAY, fetch=fetch)
                self.assertEqual(result, before)

    def test_missing_single_artist_recovered_from_named_opening_assertion(self):
        name = fixture.NAMES[0]
        body = fixture.page(URL, names=[name], genres=False)
        body = body.replace(json.dumps(
            [{"@type": "MusicGroup", "name": name}]), "null")
        introduction = name + " est un groupe français de nu metal formé en 1997"
        visible = ("<h1>" + name + "</h1><p>" + introduction
                   + ", connu pour son énergie.</p>"
                   "<h2>Vous devriez aimer…</h2><p>Autre artiste</p>")
        body = body.replace("<h1>Nouvel événement</h1>", visible)
        before = {"schema": publisher.SCHEMA, "approvals": []}
        fetch = fixture.fake_fetch({"primary": body})
        proposals, report = pipeline.build(registry(), BASE, before, TODAY,
                                           limit=1, fetch=fetch)
        self.assertEqual(len(proposals["approvals"]), 1, report)
        signed = proposals["approvals"][0]
        self.assertEqual(signed["officialEvidence"][0]["officialArtistNames"], [name])
        self.assertEqual(signed["officialEvidence"][0]["officialGenreLabels"], ["Nu Metal"])
        venues = {v["id"]: v for v in BASE["venues"]}
        artists = {a["id"]: a for a in BASE["artists"]}
        self.assertTrue(identity.validate(signed, venues, artists, TODAY, fetch=fetch))
        with mock.patch.object(identity, "safe_fetch", side_effect=fetch):
            merged, outcome = publisher.merge(BASE, BASE, proposals, TODAY)
        self.assertEqual(outcome["newEvents"], 1, outcome["held"])
        self.assertEqual(merged["events"][-1]["artistIds"], [fixture.IDS[0]])
        for wrong in (
                body.replace(introduction, name + " est influencé par le nu metal"),
                body.replace(introduction, "Autre artiste est un groupe de nu metal"),
                body.replace(introduction, name + " n'est pas un groupe de nu metal"),
                body.replace("<p>" + introduction, "<p hidden>" + introduction),
                body.replace("<h2>Vous devriez aimer", "<h2>Première partie : Autre groupe</h2><h2>Vous devriez aimer"),
                body.replace("<h1>" + name, "<h1>Autre concert"),
                body.replace('"performer": null', '"performer": [{"@type": "MusicGroup", "name": "Autre artiste"}]'),
                body.replace('2027-03-05T20:00', '2027-03-06T20:00'),
                body.replace('"name": "Le Bikini"', '"name": "Autre salle"'),
                body.replace('"eventStatus": ""', '"eventStatus": "EventCancelled"'),
        ):
            with self.subTest(wrong=wrong[:200]):
                bad_fetch = fixture.fake_fetch({"primary": wrong})
                result, _ = pipeline.build(registry(), BASE, before, TODAY,
                                           limit=1, fetch=bad_fetch)
                self.assertEqual(result, before)
                with self.assertRaises(ValueError):
                    identity.validate(signed, venues, artists, TODAY, fetch=bad_fetch)

    def test_named_compound_style_credits_replayed_by_real_publisher(self):
        from automation.concerts import official_html_evidence as visible
        names = fixture.NAMES[:3]
        styles = ["Symphonic Death Metal", "Symphonic Black Metal", "Black/Speed Metal"]
        origins = ["Grèce", "Norvège", "Écosse"]
        title = " + ".join(names)
        credits = [
            "<strong>" + name + "</strong> - " + origin + " - " + style
            for name, origin, style in zip(names, origins, styles)]
        html = ("<h1>" + title + "</h1><p>Présentation du concert.<br/><br/>"
                + credits[0] + "</p><p>Biographie du premier groupe.</p><p>"
                + credits[1] + "</p><p>Biographie du deuxième groupe.</p><p>"
                + credits[2] + "</p><p>Biographie du troisième groupe.</p>"
                "<h2>Nous vous recommandons également…</h2>"
                "<p><strong>Autre artiste</strong> - France - Punk</p>")
        people = visible.inline_artist_credits(html, title)
        self.assertIsNotNone(people)
        self.assertEqual([p["name"] for p in people], names)
        self.assertEqual([p["genre"] for p in people], styles)
        raw = fixture.page(URL, names=names, genres=False)
        raw = raw.replace(json.dumps(
            [{"@type": "MusicGroup", "name": n} for n in names]), "[]")
        body = raw.replace("<h1>Nouvel événement</h1>", html)
        before = {"schema": publisher.SCHEMA, "approvals": []}
        fetch = fixture.fake_fetch({"primary": body})
        proposals, report = pipeline.build(registry(), BASE, before, TODAY,
                                           limit=1, fetch=fetch)
        self.assertEqual(len(proposals["approvals"]), 1, report)
        signed = proposals["approvals"][0]
        self.assertEqual(signed["officialEvidence"][0]["officialArtistNames"], names)
        self.assertEqual(signed["officialEvidence"][0]["officialGenreLabels"], styles)
        with mock.patch.object(identity, "safe_fetch", side_effect=fetch):
            merged, outcome = publisher.merge(BASE, BASE, proposals, TODAY)
        self.assertEqual(outcome["newEvents"], 1, outcome["held"])
        self.assertEqual(merged["events"][-1]["artistIds"], fixture.IDS[:3])
        for bad in (
                body.replace(styles[0], "Influenced by Symphonic Death Metal"),
                body.replace(styles[2], "Not Black/Speed Metal"),
                body.replace(credits[1], "<strong>Autre artiste</strong> - France - Punk"),
                body.replace(credits[2], ""),
                body.replace(credits[1], "<span hidden>" + credits[1] + "</span>"),
        ):
            with self.subTest(bad=bad[:100]):
                result, _ = pipeline.build(
                    registry(), BASE, before, TODAY, limit=1,
                    fetch=fixture.fake_fetch({"primary": bad}))
                self.assertEqual(result, before)
                with self.assertRaises(ValueError):
                    identity.validate(signed, {v["id"]: v for v in BASE["venues"]},
                                      {a["id"]: a for a in BASE["artists"]},
                                      TODAY, fetch=fixture.fake_fetch({"primary": bad}))

    def test_missing_place_completed_by_dated_visible_room_credit_and_footer(self):
        venue = next(v for v in BASE["venues"] if v["id"] == fixture.VENUE_ID)
        before = {"schema": publisher.SCHEMA, "approvals": []}
        name = fixture.NAMES[0]
        node = identity.individual_event_nodes(
            fixture.page(URL, names=[name]), accept_generic=True)[0]
        node["location"] = {"@type": "Place", "address": {"@type": "PostalAddress"}}
        paragraph = name + " revient pour un concert à Le Bikini le 5 mars 2027."
        def page(raw, statement=paragraph, footer=True):
            address = ("<footer><p>" + html.escape(venue["address"]) + ", "
                       + venue["postalCode"] + " " + venue["city"] + "</p></footer>")
            return ("<html><body><main><h1>" + name + "</h1><p>" + statement
                    + "</p></main><script type='application/ld+json'>"
                    + json.dumps(raw) + "</script>" + (address if footer else "")
                    + "</body></html>")
        with tempfile.TemporaryDirectory() as directory:
            sources = Path(directory) / "sources.json"
            source = {"kind": "official_venue_agenda_candidate",
                      "name": venue["name"], "city": venue["city"],
                      "url": "https://nouveau-domaine-independant.fr/"}
            sources.write_text(json.dumps({
                "schema": "grossesondes.concert.sourcelist.v1",
                "venues": [source]}), encoding="utf-8")
            def only_official(body):
                def fetch(url, cache):
                    self.assertEqual(url, URL)
                    return body
                return fetch
            with mock.patch.object(pipeline.official_source, "SOURCES", sources), \
                 mock.patch.object(identity.official_source, "SOURCES", sources):
                body = page(node)
                proposals, report = pipeline.build(
                    registry(), BASE, before, TODAY, limit=1, fetch=only_official(body))
                self.assertEqual(len(proposals["approvals"]), 1, report)
                signed = proposals["approvals"][0]
                self.assertNotIn("name", node["location"])
                with mock.patch.object(identity, "safe_fetch", side_effect=only_official(body)):
                    merged, outcome = publisher.merge(BASE, BASE, proposals, TODAY)
                self.assertEqual(outcome["newEvents"], 1, outcome["held"])
                self.assertEqual(merged["venues"], BASE["venues"])
                # Ticket and social controls contain SVG icons inside spans.
                # Their paths and accessible labels are not concert evidence.
                icon = ('<div><a><span><svg viewBox="0 0 24 24">'
                        '<title>Ticket</title><g><path d="M0 0"/></g>'
                        '</svg></span><span>Réserver</span></a></div>')
                decorated = body.replace("</h1>", "</h1>" + icon, 1)
                decorated_proposals, decorated_report = pipeline.build(
                    registry(), BASE, before, TODAY, limit=1,
                    fetch=only_official(decorated))
                self.assertEqual(len(decorated_proposals["approvals"]), 1,
                                 decorated_report)
                self.assertTrue(identity.validate(
                    signed, {v["id"]: v for v in BASE["venues"]},
                    {a["id"]: a for a in BASE["artists"]},
                    TODAY, fetch=only_official(decorated)))
                for bad_icon in (icon.replace("<title>Ticket</title>",
                                             "<text>Autre salle</text>"),
                                 icon.replace("<title>Ticket</title>",
                                             "<foreignObject>Autre salle</foreignObject>")):
                    rejected, _ = pipeline.build(
                        registry(), BASE, before, TODAY, limit=1,
                        fetch=only_official(body.replace("</h1>", "</h1>" + bad_icon, 1)))
                    self.assertEqual(rejected, before)
                # A linked practical page completes only the postal proof.
                # The existing practical reader accepts standard postal
                # streets, not arbitrary comma-separated campus qualifiers.
                # Exercise this contract with an isolated synthetic address;
                # the original public venue and all legacy tests stay intact.
                linked_base = copy.deepcopy(BASE)
                linked_venue = next(v for v in linked_base["venues"]
                                    if v["id"] == fixture.VENUE_ID)
                linked_venue["address"] = "19 rue des Jardins"
                practical_url = "https://nouveau-domaine-independant.fr/infos-pratiques/"
                link = '<nav><a href="/infos-pratiques/">Infos pratiques</a></nav>'
                linked = page(node, footer=False).replace("</body>", link + "</body>")
                practical = ("<h1>Infos pratiques</h1><h2>" + venue["name"]
                             + "</h2><p>" + html.escape(linked_venue["address"]) + ", "
                             + venue["postalCode"] + " " + venue["city"] + "</p>")
                calls = []
                def linked_fetch(event_body, practical_body):
                    def fetch(url, cache):
                        calls.append(url)
                        self.assertIn(url, {URL, practical_url})
                        return event_body if url == URL else practical_body
                    return fetch
                proposals, report = pipeline.build(
                    registry(), linked_base, before, TODAY, limit=1,
                    fetch=linked_fetch(linked, practical))
                self.assertEqual(len(proposals["approvals"]), 1, report)
                self.assertIn(practical_url, calls)
                with mock.patch.object(identity, "safe_fetch",
                                       side_effect=linked_fetch(linked, practical)):
                    merged, outcome = publisher.merge(linked_base, linked_base, proposals, TODAY)
                self.assertEqual(outcome["newEvents"], 1, outcome["held"])
                self.assertEqual(merged["venues"], linked_base["venues"])
                for bad_body, bad_page in (
                        (linked, practical.replace(linked_venue["address"], "12 rue Autre")),
                        (linked, practical.replace(venue["city"], "Paris")),
                        (linked, practical.replace(venue["name"], "Autre salle")),
                        (linked.replace(link, link.replace("/infos-pratiques/",
                            "https://elsewhere.invalid/infos-pratiques/")), practical),
                        (linked.replace(link, link + link.replace("/infos-pratiques/",
                            "/acces/")), practical),
                        (linked.replace(paragraph, paragraph.replace("5 mars", "6 mars")), practical),
                        (linked.replace("</body>", "<footer><p>12 rue Autre 75001 Paris</p></footer></body>"), practical)):
                    result, _ = pipeline.build(
                        registry(), linked_base, before, TODAY, limit=1,
                        fetch=linked_fetch(bad_body, bad_page))
                    self.assertEqual(result, before)
                    with self.assertRaises(ValueError):
                        identity.validate(signed, {v["id"]: v for v in linked_base["venues"]},
                                          {a["id"]: a for a in linked_base["artists"]},
                                          TODAY, fetch=linked_fetch(bad_body, bad_page))
                empty = dict(node, location={})
                self.assertEqual(empty.get("url"), URL)
                empty_body = page(empty)
                empty_proposals, empty_report = pipeline.build(
                    registry(), BASE, before, TODAY, limit=1, fetch=only_official(empty_body))
                self.assertEqual(len(empty_proposals["approvals"]), 1, empty_report)
                self.assertEqual(empty["location"], {})
                with mock.patch.object(identity, "safe_fetch", side_effect=only_official(empty_body)):
                    empty_merged, empty_outcome = publisher.merge(BASE, BASE, empty_proposals, TODAY)
                self.assertEqual(empty_outcome["newEvents"], 1, empty_outcome["held"])
                self.assertEqual(empty_merged["venues"], BASE["venues"])
                for bad in (
                        page(dict(empty, url=None)),
                        page(dict(empty, location={"@type": "Organization"})),
                        page(empty, footer=False),
                        page(empty, paragraph.replace("Le Bikini", "Autre salle")),
                        page(node, name + " revient en concert."),
                        page(node, paragraph.replace("Le Bikini", "Autre salle")),
                        page(node, paragraph.replace("5 mars", "6 mars")),
                        page(node, paragraph, footer=False),
                        page(node, "</p><h2>À voir aussi</h2><p>" + paragraph),
                        page(dict(node, location={"@type": "Place", "name": "Autre salle"})),
                        page(dict(node, location={"@type": "Place", "address": {
                            "postalCode": "75001"}})),
                        page(dict(node, location={"@type": "Place", "address": {
                            "addressCountry": "BE"}})),
                ):
                    result, _ = pipeline.build(
                        registry(), BASE, before, TODAY, limit=1, fetch=only_official(bad))
                    self.assertEqual(result, before)
                    with self.assertRaises(ValueError):
                        identity.validate(signed, {v["id"]: v for v in BASE["venues"]},
                                          {a["id"]: a for a in BASE["artists"]},
                                          TODAY, fetch=only_official(bad))
                sources.write_text(json.dumps({
                    "schema": "grossesondes.concert.sourcelist.v1",
                    "venues": [source, dict(source, name="Autre salle")]}), encoding="utf-8")
                result, _ = pipeline.build(
                    registry(), BASE, before, TODAY, limit=1, fetch=only_official(body))
                self.assertEqual(result, before)

    def test_explicit_headliner_and_support_fields_publish_complete_bill(self):
        names = fixture.NAMES[:2]
        raw = fixture.page(URL, names=[names[0]], genres=False)
        raw = raw.replace(json.dumps(
            [{"@type": "MusicGroup", "name": names[0]}]), "null")
        visible = ("<ul><li>Concert</li><li>Ska Punk</li></ul>"
                   "<h1>" + names[0] + "</h1><p>5 mars 2027</p>"
                   "<section><p>Artiste</p><p>" + names[0] + "</p></section>"
                   "<section><p>Première partie</p><p>" + names[1] + "</p></section>"
                   "<h2>À voir aussi</h2><p>Première partie</p><p>Autre artiste</p>")
        body = raw.replace("<h1>Nouvel événement</h1>", visible)
        before = {"schema": publisher.SCHEMA, "approvals": []}
        fetch = fixture.fake_fetch({"primary": body})
        proposals, report = pipeline.build(registry(), BASE, before, TODAY,
                                           limit=1, fetch=fetch)
        self.assertEqual(len(proposals["approvals"]), 1, report)
        signed = proposals["approvals"][0]
        self.assertEqual(signed["officialEvidence"][0]["officialArtistNames"], names)
        self.assertEqual(signed["officialEvidence"][0]["officialGenreLabels"], ["Ska Punk"])
        node = identity.individual_event_nodes(body, accept_generic=True)[0]
        recovered = identity.canonical_labelled_support_bill(
            node, [node], body, URL, "2027-03-05")
        self.assertEqual(recovered["genre"], ["Ska Punk"])
        self.assertTrue(all("genre" not in p for p in recovered["performer"]))
        self.assertIsNone(node["performer"])
        with mock.patch.object(identity, "safe_fetch", side_effect=fetch):
            merged, outcome = publisher.merge(BASE, BASE, proposals, TODAY)
        self.assertEqual(outcome["newEvents"], 1, outcome["held"])
        self.assertEqual(merged["events"][-1]["artistIds"], fixture.IDS[:2])
        icon = ('<div><a><span><svg><title>Social</title>'
                '<path d="M0 0"/></svg></span><span>Instagram</span></a></div>')
        decorated = body.replace("<section><p>Artiste", icon + "<section><p>Artiste", 1)
        decorated_fetch = fixture.fake_fetch({"primary": decorated})
        decorated_proposals, decorated_report = pipeline.build(
            registry(), BASE, before, TODAY, limit=1, fetch=decorated_fetch)
        self.assertEqual(len(decorated_proposals["approvals"]), 1, decorated_report)
        self.assertEqual(decorated_proposals["approvals"][0]["event"]["artistIds"],
                         fixture.IDS[:2])
        with mock.patch.object(identity, "safe_fetch", side_effect=decorated_fetch):
            _, outcome = publisher.merge(BASE, BASE, decorated_proposals, TODAY)
        self.assertEqual(outcome["newEvents"], 1, outcome["held"])
        for bad in (
                decorated.replace("<title>Social</title>", "<text>Other Act</text>"),
                decorated.replace("<p>" + names[1] + "</p>",
                                  "<p>" + names[1] + "<svg><text>Other Act</text></svg></p>"),
                body.replace("5 mars 2027", "6 mars 2027"),
                body.replace("<p>Artiste</p>", "<p>Organisateur</p>"),
                body.replace("<p>" + names[1] + "</p>", "<p>À confirmer</p>"),
                body.replace("<p>" + names[1] + "</p>", "<p hidden>" + names[1] + "</p>"),
                body.replace("<section><p>Première partie", "<h2>À voir aussi</h2><section><p>Première partie", 1),
                body.replace("<p>Artiste</p><p>" + names[0], "<p>Artiste</p><p>Autre groupe"),
                body.replace('"performer": null', '"performer": [{"@type": "MusicGroup", "name": "Autre artiste"}]'),
        ):
            with self.subTest(bad=bad[:100]):
                bad_node = identity.individual_event_nodes(bad, accept_generic=True)[0]
                self.assertIs(identity.canonical_labelled_support_bill(
                    bad_node, [bad_node], bad, URL, "2027-03-05"), bad_node)
                result, _ = pipeline.build(registry(), BASE, before, TODAY,
                                           limit=1, fetch=fixture.fake_fetch({"primary": bad}))
                self.assertEqual(result, before)

    def test_retype_complete_named_visible_bill_and_preserve_genre(self):
        names = fixture.NAMES[:3]
        credits = "<br/>".join("<strong>" + name + "</strong> - France - " + style
                                for name, style in zip(names, ["Black Metal", "Jazz", "Punk"]))
        body = fixture.page(URL, names=names, genres=False)
        node = identity.individual_event_nodes(body, accept_generic=True)[0]
        original = node["performer"]
        declared = [{"@type": "Organization", "name": names[0]},
                    {"name": names[1], "genre": "Jazz"}, names[2]]
        before = {"schema": publisher.SCHEMA, "approvals": []}
        def document(bill, text=credits):
            return (body.replace(json.dumps(original), json.dumps(bill))
                    .replace("<h1>Nouvel événement</h1>",
                             "<h1>" + " + ".join(names) + "</h1><p>" + text + "</p>"))
        actual = document(declared)
        fetch = fixture.fake_fetch({"primary": actual})
        proposals, report = pipeline.build(registry(), BASE, before, TODAY,
                                           limit=1, fetch=fetch)
        self.assertEqual(len(proposals["approvals"]), 1, report)
        signed = proposals["approvals"][0]
        self.assertEqual(signed["officialEvidence"][0]["officialArtistNames"], names)
        self.assertEqual(signed["officialEvidence"][0]["officialGenreLabels"],
                         ["Black Metal", "Jazz", "Punk"])
        raw = identity.individual_event_nodes(actual, accept_generic=True)[0]
        reconstructed = identity.complete_untyped_structured_bill(
            raw, [raw], actual, URL, "2027-03-05")
        self.assertEqual(raw["performer"], declared)
        self.assertEqual(reconstructed["performer"][1]["genre"], "Jazz")
        with mock.patch.object(identity, "safe_fetch", side_effect=fetch):
            merged, outcome = publisher.merge(BASE, BASE, proposals, TODAY)
        self.assertEqual(outcome["newEvents"], 1, outcome["held"])
        self.assertEqual(merged["events"][-1]["artistIds"], fixture.IDS[:3])
        for bad in (
                document([declared[0], declared[1], "Autre artiste"]),
                document([declared[0], declared[1], names[0]]),
                document([{"@type": "Place", "name": names[0]}, *declared[1:]]),
                document([{"@id": "#missing"}, *declared[1:]]),
                document(declared, credits.replace("Black Metal", "Influenced by Black Metal")),
                document(declared, "<span hidden>" + credits + "</span>"),
                document(declared, "</p><h2>À voir aussi</h2><p>" + credits),
        ):
            with self.subTest(bad=bad[-200:]):
                result, _ = pipeline.build(
                    registry(), BASE, before, TODAY, limit=1,
                    fetch=fixture.fake_fetch({"primary": bad}))
                self.assertEqual(result, before)
                with self.assertRaises(ValueError):
                    identity.validate(signed, {v["id"]: v for v in BASE["venues"]},
                                      {a["id"]: a for a in BASE["artists"]},
                                      TODAY, fetch=fixture.fake_fetch({"primary": bad}))

    def test_list_member_diagnostics_report_shapes_without_source_values(self):
        venue = next(v for v in BASE["venues"] if v["id"] == fixture.VENUE_ID)
        before = {"schema": publisher.SCHEMA, "approvals": []}
        node = identity.individual_event_nodes(fixture.page(URL), accept_generic=True)[0]
        altered = dict(node, performer=[
            "PRIVATE SOURCE NAME",
            {"name": "PRIVATE SOURCE NAME"},
            {"@type": "Organization", "name": "PRIVATE SOURCE NAME"},
            {"@type": "Place", "name": "PRIVATE PLACE"},
            {"@type": "MusicGroup"}, 17,
            {"@type": "Person", "name": "TBA"},
        ])
        with mock.patch.object(identity, "individual_event_nodes", return_value=[altered]), \
             mock.patch.object(identity, "sparse_visible_event_detail", return_value=None):
            result, report = pipeline.build(
                registry(), BASE, before, TODAY, limit=1, fetch=fixture.fake_fetch())
        expected = {"bill_list_unusable", "bill_member_text", "bill_member_non_object",
                    "bill_member_type_missing", "bill_member_organization",
                    "bill_member_nonmusical_type", "bill_member_name_missing",
                    "bill_member_duplicate_name", "bill_member_placeholder"}
        self.assertEqual(result, before)
        self.assertEqual(set(report["structuredEventDiagnostics"]), expected)
        self.assertEqual(set(report["candidateChecks"][0]["structuredEventDiagnostics"]),
                         expected)
        self.assertNotIn("PRIVATE SOURCE NAME", str(report))
        self.assertNotIn("PRIVATE PLACE", str(report))

    def test_one_first_party_venue_site_alone_publishes_eight_unknown_artists(self):
        # One officially identified room programme is sufficient: no OSM
        # website recheck, no second show page, no artist/domain allowlist.
        # The source file is an ordinary venue discovery record, here created
        # dynamically; neither approval nor publisher may trust the lead.
        with tempfile.TemporaryDirectory() as directory:
            sources = Path(directory) / "sources.json"
            sources.write_text(json.dumps({
                "schema": "grossesondes.concert.sourcelist.v1",
                "venues": [{
                    "kind": "official_venue_agenda_candidate",
                    "name": "Le Bikini", "city": "Ramonville-Saint-Agne",
                    "url": "https://nouveau-domaine-independant.fr/"
                }]
            }), encoding="utf-8")
            original = fixture.fake_fetch()
            seen = []
            def first_party_only(url, cache):
                seen.append(url)
                if url != URL:
                    self.fail("One source means no OSM or second concert request")
                return original(url, cache)
            with mock.patch.object(pipeline.official_source, "SOURCES", sources), \
                 mock.patch.object(identity.official_source, "SOURCES", sources), \
                 mock.patch.object(identity, "safe_fetch", side_effect=first_party_only):
                proposals, report = pipeline.build(
                    registry(), BASE,
                    {"schema": publisher.SCHEMA, "approvals": []},
                    TODAY, slot=0, limit=8, fetch=first_party_only)
                self.assertEqual(report["stateCounts"],
                                 {"independently_verified_proposal": 1},
                                 report)
                self.assertEqual(len(proposals["approvals"]), 1)
                approved = proposals["approvals"][0]
                self.assertEqual(
                    approved["officialEvidence"][0]["proofType"],
                    identity.OFFICIAL_SOURCE_PROFILE)
                self.assertEqual(
                    approved["officialEvidence"][0]["officialVenueSourceUrl"],
                    "https://nouveau-domaine-independant.fr/")
                self.assertEqual(len(approved["newArtists"]), 8)
                from automation.concerts import approval_preflight
                signed = approval_preflight.check_append_only(
                    {"schema": publisher.SCHEMA, "approvals": []},
                    proposals, TODAY)
                self.assertEqual(len(signed), 1)
                merged, outcome = publisher.merge(
                    BASE, BASE, proposals, TODAY)
                self.assertEqual(outcome["newEvents"], 1, outcome["held"])
                self.assertEqual(outcome["newArtists"], 8)
                self.assertEqual(outcome["newVenues"], 0)
                self.assertEqual(merged["events"][-1]["officialUrl"], URL)
            self.assertTrue(seen)
            self.assertEqual(set(seen), {URL})

    def test_registered_official_site_works_with_approximate_old_geolocation(self):
        # The already-published venue may still have approximate map
        # coordinates and an incomplete historical street address. This is
        # NOT grounds to reject its separately registered official origin.
        # The Publisher still independently verifies the exact event.
        catalogue = copy.deepcopy(BASE)
        site = next(v for v in catalogue["venues"]
                    if v["id"] == fixture.VENUE_ID)
        site["geoSource"] = "Géolocalisation indicative par commune"
        site["address"] = ""
        site["postalCode"] = ""
        with tempfile.TemporaryDirectory() as directory:
            sources = Path(directory) / "sources.json"
            sources.write_text(json.dumps({
                "schema": "grossesondes.concert.sourcelist.v1",
                "venues": [{
                    "kind": "official_venue_agenda_candidate",
                    "name": "Le Bikini", "city": "Ramonville-Saint-Agne",
                    "url": "https://nouveau-domaine-independant.fr/"
                }]
            }), encoding="utf-8")
            with mock.patch.object(pipeline.official_source, "SOURCES", sources):
                eligible = pipeline.eligible(
                    registry(stable=1), catalogue, TODAY)
                self.assertEqual(len(eligible), 1)
                self.assertEqual(eligible[0][2], fixture.VENUE_ID)
                self.assertEqual(eligible[0][0], URL)

    def test_official_concert_can_publish_before_incomplete_venue_pin_is_corrected(self):
        catalogue = copy.deepcopy(BASE)
        site = next(v for v in catalogue["venues"] if v["id"] == fixture.VENUE_ID)
        site.update(address="Adresse exacte à vérifier", postalCode="À vérifier",
                    geoPrecision="centre de commune (position indicative, pas la salle)",
                    geoSource="Géolocalisation indicative par commune")
        old_site = copy.deepcopy(site)
        with tempfile.TemporaryDirectory() as directory:
            sources = Path(directory) / "sources.json"
            sources.write_text(json.dumps({
                "schema": "grossesondes.concert.sourcelist.v1",
                "venues": [{"kind": "official_venue_agenda_candidate",
                            "name": site["name"], "city": site["city"],
                            "url": "https://nouveau-domaine-independant.fr/"}]
            }), encoding="utf-8")
            # Exercise a complete, unnumbered postal street, as used by
            # venues with a municipal pin. The Bikini fixture's additional
            # business-park suffix is intentionally outside this strict route.
            def official_page(**kwargs):
                return fixture.page(URL, **kwargs).replace(
                    json.dumps(next(v for v in BASE["venues"]
                                    if v["id"] == fixture.VENUE_ID)["address"]),
                    json.dumps("Allée François Mitterrand"))
            original = official_page()
            def only_official(body):
                def fetch(url, cache):
                    self.assertEqual(url, URL)
                    return body
                return fetch
            with mock.patch.object(pipeline.official_source, "SOURCES", sources), \
                 mock.patch.object(identity.official_source, "SOURCES", sources):
                proposals, report = pipeline.build(
                    registry(), catalogue, {"schema": publisher.SCHEMA, "approvals": []},
                    TODAY, fetch=only_official(original))
                self.assertEqual(len(proposals["approvals"]), 1, report)
                signed = proposals["approvals"][0]
                self.assertEqual(signed["officialEvidence"][0]["proofType"],
                                 identity.OFFICIAL_SOURCE_PROFILE)
                venues = {v["id"]: v for v in catalogue["venues"]}
                artists = {a["id"]: a for a in catalogue["artists"]}
                with mock.patch.object(identity, "safe_fetch", side_effect=only_official(original)):
                    merged, counts = publisher.merge(catalogue, catalogue, proposals, TODAY)
                    self.assertEqual(counts["newEvents"], 1, counts)
                    self.assertEqual(next(v for v in merged["venues"] if v["id"] == site["id"]), old_site)
                self.assertEqual(site, old_site)
                for body in (
                    official_page(city="Paris"),
                    official_page(country="BE"),
                    official_page(postal="75000"),
                    official_page(postal="À vérifier"),
                    official_page(venue_name="Other Room"),
                    official_page(date="2027-03-06"),
                    official_page(status="EventCancelled"),
                    official_page(genres=False),
                    original.replace('"url": "' + URL + '"', '"url": null'),
                    fixture.page(URL),  # compound street/park address stays held
                    original.replace(json.dumps("Allée François Mitterrand"),
                                     json.dumps("Adresse exacte à vérifier")),
                ):
                    with self.subTest(body=body[:160]), self.assertRaises(ValueError):
                        identity.validate(signed, venues, artists, TODAY, fetch=only_official(body))
                for changed in (
                    dict(site, address="19 rue Autre"),
                    dict(site, postalCode="31999"),
                    dict(site, geoPrecision="named-site-point"),
                ):
                    with self.subTest(changed=changed), self.assertRaises(ValueError):
                        identity.validate(signed, {**venues, site["id"]: changed},
                                          artists, TODAY, fetch=only_official(original))

    def test_unknown_site_does_not_bypass_geography_via_candidate_claim(self):
        catalogue = copy.deepcopy(BASE)
        site = next(v for v in catalogue["venues"]
                    if v["id"] == fixture.VENUE_ID)
        site["geoSource"] = "Géolocalisation indicative par commune"
        site["address"] = ""
        site["postalCode"] = ""
        different = "https://unregistered-venue.fr/2027/03/05/metal-event/"
        with tempfile.TemporaryDirectory() as directory:
            sources = Path(directory) / "sources.json"
            sources.write_text(json.dumps({
                "schema": "grossesondes.concert.sourcelist.v1",
                "venues": [{
                    "kind": "official_venue_agenda_candidate",
                    "name": "Le Bikini", "city": "Ramonville-Saint-Agne",
                    "url": "https://nouveau-domaine-independant.fr/"
                }]
            }), encoding="utf-8")
            with mock.patch.object(pipeline.official_source, "SOURCES", sources):
                diagnostic = {}
                from collections import Counter
                reasons = Counter()
                self.assertEqual(
                    pipeline.eligible(registry(stable=2, url=different),
                                      catalogue, TODAY, diagnostics=reasons),
                    [])
                self.assertEqual(reasons["no_unique_published_venue"], 1)

    def test_registered_venue_city_suffix_is_valid_publisher_source(self):
        # The public room may be known as "Le Forum" and its registered
        # official agenda as "Le Forum de Vauréal". This exact suffix
        # never changes its independently checked HTTPS origin.
        with tempfile.TemporaryDirectory() as directory:
            sources = Path(directory) / "sources.json"
            sources.write_text(json.dumps({
                "schema": "grossesondes.concert.sourcelist.v1",
                "venues": [{
                    "kind": "official_venue_agenda_candidate",
                    "name": "Le Bikini de Ramonville-Saint-Agne",
                    "city": "Ramonville-Saint-Agne",
                    "url": "https://nouveau-domaine-independant.fr/"
                }]
            }), encoding="utf-8")
            seen = []
            def first_party(url, cache):
                seen.append(url)
                self.assertEqual(url, URL)
                return fixture.fake_fetch()(url, cache)
            before = {"schema": publisher.SCHEMA, "approvals": []}
            with mock.patch.object(pipeline.official_source, "SOURCES", sources), \
                 mock.patch.object(identity.official_source, "SOURCES", sources), \
                 mock.patch.object(identity, "safe_fetch",
                                   side_effect=first_party):
                candidate = registry(stable=1)
                self.assertEqual(len(pipeline.eligible(
                    candidate, BASE, TODAY)), 1)
                proposals, outcome = pipeline.build(
                    candidate, BASE, before, TODAY, fetch=first_party)
                self.assertEqual(len(proposals["approvals"]), 1, outcome)
                self.assertEqual(
                    proposals["approvals"][0]["officialEvidence"][0]["proofType"],
                    identity.OFFICIAL_SOURCE_PROFILE)
                self.assertEqual(len(approval_preflight.check_append_only(
                    before, proposals, TODAY)), 1)
                published, stats = publisher.merge(
                    BASE, BASE, proposals, TODAY)
                self.assertEqual(stats["newEvents"], 1, stats["held"])
                self.assertEqual(published["events"][-1]["officialUrl"], URL)
            self.assertEqual(set(seen), {URL})

    def test_event_place_city_suffix_requires_exact_official_source_and_address(self):
        with tempfile.TemporaryDirectory() as directory:
            sources = Path(directory) / "sources.json"
            sources.write_text(json.dumps({
                "schema": "grossesondes.concert.sourcelist.v1",
                "venues": [{"kind": "official_venue_agenda_candidate",
                            "name": "Le Bikini", "city": "Ramonville-Saint-Agne",
                            "url": "https://nouveau-domaine-independant.fr/"}]
            }), encoding="utf-8")
            before = {"schema": publisher.SCHEMA, "approvals": []}
            def fetch_body(body):
                def fetch(url, cache):
                    self.assertEqual(url, URL)
                    return body
                return fetch
            with mock.patch.object(pipeline.official_source, "SOURCES", sources), \
                 mock.patch.object(identity.official_source, "SOURCES", sources):
                for name in ("Le Bikini - Ramonville-Saint-Agne",
                             "Le Bikini de Ramonville-Saint-Agne"):
                    body = fixture.page(URL, venue_name=name)
                    fetch = fetch_body(body)
                    proposals, report = pipeline.build(registry(), BASE, before, TODAY, fetch=fetch)
                    self.assertEqual(len(proposals["approvals"]), 1, report)
                    with mock.patch.object(identity, "safe_fetch", side_effect=fetch):
                        _, stats = publisher.merge(BASE, BASE, proposals, TODAY)
                    self.assertEqual(stats["newEvents"], 1, stats["held"])
                valid = fixture.page(URL, venue_name="Le Bikini - Ramonville-Saint-Agne")
                for bad in (
                    fixture.page(URL, venue_name="Le Bikini - Toulouse"),
                    fixture.page(URL, venue_name="Le Bikini Club - Ramonville-Saint-Agne"),
                    fixture.page(URL, venue_name="Le Bikini - Ramonville-Saint-Agne", postal="75001"),
                    fixture.page(URL, venue_name="Le Bikini - Ramonville-Saint-Agne", country="BE"),
                    fixture.page(URL, venue_name="Le Bikini - Ramonville-Saint-Agne", city="Toulouse"),
                    valid.replace('"url": "' + URL + '"', '"url": null'),
                    valid.replace(json.dumps(next(v for v in BASE["venues"]
                                     if v["id"] == fixture.VENUE_ID)["address"]),
                                  json.dumps("14 rue Autre")),
                ):
                    out, report = pipeline.build(registry(), BASE, before, TODAY, fetch=fetch_body(bad))
                    self.assertEqual(out, before, report)
                venue = next(v for v in BASE["venues"] if v["id"] == fixture.VENUE_ID)
                node = next(identity.discover.read_ld(valid))
                self.assertFalse(identity.official_place_city_suffix(
                    node, venue, "https://different.example/show"))

    def test_city_suffix_does_not_trust_nearby_name_or_foreign_host(self):
        venue = next(v for v in BASE["venues"] if v["id"] == fixture.VENUE_ID)
        source = {
            "kind": "official_venue_agenda_candidate",
            "name": "Le Bikini de Ramonville-Saint-Agne",
            "city": "Ramonville-Saint-Agne",
            "url": "https://nouveau-domaine-independant.fr/"
        }
        for name, city, url, allowed in (
                (source["name"], source["city"], URL, True),
                ("Le Bikini de Toulouse", source["city"], URL, False),
                (source["name"] + " Est", source["city"], URL, False),
                (source["name"], "Toulouse", URL, False),
                (source["name"], source["city"],
                 "https://forged-venue.fr/2027/03/05/metal/", False)):
            with tempfile.TemporaryDirectory() as directory:
                sources = Path(directory) / "sources.json"
                sources.write_text(json.dumps({
                    "schema": "grossesondes.concert.sourcelist.v1",
                    "venues": [dict(source, name=name, city=city)]
                }), encoding="utf-8")
                with self.subTest(name=name, city=city, url=url):
                    actual = pipeline.official_source.official_origin(
                        venue, url, sources_path=sources)
                    self.assertEqual(actual is not None, allowed)
        with tempfile.TemporaryDirectory() as directory:
            sources = Path(directory) / "sources.json"
            sources.write_text(json.dumps({
                "schema": "grossesondes.concert.sourcelist.v1",
                "venues": [source, source]
            }), encoding="utf-8")
            self.assertIsNone(pipeline.official_source.official_origin(
                venue, URL, sources_path=sources))

    def test_official_venue_source_is_not_a_lead_controlled_origin(self):
        with tempfile.TemporaryDirectory() as directory:
            source_file = Path(directory) / "sources.json"
            source_file.write_text(json.dumps({
                "schema": "grossesondes.concert.sourcelist.v1",
                "venues": [{
                    "kind": "official_venue_agenda_candidate",
                    "name": "Another Venue", "city": "Another City",
                    "url": "https://nouveau-domaine-independant.fr/"
                }]
            }), encoding="utf-8")
            calls = []
            def no_unowned_origin(url, cache):
                calls.append(url)
                raise ValueError("No verified official venue source")
            with mock.patch.object(pipeline.official_source, "SOURCES", source_file):
                proposed, report = pipeline.build(
                    registry(), BASE,
                    {"schema": publisher.SCHEMA, "approvals": []},
                    TODAY, slot=0, limit=8, fetch=no_unowned_origin)
                self.assertEqual(proposed["approvals"], [])
                self.assertEqual(report["stateCounts"],
                                 {"held_event_or_source_not_verified": 1})
                self.assertEqual(calls[0].startswith(
                    "https://api.openstreetmap.org"), True)

    def test_openagenda_one_public_event_is_enough_for_eight_unknown_artists(self):
        import json
        url = ("https://openagenda.com/fr/metal-tour/events/"
               "87654321-eight-unknown-metal-bands")
        venue = next(v for v in BASE["venues"]
                     if v["id"] == fixture.VENUE_ID)
        def body(*, title=None, day="2027-03-05", genre="Black Metal",
                 place="Le Bikini", status="EventScheduled",
                 advertised=None):
            bill = advertised or fixture.NAMES
            event = {
                "@context": "https://schema.org",
                "@type": "Event",
                "name": title or " + ".join(bill),
                "startDate": day + "T20:00:00+01:00",
                "eventStatus": "https://schema.org/" + status,
                "genre": genre,
                # A public OA Event often lists only the headliner, while
                # its own title explicitly names every opening act.
                "performer": [{"@type": "MusicGroup",
                               "name": fixture.NAMES[0]}],
                "location": {
                    "@type": "Place", "name": place,
                    "address": {
                        "streetAddress": venue["address"],
                        "addressLocality": venue["city"],
                        "postalCode": venue["postalCode"],
                        "addressCountry": "FR",
                    }
                },
            }
            return ('<html><main><h1>Un événement OpenAgenda</h1>'
                    '<script type="application/ld+json">' +
                    json.dumps(event, ensure_ascii=False) +
                    '</script></main></html>')
        observed = []
        def official_page_only(link, cache):
            observed.append(link)
            if link != url:
                self.fail("OpenAgenda same-source proof must not call OSM")
            return body()
        with mock.patch.object(identity, "safe_fetch",
                               side_effect=official_page_only):
            proposals, report = pipeline.build(
                registry(source="agenda_officiel_openagenda", url=url),
                BASE, {"schema": publisher.SCHEMA, "approvals": []},
                TODAY, slot=0, limit=8, fetch=official_page_only)
            self.assertEqual(report["stateCounts"],
                             {"independently_verified_proposal": 1}, report)
            self.assertEqual(
                proposals["approvals"][0]["officialEvidence"][0]["proofType"],
                identity.OPENAGENDA_PROFILE)
            self.assertEqual(len(proposals["approvals"][0]["newArtists"]), 8)
            from automation.concerts import approval_preflight
            self.assertEqual(len(approval_preflight.check_append_only(
                {"schema": publisher.SCHEMA, "approvals": []},
                proposals, TODAY)), 1)
            result, stats = publisher.merge(
                BASE, BASE, proposals, TODAY)
        self.assertEqual(stats["newEvents"], 1, stats["held"])
        self.assertEqual(stats["newArtists"], 8)
        self.assertEqual(result["events"][-1]["officialUrl"], url)
        self.assertEqual(set(observed), {url})

        for corrupt in (
            {"day": "2027-03-06"},
            {"genre": "Hardcore Techno"},
            {"status": "EventCancelled"},
            {"place": "Different Room"},
            {"advertised": ["Other Group", "Another Other Group"]},
        ):
            with self.subTest(corrupt=corrupt):
                def false_page(link, cache):
                    self.assertEqual(link, url)
                    return body(**corrupt)
                held, why = pipeline.build(
                    registry(source="agenda_officiel_openagenda", url=url),
                    BASE, {"schema": publisher.SCHEMA, "approvals": []},
                    TODAY, slot=0, limit=8, fetch=false_page)
                self.assertEqual(held["approvals"], [])
                self.assertEqual(why["stateCounts"],
                                 {"held_event_or_source_not_verified": 1})

    def test_unknown_artists_and_domain_publish_via_real_publisher(self):
        fetch = fixture.fake_fetch()
        reads = []
        def single_source(url, cache):
            self.assertNotEqual(url, fixture.WITNESS)
            reads.append(url)
            return fetch(url, cache)
        proposals, report = pipeline.build(
            registry(), BASE,
            {"schema": publisher.SCHEMA, "approvals": []},
            TODAY, slot=0, limit=8, fetch=single_source)
        self.assertEqual(report["eligibleQueue"], 1)
        self.assertEqual(report["examined"], 1)
        self.assertEqual(report["stateCounts"],
                         {"independently_verified_proposal": 1})
        self.assertFalse(report["publicationAllowed"])
        self.assertFalse(report["privateApprovalApplied"])
        self.assertEqual(report["eligibilityRejections"], {})
        self.assertEqual(report["candidateChecks"][0]["candidateId"],
                         "new-unique")
        self.assertEqual(report["candidateChecks"][0]["state"],
                         "independently_verified_proposal")
        self.assertEqual(len(proposals["approvals"]), 1)
        app = proposals["approvals"][0]
        self.assertEqual(app["officialEvidence"][0]["proofType"],
                         identity.OSM_SINGLE_PROFILE)
        self.assertNotIn("corroboratingEventUrl", app["officialEvidence"][0])
        self.assertEqual(len(app["newArtists"]), 8)
        with mock.patch.object(identity, "safe_fetch",
                               side_effect=single_source):
            accepted = approval_preflight.check_append_only(
                {"schema": publisher.SCHEMA, "approvals": []},
                proposals, TODAY)
            self.assertEqual(len(accepted), 1)
            merged, stats = publisher.merge(BASE, BASE, proposals, TODAY)
        self.assertEqual(stats["newEvents"], 1)
        self.assertEqual(stats["newArtists"], 8)
        self.assertEqual(stats["newVenues"], 0)
        self.assertEqual(merged["events"][-1]["officialUrl"], URL)
        self.assertIn(URL, reads)
        self.assertTrue(any("api.openstreetmap.org" in x for x in reads))
        self.assertNotIn(fixture.WITNESS, reads)
        with mock.patch.object(identity, "safe_fetch",
                               side_effect=AssertionError("replay must not refetch")):
            same, again = publisher.merge(BASE, merged, proposals, TODAY)
        self.assertEqual(again["newEvents"], 0)
        self.assertEqual(same, merged)

    def test_visible_first_party_eight_band_bill_passes_real_publisher(self):
        import json
        import re
        source = fixture.page(URL)
        match = re.search(r"<script type='application/ld\+json'>(.*?)</script>", source)
        self.assertIsNotNone(match)
        event = json.loads(match.group(1))
        event["@type"] = "Event"
        event.pop("performer", None)
        event.pop("genre", None)
        visible = ("<html><main><h1>" +
                   html.escape(" + ".join(fixture.NAMES)) + "</h1>" +
                   "".join("<p><strong>" + html.escape(n) +
                           " — Black Metal | France</strong></p>"
                           for n in fixture.NAMES) +
                   "</main><script type='application/ld+json'>" +
                   json.dumps(event) + "</script></html>")
        read = fixture.fake_fetch({"primary": visible})
        result, report = pipeline.build(
            registry(), BASE,
            {"schema": publisher.SCHEMA, "approvals": []},
            TODAY, fetch=read)
        self.assertEqual(report["stateCounts"],
                         {"independently_verified_proposal": 1}, report)
        self.assertEqual(len(result["approvals"][0]["newArtists"]), 8)
        with mock.patch.object(identity, "safe_fetch", side_effect=read):
            published, stats = publisher.merge(BASE, BASE, result, TODAY)
        self.assertEqual(stats["newEvents"], 1, stats.get("held"))
        self.assertEqual(stats["newArtists"], 8)
        self.assertEqual(published["events"][-1]["officialUrl"], URL)

        incomplete = visible.replace(
            "<p><strong>" + html.escape(fixture.NAMES[-1]) +
            " — Black Metal | France</strong></p>", "")
        source = fixture.fake_fetch({"primary": incomplete})
        reads = []
        def visit(url, cache):
            reads.append(url)
            return source(url, cache)
        held, rejected = pipeline.build(
            registry(), BASE,
            {"schema": publisher.SCHEMA, "approvals": []},
            TODAY, fetch=visit)
        self.assertEqual(held["approvals"], [])
        self.assertTrue(rejected["candidateChecks"][0]["reason"].startswith(
            "official_event_content:"), rejected)
        # Source ownership must be established before an unknown host is
        # read, even when its later bill turns out to be incomplete.
        self.assertTrue(any("openstreetmap.org" in u for u in reads))

    def test_split_date_room_street_and_named_credits_replay(self):
        base = copy.deepcopy(BASE)
        venue = next(v for v in base["venues"] if v["id"] == fixture.VENUE_ID)
        venue["address"] = "19 rue des Jardins"
        names = fixture.NAMES[:2]
        title = " + ".join(names)
        body = ("<article><h2>5</h2><h3>Mar</h3><h3>2027</h3>"
                "<h4>@ Le Bikini</h4><h4>19 rue des Jardins</h4>"
                "<h4>20:00</h4><h4>Entrée : 20€</h4>"
                "<h1>" + title + "</h1><h2>Black Metal, Metal</h2>"
                + "".join("<p><strong>" + name + "<br/>[Black Metal | France]</strong></p>"
                          for name in names) + "</article>")
        before = {"schema": publisher.SCHEMA, "approvals": []}
        for valid in (body, body.replace("<article>", "<article><h1>" + title + "</h1>")):
            fetch = fixture.fake_fetch({"primary": valid})
            proposals, report = pipeline.build(registry(), base, before, TODAY,
                                               limit=1, fetch=fetch)
            self.assertEqual(len(proposals["approvals"]), 1, report)
            self.assertEqual(proposals["approvals"][0]["event"]["artistIds"], fixture.IDS[:2])
            with mock.patch.object(identity, "safe_fetch", side_effect=fetch):
                merged, stats = publisher.merge(base, base, proposals, TODAY)
            self.assertEqual(stats["newEvents"], 1, stats["held"])
            self.assertEqual(merged["venues"], base["venues"])
        for bad in (
                body.replace("19 rue des Jardins", "21 rue des Jardins"),
                body.replace("@ Le Bikini", "@ Autre salle"),
                body.replace("<h2>5</h2>", "<h2>6</h2>"),
                body.replace("<h3>2027</h3>", "<h3>2028</h3>"),
                body.replace("Black Metal, Metal", "Hardcore Techno"),
                body.replace(names[1] + "<br/>", "Autre artiste<br/>"),
                body.replace("</article>", "<strong>Autre artiste [Punk | France]</strong></article>"),
                body.replace("<h4>20:00</h4>", "<h4>Autre salle</h4>"),
                body.replace("<h4>@ Le Bikini</h4>", "<h4 hidden>@ Le Bikini</h4>"),
                body.replace("</article>", "<p>Concert annulé</p></article>")):
            fetch = fixture.fake_fetch({"primary": bad})
            rejected, _ = pipeline.build(registry(), base, before, TODAY,
                                         limit=1, fetch=fetch)
            self.assertEqual(rejected, before)
            with self.assertRaises(ValueError):
                identity.validate(proposals["approvals"][0],
                    {v["id"]: v for v in base["venues"]},
                    {a["id"]: a for a in base["artists"]}, TODAY, fetch=fetch)

    def test_nonmetal_official_event_stays_held_after_source_verification(self):
        first_party = fixture.page(URL).replace(
            "Black Metal", "Hardcore Techno")
        base = fixture.fake_fetch({"primary": first_party})
        visited = []
        def fetch(url, cache):
            visited.append(url)
            return base(url, cache)
        withheld, report = pipeline.build(
            registry(), BASE,
            {"schema": publisher.SCHEMA, "approvals": []},
            TODAY, fetch=fetch)
        self.assertEqual(withheld["approvals"], [])
        self.assertTrue(report["candidateChecks"][0]["reason"].startswith(
            "official_event_content:"), report)
        self.assertIn(URL, visited)
        self.assertTrue(any("openstreetmap.org" in u for u in visited))
        self.assertLess(
            next(i for i,u in enumerate(visited)
                 if "openstreetmap.org" in u), visited.index(URL))

    def test_unavailable_osm_api_host_uses_second_official_api(self):
        # A failed API hostname cannot discard an authentic concert when
        # another official OSM API endpoint returns the SAME named node.
        observed = []
        normal = fixture.fake_fetch()
        def fail_first(url, cache):
            observed.append(url)
            if url.startswith("https://api.openstreetmap.org/"):
                raise ValueError("Source returned non-success HTTP status")
            if url.startswith("https://www.openstreetmap.org/api/0.6/node/"):
                return fixture.osm()
            return normal(url, cache)
        proposed, report = pipeline.build(
            registry(), BASE,
            {"schema": publisher.SCHEMA, "approvals": []},
            TODAY, fetch=fail_first)
        self.assertEqual(report["stateCounts"],
                         {"independently_verified_proposal": 1})
        with mock.patch.object(identity, "safe_fetch",
                               side_effect=fail_first):
            output, stats = publisher.merge(BASE, BASE, proposed, TODAY)
        self.assertEqual(stats["newEvents"], 1)
        self.assertIn(URL, observed)
        self.assertTrue(any(x.startswith(
            "https://www.openstreetmap.org/api/0.6/node/")
            for x in observed))
        self.assertEqual(output["events"][-1]["officialUrl"], URL)

    def test_overpass_read_only_recovers_node_without_scraping_osm_website(self):
        # Both editing-API origins may reject a public runner or robots
        # policy. A bounded node query against a dedicated read-only OSM
        # service must still prove the EXACT name, site, domain and position.
        calls = []
        original = fixture.fake_fetch()
        def network(url, cache):
            calls.append(url)
            if url.startswith("https://api.openstreetmap.org/api/0.6/node/"):
                raise ValueError("Source returned non-success HTTP status")
            if url.startswith("https://www.openstreetmap.org/api/0.6/node/"):
                raise ValueError("robots.txt forbids source")
            if url.startswith("https://overpass.private.coffee/api/interpreter?"):
                self.assertIn("node%28380889428%29", url)
                return fixture.osm()
            return original(url, cache)
        proposed, report = pipeline.build(
            registry(), BASE,
            {"schema": publisher.SCHEMA, "approvals": []},
            TODAY, fetch=network)
        self.assertEqual(report["stateCounts"],
                         {"independently_verified_proposal": 1})
        with mock.patch.object(identity, "safe_fetch", side_effect=network):
            result, stats = publisher.merge(BASE, BASE, proposed, TODAY)
        self.assertEqual(stats["newEvents"], 1)
        self.assertEqual(result["events"][-1]["officialUrl"], URL)
        self.assertTrue(any("overpass.private.coffee" in x for x in calls))

    def test_read_only_osm_fallback_refuses_forged_name_or_website(self):
        original = fixture.fake_fetch()
        for altered in (fixture.osm(name="Impostor Venue"),
                        fixture.osm(website="https://impostor.invalid"),
                        fixture.osm(lat="47.400")):
            def fetch(url, cache):
                if url.startswith(("https://api.openstreetmap.org/api/0.6/node/",
                                   "https://www.openstreetmap.org/api/0.6/node/")):
                    raise ValueError("editing API unavailable")
                if url.startswith("https://overpass.private.coffee/api/interpreter?"):
                    return altered
                return original(url, cache)
            with self.subTest(osm=altered[:110]):
                proposed, report = pipeline.build(
                    registry(), BASE,
                    {"schema": publisher.SCHEMA, "approvals": []},
                    TODAY, fetch=fetch)
                self.assertEqual(proposed["approvals"], [])
                self.assertEqual(report["stateCounts"],
                                 {"held_event_or_source_not_verified": 1})

    def test_network_failures_are_reported_by_proof_phase(self):
        original = fixture.fake_fetch()
        for phase in ("osm_identity", "official_event_fetch"):
            def fail_one(url, cache):
                if phase == "osm_identity" and (
                    "openstreetmap.org" in url or
                    "overpass.private.coffee" in url or
                    "overpass-api.de" in url):
                    raise ValueError("Source returned non-success HTTP status")
                if phase == "official_event_fetch" and url == URL:
                    raise ValueError("Source returned non-success HTTP status")
                return original(url, cache)
            with self.subTest(phase=phase):
                result, report = pipeline.build(
                    registry(), BASE,
                    {"schema": publisher.SCHEMA, "approvals": []},
                    TODAY, fetch=fail_one)
                self.assertEqual(result["approvals"], [])
                self.assertEqual(report["examined"], 1)
                self.assertTrue(
                    report["candidateChecks"][0]["reason"].startswith(
                        phase + ":"))
                self.assertEqual(report["stateCounts"],
                    {"held_event_or_source_not_verified": 1})

    def test_osm_fallback_never_accepts_forged_node(self):
        normal = fixture.fake_fetch()
        def corrupt(url, cache):
            if url.startswith("https://api.openstreetmap.org/"):
                raise ValueError("Source returned non-success HTTP status")
            if url.startswith("https://www.openstreetmap.org/api/0.6/node/"):
                return fixture.osm(website="https://forged.invalid")
            return normal(url, cache)
        result, report = pipeline.build(
            registry(), BASE,
            {"schema": publisher.SCHEMA, "approvals": []},
            TODAY, fetch=corrupt)
        self.assertEqual(result["approvals"], [])
        self.assertEqual(report["stateCounts"],
                         {"held_event_or_source_not_verified": 1})
        self.assertTrue(report["candidateChecks"][0]["reason"].startswith(
            "osm_identity:"))


    def test_existing_non_osm_map_room_admits_official_source_by_exact_ban_osm(self):
        import json
        cat = copy.deepcopy(BASE)
        venue = next(v for v in cat["venues"] if v["id"] == fixture.VENUE_ID)
        venue["geoSource"] = "Géolocalisation indicative par commune"
        node = "380889428"
        homepage = "https://nouveau-domaine-independant.fr"
        ban = json.dumps({"features": [{
            "geometry": {"type": "Point", "coordinates": [1.48568, 43.54795]},
            "properties": {"postcode": "31520", "city": "Ramonville-Saint-Agne",
                           "street": venue["address"], "type": "street",
                           "score": 0.81,
                           "context": "31, Haute-Garonne, Occitanie"},
        }]})
        def osm(*, website=homepage, name="Le Bikini"):
            return ('<osm version="0.6"><node id="' + node +
                    '" lat="43.54795" lon="1.48568">'
                    '<tag k="name" v="' + name + '"/>'
                    '<tag k="addr:city" v="Ramonville-Saint-Agne"/>'
                    '<tag k="addr:postcode" v="31520"/>'
                    # Optional OSM addr:street is not authority when absent;
                    # BAN exact address and the same named OSM point still are.
                    '<tag k="website" v="' + website + '"/>'
                    '</node></osm>')
        def fetcher(*, ban_result=ban, map_result=None, event_html=None):
            seen = []
            def fetch(url, cache):
                seen.append(url)
                if url.startswith("https://data.geopf.fr/geocodage/search/"):
                    return ban_result
                if url.startswith("https://api.openstreetmap.org/api/0.6/map?bbox="):
                    return map_result if map_result is not None else osm()
                if url == "https://api.openstreetmap.org/api/0.6/node/" + node:
                    return map_result if map_result is not None else osm()
                if url == URL:
                    return event_html if event_html is not None else fixture.page(
                        URL, music=False)
                raise AssertionError("Unexpected independent endpoint " + url)
            return fetch, seen

        previous = {"schema": publisher.SCHEMA, "approvals": []}
        fetch, seen = fetcher()
        approved, report = pipeline.build(
            registry(), cat, previous, TODAY, fetch=fetch)
        self.assertEqual(report["stateCounts"],
                         {"independently_verified_proposal": 1})
        self.assertEqual(len(approved["approvals"]), 1)
        proof = approved["approvals"][0]["officialEvidence"][0]
        self.assertEqual(proof["proofType"], identity.OSM_ADDRESS_PROFILE)
        self.assertEqual(proof["namedOsmUrl"],
                         "https://www.openstreetmap.org/node/" + node)
        self.assertEqual(proof["publishedVenueGeoSource"], venue["geoSource"])
        self.assertEqual(proof["sourceWebsite"], homepage)
        self.assertEqual(len(approved["approvals"][0]["newArtists"]), 8)
        with mock.patch.object(identity, "safe_fetch", side_effect=fetch):
            self.assertEqual(len(approval_preflight.check_append_only(
                previous, approved, TODAY)), 1)
            published, stats = publisher.merge(cat, cat, approved, TODAY)
        self.assertEqual(stats["newEvents"], 1)
        self.assertEqual(stats["newArtists"], 8)
        self.assertEqual(stats["newVenues"], 0)
        self.assertEqual(published["events"][-1]["officialUrl"], URL)
        self.assertEqual(published["venues"], cat["venues"])
        self.assertTrue(any("data.geopf.fr" in x for x in seen))
        self.assertIn(URL, seen)

        # The first-party page, government street, and named OSM website
        # are three distinct identities. No single forged one may approve.
        bad_ban = json.dumps({"features": [{
            "geometry": {"type": "Point", "coordinates": [1.48568, 43.54795]},
            "properties": {"postcode": "31520", "city": "Ramonville-Saint-Agne",
                           "street": venue["address"], "type": "street",
                           "score": 0.70},
        }]})
        for label, kwargs in (
            ("ban_low_score", {"ban_result": bad_ban}),
            ("wrong_osm_name", {"map_result": osm(name="Wrong Hall")}),
            ("wrong_osm_site", {"map_result": osm(
                website="https://forged.invalid")}),
            ("not_music", {"event_html": fixture.page(
                URL, music=False, genres=False)}),
            ("cancelled", {"event_html": fixture.page(
                URL, status="EventCancelled")}),
        ):
            with self.subTest(label=label):
                invalid_fetch, _ = fetcher(**kwargs)
                result, diagnostic = pipeline.build(
                    registry(), cat, previous, TODAY, fetch=invalid_fetch)
                self.assertEqual(result["approvals"], [])
                self.assertEqual(diagnostic["stateCounts"],
                                 {"held_event_or_source_not_verified": 1})

    def test_generic_event_or_html_microdata_reaches_real_publisher(self):
        # Some official venue sites emit schema.org Event, or HTML microdata,
        # rather than MusicEvent. Neither may borrow a genre or bill from
        # neighboring cards; the OSM website attribution is still mandatory.
        for page in (fixture.page(URL, music=False), html_microdata_event()):
            with self.subTest(format="microdata" if "itemscope" in page else "jsonld"):
                fetch = fixture.fake_fetch({"primary": page})
                proposed, report = pipeline.build(
                    registry(), BASE,
                    {"schema": publisher.SCHEMA, "approvals": []},
                    TODAY, fetch=fetch)
                self.assertEqual(report["stateCounts"],
                                 {"independently_verified_proposal": 1})
                self.assertEqual(len(proposed["approvals"]), 1)
                with mock.patch.object(identity, "safe_fetch",
                                       side_effect=fetch):
                    result, stats = publisher.merge(
                        BASE, BASE, proposed, TODAY)
                self.assertEqual(stats["newEvents"], 1)
                self.assertEqual(result["events"][-1]["genres"],
                                 ["Black Metal"])
                self.assertEqual(result["events"][-1]["artistIds"],
                                 fixture.IDS)

    def test_generic_event_without_own_music_proof_or_fake_source_is_held(self):
        # Type Event alone is never music proof. Even a correctly typed
        # concert cannot be validated from a forged OSM website.
        cases = [
            (fixture.page(URL, music=False, genres=False), fixture.osm()),
            (fixture.page(URL, music=False), fixture.osm(
                website="https://impostor.invalid")),
            (fixture.page(URL, music=False, status="EventCancelled"),
             fixture.osm()),
            (fixture.page(URL, music=False,
                          event_name="Festival du Metal 2027"), fixture.osm()),
        ]
        for page, osm in cases:
            def fetch(url, cache):
                return osm if url.startswith(
                    "https://api.openstreetmap.org/") else page
            with self.subTest(case=page[:80], osm=osm[:90]):
                proposed, report = pipeline.build(
                    registry(), BASE,
                    {"schema": publisher.SCHEMA, "approvals": []},
                    TODAY, fetch=fetch)
                self.assertEqual(proposed["approvals"], [])
                self.assertEqual(report["stateCounts"],
                                 {"held_event_or_source_not_verified": 1})

    def test_unknown_genre_discovery_may_be_proven_by_exact_event_performer(self):
        leads = pipeline.eligible(registry(bucket="genre_unknown"), BASE, TODAY)
        self.assertEqual(len(leads), 1)
        app = pipeline.propose(leads[0], BASE, TODAY,
                               fetch=fixture.fake_fetch())
        self.assertEqual(app["event"]["genres"], ["Black Metal"])

    def test_no_stability_festival_third_party_or_unknown_venue_can_qualify(self):
        for change in (
            lambda r: r["items"]["new-unique"].update(stableObservations=1),
            lambda r: r["items"]["new-unique"]["candidate"].update(
                reviewBucket="festival_overlap_review"),
            lambda r: r["items"]["new-unique"]["candidate"].update(
                source="third_party_calendar_lead"),
            lambda r: r["items"]["new-unique"]["candidate"].update(
                venue="An Unknown Square"),
            lambda r: r["items"]["new-unique"]["candidate"].update(
                city="Paris"),
            lambda r: r["items"]["new-unique"]["candidate"].update(
                sourcePage="https://other-source.fr/calendar/"),
            lambda r: r["items"]["new-unique"]["candidate"].update(
                sourceUrl="https://unknown-source.fr/event/",
                eventDetailUrl="https://unknown-source.fr/event/",
                sourcePage="https://unknown-source.fr/event/"),
            lambda r: r["items"]["new-unique"]["candidate"].update(
                publicationAllowed=True),
        ):
            case = registry()
            change(case)
            with self.subTest(change=change):
                if "unknown-source.fr" in str(case):
                    # Valid but unverified sources may enter research, never
                    # pass attribution/Publisher on their own.
                    candidates = pipeline.eligible(case, BASE, TODAY)
                    self.assertEqual(len(candidates), 1)
                    proposals, state = pipeline.build(
                        case, BASE,
                        {"schema": publisher.SCHEMA, "approvals": []},
                        TODAY, fetch=fixture.fake_fetch())
                    self.assertEqual(len(proposals["approvals"]), 0)
                    self.assertEqual(state["examined"], 1)
                else:
                    self.assertEqual(
                        pipeline.eligible(case, BASE, TODAY), [])

    def test_forged_geometry_and_changed_artist_date_genre_fail_closed(self):
        bad_pages = [
            fixture.page(URL, date="2027-03-06"),
            fixture.page(URL, venue_name="Wrong Hall"),
            fixture.page(URL, genres=False),
            fixture.page(URL, music=False, genres=False),
            fixture.page(URL, country="BE"),
            fixture.page(URL, names=["Unrelated Artist"]),
        ]
        for altered in bad_pages:
            def tampered(url, cache):
                return (altered if url == URL else fixture.osm())
            with self.subTest(altered=altered[:80]):
                out, summary = pipeline.build(
                    registry(), BASE,
                    {"schema": publisher.SCHEMA, "approvals": []},
                    TODAY, fetch=tampered)
                self.assertEqual(len(out["approvals"]), 0)
                self.assertEqual(summary["stateCounts"],
                    {"held_event_or_source_not_verified": 1})
                self.assertEqual(len(summary["candidateChecks"]), 1)
                self.assertEqual(summary["candidateChecks"][0]["state"],
                                 "held_event_or_source_not_verified")
                self.assertTrue(summary["candidateChecks"][0]["reason"])
                self.assertEqual(sum(summary["rejectionReasons"].values()), 1)
        def fake_osm(url, cache):
            return (fixture.osm(website="https://attacker.fr")
                    if url.startswith("https://api.openstreetmap.org/")
                    else fixture.page(URL))
        result, _ = pipeline.build(
            registry(), BASE,
            {"schema": publisher.SCHEMA, "approvals": []},
            TODAY, fetch=fake_osm)
        self.assertEqual(result["approvals"], [])

    def test_private_report_explains_preselection_rejections(self):
        data = registry(stable=1)
        proposals, report = pipeline.build(
            data, BASE,
            {"schema": publisher.SCHEMA, "approvals": []},
            TODAY, fetch=fixture.fake_fetch())
        self.assertEqual(proposals["approvals"], [])
        self.assertEqual(report["eligibleQueue"], 0)
        self.assertEqual(report["examined"], 0)
        self.assertEqual(report["candidateChecks"], [])
        self.assertEqual(report["eligibilityRejections"],
                         {"insufficient_stability": 1})
        self.assertFalse(report["publicationAllowed"])

    def test_publisher_rejects_forged_profile_and_extra_fields(self):
        app = pipeline.propose(pipeline.eligible(registry(), BASE, TODAY)[0],
                               BASE, TODAY, fetch=fixture.fake_fetch())
        with mock.patch.object(identity, "safe_fetch",
                               side_effect=fixture.fake_fetch()):
            for field, value in (
                ("namedOsmUrl", "https://www.openstreetmap.org/node/9"),
                ("officialGenreLabels", ["Jazz"]),
                ("officialArtistNames", ["Fake Musician"]),
                ("corroboratingEventUrl", fixture.WITNESS),
                ("proofType", "made-up-profile"),
            ):
                changed = copy.deepcopy(app)
                changed["officialEvidence"][0][field] = value
                with self.subTest(field=field), self.assertRaises(ValueError):
                    publisher.validate_approval(
                        changed,
                        {v["id"]: v for v in BASE["venues"]},
                        {a["id"]: a for a in BASE["artists"]}, TODAY)

    def test_one_venue_cannot_monopolize_all_daily_checks(self):
        # The public registry contains many events from the same hall.
        # The scan window must include OTHER independently published venues,
        # regardless of whether their band was already known.
        cat = copy.deepcopy(BASE)
        base_venue = next(v for v in cat["venues"] if v["id"] ==
                          fixture.VENUE_ID)
        cases = registry()
        template = next(iter(cases["items"].values()))
        cases["items"] = {}
        for index in range(40):
            row = copy.deepcopy(template)
            url = f"https://long-schedule.fr/concert/{index:03d}"
            row["candidate"].update(
                candidateId=f"large-room-{index}",
                sourceUrl=url, eventDetailUrl=url, sourcePage=url)
            cases["items"][str(index)] = row
        for index in range(3):
            room = copy.deepcopy(base_venue)
            room["id"] = f"extra-physical-room-{index}"
            room["name"] = f"Extra Physical Room {index}"
            room["city"] = f"Test City {index}"
            room["department"] = str(30 + index)
            room["geoSource"] = (
                "https://www.openstreetmap.org/node/" + str(90001000 + index))
            cat["venues"].append(room)
            extra = copy.deepcopy(template)
            extra["candidate"].update(
                candidateId=f"extra-room-{index}",
                venue=room["name"], city=room["city"],
                department=room["department"],
                sourceUrl=f"https://extra-room-{index}.fr/annonce/live/",
                eventDetailUrl=f"https://extra-room-{index}.fr/annonce/live/",
                sourcePage=f"https://extra-room-{index}.fr/annonce/live/")
            cases["items"][f"extra-{index}"] = extra
        selected = pipeline.eligible(cases, cat, TODAY)
        self.assertEqual(len(selected), 43)
        self.assertEqual(
            {row[2] for row in selected[:8]},
            {fixture.VENUE_ID} |
            {f"extra-physical-room-{x}" for x in range(3)})
        # Multiple slots keep their bounded budget; distinct venue
        # candidates do not become a one-off permanently privileged cohort.
        seen = set()
        for day_offset in range(6):
            for slot in (0, 1, 2):
                day = TODAY + dt.timedelta(days=day_offset)
                rotated = pipeline.eligible(cases, cat, day)
                offset = (((day - TODAY).days * 3 + slot) * 8) % len(rotated)
                seen.update(row[0] for row in
                    (rotated[(offset+i) % len(rotated)] for i in range(8)))
        self.assertEqual(len(seen), 43)

    def test_mixed_openagenda_and_venue_queue_has_no_rotational_gaps(self):
        # Regression: the old step multiplied each slot by the FULL budget
        # (8) even when only FOUR non-OA rows were read. Half the first-party
        # pages stayed unexamined for days despite successive scan windows.
        # The corrected 12-check rotation must reach 50 OA and 148 first-party
        # leads across 3 daily slots for at most six stable dates.
        queue = []
        for group, count in (("oa", 50), ("venue", 148)):
            for index in range(count):
                candidate = {
                    "candidateId": f"{group}-{index:03d}",
                    "source": ("agenda_officiel_openagenda" if group == "oa"
                               else "agenda_officiel_structuré"),
                }
                if group == "oa":
                    candidate.update(openAgendaUid=111,
                                     openAgendaEventUid=index + 1)
                queue.append((
                    f"https://official.example/{group}/{index}/",
                    "2027-05-01", fixture.VENUE_ID, candidate,
                ))
        before = {"schema": publisher.SCHEMA, "approvals": []}
        seen_oa, seen_other = set(), set()
        with mock.patch.object(pipeline, "eligible", return_value=queue), \
             mock.patch.object(pipeline, "propose",
                               side_effect=ValueError("no live verification")):
            for offset in range(6):
                day = TODAY + dt.timedelta(days=offset)
                for slot in (0, 1, 2):
                    result, report = pipeline.build(
                        {}, BASE, before, day, slot=slot, limit=12)
                    self.assertEqual(result["approvals"], [])
                    self.assertEqual(report["eligibleQueue"], 198)
                    self.assertEqual(report["examined"], 12)
                    self.assertEqual(report["openAgendaExamined"], 3)
                    self.assertEqual(report["otherOfficialExamined"], 9)
                    for check in report["candidateChecks"]:
                        identifier = check["candidateId"]
                        (seen_oa if identifier.startswith("oa-") else
                         seen_other).add(identifier)
        self.assertEqual(len(seen_oa), 50)
        self.assertEqual(len(seen_other), 148)

    def test_expanded_budget_retains_all_three_research_lanes(self):
        queue = []
        for group, count in (("oa", 20), ("tagged", 24), ("unknown", 60)):
            for index in range(count):
                candidate = {"candidateId": f"{group}-{index:03d}",
                             "source": "agenda_officiel_structuré"}
                if group == "oa":
                    candidate.update(source="agenda_officiel_openagenda",
                                     openAgendaUid=111,
                                     openAgendaEventUid=index + 1)
                elif group == "tagged":
                    candidate["reviewBucket"] = "genre_tag_review"
                queue.append((f"https://official.example/{group}/{index}/",
                              "2027-05-01", fixture.VENUE_ID, candidate))
        before = {"schema": publisher.SCHEMA, "approvals": []}
        seen = set()
        with mock.patch.object(pipeline, "eligible", return_value=queue), \
             mock.patch.object(pipeline, "propose", side_effect=ValueError("held")):
            for offset in range(3):
                for slot in (0, 1, 2):
                    result, report = pipeline.build(
                        {}, BASE, before, TODAY + dt.timedelta(days=offset), slot=slot)
                    self.assertEqual(result["approvals"], [])
                    self.assertEqual(report["reviewBudget"], 16)
                    self.assertEqual(report["examined"], 16)
                    self.assertEqual(report["openAgendaExamined"], 3)
                    self.assertEqual(report["officialGenreTaggedExamined"], 4)
                    self.assertGreaterEqual(report["reviewElapsedSeconds"], 0)
                    seen.update(row["candidateId"] for row in report["candidateChecks"])
        self.assertEqual(len(seen), len(queue))

    def test_only_openagenda_or_only_venue_uses_entire_budget(self):
        before = {"schema": publisher.SCHEMA, "approvals": []}
        for kind in ("agenda_officiel_openagenda",
                     "agenda_officiel_structuré"):
            leads = []
            for i in range(30):
                c = {"candidateId": f"only-{i:02d}", "source": kind}
                if kind == "agenda_officiel_openagenda":
                    c.update(openAgendaUid=321, openAgendaEventUid=i + 1)
                leads.append((f"https://venue.example/{i}", "2027-05-01",
                              fixture.VENUE_ID, c))
            with self.subTest(kind=kind), \
                 mock.patch.object(pipeline, "eligible", return_value=leads), \
                 mock.patch.object(pipeline, "propose",
                                   side_effect=ValueError("fake")):
                _, report = pipeline.build(
                    {}, BASE, before, TODAY, slot=0, limit=12)
                self.assertEqual(report["examined"], 12)
                self.assertEqual(len({row["candidateId"]
                                      for row in report["candidateChecks"]}), 12)
                self.assertEqual(
                    report["openAgendaExamined"],
                    12 if kind == "agenda_officiel_openagenda" else 0)
                self.assertEqual(
                    report["otherOfficialExamined"],
                    0 if kind == "agenda_officiel_openagenda" else 12)

    def test_scan_budget_rotates_across_any_number_of_candidate_events(self):
        cases = registry()
        proto = next(iter(cases["items"].values()))
        cases["items"] = {}
        for i in range(80):
            row = copy.deepcopy(proto)
            url = "https://official-unknown.fr/agenda/band-%03d/" % i
            row["candidate"]["sourceUrl"] = url
            row["candidate"]["eventDetailUrl"] = url
            row["candidate"]["sourcePage"] = url
            row["candidateId"] = str(i)
            cases["items"][str(i)] = row
        checked = set()
        for day_offset in range(4):
            for slot in (0, 1, 2):
                day = TODAY + dt.timedelta(days=day_offset)
                selected = pipeline.eligible(cases, BASE, day)
                start = (((day - TODAY).days * 3 + slot) * 8) % len(selected)
                sample = [selected[(start + x) % len(selected)]
                          for x in range(8)]
                checked.update(url for url, date, vid, c in sample)
        self.assertEqual(len(checked), 80)


if __name__ == "__main__":
    unittest.main()


class ExplicitSingleArtistVenueCardTests(unittest.TestCase):
    def setUp(self):
        # Same historical reference fixture isolation as the end-to-end
        # admission tests above; no change to the actual Publisher contract.
        old = publisher.NEW_REFERENCE_GEO_SOURCES.pop(fixture.VENUE_ID, None)
        self.assertIsNotNone(old)
        self.addCleanup(lambda: publisher.NEW_REFERENCE_GEO_SOURCES.__setitem__(
            fixture.VENUE_ID, old))

    def test_empty_place_on_exclusive_venue_with_explicit_dated_artist_card(self):
        venue = next(v for v in BASE["venues"] if v["id"] == fixture.VENUE_ID)
        name = fixture.NAMES[0]
        node = identity.individual_event_nodes(fixture.page(URL, names=[name]), accept_generic=True)[0]
        node["location"] = {}
        node.pop("genre", None)
        def body(raw, label="Punk", day="ven. 5 mars 2027", artist=name, extra=""):
            return ("<html><body><main><ul><li>Concert</li><li>" + label
                    + "</li></ul><h1>" + html.escape(name) + "</h1><p>" + day
                    + "</p><p>Artiste</p><p>" + html.escape(artist) + "</p>"
                    + extra + "</main><script type='application/ld+json'>"
                    + json.dumps(raw) + "</script></body></html>")
        before = {"schema": publisher.SCHEMA, "approvals": []}
        with mock.patch.object(identity.official_source, "official_origin", return_value=URL), \
             mock.patch.object(pipeline.official_source, "official_origin", return_value=URL):
            for raw in (node, dict(node, performer=None),
                        dict(node, performer=[{"@type": "Organization", "name": name}])):
                page = body(raw)
                recovered = identity.complete_visible_official_place(
                    raw, [raw], URL, venue, page, "2027-03-05")
                self.assertEqual(recovered["location"]["name"], venue["name"])
                self.assertEqual(recovered["location"]["address"]["streetAddress"], venue["address"])
                self.assertEqual(recovered["genre"], ["Punk"])
                def fetch(url, cache):
                    self.assertEqual(url, URL)
                    return page
                proposals, report = pipeline.build(registry(), BASE, before, TODAY,
                                                    limit=1, fetch=fetch)
                self.assertEqual(len(proposals["approvals"]), 1, report)
                with mock.patch.object(identity, "safe_fetch", side_effect=fetch):
                    merged, outcome = publisher.merge(BASE, BASE, proposals, TODAY)
                self.assertEqual(outcome["newEvents"], 1, outcome["held"])
                self.assertEqual(merged["venues"], BASE["venues"])
            for page in (
                    body(node, day="sam. 6 mars 2027"),
                    body(node, label="Chanson"),
                    body(node, artist="Autre artiste"),
                    body(node, extra="<p>Lieu</p><p>Autre salle</p>"),
                    body(node, extra="<p>Hors les murs</p>"),
                    body(node, extra="<p>Première partie</p><p>Autre artiste</p>"),
                    body(dict(node, performer=[{"@type": "MusicGroup", "name": name},
                                               {"@type": "MusicGroup", "name": "Autre artiste"}])),
                    body(dict(node, performer=[{"@type": "SportsTeam", "name": name}])),
                    body(node, extra="<p>Concert annulé</p>"),
                    body(dict(node, location={"@type": "Place", "name": "Autre salle"})),
                    body(dict(node, url=None)),
                    body(node).replace("<p>Artiste</p>", "<p hidden>Artiste</p>"),
                ):
                def fetch(url, cache):
                    return page
                result, _ = pipeline.build(registry(), BASE, before, TODAY, limit=1, fetch=fetch)
                self.assertEqual(result, before)
        with mock.patch.object(identity.official_source, "official_origin", return_value=None):
            self.assertIs(identity.complete_visible_official_place(
                node, [node], URL, venue, body(node), "2027-03-05"), node)


class ExactVenueArticleTests(unittest.TestCase):
    def setUp(self):
        # The fixture already includes the corrected historical Bikini.
        # Isolate that one legacy migration, as in the other publisher tests.
        # No production guard is modified.
        original = publisher.NEW_REFERENCE_GEO_SOURCES.pop(fixture.VENUE_ID)
        self.addCleanup(publisher.NEW_REFERENCE_GEO_SOURCES.__setitem__,
                        fixture.VENUE_ID, original)

    def test_article_variant_requires_full_exact_postal_identity_on_both_paths(self):
        venue = next(v for v in BASE["venues"] if v["id"] == fixture.VENUE_ID)
        before = {"schema": publisher.SCHEMA, "approvals": []}
        with tempfile.TemporaryDirectory() as directory:
            sources = Path(directory) / "sources.json"
            sources.write_text(json.dumps({
                "schema": "grossesondes.concert.sourcelist.v1",
                "venues": [{"kind": "official_venue_agenda_candidate",
                            "name": "Le Bikini", "city": "Ramonville-Saint-Agne",
                            "url": "https://nouveau-domaine-independant.fr/"}]
            }), encoding="utf-8")
            def fetch_body(body):
                def fetch(url, cache):
                    self.assertEqual(url, URL)
                    return body
                return fetch
            with mock.patch.object(pipeline.official_source, "SOURCES", sources), \
                 mock.patch.object(identity.official_source, "SOURCES", sources):
                valid = fixture.page(URL, venue_name="Bikini")
                fetch = fetch_body(valid)
                proposals, report = pipeline.build(
                    registry(), BASE, before, TODAY, fetch=fetch)
                self.assertEqual(len(proposals["approvals"]), 1, report)
                with mock.patch.object(identity, "safe_fetch", side_effect=fetch):
                    _, stats = publisher.merge(BASE, BASE, proposals, TODAY)
                self.assertEqual(stats["newEvents"], 1, stats["held"])
                for bad in (
                    fixture.page(URL, venue_name="La Bikini"),
                    fixture.page(URL, venue_name="Bikini Café"),
                    fixture.page(URL, venue_name="Bikini", postal="75001"),
                    fixture.page(URL, venue_name="Bikini", country="BE"),
                    fixture.page(URL, venue_name="Bikini", city="Toulouse"),
                    valid.replace('"url": "' + URL + '"', '"url": null'),
                    valid.replace(json.dumps(venue["address"]),
                                  json.dumps("35 rue Autre")),
                ):
                    bad_fetch = fetch_body(bad)
                    out, report = pipeline.build(
                        registry(), BASE, before, TODAY, fetch=bad_fetch)
                    self.assertEqual(out, before, report)
                    with mock.patch.object(identity, "safe_fetch", side_effect=bad_fetch):
                        _, rejected = publisher.merge(BASE, BASE, proposals, TODAY)
                    self.assertEqual(rejected["newEvents"], 0, rejected)
                node = next(identity.discover.read_ld(valid))
                self.assertFalse(identity.official_place_city_suffix(
                    node, venue, "https://different.example/show"))
                incomplete = {**venue, "address": "Adresse exacte à vérifier",
                              "postalCode": "À vérifier"}
                self.assertFalse(identity.official_place_city_suffix(
                    node, incomplete, URL))
