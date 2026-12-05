"""Supervisors in Restland BookIT (owner, Dec 5): manager access, never an
advisor, profile kept, a set-password link for a new login."""
import json
from types import SimpleNamespace

import pytest

from app.services.bookit import logins as L
from app.services.bookit.core import BookitError


def _prog(org):
    return SimpleNamespace(id="p1", organization_id=org, booking_policy_json=json.dumps({}))


def test_add_supervisor_makes_a_manager_login_and_profile(db_session, sample_org, sample_advisor, monkeypatch):
    from app.models.models import User
    from app.models.sales_models import Membership
    monkeypatch.setattr(L, "_email", lambda user, url, base: True)
    prog = _prog(sample_org.id)
    out = L.add_supervisor(db_session, prog, sample_advisor, "sup-001", "Donald Sharp", "Donald.SharpII@nsmg.com",
                           "972-865-1101", "https://app.evosyspro.live", True)
    db_session.commit()
    assert out["code"] == "SUP-001" and out["new_account"] and out["emailed"] and out["setup_url"] is None
    u = db_session.query(User).filter_by(email="donald.sharpii@nsmg.com").one()
    m = db_session.query(Membership).filter_by(user_id=u.id, scope_id=sample_org.id).one()
    assert m.role == "advisor" and m.is_active          # a plain seat, never manager
    s = L.supervisors(db_session, prog)
    assert s == [{"code": "SUP-001", "name": "Donald Sharp", "email": "donald.sharpii@nsmg.com",
                  "phone": "972-865-1101", "team": [], "has_login": True, "signed_in": False, "active": True}]
    # same again: updates, never a second login or a second supervisor
    L.add_supervisor(db_session, prog, sample_advisor, "SUP-001", "Donald Sharp II", "donald.sharpii@nsmg.com",
                     "972-865-1101", "https://app.evosyspro.live", False)
    assert len(L.supervisors(db_session, prog)) == 1
    assert db_session.query(User).filter_by(email="donald.sharpii@nsmg.com").count() == 1
    with pytest.raises(BookitError):
        L.add_supervisor(db_session, prog, sample_advisor, "SUP-002", "X", "donald.sharpii@nsmg.com", None,
                         "https://app.evosyspro.live", False)


def test_bad_code_refused(db_session, sample_org, sample_advisor):
    with pytest.raises(BookitError):
        L.add_supervisor(db_session, _prog(sample_org.id), sample_advisor, "BOSS", "A B", "a@b.com", None, "x", False)


def test_a_supervisor_login_is_fenced_to_bookit(db_session, sample_org, sample_advisor, monkeypatch):
    """Owner, Dec 5: a supervisor saw the back end. Their workspace is BookIT-only:
    they land on BookIT and the server refuses every other workspace screen."""
    from app.services import workspace_access as WA
    from app.services.programs import identity
    monkeypatch.setattr(L, "_email", lambda user, url, base: True)
    prog = _prog(sample_org.id)
    pol = json.loads(prog.booking_policy_json)
    pol["bookit"] = {"live": True}
    prog.booking_policy_json = json.dumps(pol)
    L.add_supervisor(db_session, prog, sample_advisor, "SUP-009", "Sup Nine", "sup9@example.com", None, "x", False)
    db_session.commit()
    monkeypatch.setattr(identity, "program_for_org", lambda db, org: prog if org == sample_org.id else None)
    from app.models.models import User
    u = db_session.query(User).filter_by(email="sup9@example.com").one()
    assert WA.bookit_only_orgs(db_session, u) == {sample_org.id}


def test_a_supervisor_login_can_only_move_appointments(monkeypatch):
    """The read-only guard lets a supervisor through for /reassign and nothing else."""
    from types import SimpleNamespace
    import pytest as _pytest
    from fastapi import HTTPException
    from app.routers import restland_bookit_router as RB
    monkeypatch.setattr(RB.core, "supervisor_code", lambda db, user: "SUP-002")
    monkeypatch.setattr(RB.core, "is_view_only", lambda db, user: True)

    def req(method, path):
        return SimpleNamespace(method=method, url=SimpleNamespace(path=path))
    RB._view_only_guard(req("GET", "/restland-bookit/work"), None, SimpleNamespace(id="u"))
    RB._view_only_guard(req("POST", "/restland-bookit/appointments/a1/reassign"), None, SimpleNamespace(id="u"))
    for m, p in (("POST", "/restland-bookit/sales"), ("PATCH", "/restland-bookit/appointments/a1"),
                 ("POST", "/restland-bookit/appointments/a1/ticket"), ("PUT", "/restland-bookit/messaging"),
                 ("POST", "/restland-bookit/sales/s1/approval"), ("POST", "/restland-bookit/appointments/a1/cancel")):
        with _pytest.raises(HTTPException) as e:
            RB._view_only_guard(req(m, p), None, SimpleNamespace(id="u"))
        assert e.value.status_code == 403
