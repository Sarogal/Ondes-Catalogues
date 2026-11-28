"""Production daily candidate composition, without signing or publishing.

Reuse the independent admission, repair, status and merge gates. Artwork edits
remain deferred until production provenance and rights validation are integrated.
No change never creates a new version.
"""
from radio_daily_baseline_verify import strict_json, validate_shape
from radio_daily_combined_release_validation import compose
from radio_daily_v9_generator import digest
from radio_stream_recheck_ledger import parse_day
from radio_production_trust import verify_release
from radio_production_artwork_audit import PRODUCTION_BASE
from radio_daily_logo_plan import EXTENSIONS
from radio_artwork_negative_evidence import reject_reason

KINDS={"admission","repair","status","merge","logo"}


def build_daily(pointer, raw, *, anchor, day, operations):
    day=parse_day(day)
    verify_release(pointer,raw,**anchor)
    old=strict_json(raw)
    if day<old["generated_at"][:10]:
        raise ValueError("daily evidence predates production baseline")
    if not isinstance(operations,dict) or set(operations)-KINDS:
        raise ValueError("unknown daily operation")
    held=["logo"] if "logo" in operations else []
    chosen={k:v for k,v in operations.items() if k!="logo"}
    candidate=compose(pointer,raw,anchor=anchor,day=day,operations=chosen,objects={})
    if candidate is not None:
        new=strict_json(candidate)
        validate_shape(new)
        if new["release_sequence"]!=old["release_sequence"]+1:
            raise ValueError("not immediate successor")
        if new["stations"]==old["stations"] and new["tombstones"]==old["tombstones"]:
            raise ValueError("artificial release")
        existing={s["go_station_id"]:s["logo"] for s in old["stations"]}
        # No implicit artwork grant via admission/repair/merge. Surviving
        # stations must keep their own exact descriptor, or no logo for new IDs.
        for s in new["stations"]:
            logo=s["logo"]
            if logo!=existing.get(s["go_station_id"]):
                raise ValueError("unreviewed artwork delta")
            if logo and (logo["url"]!=PRODUCTION_BASE+logo["sha256"]+"."+EXTENSIONS[logo["mime_type"]]
                         or reject_reason(logo["sha256"],logo["url"])):
                raise ValueError("invalid production artwork")
    return candidate, {"schema_version":1,"scan_date":day,
        "baseline_sha256":digest(raw),"baseline_sequence":old["release_sequence"],
        "candidate_sha256":digest(candidate) if candidate is not None else None,
        "candidate_sequence":old["release_sequence"]+1 if candidate is not None else None,
        "outcome":"candidate" if candidate is not None else "no_qualified_change",
        "operations":sorted(chosen),"held_operations":held,
        "signed":False,"publication_allowed":False,
        "live_evidence_executed_by_this_module":False}
