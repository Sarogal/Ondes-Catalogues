"""Local Git rehearsal of initial production publication, never a remote writer."""
from pathlib import Path

from radio_daily_git_lab_transport import LocalGitLabTransport, ZERO
from radio_daily_baseline_verify import strict_json
from radio_daily_logo_plan import EXTENSIONS
from radio_daily_publication_simulator import check_logo
from radio_production_trust import verify_release

REF = "refs/heads/radio-production-local-rehearsal"


def public_files(pointer, body, objects, *, anchor):
    receipt = verify_release(pointer, body, **anchor)
    doc = strict_json(body)
    p = strict_json(pointer)
    assets = {p["content_path"]: body}
    for s in doc["stations"]:
        logo = s["logo"]
        if logo is None:
            continue
        name = logo["sha256"] + "." + EXTENSIONS[logo["mime_type"]]
        path = Path(objects) / name
        if path.is_symlink() or not path.is_file() or path.stat().st_size != logo["byte_size"]:
            raise ValueError("missing or invalid object")
        data = path.read_bytes()
        check_logo(logo, data)
        assets["objects/sha256/"+name] = data
    visible = dict(assets, **{"pointer.json":pointer,
                              "history/"+str(p["release_sequence"])+".json":pointer})
    return assets, visible, receipt


def rehearse_initial(repository, pointer, body, objects, *, anchor, checkpoint=None):
    """Two local CAS commits: resources first, then the pointer; exact retry only."""
    git = LocalGitLabTransport(repository)
    checkpoint = checkpoint or (lambda phase: None)
    assets, visible, receipt = public_files(pointer, body, objects, anchor=anchor)

    def head():
        raw = git._git("rev-parse", "--verify", "--quiet", REF, allow_missing=True)
        return ZERO if raw is None else raw.decode("ascii").strip()

    def parents(commit):
        return git._git("rev-list", "--parents", "-n", "1", commit).decode().split()[1:]

    def swap(old, new):
        if head() != old:
            raise ValueError("production rehearsal concurrency conflict")
        git._git("update-ref", REF, new, old)

    def readback(commit):
        git._verify_tree(commit, visible)
        if head() != commit:
            raise ValueError("production rehearsal head changed")
        # Verify the exact bytes reread from Git, not just caller buffers.
        p = git._git("show", commit+":pointer.json")
        b = git._git("show", commit+":"+strict_json(p)["content_path"])
        verify_release(p, b, **anchor)
        for path, data in assets.items():
            if git._git("show", commit+":"+path) != data:
                raise ValueError("production rehearsal readback mismatch")
        if head() != commit:
            raise ValueError("production rehearsal head changed")

    current = head()
    resumed = current != ZERO
    if current == ZERO:
        resource_commit = git._stage(assets, ZERO)
        git._verify_tree(resource_commit, assets)
        checkpoint("before_resources")
        swap(ZERO, resource_commit)
        checkpoint("after_resources")
    else:
        # A retry must see exactly the resource root or its exact pointer child.
        ancestry = parents(current)
        if len(ancestry) == 1:
            resource_commit = ancestry[0]
            if parents(resource_commit):
                raise ValueError("unexpected resource ancestry")
            git._verify_tree(resource_commit, assets)
            readback(current)
            return dict(receipt, commit=current, resource_commit=resource_commit,
                        resumed=True, local_rehearsal=True)
        if ancestry:
            raise ValueError("unexpected publication ancestry")
        resource_commit = current
    git._verify_tree(resource_commit, assets)
    if head() != resource_commit:
        raise ValueError("production rehearsal concurrency conflict")
    final = git._stage(visible, resource_commit)
    git._verify_tree(final, visible)
    checkpoint("before_pointer")
    swap(resource_commit, final)
    checkpoint("after_pointer")
    readback(final)
    return dict(receipt, commit=final, resource_commit=resource_commit,
                resumed=resumed, local_rehearsal=True)
