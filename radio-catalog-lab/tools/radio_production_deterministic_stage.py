"""Deterministic public Git commits for initial production transport.

No network, signature creation, credentials or ref writes.
"""
import os
import subprocess
from radio_daily_baseline_verify import strict_json
from radio_daily_git_lab_transport import LocalGitLabTransport, ZERO
from radio_production_local_publication import public_files


def deterministic_stage(source, files, parent, message, day):
    if not isinstance(source, LocalGitLabTransport):
        raise ValueError("local bare Git source required")
    env={k:v for k,v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1",GIT_CONFIG_GLOBAL=os.devnull,
        GIT_NO_REPLACE_OBJECTS="1",GIT_AUTHOR_NAME="Grosses Ondes Radio",
        GIT_AUTHOR_EMAIL="radio-production@example.invalid",
        GIT_COMMITTER_NAME="Grosses Ondes Radio",
        GIT_COMMITTER_EMAIL="radio-production@example.invalid",
        GIT_AUTHOR_DATE=day,GIT_COMMITTER_DATE=day)
    temporary=source._stage(files,parent)
    tree=source._git("rev-parse",temporary+"^{tree}").decode().strip()
    args=["git","--git-dir="+str(source.repository),"-c","commit.gpgSign=false",
          "commit-tree",tree]
    if parent!=ZERO:
        args+=["-p",parent]
    args+=["-m",message]
    result=subprocess.run(args,env=env,capture_output=True,check=True,timeout=30)
    commit=result.stdout.decode("ascii").strip()
    source._verify_tree(commit,files)
    return commit


def stage_initial(source, pointer, body, objects, *, anchor):
    assets,visible,_=public_files(pointer,body,objects,anchor=anchor)
    day=strict_json(pointer)["published_at"]
    root=deterministic_stage(source,assets,ZERO,"Radio production initial immutable resources",day)
    final=deterministic_stage(source,visible,root,"Radio production initial signed pointer",day)
    return root,final
