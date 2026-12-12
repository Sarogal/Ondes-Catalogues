"""Explicit native DKIM preflight, with disposable synthetic RSA keys.

No real email, mailbox, DNS, external network, or dependency installation.
The private keys exist only in process memory, never logs or Git.
Run: python3 -m scripts.ondes_mail_dkim_preflight
"""
import base64
import json
import subprocess

from scripts import ondes_mail_dkim as verifier

DOMAIN=b"scene.example.invalid"
SELECTOR=b"fixture"
QUERY=SELECTOR+b"._domainkey."+DOMAIN+b"."
RAW=(b"From: Fixture <press@scene.example.invalid>\r\n"
     b"Subject: Concert metal\r\n"
     b"Date: Tue, 8 Dec 2026 12:00:00 +0000\r\n"
     b"MIME-Version: 1.0\r\n"
     b"Content-Type: text/plain; charset=utf-8\r\n"
     b"Content-Transfer-Encoding: 7bit\r\n"
     b"\r\nConcert metal 2027-05-01\r\n")
HEADERS=[b"from",b"subject",b"date",b"mime-version",b"content-type",
         b"content-transfer-encoding"]


def openssl(args,data=None):
    completed=subprocess.run(["/usr/bin/openssl",*args],input=data,
                             stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                             env={"PATH":"/usr/bin:/bin","LANG":"C"},
                             check=True,timeout=15,shell=False)
    if not 0<len(completed.stdout)<=16384:
        raise ValueError("fixture_key_held")
    return completed.stdout


def pair(bits=2048):
    private=openssl(["genrsa","-traditional",str(bits)])
    public=openssl(["rsa","-pubout","-outform","DER"],private)
    return private,b"v=DKIM1; k=rsa; p="+base64.b64encode(public)


def signed(dkim,private,*,length=False,body_mode=b"simple",headers=None):
    return dkim.sign(RAW,SELECTOR,DOMAIN,private,
                     canonicalize=(b"relaxed",body_mode),
                     include_headers=HEADERS if headers is None else headers,
                     length=length,signature_algorithm=b"rsa-sha256")+RAW


def run():
    report={"schema":"ondes.mail.dkim.native-preflight.v1","status":"blocked",
            "checks":{},"productionReady":False,"syntheticOnly":True}
    try:
        dkim=verifier.library()
        private,record=pair()
        other,other_record=pair()
        authentic=signed(dkim,private)
    except Exception:
        report["checks"]["dependencyAndFixture"]=False
        return report
    report["checks"]["dependencyAndFixture"]=True
    def passed(raw,key=record):
        result=verifier.verify_fixture(raw,{QUERY:key})
        return (result["status"]=="fixture_cryptographic_pass"
                and result["cryptographicDkimPassed"] is True
                and result["canonicalizedFullBodyVerified"] is True
                and not result["senderAuthenticated"] and not result["dmarcVerified"]
                and not result["spfVerified"] and not result["publicationAllowed"])
    def refused(raw,key=record):
        result=verifier.verify_fixture(raw,{QUERY:key})
        return result["status"]=="held" and not result["cryptographicDkimPassed"]
    cases={
        "valid_signature":lambda:passed(authentic),
        "body_modified":lambda:refused(authentic.replace(b"2027-05-01",b"2027-05-02")),
        "body_appended":lambda:refused(authentic+b"Additional concert\r\n"),
        "signed_subject_modified":lambda:refused(authentic.replace(b"Subject: Concert metal",
                                                                   b"Subject: Other event")),
        "unsigned_mime_header":lambda:refused(signed(dkim,private,headers=HEADERS[:-1])),
        "partial_body":lambda:refused(signed(dkim,private,length=True)),
        "wrong_public_key":lambda:refused(authentic,other_record),
        "forged_authentication_results":lambda:refused(
            b"Authentication-Results: forged.invalid; dkim=pass; dmarc=pass\r\n"+RAW),
        "relaxed_body_held":lambda:refused(signed(dkim,private,body_mode=b"relaxed")),
    }
    for name,test in cases.items():
        try:
            report["checks"][name]=test() is True
        except Exception:
            report["checks"][name]=False
    if all(report["checks"].values()):
        report["status"]="passed"
    return report


def main():
    report=run()
    print(json.dumps(report,sort_keys=True))
    return 0 if report["status"]=="passed" else 1


if __name__=="__main__":
    raise SystemExit(main())
