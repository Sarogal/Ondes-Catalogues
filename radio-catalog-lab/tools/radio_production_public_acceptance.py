"""Independent public GitHub Raw acceptance for production, with explicit fetch adapter."""
from radio_daily_baseline_verify import strict_json
from radio_daily_publication_simulator import check_logo
from radio_daily_logo_plan import EXTENSIONS
from radio_production_trust import BASE, verify_release
from radio_daily_public_https_reader import PublicHTTPSReader


def verify_public_distribution(pointer, body, objects, *, anchor, fetch):
    receipt=verify_release(pointer,body,**anchor)
    doc=strict_json(body)
    p=strict_json(pointer)
    def read(url,size,expected):
        response=fetch(url,size)
        if (response.status!=200 or response.effective_url!=url
                or response.body!=expected):
            raise ValueError("public distribution byte mismatch")
        return response.body
    read(BASE+"pointer.json",16384,pointer)
    read(BASE+p["content_path"],len(body),body)
    checked={}
    for s in doc["stations"]:
        logo=s["logo"]
        if logo is None:
            continue
        name=logo["sha256"]+"."+EXTENSIONS[logo["mime_type"]]
        path="objects/sha256/"+name
        if path not in objects:
            raise ValueError("expected artwork absent")
        if path not in checked:
            checked[path]=read(logo["url"],logo["byte_size"],objects[path])
        check_logo(logo,checked[path])
    read(BASE+"pointer.json",16384,pointer)
    return dict(receipt,public_bytes_verified=True,artwork_verified=len(checked),
                deployment_verified=False,publication_allowed=False)


def verify_production_https(pointer,body,objects,*,anchor):
    """Real public HTTPS readback; never changes a ref or claims deployment."""
    verify_release(pointer,body,**anchor)
    p=strict_json(pointer)
    resources={BASE+"pointer.json":16384,BASE+p["content_path"]:len(body)}
    for station in strict_json(body)["stations"]:
        logo=station["logo"]
        if logo:
            url=logo["url"]
            if url in resources and resources[url]!=logo["byte_size"]:
                raise ValueError("inconsistent artwork byte length")
            resources[url]=logo["byte_size"]
    return verify_public_distribution(pointer,body,objects,anchor=anchor,
        fetch=PublicHTTPSReader(resources,max_seconds=300))
