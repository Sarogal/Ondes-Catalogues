"""Dormant production HTTPS Git executor. Never invoked by existing workflows.

Protected caller must separately authorize exact seed, rights, code and key.
No credential discovery, generic ref, command, endpoint or scheduling.
"""
import os
import re
import shutil
import tempfile
from pathlib import Path

from radio_daily_github_executor import _credential, _run
from radio_daily_git_lab_transport import LocalGitLabTransport, OID, ZERO
from radio_daily_github_transfer_contract import DESTINATION
from radio_production_github_readback import REF
from radio_production_github_transfer import transfer_initial


def exact_args(old,new):
    if (not isinstance(old,str) or not OID.fullmatch(old)
            or not isinstance(new,str) or not OID.fullmatch(new) or new==ZERO or old==new):
        raise ValueError("explicit production lease and commit required")
    return ("-c","protocol.allow=never","-c","protocol.https.allow=always",
        "push","--porcelain","--atomic","--no-follow-tags","--no-verify",
        "--force-with-lease="+REF+":"+("" if old==ZERO else old),
        "--",DESTINATION,new+":"+REF)


def execute_initial(source,pointer,body,objects,*,anchor,resource_commit,final_commit,
                    read_head,read_tree,write_token,authorized=False,timeout=120):
    if authorized is not True:
        raise ValueError("explicit production transfer authorization required")
    if not isinstance(source,LocalGitLabTransport):
        raise ValueError("local reviewed source required")
    if type(timeout) is not int or not 1<=timeout<=300:
        raise ValueError("invalid production transfer timeout")
    header=_credential(write_token)
    allowed={exact_args(ZERO,resource_commit),exact_args(resource_commit,final_commit)}
    git=shutil.which("git",path=os.defpath)
    if not git or not os.path.isabs(git):
        raise ValueError("trusted system Git unavailable")

    def execute(args):
        if args not in allowed:
            raise ValueError("unexpected production Git command")
        objects_path=(source.repository/"objects").resolve(strict=True)
        if not objects_path.is_dir() or any(c in str(objects_path) for c in ("\n","\r")):
            raise ValueError("invalid source object directory")
        with tempfile.TemporaryDirectory(prefix="radio-production-transfer-") as tmp:
            root=Path(tmp)
            home=root/"home"
            home.mkdir(mode=0o700)
            repo=root/"transfer.git"
            env=dict(PATH=os.defpath,HOME=str(home),XDG_CONFIG_HOME=str(home),
                LANG="C",LC_ALL="C",GIT_CONFIG_NOSYSTEM="1",
                GIT_CONFIG_GLOBAL=os.devnull,GIT_TERMINAL_PROMPT="0",
                GIT_NO_REPLACE_OBJECTS="1")
            _run(git,["init","--bare","--template=","--object-format=sha1",str(repo)],
                 cwd=tmp,env=env,timeout=min(timeout,30))
            (repo/"objects/info").mkdir(parents=True,exist_ok=True)
            (repo/"objects/info/alternates").write_text(str(objects_path)+"\n",encoding="utf-8")
            settings=[("http.sslVerify","true"),("http.followRedirects","false"),
                      ("http.proxy",""),("credential.helper",""),("core.hooksPath",os.devnull),
                      ("http."+DESTINATION+".extraHeader",header)]
            push_env=dict(env,GIT_CONFIG_COUNT=str(len(settings)))
            for i,(key,value) in enumerate(settings):
                push_env["GIT_CONFIG_KEY_"+str(i)]=key
                push_env["GIT_CONFIG_VALUE_"+str(i)]=value
            _run(git,["--git-dir="+str(repo),*args],cwd=tmp,env=push_env,timeout=timeout)
    return transfer_initial(source,pointer,body,objects,anchor=anchor,
        resource_commit=resource_commit,final_commit=final_commit,
        read_head=read_head,read_tree=read_tree,execute=execute)
