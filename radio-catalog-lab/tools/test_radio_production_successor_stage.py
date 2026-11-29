import copy
import unittest
from radio_daily_v9_generator import digest
from radio_daily_git_lab_transport import LocalGitLabTransport
from radio_production_local_publication import public_files,REF
from radio_production_successor_stage import successor_files,stage_successor
from test_radio_daily_baseline_selection import signed
import test_radio_production_local_publication as fixtures

class ProductionSuccessorTests(unittest.TestCase):
    setUp=fixtures.ProductionLocalPublicationTests.setUp
    def materials(self):
        old=self.anchor
        _,accepted,_=public_files(self.pointer,self.body,self.objects,anchor=old)
        new=copy.deepcopy(self.doc)
        new["release_sequence"]=11
        new["stations"][0]["display_name"]="Updated station"
        p,b=signed(new,self.key,old["key_id"])
        anchor=dict(old,expected_sequence=11,expected_sha=digest(b))
        return accepted,p,b,dict(old_anchor=old,new_anchor=anchor,bootstrap_sequence=10,bootstrap_sha=old["expected_sha"])
    def test_stage_keeps_old_pointer_and_history(self):
        accepted,p,b,args=self.materials()
        git=LocalGitLabTransport(self.repo)
        base=git._stage(accepted,"0"*40)
        resources,final=successor_files(accepted,p,b,self.objects,**args)
        root,head=stage_successor(git,base,accepted,p,b,self.objects,**args)
        self.assertEqual(git._git("show",root+":pointer.json"),self.pointer)
        self.assertEqual(git._git("show",head+":pointer.json"),p)
        self.assertEqual(git._git("show",head+":history/10.json"),self.pointer)
        self.assertEqual(git._git("rev-list","--parents","-n","1",head).decode().split(),[head,root])
        self.assertIsNone(git._git("rev-parse","--verify","--quiet",REF,allow_missing=True))
        self.assertEqual(set(resources)-set(accepted),{"releases/"+digest(b)+".json"})
    def test_tampered_old_history_refused(self):
        accepted,p,b,args=self.materials()
        accepted["history/10.json"]+=b" "
        with self.assertRaises(ValueError):
            successor_files(accepted,p,b,self.objects,**args)
    def test_missing_old_body_refused(self):
        accepted,p,b,args=self.materials()
        del accepted["releases/"+digest(self.body)+".json"]
        with self.assertRaises(ValueError):
            successor_files(accepted,p,b,self.objects,**args)
    def test_no_change_refused(self):
        accepted,p,b,args=self.materials()
        new=copy.deepcopy(self.doc)
        new["release_sequence"]=11
        p,b=signed(new,self.key,self.anchor["key_id"])
        args["new_anchor"]["expected_sha"]=digest(b)
        with self.assertRaisesRegex(ValueError,"artificial"):
            successor_files(accepted,p,b,self.objects,**args)
    def test_skipped_sequence_refused(self):
        accepted,p,b,args=self.materials()
        args["new_anchor"]["expected_sequence"]=12
        with self.assertRaisesRegex(ValueError,"immediate"):
            successor_files(accepted,p,b,self.objects,**args)
