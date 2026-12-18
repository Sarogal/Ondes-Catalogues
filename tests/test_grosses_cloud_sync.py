import hashlib
import json
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from grossesondes_cloud_sync import (safe_target, build_candidate, load_production,
                                   future_map_coverage)
from test_grosses_stage import fixtures
from test_grosses_future_geo_publisher import ROW, page, review

class CloudSyncTests(unittest.TestCase):
    def test_future_map_coverage_tracks_coordinates_and_visibility_separately(self):
        rows=[
            {"slug":"x","startDate":"2027-06-01","city":"Paris",
             "lat":48.85,"lon":2.35},                  # flag absent
            {"slug":"y","startDate":"2027-07-01","city":None,
             "lat":None,"lon":None,"showOnMap":False},
            {"slug":"z","startDate":"2027-07-02","city":"Lyon",
             "lat":45.76,"lon":4.84,"showOnMap":False},
            {"slug":"a","startDate":"2027-08-01","city":"Lille",
             "lat":50.63,"lon":3.06,"showOnMap":True},
            {"slug":"old","startDate":"2026-10-01","city":"Paris",
             "lat":48.85,"lon":2.35},
            {"slug":"unknown","startDate":None},
        ]
        metrics=future_map_coverage(
            {"schema":1,"festivals":rows},"2026-11-20")
        self.assertEqual(metrics, {
            "dated_future_editions":4,"undated_catalogue_editions":1,
            "coordinates_present":3,"coordinates_missing":1,
            "explicitly_hidden":2,"explicitly_visible_flag":1,
            "visibility_flag_absent":1,
            "coordinates_present_not_explicitly_hidden":2,"city_missing":1,
        })
        self.assertEqual(rows[0]["showOnMap"] if "showOnMap" in rows[0]
                         else None, None)

    def test_future_map_coverage_invalid_coordinates_are_not_pins(self):
        rows=[
            {"startDate":"2027-01-01","lat":float("nan"),"lon":3},
            {"startDate":"2027-01-02","lat":True,"lon":3},
            {"startDate":"2027-01-03","lat":95,"lon":3},
            {"startDate":"2027-01-04","lat":43,"lon":190},
        ]
        got=future_map_coverage(
            {"schema":1,"festivals":rows},"2026-11-20")
        self.assertEqual(got["coordinates_missing"],4)
        self.assertEqual(got["coordinates_present"],0)
        with self.assertRaises(ValueError):
            future_map_coverage({"schema":1,"festivals":[
                {"startDate":"not-a-date"}]},"2026-11-20")
        with self.assertRaises(ValueError):
            future_map_coverage({"schema":2,"festivals":[]},"2026-11-20")

    def test_initial_change_allowed(self):
        c,h,p=fixtures()
        candidate=dict(c,festivals=[dict(e) for e in c["festivals"]])
        candidate["festivals"][1]["lineup"]=candidate["festivals"][1]["lineup"]+["Vanaheim"]
        self.assertTrue(safe_target(c,candidate,c))
    def test_second_run_no_content_change(self):
        c,h,p=fixtures()
        candidate=dict(c,festivals=[dict(e) for e in c["festivals"]])
        candidate["festivals"][1]["lineup"]=candidate["festivals"][1]["lineup"]+["Vanaheim"]
        self.assertFalse(safe_target(c,candidate,candidate))
    def test_public_tampering_fails(self):
        c,h,p=fixtures()
        live=dict(c,festivals=[dict(e) for e in c["festivals"]])
        live["festivals"][0]["name"]="Nouveau nom non autorisé"
        with self.assertRaises(ValueError):safe_target(c,c,live)
    def test_delete_fails(self):
        c,h,p=fixtures()
        new=dict(c,festivals=c["festivals"][1:])
        with self.assertRaises(ValueError):safe_target(c,new,c)
    def test_unknown_addition_fails(self):
        c,h,p=fixtures()
        live=dict(c,festivals=c["festivals"]+[{"slug":"unknown-2027","name":"inconnu"}])
        with self.assertRaises(ValueError):safe_target(c,c,live)
    def test_reorder_fails(self):
        c,h,p=fixtures()
        new=dict(c,festivals=list(reversed(c["festivals"])))
        with self.assertRaises(ValueError):safe_target(c,new,c)
    def test_mirror_history_change_fails(self):
        c,h,p=fixtures()
        different=dict(h,knownFestivals=h["knownFestivals"][:-1])
        with self.assertRaises(ValueError):
            build_candidate({"festivals.json":c,"festival-history.json":h},
                            {"festivals.json":c,"festival-history.json":different},
                            p,{},"2026-10-29")
    def test_integrated_signed_publisher_adds_and_preserves_only_proven_geo(self):
        c,h,p=fixtures()
        c["festivals"][0]=dict(ROW)
        snapshot={"festivals.json":c,"festival-history.json":h}
        out,result=build_candidate(
            snapshot, snapshot, p, {}, "2026-11-21",
            trusted_published=True, geo_review=review(),
            geo_fetcher=lambda url: page()
        )
        self.assertEqual(result["future_geo_publisher"]["accepted_geo_updates"],
                         [ROW["slug"]])
        self.assertTrue(result["changed"])
        self.assertTrue(out["festivals"][0]["showOnMap"])
        self.assertEqual(out["festivals"][0]["geoSource"],ROW["officialSite"])
        self.assertEqual(c["festivals"][0]["lat"], None)
        after, second=build_candidate(
            snapshot, {"festivals.json":out,"festival-history.json":h},
            p,{}, "2026-11-22", trusted_published=True,
            geo_review=review(as_of="2026-11-22"),
            geo_fetcher=lambda _: self.fail("Re-fetch forbidden on already pinned edition")
        )
        self.assertFalse(second["changed"])
        self.assertEqual(after, out)


    def test_retired_public_domain_is_removed_by_signed_publisher_and_not_restored(self):
        from copy import deepcopy
        c,h,p=fixtures()
        p["updates"], p["additions"] = [], []
        row=c["festivals"][-1]
        row.update(officialSite="https://kiosqnrock.fr/",
                   source="https://www.tourisme-gers.com/festival/",
                   lineup=["Fixture Band"], price="Gratuit")
        snapshot={"festivals.json":c,"festival-history.json":h}
        before=deepcopy(snapshot)
        today="2026-12-18"
        out,report=build_candidate(snapshot,snapshot,p,{},today,trusted_published=True)
        self.assertTrue(report["changed"])
        self.assertEqual(report["retired_public_links"],
                         [{"slug":row["slug"],"fields":["officialSite"]}])
        self.assertEqual(out["generatedAt"],today)
        expected=deepcopy(c["festivals"])
        expected[-1]["officialSite"]=None
        self.assertEqual(out["festivals"],expected)
        self.assertEqual(snapshot,before)
        live={"festivals.json":out,"festival-history.json":h}
        second,report2=build_candidate(snapshot,live,p,{},"2026-12-19",trusted_published=True)
        self.assertFalse(report2["changed"])
        self.assertEqual(report2["retired_public_links"],[])
        self.assertEqual(second,out)

    def test_original_snapshot_hash_matches(self):
        c,h,p=fixtures()
        raws={
            "festivals.json":json.dumps(c).encode("utf-8"),
            "festival-history.json":json.dumps(h).encode("utf-8")
        }
        urls={"festivals.json":"https://grosses-ondes.fr/data/festivals.json",
              "festival-history.json":"https://grosses-ondes.fr/data/festival-history.json"}
        manifest={"sources":{k:{"url":url,
                                   "sha256":hashlib.sha256(raws[k]).hexdigest(),
                                   "count":len(c["festivals"] if k=="festivals.json" else h["knownFestivals"])}
                             for k,url in urls.items()}}
        lookup={url:raws[k] for k,url in urls.items()}
        result=load_production(manifest,lambda url:lookup[url])
        self.assertEqual(len(result["festivals.json"]["festivals"]),100)
        lookup[urls["festivals.json"]]+=b" "
        with self.assertRaises(ValueError):
            load_production(manifest,lambda url:lookup[url])
    def test_reviewed_site_deployment_retains_original_patch_authority(self):
        from grossesondes_cloud_sync import SOURCES, git_blob_sha
        c,h,_=fixtures()
        originals = {"festivals.json":c,"festival-history.json":h}
        newer = {"festivals.json":dict(c, generatedAt="2026-11-30"),
                 "festival-history.json":dict(h, updatedAt="2026-11-30")}
        old_raw = {n:json.dumps(d).encode() for n,d in originals.items()}
        live_raw = {n:json.dumps(d).encode() for n,d in newer.items()}
        manifest={"sources":{}, "approvedSiteDeployment":{"sources":{}}}
        urls={}
        for n,url,key,_ in SOURCES:
            urls[url]=n
            manifest["sources"][n]={"url":url,"sha256":hashlib.sha256(old_raw[n]).hexdigest(),
                                    "count":len(originals[n][key])}
            manifest["approvedSiteDeployment"]["sources"][n]={
                "sha256":hashlib.sha256(live_raw[n]).hexdigest(),
                "gitBlobSha":git_blob_sha(live_raw[n]),"count":len(newer[n][key])}
        def load():
            return load_production(manifest,lambda url:live_raw[urls[url]],
                                   reference_reader=lambda n:old_raw[n])
        self.assertEqual(load(),originals)
        name="festivals.json"
        saved=live_raw[name]
        # An unknown byte change, even harmless whitespace, still fails.
        live_raw[name]=saved+b" "
        with self.assertRaises(ValueError):
            load()
        live_raw[name]=old_raw[name]
        with self.assertRaisesRegex(ValueError,"générations mélangées"):
            load()
        live_raw[name]=saved
        # The local historical reference cannot be silently tampered with.
        original=old_raw[name]
        old_raw[name]=original+b" "
        with self.assertRaisesRegex(ValueError,"référence historique locale altérée"):
            load()
        old_raw[name]=original
        # An independent blob hash remains mandatory, as does the reviewed count.
        entry=manifest["approvedSiteDeployment"]["sources"][name]
        blob=entry["gitBlobSha"]
        entry["gitBlobSha"]="0"*40
        with self.assertRaises(ValueError):
            load()
        entry["gitBlobSha"]=blob
        entry["count"]+=1
        with self.assertRaises(ValueError):
            load()

    def test_archived_real_reference_matches_original_manifest(self):
        from grossesondes_cloud_sync import HISTORICAL_REFERENCE, SOURCES, MANIFEST
        manifest=json.loads(MANIFEST.read_text(encoding="utf-8"))
        for name,url,key,version in SOURCES:
            raw=(HISTORICAL_REFERENCE/name).read_bytes()
            self.assertEqual(hashlib.sha256(raw).hexdigest(),manifest["sources"][name]["sha256"])
            data=json.loads(raw.decode("utf-8-sig"))
            self.assertEqual(data["schema"],version)
            self.assertEqual(len(data[key]),manifest["sources"][name]["count"])

    def test_production_read_retries_transient_503_and_preserves_reference(self):
        from unittest.mock import Mock, patch
        from urllib.error import HTTPError
        from grossesondes_cloud_sync import SOURCES
        c, h, _ = fixtures()
        raw = [json.dumps(doc).encode("utf-8") for doc in (c, h)]
        manifest = {"sources": {
            filename: {"url": url, "sha256": hashlib.sha256(body).hexdigest(),
                       "count": len(doc[key])}
            for (filename, url, key, _), body, doc in zip(SOURCES, raw, (c, h))}}
        def response(url, body):
            res = Mock(status=200)
            res.geturl.return_value = url
            res.read.return_value = body
            from unittest.mock import MagicMock
            cm = MagicMock()
            cm.__enter__.return_value = res
            return cm
        first, second = [row[1] for row in SOURCES]
        unavailable = HTTPError(first, 503, "Unavailable", None, None)
        with patch("grossesondes_cloud_sync.urlopen",
                   side_effect=[unavailable, response(first, raw[0]), response(second, raw[1])]) as network, patch(
                       "grossesondes_cloud_sync.sleep") as pause:
            self.assertEqual(load_production(manifest), dict(zip(
                [row[0] for row in SOURCES], (c, h))))
            self.assertEqual(network.call_count, 3)
            pause.assert_called_once_with(2)
        with patch("grossesondes_cloud_sync.urlopen",
                   side_effect=[unavailable, response(first, raw[0] + b" ")]) as network, patch(
                       "grossesondes_cloud_sync.sleep"):
            with self.assertRaises(ValueError):
                load_production(manifest)
            self.assertEqual(network.call_count, 2)

    def test_production_read_retry_is_bounded_and_refuses_other_status(self):
        from unittest.mock import Mock, MagicMock
        from urllib.error import HTTPError
        from grossesondes_cloud_sync import read_production_bytes, CAL_URL
        for code, attempts in ((503, 3), (429, 1), (403, 1), (404, 1)):
            opener = Mock(side_effect=HTTPError(CAL_URL, code, "Unavailable", None, None))
            sleeper = Mock()
            with self.assertRaises(HTTPError):
                read_production_bytes(CAL_URL, opener=opener, sleeper=sleeper)
            self.assertEqual(opener.call_count, attempts)
            self.assertEqual(sleeper.call_count, attempts - 1)
        opener = MagicMock()
        opener.return_value.__enter__.return_value.status = 200
        opener.return_value.__enter__.return_value.geturl.return_value = "https://other.fr/data.json"
        sleeper = Mock()
        with self.assertRaises(ValueError):
            read_production_bytes(CAL_URL, opener=opener, sleeper=sleeper)
        opener.assert_called_once()
        sleeper.assert_not_called()

    def test_candidate_conserves_170_archives(self):
        c,h,p=fixtures()
        sources={"muscadeath":"muscadeath rendez vous en 2027",
                 "autfest":"autfest 2027 lievin ultra vomit septicflesh tagada jones vanaheim hope as a weapon"}
        out,report=build_candidate(
            {"festivals.json":c,"festival-history.json":h},
            {"festivals.json":c,"festival-history.json":h},
            p,sources,"2026-10-29"
        )
        self.assertTrue(report["changed"])
        self.assertEqual(report["candidate_total"],101)
        self.assertTrue(report["unchanged_history"])
        self.assertEqual(report["unmodified_festivals"],99)
        self.assertEqual(len(out["festivals"]),101)
    def test_no_proof_gives_no_candidate_change(self):
        c,h,p=fixtures()
        out,report=build_candidate(
            {"festivals.json":c,"festival-history.json":h},
            {"festivals.json":c,"festival-history.json":h},
            p,{},"2026-10-29"
        )
        self.assertFalse(report["changed"])
        self.assertEqual(out["generatedAt"],"2026-10-25")
    def test_no_perpetual_last_verified_increment(self):
        c,h,p=fixtures()
        sources={"autfest":"autfest 2027 lievin ultra vomit septicflesh tagada jones vanaheim hope as a weapon"}
        out,report=build_candidate(
            {"festivals.json":c,"festival-history.json":h},
            {"festivals.json":c,"festival-history.json":h},
            p,sources,"2026-11-10"
        )
        autfest=next(e for e in out["festivals"] if e["slug"]=="autfest-2027")
        self.assertEqual(autfest["lastVerified"],"2026-10-29")

if __name__=="__main__":
    unittest.main()
