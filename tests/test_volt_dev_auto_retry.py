# -*- coding: utf-8 -*-
"""VOLT development requests: a failed attempt is retried by itself (2026-11-29)."""
from datetime import datetime, timedelta

from app.models.volt_models import VoltDevEvent, VoltDevJob
from tests.test_volt_dev_relay import H, _base, _next, _report, _submit, dev  # noqa: F401  (fixture import)
from tests.test_volt_recruiting import volt  # noqa: F401  (fixture import)


def _on(monkeypatch, n=3):
    monkeypatch.setenv("VOLT_DEV_AUTO_RETRY_MAX", str(n))


def _job(dev):
    dev["db"].expire_all()
    return dev["db"].query(VoltDevJob).order_by(VoltDevJob.number.desc()).first()


def test_failed_tests_retry_by_themselves_and_the_next_attempt_hears_why(dev, monkeypatch):
    _on(monkeypatch)
    job = _submit(dev, dev["staff"]).json()
    _next(dev)
    r = _report(dev, job["id"], status="tests_failed", tests_passed=False, tests_summary="2 failed in test_volt_x.py",
                detail="Tests or build failed. Retry after a fix.")
    assert r.json()["status"] == "queued"
    j = _job(dev)
    assert j.attempt == 2 and j.status_detail.startswith("Retrying automatically (attempt 2 of 3)")
    w = _next(dev, run_id="801").json()
    assert w["action"] == "code" and w["job"]["branch"] == "volt-dev/dev-1-a2"
    assert "2 failed in test_volt_x.py" in w["job"]["previous_failure"]
    # No failure email while a retry follows.
    from app.models.volt_models import VoltEmail
    assert dev["db"].query(VoltEmail).filter(VoltEmail.kind == "dev_tests_failed").count() == 0


def test_stops_at_the_limit_and_then_tells_people(dev, monkeypatch):
    _on(monkeypatch, 2)
    job = _submit(dev, dev["staff"]).json()
    _next(dev)
    _report(dev, job["id"], status="failed", detail="Runner error: boom")
    _next(dev, run_id="802")
    r = _report(dev, job["id"], run_id="802", status="failed", detail="Runner error: boom again")
    assert r.json()["status"] == "failed"
    j = _job(dev)
    assert j.attempt == 2
    skipped = dev["db"].query(VoltDevEvent).filter_by(job_id=j.id, action="auto_retry_skipped").one()
    assert "already tried 2 times" in skipped.detail
    from app.models.volt_models import VoltEmail
    assert dev["db"].query(VoltEmail).filter(VoltEmail.kind == "dev_failed").count() >= 1


def test_failures_a_retry_cannot_fix_wait_for_a_person(dev, monkeypatch):
    _on(monkeypatch)
    for detail in ("Implementation blocked: 1. Which page? 2. Which photo?",
                   "Claude's step failed before making a change. Anthropic refused the request before any work started",
                   "Claude finished without changing any files (success). Add detail and retry."):
        job = _submit(dev, dev["staff"], title=detail[:20], request="A change: " + detail).json()
        _next(dev, run_id="9%d" % len(detail))
        r = _report(dev, job["id"], run_id="9%d" % len(detail), status="failed", detail=detail)
        assert r.json()["status"] == "failed", detail
    # A person can still retry by hand.
    r = dev["c"].post(_base(dev) + "/jobs/DEV-1/retry", headers=H(dev["db"], dev["staff"]))
    assert r.json()["status"] == "queued"


def test_a_runner_that_vanished_is_retried(dev, monkeypatch):
    _on(monkeypatch)
    _submit(dev, dev["staff"])
    _next(dev)
    j = _job(dev)
    j.lease_expires_at = datetime.utcnow() - timedelta(minutes=1)
    dev["db"].commit()
    w = _next(dev, run_id="803").json()
    assert w["action"] == "code" and w["job"]["attempt"] == 2 and "lease expired" in w["job"]["previous_failure"]



def _approved(dev, run="777"):
    job = _submit(dev, dev["staff"]).json()
    _next(dev, run_id=run)
    _report(dev, job["id"], run_id=run, status="ready_to_test", changed_files=["app/services/volt/core.py"],
            tests_passed=True, pr_number=55, pr_url="https://github.com/x/y/pull/55", head_sha="a" * 40,
            branch="volt-dev/dev-1-a1")
    r = dev["c"].post(_base(dev) + "/jobs/%s/approve-merge" % job["ref"], headers=H(dev["db"], dev["staff"]),
                      json={"tested_commit": "a" * 40})
    assert r.json()["status"] == "merge_requested", r.text
    w = _next(dev, run_id="m1").json()
    assert w["action"] == "merge"
    return job


def test_a_merge_refused_for_a_passing_reason_merges_the_same_commit_again(dev, monkeypatch):
    _on(monkeypatch)
    job = _approved(dev)
    r = _report(dev, job["id"], run_id="m1", status="failed",
                detail="Merge refused: gh: Repository rule violations found Required status check \"Redesign owner approval\" is expected.")
    assert r.json()["status"] == "merge_requested"
    j = _job(dev)
    assert j.attempt == 1 and j.merge_approved_sha == "a" * 40 and "again automatically" in j.status_detail
    w = _next(dev, run_id="m2").json()
    assert w["action"] == "merge" and w["job"]["approved_sha"] == "a" * 40
    # It stops after a few tries.
    for n in range(3, 6):
        _report(dev, job["id"], run_id="m%d" % (n - 1), status="failed", detail="Merge refused: gh: Server Error")
        _next(dev, run_id="m%d" % n)
    assert _job(dev).status == "failed"


def test_a_pr_that_changed_after_approval_is_not_merged_again(dev, monkeypatch):
    _on(monkeypatch)
    job = _approved(dev)
    r = _report(dev, job["id"], run_id="m1", status="failed",
                detail="Merge refused: The PR changed after approval (now bbbbbbb, approved aaaaaaa). Retry to test it again.")
    assert r.json()["status"] == "failed"


def test_the_background_pass_picks_up_a_merge_that_failed_earlier(dev, monkeypatch):
    _on(monkeypatch)
    from app.services.volt import devdispatch as D
    job = _approved(dev)
    monkeypatch.setenv("VOLT_DEV_AUTO_RETRY_MAX", "1")
    # (as DEV-9 did before this change: the failure was recorded and left)
    from app.services.volt import devrelay as R
    monkeypatch.setattr(R, "merge_retry", lambda db, j: False)
    _report(dev, job["id"], run_id="m1", status="failed", detail="Merge refused: Required status check is expected.")
    assert _job(dev).status == "failed"
    monkeypatch.undo()
    _on(monkeypatch)
    monkeypatch.setattr(D, "verify_deploys", lambda db, org: [])
    monkeypatch.setattr(D, "reconcile_github", lambda db: {"merged": [], "approved": []})
    monkeypatch.setattr(D, "auto_release_pass", lambda db: [])
    monkeypatch.setattr(D, "_SELFTEST", {"done": True})
    D.watch_pass(dev["db"])
    assert _job(dev).status == "merge_requested"
