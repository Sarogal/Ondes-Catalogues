"""Tests de l'audit national : aucun accès réseau."""
import copy
from collections import Counter
import json
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import audit_sources as audit

class VenueAuditTests(unittest.TestCase):
    def setUp(self):
        self.registry=json.loads((Path(__file__).resolve().parent/"venues-national.json").read_text(encoding="utf-8"))
        self.sources=json.loads((Path(__file__).resolve().parent/"sources.json").read_text(encoding="utf-8"))

    def test_ids_uniques_et_repartition_coherente_independamment_du_nombre(self):
        rows=audit.load_registry(self.registry)
        self.assertEqual(len({v["id"] for v in rows}),len(rows))
        self.assertEqual(Counter(v["sourceType"] for v in rows),self.registry["counts"])
        tampered=copy.deepcopy(self.registry)
        duplicate=dict(tampered["venues"][0])
        tampered["venues"].append(duplicate)
        tampered["counts"][duplicate["sourceType"]]+=1
        with self.assertRaises(ValueError):
            audit.load_registry(tampered)
        tampered=copy.deepcopy(self.registry)
        tampered["counts"]["official"]+=1
        with self.assertRaises(ValueError):
            audit.load_registry(tampered)
        tampered=copy.deepcopy(self.registry)
        tampered["venues"][0]["sourceType"]="unverified_trust"
        tampered["counts"]=dict(Counter(v["sourceType"] for v in tampered["venues"]))
        with self.assertRaises(ValueError):
            audit.load_registry(tampered)

    def test_registre_extensible_et_budget_audit_independant(self):
        expanded=copy.deepcopy(self.registry)
        previous_size=len(expanded["venues"])
        extra=max(1,audit.MAX_AUDIT_BATCH+25-previous_size)
        for i in range(extra):
            expanded["venues"].append({"id":f"synthetic-new-venue-{i}",
                "name":f"Salle de test {i}","city":"Lyon","department":"69",
                "priority":"P2","sourceType":"official","enabled":False,
                "verifiedAgendaUrl":f"https://venue-{i}.example/agenda/"})
        expanded["counts"]=dict(Counter(v["sourceType"] for v in expanded["venues"]))
        rows=audit.load_registry(expanded)
        self.assertEqual(len(rows),previous_size+extra)
        self.assertGreater(len(rows),audit.MAX_AUDIT_BATCH)
        audited=[];offset=0
        while offset is not None:
            batch,metadata=audit.audit_batch(rows,offset)
            self.assertLessEqual(len(batch),audit.MAX_AUDIT_BATCH)
            self.assertEqual(metadata["inventoryCount"],len(rows))
            self.assertFalse(metadata["completeInventory"])
            audited.extend(batch)
            offset=metadata["nextOffset"]
        self.assertEqual(audited,rows)
        with self.assertRaises(ValueError):
            audit.analyze(rows,self.sources)
        self.assertFalse(any(v["enabled"] for v in rows[previous_size:]))
        for offset,limit in [(-1,1),(len(rows),1),(0,0),(0,audit.MAX_AUDIT_BATCH+1)]:
            with self.assertRaises(ValueError):
                audit.audit_batch(rows,offset,limit)

    def test_annuaire_ne_deviens_jamais_agenda_officiel(self):
        x={"id":"new-directory-lead","name":"Salle inconnue","city":"Lyon",
           "department":"69","sourceType":"directory","sourceUrl":"https://directory.example/room"}
        row=audit.inspect(x,{})
        self.assertEqual(row["status"],"third_party_lead_only")
        self.assertFalse(row["monitoringProven"])
        self.assertFalse(row["publicationAllowed"])

    def test_salle_du_catalogue_source_manquante(self):
        x={"id":"existing-room","name":"Salle sans agenda","city":"Lyon",
           "department":"69","sourceType":"existing"}
        row=audit.inspect(x,{})
        self.assertEqual(row["status"],"missing_official_agenda")

    def test_agendas_identifies_https_sans_nombre_fige(self):
        found=[v for v in self.registry["venues"] if v.get("verifiedAgendaUrl")]
        self.assertTrue(found)
        self.assertTrue(all(v["verifiedAgendaUrl"].startswith("https://") for v in found))
        self.assertFalse(any(v.get("publish_automatically") for v in self.sources["venues"]))

    def test_programmation_mixte_arenes_sans_autorite_de_publication(self):
        venue=next(v for v in self.registry["venues"] if v["id"]=="salle-arenes-nimes-30")
        self.assertEqual((venue["city"], venue["department"], venue["sourceType"]),("Nîmes","30","official"))
        self.assertFalse(venue["enabled"])
        source=next(v for v in self.sources["venues"] if v["id"]=="official-20261231-arenes-nimes-programme")
        self.assertEqual(venue["verifiedAgendaUrl"],source["url"])
        self.assertEqual(source["kind"],"official_fixed_venue_programme_review")
        self.assertIs(source["publish_automatically"],False)

    def test_signaux_flux(self):
        parser=audit.Signals()
        parser.feed('<link rel="alternate" type="application/rss+xml" href="/rss"/>'
                    '<a href="/concerts/calendrier.ics">ICS</a>'
                    '<a href="/concert/test">Concert</a>')
        self.assertEqual(len(parser.rss),1)
        self.assertEqual(len(parser.ics),1)
        self.assertEqual(parser.events,1)

    def test_rapport_partiel_indique_suite(self):
        rows,batch=audit.audit_batch(audit.load_registry(self.registry),limit=1)
        with tempfile.TemporaryDirectory() as folder:
            result=audit.save(Path(folder),[{"id":rows[0]["id"],"name":rows[0]["name"],
                "department":rows[0]["department"],"status":"third_party_lead_only"}],batch)
            self.assertEqual(result["batch"]["nextOffset"],1)
            self.assertEqual(result["batch"]["inventoryCount"],len(self.registry["venues"]))
            self.assertFalse(result["batch"]["completeInventory"])
            self.assertTrue(result["publishesNothing"])

    def test_rapport_sans_publication(self):
        with tempfile.TemporaryDirectory() as folder:
            result=audit.save(Path(folder),[{"id":"a","name":"S", "department":"34",
                                            "status":"third_party_lead_only"}])
            self.assertTrue(result["publishesNothing"])
            self.assertTrue((Path(folder)/"RAPPORT_AUDIT.md").is_file())
            self.assertEqual(result["count"],1)

if __name__=="__main__":
    unittest.main()
