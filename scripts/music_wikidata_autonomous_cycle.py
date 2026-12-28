"""Single budgeted musical operation per common music cycle.

Only a trusted workflow may invoke execute mode, while holding the existing
intake and Publisher locks and after draining legacy writers. Preview is
default and may be memory-only. No event publication, direct artist request,
receipt restoration, retry or fallback after an attempted artist operation.
In opt-in bulk mode only, a committed archive preparation may precede the
single qualification after a fresh authenticated preflight of the new head.
"""
from pathlib import Path

from scripts import concert_artist_scope_contract as scope
from scripts.musicbrainz_batch_qualification import MAX_BATCH_IDS
from scripts import music_wikidata_common_preview as preview
from scripts import music_wikidata_private_recovery as recovery
from scripts import musicbrainz_dated_bundle as bundle
from scripts import musicbrainz_renewable_refresh_controller as refresh
from scripts import music_wikidata_renewable_batch_controller as qualify
from scripts import music_wikidata_private_regular_controller as regular
from scripts import music_wikidata_reciprocal_controller as reciprocal
from scripts import music_autonomous_slot_guard as slots

gate, remote = recovery.gate, recovery.remote

STAGES = frozenset(("archive_fetch", "archive_refresh", "batch_qualification",
                    "regular_lane", "reciprocal_admission"))


def archive_preferred(plan, *, now):
    """Keep regular work moving even when archive preparation repeatedly fails.

    Prefer archive in alternating nominal two-hour slots. A slot without
    regular work may still prepare the archive. This is a preference, not
    a new operation, retry or authorization. Use the same :49 UTC boundary
    as the durable slot guard, rather than the wall-clock hour boundary.
    """
    if plan["status"] != "would_select" or plan["lane"] not in (
            "discovery", "name_research", "reciprocal_admission"):
        return True
    index = (slots.slot_at(now) - slots.OFFSET) // slots.PERIOD
    return index % 2 == 0


def run(public_repo, public_base, private_repo, private_base, *,
        clock, mode="preview", archive_dir=None, keyring=None, observe_hold=None, bulk_admissions=False, observe_stage=None):
    scope.require(callable(clock) and (observe_stage is None or callable(observe_stage))
                  and mode in ("preview","execute")
                  and type(bulk_admissions) is bool and (not bulk_admissions or mode=="execute")
                  and (archive_dir is None) == (keyring is None))
    public, private = Path(public_repo).resolve(), Path(private_repo).resolve()
    args = (public,public_base,private,private_base)
    now = gate.clock.timestamp(clock())
    result = {"mode":mode,"action":"none","status":"not_due",
              "archiveAuthenticated":False,"reservationWritten":False,
              "historyWritten":False,"reservationRecovered":False,
              "eventPublicationAllowed":False}

    def mark(stage):
        scope.require(stage in STAGES)
        if observe_stage is not None:
            observe_stage(stage)

    def unchanged():
        preview.match.check_checkout(private,private_base)
        preview.preflight.publisher.load(public,public_base)
        scope.require(remote.remote_head(public)==public_base
                      and remote.remote_head(private)==private_base)

    def finish(action, status, **metrics):
        if mode=="preview" or action=="none":
            unchanged()
        return dict(result,action=action,status=status,**metrics)

    held = recovery.run(*args,now=now,preview=True)
    scope.require(held["reservationCleared"] is False
                  and held["eventPublicationAllowed"] is False
                  and held["networkQualificationAllowed"] is False)
    if held["status"]=="held":
        return finish("none","held")
    if held["status"]=="requires_separate_recovery":
        out = reciprocal.run(*args,clock=clock,mode=mode)
        scope.require(out["eventPublicationAllowed"] is False
                      and out["reservationWritten"] is False
                      and out["status"] in ("held","would_recover","recovered"))
        return finish("reciprocal_recovery",out["status"],
                      reservationRecovered=out["reservationRecovered"])
    if held["status"]=="would_recover":
        if mode=="preview":
            return finish("private_recovery","would_recover")
        out = recovery.run(*args,now=gate.clock.timestamp(clock()),preview=False)
        scope.require(out["status"]=="recovered" and out["reservationCleared"] is True
                      and out["networkQualificationAllowed"] is False
                      and out["eventPublicationAllowed"] is False)
        return finish("private_recovery","recovered",reservationRecovered=True)
    scope.require(held["status"]=="not_due")

    plan = preview.run(*args,now=now)
    scope.require(plan["reservationWritten"] is False
                  and plan["networkQualificationAllowed"] is False
                  and plan["eventPublicationAllowed"] is False
                  and plan["archiveAuthenticated"] is False
                  and type(plan["candidateCount"]) is int and 0<=plan["candidateCount"]<=MAX_BATCH_IDS)
    if plan["blockers"] or plan["status"] in ("held","recovery_only"):
        return finish("none","held")
    scope.require(plan["status"] in ("would_select","not_due"))

    # No large download once the daily batch opportunity is spent. When
    # no batch candidate is due, refresh at most once per UTC day to avoid
    # starving the regular lanes as the offline intake reseeds its memory.
    day = gate.clock.day_for(now)
    shared,_ = preview.shared.load(private,private_base)
    envelope,_ = preview.store.load(private,private_base)
    batch = envelope["pilot"]
    available = not ((shared["day"]==day.isoformat()
                       and shared["batchOperations"]>=gate.BATCH_DAILY_LIMIT)
                     or (batch["day"]==day.isoformat()
                         and batch["dailyRequests"]>=preview.store.pilot.DAILY_LIMIT))
    source = preview.match.committed_bytes(private,private_base,preview.match.SOURCE)
    raw = preview.match.committed_bytes(private,private_base,preview.match.TARGET)
    scope.require(source is not None and raw is not None)
    history = preview.git_store.decode(raw)
    qualify.history.validate(history)
    latest = history["latest"]
    scope.require(latest is None or qualify.history.day(latest["observedOn"])<=day)
    due_refresh = latest is None or latest["observedOn"]!=day.isoformat()
    hints = preview.match.research.hints(preview.git_store.decode(source),today=day)
    if (available and hints and (plan["candidateCount"]>0 or due_refresh)
            and archive_preferred(plan, now=now)):
        if archive_dir is None:
            scope.require(mode=="preview")
            return finish("archive","would_prepare_archive",candidateCount=plan["candidateCount"])
        folder,keys = Path(archive_dir).resolve(),Path(keyring).resolve()
        for path in (folder,keys):
            scope.require(all(path!=repo and repo not in path.parents
                              and path not in repo.parents for repo in (public,private)))
        scope.require(folder!=keys and folder not in keys.parents and keys not in folder.parents)
        unchanged()
        mark("archive_fetch")
        metadata = bundle.fetch(folder,keys,clock=clock)
        scope.require(metadata["archiveAuthenticated"] is True
                      and metadata["eventPublicationAllowed"] is False)
        at = gate.clock.timestamp(clock())
        scope.require(at>=now and gate.clock.day_for(at)==day
                      and bundle.fresh_date(metadata["snapshot"],day).isoformat()==metadata["archiveDate"])
        unchanged()
        # Legacy/preview mode retains terminal refresh. In opt-in bulk mode,
        # reuse the same authenticated archive after an independently committed
        # refresh and fresh preflight; never retry a qualification.
        coherent = qualify.coherent(private,private_base,sha=metadata["sourceSha256"],day=day)
        preparation = {}
        if not coherent or (plan["candidateCount"]==0 and due_refresh):
            mark("archive_refresh")
            out = refresh.run(*args,archive_dir=folder,keyring=keys,clock=clock,
                        prepared_snapshot=metadata["snapshot"],
                        mode="preview" if mode=="preview" else "refresh")
            scope.require(out["eventPublicationAllowed"] is False
                          and out["networkQualificationAllowed"] is False
                          and out["reservationWritten"] is False)
            scope.require(type(out["historyWritten"]) is bool
                          and type(out["changedFiles"]) is int
                          and 0<=out["changedFiles"]<=2)
            if not (bulk_admissions and out["status"]=="refreshed"
                    and out["historyWritten"] and out["archiveAuthenticated"]):
                return finish("archive_refresh",out["status"],
                              archiveAuthenticated=out["archiveAuthenticated"],
                              historyWritten=out["historyWritten"],changedFiles=out["changedFiles"])
            # The refresh controller has already verified the exact committed
            # two-memory transition. Rebind only to our checked-out child;
            # never follow a foreign remote head or accept a stale preflight.
            git = preview.git_store.git
            head = git(private,"rev-parse","HEAD").decode().strip()
            scope.require(head!=private_base and
                          git(private,"rev-list","--parents","-n","1",head).decode().split()
                          ==[head,private_base]
                          and remote.remote_head(private)==head
                          and remote.remote_head(public)==public_base)
            changed = git(private,"diff","--name-only",private_base,head).decode().splitlines()
            scope.require(len(changed)==out["changedFiles"] and len(changed)>0
                          and set(changed)<={preview.match.TARGET,preview.match.GENRE_TARGET})
            preview.match.check_checkout(private,head)
            current = gate.clock.timestamp(clock())
            scope.require(current>=at and gate.clock.day_for(current)==day
                          and qualify.coherent(private,head,sha=metadata["sourceSha256"],day=day))
            args = (public,public_base,private,head)
            preparation = {"historyWritten":True,"changedFiles":out["changedFiles"]}
            # qualify.run performs the full new committed readiness, signature,
            # shared hold, archive and reservation checks itself. A no-op is
            # terminal as well; no fallback to another musical lane.
        mark("batch_qualification")
        out = qualify.run(*args,archive_dir=folder,keyring=keys,clock=clock,
                    snapshot=metadata["snapshot"],mode="preview" if mode=="preview" else "qualify",
                    observe_hold=observe_hold,
                    **({"bulk_admissions":True} if bulk_admissions else {}))
        scope.require(out["eventPublicationAllowed"] is False
                      and 0<=out["qualifiedProofCount"]<=out["candidateCount"]<=MAX_BATCH_IDS)
        metrics = dict(preparation)
        if "durableAdmissionsAdded" in out:
            count = out["durableAdmissionsAdded"]
            scope.require(bulk_admissions and type(count) is int
                          and 0<=count<=out["qualifiedProofCount"])
            metrics["durableAdmissionsAdded"] = count
        return finish("batch_qualification",out["status"],
                      archiveAuthenticated=out["archiveAuthenticated"] or bool(preparation),
                      reservationWritten=out["reservationWritten"],
                      candidateCount=out["candidateCount"],qualifiedProofCount=out["qualifiedProofCount"], **metrics)

    lane = plan["lane"]
    if lane in regular.LANES:
        mark("regular_lane")
        out = regular.run(*args,clock=clock,mode=mode,expected_lane=lane)
        scope.require(out["eventPublicationAllowed"] is False)
        metrics = {k:out[k] for k in ("namesChecked","serviceHeld","discoveryOutcome","targetedOutcome","admissionsAdded",
                                      "logoBackfillChecked","logoBackfillFound","countryOnlyChecked","bookingProfilesObserved","bookingSnapshotsAdded",
                                      "wackenCardsObserved","wackenSnapshotsAdded",
                                      "summerBreezeCardsObserved","summerBreezeSnapshotsAdded") if k in out}
        return finish(lane,out["status"],reservationWritten=out["reservationWritten"],**metrics)
    if lane=="reciprocal_admission":
        mark("reciprocal_admission")
        out = reciprocal.run(*args,clock=clock,mode=mode)
        scope.require(out["eventPublicationAllowed"] is False
                      and out["reservationRecovered"] is False)
        metrics = {k:out[k] for k in ("admittedArtists","durableAdmissionsAdded") if k in out}
        return finish(lane,out["status"],reservationWritten=out["reservationWritten"],**metrics)
    scope.require(lane is None and plan["status"]=="not_due")
    return finish("none","not_due")
