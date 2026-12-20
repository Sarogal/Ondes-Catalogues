"""Publisher integration: pinned approvals and encyclopedia preview only."""
import copy
import unittest
from unittest.mock import patch

from scripts import concerts_cloud_sync as publisher
from scripts import concert_dynamic_existing_venue as dynamic
from scripts import music_publisher_authenticated_snapshot as snapshot
import test_music_publisher_encyclopedia_event_replay as replay


class PublisherIntegratedMusicPreviewTests(unittest.TestCase):
    def setUp(self):
        self.f = replay.EncyclopediaEventReplayTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.git = self.f.f
        self.approvals = {"schema":publisher.SCHEMA,"approvals":[self.f.signed]}
        self.git.pub.put(snapshot.storage.CATALOGUE_PATH,replay.BASE)
        self.git.public_base = self.git.pub.commit()
        self.git.priv.put("automation/concerts/approved.json",self.approvals)
        self.git.private_base = self.git.priv.commit()
        self.context = self.git.load()
        sources = dict(publisher.NEW_REFERENCE_GEO_SOURCES)
        sources.pop(replay.VENUE_ID,None)
        guard = patch.object(publisher,"NEW_REFERENCE_GEO_SOURCES",sources)
        guard.start()
        self.addCleanup(guard.stop)

    def merge(self, approvals=None, context=True):
        with patch.object(dynamic.official_source,"official_origin",
                   return_value="https://nouveau-domaine-independant.fr/"), \
             patch.object(dynamic,"safe_fetch",return_value=self.f.body):
            return publisher.merge(replay.BASE,replay.BASE,
                  self.approvals if approvals is None else approvals,replay.TODAY,
                  **({"music_snapshot":self.context} if context else {}))

    def test_preview_validates_event_through_existing_publisher(self):
        result, counts = self.merge()
        self.assertEqual(counts["newEvents"],1)
        self.assertEqual(result["events"][-1]["genres"],["heavy metal"])
        self.assertEqual(result["events"][-1]["artistIds"],["new-band"])
        self.assertEqual(self.git.pub.git("status","--porcelain"),"")
        self.assertEqual(self.git.priv.git("status","--porcelain"),"")

    def test_normal_publisher_holds_unactivated_encyclopedia_approval(self):
        _, counts = self.merge(context=False)
        self.assertEqual(counts["newEvents"],0)
        self.assertTrue(counts["held"])

    def test_uncommitted_approval_mutation_is_refused(self):
        bad = copy.deepcopy(self.approvals)
        bad["approvals"][0]["event"]["genres"]=["Black Metal"]
        with self.assertRaises(ValueError):
            self.merge(approvals=bad)

    def test_cli_disallows_publish_mode_with_preview_context(self):
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as output, \
             patch("sys.argv",["publisher","--mode","publish","--output",output,
                              "--music-private-checkout",str(self.git.priv.root)]):
            with self.assertRaisesRegex(ValueError,"preview-only"):
                publisher.main()

    def _run_cli(self, root, mode, name, *, authorize=False, private=True, env=None):
        import datetime as dt
        import json

        class FixedDatetime(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return cls.combine(replay.TODAY, dt.time(12), tzinfo=tz)

        catalogue = self.git.pub.root / snapshot.storage.CATALOGUE_PATH
        reference = root / "reference.json"
        reference.write_text(json.dumps(replay.BASE), encoding="utf-8")
        output = root / name
        argv = ["publisher", "--mode", mode, "--output", str(output)]
        if private:
            argv += ["--music-private-checkout", str(self.git.priv.root)]
        if authorize:
            argv.append("--authorize-music-publish")
        environment = {"GROSSES_ONDES_INTAKE_READ_TOKEN": "fixture",
                       "CLOUD_ENABLED": "", "GROSSES_ONDES_CONCERTS_MUSIC_PUBLISH": ""}
        environment.update(env or {})
        with patch("sys.argv", argv), \
             patch.object(publisher, "ROOT", self.git.pub.root), \
             patch.object(publisher, "CATALOGUE", catalogue), \
             patch.object(publisher, "REFERENCE", reference), \
             patch.object(publisher.dt, "datetime", FixedDatetime), \
             patch.dict("os.environ", environment), \
             patch.object(dynamic.official_source, "official_origin",
                          return_value="https://nouveau-domaine-independant.fr/"), \
             patch.object(dynamic, "safe_fetch", return_value=self.f.body):
            publisher.main()
        return output

    def test_cli_authenticated_preview_is_read_only_and_fail_closed(self):
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory

        catalogue = self.git.pub.root / snapshot.storage.CATALOGUE_PATH
        ledger = self.git.priv.root / "automation/concerts/approved.json"
        before_catalogue = catalogue.read_bytes()
        before_ledger = ledger.read_bytes()
        with TemporaryDirectory() as work:
            root = Path(work)
            output = self._run_cli(root, "preview", "preview")
            report = json.loads((output / "rapport.json").read_text())
            candidate = json.loads((output / "concerts-candidat.json").read_text())
            self.assertTrue(report["encyclopediaPreview"])
            self.assertEqual(report["newEvents"], 1, report.get("held"))
            self.assertEqual(candidate["events"][-1]["artistIds"], ["new-band"])
            self.assertEqual(catalogue.read_bytes(), before_catalogue)
            self.assertEqual(ledger.read_bytes(), before_ledger)
            with self.assertRaisesRegex(ValueError, "preview-only"):
                self._run_cli(root, "publish", "publish")
            self.assertFalse((root / "publish" / "concerts-candidat.json").exists())
            self.assertEqual(catalogue.read_bytes(), before_catalogue)
            self.assertEqual(self.git.pub.git("status", "--porcelain"), "")
            self.assertEqual(self.git.priv.git("status", "--porcelain"), "")

            # A modified checkout must be rejected before producing a candidate.
            ledger.write_bytes(before_ledger + b" ")
            with self.assertRaises(ValueError):
                self._run_cli(root, "preview", "dirty")
            self.assertFalse((root / "dirty" / "concerts-candidat.json").exists())
            self.assertEqual(catalogue.read_bytes(), before_catalogue)

    def test_cli_authenticated_publish_requires_all_opt_ins_and_keeps_private_ledger(self):
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory

        catalogue = self.git.pub.root / snapshot.storage.CATALOGUE_PATH
        ledger = self.git.priv.root / "automation/concerts/approved.json"
        before, private_before = catalogue.read_bytes(), ledger.read_bytes()
        enabled = {"CLOUD_ENABLED": "enabled",
                   "GROSSES_ONDES_CONCERTS_MUSIC_PUBLISH": "enabled"}
        with TemporaryDirectory() as work:
            root = Path(work)
            for n, (mode, authorize, private, env) in enumerate((
                    ("publish", False, True, enabled),
                    ("publish", True, False, enabled),
                    ("preview", True, True, enabled),
                    ("publish", True, True, {"CLOUD_ENABLED": "enabled"}),
                    ("publish", True, True, {"GROSSES_ONDES_CONCERTS_MUSIC_PUBLISH": "enabled"}),
                    ("publish", True, True, dict(enabled, GROSSES_ONDES_INTAKE_READ_TOKEN="")))):
                with self.subTest(n=n), self.assertRaises(ValueError):
                    self._run_cli(root, mode, "refused-"+str(n),
                                  authorize=authorize, private=private, env=env)
                self.assertEqual(catalogue.read_bytes(), before)
                self.assertEqual(ledger.read_bytes(), private_before)
            output = self._run_cli(root, "publish", "publish", authorize=True, env=enabled)
            report = json.loads((output / "rapport.json").read_text())
            self.assertTrue(report["encyclopediaPublicationAuthorized"])
            self.assertFalse(report["encyclopediaPreview"])
            self.assertEqual(report["musicSnapshotPublicBase"], self.git.public_base)
            self.assertEqual(report["musicSnapshotPrivateBase"], self.git.private_base)
            self.assertEqual(report["newEvents"], 1, report.get("held"))
            self.assertEqual(json.loads(catalogue.read_bytes())["events"][-1]["artistIds"], ["new-band"])
            self.assertEqual(catalogue.read_bytes(), (output / "concerts-candidat.json").read_bytes())
            self.assertEqual(ledger.read_bytes(), private_before)
            self.assertEqual(self.git.priv.git("status", "--porcelain"), "")
            self.assertEqual(self.git.pub.git("status", "--porcelain").strip(),
                             "M " + snapshot.storage.CATALOGUE_PATH)

    def test_cli_authenticated_output_cannot_write_into_either_checkout(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        catalogue = self.git.pub.root / snapshot.storage.CATALOGUE_PATH
        before = catalogue.read_bytes()
        with TemporaryDirectory() as work:
            root = Path(work)
            for checkout in (self.git.pub.root, self.git.priv.root):
                target = checkout / "unexpected-output"
                with self.assertRaisesRegex(ValueError, "outside both checkouts"):
                    self._run_cli(root, "preview", target)
                self.assertFalse(target.exists())
            target = root / "symlink"
            target.mkdir()
            (target / "concerts-candidat.json").symlink_to(catalogue)
            with self.assertRaisesRegex(ValueError, "must not follow symlinks"):
                self._run_cli(root, "preview", "symlink")
        self.assertEqual(catalogue.read_bytes(), before)
        self.assertEqual(self.git.pub.git("status", "--porcelain"), "")
        self.assertEqual(self.git.priv.git("status", "--porcelain"), "")

    def test_cli_refuses_private_revision_change_after_real_merge(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        catalogue = self.git.pub.root / snapshot.storage.CATALOGUE_PATH
        before = catalogue.read_bytes()
        actual_merge = publisher.merge
        def race(*args, **kwargs):
            result = actual_merge(*args, **kwargs)
            # Simulate the independent private main transition after validation.
            self.git.priv.put("changed.json", {"revocation": True})
            self.git.priv.commit()
            return result
        with TemporaryDirectory() as work, patch.object(publisher, "merge", side_effect=race):
            with self.assertRaises(ValueError):
                self._run_cli(Path(work), "publish", "race", authorize=True,
                              env={"CLOUD_ENABLED": "enabled",
                                   "GROSSES_ONDES_CONCERTS_MUSIC_PUBLISH": "enabled"})
        self.assertEqual(catalogue.read_bytes(), before)
        self.assertEqual(self.git.pub.git("status", "--porcelain"), "")
        self.assertEqual(self.git.priv.git("status", "--porcelain"), "")

    def test_archive_admission_reaches_candidate_catalogue_without_genre(self):
        import json
        from scripts import music_archive_performer_scope as archive
        name, site = "Archive Band", "https://archive-band.example.org/"
        names = [name, "Unknown One", "Unknown Two"]
        ids = ["archive-band", "unknown-one", "unknown-two"]
        key = archive.editorial.stable_name_key(name)
        profiles = {key: {"facts": {"officialWebsite": {"value": site}}}}
        signed = self.f.signed
        signed["event"].update(title=" + ".join(names), artistIds=ids,
                                genres=[], id="go-c-20270305-archive-band")
        signed["newArtists"] = [{"id": i, "name": n} for i, n in zip(ids, names)]
        signed["officialEvidence"][0].update(
            officialArtistNames=names, checkedFields=list(dynamic.ARCHIVE_CHECKED),
            encyclopediaGenreSource=dynamic.ARCHIVE_SOURCE)
        person = {"@type": "MusicGroup", "name": name}
        self.f.body = replay.page(replay.EVENT, names=names, genres=False).replace(
            json.dumps(person), json.dumps(dict(person, url=site)))
        self.git.priv.put("automation/concerts/approved.json", self.approvals)
        self.git.private_base = self.git.priv.commit()
        self.context = self.git.load()
        with patch.object(archive, "current_profiles", return_value=profiles):
            result, stats = self.merge()
            self.assertEqual(stats["newEvents"], 1, stats.get("held"))
            self.assertEqual(result["events"][-1]["genres"], [])
            self.assertEqual(result["events"][-1]["artistIds"], ids)
            profiles.clear()
            _, stats = self.merge()
            self.assertEqual(stats["newEvents"], 0)
            self.assertTrue(stats["held"])

    def test_committed_archive_optional_identity_fields_and_revocation(self):
        """Real pinned Git objects; no genre, logo, or directory qualification."""
        import json
        from pathlib import Path
        from scripts import music_archive_performer_scope as archive
        name, site, qid = "Akercocke", "https://artist.example.org/", "Q999999999"
        key = archive.editorial.stable_name_key(name)
        names = [name, "Unknown One", "Unknown Two"]
        ids = ["akercocke", "unknown-one", "unknown-two"]
        signed = self.f.signed
        signed["event"].update(title=" + ".join(names), artistIds=ids,
                                genres=[], id="go-c-20270305-akercocke")
        signed["newArtists"] = [{"id": i, "name": n} for i, n in zip(ids, names)]
        signed["officialEvidence"][0].update(
            officialArtistNames=names, checkedFields=list(dynamic.ARCHIVE_CHECKED),
            encyclopediaGenreSource=dynamic.ARCHIVE_SOURCE)
        self.git.priv.put("automation/concerts/approved.json", self.approvals)
        self.git.private_base = self.git.priv.commit()
        self.git.pub.put(snapshot.storage.FESTIVAL_HISTORY_PATH,
                         {"schema": 2, "knownFestivals": []})
        path = snapshot.storage.LICENSED_HELLFEST_PATH
        self.git.pub.put(path, json.loads(
            (Path(__file__).resolve().parents[1] / path).read_text()))

        def fact(value):
            return {"value": value, "sources": [site],
                    "reviewedAt": replay.TODAY.isoformat()}

        def profile(facts):
            self.git.pub.put(snapshot.storage.MANUAL_EDITORIAL_PROFILES_PATH,
                {"schema": archive.editorial.SCHEMA, "profiles": {
                    key: {"archiveName": name, "facts": facts}}})
            self.git.public_base = self.git.pub.commit()
            self.context = self.git.load()

        original = {"@type": "MusicGroup", "name": name}
        page = replay.page(replay.EVENT, names=names, genres=False)

        def body(**fields):
            self.f.body = page.replace(json.dumps(original),
                                       json.dumps(dict(original, **fields)))

        def accepted():
            result, stats = self.merge()
            self.assertEqual(stats["newEvents"], 1, stats.get("held"))
            self.assertEqual(result["events"][-1]["genres"], [])
            self.assertEqual(result["events"][-1]["artistIds"], ids)

        def held():
            _, stats = self.merge()
            self.assertEqual(stats["newEvents"], 0)
            self.assertTrue(stats["held"])

        link = "https://www.wikidata.org/wiki/" + qid
        profile({"officialWebsite": fact(site), "wikidataId": fact(qid)})
        body(url=site)
        accepted()
        # Real archive, real private approval, real Publisher CLI; only the
        # controlled venue response and remote HEAD transport are simulated.
        from tempfile import TemporaryDirectory
        catalogue = self.git.pub.root / snapshot.storage.CATALOGUE_PATH
        before = catalogue.read_bytes()
        with TemporaryDirectory() as work:
            output = self._run_cli(Path(work), "preview", "archive")
            report = json.loads((output / "rapport.json").read_text())
            candidate = json.loads((output / "concerts-candidat.json").read_text())
            self.assertEqual(report["newEvents"], 1, report.get("held"))
            self.assertEqual(candidate["events"][-1]["genres"], [])
            self.assertEqual(candidate["events"][-1]["artistIds"], ids)
            self.assertEqual(catalogue.read_bytes(), before)
            self.assertEqual(self.git.pub.git("status", "--porcelain"), "")
            self.assertEqual(self.git.priv.git("status", "--porcelain"), "")
        body(url=site, sameAs="https://www.wikidata.org/wiki/Q8")
        held()
        body(sameAs=link)
        accepted()
        profile({"wikidataId": fact(qid)})
        body(sameAs=link)
        accepted()  # No officialWebsite needed for independently bound ID.
        body()
        held()      # Admission alone is not identity evidence.
        body(sameAs=link)
        state = copy.deepcopy(self.context._single)
        state["revoked"] = sorted(set(state["revoked"]) | {"wikidata:" + qid})
        self.git.priv.put(snapshot.memories.SINGLE_TARGET, state)
        self.git.private_base = self.git.priv.commit()
        self.context = self.git.load()
        held()
