"""Live private observation credential check, deliberately no writes.

Does not load the production key, fetch observation contents, or dispatch
production workflows. It checks only the fixed private repo and ref.
"""
import datetime,os,re
from radio_production_controller import REPO,REPO_ID,CODE_REF
from radio_production_observation_remote import PrivateCheckpoint,REPO_ID as OBS_ID

def main():
    if (os.environ["GITHUB_REPOSITORY"]!=REPO or int(os.environ["GITHUB_REPOSITORY_ID"])!=REPO_ID
        or os.environ["GITHUB_REF"]!=CODE_REF or os.environ["GITHUB_EVENT_NAME"]!="push"):
        raise ValueError("unexpected observation credential preflight context")
    role=os.environ["RADIO_OBSERVATIONS_CHECK_ROLE"]
    if role not in ("read","write","signing-read","write-metadata-only"):
        raise ValueError("unexpected preflight role")
    token=os.environ.pop("RADIO_OBSERVATIONS_READ_TOKEN","")
    write=os.environ.pop("RADIO_OBSERVATIONS_WRITE_TOKEN",None)
    def validate(value,label):
        if not value:
            raise ValueError(label+" secret missing or empty")
        if not re.fullmatch(r"github_pat_[A-Za-z0-9_]+",value):
            raise ValueError(label+" secret is not a fine-grained PAT; check pasted value")
    validate(token,"observation read")
    if role=="write":
        validate(write,"observation write")
        if token==write:
            raise ValueError("observation read and write secrets must differ")
    elif write is not None:
        raise ValueError("unexpected private writer credential")
    day=datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    # This preflight is for a newly provisioned empty repository only.
    # No actual observation archive is fetched or persisted.
    with PrivateCheckpoint(repo_id=OBS_ID,read_token=token,allowed_shas=[os.environ["GITHUB_SHA"]],
                           day=day,write_token=token if role=="write-metadata-only" else write,authorized=role in ("write","write-metadata-only")) as remote:
        if role in ("write","write-metadata-only"):
            remote._identity(write=True)
        from radio_daily_git_lab_transport import ZERO
        if remote.loaded!=ZERO or remote.head()!=ZERO:
            raise ValueError("observation ref already exists; use operational verification")
        print("RADIO_PRIVATE_OBSERVATIONS_ACCESS_OK",role,OBS_ID,
              "private repository; empty observation ref; no writes")

if __name__=="__main__":
    main()
