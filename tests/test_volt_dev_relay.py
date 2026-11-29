# -*- coding: utf-8 -*-
"""VOLT development relay (#571): principals, keys, runner identity, the job
lifecycle, merge approval, deploy proof, rollback and notices."""
import json
import time
import uuid

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from app.models.models import Organization, User
from app.models.sales_models import Membership
from app.models.volt_models import VoltDevEvent, VoltDevJob, VoltEmail
from app.services.volt import devrelay as R
from tests.test_volt_recruiting import H, _user, volt  # noqa: F401  (fixture import)

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
WF = "MikeSimmonsAI/advisorflow-web/.github/workflows/volt-dev.yml@refs/heads/main"


class _JWKS:
    def get_signing_key_from_jwt(self, token):
        class K:
            key = KEY.public_key()
        return K()


def runner_token(**over):
    now = int(time.time())
    claims = {"iss": R.ISSUER, "aud": R.AUDIENCE, "iat": now, "exp": now + 300, "jti": uuid.uuid4().hex,
              "repository": "MikeSimmonsAI/advisorflow-web", "job_workflow_ref": WF, "ref": "refs/heads/main",
              "event_name": "schedule", "run_id": "777"}
    claims.update(over)
    return {"Authorization": "Bearer " + jwt.encode(claims, KEY, algorithm="RS256")}


@pytest.fixture()
def dev(volt, monkeypatch):
    db = volt["db"]
    from app.services.volt import devdispatch as D

    monkeypatch.setattr(D, "release_blocker", lambda job: None)
    monkeypatch.setattr(D, "release_check", lambda job, poll=3: {"ok": True, "blocker": None, "notes": [],
                                                                 "checked_at_central": "now"})
    monkeypatch.setattr(R, "_JWKS", _JWKS())
    collab = User(email="collab.dev@example.com", full_name="Dee Collaborator", password_hash="x", role="org_admin",
                  is_active=True, must_change_password=False)
    db.add(collab)
    db.commit()
    db.add(Membership(user_id=collab.id, scope_type="customer_org", scope_id=volt["org"].id, role="org_admin", is_active=True))
    db.commit()
    monkeypatch.setenv("VOLT_DEV_PRINCIPALS", "%s,%s" % (volt["staff"].email, collab.email))
    monkeypatch.setenv("VOLT_DEV_NOTIFY", "mike+volt-test@example.com,dee+volt-test@example.com")
    # The automatic release policy has its own tests below; here every release is a person's.
    monkeypatch.setenv("VOLT_DEV_AUTO_RELEASE", "off")
    # Automatic retry has its own tests (test_volt_dev_auto_retry.py); here a person retries.
    monkeypatch.setenv("VOLT_DEV_AUTO_RETRY_MAX", "1")
    return dict(volt, collab=collab)


def _base(dev):
    return "/volt/dev/%s" % dev["org"].id


def _submit(dev, who, **body):
    b = dict({"title": "Add a FAQ line", "request": "Add a line about outreach hours to the ACA page."}, **body)
    return dev["c"].post(_base(dev) + "/jobs", headers=H(dev["db"], who), json=b)


def _next(dev, **over):
    return dev["c"].post("/volt/dev/runner/next", headers=runner_token(**over))


def _report(dev, job_id, run_id="777", **body):
    return dev["c"].post("/volt/dev/runner/jobs/%s/report" % job_id, headers=runner_token(run_id=run_id), json=body)


def test_only_the_two_principals_and_the_owner(dev):
    c, db = dev["c"], dev["db"]
    assert _submit(dev, dev["collab"]).status_code == 200
    assert _submit(dev, dev["staff"]).status_code == 200
    assert _submit(dev, dev["god"]).status_code == 200                               # owner oversight
    # Another VOLT org admin who is NOT named: refused.
    other_admin = _user(db, "advisor", dev["org"], "org_admin")
    assert _submit(dev, other_admin).status_code == 403
    # Named, but in another tenant only: refused here.
    assert c.get("/volt/dev/%s/jobs" % dev["other"].id, headers=H(db, dev["collab"])).status_code in (403, 404)
    # Named, but VOLT access suspended: refused.
    from app.services.volt import access
    access.change(db, dev["org"].id, dev["god"], dev["collab"], "suspend", "test")
    db.commit()
    assert c.get(_base(dev) + "/jobs", headers=H(db, dev["collab"])).status_code == 403
    # Equal capabilities: the staff principal sees every job, whoever asked.
    items = c.get(_base(dev) + "/jobs", headers=H(db, dev["staff"])).json()["items"]
    assert len(items) == 3 and {i["requested_by"] for i in items} >= {"Dee Collaborator"}


def test_duplicate_submit_is_one_job_and_events_are_audited(dev):
    r1 = _submit(dev, dev["collab"], idempotency_key="abc-1")
    r2 = _submit(dev, dev["collab"], idempotency_key="abc-1")
    assert r1.json()["ref"] == r2.json()["ref"] == "DEV-1" and r2.json()["created"] is False
    assert dev["db"].query(VoltDevJob).count() == 1
    ev = r1.json()["events"][0]
    assert ev["action"] == "submitted" and ev["actor"] == "Dee Collaborator"
    assert _submit(dev, dev["collab"], title="").status_code == 422


def test_personal_key_for_chatgpt_action(dev):
    c, db = dev["c"], dev["db"]
    k = c.post(_base(dev) + "/tokens", headers=H(db, dev["collab"]), json={"name": "My GPT"}).json()
    assert k["token"].startswith("vdt_")
    hdr = {"Authorization": "Bearer " + k["token"], "Idempotency-Key": "gpt-1"}
    r = c.post("/volt/dev/api/jobs", headers=hdr, json={"title": "From ChatGPT", "request": "Change the button text on My Application."})
    assert r.status_code == 200 and r.json()["via"] == "api"
    assert c.post("/volt/dev/api/jobs", headers=hdr, json={"title": "From ChatGPT", "request": "Change the button text on My Application."}).json()["created"] is False
    assert c.get("/volt/dev/api/jobs/DEV-1", headers=hdr).json()["status"] == "queued"
    assert c.get("/volt/dev/api/jobs", headers={"Authorization": "Bearer vdt_wrong"}).status_code == 401
    assert c.get("/volt/dev/api/jobs").status_code == 401
    # The key is stored only as a hash.
    from app.models.volt_models import VoltDevToken
    assert k["token"] not in json.dumps([t.token_hash for t in db.query(VoltDevToken).all()])
    # Revoked key: refused. Owner loses principal status: key refused too.
    c.delete(_base(dev) + "/tokens/%s" % k["id"], headers=H(db, dev["collab"]))
    assert c.get("/volt/dev/api/jobs", headers=hdr).status_code == 401
    schema = c.get("/volt/dev/api/openapi.json").json()
    assert "/volt/dev/api/jobs" in schema["paths"] and schema["components"]["securitySchemes"]["key"]["scheme"] == "bearer"


def test_runner_identity_is_verified(dev):
    _submit(dev, dev["collab"])
    assert dev["c"].post("/volt/dev/runner/next").status_code == 401
    assert _next(dev, repository="someone/else").status_code == 403
    assert _next(dev, job_workflow_ref=WF.replace("volt-dev.yml", "evil.yml")).status_code == 403
    assert _next(dev, ref="refs/heads/feature").status_code == 403
    assert _next(dev, event_name="pull_request").status_code == 403
    assert _next(dev, aud="other").status_code == 401
    assert _next(dev, exp=int(time.time()) - 10).status_code == 401
    forged = jwt.encode({"iss": R.ISSUER, "aud": R.AUDIENCE, "exp": int(time.time()) + 60, "iat": int(time.time()),
                         "jti": "x", "repository": "MikeSimmonsAI/advisorflow-web", "job_workflow_ref": WF},
                        rsa.generate_private_key(public_exponent=65537, key_size=2048), algorithm="RS256")
    assert dev["c"].post("/volt/dev/runner/next", headers={"Authorization": "Bearer " + forged}).status_code == 401
    hdr = runner_token()
    assert dev["c"].post("/volt/dev/runner/next", headers=hdr).status_code == 200
    assert dev["c"].post("/volt/dev/runner/next", headers=hdr).status_code == 409    # replay


def test_full_lifecycle_merge_approval_deploy_and_notices(dev):
    c, db = dev["c"], dev["db"]
    job = _submit(dev, dev["collab"]).json()
    n = _next(dev).json()
    assert n["action"] == "code" and n["job"]["ref"] == "DEV-1" and n["job"]["branch"] == "volt-dev/dev-1-a1"
    assert _next(dev).json()["action"] == "none"                                    # leased, not handed out twice
    # Only the leaseholder run may move it.
    assert _report(dev, job["id"], run_id="999", status="coding_completed").status_code == 409
    assert _report(dev, job["id"], status="coding_completed").status_code == 200
    # Out-of-scope changes can never be "ready".
    bad = _report(dev, job["id"], status="ready_to_test", changed_files=[".github/workflows/x.yml"], tests_passed=True,
                  pr_number=5, head_sha="a" * 40)
    assert bad.status_code == 409 and bad.json()["detail"]["code"] == "out_of_scope"
    ok = _report(dev, job["id"], status="ready_to_test", changed_files=["frontend/src/pages/volt/VoltPortal.jsx", "tests/test_volt_x.py"],
                 tests_passed=True, tests_summary="66 passed; build ok", pr_number=5, pr_url="https://github.com/x/pull/5",
                 head_sha="a" * 40, branch="volt-dev/dev-1-a1")
    assert ok.status_code == 200
    assert _report(dev, job["id"], status="ready_to_test").json()["ok"]             # duplicate: no-op
    assert db.query(VoltEmail).filter(VoltEmail.kind == "dev_ready_to_test").count() == 2   # both principals, once
    # Either principal approves - here the collaborator; the approval pins the tested commit.
    ap = c.post(_base(dev) + "/jobs/DEV-1/approve-merge", headers=H(db, dev["collab"]), json={"tested_commit": "a" * 40}).json()
    assert ap["status"] == "merge_requested" and ap["merge_approved_by"] == "Dee Collaborator"
    m = _next(dev, run_id="778").json()
    assert m["action"] == "merge" and m["job"]["approved_sha"] == "a" * 40
    assert _report(dev, job["id"], run_id="778", status="merged", merge_sha="b" * 40, merged_head_sha="c" * 40).status_code == 409
    assert _report(dev, job["id"], run_id="778", status="merged", merge_sha="b" * 40, merged_head_sha="a" * 40).status_code == 200
    w = _next(dev, run_id="779").json()
    assert w["deploy_watch"] == [{"id": job["id"], "ref": "DEV-1", "merge_sha": "b" * 40, "targets": "frontend"}]
    d = _report(dev, job["id"], run_id="779", status="deployed", deploy_detail="frontend runs bbbbbbb")
    assert d.status_code == 200 and d.json()["status"] == "deployed"
    j = c.get(_base(dev) + "/jobs/DEV-1", headers=H(db, dev["staff"])).json()
    assert j["deployed_at"] and [e["status"] for e in j["events"] if e["status"]][-1] == "deployed"
    assert db.query(VoltEmail).filter(VoltEmail.kind == "dev_deployed").count() == 2
    # Rollback is its own job, through the same checks.
    rb = c.post(_base(dev) + "/jobs/DEV-1/rollback", headers=H(db, dev["staff"])).json()
    assert rb["kind"] == "revert" and rb["ref"] == "DEV-2"
    n2 = _next(dev, run_id="780").json()
    assert n2["action"] == "revert" and n2["job"]["revert_sha"] == "b" * 40


def test_failures_retry_cancel_and_lease_expiry(dev):
    c, db = dev["c"], dev["db"]
    job = _submit(dev, dev["staff"]).json()
    _next(dev)
    _report(dev, job["id"], status="tests_failed", tests_passed=False, tests_summary="2 failed")
    assert c.post(_base(dev) + "/jobs/DEV-1/approve-merge", headers=H(db, dev["staff"])).status_code == 409
    r = c.post(_base(dev) + "/jobs/DEV-1/retry", headers=H(db, dev["collab"])).json()
    assert r["status"] == "queued" and r["attempt"] == 2
    assert _next(dev, run_id="801").json()["job"]["branch"] == "volt-dev/dev-1-a2"
    # The runner disappears: the lease expires and the job fails, retryable.
    j = db.query(VoltDevJob).one()
    from datetime import datetime, timedelta
    j.lease_expires_at = datetime.utcnow() - timedelta(minutes=1)
    db.commit()
    _next(dev, run_id="802")
    db.refresh(j)
    assert j.status == "failed" and "lease expired" in j.status_detail
    job2 = _submit(dev, dev["staff"], title="Second", request="Another small change to the page.").json()
    assert c.post(_base(dev) + "/jobs/%s/cancel" % job2["ref"], headers=H(db, dev["collab"])).json()["status"] == "canceled"
    assert _next(dev, run_id="803").json()["action"] == "none"                         # canceled is not picked up


def test_tests_or_docs_only_change_needs_no_deploy(dev):
    job = _submit(dev, dev["staff"]).json()
    _next(dev)
    _report(dev, job["id"], status="ready_to_test", changed_files=["docs/volt/notes.md"], tests_passed=True,
            pr_number=9, head_sha="d" * 40)
    dev["c"].post(_base(dev) + "/jobs/DEV-1/approve-merge", headers=H(dev["db"], dev["staff"]), json={"tested_commit": "d" * 40})
    _next(dev, run_id="900")
    r = _report(dev, job["id"], run_id="900", status="merged", merge_sha="e" * 40, merged_head_sha="d" * 40)
    assert r.json()["status"] == "deployed"


# ── event-driven dispatch (2026-11-09) ─────────────────────────────────────

class _GH:
    def __init__(self, status=204):
        self.calls, self.status = [], status

    def __call__(self, method, path, body=None, timeout=15):
        self.calls.append((method, path, body))
        if path.endswith("/dispatches"):
            return self.status, None, (None if self.status == 204 else "GitHub answered %d" % self.status)
        if "/compare/" in path:
            return 200, {"status": "ahead"}, None
        return 404, None, "nope"


@pytest.fixture()
def gh(dev, monkeypatch):
    from app.services.volt import devdispatch as D
    fake = _GH()
    monkeypatch.setattr(D, "_gh", fake)
    monkeypatch.setenv("VOLT_DEV_GITHUB_TOKEN", "ghp_secret_should_never_leak")
    return fake


def _dispatches(fake):
    return [c for c in fake.calls if c[1].endswith("/dispatches")]


def test_submit_dispatches_once_and_never_leaks_the_token(dev, gh):
    r = _submit(dev, dev["collab"], idempotency_key="k1")
    j = r.json()
    assert j["dispatch"]["state"] == "dispatched" and "dispatched" in j["status_label"]
    calls = _dispatches(gh)
    assert len(calls) == 1 and calls[0][1] == "/repos/MikeSimmonsAI/advisorflow-web/actions/workflows/volt-dev.yml/dispatches"
    assert calls[0][2]["ref"] == "main" and "DEV-1 start" in calls[0][2]["inputs"]["reason"]
    _submit(dev, dev["collab"], idempotency_key="k1")                                   # duplicate submit
    assert len(_dispatches(gh)) == 1
    # A fresh request is not re-sent on every look.
    dev["c"].get(_base(dev) + "/jobs", headers=H(dev["db"], dev["staff"]))
    assert len(_dispatches(gh)) == 1
    assert "ghp_secret" not in r.text and "ghp_secret" not in dev["c"].get(_base(dev) + "/jobs/DEV-1", headers=H(dev["db"], dev["staff"])).text
    ev = [e["action"] for e in j["events"]]
    assert ev[:2] == ["submitted", "dispatched"]
    # "Running" appears only when the runner really claims it.
    _next(dev)
    assert dev["c"].get(_base(dev) + "/jobs/DEV-1", headers=H(dev["db"], dev["staff"])).json()["status_label"].startswith("Running")


def test_failed_or_missed_start_is_resent_on_the_next_look(dev, gh):
    from datetime import datetime, timedelta
    gh.status = 503
    j = _submit(dev, dev["staff"]).json()
    assert j["dispatch"]["state"] == "failed" and "re-sent" in j["status_label"]
    gh.status = 204
    dev["c"].get(_base(dev) + "/jobs", headers=H(dev["db"], dev["collab"]))
    assert len(_dispatches(gh)) == 2
    row = dev["db"].query(VoltDevJob).one()
    assert row.dispatch_state == "dispatched" and row.dispatch_purpose == "resend"
    # Accepted, but no runner ever came (missed event): re-sent after 10 minutes.
    row.dispatched_at = datetime.utcnow() - timedelta(minutes=11)
    dev["db"].commit()
    dev["c"].get(_base(dev) + "/jobs", headers=H(dev["db"], dev["collab"]))
    assert len(_dispatches(gh)) == 3
    # Manual "send again" exists too, and refuses jobs that aren't waiting.
    assert dev["c"].post(_base(dev) + "/jobs/DEV-1/dispatch", headers=H(dev["db"], dev["staff"])).status_code == 200
    _next(dev)
    assert dev["c"].post(_base(dev) + "/jobs/DEV-1/dispatch", headers=H(dev["db"], dev["staff"])).status_code == 409


def test_without_a_token_it_says_so_truthfully(dev, monkeypatch):
    monkeypatch.delenv("VOLT_DEV_GITHUB_TOKEN", raising=False)
    j = _submit(dev, dev["staff"]).json()
    assert j["dispatch"]["state"] == "not_configured" and "scheduled check" in j["status_label"]
    assert dev["c"].get(_base(dev) + "/jobs", headers=H(dev["db"], dev["staff"])).json()["instant_start"] is False


def test_approval_dispatches_the_merge_once_and_runner_reports_more_work(dev, gh):
    job = _submit(dev, dev["collab"]).json()
    _submit(dev, dev["staff"], title="Second", request="Another harmless VOLT wording change.")
    n = _next(dev).json()
    assert n["job"]["ref"] == "DEV-1" and n["more"] == 1
    _report(dev, job["id"], status="ready_to_test", changed_files=["app/services/volt/core.py"], tests_passed=True,
            pr_number=7, head_sha="f" * 40)
    before = len(_dispatches(gh))
    c, db = dev["c"], dev["db"]
    c.post(_base(dev) + "/jobs/DEV-1/approve-merge", headers=H(db, dev["collab"]), json={"tested_commit": "f" * 40})
    c.post(_base(dev) + "/jobs/DEV-1/approve-merge", headers=H(db, dev["staff"]), json={"tested_commit": "f" * 40})          # repeat: no-op
    merges = [x for x in _dispatches(gh)[before:] if "merge" in x[2]["inputs"]["reason"]]
    assert len(merges) == 1


def test_backend_verifies_the_deploy_itself(dev, gh, monkeypatch):
    from app.services.volt import devdispatch as D
    job = _submit(dev, dev["staff"]).json()
    _next(dev)
    _report(dev, job["id"], status="ready_to_test", changed_files=["app/services/volt/core.py", "frontend/src/pages/volt/VoltDev.jsx"],
            tests_passed=True, pr_number=8, head_sha="1" * 40)
    dev["c"].post(_base(dev) + "/jobs/DEV-1/approve-merge", headers=H(dev["db"], dev["staff"]), json={"tested_commit": "1" * 40})
    _next(dev, run_id="881")
    _report(dev, job["id"], run_id="881", status="merged", merge_sha="2" * 40, merged_head_sha="1" * 40)
    # Frontend not deployed yet: stays "Merged - deploying".
    monkeypatch.setattr(D, "_running_commits", lambda: {"backend": "2" * 40, "frontend": None})
    j = dev["c"].get(_base(dev) + "/jobs/DEV-1", headers=H(dev["db"], dev["staff"])).json()
    assert j["status"] == "merged"
    row = dev["db"].query(VoltDevJob).one()
    row.deploy_checked_at = None
    dev["db"].commit()
    monkeypatch.setattr(D, "_running_commits", lambda: {"backend": "2" * 40, "frontend": "3" * 40})
    j = dev["c"].get(_base(dev) + "/jobs/DEV-1", headers=H(dev["db"], dev["staff"])).json()
    assert j["status"] == "deployed" and "Verified running in production" in j["deploy_detail"]
    assert dev["db"].query(VoltEmail).filter(VoltEmail.kind == "dev_deployed").count() == 2


class _FakeGH:
    """GitHub as PR #611 really looked on Nov 14: mergeable, state "unstable"
    because two workflows were held for approval and two apps never report,
    while the only REQUIRED check (Redesign owner approval) had passed."""

    def __init__(self, sha):
        self.sha = sha
        self.pr = {"head": {"sha": sha}, "base": {"ref": "main"}, "state": "open", "draft": False, "merged": False,
                   "mergeable": True, "mergeable_state": "unstable"}
        self.rules = [{"type": "pull_request", "parameters": {"required_approving_review_count": 0}},
                      {"type": "required_status_checks", "parameters": {
                          "required_status_checks": [{"context": "Redesign owner approval"}],
                          "strict_required_status_checks_policy": False}}]
        self.runs = [
            {"name": "Redesign owner approval", "status": "completed", "conclusion": "success", "started_at": "2"},
            {"name": "Vercel Preview Comments", "status": "completed", "conclusion": "success", "started_at": "2"},
            {"name": "volt", "status": "completed", "conclusion": "action_required", "started_at": "1"}]
        self.statuses = [{"context": "Vercel", "state": "success"}]
        self.calls = []

    def __call__(self, method, path, body=None, timeout=15):
        self.calls.append((method, path))
        if "/rules/branches/" in path:
            return (200, self.rules, None) if self.rules is not None else (403, None, "no access")
        if path.endswith("/status"):
            return 200, {"statuses": self.statuses}, None
        if "/check-runs" in path:
            return 200, {"check_runs": self.runs}, None
        if "/pulls/" in path and path.endswith("/reviews?per_page=100"):
            return 200, [], None
        if "/pulls/" in path:
            return 200, dict(self.pr), None
        if "/actions/runs?head_sha=" in path:
            return 200, {"workflow_runs": [{"id": 77, "name": "VOLT Marketing recruiting"}]}, None
        if path.endswith("/approve"):
            return 201, {}, None
        return 404, None, "unexpected %s" % path


def _gate(monkeypatch, sha="a" * 40):
    from types import SimpleNamespace
    from app.services.volt import devdispatch as D
    fake = _FakeGH(sha)
    monkeypatch.setattr(D, "_gh", fake)
    monkeypatch.setenv("VOLT_DEV_GITHUB_TOKEN", "x")
    monkeypatch.setattr("time.sleep", lambda s: None)
    return D, fake, SimpleNamespace(pr_number=611, head_sha=sha)


def test_release_gate_allows_unstable_when_required_rules_pass(monkeypatch):
    D, fake, job = _gate(monkeypatch)
    chk = D.release_check(job)
    assert chk["ok"] is True and D.release_blocker(job) is None
    assert "Redesign owner approval" in " ".join(chk["notes"]) and "volt" in " ".join(chk["notes"])
    assert "CST" in chk["checked_at_central"] or "CDT" in chk["checked_at_central"]


def test_release_gate_blocks_with_exact_reason_source_and_next_step(monkeypatch):
    D, fake, job = _gate(monkeypatch)
    fake.runs[0]["conclusion"] = "failure"                       # the required check failed
    chk = D.release_check(job)
    assert chk["ok"] is False and "Redesign owner approval" in chk["blocker"]
    assert chk["source"].startswith("GitHub branch rules") and chk["next_action"] and chk["checked_at"]
    fake.runs[0]["conclusion"] = "success"
    fake.runs.append({"name": "lint", "status": "completed", "conclusion": "failure", "started_at": "3"})
    assert "lint" in D.release_check(job)["blocker"]              # a real failure still blocks
    fake.runs.pop()
    fake.runs = [r for r in fake.runs if r["name"] != "Redesign owner approval"]
    assert "has not reported" in D.release_check(job)["blocker"]
    fake.rules = None                                             # rules unreadable -> known fallback, never "ok" by default
    chk = D.release_check(job)
    assert chk["ok"] is False and "fallback" in chk["source"]


def test_release_gate_treats_unknown_as_temporary_and_never_success(monkeypatch):
    D, fake, job = _gate(monkeypatch)
    fake.pr.update(mergeable=None, mergeable_state="unknown")
    chk = D.release_check(job)
    assert chk["ok"] is False and "temporary" in chk["source"] and "clears by itself" in chk["next_action"]
    assert len([c for c in fake.calls if c[1].endswith("/pulls/611")]) == 3           # re-asked, bounded
    fake.pr.update(mergeable=False, mergeable_state="dirty")
    assert "conflicts" in D.release_check(job)["blocker"]
    fake.pr.update(mergeable=True, mergeable_state="unstable", head={"sha": "b" * 40})
    assert "not the tested commit" in D.release_check(job)["blocker"]


def test_release_gate_respects_required_reviews_and_up_to_date_rule(monkeypatch):
    D, fake, job = _gate(monkeypatch)
    fake.rules[0]["parameters"]["required_approving_review_count"] = 1
    assert "approving review" in D.release_check(job)["blocker"]
    fake.rules[0]["parameters"]["required_approving_review_count"] = 0
    fake.rules[1]["parameters"]["strict_required_status_checks_policy"] = True
    fake.pr["mergeable_state"] = "behind"
    assert "up to date" in D.release_check(job)["blocker"]
    fake.rules[1]["parameters"]["strict_required_status_checks_policy"] = False
    assert D.release_check(job)["ok"] is True                     # behind is fine when not required


def test_relay_starts_held_ci_and_records_a_github_merge(dev, monkeypatch):
    from app.services.volt import devdispatch as D
    from app.models.volt_models import VoltDevEvent
    db = dev["db"]
    fake = _FakeGH("c" * 40)
    monkeypatch.setattr(D, "_gh", fake)
    monkeypatch.setenv("VOLT_DEV_GITHUB_TOKEN", "x")
    D._SEEN["approved_runs"].clear(); D._SEEN["pr_checked"].clear()
    D._SELFTEST["done"] = True
    from app.models.volt_models import VoltDevJob
    assert _submit(dev, dev["staff"]).status_code == 200
    job = db.query(VoltDevJob).order_by(VoltDevJob.number.desc()).first()
    _next(dev)
    _report(dev, job.id, status="ready_to_test", changed_files=["app/services/volt/leads.py"], tests_passed=True,
            pr_number=611, head_sha="c" * 40)
    D.watch_pass(db)
    ev = [e.action for e in db.query(VoltDevEvent).filter(VoltDevEvent.job_id == job.id).all()]
    assert "ci_started" in ev and ("POST", "/repos/%s/actions/runs/77/approve" % R.REPO) in fake.calls
    D.watch_pass(db)                                              # once per commit
    assert len([c for c in fake.calls if c[1].endswith("/approve")]) == 1
    fake.pr.update(merged=True, state="closed", merge_commit_sha="d" * 40, merged_by={"login": "MikeSimmonsAI"})
    D._SEEN["pr_checked"].clear()
    D.watch_pass(db)
    db.refresh(job)
    assert job.status == "merged" and job.merge_sha == "d" * 40 and "MikeSimmonsAI" in job.status_detail
    assert "merged_on_github" in [e.action for e in db.query(VoltDevEvent).filter(VoltDevEvent.job_id == job.id)]


def test_relay_scope_allows_the_leads_build_and_refuses_everything_else():
    """The backend's scope and the runner's scope are the same list, and the
    consumer-leads build (DEV-4) fits it without opening relay internals,
    platform auth, app wiring or unused Alembic revisions."""
    import importlib.util
    import pathlib
    from app.services.volt import devrelay as Rl
    spec = importlib.util.spec_from_file_location(
        "volt_runner", pathlib.Path(__file__).resolve().parents[1] / "scripts" / "volt_dev" / "runner.py")
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    assert [rx.pattern for rx in Rl.SCOPE] == list(runner.SCOPE)
    allowed = ["app/services/volt/leads.py", "app/routers/volt_leads_router.py", "app/routers/volt_router.py",
               "app/models/volt_leads_models.py", "frontend/src/pages/volt/Leads.jsx", "tests/test_volt_leads.py",
               "docs/volt/design/README.md"]
    refused = ["app/services/volt/devrelay.py", "app/services/volt/devdispatch.py", "app/services/volt/devoauth.py",
               "app/models/volt_models.py", "app/models/registry.py", "app/main.py", "app/deps.py",
               "alembic/versions/abc123_volt_leads_init.py", "app/routers/volt_dev_router.py",
               "scripts/volt_dev/runner.py", ".github/workflows/volt-dev.yml", "tests/test_volt_x.py/evil.py",
               "app/models/volt_leads_models.py.bak"]
    assert Rl.in_scope(allowed) == []
    assert Rl.in_scope(refused) == refused
    assert not runner.out_of_scope(allowed) and sorted(runner.out_of_scope(refused)) == sorted(refused)


def test_leads_models_module_is_registered_for_deploy():
    import app.models.registry  # noqa: F401
    import sys
    assert "app.models.volt_leads_models" in sys.modules


def test_consumer_leads_development_requests_carry_campaign_context(dev):
    from app.models.volt_models import VoltDevJob
    r = _submit(dev, dev["staff"], campaign="consumer_leads", idempotency_key="cl-req-1",
                title="Bigger buttons", request="Make the Continue button larger on the coverage page.")
    j = r.json()
    assert r.status_code == 200 and j["title"] == "Consumer Leads: Bigger buttons"
    job = dev["db"].query(VoltDevJob).filter(VoltDevJob.number == int(j["ref"].split("-")[1])).one()
    for must in ("[Campaign: Consumer Leads - part of VOLT Marketing", dev["staff"].email, "[Request id: cl-req-1]",
                 "app/services/volt/leads.py", "frontend/src/pages/volt/VoltLeads.jsx",
                 "Make the Continue button larger"):
        assert must in job.request
    assert ("CST" in job.request) or ("CDT" in job.request)
    again = _submit(dev, dev["staff"], campaign="consumer_leads", idempotency_key="cl-req-1",
                    title="Bigger buttons", request="Make the Continue button larger on the coverage page.").json()
    assert again["created"] is False and again["ref"] == j["ref"]                     # double click = one job
    plain = _submit(dev, dev["staff"], campaign="not-a-campaign", title="Plain", request="A plain VOLT change here.").json()
    assert plain["title"] == "Plain"


# ── automatic release policy (2026-11-14) ───────────────────────────────────

def _files(*items):
    return {"available": True, "files": [{"file": f, "status": "modified", "diff": d, "diff_truncated": False}
                                         for f, d in items]}


SAFE_JSX = ("frontend/src/pages/volt/VoltLeads.jsx", "@@ -1 +1 @@\n-<h2>Common questions</h2>\n+<h2>Questions people ask</h2>")


def _ready_job(**over):
    from datetime import datetime
    from app.models.volt_models import VoltDevJob
    j = VoltDevJob(kind="change", status="ready_to_test", tests_passed=True, head_sha="e" * 40, pr_number=900, number=9,
                   title="Consumer Leads: tweak copy", created_at=datetime(2026, 11, 15, 4, 0), requested_by="u-1")
    for k, v in over.items():
        setattr(j, k, v)
    return j


def test_auto_release_allows_only_low_risk_changes(monkeypatch):
    from app.services.volt import devdispatch as D
    monkeypatch.setenv("VOLT_DEV_AUTO_RELEASE", "on")
    monkeypatch.setattr(D, "release_check", lambda job, poll=3: {"ok": True, "checked_at_central": "8:50 PM CST"})
    ok = D.auto_release_check(_ready_job(), files_diff=_files(SAFE_JSX, ("tests/test_volt_leads.py", "@@\n+    assert True")))
    assert ok["eligible"] is True and len(ok["passed"]) == 4
    cases = [
        (_files(SAFE_JSX, ("app/services/volt/leads.py", "@@\n+x = 1")), "outside the low-risk"),
        (_files(("frontend/src/pages/volt/VoltDev.jsx", "@@\n+<p>hi</p>")), "outside the low-risk"),
        (_files(("frontend/src/pages/volt/VoltOps.jsx", "@@\n+<p>hi</p>")), "outside the low-risk"),
        (_files(("frontend/src/pages/volt/VoltLeads.jsx", "@@\n+<span>{cfg.consent_text}</span>")), "consent"),
        (_files(("frontend/src/pages/volt/VoltLeads.jsx", "@@\n+api.put(`${base}/settings`, x)")), "/settings"),
        (_files(SAFE_JSX, ("tests/test_volt_leads.py", "@@\n-    assert secure()\n+    pass")), "existing tests"),
        ({"available": True, "files": [{"file": SAFE_JSX[0], "status": "modified", "diff": "+x", "diff_truncated": True}]},
         "could not be read"),
        ({"available": False, "detail": "GitHub answered 502"}, "Could not read"),
    ]
    for diff, why in cases:
        r = D.auto_release_check(_ready_job(), files_diff=diff)
        assert r["eligible"] is False and why in r["reason"], (why, r)
    assert D.auto_release_check(_ready_job(kind="revert"), files_diff=_files(SAFE_JSX))["eligible"] is False
    # Never: jobs that are not Consumer Leads requests, jobs from before the
    # policy existed (DEV-1/4/5 docs-only PRs), or jobs with no requester.
    from datetime import datetime
    for over, why in (({"title": "VOLT: CSV export docs"}, "Only Consumer Leads"),
                      ({"created_at": datetime(2026, 11, 13, 23, 15)}, "before the automatic release policy"),
                      ({"requested_by": None}, "operator")):
        r = D.auto_release_check(_ready_job(**over), files_diff=_files(("docs/volt/dev-relay/DEV-4.md", "@@\n+notes")))
        assert r["eligible"] is False and why in r["reason"], (over, r)
    assert D.auto_release_check(_ready_job(tests_passed=False), files_diff=_files(SAFE_JSX))["eligible"] is False
    monkeypatch.setattr(D, "release_check", lambda job, poll=3: {"ok": False, "blocker": "Required check failed",
                                                                 "source": "GitHub", "next_action": "Fix it"})
    r = D.auto_release_check(_ready_job(), files_diff=_files(SAFE_JSX))
    assert r["eligible"] is False and r["reason"].startswith("GitHub release rules")       # never bypassed
    monkeypatch.setenv("VOLT_DEV_AUTO_RELEASE", "off")
    assert "switched off" in D.auto_release_check(_ready_job(), files_diff=_files(SAFE_JSX))["reason"]


def test_auto_release_pass_approves_the_exact_commit_and_explains_skips(dev, monkeypatch):
    from app.services.volt import devdispatch as D
    from app.models.volt_models import VoltDevEvent, VoltDevJob
    db = dev["db"]
    monkeypatch.setenv("VOLT_DEV_AUTO_RELEASE", "on")
    monkeypatch.setenv("VOLT_DEV_GITHUB_TOKEN", "x")
    monkeypatch.setattr(D, "dispatch", lambda db, job, purpose: "sent")
    D._SEEN["auto_release"].clear()
    jobs = []
    for i, files in enumerate(([SAFE_JSX], [SAFE_JSX, ("app/services/volt/leads.py", "@@\n+x")])):
        assert _submit(dev, dev["staff"], title="Consumer Leads: change %d" % i).status_code == 200
        j = db.query(VoltDevJob).order_by(VoltDevJob.number.desc()).first()
        _next(dev, run_id=str(800 + i))
        _report(dev, j.id, run_id=str(800 + i), status="ready_to_test", changed_files=[f for f, _ in files],
                tests_passed=True, tests_summary="40 passed", pr_number=950 + i, head_sha=("%d" % i) * 40)
        jobs.append((j, files))
    monkeypatch.setattr(D, "review", lambda job, max_chars=0: _files(*next(f for jj, f in jobs if jj.id == job.id)))
    out = D.auto_release_pass(db)
    db.commit()
    assert [j.id for j in out] == [jobs[0][0].id]
    db.refresh(jobs[0][0]); db.refresh(jobs[1][0])
    a, b = jobs[0][0], jobs[1][0]
    # The policy is not a person: the users.id foreign key stays empty (it failed in
    # production when this held a label), and the job names the policy instead.
    assert a.status == "merge_requested" and a.merge_approved_sha == "0" * 40 and a.merge_requested_by is None
    assert dev["c"].get(_base(dev) + "/jobs/DEV-%d" % a.number, headers=H(db, dev["staff"])).json()["merge_approved_by"] \
        == "Automatic release policy"
    ev = db.query(VoltDevEvent).filter(VoltDevEvent.job_id == a.id, VoltDevEvent.action == "auto_release").one()
    assert "GitHub required checks" in ev.detail and "low-risk" in ev.detail
    assert b.status == "ready_to_test"
    skip = db.query(VoltDevEvent).filter(VoltDevEvent.job_id == b.id, VoltDevEvent.action == "auto_release_skipped").all()
    assert len(skip) == 1 and "app/services/volt/leads.py" in skip[0].detail
    D.auto_release_pass(db)                                          # once per tested commit
    assert db.query(VoltDevEvent).filter(VoltDevEvent.job_id == b.id, VoltDevEvent.action == "auto_release_skipped").count() == 1


def test_consumer_leads_completion_email_has_the_facts(dev):
    from app.services.volt import devrelay as RR
    from app.models.volt_models import VoltDevJob
    from datetime import datetime
    db = dev["db"]
    assert _submit(dev, dev["staff"], title="Website copy").status_code == 200
    j = db.query(VoltDevJob).order_by(VoltDevJob.number.desc()).first()
    assert j.title.startswith("Consumer Leads") is False
    j.title = "Consumer Leads: website copy"
    j.pr_url, j.head_sha, j.merge_sha, j.tests_summary = "https://github.com/x/pull/1", "a" * 40, "b" * 40, "40 passed"
    j.deploy_detail, j.deployed_at = "frontend runs bbbbbbb", datetime(2026, 11, 15, 3, 5)
    rows = RR.notify(db, j, "deployed")
    assert {r.to_email for r in rows} == {"mike+volt-test@example.com", "dee+volt-test@example.com"}
    html = rows[0].body_html
    for s in ("Consumer Leads (VOLT Marketing)", "voltmarketing.live/volt/check-coverage", "/preview", "/consumer-leads/",
              "bbbbbbbbbbbb", "40 passed", "Nov 14, 2026, 9:05 PM CST", "Public intake is OFF", "github.com/x/pull/1"):
        assert s in html, s
    again = RR.notify(db, j, "deployed")                              # same job/status/attempt: no second email
    assert {r.id for r in again} <= {r.id for r in rows}


def test_auto_release_ignores_old_jobs_and_one_failure_never_stops_the_watch(dev, monkeypatch):
    from datetime import datetime
    from app.services.volt import devdispatch as D
    from app.models.volt_models import VoltDevEvent, VoltDevJob
    db = dev["db"]
    monkeypatch.setenv("VOLT_DEV_AUTO_RELEASE", "on")
    monkeypatch.setenv("VOLT_DEV_GITHUB_TOKEN", "x")
    monkeypatch.setattr(D, "review", lambda job, max_chars=0: _files(SAFE_JSX))
    D._SEEN["auto_release"].clear()
    # An old docs-only job (like DEV-4/5) and a fresh Consumer Leads job.
    for i, (title, created) in enumerate((("Build VOLT consumer insurance lead funnel", datetime(2026, 11, 13, 23, 0)),
                                         ("Consumer Leads: fresh", None))):
        assert _submit(dev, dev["staff"], title=title).status_code == 200
        j = db.query(VoltDevJob).order_by(VoltDevJob.number.desc()).first()
        _next(dev, run_id=str(900 + i))
        _report(dev, j.id, run_id=str(900 + i), status="ready_to_test", changed_files=[SAFE_JSX[0]], tests_passed=True,
                pr_number=970 + i, head_sha=("%d" % (i + 5)) * 40)
        if created:
            j.created_at = created
        db.commit()
    old, fresh = db.query(VoltDevJob).order_by(VoltDevJob.number).all()[-2:]
    assert [j.id for j in D.waiting_for_auto_release(db)] == [fresh.id]           # the old job is never considered
    monkeypatch.setattr(D.R, "approve_by_policy", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("db said no")))
    assert D.auto_release_pass(db) == []
    db.commit()
    ev = db.query(VoltDevEvent).filter(VoltDevEvent.job_id == fresh.id, VoltDevEvent.action == "auto_release_error").one()
    assert "a person approves" in ev.detail
    db.refresh(old); db.refresh(fresh)
    assert old.status == fresh.status == "ready_to_test"
    assert not db.query(VoltDevEvent).filter(VoltDevEvent.job_id == old.id, VoltDevEvent.action.like("auto_release%")).count()
    # The whole watch pass still completes (no {"error": True}).
    D._SELFTEST["done"] = True
    monkeypatch.setattr(D, "configured", lambda: True)
    monkeypatch.setattr(D, "reconcile_github", lambda db: {"approved": [], "merged": []})
    out = D.watch_pass(db)
    assert "error" not in out
