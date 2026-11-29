"""Owner review worklist, grouped by observed official homepage domain.

Grouping is a contact lead only, not a rights-holder conclusion or permission.
Never change catalogues, grant rights, send requests or authorize signing.
"""
import csv,io,os,zipfile
from collections import defaultdict,Counter
from pathlib import Path
from urllib.parse import urlsplit
from radio_daily_baseline_verify import strict_json,validate_shape
from radio_daily_v9_generator import digest,encode

SHA="d28105c34c3fb5ab8937025d24ba2ab511a5f8f9ad001e9c795e0134bb5db7fa"

def host(value):
    if not isinstance(value,str):
        return ""
    return (urlsplit(value).hostname or "").lower().removeprefix("www.")

def group_key(station):
    h=host(station.get("homepage"))
    name=str(station.get("name",station.get("display_name",""))).casefold()
    for root in ("radcap.ru","radiobob.de","laut.fm"):
        if h==root or h.endswith("."+root):
            return root
    if h:
        return h
    # Never infer a provider solely from a shared image or a station name.
    return "unresolved:"+station["go_station_id"]

def build(body):
    if digest(body)!=SHA:
        raise ValueError("exact reviewed V11 bytes required")
    doc=strict_json(body)
    validate_shape(doc)
    groups=defaultdict(list)
    all_images=defaultdict(list)
    for s in doc["stations"]:
        if s["logo"] is None:
            continue
        row=dict(station_id=s["go_station_id"],name=s.get("name",s.get("display_name","")),
                 homepage=s.get("homepage"),sha256=s["logo"]["sha256"],status=s["status"]["state"],
                 contact_group=group_key(s),rights_state="permission_not_documented")
        groups[row["contact_group"]].append(row)
        all_images[row["sha256"]].append(row)
    assert len(all_images)==187 and sum(map(len,groups.values()))==263
    rows=[]
    for key,stations in groups.items():
        hashes={s["sha256"] for s in stations}
        rows.append(dict(contact_group=key,station_references=len(stations),distinct_images=len(hashes),
            active_references=sum(s["status"]=="active" for s in stations),
            shared_with_other_groups=sum(len({s["contact_group"] for s in all_images[h]})>1 for h in hashes),
            stations=sorted(stations,key=lambda s:s["station_id"]),authorization="not_documented"))
    rows.sort(key=lambda g:(-g["station_references"],-g["distinct_images"],g["contact_group"]))
    return dict(schema_version=1,candidate_sha256=SHA,distinct_images=len(all_images),
                station_references=sum(map(len,groups.values())),contact_groups=len(rows),
                rights_approved=0,publication_allowed=False,groups=rows)

def main():
    root=Path(os.environ["RUNNER_TEMP"])
    path=root/"rights-candidate.zip"
    assert digest(path.read_bytes())=="58d36b744ae6512c932cec5178ee8991024ef12e193a623d2199393b4a8ffcdf"
    with zipfile.ZipFile(path) as z:
        body=z.read("unsigned-candidate.json")
    report=build(body)
    out=root/"radio-rights-contact-worklist"
    out.mkdir()
    (out/"worklist.json").write_bytes(encode(report))
    with (out/"worklist.csv").open("w",encoding="utf-8-sig",newline="") as stream:
        w=csv.DictWriter(stream,fieldnames=["contact_group","station_id","name","homepage","sha256","status","rights_state"])
        w.writeheader()
        for g in report["groups"]:
            for row in g["stations"]:
                w.writerow({k:("'"+v if isinstance(v,str) and v.startswith(("=","+","-","@")) else v) for k,v in row.items()})
    print("RADIO_RIGHTS_CONTACT_GROUPS",report["contact_groups"],"images",report["distinct_images"],"references",report["station_references"],"approved",report["rights_approved"])
    for g in report["groups"][:20]:
        print("RADIO_RIGHTS_CONTACT_LEAD",g["contact_group"],g["station_references"],g["distinct_images"],g["shared_with_other_groups"])
    assert digest(body)==SHA

if __name__=="__main__":
    main()
