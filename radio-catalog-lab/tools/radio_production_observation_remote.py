"""Private observation checkpoint transport. Explicit identity and credentials only.

No publication permissions, arbitrary destination, secret discovery or repo
creation. GitHub privacy/identity is checked before fetch and push.
"""
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from radio_daily_baseline_verify import strict_json
from radio_daily_git_lab_transport import LocalGitLabTransport,OID,ZERO
from radio_daily_github_executor import _credential,_run
from radio_production_observation_checkpoint import Checkpoint,REF

REPO="Sarogal/Ondes-Radio-Observations"
REPO_ID=1476602884
DESTINATION="https://github.com/"+REPO+".git"

def check_identity(doc,repo_id,*,write=False):
    if (type(repo_id) is not int or repo_id<=0 or not isinstance(doc,dict)
        or doc.get("id")!=repo_id or doc.get("full_name")!=REPO
        or doc.get("private") is not True or doc.get("visibility")!="private"
        or doc.get("fork") is not False or doc.get("archived") is not False):
        raise ValueError("private observation repository identity mismatch")
    if write and doc.get("permissions",{}).get("push") is not True:
        raise ValueError("private observation write permission absent")

def exact_args(old,new):
    if (not isinstance(old,str) or not OID.fullmatch(old) or not isinstance(new,str)
        or not OID.fullmatch(new) or new==ZERO or old==new):
        raise ValueError("explicit observation lease required")
    return ("-c","protocol.allow=never","-c","protocol.https.allow=always",
        "push","--atomic","--porcelain","--no-follow-tags","--no-verify",
        "--force-with-lease="+REF+":"+("" if old==ZERO else old),
        "--",DESTINATION,new+":"+REF)

def persist(store,old,new,*,day,read_head,read_snapshot,execute):
    if not isinstance(store,Checkpoint):
        raise ValueError("verified checkpoint required")
    args=exact_args(old,new)
    expected=store.read(new,day=day)
    parents=store.source._git("rev-list","--parents","-n","1",new).decode().split()
    if parents!=([new] if old==ZERO else [new,old]):
        raise ValueError("checkpoint must be direct child")
    def verify():
        if read_head()!=new or read_snapshot(new)!=expected or read_head()!=new:
            raise ValueError("private checkpoint readback mismatch")
    current=read_head()
    if current==new:
        verify()
        return dict(commit=new,resumed=True)
    if current!=old:
        raise ValueError("private checkpoint concurrency conflict")
    try:
        execute(args)
    except (ValueError,OSError,RuntimeError):
        if read_head()!=new:
            raise ValueError("private checkpoint push failed") from None
    verify()
    return dict(commit=new,resumed=False)

class PrivateCheckpoint:
    def __init__(self,*,repo_id,read_token,allowed_shas,day,write_token=None,authorized=False):
        if type(repo_id) is not int or repo_id!=REPO_ID:
            raise ValueError("unreviewed private repository ID")
        self.repo_id=repo_id
        self.read_token=read_token
        self.read_header=_credential(read_token)
        self.write_token=None
        self.write_header=None
        if write_token is not None:
            if authorized is not True:
                raise ValueError("explicit private checkpoint write authorization required")
            self.write_token=write_token
            self.write_header=_credential(write_token)
        self.allowed_shas=allowed_shas
        self.day=day
        self.git=shutil.which("git",path=os.defpath)
        # gh is used only for a fixed authenticated metadata endpoint.
        self.gh=shutil.which("gh",path=os.defpath)
        if not self.git or not self.gh:
            raise ValueError("trusted system Git and gh required")

    def __enter__(self):
        self.temp=tempfile.TemporaryDirectory(prefix="radio-private-checkpoint-")
        self.root=Path(self.temp.name)
        home=self.root/"home"
        home.mkdir(mode=0o700)
        self.env=dict(PATH=os.defpath,HOME=str(home),XDG_CONFIG_HOME=str(home),
                      LANG="C",LC_ALL="C",GIT_CONFIG_NOSYSTEM="1",GIT_CONFIG_GLOBAL=os.devnull,
                      GIT_TERMINAL_PROMPT="0",GIT_NO_REPLACE_OBJECTS="1",GH_PROMPT_DISABLED="1")
        try:
            self.store=self._fresh("state.git")
            self.loaded=self._load(self.store)
            return self
        except BaseException:
            self.temp.cleanup()
            raise

    def __exit__(self,*exc):
        self.temp.cleanup()

    def _identity(self,write=False):
        token=self.write_token if write else self.read_token
        for attempt in range(3):
            try:
                r=subprocess.run([self.gh,"api","--hostname","github.com","repos/"+REPO],
                      env=dict(self.env,GH_TOKEN=token),cwd=self.root,stdin=subprocess.DEVNULL,
                      capture_output=True,check=True,timeout=30)
            except (OSError,subprocess.SubprocessError):
                if attempt==2:
                    raise ValueError("private repository identity unavailable after bounded retry") from None
                time.sleep(2**attempt)
                continue
            # Never retry or bypass a successful response with the wrong identity.
            if not 0<len(r.stdout)<=65536:
                raise ValueError("private repository metadata budget")
            check_identity(strict_json(r.stdout),self.repo_id,write=write)
            return

    def _env(self,header):
        settings=[("http.sslVerify","true"),("http.followRedirects","false"),("http.proxy",""),
                  ("credential.helper",""),("core.hooksPath",os.devnull),
                  ("http."+DESTINATION+".extraHeader",header)]
        env=dict(self.env,GIT_CONFIG_COUNT=str(len(settings)))
        for i,(k,v) in enumerate(settings):
            env["GIT_CONFIG_KEY_"+str(i)]=k
            env["GIT_CONFIG_VALUE_"+str(i)]=v
        return env

    def _fresh(self,name):
        path=self.root/name
        _run(self.git,["init","--bare","--template=","--object-format=sha1",str(path)],
             cwd=str(self.root),env=self.env,timeout=30)
        return Checkpoint(LocalGitLabTransport(path),allowed_shas=self.allowed_shas)

    def head(self):
        self._identity()
        args=[self.git,"-c","protocol.allow=never","-c","protocol.https.allow=always",
              "ls-remote","--exit-code","--refs",DESTINATION,REF]
        try:
            r=subprocess.run(args,cwd=self.root,env=self._env(self.read_header),
                             stdin=subprocess.DEVNULL,capture_output=True,timeout=60)
        except (OSError,subprocess.SubprocessError):
            raise ValueError("private checkpoint head unavailable") from None
        if r.returncode==2 and not r.stdout:
            return ZERO
        if r.returncode!=0 or len(r.stdout)>256:
            raise ValueError("private checkpoint head unavailable")
        parts=r.stdout.decode("ascii").strip().split("\t")
        if len(parts)!=2 or not OID.fullmatch(parts[0]) or parts[0]==ZERO or parts[1]!=REF:
            raise ValueError("unexpected private checkpoint ref")
        return parts[0]

    def _git(self,store,args,header):
        _run(self.git,["--git-dir="+str(store.source.repository),*args],
             cwd=str(self.root),env=self._env(header),timeout=120)

    def _load(self,store):
        expected=self.head()
        if expected!=ZERO:
            self._git(store,("-c","protocol.allow=never","-c","protocol.https.allow=always",
                "fetch","--no-tags","--no-recurse-submodules",DESTINATION,REF+":"+REF),self.read_header)
        store.read(expected,day=self.day)
        if self.head()!=expected:
            raise ValueError("private checkpoint changed during fetch")
        return expected

    def save(self,files,raw,**anchors):
        if self.write_header is None:
            raise ValueError("private checkpoint read only")
        old=self.loaded
        new=self.store.save(old,files,raw,day=self.day,**anchors)
        if old==new:
            if self.head()!=old:
                raise ValueError("private checkpoint changed")
            return dict(commit=old,resumed=True)
        def snapshot(commit):
            with tempfile.TemporaryDirectory(dir=self.root) as tmp:
                relative=str(Path(tmp).relative_to(self.root)/"verify.git")
                verify=self._fresh(relative)
                if self._load(verify)!=commit:
                    raise ValueError("private checkpoint changed on readback")
                return verify.read(commit,day=self.day)
        def execute(args):
            if args!=exact_args(old,new):
                raise ValueError("unexpected checkpoint command")
            self._identity(write=True)
            self._git(self.store,args,self.write_header)
        result=persist(self.store,old,new,day=self.day,read_head=self.head,read_snapshot=snapshot,execute=execute)
        self.loaded=new
        return result
