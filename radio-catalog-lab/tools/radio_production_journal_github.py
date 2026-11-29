"""Fixed-ref GitHub journal adapter, dormant until explicit activation.

No secret discovery. Reads authenticate the repository via the existing API
reader, fetch only the exact state ref, and validate the local journal.
Write accepts exactly one direct child with CAS, never an arbitrary ref.
"""
import os
import shutil
import tempfile
from pathlib import Path
from types import SimpleNamespace
from radio_production_github_readback import REF,ProductionReadback,ProductionJSONReader
from radio_daily_github_executor import _credential,_run
from radio_daily_github_json_reader import GitHubJSONReader,BASE
from radio_daily_github_readback import GitHubReadback
from radio_daily_github_transfer_contract import DESTINATION
from radio_daily_git_lab_transport import LocalGitLabTransport,OID,ZERO
from radio_production_state import STATE_REF
from radio_production_journal import Journal
from radio_production_controller import FINGERPRINT

class StateJSONReader(GitHubJSONReader):
    _ref_path=BASE+"/git/ref/"+STATE_REF.removeprefix("refs/")

class StateHead(GitHubReadback):
    _ref=STATE_REF

def exact_args(old,new):
    if (not isinstance(old,str) or not OID.fullmatch(old) or not isinstance(new,str)
            or not OID.fullmatch(new) or new==ZERO or old==new):
        raise ValueError("explicit journal lease required")
    return ("-c","protocol.allow=never","-c","protocol.https.allow=always","push",
        "--atomic","--porcelain","--no-follow-tags","--no-verify",
        "--force-with-lease="+STATE_REF+":"+("" if old==ZERO else old),
        "--",DESTINATION,new+":"+STATE_REF)

def compare_and_swap(journal,old,new,*,read_head,read_snapshot,execute):
    """Check direct ancestry, exact local state, remote head and bytes.
    Recover lost push acknowledgement only if the exact new state is visible.
    """
    if not isinstance(journal,Journal):
        raise ValueError("reviewed journal required")
    args=exact_args(old,new)
    _,files=journal.read(new)
    parents=journal.source._git("rev-list","--parents","-n","1",new).decode().split()
    if parents!=([new] if old==ZERO else [new,old]):
        raise ValueError("journal transition must be direct child")
    def check():
        if read_head()!=new or read_snapshot(new)!=files or read_head()!=new:
            raise ValueError("journal remote readback mismatch")
    current=read_head()
    if current==new:
        check()
        return dict(commit=new,resumed=True)
    if current!=old:
        raise ValueError("journal remote concurrency conflict")
    try:
        execute(args)
    except (ValueError,OSError,RuntimeError):
        if read_head()!=new:
            raise ValueError("journal push failed or lease rejected") from None
    check()
    return dict(commit=new,resumed=False)

class GitHubJournal:
    """Context-managed isolated Git environment for a single transaction."""
    def __init__(self,*,read_token,public_key,key_id,bootstrap_sequence,bootstrap_sha,
                 write_token=None,authorized=False,timeout=120):
        if type(timeout) is not int or not 1<=timeout<=300:
            raise ValueError("invalid journal network timeout")
        self.read_token=read_token
        self.pin=dict(public_key=public_key,key_id=key_id,bootstrap_sequence=bootstrap_sequence,
                      bootstrap_sha=bootstrap_sha)
        self.timeout=timeout
        self.write_header=None
        if write_token is not None:
            if authorized is not True:
                raise ValueError("explicit state write authorization required")
            self.write_header=_credential(write_token)
        self.read_header=_credential(read_token)
        self.git=shutil.which("git",path=os.defpath)
        if not self.git or not os.path.isabs(self.git):
            raise ValueError("trusted system Git unavailable")
        self.tmp=None

    def __enter__(self):
        self.tmp=tempfile.TemporaryDirectory(prefix="radio-production-journal-")
        self.root=Path(self.tmp.name)
        home=self.root/"home"
        home.mkdir(mode=0o700)
        self.env=dict(PATH=os.defpath,HOME=str(home),XDG_CONFIG_HOME=str(home),
            LANG="C",LC_ALL="C",GIT_CONFIG_NOSYSTEM="1",GIT_CONFIG_GLOBAL=os.devnull,
            GIT_TERMINAL_PROMPT="0",GIT_NO_REPLACE_OBJECTS="1")
        try:
            self.journal=self._fresh("journal.git")
            if self.journal.fingerprint!=FINGERPRINT:
                raise ValueError("unexpected production journal key")
            self.loaded=self._load(self.journal)
            return self
        except BaseException:
            self.tmp.cleanup()
            raise

    def __exit__(self,*exc):
        self.tmp.cleanup()

    def _fresh(self,name):
        path=self.root/name
        _run(self.git,["init","--bare","--template=","--object-format=sha1",str(path)],
             cwd=str(self.root),env=self.env,timeout=30)
        return Journal(LocalGitLabTransport(path),**self.pin)

    def head(self):
        # Fresh bounded API reader per request avoids stale cumulative budget.
        return StateHead(StateJSONReader(token=self.read_token,max_seconds=600)).read_head(DESTINATION,STATE_REF)

    def _network(self,journal,args,header):
        settings=[("http.sslVerify","true"),("http.followRedirects","false"),("http.proxy",""),
                  ("credential.helper",""),("core.hooksPath",os.devnull),
                  ("http."+DESTINATION+".extraHeader",header)]
        env=dict(self.env,GIT_CONFIG_COUNT=str(len(settings)))
        for i,(k,v) in enumerate(settings):
            env["GIT_CONFIG_KEY_"+str(i)]=k
            env["GIT_CONFIG_VALUE_"+str(i)]=v
        _run(self.git,["--git-dir="+str(journal.source.repository),*args],
             cwd=str(self.root),env=env,timeout=self.timeout)

    def _load(self,journal):
        expected=self.head()
        if expected!=ZERO:
            self._network(journal,("-c","protocol.allow=never","-c","protocol.https.allow=always",
                "fetch","--no-tags","--no-recurse-submodules",DESTINATION,STATE_REF+":"+STATE_REF),
                self.read_header)
        journal.read(expected)
        if self.head()!=expected:
            raise ValueError("journal remote changed during fetch")
        return expected

    def publication_source(self):
        """Fetch the fixed publication ref, never a caller-selected URL/ref."""
        reader=lambda:ProductionReadback(ProductionJSONReader(token=self.read_token,max_seconds=600))
        expected=reader().read_head(DESTINATION,REF)
        if expected==ZERO:
            raise ValueError("production publication absent")
        path=self.root/"publication.git"
        _run(self.git,["init","--bare","--template=","--object-format=sha1",str(path)],
             cwd=str(self.root),env=self.env,timeout=30)
        source=LocalGitLabTransport(path)
        self._network(SimpleNamespace(source=source),("-c","protocol.allow=never","-c","protocol.https.allow=always",
            "fetch","--no-tags","--no-recurse-submodules",DESTINATION,REF+":"+REF),self.read_header)
        if source._git("rev-parse",REF).decode().strip()!=expected or reader().read_head(DESTINATION,REF)!=expected:
            raise ValueError("publication ref changed during fetch")
        return source

    def persist(self,old,new):
        if self.write_header is None:
            raise ValueError("read-only journal")
        if old!=self.loaded:
            raise ValueError("journal predecessor not loaded")
        def snapshot(commit):
            with tempfile.TemporaryDirectory(dir=self.root) as tmp:
                relative=str(Path(tmp).relative_to(self.root)/"readback.git")
                reader=self._fresh(relative)
                if self._load(reader)!=commit:
                    raise ValueError("journal remote readback changed")
                return reader.read(commit)[1]
        def execute(args):
            if args!=exact_args(old,new):
                raise ValueError("unexpected journal command")
            self._network(self.journal,args,self.write_header)
        result=compare_and_swap(self.journal,old,new,read_head=self.head,
                                read_snapshot=snapshot,execute=execute)
        self.loaded=new
        return result
