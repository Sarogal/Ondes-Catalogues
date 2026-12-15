"""Private Git-backed reservation/proof envelope, not an activated workflow.

Caller MUST authenticate fresh private and Publisher checkouts, supply the
current trusted admission registries, hold the shared service locks/budgets,
and push/re-read the reservation before invoking completion in the SAME job.
No credentials, commits, pushes, automatic admissions or event publication.
"""
import copy
from pathlib import Path

from scripts import concert_artist_scope_contract as scope
from scripts import music_publisher_registry_git as git_store
from scripts import musicbrainz_match_storage as storage
from scripts import musicbrainz_batch_pilot as pilot
from scripts import music_international_admission_registry as registry
from scripts import music_international_admission_contract as contract
from scripts import music_logo_claims as logo_claims

TARGET = "automation/concerts/intake/musicbrainz-batch-pilot.json"
SCHEMA = "grossesondes.music.private-batch-pilot-storage.v1"
REPORT_SCHEMA = "grossesondes.music.private-batch-qualification.v1"


def empty():
    return {"schema": SCHEMA, "pilot": pilot.empty(), "reports": {},
            "eventPublicationAllowed": False}


def validate(envelope):
    scope.require(isinstance(envelope, dict) and set(envelope) == set(empty())
                  and envelope["schema"] == SCHEMA
                  and envelope["eventPublicationAllowed"] is False
                  and isinstance(envelope["reports"], dict)
                  and len(envelope["reports"]) <= pilot.MAX_ATTEMPTS)
    state = envelope["pilot"]
    pilot.validate(state)
    proven = set()
    for day, report in envelope["reports"].items():
        observed = registry.observed_date(day)
        scope.require(state["day"] is not None and day <= state["day"]
                      and isinstance(report, dict) and set(report) - {"logoFileHints"} == {
                          "schema", "sourceSha256", "archiveDate", "observedOn",
                          "candidatePairs", "rowsScanned", "identityMatches",
                          "qualifiedProofCount", "unconfirmedCount", "privateProofs",
                          "requiresEditorialAdmission", "eventPublicationAllowed",
                          "commercialReuseCleared"})
        scope.require(report["schema"] == REPORT_SCHEMA and report["observedOn"] == day
                      and pilot.history.digest(report["sourceSha256"])
                      and 0 <= (observed-registry.observed_date(report["archiveDate"])).days <= 7
                      and report["requiresEditorialAdmission"] is True
                      and report["eventPublicationAllowed"] is False
                      and report["commercialReuseCleared"] is False)
        for key in ("candidatePairs", "rowsScanned", "identityMatches",
                    "qualifiedProofCount", "unconfirmedCount"):
            scope.require(type(report[key]) is int and report[key] >= 0)
        scope.require(1 <= report["candidatePairs"] <= pilot.batch.MAX_BATCH_IDS
                      and report["qualifiedProofCount"] <= report["identityMatches"] <= report["candidatePairs"]
                      and report["rowsScanned"] >= report["identityMatches"]
                      and report["qualifiedProofCount"] + report["unconfirmedCount"] == report["candidatePairs"]
                      and isinstance(report["privateProofs"], list)
                      and len(report["privateProofs"]) == report["qualifiedProofCount"])
        # Validate proof shape and provenance directly; never turn proofs into
        # admissions, not even as an intermediate storage representation.
        seen_q, seen_m = set(), set()
        for proof in report["privateProofs"]:
            scope.require(isinstance(proof, dict) and set(proof) == {
                "evidenceKind", "wikidataId", "musicbrainzId", "name", "artistType",
                "genreQids", "genres", "genreEvidenceLicenses", "genreEvidenceBySource",
                "genreConfidence", "commercialReuseCleared", "scope",
                "requiresEditorialAdmission", "eventPublicationAllowed"})
            q, m = proof["wikidataId"], proof["musicbrainzId"]
            key = pilot.scheduler.pair_key(q, m)
            scope.require(key not in proven and q not in seen_q and m not in seen_m
                          and proof["evidenceKind"] == "reciprocal_international_directory_genre"
                          and bool(scope.exact(proof["name"]))
                          and proof["artistType"] in ("Group", "Person")
                          and proof["scope"] == "artist_music_only"
                          and proof["requiresEditorialAdmission"] is True
                          and proof["eventPublicationAllowed"] is False
                          and proof["commercialReuseCleared"] is False)
            sources = proof["genreEvidenceBySource"]
            scope.require(isinstance(sources, dict) and bool(sources)
                          and set(sources).issubset(contract.GENRE_EVIDENCE_LICENSES)
                          and proof["genreEvidenceLicenses"] == {
                              k: contract.GENRE_EVIDENCE_LICENSES[k] for k in sources}
                          and all(sources.values()))
            wd = registry.identifiers(sources.get("wikidata:P136", []), contract.qid)
            mb = registry.identifiers(sources.get("musicbrainz:genre-associations", []), contract.qid)
            level, genres = contract.genre_decision(wd, mb, wd_present=bool(wd), mb_present=bool(mb))
            scope.require(level in contract.QUALIFIED_LEVELS and proof["genreConfidence"] == level
                          and proof["genreQids"] == genres
                          and proof["genres"] == sorted(contract.GENRES[g] for g in genres))
            proven.add(key)
            seen_q.add(q)
            seen_m.add(m)
        if "logoFileHints" in report:
            hints = report["logoFileHints"]
            groups = {p["wikidataId"]: p["musicbrainzId"] for p in report["privateProofs"]
                      if p["artistType"] == "Group"}
            scope.require(isinstance(hints, list) and 0 < len(hints) <= len(groups))
            ids = []
            for row in hints:
                scope.require(isinstance(row, dict) and set(row) == {
                    "wikidataId", "musicbrainzId", "commonsFilenames"})
                q = row["wikidataId"]
                names = row["commonsFilenames"]
                scope.require(contract.qid(q) and q in groups
                              and row["musicbrainzId"] == groups[q]
                              and isinstance(names, list) and 1 <= len(names) <= logo_claims.MAX_LOGOS
                              and all(logo_claims.valid_filename(n) for n in names)
                              and names == sorted(set(names)))
                ids.append(q)
            scope.require(ids == sorted(set(ids)))
    scope.require(proven == {k for k, row in state["attempts"].items()
                             if row["status"] == "qualified"})


def committed(repo, base):
    row = git_store.git(repo, "ls-tree", "-z", base, "--", TARGET)
    if not row:
        return None
    scope.require(row.endswith(b"\x00") and row.count(b"\x00") == 1)
    meta, name = row[:-1].split(b"\t", 1)
    mode, kind, oid = meta.decode("ascii").split()
    scope.require(mode == "100644" and kind == "blob" and name.decode() == TARGET
                  and git_store.SHA.fullmatch(oid))
    size = int(git_store.git(repo, "cat-file", "-s", oid))
    scope.require(0 < size <= storage.MAX_BYTES)
    raw = git_store.git(repo, "cat-file", "blob", oid)
    scope.require(len(raw) == size)
    return raw


def target_at(repo, raw):
    target = repo / TARGET
    for part in reversed(target.parents):
        if part == repo or repo not in part.parents:
            continue
        scope.require(part.is_dir() and not part.is_symlink())
    scope.require(not target.is_symlink())
    if raw is None:
        scope.require(not target.exists())
    else:
        scope.require(target.is_file() and target.stat().st_size == len(raw)
                      and target.read_bytes() == raw)
    return target


def load(repo, base, *, allow_bootstrap=False):
    repo = Path(repo).resolve()
    storage.check_checkout(repo, base)
    raw = committed(repo, base)
    target_at(repo, raw)
    if raw is None:
        scope.require(allow_bootstrap is True
                      and not git_store.git(repo, "log", "--first-parent", "--full-history",
                                            "--no-renames", "-1", "--format=%H", base,
                                            "--", TARGET).strip())
        envelope = empty()
    else:
        envelope = git_store.decode(raw)
    validate(envelope)
    return envelope, raw


def write(repo, base, raw, envelope):
    repo = Path(repo).resolve()
    validate(envelope)
    payload = git_store.encode(envelope)
    storage.check_checkout(repo, base)
    scope.require(committed(repo, base) == raw)
    storage.write_atomic(target_at(repo, raw), payload)


def reserve(repo, base, reciprocal, single, *, now, expected_sha,
            preview=True, allow_bootstrap=False):
    """Preview is read-only. Reservation uses only committed private inputs."""
    scope.require(type(preview) is bool)
    repo = Path(repo).resolve()
    envelope, raw = load(repo, base, allow_bootstrap=allow_bootstrap)
    state = envelope["pilot"]
    if state["reservation"] is not None:
        ticket = state["reservation"]
        if now < ticket["reservedAt"] + pilot.RESERVATION_TTL:
            return {"status": "previous_reservation_held", "reservedCount": 0}
        updated = pilot.abandon(state, now=now)
        status, count = "recovered", 0
    else:
        memory = storage.committed_bytes(repo, base, storage.GENRE_TARGET)
        checkpoint = storage.committed_bytes(repo, base, storage.SOURCE)
        scope.require(memory is not None and checkpoint is not None)
        intake = storage.committed_bytes(repo, base, storage.INTAKE_REGISTRY)
        updated, ticket = pilot.reserve(state, git_store.decode(memory),
                                        git_store.decode(checkpoint), reciprocal, single,
                                        now=now, expected_sha=expected_sha,
                                        intake=git_store.decode(intake) if intake is not None else None)
        if ticket is None:
            return {"status": "not_due", "reservedCount": 0}
        status, count = "reserved", len(ticket["keys"])
    if not preview:
        envelope["pilot"] = updated
        write(repo, base, raw, envelope)
    return {"status": status, "reservedCount": count, "preview": preview,
            "eventPublicationAllowed": False}


def complete(repo, base, ticket, *, now, archive, archive_date, expected_sha,
             genre_attested, transport):
    """Same-job completion only; explicit transport and externally held lock.

    No CLI or workflow calls this function yet. The future orchestrator
    MUST revalidate the reservation, archive and global service holds before
    network use, and must never replay it after an interrupted job.
    """
    repo = Path(repo).resolve()
    envelope, raw = load(repo, base)
    scope.require(transport is not None and envelope["pilot"]["reservation"] == ticket)
    updated, report = pilot.execute(envelope["pilot"], ticket, now=now,
                                    archive=archive, archive_date=archive_date,
                                    expected_sha=expected_sha, genre_attested=genre_attested,
                                    transport=transport)
    envelope = completed_envelope(envelope, updated, report, ticket, now=now,
                                  archive_date=archive_date, expected_sha=expected_sha)
    write(repo, base, raw, envelope)
    return {"status": "held" if report is None else "completed",
            "qualifiedProofCount": 0 if report is None else report["qualifiedProofCount"],
            "eventPublicationAllowed": False}


def completed_envelope(envelope, updated, report, ticket, *, now, archive_date, expected_sha):
    """Pure envelope construction for an independently executed reserved batch."""
    validate(envelope)
    scope.require(envelope["pilot"]["reservation"] == ticket)
    envelope = copy.deepcopy(envelope)
    envelope["pilot"] = updated
    if report is not None:
        day = pilot.scheduler.day_for(now).isoformat()
        scope.require(day not in envelope["reports"]
                      and report["sourceSha256"] == ticket["sourceSha256"] == expected_sha
                      and report["archiveDate"] == archive_date.isoformat()
                      and report["observedOn"] == day
                      and report["candidatePairs"] == len(ticket["keys"]))
        envelope["reports"][day] = copy.deepcopy(report)
    validate(envelope)
    return envelope
