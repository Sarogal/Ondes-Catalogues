"""Protected initial production signing gate; not a workflow or key provisioner.

Owner approval and rights receipt are independently pinned. No private key is
loaded until these gates pass. No file, network, ref or secret mutation.
"""
import base64
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat,load_pem_private_key
from radio_daily_baseline_verify import FIELDS,strict_json
from radio_daily_v9_generator import digest,encode
from radio_production_cutover_guard import check_authorization
from radio_production_trust import verify_release


def sign_initial(body,rights_bytes,marker,*,authorization,load_key,expected_sequence,published_at):
    if not callable(load_key):
        raise ValueError("protected key loader required")
    preflight=check_authorization(body,rights_bytes,marker,**authorization)
    doc=strict_json(body)
    if type(expected_sequence) is not int or expected_sequence<9 or preflight["sequence"]!=expected_sequence:
        raise ValueError("unapproved initial sequence")
    if not isinstance(published_at,str) or published_at!=doc["generated_at"]:
        raise ValueError("exact reviewed publication timestamp required")
    # Verify namespace and descriptors before accessing the key.
    from radio_production_artwork_audit import PRODUCTION_BASE
    from radio_daily_logo_plan import EXTENSIONS
    from radio_artwork_negative_evidence import reject_reason
    for s in doc["stations"]:
        logo=s["logo"]
        if logo and (logo["url"]!=PRODUCTION_BASE+logo["sha256"]+"."+EXTENSIONS[logo["mime_type"]]
                     or reject_reason(logo["sha256"],logo["url"])):
            raise ValueError("invalid production artwork")
    key=load_key()
    if not isinstance(key,Ed25519PrivateKey):
        raise ValueError("production Ed25519 private key required")
    public=base64.b64encode(key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)).decode("ascii")
    if public!=authorization["public_key"]:
        raise ValueError("private key does not match approved public pin")
    sha=authorization["approved_sha"]
    kid=authorization["key_id"]
    p=dict(schema_version=1,catalog_id="grosses-ondes-radio",release_sequence=expected_sequence,
           published_at=published_at,content_sha256=sha,content_length=len(body),
           content_path="releases/"+sha+".json")
    message=("GO-RADIO-CATALOG-POINTER-V1\n"+"".join(str(p[k])+"\n" for k in FIELDS)+kid+"\n").encode()
    p["signature"]=dict(algorithm="Ed25519",key_id=kid,signature_base64=base64.b64encode(key.sign(message)).decode("ascii"))
    pointer=encode(p)
    receipt=verify_release(pointer,body,public_key=public,key_id=kid,expected_sha=sha,expected_sequence=expected_sequence)
    return pointer,dict(receipt,authorization_preflight=preflight,signature_created=True,
                        publication_performed=False,publication_allowed=False)


def encrypted_key_loader(pem,password):
    """Protected caller supplies bytes, never discovers or prints credentials."""
    if not isinstance(pem,bytes) or not 0<len(pem)<=16384 or not isinstance(password,bytes) or not password:
        raise ValueError("encrypted production key material required")
    if not pem.startswith(b"-----BEGIN ENCRYPTED PRIVATE KEY-----"):
        raise ValueError("encrypted PKCS8 key required")
    return load_pem_private_key(pem,password=password)
