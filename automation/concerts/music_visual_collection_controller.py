"""One private acquisition, with durable remote reservation and atomic result.

Run under the existing private-intake and publication locks on authenticated
disposable checkouts. No catalogue edit, public asset, or recognition authority.
A previous reservation is recovered only after expiry, never replayed.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import time

sys.dont_write_bytecode = True
# The credential-free subprocess intentionally receives no PYTHONPATH.
ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
import music_visual_collection_preview as preview
import music_visual_collection_gate as gate
import music_visual_collection_gate_storage as state_store
import music_visual_asset_storage as storage
import music_visual_asset_intake as intake
import music_visual_commons_raster as commons
from scripts import musicbrainz_match_storage as private
from scripts import music_publisher_registry_git as git_store
from scripts import music_wikidata_remote_lease as remote
from scripts import music_wikidata_bounded_process as bounded


def require(ok):
    gate.require(ok)


def verify_heads(public, public_base, repo, base):
    require(remote.remote_head(public) == public_base
            and remote.remote_head(repo) == base)


def commit_transition(repo, base, expected, *, asset=None):
    """Only the fixed gate and at most one new asset, in a single FF commit."""
    gate.validate(expected)
    require(remote.remote_head(repo) == base)
    git_store.pinned_main(repo,base)
    payload = git_store.encode(expected)
    paths = {state_store.TARGET: payload}
    if asset is not None:
        path, raw = asset
        record, _ = storage._decode(raw)
        require(storage.asset_path(record["reference"]) == path
                and storage._committed(repo,base,path) is None
                and expected["reservation"] is None)
        paths[path] = raw
    status, diff = [], []
    for path, data in sorted(paths.items()):
        target = repo / path
        require(target.is_file() and not target.is_symlink() and target.read_bytes() == data)
        exists = storage._committed(repo,base,path) is not None
        status.append((" M " if exists else "?? ")+path)
        diff.append(("M" if exists else "A")+"\t"+path)
    require(sorted(git_store.git(repo,"status","--porcelain","--untracked-files=all")
                   .decode().splitlines()) == sorted(status))
    git_store.git(repo,"add","--sparse","--",*sorted(paths))
    require(sorted(git_store.git(repo,"diff","--cached","--name-status").decode().splitlines())
            == sorted(diff))
    git_store.git(repo,"commit","-m","data(music): transition de collecte graphique privée")
    head = git_store.git(repo,"rev-parse","HEAD").decode().strip()
    require(git_store.SHA.fullmatch(head)
            and git_store.git(repo,"rev-list","--parents","-n","1",head).decode().split()
            == [head,base]
            and sorted(git_store.git(repo,"diff","--name-status",base,head).decode().splitlines())
            == sorted(diff)
            and remote.remote_head(repo) == base)
    git_store.git(repo,"push","origin",head+":refs/heads/main")
    git_store.git(repo,"fetch","--no-tags","origin","refs/heads/main:refs/remotes/origin/main")
    require(remote.remote_head(repo) == head)
    committed,_ = state_store.load(repo,head)
    require(committed == expected)
    for path,data in paths.items():
        require(storage._committed(repo,head,path) == data)
    return head


def held_response(exc):
    """Return only a fixed diagnostic category and the existing retry interval."""
    if hasattr(exc, "status_code"):
        reason = "rate_limited" if exc.status_code == 429 else "http_rejected"
    else:
        reason = "timeout" if isinstance(exc, TimeoutError) else "network_error"
    return {"outcome": "held", "retryAfter": getattr(exc, "retry_after", 0),
            "holdReason": reason}, None


def collect_one(ref):
    """Credential-free worker: fixed exact origin, no redirects or retries."""
    method = preview.route(ref)
    require(method is not None)
    from scripts import grossesondes_official_poster_ocr as transport
    svg = method["format"] == "svg"
    if method["sourceKind"] == "wikimedia_commons":
        site, url = commons.UPLOAD, commons.original_url(ref,svg=svg)
    else:
        site, url = ref["sourcePage"],ref["imageUrl"]
    try:
        mime,body = (transport.fetch_svg_logo if svg else transport.fetch_poster)(site,url)
    except (transport.OfficialHTTPStatusError, OSError) as exc:
        return held_response(exc)
    except ValueError:
        return {"outcome":"unsupported","retryAfter":0},None
    return {"outcome":"downloaded","mime":mime,"retryAfter":0},body


def worker(source, result, destination):
    require(source.is_file() and source.stat().st_size <= 16384
            and not result.exists() and not destination.exists())
    info,body = collect_one(git_store.decode(source.read_bytes()))
    if body is not None:
        destination.write_bytes(body)
    result.write_bytes(git_store.encode(info))


def isolated_fetch(ref, *, deadline, clock):
    root = Path(__file__).resolve().parents[2]
    with tempfile.TemporaryDirectory(prefix="go-visual-") as folder:
        folder = Path(folder)
        source,result,dest = (folder/x for x in ("ref.json","result.json","body"))
        source.write_bytes(git_store.encode(ref))
        env = {"PATH":os.defpath,"HOME":str(folder),"LC_ALL":"C.UTF-8",
               "PYTHONDONTWRITEBYTECODE":"1","GIT_CONFIG_NOSYSTEM":"1"}
        with tempfile.TemporaryFile(dir=folder) as log:
            bounded.run([sys.executable,str(Path(__file__).resolve()),"worker",
                         str(source),str(result),str(dest)],cwd=root,output=log,
                        env=env,timeout=min(45,deadline-clock()-120))
        require(result.is_file() and not result.is_symlink() and result.stat().st_size <= 4096)
        info = git_store.decode(result.read_bytes())
        if info.get("outcome") != "downloaded":
            require(not dest.exists())
            return info,None
        require(dest.is_file() and not dest.is_symlink()
                and 0 < dest.stat().st_size <= intake.raster.MAX_BYTES)
        return info,dest.read_bytes()


def run(public_repo,public_base,private_repo,private_base,*,clock,run_id,run_attempt,
        mode="preview",private_use_authorized=False,fetch=isolated_fetch):
    require(mode in ("preview","execute") and type(private_use_authorized) is bool
            and (mode != "execute" or private_use_authorized is True))
    public,repo = Path(public_repo).resolve(),Path(private_repo).resolve()
    verify_heads(public,public_base,repo,private_base)
    inputs,names = preview.committed_inputs(public,public_base,repo,private_base)
    now = clock()
    today = gate.clock.day_for(now)
    state,raw = state_store.load(repo,private_base,allow_bootstrap=True)
    report = {"status":"not_due","stored":0,"reservationWritten":False,
              "eventPublicationAllowed":False,"publicationAllowed":False}
    # Recover only a durable expired reservation; no new work in that run.
    if state["reservation"] is not None:
        if now < state["reservation"]["reservedAt"]+gate.TTL:
            return dict(report,status="reservation_held")
        if mode == "preview":
            return dict(report,status="would_recover")
        state_store.abandon(repo,private_base,now=now)
        commit_transition(repo,private_base,gate.abandon(state,now=now))
        return dict(report,status="recovered")
    # Do not silently roll forward the date on yesterday's qualification.
    if inputs[0].get("asOf") != today.isoformat():
        return dict(report,status="stale_encyclopedia")
    planned = preview.plan(*inputs,today=today,names=names,
        private_use_authorized=private_use_authorized,
        read_asset=lambda path: storage._committed(repo,private_base,path),
        due=lambda ref,route: gate.allowed(state,ref,route,now=now))
    selected = planned.pop("selected")
    report.update(planned)
    if selected is None or mode == "preview":
        return dict(report,status="would_acquire" if selected else "not_due")
    reserved,ticket = gate.reserve(state,selected,now=now,run_id=run_id,run_attempt=run_attempt)
    require(ticket is not None)
    ref = selected["reference"]
    path = storage.asset_path(ref)
    # A removed historical file must never be silently recreated.
    require(storage._committed(repo,private_base,path) is None
            and not git_store.git(repo,"log","--first-parent","--full-history",
                                  "--no-renames","-1","--format=%H",private_base,"--",path).strip())
    verify_heads(public,public_base,repo,private_base)
    state_store.write(repo,private_base,raw,reserved)
    base = commit_transition(repo,private_base,reserved)
    report["reservationWritten"] = True
    # Fresh readback of current inputs, exact ticket, scope and both heads.
    verify_heads(public,public_base,repo,base)
    current,current_names = preview.committed_inputs(public,public_base,repo,base)
    committed,prior = state_store.load(repo,base)
    require(current == inputs and current_names == names and committed == reserved
            and committed["reservation"] == ticket
            and hashlib.sha256(git_store.encode(ref)).hexdigest() == ticket["referenceSha256"]
            and gate.clock.day_for(clock()) == today
            and ticket["reservedAt"] <= clock() < ticket["reservedAt"]+gate.TTL-120)
    info,body = fetch(ref,deadline=ticket["reservedAt"]+gate.TTL,clock=clock)
    require(isinstance(info,dict))
    outcome = info.get("outcome")
    retry = gate.clock.timestamp(info.get("retryAfter"))
    asset = None
    if outcome == "downloaded":
        require(set(info)=={"outcome","mime","retryAfter"} and retry == 0
                and isinstance(body,bytes))
        valid_mimes = (intake.SVG_MIME,) if selected["route"]["format"]=="svg" else intake.raster.FORMATS
        require(info["mime"] in valid_mimes)
        try:
            intake.bind(*inputs,today=today,names=names,reference=ref,
                        actual_url=ref["imageUrl"],mime=info["mime"],body=body,
                        private_use_authorized=True)
        except (ValueError,OSError,UnicodeError):
            outcome = "unsupported"
        else:
            outcome = "stored"
    else:
        if outcome == "held":
            info = dict(info)
            reason = info.pop("holdReason", "unspecified")
            require(reason in ("rate_limited", "http_rejected", "timeout", "network_error", "unspecified"))
            report["holdReason"] = reason
        require(set(info)=={"outcome","retryAfter"} and body is None
                and outcome in ("held","unsupported"))
    verify_heads(public,public_base,repo,base)
    require(gate.clock.day_for(clock()) == today)
    finished = gate.finish(reserved,ticket,now=clock(),run_id=run_id,
                          run_attempt=run_attempt,outcome=outcome,retry_after=retry)
    if outcome == "stored":
        prepared = storage.prepare(repo,base,*inputs,today=today,names=names,
            reference=ref,actual_url=ref["imageUrl"],mime=info["mime"],body=body,
            private_use_authorized=True,mode="write")
        require(prepared["written"] is True)
        asset = (path,(repo/path).read_bytes())
        # Both preparations share one commit. No clean-checkout method is
        # called after the first write; exact staged diff is checked below.
        require(storage._committed(repo,base,state_store.TARGET) == prior)
        target = storage._target(repo,state_store.TARGET,prior)
        private.write_atomic(target,git_store.encode(finished))
    else:
        state_store.write(repo,base,prior,finished)
    verify_heads(public,public_base,repo,base)
    head = commit_transition(repo,base,finished,asset=asset)
    report.update(status=outcome,stored=int(asset is not None))
    # No private reference, bytes, or filename in the result.
    return report


def main():
    if len(sys.argv)==5 and sys.argv[1]=="worker":
        worker(*map(Path,sys.argv[2:]))
        return
    parser=argparse.ArgumentParser(description=__doc__)
    for key in ("public","public-base","private","private-base"):
        parser.add_argument("--"+key,required=True)
    parser.add_argument("--mode",choices=("preview","execute"),default="preview")
    parser.add_argument("--authorized",action="store_true")
    parser.add_argument("--run-id",type=int,required=True)
    parser.add_argument("--run-attempt",type=int,required=True)
    a=parser.parse_args()
    print(json.dumps(run(a.public,a.public_base,a.private,a.private_base,
        clock=lambda:int(time.time()),run_id=a.run_id,run_attempt=a.run_attempt,
        mode=a.mode,private_use_authorized=a.authorized),sort_keys=True))


if __name__=="__main__":
    main()
