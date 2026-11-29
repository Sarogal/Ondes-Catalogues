"""Collect only against the independently accepted production catalogue.

No signing, publishing or state writes. An incomplete transaction blocks
collection until recovery. A rehearsal seed is never a production baseline.
"""
from radio_daily_git_lab_transport import ZERO
from radio_daily_v9_generator import digest,encode
from radio_daily_baseline_verify import strict_json
from radio_production_successor_stage import history
from radio_production_collection_archive import NAMES,OBS,check_reports
from radio_production_state import prepare_state
from radio_daily_release_context import STATE_FILES
from radio_stream_recheck_ledger import parse_day

REHEARSAL_SHA="170386cc58f81e711e41f2526759a06693294e2226dfe115ce930a39ce5f1a5c"
INITIAL_SHA="d28105c34c3fb5ab8937025d24ba2ab511a5f8f9ad001e9c795e0134bb5db7fa"

def select_accepted(journal,expected,*,read_head,read_tree,read_journal_head):
    doc,_=journal.read(expected)
    if doc["pending"] is not None:
        raise ValueError("pending publication must be recovered before collection")
    record=doc["accepted"]
    if record is None:
        raise ValueError("no independently accepted production catalogue")
    commit=record["commit"]
    if read_head()!=commit or read_journal_head()!=expected:
        raise ValueError("accepted production ref mismatch")
    files=read_tree(commit)
    anchor=journal.anchor(record)
    history(files,anchor=anchor,bootstrap_sequence=journal.bootstrap_sequence,
            bootstrap_sha=journal.bootstrap_sha)
    pointer=files["pointer.json"]
    body=files["releases/"+record["sha256"]+".json"]
    if digest(pointer)!=record["pointer_sha256"]:
        raise ValueError("accepted pointer digest mismatch")
    journal.validate_receipt(doc["accepted_receipt"],record,length=len(body))
    if read_head()!=commit or read_journal_head()!=expected:
        raise ValueError("accepted context changed during read")
    return dict(anchor=anchor,commit=commit,journal_commit=expected,
                pointer=pointer,body=body,files=files)

def prior_reports(selected,files,manifest,*,day,bootstrap_sequence,bootstrap_sha,
                  allow_rehearsal_seed=False):
    day=parse_day(day)
    previous_sha=manifest["baseline_sha256"]
    previous_day=parse_day(manifest["scan_date"])
    if previous_day>day:
        raise ValueError("future observation archive")
    check_reports(files,sha=previous_sha,day=previous_day)
    current=selected["anchor"]
    sha=current["expected_sha"]
    seq=current["expected_sequence"]
    if previous_sha==sha:
        return dict(files),dict(mode="unchanged",retained=len(files),rebuilt=[])
    # Raw observations are reusable only without a catalogue-specific binding.
    # Never carry forward derived admission decisions or dossiers.
    retained={n:files[n] for n in OBS if strict_json(files[n]).get("catalogBaselineSha256") is None}
    if (allow_rehearsal_seed is True and seq==bootstrap_sequence==11
        and sha==bootstrap_sha==INITIAL_SHA and previous_sha==REHEARSAL_SHA):
        return retained,dict(mode="initial_rehearsal_observations_only",retained=len(retained),
                             rebuilt=sorted(set(NAMES)-set(retained)))
    if seq<=bootstrap_sequence:
        raise ValueError("previous archive not in accepted production history")
    prior_pointer=selected["files"]["history/"+str(seq-1)+".json"]
    prior_sha=strict_json(prior_pointer)["content_sha256"]
    if previous_sha!=prior_sha:
        raise ValueError("archive must belong to current or immediate accepted predecessor")
    prior_body=selected["files"]["releases/"+prior_sha+".json"]
    old=dict(current,expected_sha=prior_sha,expected_sequence=seq-1)
    migrated,receipt=prepare_state(prior_pointer,prior_body,selected["pointer"],selected["body"],
          old_anchor=old,new_anchor=current,day=day,
          state={k:strict_json(files[n]) for k,n in STATE_FILES.items()})
    retained.update({n:encode(v) for n,v in migrated.items() if n in NAMES})
    return retained,dict(mode="migrated",retained=len(retained),
                         rebuilt=sorted(set(NAMES)-set(retained)),migration=receipt["migration"])
