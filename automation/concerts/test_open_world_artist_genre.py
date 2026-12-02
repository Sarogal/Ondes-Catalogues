"""No-network tests: unknown performers remain research, never publisher proof."""
import copy
import datetime as dt
import json
import unittest

import open_world_artist_genre as research

DAY = dt.date(2026, 11, 24)
URL = "https://newact.example.org/music"
NAME = "New Act"
PROFILE = ('<script type="application/ld+json">'
           + json.dumps({"@type": "MusicGroup", "name": NAME,
                         "genre": ["Death Metal", "Hardcore Techno"]})
           + '</script>')


def registry(hints=None, *, source="open_world_visible_card_research"):
    candidate = {
        "candidateId": "PRIVATE-LEAD", "date": "2027-02-10",
        "source": source, "sourceUrl": "https://official-venue.example.org/event",
        "officialArtistNames": [NAME],
        "leadArtist": NAME,
        "artistWebsiteHints": hints if hints is not None
                              else [{"name": NAME, "url": URL}],
        "publicationAllowed": False, "reviewRequired": True,
    }
    return {"schema": "grossesondes.concert.intake.v1",
            "items": {"key": {"status": "pending_review",
                              "candidate": candidate}}}


def batch_state(*, name=NAME, qid="Q123", url=URL, **changes):
    from wikidata_music_cycle import new_state, RESEARCH_SCHEMA
    state = new_state()
    row = {
        "qid": qid, "labels": [name], "websiteHints": [url],
        "musicbrainzIdHints": [], "lastObserved": DAY.isoformat(),
        **{flag: False for flag in (
            "publicationAllowed", "identityAuthenticated", "genreAuthenticated",
            "officialWebsiteAuthenticated", "concertVerified", "identifierConflict",
            "externalNameAmbiguous", "localNameAmbiguous", "identityReviewRequired")},
        **changes,
    }
    state["research"] = {"schema": RESEARCH_SCHEMA, "publicationAllowed": False,
                         "approvalsProposed": 0, "wikidataCandidates": {qid: row}}
    return state


class OpenWorldArtistGenreTests(unittest.TestCase):
    def test_batch_homepage_reaches_pending_artist_without_granting_authority(self):
        reg = registry([])
        reg["items"]["key"]["candidate"]["reviewBucket"] = "genre_unknown"
        seen = []
        def fetch(url, cache):
            seen.append(url)
            return PROFILE
        state = batch_state(genreHints=["Black Metal"])
        out = research.build(reg, DAY, music_state=state, fetch=fetch)
        self.assertEqual(seen, [URL])
        self.assertEqual(out["batchWikidataHintSourcesChecked"], 1)
        self.assertEqual(out["selectedGenreBlockedArtistDates"], 1)
        fact = next(iter(out["facts"].values()))
        self.assertEqual(fact["genres"], ["Death Metal"])
        self.assertFalse(fact["officialDomainVerified"])
        self.assertFalse(out["publicationAllowed"])
        self.assertEqual(out["approvalsProposed"], 0)

    def test_batch_held_on_stale_conflicting_or_nonmatching_identity(self):
        reg = registry([])
        for changes in ({"identityReviewRequired": True},
                        {"identifierConflict": True}, {"localNameAmbiguous": True},
                        {"lastObserved": "2026-09-01"}, {"lastObserved": "2027-01-01"},
                        {"name": "Unrelated"}, {"url": "http://example.org"},
                        {"identityAuthenticated": True}):
            with self.subTest(changes=changes):
                sources, _ = research.candidate_sources(reg, DAY, music_state=batch_state(**changes))
                self.assertEqual(sources, [])
        state = batch_state()
        state["research"]["wikidataCandidates"]["Q456"] = dict(
            state["research"]["wikidataCandidates"]["Q123"], qid="Q456",
            identityReviewRequired=True)
        self.assertEqual(research.candidate_sources(reg, DAY, music_state=state)[0], [])

    def test_batch_never_overrides_direct_source_or_named_directory_conflict(self):
        state = batch_state(url="https://other.example.org/")
        sources, _ = research.candidate_sources(registry(), DAY, music_state=state)
        self.assertEqual([s["url"] for s in sources], [URL])
        self.assertFalse(sources[0]["batchWikidataHint"])
        named = {"schema": research.wd.SCHEMA, "publicationAllowed": False,
                 "approvalsProposed": 0, "entries": {research.mb.exact(NAME): {
                     "artistName": NAME, "status": "hypothesis", "qid": "Q456",
                     "checkedAt": DAY.isoformat(), "identityVerified": False,
                     "publicationAllowed": False, "homepageHints": [URL]}}}
        sources, _ = research.candidate_sources(registry([]), DAY,
                                               wikidata=named, music_state=state)
        self.assertEqual([s["url"] for s in sources], [URL])
        self.assertFalse(sources[0]["batchWikidataHint"])

    def test_batch_and_named_wikidata_are_one_navigation_channel(self):
        named = {"schema": research.wd.SCHEMA, "publicationAllowed": False,
                 "approvalsProposed": 0, "entries": {research.mb.exact(NAME): {
                     "artistName": NAME, "status": "hypothesis", "qid": "Q123",
                     "checkedAt": DAY.isoformat(), "identityVerified": False,
                     "publicationAllowed": False, "homepageHints": [URL]}}}
        sources, _ = research.candidate_sources(registry([]), DAY,
                                               wikidata=named, music_state=batch_state())
        self.assertEqual(len(sources), 1)
        self.assertEqual(sources[0]["navigationEvidenceKinds"], ["wikidata"])
        self.assertTrue(sources[0]["batchWikidataHint"])


    def test_profile_budget_prioritizes_distinct_genre_blocked_dates(self):
        reg = registry()
        reg["items"] = {}
        def add(key, name, day, bucket="genre_unknown"):
            row = copy.deepcopy(registry()["items"]["key"])
            row["candidate"].update(
                candidateId=key, date=day, reviewBucket=bucket,
                officialArtistNames=[name], leadArtist=name,
                artistWebsiteHints=[{"name": name,
                                     "url": "https://" + name.lower() + ".example.org/"}])
            reg["items"][key] = row
        for i in range(8):
            add("duplicate-" + str(i), "Duplicate", "2027-02-10")
        for i, day in enumerate(("2027-02-10", "2027-02-11", "2027-02-12")):
            add("tour-" + str(i), "Tour", day)
        for i, day in enumerate(("2027-03-10", "2027-03-11", "2027-03-12",
                                 "2027-03-13")):
            add("known-" + str(i), "Known", day, "genre_tag_review")
        add("expired", "Duplicate", "2026-11-01")
        calls = []
        def fetch(url, cache):
            calls.append(url)
            raise OSError("offline fixture")
        result = research.build(reg, DAY, limit=1, fetch=fetch)
        self.assertEqual(calls, ["https://tour.example.org/"])
        self.assertEqual(result["selectedGenreBlockedArtistDates"], 3)
        self.assertEqual(result["approvalsProposed"], 0)
        self.assertFalse(result["publicationAllowed"])
        calls.clear()
        later = research.build(reg, DAY, limit=1, fetch=fetch, prior=result)
        self.assertEqual(calls, ["https://duplicate.example.org/"])
        self.assertEqual(later["selectedGenreBlockedArtistDates"], 1)

    def test_genre_blocked_coverage_distinguishes_sources_dates_and_recent_hints(self):
        reg = registry()
        reg["items"]["key"]["candidate"]["reviewBucket"] = "genre_unknown"
        duplicate = copy.deepcopy(reg["items"]["key"])
        reg["items"]["duplicate"] = duplicate
        later = copy.deepcopy(duplicate)
        later["candidate"]["date"] = "2027-02-11"
        reg["items"]["later"] = later
        missing = copy.deepcopy(duplicate)
        missing["candidate"].update(officialArtistNames=["Other Act"],
                                    leadArtist="Other Act", artistWebsiteHints=[])
        reg["items"]["missing"] = missing
        expired = copy.deepcopy(missing)
        expired["candidate"].update(officialArtistNames=["Expired Act"],
                                    leadArtist="Expired Act", date="2026-01-01")
        reg["items"]["expired"] = expired
        out = research.build(reg, DAY, fetch=lambda *_: PROFILE)
        self.assertEqual(out["genreBlockedResearchCoverage"], {
            "artistNames": 2, "artistNamesWithSource": 1,
            "artistNamesWithoutSource": 1, "artistNamesWithRecentHint": 1,
            "artistNamesSelected": 1, "artistDates": 3,
            "artistDatesWithSource": 2, "artistDatesWithRecentHint": 2,
            "artistDatesSelected": 2})
        again = research.build(reg, DAY, prior=out,
                               fetch=lambda *_: self.fail("Profile in cooldown"))
        coverage = again["genreBlockedResearchCoverage"]
        self.assertEqual(coverage["artistDatesWithRecentHint"], 2)
        self.assertEqual(coverage["artistDatesSelected"], 0)
        self.assertEqual(coverage["artistNamesWithoutSource"], 1)
        self.assertFalse(again["publicationAllowed"])
        self.assertEqual(again["approvalsProposed"], 0)

    def test_profile_priority_preserves_oldest_and_unvisited_first(self):
        sources = [{"name": "Tour", "identityKey": "tour",
                    "url": "https://tour.example.org/"},
                   {"name": "Solo", "identityKey": "solo",
                    "url": "https://solo.example.org/"}]
        attempts = {research._source_key(sources[0]): {
            "checkedAt": (DAY - dt.timedelta(days=40)).isoformat(),
            "status": "held"}}
        chosen, count = research._due_sources(
            sources, attempts, DAY, 0, 1,
            genre_blocked_dates={research.mb.exact("Tour"): set(range(20))})
        self.assertEqual(count, 2)
        self.assertEqual(chosen, [sources[1]])

    def test_solo_musician_roles_do_not_authorize_unknown_origin(self):
        for fields in (
                {"jobTitle": ["Auteur", "Guitariste"]},
                {"jobTitle": "Singer-songwriter"},
                {"hasOccupation": {"@type": "Occupation", "name": "Chanteuse"}}):
            node = {"@type": "Person", "name": NAME, "genre": "Metalcore", **fields}
            html = '<script type="application/ld+json">' + json.dumps(node) + '</script>'
            out = research.build(registry(), DAY, fetch=lambda *a: html)
            self.assertEqual(out["profilesRefreshed"], 1)
            fact = next(iter(out["facts"].values()))
            self.assertEqual(fact["genres"], ["Metalcore"])
            self.assertFalse(fact["officialDomainVerified"])
            self.assertFalse(out["publicationAllowed"])
            self.assertEqual(out["approvalsProposed"], 0)
            for changes in ({"name": "Other Act"}, {"genre": "Hardcore Techno"},
                            {"jobTitle": "Artist", "hasOccupation": None},
                            {"@type": "Event"}):
                bad = '<script type="application/ld+json">' + json.dumps(
                    {**node, **changes}) + '</script>'
                denied = research.build(registry(), DAY, fetch=lambda *a: bad)
                self.assertEqual(denied["memoryFactCount"], 0, changes)
                self.assertFalse(denied["publicationAllowed"])

    def test_corroborated_homepage_claim_remains_private(self):
        title = "<title>New Act | Modern Metalcore with a mission</title>"
        intro = "<p>Latest release.</p>" * 5
        claim = ("<p>New Act are redefining modern metalcore – mixing "
                 "heavy riffs and powerful vocals.</p>")
        html = title + "<body>" + intro + claim + "</body>"
        out = research.build(registry(), DAY, fetch=lambda *a: html)
        self.assertEqual(out["profilesRefreshed"], 1)
        fact = next(iter(out["facts"].values()))
        self.assertEqual(fact["genres"], ["Metalcore"])
        self.assertFalse(fact["officialDomainVerified"])
        self.assertFalse(fact["eventDateLocationAndLineupProved"])
        self.assertFalse(out["publicationAllowed"])
        self.assertEqual(out["approvalsProposed"], 0)
        # The Publisher's existing direct description reader is not changed.
        with self.assertRaises(ValueError):
            research.bio.direct_artist_description(html, NAME)
        for page in (
                html.replace("New Act |", "Other Act |"),
                html.replace("Modern Metalcore", "Modern Death Metal"),
                html.replace("are redefining", "are not redefining"),
                html.replace("New Act are", "Other Act are"),
                html.replace("<p>New Act", "<p hidden>New Act"),
                html.replace("<p>New Act", '<p>"New Act'),
                html.replace("are redefining modern metalcore", "are influenced by metalcore"),
                html.replace("with a mission", "tribute"),
                "<title>Home</title>" + claim,
                html + PROFILE.replace(NAME, "Other Act")):
            with self.subTest(page=page[:100]):
                denied = research.build(registry(), DAY, fetch=lambda *a: page)
                self.assertEqual(denied["memoryFactCount"], 0)
                self.assertEqual(denied["approvalsProposed"], 0)
                self.assertFalse(denied["publicationAllowed"])

    def test_embedded_profilepage_is_private_research_only(self):
        subject = {"@type": "MusicGroup", "name": NAME, "genre": "Metalcore"}
        profile = {"@type": "ProfilePage", "mainEntity": subject}
        def html(node):
            return '<script type="application/ld+json">' + json.dumps(node) + '</script>'
        out = research.build(registry(), DAY, fetch=lambda *a: html(profile))
        self.assertEqual(out["profilesRefreshed"], 1)
        fact = next(iter(out["facts"].values()))
        self.assertEqual(fact["genres"], ["Metalcore"])
        self.assertFalse(fact["officialDomainVerified"])
        self.assertFalse(fact["eventDateLocationAndLineupProved"])
        self.assertFalse(out["publicationAllowed"])
        self.assertEqual(out["approvalsProposed"], 0)
        for node in (
                {"@type": "Event", "mainEntity": subject},
                {**profile, "mainEntity": [subject]},
                {**profile, "mainEntity": {**subject, "name": "Other Act"}},
                {"@graph": [profile, {**subject, "genre": "Death Metal"}]}):
            with self.subTest(node=node):
                denied = research.build(registry(), DAY, fetch=lambda *a: html(node))
                self.assertEqual(denied["memoryFactCount"], 0)
                self.assertFalse(denied["publicationAllowed"])

    def test_last_artist_in_large_named_bill_has_own_profile_research(self):
        names = [f"Unknown Act {i:03d}" for i in range(65)]
        reg = registry([{"name": names[-1], "url": URL}])
        reg["items"]["key"]["candidate"].update(
            officialArtistNames=names, leadArtist=names[0])
        sources, ambiguous = research.candidate_sources(reg, DAY)
        self.assertEqual(ambiguous, 0)
        self.assertEqual([s["name"] for s in sources], [names[-1]])
        profile = PROFILE.replace(NAME, names[-1])
        out = research.build(reg, DAY, fetch=lambda u, cache: profile)
        self.assertEqual(out["profilesRefreshed"], 1)
        fact = next(iter(out["facts"].values()))
        self.assertEqual(fact["artistName"], names[-1])
        self.assertFalse(fact["officialDomainVerified"])
        self.assertFalse(out["publicationAllowed"])

    def test_same_slot_with_memory_reaches_all_new_profiles_before_repeating(self):
        rows = {}
        for i in range(25):
            name = f"Act {i:03d}"
            url = f"https://artist{i}.example.org/"
            item = registry([{"name": name, "url": url}])["items"]["key"]
            item["candidate"].update(leadArtist=name, officialArtistNames=[name])
            rows[str(i)] = item
        batch = {"schema": "grossesondes.concert.intake.v1", "items": rows}
        calls = []
        def fetch(url, cache):
            calls.append(url)
            return PROFILE  # Exact identity fails; no musical fact is promoted.
        previous = None
        for expected in (10, 10, 5, 0):
            previous = research.build(batch, DAY, prior=previous, slot=0,
                                      limit=10, fetch=fetch)
            self.assertEqual(previous["sourcesChecked"], expected)
            self.assertFalse(previous["publicationAllowed"])
        self.assertEqual(len(calls), 25)
        self.assertEqual(len(set(calls)), 25)
        self.assertEqual(previous["profileSourcesInCooldown"], 25)
        self.assertEqual(previous["memoryFactCount"], 0)
        later = research.build(batch, DAY + dt.timedelta(days=1), prior=previous,
                               slot=0, limit=10, fetch=fetch)
        self.assertEqual(later["sourcesChecked"], 10)

    def test_private_held_stages_are_bounded_and_retained_during_cooldown(self):
        bio_link = '<title>New Act</title><a href="/bio">Bio</a>'
        def fail(*args):
            raise OSError("https://private.example.org/secret")
        cases = [
            ("profile_fetch", fail),
            ("structured_profile_rejected", lambda *a: PROFILE.replace(NAME, "Other Act")),
            ("direct_description_rejected", lambda *a: "<title>New Act</title>"),
            ("biography_fetch", lambda u, c: bio_link if u == URL else fail()),
            ("biography_evidence_rejected", lambda u, c: bio_link if u == URL else "<title>Other Act</title>"),
        ]
        for stage, fetch in cases:
            with self.subTest(stage=stage):
                first = research.build(registry(), DAY, fetch=fetch)
                self.assertEqual(first["reasonCounts"], {"profileHeld": 1})
                self.assertEqual(first["heldStageCounts"], {stage: 1})
                self.assertEqual(first["rememberedHeldStageCounts"], {stage: 1})
                self.assertNotIn("private.example.org", json.dumps(first))
                self.assertFalse(first["publicationAllowed"])
                self.assertEqual(first["approvalsProposed"], 0)
                second = research.build(registry(), DAY, prior=first,
                                        fetch=lambda *a: self.fail("cooldown"))
                self.assertEqual(second["heldStageCounts"], {})
                self.assertEqual(second["rememberedHeldStageCounts"], {stage: 1})
                third = research.build(registry(), DAY + dt.timedelta(days=1),
                                       prior=second, fetch=lambda *a: PROFILE)
                self.assertEqual(third["rememberedHeldStageCounts"], {})
                self.assertEqual(third["profilesRefreshed"], 1)
        first = research.build(registry(), DAY, fetch=fail)
        next(iter(first["profileAttempts"].values()))["heldStage"] = "untrusted text"
        out = research.build(registry(), DAY, prior=first,
                             fetch=lambda *a: self.fail("cooldown"))
        self.assertEqual(out["rememberedHeldStageCounts"], {})
        self.assertNotIn("untrusted text", json.dumps(out))

    def test_fetch_diagnostics_are_private_allowlisted_and_persistent(self):
        for error, code in (
                (research.probe.FetchHeld("http_redirect", "private URL"), "http_redirect"),
                (research.probe.FetchHeld("robots_denied", "private URL"), "robots_denied"),
                (OSError("private URL"), "network_error"),
                (ValueError("private URL"), "unclassified_fetch_hold")):
            def failed(*args):
                raise error
            with self.subTest(code=code):
                report = research.build(registry(), DAY, fetch=failed)
                self.assertEqual(report["fetchHoldCounts"], {code: 1})
                self.assertEqual(report["rememberedFetchHoldCounts"], {code: 1})
                self.assertNotIn("private URL", json.dumps(report))
                self.assertFalse(report["publicationAllowed"])
                self.assertEqual(report["approvalsProposed"], 0)
                later = research.build(registry(), DAY, prior=report,
                                       fetch=lambda *a: self.fail("cooldown"))
                self.assertEqual(later["fetchHoldCounts"], {})
                self.assertEqual(later["rememberedFetchHoldCounts"], {code: 1})
                next(iter(later["profileAttempts"].values()))["fetchHoldCode"] = "private URL"
                clean = research.build(registry(), DAY, prior=later,
                                       fetch=lambda *a: self.fail("cooldown"))
                self.assertEqual(clean["rememberedFetchHoldCounts"], {})
                self.assertNotIn("private URL", json.dumps(clean))

    def test_changed_reader_retries_extraction_failure_once_same_day(self):
        first = research.build(registry(), DAY,
                               fetch=lambda *a: "<title>New Act</title>")
        key = next(iter(first["profileAttempts"]))
        first["profileAttempts"][key]["readerRevision"] = "0" * 64
        second = research.build(registry(), DAY, prior=first,
                                fetch=lambda *a: "<title>New Act</title>")
        self.assertEqual(second["sourcesChecked"], 1)
        self.assertEqual(second["readerRevisionRetries"], 1)
        self.assertEqual(second["readerRevisionRetryPendingAfter"], 0)
        self.assertEqual(second["profileAttempts"][key]["readerRevision"],
                         research.READER_REVISION)
        third = research.build(registry(), DAY, prior=second,
                               fetch=lambda *a: self.fail("same revision cooldown"))
        self.assertEqual(third["sourcesChecked"], 0)
        self.assertFalse(third["publicationAllowed"])
        self.assertEqual(third["approvalsProposed"], 0)

    def test_legacy_extraction_failure_retries_but_network_failure_does_not(self):
        failed = research.build(registry(), DAY,
                                fetch=lambda *a: "<title>New Act</title>")
        key = next(iter(failed["profileAttempts"]))
        failed["profileAttempts"][key].pop("readerRevision")
        second = research.build(registry(), DAY, prior=failed, fetch=lambda *a: PROFILE)
        self.assertEqual(second["profilesRefreshed"], 1)
        self.assertEqual(second["readerRevisionRetries"], 1)
        def unavailable(*args):
            raise OSError("network")
        network = research.build(registry(), DAY, fetch=unavailable)
        result = research.build(registry(), DAY, prior=network,
                                fetch=lambda *a: self.fail("network cooldown"))
        self.assertEqual(result["sourcesChecked"], 0)
        self.assertEqual(result["readerRevisionRetries"], 0)
        self.assertFalse(second["publicationAllowed"])

    def test_fresh_profile_is_reused_and_new_artist_is_not_delayed(self):
        first = research.build(registry(), DAY, fetch=lambda *a: PROFILE)
        self.assertEqual(first["profilesRefreshed"], 1)
        batch = registry()
        added = registry([{"name": "New Solo", "url": "https://newsolo.example.org/"}])
        item = added["items"]["key"]
        item["candidate"].update(leadArtist="New Solo", officialArtistNames=["New Solo"])
        batch["items"]["new"] = item
        calls = []
        def fetch(url, cache):
            calls.append(url)
            return PROFILE.replace(NAME, "New Solo")
        next_day = research.build(batch, DAY + dt.timedelta(days=1), prior=first, fetch=fetch)
        self.assertEqual(calls, ["https://newsolo.example.org/"])
        self.assertEqual(next_day["memoryFactCount"], 2)
        self.assertEqual(next_day["profilesRefreshed"], 1)
        self.assertEqual(next_day["profileSourcesInCooldown"], 1)
        self.assertEqual(next_day["officialDomainsAuthenticated"], 0)
        due = research.build(registry(), DAY + dt.timedelta(days=14),
                             prior=next_day, fetch=lambda *a: PROFILE)
        self.assertEqual(due["sourcesChecked"], 1)
        self.assertEqual(due["profilesRefreshed"], 1)
        self.assertFalse(due["publicationAllowed"])

    def test_legacy_fact_seeds_cooldown_without_granting_trust(self):
        first = research.build(registry(), DAY, fetch=lambda *a: PROFILE)
        first.pop("profileAttempts")
        next_day = research.build(registry(), DAY + dt.timedelta(days=1),
                                  prior=first, fetch=lambda *a: self.fail("cached"))
        self.assertEqual(next_day["sourcesChecked"], 0)
        self.assertEqual(next_day["facts"], first["facts"])
        self.assertEqual(next_day["officialDomainsAuthenticated"], 0)
        self.assertEqual(next_day["approvalsProposed"], 0)

    def test_future_or_invalid_attempt_cannot_suppress_research(self):
        first = research.build(registry(), DAY, fetch=lambda *a: PROFILE)
        key = next(iter(first["profileAttempts"]))
        for invalid in (
                {"status": "read", "checkedAt": (DAY + dt.timedelta(days=10)).isoformat()},
                {"status": "invented", "checkedAt": DAY.isoformat()},
                {"status": "read", "checkedAt": []},
        ):
            with self.subTest(invalid=invalid):
                prior = {**first, "profileAttempts": {key: invalid}}
                out = research.build(registry(), DAY, prior=prior, fetch=lambda *a: PROFILE)
                self.assertEqual(out["sourcesChecked"], 1)
                self.assertFalse(out["publicationAllowed"])

    def test_unknown_artist_self_declared_musicgroup_is_retained_without_trust(self):
        seen = []
        original = registry()
        saved = copy.deepcopy(original)
        def fetch(url, cache):
            seen.append(url)
            return PROFILE
        result = research.build(original, DAY, fetch=fetch)
        self.assertEqual(seen, [URL])
        self.assertEqual(result["profilesRefreshed"], 1)
        self.assertEqual(result["memoryFactCount"], 1)
        item = next(iter(result["facts"].values()))
        self.assertEqual(item["artistName"], NAME)
        self.assertEqual(item["genres"], ["Death Metal"])
        self.assertFalse(item["officialDomainVerified"])
        self.assertFalse(item["eventDateLocationAndLineupProved"])
        self.assertFalse(result["publicationAllowed"])
        self.assertEqual(result["approvalsProposed"], 0)
        self.assertEqual(result["officialDomainsAuthenticated"], 0)
        self.assertEqual(original, saved)

    def test_never_inherit_other_artist_or_concert_genre(self):
        for html in (
            '<h1>New Act</h1><p>Death Metal concert</p>',
            PROFILE.replace('"name": "New Act"', '"name": "Other Act"'),
            PROFILE.replace('"Death Metal"', '"Jazz"'),
            PROFILE + PROFILE.replace('"Death Metal"', '"Thrash Metal"'),
        ):
            out = research.build(registry(), DAY, fetch=lambda u, cache: html)
            self.assertEqual(out["memoryFactCount"], 0)
            self.assertEqual(out["reasonCounts"], {"profileHeld": 1})

    def test_unknown_artist_linked_bio_is_research_only(self):
        tour = ('<html><title>New Act tour</title>'
                '<a href="/bio">Bio</a></html>')
        biog = ('<html><title>Bio New Act</title><main><p>'
                'New Act are a band with their heavy rock sound.'
                '</p></main></html>')
        calls = []
        def fetch(url, cache):
            calls.append(url)
            return tour if url == URL else biog
        out = research.build(registry(), DAY, fetch=fetch)
        fact = next(iter(out["facts"].values()))
        self.assertEqual(calls, [URL, "https://newact.example.org/bio"])
        self.assertEqual(fact["genres"], ["Heavy Rock"])
        self.assertEqual(fact["genreEvidenceUrl"],
                         "https://newact.example.org/bio")
        self.assertEqual(fact["evidenceKind"],
                         "unverified-origin-artist-visible-linked-bio")
        self.assertFalse(fact["officialDomainVerified"])
        next_day = research.build(
            {"schema": "grossesondes.concert.intake.v1", "items": {}},
            DAY + dt.timedelta(days=1), prior=out)
        self.assertEqual(next_day["memoryFactCount"], 1)

    def test_direct_named_artist_description_without_directory_or_bio_link(self):
        for sentence, genre in (
            ("New Act is a death metal band from France.", "Death Metal"),
            ("New Act est un groupe de punk basé à Lyon.", "Punk"),
            ("New Act plays death metal.", "Death Metal"),
            ("New Act joue du punk rock.", "Punk Rock"),
        ):
            html = f"<title>New Act | Official website</title><main><p>{sentence}</p></main>"
            calls = []
            def fetch(url, cache):
                calls.append(url)
                return html
            out = research.build(registry(), DAY, fetch=fetch)
            self.assertEqual(calls, [URL])
            self.assertEqual(out["profilesRefreshed"], 1)
            fact = next(iter(out["facts"].values()))
            self.assertEqual(fact["genres"], [genre])
            self.assertEqual(fact["genreEvidenceUrl"], URL)
            self.assertEqual(fact["evidenceKind"],
                             "unverified-origin-artist-visible-direct-description")
            self.assertFalse(fact["officialDomainVerified"])
            self.assertFalse(fact["publicationAllowed"])
            self.assertEqual(out["approvalsProposed"], 0)
            empty = {"schema": "grossesondes.concert.intake.v1", "items": {}}
            retained = research.build(empty, DAY, prior=out)
            self.assertEqual(retained["facts"], out["facts"])

    def test_direct_individual_description_accepts_multiple_explicit_styles(self):
        for sentence, genres in (
            ("New Act is a black metal and death metal band from France.",
             ["Black Metal", "Death Metal"]),
            ("New Act est un groupe de punk rock et de post punk.",
             ["Post Punk", "Punk Rock"]),
            ("New Act is a hard rock and heavy metal artist.",
             ["Hard Rock", "Heavy Metal"]),
        ):
            page = f"<title>New Act</title><main><p>{sentence}</p></main>"
            result = research.build(registry(), DAY, fetch=lambda *a: page)
            self.assertEqual(result["profilesRefreshed"], 1)
            self.assertEqual(next(iter(result["facts"].values()))["genres"], genres)
            self.assertEqual(result["officialDomainsAuthenticated"], 0)
            self.assertEqual(result["approvalsProposed"], 0)
            self.assertFalse(result["publicationAllowed"])
        for sentence in (
            "New Act is a metal and hardcore techno band.",
            "New Act is a punk rock and jazz band.",
            "New Act is not a death metal and black metal band.",
            "New Act is a metal band influenced by punk rock.",
            "Other Act is a black metal and death metal band.",
        ):
            result = research.build(registry(), DAY, fetch=lambda *a:
                f"<title>New Act</title><p>{sentence}</p>")
            self.assertEqual(result["memoryFactCount"], 0)

    def test_direct_description_rejects_event_influences_negation_other_identity(self):
        for page in (
            "<title>New Act</title><p>New Act plays with a death metal band.</p>",
            "<title>New Act</title><p>New Act plays death metal covers.</p>",
            "<title>New Act</title><p>New Act joue du punk rock et du jazz.</p>",
            "<title>New Act</title><p>New Act is not a death metal band.</p>",
            "<title>New Act</title><p>Other Act is a death metal band.</p>",
            "<title>Other Act</title><p>New Act is a death metal band.</p>",
            "<title>New Act</title><footer><p>New Act is a death metal band.</p></footer>",
            "<title>New Act</title><p>New Act is a hardcore techno group.</p>",
            "<title>New Act</title><p>New Act is a metal band tribute act.</p>",
            "<title>New Act</title><p>New Act est un groupe de metal symphonique électronique.</p>",
            PROFILE.replace('"Death Metal"', '"Jazz"') +
                "<title>New Act</title><p>New Act is a death metal band.</p>",
        ):
            with self.subTest(page=page):
                result = research.build(registry(), DAY, fetch=lambda *a: page)
                self.assertEqual(result["memoryFactCount"], 0)
                self.assertEqual(result["approvalsProposed"], 0)

    def test_linked_bio_cross_domain_does_not_leak_or_qualify(self):
        page = '<a href="https://another.example.org/bio">Bio</a>'
        result = research.build(registry(), DAY,
                                fetch=lambda u, cache: page)
        self.assertEqual(result["memoryFactCount"], 0)
        self.assertEqual(result["reasonCounts"], {"profileHeld": 1})

    def test_unsafe_and_unattached_performer_urls_never_fetched(self):
        for hints in (
            [{"name": NAME, "url": "https://127.0.0.1/admin"}],
            [{"name": "Different Performer", "url": URL}],
            [{"name": NAME, "url": "http://newact.example.org/music"}],
        ):
            out = research.build(registry(hints), DAY,
                                 fetch=lambda *a: self.fail("network"))
            self.assertEqual(out["candidateArtistSources"], 0)
        # Two unrelated sites claiming the same artist are not coalesced.
        both = registry([{"name": NAME, "url": URL},
                         {"name": NAME, "url": "https://clone.example.org/"}])
        out = research.build(both, DAY,
                             fetch=lambda *a: self.fail("ambiguous"))
        self.assertEqual(out["ambiguousArtistSourcesHeld"], 1)

    def test_explicit_same_origin_homepage_resolves_navigation_not_identity(self):
        home = "https://newact.example.org/"
        hints = [{"name": NAME, "url": URL}, {"name": NAME, "url": home},
                 {"name": NAME, "url": home + "tour"}]
        seen = []
        def fetch(url, cache):
            seen.append(url)
            return PROFILE
        result = research.build(registry(hints), DAY, fetch=fetch)
        self.assertEqual(seen, [home])
        self.assertEqual(result["ambiguousArtistSourcesHeld"], 0)
        self.assertEqual(result["profilesRefreshed"], 1)
        self.assertEqual(result["officialDomainsAuthenticated"], 0)
        self.assertFalse(result["publicationAllowed"])
        for competing in (
            hints + [{"name": NAME, "url": "https://clone.example.org/"}],
            [hints[0], hints[2]],
            hints + [{"name": NAME, "url": "https://other.newact.example.org/"}],
        ):
            out = research.build(registry(competing), DAY,
                                 fetch=lambda *a: self.fail("ambiguous"))
            self.assertEqual(out["ambiguousArtistSourcesHeld"], 1)

    def test_memory_survives_missing_next_day_without_converting_to_authority(self):
        first = research.build(registry(), DAY,
                               fetch=lambda u, cache: PROFILE)
        empty = {"schema": "grossesondes.concert.intake.v1", "items": {}}
        second = research.build(empty, DAY + dt.timedelta(days=1),
                                prior=first, fetch=lambda *a: self.fail("network"))
        self.assertEqual(second["sourcesChecked"], 0)
        self.assertEqual(second["facts"], first["facts"])
        self.assertEqual(second["memoryFactCount"], 1)
        self.assertFalse(second["publicationAllowed"])
        bad = copy.deepcopy(first)
        bad["publicationAllowed"] = True
        with self.assertRaises(ValueError):
            research.build(empty, DAY, prior=bad)

    def test_artist_official_tour_is_hint_not_verified_source(self):
        row = registry([], source="artist_official_tour")
        row["items"]["key"]["candidate"]["sourceUrl"] = URL
        out = research.build(row, DAY, fetch=lambda u, cache: PROFILE)
        self.assertEqual(out["profilesRefreshed"], 1)
        self.assertFalse(next(iter(out["facts"].values()))["officialDomainVerified"])

    def test_rotation_and_bounded_budget(self):
        rows = {}
        for i in range(25):
            lead = registry([{"name": NAME, "url": f"https://artist{i}.example.org/"}])
            lead["items"]["key"]["candidate"]["leadArtist"] = "Act " + str(i)
            lead["items"]["key"]["candidate"]["officialArtistNames"] = ["Act " + str(i)]
            lead["items"]["key"]["candidate"]["artistWebsiteHints"][0]["name"] = "Act " + str(i)
            rows[str(i)] = lead["items"]["key"]
        batch = {"schema": "grossesondes.concert.intake.v1", "items": rows}
        a = research.build(batch, DAY, limit=10, slot=0,
                           fetch=lambda u, cache: PROFILE)
        b = research.build(batch, DAY, limit=10, slot=1,
                           fetch=lambda u, cache: PROFILE)
        self.assertEqual(a["sourcesChecked"], 10)
        self.assertEqual(b["sourcesChecked"], 10)
        self.assertEqual(a["profilesRefreshed"], 0)  # Names do not match profile
        self.assertEqual(b["profilesRefreshed"], 0)
        with self.assertRaises(ValueError):
            research.build(batch, DAY, limit=25)

class DirectoryArtistResearchTests(unittest.TestCase):
    def directory(self, *, wiki=False, **changes):
        item = {"status": "hypothesis", "artistName": NAME,
                "checkedAt": DAY.isoformat(), "publicationAllowed": False,
                "identityVerified": False, "homepageHints": [URL],
                "genres": ["Black Metal"]}
        item.update({"qid": "Q123"} if wiki else
                    {"mbid": "12345678-1234-1234-1234-123456789abc"})
        item.update(changes)
        return {"schema": research.wd.SCHEMA if wiki else research.mb.SCHEMA,
                "publicationAllowed": False, "approvalsProposed": 0,
                "entries": {research.mb.exact(NAME): item}}

    def test_exact_navigation_agreement_is_measured_but_never_authenticates(self):
        args = {"musicbrainz": self.directory(), "wikidata": self.directory(wiki=True)}
        sources, ambiguous = research.candidate_sources(registry(), DAY, **args)
        self.assertEqual(ambiguous, 0)
        self.assertEqual(sources[0]["navigationEvidenceKinds"],
                         ["musicbrainz", "registry", "wikidata"])
        report = research.build(registry(), DAY, fetch=lambda *a: PROFILE, **args)
        self.assertEqual(report["concordantNavigationSources"], 1)
        self.assertEqual(report["concordantNavigationSourcesChecked"], 1)
        self.assertEqual(report["concordantNavigationWithRecentGenreHint"], 1)
        self.assertEqual(report["officialDomainsAuthenticated"], 0)
        self.assertEqual(report["approvalsProposed"], 0)
        self.assertFalse(next(iter(report["facts"].values()))["officialDomainVerified"])
        # Fresh corroboration is measured even during profile cooldown.
        again = research.build(registry(), DAY, prior=report,
                               fetch=lambda *a: self.fail("cooldown"), **args)
        self.assertEqual(again["sourcesChecked"], 0)
        self.assertEqual(again["concordantNavigationWithRecentGenreHint"], 1)

    def test_stale_or_different_directory_url_does_not_corroborate(self):
        for changes in ({"checkedAt": "2026-10-01"},
                        {"homepageHints": ["https://newact.example.org/"]},
                        {"homepageHints": ["https://clone.example.org/music"]},
                        {"identityVerified": True}):
            with self.subTest(changes=changes):
                report = research.build(registry(), DAY, fetch=lambda *a: PROFILE,
                                        musicbrainz=self.directory(**changes))
                self.assertEqual(report["concordantNavigationSources"], 0)
                self.assertEqual(report["concordantNavigationWithRecentGenreHint"], 0)
                self.assertEqual(report["profilesRefreshed"], 1)

    def test_two_directories_are_navigation_only_without_event_hint(self):
        report = research.build(registry([]), DAY, fetch=lambda *a: PROFILE,
                                musicbrainz=self.directory(),
                                wikidata=self.directory(wiki=True))
        self.assertEqual(report["concordantNavigationSources"], 1)
        self.assertEqual(report["concordantNavigationWithRecentGenreHint"], 1)
        self.assertEqual(report["officialDomainsAuthenticated"], 0)
        self.assertFalse(report["publicationAllowed"])

    def test_directory_lead_is_researched_without_importing_directory_genres(self):
        for wiki in (False, True):
            with self.subTest(wiki=wiki):
                kwargs = {"wikidata" if wiki else "musicbrainz": self.directory(wiki=wiki)}
                calls = []
                def fetch(url, cache):
                    calls.append(url)
                    return PROFILE
                result = research.build(registry([]), DAY, fetch=fetch, **kwargs)
                self.assertEqual(calls, [URL])
                self.assertEqual(result["directoryHintSources"], 1)
                self.assertEqual(result["directoryHintSourcesChecked"], 1)
                fact = next(iter(result["facts"].values()))
                self.assertEqual(fact["genres"], ["Death Metal"])
                self.assertFalse(fact["officialDomainVerified"])
                self.assertEqual(result["approvalsProposed"], 0)

    def test_stale_future_forged_mismatched_and_unsafe_directory_rows_ignored(self):
        for changes in (
            {"checkedAt": "2026-10-01"}, {"checkedAt": "2026-11-25"},
            {"identityVerified": True}, {"publicationAllowed": True},
            {"artistName": "Different Act"}, {"mbid": "bad"},
            {"homepageHints": ["https://127.0.0.1/"]},
        ):
            with self.subTest(changes=changes):
                result = research.build(registry([]), DAY,
                    musicbrainz=self.directory(**changes),
                    fetch=lambda *a: self.fail("unsafe or stale hint"))
                self.assertEqual(result["candidateArtistSources"], 0)

    def test_competing_directory_urls_held_but_direct_event_hint_kept(self):
        other = self.directory(wiki=True, homepageHints=["https://clone.example.org/"])
        args = {"musicbrainz": self.directory(), "wikidata": other}
        result = research.build(registry([]), DAY, **args,
                               fetch=lambda *a: self.fail("ambiguous"))
        self.assertEqual(result["ambiguousArtistSourcesHeld"], 1)
        result = research.build(registry(), DAY, **args, fetch=lambda *a: PROFILE)
        self.assertEqual(result["profilesRefreshed"], 1)
        self.assertEqual(result["directoryHintSources"], 0)

    def test_directory_homepage_resolves_same_origin_direct_paths_only(self):
        home = "https://newact.example.org/"
        hints = [{"name": NAME, "url": URL},
                 {"name": NAME, "url": home + "tour"}]
        other = self.directory(wiki=True, homepageHints=["https://clone.example.org/"])
        calls = []
        def fetch(url, cache):
            calls.append(url)
            return PROFILE
        result = research.build(registry(hints), DAY, fetch=fetch,
                                musicbrainz=self.directory(homepageHints=[home]),
                                wikidata=other)
        self.assertEqual(calls, [home])
        self.assertEqual(result["ambiguousArtistSourcesHeld"], 0)
        self.assertEqual(result["profilesRefreshed"], 1)
        self.assertEqual(result["officialDomainsAuthenticated"], 0)
        self.assertEqual(result["approvalsProposed"], 0)
        self.assertFalse(result["publicationAllowed"])
        self.assertFalse(next(iter(result["facts"].values()))["officialDomainVerified"])
        for urls in (["https://clone.example.org/"], [home + "bio"],
                     [home + "?other=1"]):
            out = research.build(registry(hints), DAY,
                musicbrainz=self.directory(homepageHints=urls),
                fetch=lambda *a: self.fail("ambiguous"))
            self.assertEqual(out["ambiguousArtistSourcesHeld"], 1)
        competing = hints + [{"name": NAME, "url": "https://clone.example.org/tour"}]
        out = research.build(registry(competing), DAY,
            musicbrainz=self.directory(homepageHints=[home]),
            fetch=lambda *a: self.fail("competing origins"))
        self.assertEqual(out["ambiguousArtistSourcesHeld"], 1)
        calls.clear()
        research.build(registry(), DAY, fetch=fetch,
                       musicbrainz=self.directory(homepageHints=[home]))
        self.assertEqual(calls, [URL])

    def test_contradictory_structured_profile_cannot_be_hidden_by_biography(self):
        html = PROFILE + PROFILE.replace('"Death Metal"', '"Thrash Metal"') + '<a href="/bio">Bio</a>'
        def fetch(url, cache):
            self.assertEqual(url, URL)
            return html
        result = research.build(registry(), DAY, fetch=fetch)
        self.assertEqual(result["memoryFactCount"], 0)

if __name__ == "__main__":
    unittest.main()
