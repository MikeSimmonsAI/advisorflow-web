"""J.A.R.V.I.S. step 1: owner-only, read-only, answers from live data."""

import json
from datetime import datetime, timedelta
from types import SimpleNamespace

from app.models.models import BookingLink, Lead, LeadStatus, LeadTier, Organization, Reply, User
from app.routers import jarvis_router
from app.services import jarvis_service as J
from app.services.auth_service import create_access_token, hash_password


def _headers(db, role="god_admin", org_id=None, email="owner@jarvis.test"):
    u = User(organization_id=org_id, email=email, password_hash=hash_password("Pass1234!"),
             full_name="Mike Simmons", role=role, must_change_password=False)
    db.add(u)
    db.commit()
    return u, {"Authorization": "Bearer %s" % create_access_token(u, db)}


def _world(db, sample_org, sample_advisor):
    test_org = Organization(name="ZZ Launch Verify A (test)", slug="zz-jarvis", plan="standard")
    db.add(test_org)
    db.commit()
    fam = Lead(organization_id=sample_org.id, first_name="Martha", last_name="Greene",
               phone="12145550101", tier=LeadTier.PRE_NEED, status=LeadStatus.NEW)
    fake = Lead(organization_id=test_org.id, first_name="Fake", last_name="Person",
                phone="12145550102", tier=LeadTier.PRE_NEED, status=LeadStatus.NEW)
    db.add_all([fam, fake])
    db.commit()
    now = datetime.utcnow()
    db.add_all([
        Reply(lead_id=fam.id, body="Yes, Friday at 10 works", source="sms", is_hot=True,
              received_at=now - timedelta(hours=2)),
        Reply(lead_id=fake.id, body="test reply", source="sms", is_hot=True,
              received_at=now - timedelta(hours=1)),
        BookingLink(lead_id=fam.id, user_id=sample_advisor.id, status="booked",
                    booked_time=now + timedelta(days=2), appt_label="Family File Review",
                    appt_duration=45, meeting_type="home"),
    ])
    db.commit()
    return fam


def test_non_owner_is_refused(client, db_session, sample_org):
    _, h = _headers(db_session, role="org_admin", org_id=sample_org.id, email="admin@x.test")
    assert client.get("/jarvis/brief", headers=h).status_code == 403
    assert client.post("/jarvis/ask", json={"message": "hi"}, headers=h).status_code == 403


def test_snapshot_counts_real_programs_and_skips_test_orgs(db_session, sample_org, sample_advisor):
    _world(db_session, sample_org, sample_advisor)
    snap = J.business_snapshot(db_session)
    names = [p["program"] for p in snap["programs_with_activity"]]
    assert names == [sample_org.name]
    p = snap["programs_with_activity"][0]
    assert p["replies_24h"] == 1 and p["hot_unreviewed_7d"] == 1 and p["booked_next_7d"] == 1
    assert "ZZ Launch Verify A (test)" not in snap["quiet_programs"]


def test_lookup_tools(db_session, sample_org, sample_advisor):
    _world(db_session, sample_org, sample_advisor)
    reps = J.recent_replies(db_session, program="restland", hot_only=True)
    assert reps["count"] == 1 and reps["replies"][0]["family"] == "Martha Greene"
    appts = J.upcoming_appointments(db_session)
    assert appts["count"] == 1 and appts["appointments"][0]["kind"] == "home visit"
    fam = J.find_family(db_session, "martha")
    assert fam["count"] == 1 and fam["matches"][0]["next_appointment"] is not None
    assert J.run_tool(db_session, "nope", "{}")["error"].startswith("unknown tool")


def test_brief_endpoint(client, db_session, sample_org, sample_advisor):
    _world(db_session, sample_org, sample_advisor)
    _, h = _headers(db_session)
    r = client.get("/jarvis/brief", headers=h)
    assert r.status_code == 200
    text = r.json()["text"]
    assert "Restland" in text and "Martha Greene" in text and "Central" in text


class _FakeClient:
    """Calls a tool once, then answers from what the tool returned."""

    def __init__(self):
        self.calls = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        self.calls.append(kw)
        if len(self.calls) == 1:
            call = SimpleNamespace(id="c1", function=SimpleNamespace(name="business_snapshot", arguments="{}"))
            msg = SimpleNamespace(content=None, tool_calls=[call])
        else:
            tool_msg = [m for m in kw["messages"] if m["role"] == "tool"][0]
            n = json.loads(tool_msg["content"])["programs_with_activity"][0]["hot_unreviewed_7d"]
            msg = SimpleNamespace(content=f"You have {n} hot reply, sir.", tool_calls=None)
        return SimpleNamespace(choices=[SimpleNamespace(message=msg)], usage=None)


def test_ask_uses_tools_and_answers(client, db_session, sample_org, sample_advisor, monkeypatch):
    _world(db_session, sample_org, sample_advisor)
    fake = _FakeClient()
    monkeypatch.setattr(jarvis_router, "_client", lambda: fake)
    _, h = _headers(db_session)
    r = client.post("/jarvis/ask", json={"message": "Any hot replies?",
                                         "history": [{"role": "user", "content": "hello"}]}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json() == {"reply": "You have 1 hot reply, sir.", "tools_used": ["business_snapshot"]}
    assert fake.calls[0]["model"] == "gpt-4o"
    assert fake.calls[0]["messages"][0]["role"] == "system"
