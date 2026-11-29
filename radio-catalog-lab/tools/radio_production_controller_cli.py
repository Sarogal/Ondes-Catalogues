"""Trusted initial controller CLI. No default activation or secret lookup outside sign."""
import argparse
import os
import re
import subprocess
import tempfile
import time
import zipfile
from pathlib import Path

from radio_daily_baseline_verify import strict_json
from radio_daily_v9_generator import digest,encode
from radio_daily_git_lab_transport import LocalGitLabTransport
from radio_production_cutover_guard import require_sha,OID
from radio_production_controller import ENVIRONMENTS,preflight,artwork_preflight,sign,transport,readback
from radio_production_initial_signer import encrypted_key_loader
from radio_production_journal_github import GitHubJournal
from radio_production_initial_transaction import binding,register,verify_pending,finalize
from radio_production_github_readback import ProductionReadback,ProductionJSONReader,REF
from radio_daily_github_transfer_contract import DESTINATION

CONFIG_FIELDS={"activation_enabled","reviewed_commit","source_sha","approved_sha","approved_rights_sha",
               "public_key","key_id","expected_sequence","published_at","candidate_artifact_id",
               "candidate_zip_sha256","rights_commit","artwork_commit"}
LIMIT=10*1024*1024
ZIP_LIMIT=48*1024*1024

def bounded(path,limit=LIMIT):
    if path.is_symlink() or not path.is_file() or not 0<path.stat().st_size<=limit:
        raise ValueError("invalid controller input file")
    return path.read_bytes()

def inputs(role):
    config=strict_json(os.environ["RADIO_PROD_INITIAL_CONFIG"].encode())
    if set(config)!=CONFIG_FIELDS or config["activation_enabled"] is not True:
        raise ValueError("invalid or disabled production configuration")
    for k in ("reviewed_commit","rights_commit","artwork_commit"):
        require_sha(config[k],OID)
    for k in ("source_sha","approved_sha","approved_rights_sha","candidate_zip_sha256"):
        require_sha(config[k])
    if type(config["candidate_artifact_id"]) is not int or config["candidate_artifact_id"]<1:
        raise ValueError("invalid approved artifact ID")
    context=dict(repository=os.environ["GITHUB_REPOSITORY"],
                 repository_id=int(os.environ["GITHUB_REPOSITORY_ID"]),
                 ref=os.environ["GITHUB_REF"],sha=os.environ["GITHUB_SHA"],
                 event=os.environ["GITHUB_EVENT_NAME"],environment=os.environ.get("RADIO_PROD_ROLE_ENV",""))
    if context["environment"]!=ENVIRONMENTS[role]:
        raise ValueError("role environment mismatch")
    return config,context

def require_checkout(path,commit):
    actual=subprocess.run(["git","-C",str(path),"rev-parse","HEAD"],check=True,
                          capture_output=True,timeout=20).stdout.decode().strip()
    if actual!=commit:
        raise ValueError("snapshot checkout mismatch")

def unsigned(directory):
    return (bounded(directory/"body.json"),bounded(directory/"rights.json"),
            strict_json(bounded(directory/"marker.json",16384)))

def prepare(args,config,context):
    require_checkout(args.rights_source,config["rights_commit"])
    require_checkout(args.artwork_source,config["artwork_commit"])
    archive=bounded(args.archive,ZIP_LIMIT)
    if digest(archive)!=config["candidate_zip_sha256"]:
        raise ValueError("unapproved artifact archive")
    with zipfile.ZipFile(args.archive) as z:
        if len(z.namelist())!=len(set(z.namelist())):
            raise ValueError("duplicate artifact entries")
        for name in ("unsigned-candidate.json","report.json"):
            if not 0<z.getinfo(name).file_size<=LIMIT:
                raise ValueError("invalid candidate entry size")
        body=z.read("unsigned-candidate.json")
        report=strict_json(z.read("report.json"))
    if (report.get("candidate_sha256")!=config["approved_sha"]
            or report.get("baseline_sha256")!=config["source_sha"]
            or report.get("candidate_sequence")!=config["expected_sequence"]
            or report.get("publication_allowed") is not False):
        raise ValueError("unapproved candidate report")
    rights=bounded(args.rights_source/"radio-catalog-lab/activation/production-rights.json")
    marker=strict_json(os.environ["RADIO_PROD_INITIAL_MARKER"].encode())
    preflight(body,rights,marker,config=config,context=context,role="prepare")
    artwork_preflight(body,args.artwork_source/"objects/sha256")
    args.unsigned.mkdir()
    for name,data in (("body.json",body),("rights.json",rights),("marker.json",encode(marker)),("config.json",encode(config))):
        (args.unsigned/name).write_bytes(data)
    print("RADIO_PROD_UNSIGNED_INPUTS_APPROVED",config["approved_sha"])

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("role",choices=tuple(ENVIRONMENTS)+("check-sign",))
    p.add_argument("--unsigned",type=Path,required=True)
    p.add_argument("--artwork-source",type=Path,required=True)
    p.add_argument("--rights-source",type=Path)
    p.add_argument("--archive",type=Path)
    p.add_argument("--signed",type=Path)
    p.add_argument("--receipt",type=Path)
    p.add_argument("--acceptance",type=Path)
    a=p.parse_args()
    role="sign" if a.role=="check-sign" else a.role
    config,context=inputs(role)
    if a.role=="prepare":
        return prepare(a,config,context)
    require_checkout(a.artwork_source,config["artwork_commit"])
    body,rights,marker=unsigned(a.unsigned)
    if bounded(a.unsigned/"config.json",16384)!=encode(config):
        raise ValueError("protected configuration changed between jobs")
    if marker!=strict_json(os.environ["RADIO_PROD_INITIAL_MARKER"].encode()):
        raise ValueError("owner authorization changed between jobs")
    objects=a.artwork_source/"objects/sha256"
    _,anchor=preflight(body,rights,marker,config=config,context=context,role=role)
    artwork_preflight(body,objects)
    if a.role=="check-sign":
        print("RADIO_PROD_SIGN_INPUTS_APPROVED_NO_SECRET")
        return
    if role=="sign":
        def load():
            pem=os.environ.pop("RADIO_PROD_ENCRYPTED_KEY").encode()
            password=os.environ.pop("RADIO_PROD_PASSPHRASE").encode()
            return encrypted_key_loader(pem,password)
        pointer,_=sign(body,rights,marker,objects,config=config,context=context,load_key=load)
        a.signed.mkdir()
        (a.signed/"pointer.json").write_bytes(pointer)
        print("RADIO_PROD_SIGNATURE_CREATED",config["approved_sha"])
        return
    pointer=bounded(a.signed/"pointer.json",16384)
    token=os.environ.pop("RADIO_PROD_JOB_TOKEN")
    with tempfile.TemporaryDirectory() as tmp:
        bare=Path(tmp)/"source.git"
        subprocess.run(["git","init","--bare","--template=","--object-format=sha1",str(bare)],
                       check=True,capture_output=True,timeout=30)
        source=LocalGitLabTransport(bare)
        transaction=binding(config,marker)
        run_id=int(os.environ["GITHUB_RUN_ID"])
        def head():
            return ProductionReadback(ProductionJSONReader(token=token)).read_head(DESTINATION,REF)
        writer=role in ("transport","finalize")
        with GitHubJournal(read_token=token,public_key=anchor["public_key"],key_id=anchor["key_id"],
                bootstrap_sequence=anchor["expected_sequence"],bootstrap_sha=anchor["expected_sha"],
                write_token=token if writer else None,authorized=writer) as remote:
            if role=="transport":
                state,pending=register(remote,source,pointer,body,objects,anchor=anchor,
                                      manifest_sha256=transaction,read_head=head)
                receipt=transport(source,pointer,body,rights,marker,objects,
                                  config=config,context=context,write_token=token)
                if receipt["commit"]!=pending["release"]["commit"] or remote.head()!=state:
                    raise ValueError("transport transaction mismatch")
                receipt["pending_journal_commit"]=state
            elif role=="readback":
                state,pending=verify_pending(remote,source,pointer,body,objects,anchor=anchor,
                            manifest_sha256=transaction,read_head=head)
                for attempt in range(3):
                    try:
                        receipt=readback(source,pointer,body,rights,marker,objects,
                                         config=config,context=context,read_token=token)
                        break
                    except (ValueError,OSError):
                        if attempt==2:
                            raise
                        time.sleep(15*(attempt+1))
                if receipt["commit"]!=pending["release"]["commit"] or remote.head()!=state:
                    raise ValueError("readback transaction mismatch")
                receipt.update(pending_journal_commit=state,transaction_binding=transaction,
                               reviewed_commit=config["reviewed_commit"],controller_run_id=run_id)
            elif role=="finalize":
                acceptance=strict_json(bounded(a.acceptance,65536))
                state=finalize(remote,source,pointer,body,objects,acceptance,anchor=anchor,
                    manifest_sha256=transaction,run_id=run_id,reviewed_commit=config["reviewed_commit"],
                    read_head=head)
                receipt=dict(commit=acceptance["commit"],journal_commit=state,
                             sequence=anchor["expected_sequence"],sha256=anchor["expected_sha"],
                             accepted_state_persisted=True)
            else:
                raise ValueError("unsupported transaction role")
        a.receipt.write_bytes(encode(receipt))
        print("RADIO_PROD_ROLE_COMPLETED",role,receipt["commit"])

if __name__=="__main__":
    main()
