"""Production-only bounded GitHub readback; no write methods or key access."""
from radio_daily_github_readback import GitHubReadback
from radio_daily_github_json_reader import GitHubJSONReader, BASE
from radio_daily_github_transfer_contract import DESTINATION
from radio_daily_git_lab_transport import ZERO
from radio_daily_baseline_verify import strict_json
from radio_daily_logo_plan import EXTENSIONS
from radio_daily_publication_simulator import check_logo
from radio_production_trust import verify_release

REF = "refs/heads/radio-catalog-production"


class ProductionJSONReader(GitHubJSONReader):
    _ref_path = BASE + "/git/ref/" + REF.removeprefix("refs/")


class ProductionReadback(GitHubReadback):
    _ref = REF

    def verify_current(self, *, anchor):
        """Independent exact-ref and byte verification; no deployment claim."""
        commit = self.read_head(DESTINATION, REF)
        if commit == ZERO:
            raise ValueError("production ref absent")
        files = self.read_tree(DESTINATION, commit)
        pointer = files.get("pointer.json")
        if pointer is None:
            raise ValueError("production pointer absent")
        p = strict_json(pointer)
        # Derive path from independent digest, not unauthenticated pointer.
        path = "releases/" + anchor["expected_sha"] + ".json"
        body = files.get(path)
        if body is None:
            raise ValueError("approved production body absent")
        receipt = verify_release(pointer, body, **anchor)
        if files.get("history/"+str(p["release_sequence"])+".json") != pointer:
            raise ValueError("production history receipt absent or changed")
        doc = strict_json(body)
        verified = set()
        for s in doc["stations"]:
            logo = s["logo"]
            if not logo:
                continue
            name = "objects/sha256/"+logo["sha256"]+"."+EXTENSIONS[logo["mime_type"]]
            if name not in files:
                raise ValueError("production artwork absent")
            if name not in verified:
                check_logo(logo, files[name])
                verified.add(name)
        if self.read_head(DESTINATION, REF) != commit:
            raise ValueError("production ref changed during readback")
        return dict(receipt, commit=commit, artwork_verified=len(verified),
                    remote_readback_verified=True, deployment_verified=False)
