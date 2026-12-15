"""Offline tests of logo source planning and explicit logo extraction."""
import datetime as dt
import json
import unittest

import music_logo_source_discovery as discovery
import music_visual_reference_inventory as inventory

DAY = dt.date(2026, 12, 15)
MBID = "11111111-1111-4111-8111-111111111111"
URL = "https://band.example/press"


def sources():
    def local(ident, status, urls):
        return {"artistId": ident, "name": "Band" if ident == "band" else ident,
                "aliases": [], "publicationAllowed": False, "status": "catalogue_identity",
                "officialSourceUrls": urls, "editorialEligibility": {
                    "status": status, "scope": "artist_music_only",
                    "eventPublicationAllowed": False,
                    "basis": ["verified_individual_genre"] if status == "accepted" else []}}
    c = {"schema": "grossesondes.concert.artist-encyclopedia.v1",
         "publicationAllowed": False, "approvalsProposed": 0, "asOf": DAY.isoformat(),
         "artists": {"band": local("band", "accepted", [URL]),
                     "missing": local("missing", "accepted", []),
                     "outside": local("outside", "pending", [URL])}}
    i = {"schema": "grossesondes.music.international-admissions.v1",
         "eventPublicationAllowed": False, "revokedWikidataIds": [],
         "revokedMusicBrainzIds": [], "artists": {"Q1": {
             "wikidataId": "Q1", "musicbrainzId": MBID, "name": "Group",
             "artistType": "Group", "evidenceKind": "reciprocal_international_directory_genre",
             "genreQids": ["Q132438"], "genres": ["black metal"],
             "scope": "artist_music_only", "status": "accepted",
             "eventPublicationAllowed": False, "admittedAt": DAY.isoformat()}}}
    return c, i


def html(*nodes):
    return '<script type="application/ld+json">' + json.dumps(list(nodes)) + '</script>'


def node(**changes):
    return {"@type": "MusicGroup", "name": "Band", "logo": "/logo.svg", **changes}


def claim(prop, datatype, value, rank="normal"):
    return {"rank": rank, "mainsnak": {"property": prop, "snaktype": "value",
            "datatype": datatype, "datavalue": {"type": "string", "value": value}}}


def entity(**changes):
    return {"id": "Q1", "claims": {
        "P434": [claim("P434", "external-id", MBID)],
        "P154": [claim("P154", "commonsMedia", "Band logo.svg")],
        "P18": [claim("P18", "commonsMedia", "Band photo.jpg")], **changes}}


class LogoSourceDiscoveryTests(unittest.TestCase):
    def test_scoped_plan(self):
        plan = discovery.plan(*sources(), today=DAY)
        self.assertEqual(plan["eligibleArtistReferences"], 3)
        self.assertEqual(plan["localArtistsWithoutOfficialSource"], 1)
        self.assertEqual([x["artistReference"] for x in plan["tasks"]], ["band", "Q1"])

    def test_official_explicit_group_logo_not_photo_or_generic_site_logo(self):
        c, i = sources()
        rows = discovery.official_logo_candidates(c, i, artist_id="band", actual_url=URL,
            html=html(node(image="/photo.jpg"), {"@type": "Organization", "logo": "/sponsor.png"}),
            today=DAY)
        self.assertEqual([r["imageUrl"] for r in rows], ["https://band.example/logo.svg"])
        self.assertIsNone(rows[0]["sha256"])
        self.assertEqual(rows[0]["rightsStatus"], "unknown")
        self.assertEqual(len(inventory.add(inventory.empty(), rows,
                         encyclopedia=c, international=i, today=DAY)["references"]), 1)

    def test_unqualified_and_unregistered_source_refused(self):
        for artist, url in (("outside", URL), ("band", "https://other.example/")):
            with self.assertRaises(ValueError):
                discovery.official_logo_candidates(*sources(), artist_id=artist, actual_url=url,
                    html=html(node()), today=DAY)

    def test_ambiguous_or_non_group_or_no_logo_returns_nothing(self):
        for body in (html(node(), node(logo="/other.svg")),
                     html(node(**{"@type": "Person"})), html(node(logo=None, image="/photo.jpg"))):
            self.assertEqual(discovery.official_logo_candidates(*sources(), artist_id="band",
                actual_url=URL, html=body, today=DAY), [])

    def test_wikidata_exact_group_p154_only(self):
        rows = discovery.wikidata_logo_candidates(*sources(), qid="Q1", entity=entity(), today=DAY)
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["imageUrl"].endswith("/Band_logo.svg"))
        self.assertEqual(rows[0]["sourcePage"], "https://www.wikidata.org/wiki/Q1")
        self.assertEqual(rows[0]["rightsStatus"], "unknown")

    def test_wikidata_bad_identity_and_unsafe_or_deprecated_filename(self):
        with self.assertRaises(ValueError):
            discovery.wikidata_logo_candidates(*sources(), qid="Q1",
                entity=entity(P434=[]), today=DAY)
        rows = discovery.wikidata_logo_candidates(*sources(), qid="Q1", today=DAY,
            entity=entity(P154=[claim("P154", "commonsMedia", "../bad.svg"),
                               claim("P154", "commonsMedia", "old.svg", "deprecated")]))
        self.assertEqual(rows, [])


if __name__ == "__main__":
    unittest.main()
