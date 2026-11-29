"""Dynamic baseline and migration qualification on exact V10/V11 rehearsal bytes."""
import os,base64,zipfile,copy
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from radio_daily_baseline_verify import strict_json
from radio_daily_v9_generator import digest
from radio_production_collection_archive import NAMES,MANIFEST
from radio_production_dynamic_collection import select_accepted,prior_reports,REHEARSAL_SHA,INITIAL_SHA
from radio_production_successor_controller import _sign_bytes
from radio_production_local_publication import public_files
from radio_production_successor_stage import successor_files
from radio_daily_release_context import STATE_FILES

def reject(call,message):
    try:
        call()
    except ValueError as exc:
        assert message in str(exc),str(exc)
    else:
        raise AssertionError("unexpectedly accepted")

def main():
    root=Path(os.environ["RUNNER_TEMP"])
    old=(root/"radio-seed/unsigned-catalogue.json").read_bytes()
    with zipfile.ZipFile(root/"radio-controller-v11.zip") as z:
        new=z.read("unsigned-candidate.json")
    assert digest(old)==REHEARSAL_SHA and digest(new)==INITIAL_SHA
    with zipfile.ZipFile(root/"successor-state.zip") as z:
        assert len(z.namelist())==len(set(z.namelist())) and set(z.namelist())==set(NAMES)|{MANIFEST}
        files={n:z.read(n) for n in NAMES}
        raw=z.read(MANIFEST)
    assert digest(raw)=="30d4ce9b9ccb6bdee008fcd0641d9944fb30a1ddc9dfda89ab4db48b26b70507"
    manifest=strict_json(raw)
    day=manifest["scan_date"]
    key=Ed25519PrivateKey.generate()
    pub=key.public_key().public_bytes_raw()
    pin=dict(public_key=base64.b64encode(pub).decode(),key_id="radio-prod-"+digest(pub)[:24])
    a10=dict(pin,expected_sequence=10,expected_sha=REHEARSAL_SHA)
    p10,_=_sign_bytes(old,a10,key)
    p11,a11=_sign_bytes(new,a10,key)
    objects=Path("radio-audit-source/objects/sha256")
    _,old_files,_=public_files(p10,old,objects,anchor=a10)
    _,new_files=successor_files(old_files,p11,new,objects,old_anchor=a10,new_anchor=a11,
                                  bootstrap_sequence=10,bootstrap_sha=REHEARSAL_SHA)
    class Journal:
        bootstrap_sequence=10
        bootstrap_sha=REHEARSAL_SHA
        pending=None
        record=dict(commit="a"*40,sha256=INITIAL_SHA,sequence=11,pointer_sha256=digest(p11))
        def read(self,expected):
            assert expected=="b"*40
            return dict(accepted=self.record,pending=self.pending,accepted_receipt={"test":True}),{}
        def anchor(self,r):
            return a11
        def validate_receipt(self,receipt,record,*,length):
            assert receipt=={"test":True} and length==len(new)
    j=Journal()
    kwargs=dict(read_head=lambda:"a"*40,read_tree=lambda c:new_files,read_journal_head=lambda:"b"*40)
    chosen=select_accepted(j,"b"*40,**kwargs)
    assert chosen["body"]==new and chosen["anchor"]==a11
    j.pending={"test":True}
    reject(lambda:select_accepted(j,"b"*40,**kwargs),"pending publication")
    j.pending=None
    reject(lambda:select_accepted(j,"b"*40,**dict(kwargs,read_head=lambda:"c"*40)),"ref mismatch")
    j.record=None
    reject(lambda:select_accepted(j,"b"*40,**kwargs),"no independently accepted")
    # Production successor path migrates actual resource-bound observations
    # from an ephemeral-key history, not real production authorization.
    moved,receipt=prior_reports(chosen,files,manifest,day=day,bootstrap_sequence=10,bootstrap_sha=REHEARSAL_SHA)
    assert receipt["mode"]=="migrated"
    assert "decision-preview.json" not in moved and "qualification-dossiers.json" not in moved
    for name in STATE_FILES.values():
        report=strict_json(moved[name])
        assert report["catalogBaselineSha256"]==INITIAL_SHA and report["publicationAllowed"] is False
    # Actual first production seed is V11, so V10 was not a production ancestor.
    retained,initial=prior_reports(chosen,files,manifest,day=day,bootstrap_sequence=11,
                                   bootstrap_sha=INITIAL_SHA,allow_rehearsal_seed=True)
    assert initial["mode"]=="initial_rehearsal_observations_only"
    assert "ledger.json" in retained and "stream-evidence.json" in retained
    assert not set(STATE_FILES.values())&set(retained)
    reject(lambda:prior_reports(chosen,files,manifest,day=day,bootstrap_sequence=11,
             bootstrap_sha=INITIAL_SHA),"not in accepted production history")
    unchanged,report=prior_reports(dict(anchor=a10),files,manifest,day=day,
                                 bootstrap_sequence=10,bootstrap_sha=REHEARSAL_SHA)
    assert unchanged==files and report["mode"]=="unchanged"
    print("RADIO_DYNAMIC_COLLECTION_LOCAL_OK",dict(initial_observations=initial["retained"],
          migrated_reports=receipt["retained"],migration=receipt["migration"],
          pending_blocked=True,unknown_head_blocked=True,no_accepted_blocked=True,
          unchanged_archive_reused=True,production_writes=False))

if __name__=="__main__":
    main()
