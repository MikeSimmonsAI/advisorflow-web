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


# ── who gets in: God Mode or the owner's platform login, nobody else ─────────

def test_platform_owner_login_gets_in(client, db_session, sample_org):
    _, h = _headers(db_session, role="org_admin", org_id=sample_org.id, email="platform@evosyspro.live")
    r = client.get("/jarvis/access", headers=h)
    assert r.status_code == 200 and r.json()["allowed"] is True
    assert client.get("/jarvis/brief", headers=h).status_code == 200
    assert client.get("/auth/my-contexts", headers=h).json().get("jarvis") is True


def test_other_admins_are_refused_everywhere(client, db_session, sample_org):
    for i, role in enumerate(("org_admin", "super_admin", "advisor")):
        _, h = _headers(db_session, role=role, org_id=sample_org.id, email=f"someone{i}@x.test")
        assert client.get("/jarvis/access", headers=h).status_code == 403
        assert client.get("/jarvis/brief", headers=h).status_code == 403
        assert client.post("/jarvis/ask", json={"message": "hi"}, headers=h).status_code == 403
        assert client.post("/jarvis/avatar/session", headers=h).status_code == 403
        assert client.get("/auth/my-contexts", headers=h).json().get("jarvis") is False


def test_platform_email_with_wrong_role_is_refused(client, db_session, sample_org):
    _, h = _headers(db_session, role="advisor", org_id=sample_org.id, email="platform@evosyspro.live")
    assert client.get("/jarvis/access", headers=h).status_code == 403


def test_no_login_is_refused(client):
    for path in ("/jarvis/access", "/jarvis/brief"):
        assert client.get(path).status_code == 401
    assert client.post("/jarvis/avatar/session").status_code == 401


# ── Anthony (LiveAvatar): key stays server-side, off unless switched on ──────

from app.services import jarvis_avatar as A  # noqa: E402

_ENV = ("LIVEAVATAR_ENABLED", "LIVEAVATAR_API_KEY", "LIVEAVATAR_AVATAR_ID",
        "LIVEAVATAR_VOICE_ID", "LIVEAVATAR_SANDBOX", "LIVEAVATAR_MAX_SECONDS")


def _clean_env(monkeypatch):
    for k in _ENV:
        monkeypatch.delenv(k, raising=False)
    A._last_mint.clear()


class _Resp:
    def __init__(self, status, body):
        self.status_code, self._body, self.text = status, body, json.dumps(body)

    def json(self):
        return self._body


class _Http:
    def __init__(self, resp):
        self.resp, self.calls = resp, []

    def post(self, url, **kw):
        self.calls.append((url, kw))
        return self.resp


def test_avatar_off_by_default(client, db_session, monkeypatch):
    _clean_env(monkeypatch)
    _, h = _headers(db_session)
    st = client.get("/jarvis/access", headers=h).json()["avatar"]
    assert st["available"] is False and "LIVEAVATAR_ENABLED" in st["missing"]
    assert "device's voice" in st["reason"]
    r = client.post("/jarvis/avatar/session", headers=h)
    assert r.status_code == 503


def test_avatar_needs_key_and_avatar(monkeypatch):
    _clean_env(monkeypatch)
    monkeypatch.setenv("LIVEAVATAR_ENABLED", "1")
    assert A.status()["missing"] == ["LIVEAVATAR_API_KEY", "LIVEAVATAR_AVATAR_ID"]
    monkeypatch.setenv("LIVEAVATAR_API_KEY", "k")
    assert A.status()["missing"] == ["LIVEAVATAR_AVATAR_ID"]
    monkeypatch.setenv("LIVEAVATAR_SANDBOX", "1")
    assert A.status()["available"] is True


def test_avatar_session_returns_only_the_short_lived_token(monkeypatch):
    _clean_env(monkeypatch)
    monkeypatch.setenv("LIVEAVATAR_ENABLED", "1")
    monkeypatch.setenv("LIVEAVATAR_API_KEY", "secret-key")
    monkeypatch.setenv("LIVEAVATAR_AVATAR_ID", "11111111-1111-1111-1111-111111111111")
    http = _Http(_Resp(200, {"code": 100, "data": {"session_id": "sid", "session_token": "tok"}}))
    out = A.mint_session("u1", http=http)
    assert out == {"session_token": "tok", "sandbox": False, "max_seconds": 600}
    assert "secret-key" not in json.dumps(out) and "1111" not in json.dumps(out)
    url, kw = http.calls[0]
    assert url == "https://api.liveavatar.com/v1/sessions/token"
    assert kw["headers"]["X-API-KEY"] == "secret-key"
    assert kw["json"]["mode"] == "FULL" and kw["json"]["is_sandbox"] is False
    assert kw["json"]["avatar_id"] == "11111111-1111-1111-1111-111111111111"
    # A second start right away is refused (credits are billed per minute).
    try:
        A.mint_session("u1", http=http)
        raise AssertionError("expected throttle")
    except A.AvatarUnavailable as exc:
        assert exc.status == 429


def test_avatar_sandbox_uses_liveavatars_test_avatar(monkeypatch):
    _clean_env(monkeypatch)
    for k, v in (("LIVEAVATAR_ENABLED", "1"), ("LIVEAVATAR_API_KEY", "k"), ("LIVEAVATAR_SANDBOX", "1")):
        monkeypatch.setenv(k, v)
    http = _Http(_Resp(200, {"data": {"session_token": "t"}}))
    assert A.mint_session("u2", http=http)["sandbox"] is True
    assert http.calls[0][1]["json"]["avatar_id"] == A.SANDBOX_AVATAR_ID
    assert http.calls[0][1]["json"]["is_sandbox"] is True


def test_avatar_refusal_is_reported_not_leaked(monkeypatch):
    _clean_env(monkeypatch)
    for k, v in (("LIVEAVATAR_ENABLED", "1"), ("LIVEAVATAR_API_KEY", "k"), ("LIVEAVATAR_SANDBOX", "1")):
        monkeypatch.setenv(k, v)
    try:
        A.mint_session("u3", http=_Http(_Resp(401, {"detail": "bad key"})))
        raise AssertionError("expected failure")
    except A.AvatarUnavailable as exc:
        assert exc.status == 502 and "401" in str(exc)


# ── Miles (formerly J.A.R.V.I.S.) ─────────────────────────────────────────────

def test_miles_personality_and_name():
    p = J.system_prompt("Mike")
    assert p.startswith("You are Miles (Mike's Intelligent Life and Executive Support)")
    assert "warm, familiar" in p and "Call him Mike, not sir" in p
    assert "Never claim to remember earlier conversations" in p      # grounded, not made up
    assert "British" not in p


def test_brief_greets_mike_by_name(client, db_session, sample_org, sample_advisor):
    _world(db_session, sample_org, sample_advisor)
    _, h = _headers(db_session)
    text = client.get("/jarvis/brief", headers=h).json()["text"]
    assert ", Mike." in text and "sir" not in text


def test_avatar_session_locks_liveavatars_own_listening(monkeypatch):
    _clean_env(monkeypatch)
    for k, v in (("LIVEAVATAR_ENABLED", "1"), ("LIVEAVATAR_API_KEY", "k"), ("LIVEAVATAR_SANDBOX", "1")):
        monkeypatch.setenv(k, v)
    http = _Http(_Resp(200, {"data": {"session_token": "t"}}))
    A.mint_session("u4", http=http)
    assert http.calls[0][1]["json"]["interactivity_type"] == "PUSH_TO_TALK"


def test_mikes_other_logins_are_excluded(client, db_session, sample_org):
    """Production roles (checked Dec 15 2026): simmonsmj242@ is super_admin and the
    Restland work login is org_admin - neither is the platform owner login."""
    for email, role in (("simmonsmj242@gmail.com", "super_admin"),
                        ("michael.simmons@nsmg.com", "org_admin"),
                        ("wholesale@evosyspro.live", "org_admin")):
        _, h = _headers(db_session, role=role, org_id=sample_org.id, email=email)
        for method, path in (("get", "/jarvis/access"), ("get", "/jarvis/brief"),
                             ("post", "/jarvis/ask"), ("post", "/jarvis/avatar/session")):
            kw = {"json": {"message": "hi"}} if path == "/jarvis/ask" else {}
            assert getattr(client, method)(path, headers=h, **kw).status_code == 403, (email, path)
        assert client.get("/auth/my-contexts", headers=h).json().get("jarvis") is False, email


def test_inactive_platform_login_is_refused(client, db_session, sample_org):
    u, h = _headers(db_session, role="org_admin", org_id=sample_org.id, email="platform@evosyspro.live")
    u.is_active = False
    db_session.commit()
    assert client.get("/jarvis/access", headers=h).status_code in (401, 403)
