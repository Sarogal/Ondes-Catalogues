"""Recover original station artwork provenance without authorizing rehosting."""
from collections import Counter
from urllib.parse import urlsplit
from radio_daily_baseline_verify import strict_json,validate_shape
from radio_daily_v9_generator import digest
from radio_daily_missing_logo import discover_page,LOGO_KINDS,page_failure_code
from radio_daily_editorial_preview import fetch_html
from radio_daily_logo_maintenance import source_policy,valid_metadata,metadata
from radio_catalog_logo_pilot_probe import fetch_strict_https,decode_image,MAX_LOGO_BYTES
from radio_artwork_negative_evidence import reject_reason,social_link
from radio_production_provenance import inventory
from radio_stream_recheck_ledger import parse_day


def review(old_raw,raw,*,expected_sha,day,limit=8,fetch_page=fetch_html,fetch_image=fetch_strict_https,decode=decode_image):
    day=parse_day(day)
    if digest(raw)!=expected_sha or type(limit) is not int or not 0<=limit<=8:
        raise ValueError("exact candidate and bounded provenance budget required")
    old,doc=strict_json(old_raw),strict_json(raw)
    validate_shape(doc)
    provenance=inventory(old,doc)
    by_id={r["station_id"]:r for r in provenance["records"]}
    queue=sorted((s for s in doc["stations"] if s["logo"] and s.get("homepage")
                  and s["status"].get("reason_code")!="synthetic_diagnostic_not_for_playback"),
                 key=lambda s:(s["status"]["state"]!="active",s["go_station_id"]))
    records=[]
    for s in queue[:limit]:
        sid=s["go_station_id"]
        row=dict(station_id=sid,expected_image_sha256=s["logo"]["sha256"],
                 source_category=by_id[sid]["action"],source_url=None,observed_image_sha256=None,
                 rights_verified=False,rehosting_authorized=False,official_source_verified=False)
        try:
            page,body,choices=discover_page(s,fetch_page)
            if len(choices)!=1:
                row["outcome"]="no_unique_station_artwork"
            else:
                url,kind=next(iter(choices.items()))
                if kind not in LOGO_KINDS or source_policy(url)!="eligible" or social_link(url) or reject_reason("",url):
                    row["outcome"]="source_held"
                else:
                    data,mime=fetch_image(url,urlsplit(url).hostname)
                    if not isinstance(data,bytes) or not 0<len(data)<=MAX_LOGO_BYTES:
                        raise ValueError("invalid image bytes")
                    decoded,width,height=decode(data)
                    observed=dict(imageSha256=digest(data),mime=decoded,width=width,height=height,byteLength=len(data))
                    if mime!=decoded or not valid_metadata(observed) or reject_reason(observed["imageSha256"],url):
                        row["outcome"]="image_held"
                    else:
                        row.update(source_url=url,source_kind=kind,observed_image_sha256=observed["imageSha256"],
                                   page_sha256=digest(body),page_url=page)
                        row["outcome"]="exact_station_artwork_match" if observed==metadata(s["logo"]) else "different_station_artwork_review"
                        row["official_source_verified"]=observed==metadata(s["logo"])
        except Exception as exc:
            row["outcome"]="fetch_or_validation_held"
            row["reason"]=page_failure_code(exc)
        records.append(row)
    return dict(schema_version=1,scan_date=day,baseline_sha256=expected_sha,eligible=len(queue),
                attempted=len(records),counts=dict(Counter(r["outcome"] for r in records)),records=records,
                catalogue_changed=False,publication_allowed=False,rights_verified=False)
