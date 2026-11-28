"""Digest-bound rights review queue for production seed; intentionally block-only."""
import argparse
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit
from radio_daily_baseline_verify import strict_json, validate_shape
from radio_daily_v9_generator import digest, encode
from radio_production_provenance import inventory

BOB_TERMS="https://www.radiobob.de/radiobob/nutzungsbedingungen"
MYTUNER_TERMS="https://mytuner-radio.com/fr/termes/"
LAUT_TERMS="https://laut.fm/pages/terms_and_conditions"


def domain(url):
    return (urlsplit(url).hostname or "").lower() if url else ""


def under(host, root):
    return host==root or host.endswith("."+root)


def review(old,current):
    provenance=inventory(old,current)
    records={s["station_id"]:s for s in provenance["records"]}
    groups={}
    for s in current["stations"]:
        if s["logo"] is None:
            continue
        row=records[s["go_station_id"]]
        sha=s["logo"]["sha256"]
        group=groups.setdefault(sha,{"sha256":sha,"stations":[],"source_urls":set(),
                                     "policy_evidence":set(),"flags":set()})
        group["stations"].append(s["go_station_id"])
        url=row["prior_url"]
        group["source_urls"].add(url)
        host=domain(url)
        home=domain(s["homepage"])
        if under(home,"radiobob.de") or under(host,"radiobob.de"):
            group["policy_evidence"].add(BOB_TERMS)
            group["flags"].add("provider_private_use_terms_review_required")
        if host=="mytuner.global.ssl.fastly.net" or under(host,"mytuner-radio.com"):
            group["policy_evidence"].add(MYTUNER_TERMS)
            group["flags"].add("third_party_directory_reuse_restricted")
        if under(home,"laut.fm") or under(host,"laut.fm"):
            group["policy_evidence"].add(LAUT_TERMS)
            group["flags"].add("provider_and_station_rights_review_required")
        if row["action"]=="historical_mirror_rediscover":
            group["flags"].add("original_source_unresolved")
    result=[]
    for sha,g in sorted(groups.items()):
        result.append(dict(g,stations=sorted(g["stations"]),source_urls=sorted(g["source_urls"]),
            policy_evidence=sorted(g["policy_evidence"]),flags=sorted(g["flags"]),
            rights_state="permission_not_documented",rehosting_authorized=False))
    counts=Counter(flag for g in result for flag in g["flags"])
    return {"schema_version":1,"groups":result,"distinct_logos":len(result),
            "references":sum(len(g["stations"]) for g in result),
            "flag_counts_distinct":dict(sorted(counts.items())),
            "authorized_distinct":0,"publication_allowed":False}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for arg in ("source","candidate","report"):
        p.add_argument("--"+arg,type=Path,required=True)
    a=p.parse_args()
    old,new=a.source.read_bytes(),a.candidate.read_bytes()
    if any(not 0<len(x)<=10485760 for x in (old,new)):
        raise ValueError("input size")
    r=review(strict_json(old),strict_json(new))
    r.update(source_sha256=digest(old),candidate_sha256=digest(new))
    with a.report.open("xb") as f:
        f.write(encode(r))
    print("RADIO_PRODUCTION_RIGHTS_QUEUE",r["distinct_logos"],r["references"],r["flag_counts_distinct"])


if __name__=="__main__":
    main()
