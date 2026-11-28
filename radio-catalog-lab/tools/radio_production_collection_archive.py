"""Archive and restore isolated production collection observations.

No publication, Git ref mutation, or authorization. Exact same-baseline
rehearsal only; a successor must use the independent migration gate.
"""
import re
import tempfile
from pathlib import Path
from radio_daily_baseline_verify import strict_json
from radio_daily_v9_generator import digest,encode
from radio_daily_state_snapshot import bounded,MAX_REPORT
from radio_stream_recheck_ledger import parse_day

BOUND=("maintenance-preview.json","repair-preview.json","repair-confirmation-preview.json",
       "status-transition-preview.json","logo-maintenance-preview.json","missing-logo-preview.json",
       "qualification-dossiers.json","decision-preview.json")
OBS=("candidates.json","ledger.json","stream-evidence.json","logo-preview.json",
     "editorial-preview.json","continuity-preview.json","hls-preview.json","metadata-preview.json",
     "artist-research-preview.json","recording-preview.json","wikidata-preview.json","discovery-retry.json")
NAMES=BOUND+OBS
MANIFEST="collection-manifest.json"


def check_reports(files,*,sha,day):
    if set(files)!=set(NAMES):
        raise ValueError("complete collection evidence required")
    for name,raw in files.items():
        report=strict_json(raw)
        if (not isinstance(report,dict) or report.get("schemaVersion")!=1
                or report.get("publicationAllowed") is not False
                or report.get("observationDate" if name=="stream-evidence.json" else "scanDate")!=day):
            raise ValueError("invalid observation binding: "+name)
        binding=report.get("catalogBaselineSha256")
        if (name in BOUND or binding is not None) and binding!=sha:
            raise ValueError("mixed catalogue evidence: "+name)
    from datetime import date
    from radio_daily_discovery_retry import load
    load(strict_json(files["discovery-retry.json"]),date.fromisoformat(day))
    discovery=strict_json(files["candidates.json"])
    if discovery.get("source")!="Radio Browser" or type(discovery.get("successfulPageCount")) is not int or discovery["successfulPageCount"]<1:
        raise ValueError("no successful directory observation")


def write_snapshot(directory,files,manifest):
    directory=Path(directory)
    if directory.exists() or directory.is_symlink():
        raise ValueError("fresh collection state directory required")
    with tempfile.TemporaryDirectory(prefix=".radio-collection-",dir=directory.parent) as tmp:
        stage=Path(tmp)/"snapshot"
        stage.mkdir()
        for name,raw in files.items():
            (stage/name).write_bytes(raw)
        (stage/MANIFEST).write_bytes(encode(manifest))
        if directory.exists() or directory.is_symlink():
            raise ValueError("collection state destination changed")
        stage.rename(directory)


def archive(root,out,*,sha,run_id,code_sha):
    root=Path(root)
    if not re.fullmatch(r"[a-f0-9]{64}",sha) or not re.fullmatch(r"[a-f0-9]{40}",code_sha) or type(run_id) is not int or run_id<1:
        raise ValueError("explicit collection anchors required")
    files={n:bounded(root/n,MAX_REPORT) for n in NAMES}
    day=parse_day(strict_json(files["candidates.json"])["scanDate"])
    check_reports(files,sha=sha,day=day)
    manifest=dict(schema_version=1,mode="isolated_unsigned_rehearsal",
                  baseline_sha256=sha,scan_date=day,source_run_id=run_id,
                  code_sha=code_sha,publication_allowed=False,
                  files={n:dict(sha256=digest(raw),length=len(raw)) for n,raw in sorted(files.items())})
    write_snapshot(out,files,manifest)
    return manifest


def restore(root,out,*,sha,day,expected_manifest_sha,expected_run_id,expected_code_sha):
    root=Path(root)
    day=parse_day(day)
    raw=bounded(root/MANIFEST,65536)
    if digest(raw)!=expected_manifest_sha:
        raise ValueError("collection manifest digest mismatch")
    m=strict_json(raw)
    if (m.get("schema_version")!=1 or m.get("mode")!="isolated_unsigned_rehearsal"
            or m.get("publication_allowed") is not False or m.get("baseline_sha256")!=sha
            or m.get("source_run_id")!=expected_run_id or m.get("code_sha")!=expected_code_sha
            or parse_day(m.get("scan_date"))>day or set(m.get("files",{}))!=set(NAMES)):
        raise ValueError("incompatible previous collection")
    if root.is_symlink() or {p.name for p in root.iterdir()}!=set(NAMES)|{MANIFEST}:
        raise ValueError("unexpected archived state files")
    files={n:bounded(root/n,MAX_REPORT) for n in NAMES}
    for n,data in files.items():
        if m["files"][n]!=dict(sha256=digest(data),length=len(data)):
            raise ValueError("collection file digest mismatch: "+n)
    check_reports(files,sha=sha,day=m["scan_date"])
    write_snapshot(out,files,m)
    return m
