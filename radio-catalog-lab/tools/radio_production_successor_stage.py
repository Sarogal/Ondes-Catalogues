"""Stage a production successor without changing any remote or local ref.

Immutable history and assets are retained. The resource commit still exposes
the accepted pointer; only the exact direct child activates the successor.
Artwork changes are not authorized by this module.
"""
from radio_daily_baseline_verify import strict_json
from radio_daily_v9_generator import digest,check_catalog
from radio_daily_git_lab_transport import LocalGitLabTransport,OID,ZERO
from radio_daily_git_lab_reader import HISTORY,RELEASE,ARTWORK
from radio_daily_logo_plan import EXTENSIONS
from radio_daily_publication_simulator import check_logo
from radio_production_trust import verify_release
from radio_production_local_publication import public_files
from radio_production_deterministic_stage import deterministic_stage


def history(files,*,anchor,bootstrap_sequence,bootstrap_sha):
    seq=anchor["expected_sequence"]
    if type(bootstrap_sequence) is not int or not 9<=bootstrap_sequence<=seq:
        raise ValueError("invalid bootstrap sequence")
    if not isinstance(files,dict) or len(files)>12000 or sum(len(v) for v in files.values())>128*1024*1024:
        raise ValueError("invalid accepted snapshot budget")
    histories={p for p in files if HISTORY.fullmatch(p)}
    if len(histories)!=seq-bootstrap_sequence+1:
        raise ValueError("incomplete accepted history")
    required={"pointer.json"}
    previous=None
    for n in range(bootstrap_sequence,seq+1):
        hp="history/"+str(n)+".json"
        pointer=files.get(hp)
        if pointer is None:
            raise ValueError("missing accepted history")
        parsed=strict_json(pointer)
        sha=parsed["content_sha256"]
        path="releases/"+sha+".json"
        if (n==bootstrap_sequence and sha!=bootstrap_sha) or (n==seq and sha!=anchor["expected_sha"]):
            raise ValueError("accepted history anchor mismatch")
        body=files.get(path)
        verify_release(pointer,body,**dict(anchor,expected_sequence=n,expected_sha=sha))
        doc=strict_json(body)
        if previous is not None:
            check_catalog(doc,previous=previous)
        previous=doc
        required.update((hp,path))
        for s in doc["stations"]:
            logo=s["logo"]
            if not logo:
                continue
            name="objects/sha256/"+logo["sha256"]+"."+EXTENSIONS[logo["mime_type"]]
            if name not in files:
                raise ValueError("historical artwork missing")
            check_logo(logo,files[name])
            required.add(name)
    if files["pointer.json"]!=pointer or set(files)!=required:
        raise ValueError("accepted pointer or immutable inventory mismatch")
    return previous


def successor_files(accepted,pointer,body,objects,*,old_anchor,new_anchor,bootstrap_sequence,bootstrap_sha):
    old=history(accepted,anchor=old_anchor,bootstrap_sequence=bootstrap_sequence,bootstrap_sha=bootstrap_sha)
    if any(old_anchor[k]!=new_anchor[k] for k in ("public_key","key_id")):
        raise ValueError("key rotation requires separate authorization")
    if new_anchor["expected_sequence"]!=old_anchor["expected_sequence"]+1:
        raise ValueError("immediate successor required")
    assets,visible,_=public_files(pointer,body,objects,anchor=new_anchor)
    new=strict_json(body)
    check_catalog(new,previous=old)
    if new["generated_at"]<old["generated_at"] or (new["stations"]==old["stations"] and new["tombstones"]==old["tombstones"]):
        raise ValueError("backdated or artificial successor")
    old_logos={s["go_station_id"]:s["logo"] for s in old["stations"]}
    if any(s["logo"]!=old_logos.get(s["go_station_id"]) for s in new["stations"]):
        raise ValueError("unapproved artwork change")
    resources=dict(accepted)
    for path,data in assets.items():
        if path in resources and resources[path]!=data:
            raise ValueError("immutable resource conflict")
        resources[path]=data
    final=dict(resources)
    hp="history/"+str(new_anchor["expected_sequence"])+".json"
    if hp in final:
        raise ValueError("history conflict")
    final[hp]=pointer
    final["pointer.json"]=pointer
    history(final,anchor=new_anchor,bootstrap_sequence=bootstrap_sequence,bootstrap_sha=bootstrap_sha)
    return resources,final


def stage_successor(source,accepted_commit,accepted,pointer,body,objects,**kwargs):
    if not isinstance(source,LocalGitLabTransport) or not OID.fullmatch(accepted_commit) or accepted_commit==ZERO:
        raise ValueError("explicit accepted Git commit required")
    source._verify_tree(accepted_commit,accepted)
    resources,final=successor_files(accepted,pointer,body,objects,**kwargs)
    day=strict_json(pointer)["published_at"]
    resource_commit=deterministic_stage(source,resources,accepted_commit,"Radio production successor immutable resources",day)
    final_commit=deterministic_stage(source,final,resource_commit,"Radio production successor signed pointer",day)
    source._verify_tree(resource_commit,resources)
    source._verify_tree(final_commit,final)
    return resource_commit,final_commit
