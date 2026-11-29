"""Network-free integration checks for generic unlisted concert-site research."""
import datetime as dt
import json
import unittest

from automation.concerts import open_world_site_research as research
from automation.concerts import open_world_frontier as frontier

DAY = dt.date(2026, 11, 24)


def catalogue():
    return {"schemaVersion": 1, "events": [], "artists": [], "venues": []}


def queue(venue=True, artist=False):
    return {
        "schema": frontier.SCHEMA, "publicationAllowed": False,
        "venueResearch": ([{
            "name": "New Room", "city": "Lyon", "department": "69",
            "key": "venue:unlisted", "researchOnly": True,
            "firstSeen": "private_lead",
        }] if venue else []),
        "artistResearch": ([{
            "name": "New Act", "key": "artist:unlisted",
            "researchOnly": True, "firstSeen": "private_lead",
        }] if artist else []),
    }


def registry(leads):
    return {"schema": "grossesondes.concert.intake.v1",
            "items": {str(i): {
                "status": "pending_review", "candidate": lead,
            } for i, lead in enumerate(leads)}}


def lead(source="agenda_officiel_structuré",
         source_page="https://newroom.example.org/agenda"):
    return {
        "source": source, "sourcePage": source_page, "sourceUrl": source_page,
        "date": "2027-03-12", "venue": "New Room", "city": "Lyon",
        "department": "69", "name": "New Act", "leadArtist": "New Act",
        "publicationAllowed": False, "reviewRequired": True,
    }


def music_event(url, room="New Room", artist="New Act", city="Lyon",
                venue_url=None):
    location = {
        "@type": "Place", "name": room,
        "address": {"@type": "PostalAddress",
                    "addressLocality": city, "addressCountry": "FR",
                    "postalCode": "69001"},
    }
    if venue_url is not None:
        location["url"] = venue_url
    return json.dumps({
        "@context": "https://schema.org", "@type": "MusicEvent",
        "url": url, "name": artist + " live", "startDate": "2027-03-12",
        "genre": ["Thrash Metal"],
        "performer": [{"@type": "MusicGroup", "name": artist}],
        "location": location,
    })


class OpenWorldSiteResearchTests(unittest.TestCase):
    def test_balanced_site_budget_rotates_both_categories_without_starvation(self):
        seeds = [{"kind": kind, "identity": {"key": f"{kind}:{i:02}"},
                  "host": f"{kind}{i}.example.org"}
                 for kind, count in (("artist", 24), ("venue", 12))
                 for i in range(count)]
        visited = set()
        for cycle in range(15):
            day = DAY + dt.timedelta(days=cycle // 3)
            selected = research.balanced_sites(seeds, day, cycle % 3, 5)
            self.assertEqual(len(selected), 5)
            self.assertIn(sum(s["kind"] == "artist" for s in selected), (2, 3))
            visited.update(s["identity"]["key"] for s in selected)
        self.assertEqual(visited, {s["identity"]["key"] for s in seeds})
        for budget in (1, 3, 5):
            only = [s for s in seeds if s["kind"] == "artist"]
            self.assertEqual(len(research.balanced_sites(only, DAY, 0, budget)), budget)

    def test_shared_host_does_not_consume_multiple_places(self):
        seeds = [{"kind": kind, "identity": {"key": f"{kind}:{i}"},
                  "host": "shared.example.org" if i < 4 else f"{kind}{i}.example.org"}
                 for kind in ("artist", "venue") for i in range(7)]
        selected = research.balanced_sites(seeds, DAY, 0, 5)
        self.assertEqual(len(selected), 5)
        self.assertEqual(len({s["host"] for s in selected}), 5)
        self.assertEqual({s["kind"] for s in selected}, {"artist", "venue"})

    def test_unlisted_venue_produces_structured_lead_without_host_manifest(self):
        url = "https://newroom.example.org/agenda"
        html = '<script type="application/ld+json">' + music_event(url) + '</script>'
        calls = []
        def fetch(request, cache):
            calls.append(request)
            self.assertEqual(request, url)
            return html
        result = research.scan(
            catalogue(), registry([lead()]), queue(), DAY,
            max_details=1, fetch=fetch)
        self.assertEqual(calls, [url])
        self.assertEqual(result["sitesConsidered"], 1)
        self.assertEqual(len(result["candidates"]), 1)
        found = result["candidates"][0]
        self.assertEqual(found["leadArtist"], "New Act")
        self.assertEqual(found["venue"], "New Room")
        self.assertIsNone(found["venueCatalogueId"])
        self.assertFalse(found["publicationAllowed"])
        self.assertFalse(found["sourceAuthorityVerified"])
        self.assertTrue(found["reviewRequired"])

    def test_venue_to_unknown_artist_to_new_venue(self):
        room_url = "https://newroom.example.org/agenda"
        artist_url = "https://newact.example.org/tour"
        node = json.loads(music_event(room_url))
        node["performer"][0]["url"] = artist_url
        body = '<script type="application/ld+json">' + json.dumps(node) + '</script>'
        first = research.scan(catalogue(), registry([lead()]), queue(), DAY,
                              max_details=1, fetch=lambda u,c: body)
        row = first["candidates"][0]
        self.assertEqual(row["artistWebsiteHints"],
                         [{"name": "New Act", "url": artist_url}])
        nxt = frontier.build(catalogue(), registry([row]), DAY)
        seeds = research.select_sources(nxt, registry([row]), DAY)
        self.assertIn(artist_url, [x["url"] for x in seeds if x["kind"] == "artist"])
        tour = '<script type="application/ld+json">' + music_event(
            artist_url, room="Fresh Hall", city="Nantes") + '</script>'
        out = research.scan(catalogue(), registry([row]), nxt, DAY,
                            max_details=1, fetch=lambda u,c: tour if u == artist_url else body)
        self.assertTrue(any(x["venue"] == "Fresh Hall" for x in out["candidates"]))
        self.assertTrue(all(not x["publicationAllowed"] for x in out["candidates"]))
        node["performer"][0]["url"] = "https://127.0.0.1/admin"
        unsafe = '<script type="application/ld+json">' + json.dumps(node) + '</script>'
        self.assertEqual(research.performer_links(unsafe, room_url, row), [])

    def test_same_as_reaches_private_genre_research_without_directory(self):
        import open_world_artist_genre as genres
        room_url = "https://newroom.example.org/agenda"
        artist_url = "https://newact.example.org/"
        node = json.loads(music_event(room_url))
        node["performer"][0]["sameAs"] = [
            "https://www.wikidata.org/wiki/Q123",
            "https://open.spotify.com/artist/example",
            artist_url,
        ]
        body = '<script type="application/ld+json">' + json.dumps(node) + '</script>'
        result = research.scan(catalogue(), registry([lead()]), queue(), DAY,
                               max_details=1, fetch=lambda u, c: body)
        row = result["candidates"][0]
        self.assertEqual(row["artistWebsiteHints"], [{"name": "New Act", "url": artist_url}])
        self.assertFalse(row["sourceAuthorityVerified"])
        self.assertFalse(row["publicationAllowed"])
        sources, ambiguous = genres.candidate_sources(registry([row]), DAY)
        self.assertEqual(ambiguous, 0)
        self.assertEqual([s["url"] for s in sources], [artist_url])
        profile = '<script type="application/ld+json">' + json.dumps({
            "@type": "MusicGroup", "name": "New Act", "genre": "Death Metal",
        }) + '</script>'
        report = genres.build(registry([row]), DAY, fetch=lambda u, c: profile)
        self.assertEqual(report["profilesRefreshed"], 1)
        self.assertFalse(report["publicationAllowed"])
        self.assertEqual(report["officialDomainsAuthenticated"], 0)
        self.assertEqual(report["approvalsProposed"], 0)

    def test_same_as_is_bounded_and_cannot_resolve_ambiguous_or_unrelated_acts(self):
        room_url = "https://newroom.example.org/agenda"
        artist_url = "https://newact.example.org/"
        other_url = "https://other.example.org/"
        def check(value, expected, *, url=None, mutate=None):
            node = json.loads(music_event(room_url))
            node["performer"][0]["sameAs"] = value
            if url:
                node["performer"][0]["url"] = url
            if mutate:
                mutate(node)
            body = '<script type="application/ld+json">' + json.dumps(node) + '</script>'
            self.assertEqual(research.performer_links(body, room_url, lead()), expected)
        hint = [{"name": "New Act", "url": artist_url}]
        check(artist_url, hint)
        check([artist_url, artist_url], hint)
        check([artist_url, other_url], [])
        check([artist_url, other_url], hint, url=artist_url)
        check(["https://127.0.0.1/admin", "https://www.facebook.com/newact"], [])
        check(room_url, [])
        check([artist_url] * 21, [])
        check(artist_url, [], mutate=lambda n: n.update(startDate="2027-03-13"))
        check(artist_url, [], mutate=lambda n: n["location"].update(name="Other Room"))
        check(artist_url, [], mutate=lambda n: n["performer"][0].update(name="Other Act"))
        check(artist_url, [], mutate=lambda n: n["performer"][0].update({"@type": "Organization"}))
        node = json.loads(music_event(room_url))
        node["performer"][0]["sameAs"] = artist_url
        another = json.loads(music_event(room_url))
        another["performer"][0]["sameAs"] = other_url
        body = '<script type="application/ld+json">' + json.dumps([node, another]) + '</script>'
        self.assertEqual(research.performer_links(body, room_url, lead()), [])

    def test_unknown_artist_tour_reveals_another_city_and_venue(self):
        url = "https://newact.example.org/tour"
        page = '<script type="application/ld+json">' + music_event(
            url, room="Fresh Hall", city="Nantes") + '</script>'
        candidate = lead("artist_official_tour", url)
        result = research.scan(
            catalogue(), registry([candidate]),
            queue(venue=False, artist=True), DAY,
            max_details=1, fetch=lambda req, cache: page)
        self.assertEqual(len(result["candidates"]), 1)
        row = result["candidates"][0]
        self.assertEqual(row["venue"], "Fresh Hall")
        self.assertEqual(row["city"], "Nantes")
        self.assertTrue(row["newVenueToReview"])
        self.assertEqual(row["source"], "open_world_artist_tour_research")
        self.assertFalse(row["sourceAuthorityVerified"])
        self.assertFalse(row["publicationAllowed"])

    def test_untrusted_aggregators_unsafe_urls_and_nonmatching_rooms_are_ignored(self):
        mixed = [
            lead(source_page="http://169.254.169.254/latest"),
            lead(source_page="https://openagenda.com/agenda"),
            lead(source_page="https://newroom.example.org/agenda"),
            dict(lead(source_page="https://bad.example.org/"),
                 venue="Other Room"),
            dict(lead(source_page="https://newroom.example.org/"),
                 date="2025-02-01"),
        ]
        selected = research.select_sources(queue(), registry(mixed), DAY)
        self.assertEqual(len(selected), 1)
        self.assertEqual(selected[0]["url"],
                         "https://newroom.example.org/agenda")
        self.assertFalse(selected[0]["claimedOfficial"])

    def test_venue_link_navigation_does_not_cross_host(self):
        homepage = "https://newroom.example.org/agenda"
        detail = "https://newroom.example.org/events/new-act"
        pages = {
            homepage: '<a href="/events/new-act">Concert</a>'
                      '<a href="https://evil.example.net/x">No</a>',
            detail: '<script type="application/ld+json">' +
                    music_event(detail) + '</script>',
        }
        calls = []
        def fetch(url, cache):
            calls.append(url)
            return pages[url]
        out = research.scan(
            catalogue(), registry([lead()]), queue(), DAY,
            max_details=2, fetch=fetch)
        self.assertIn(detail, calls)
        self.assertEqual(set(calls), {homepage, detail})
        self.assertEqual(len(out["candidates"]), 1)

    def test_unverified_html_visible_bill_is_review_only(self):
        url = "https://newroom.example.org/agenda"
        page = ('<h1>New Act</h1><strong>12 mars 2027</strong>'
                '<p>New Room, Lyon</p>'
                '<h4>► New Act – Thrash Metal</h4>')
        out = research.scan(
            catalogue(), registry([lead()]), queue(), DAY,
            max_details=1, fetch=lambda u, c: page)
        self.assertEqual(len(out["candidates"]), 1)
        row = out["candidates"][0]
        self.assertEqual(row["source"], "open_world_visible_research")
        self.assertEqual(row["officialArtistNames"], ["New Act"])
        self.assertFalse(row["sourceAuthorityVerified"])
        self.assertFalse(row["publicationAllowed"])

    def test_second_cycle_follows_artist_tour_into_unknown_room_and_programme(self):
        artist_url = "https://newact.example.org/tour"
        venue_url = "https://freshhall.example.org/programme"
        tour = '<script type="application/ld+json">' + music_event(
            artist_url, room="Fresh Hall", city="Nantes",
            venue_url=venue_url) + '</script>'

        # Cycle 1: unlisted artist's tour reveals an unknown venue and website
        # hint; neither identity nor domain gains trust from the tour page.
        first = research.scan(
            catalogue(), registry([lead("artist_official_tour", artist_url)]),
            queue(venue=False, artist=True), DAY, max_details=1,
            fetch=lambda u, c: tour)
        self.assertEqual(len(first["candidates"]), 1)
        tour_lead = first["candidates"][0]
        self.assertEqual(tour_lead["venueWebsiteHint"], venue_url)
        self.assertFalse(tour_lead["sourceAuthorityVerified"])

        # Cycle 2: the generic frontier adds the previously unknown room,
        # then its separate site is scanned without an adapter or whitelist.
        private = registry([tour_lead])
        second_frontier = frontier.build(catalogue(), private, DAY)
        self.assertIn("Fresh Hall",
            [x["name"] for x in second_frontier["venueResearch"]])
        programme = '<script type="application/ld+json">' + music_event(
            venue_url, room="Fresh Hall", city="Nantes") + '</script>'
        fetched = []
        def fetch(url, cache):
            fetched.append(url)
            self.assertEqual(url, venue_url)
            return programme
        second = research.scan(
            catalogue(), private, second_frontier, DAY,
            max_details=1, fetch=fetch)
        self.assertEqual(fetched, [venue_url])
        self.assertEqual(len(second["candidates"]), 1)
        show = second["candidates"][0]
        self.assertEqual(show["venue"], "Fresh Hall")
        self.assertEqual(show["city"], "Nantes")
        self.assertIsNone(show["venueCatalogueId"])
        self.assertFalse(show["sourceAuthorityVerified"])
        self.assertFalse(show["publicationAllowed"])

    def test_artist_tour_never_promotes_unsafe_venue_website(self):
        artist_url = "https://newact.example.org/tour"
        tour = '<script type="application/ld+json">' + music_event(
            artist_url, room="Unknown Hall", city="Lyon",
            venue_url="http://169.254.169.254/admin") + '</script>'
        first = research.scan(
            catalogue(), registry([lead("artist_official_tour", artist_url)]),
            queue(venue=False, artist=True), DAY, max_details=1,
            fetch=lambda u, c: tour)
        row = first["candidates"][0]
        self.assertNotIn("venueWebsiteHint", row)
        nxt = frontier.build(catalogue(), registry([row]), DAY)
        self.assertEqual(
            research.select_sources(nxt, registry([row]), DAY), [])
        self.assertFalse(row["sourceAuthorityVerified"])

    def test_generic_visible_event_card_reaches_private_archive_without_adapters(self):
        url = "https://newroom.example.org/programmation/new-act"
        html = (
            '<h1>New Room</h1>'
            '<p>12 ― mars 2027</p><p>New Act + Opening Act</p>'
            '<p>concert ― Thrash Metal</p>'
            '<p>→ New Room - Salle de concert</p>'
            '<p>Ouverture des portes 19:00</p>'
            '<section>Place du Rock 69001 Lyon</section>'
        )
        found = research.scan(
            catalogue(), registry([lead(source_page=url)]),
            queue(), DAY, max_details=1,
            fetch=lambda u, c: html)
        self.assertEqual(len(found["candidates"]), 1)
        row = found["candidates"][0]
        self.assertEqual(row["source"], "open_world_visible_card_research")
        self.assertEqual(row["officialArtistNames"],
                         ["New Act", "Opening Act"])
        self.assertEqual(row["date"], "2027-03-12")
        self.assertEqual(row["classification"], ["Thrash Metal"])
        self.assertNotIn("artistGenres", row)
        self.assertFalse(row["officialDetailFound"])
        self.assertFalse(row["sourceAuthorityVerified"])
        self.assertFalse(row["publicationAllowed"])
        self.assertTrue(row["reviewRequired"])

    def test_invalid_or_fake_frontier_cannot_approve_a_source(self):
        q = queue()
        q["publicationAllowed"] = True
        with self.assertRaises(ValueError):
            research.select_sources(q, registry([lead()]), DAY)
        self.assertIsNone(research.safe_page(
            "https://127.0.0.1/admin"))
        self.assertIsNone(research.safe_page(
            "https://room.example.org:8443/show"))
        self.assertIsNone(research.safe_page(
            "https://room.example.org/show#fragment"))


if __name__ == "__main__":
    unittest.main()
