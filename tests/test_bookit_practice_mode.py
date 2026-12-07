"""Practice mode for the owner's test login (owner, Dec 6): the test login
works BookIT for real on made-up practice families, and none of it reaches
a family, the team, a report or the Sheet. Synthetic data only."""
import contextvars

import pytest

from app.models.bookit_models import BookitNotification, BookitSale
from app.models.models import Lead, User
from app.models.program_models import HandoffPendingEdit, HandoffSheetRow
from app.services.bookit import core, logins, practice, sales, workflow
from app.services.programs import ai_setter
from app.services.programs import team_board as TB
from tests.test_outreach_program import program  # noqa: F401
from tests.test_restland_bookit import _U, _live, _team
from tests.test_sci_appointment_setter import setter  # noqa: F401


def _as(fn, *a, **k):
    """Run like one request: practice mode on only inside it."""
    return contextvars.copy_context().run(fn, *a, **k)


def _setup(setter, sample_advisor):
    db, org, prog, sheet, appts, mine, other = _team(setter, sample_advisor)
    _live(db, prog)
    boss_user = db.query(User).filter(User.id == sample_advisor.id).first()
    boss = core.who(db, prog, _U("owner"), manager=True)
    logins.set_test_login(db, prog, boss, boss_user, "practice+bk@example.com", "Test Advisor")
    db.commit()
    u = db.query(User).filter(User.email == "practice+bk@example.com").one()
    return db, org, prog, mine, other, boss, u


def test_practice_login_sees_only_practice_families_and_can_save(setter, sample_advisor):
    db, org, prog, mine, other, boss, u = _setup(setter, sample_advisor)
    assert not core.is_view_only(db, u)
    ids = practice.lead_ids(db, org.id)
    assert len(ids) == len(practice.FAMILIES)
    assert all(l.is_test for l in db.query(Lead).filter(Lead.id.in_(ids)))

    def run():
        w = core.who(db, prog, u, manager=False)
        assert w.name == "Test Advisor" and not w.view_only and practice.active()
        work = TB.work(db, prog, person=w.name)
        fams = {a["family"] for a in work["appointments"]} | {f["family"] for f in work["follow_ups"]}
        assert fams and all(f.startswith("Practice ") for f in fams)
        appt = next(a for a in work["appointments"] if a.get("id"))
        workflow.close_ticket(db, prog, w, appt["id"], {"outcome": "No-Show", "contact_attempt": "No attempt yet",
                                                        "next_action": "Call back"})
        db.commit()
        return appt["id"]
    aid = _as(run)
    rec = db.query(HandoffSheetRow).filter_by(organization_id=org.id, row_id=aid).one()
    assert '"outcome": "No-Show"' in rec.staff_json                     # saved on the practice row
    assert db.query(HandoffPendingEdit).filter_by(row_id=aid).count() == 0   # never queued for the Sheet
    assert {n.recipient for n in db.query(BookitNotification).filter_by(organization_id=org.id)
            .filter(BookitNotification.created_at.isnot(None))} <= {"Test Advisor", "Ann", "Bob", core.MANAGEMENT}


def test_practice_families_never_reach_the_team_reports_or_a_send(setter, sample_advisor):
    db, org, prog, mine, other, boss, u = _setup(setter, sample_advisor)
    ids = practice.lead_ids(db, org.id)
    # the team and management never see them
    for person in (None, "Ann", "Bob"):
        work = TB.work(db, prog, person=person)
        fams = {a["family"] for a in work["appointments"]} | {f["family"] for f in work["follow_ups"]}
        assert not any(f.startswith("Practice ") for f in fams)
    # a practice sale stays out of the real sales list, and in the practice one
    def sell():
        w = core.who(db, prog, u, manager=False)
        appt = next(a for a in TB.work(db, prog, person=w.name)["appointments"])
        lead_id = db.query(HandoffSheetRow.lead_id).filter_by(organization_id=org.id, row_id=appt["id"]).scalar()
        att = workflow.attribution(db, prog, lead_id, appt["id"])
        sales.record(db, org.id, w, {"idempotency_key": "practice-1", "status": "pending", "lines": []}, att)
        db.commit()
        return [x.id for x in sales.visible(db, org.id, w)]
    mine_list = _as(sell)
    s = db.query(BookitSale).filter(BookitSale.lead_id.in_(ids)).first()
    assert s is not None
    q = practice.scope(db.query(BookitSale).filter(BookitSale.organization_id == org.id), BookitSale.lead_id, db, org.id)
    assert s.id not in {x.id for x in q.all()}                         # outside practice: left out
    assert s.id not in {x.id for x in sales.visible(db, org.id, boss)}   # management never sees it
    assert s.id in mine_list                                            # the practice login does
    # nothing is ever sent to a practice family
    lead = db.query(Lead).filter(Lead.id.in_(ids)).first()
    assert ai_setter._synthetic(lead)


def test_practice_notices_go_to_the_test_login_only(setter, sample_advisor):
    db, org, prog, mine, other, boss, u = _setup(setter, sample_advisor)

    def run():
        core.who(db, prog, u, manager=False)
        core.notify(db, org.id, core.MANAGEMENT, "clarification", "Practice question")
        db.commit()
    _as(run)
    n = db.query(BookitNotification).filter_by(organization_id=org.id, title="Practice question").one()
    assert n.recipient == "Test Advisor"
    assert not practice.active()                                        # never leaks past the request


def test_reset_replaces_only_practice_families(setter, sample_advisor):
    db, org, prog, mine, other, boss, u = _setup(setter, sample_advisor)
    before = practice.lead_ids(db, org.id)
    real = db.query(Lead).filter(Lead.organization_id == org.id, ~Lead.id.in_(before)).count()
    out = practice.reset(db, prog, sample_advisor.id)
    db.commit()
    after = practice.lead_ids(db, org.id)
    assert out["removed"] == len(before) and len(after) == len(practice.FAMILIES) and not (before & after)
    assert db.query(Lead).filter(Lead.organization_id == org.id, ~Lead.id.in_(after)).count() == real
    # the real advisor view-only test login still works as before
    logins.set_test_login(db, prog, boss, db.query(User).get(sample_advisor.id), None, "Ann")
    db.commit()
    w = core.who(db, prog, u, manager=False)
    assert w.view_only and w.name == "Ann"


def test_whole_team_test_login_sees_everyone_and_changes_nothing(setter, sample_advisor):
    from app.models.models import User
    db, org, prog, sheet, appts, mine, other = _team(setter, sample_advisor)
    _live(db, prog)
    boss_user = db.query(User).filter(User.id == sample_advisor.id).first()
    boss = core.who(db, prog, _U("owner"), manager=True)
    logins.set_test_login(db, prog, boss, boss_user, "whole+bk@example.com", "Whole team")
    db.commit()
    u = db.query(User).filter(User.email == "whole+bk@example.com").one()
    w = core.who(db, prog, u, manager=False)
    assert w.manager and w.view_only and w.name is None
    assert core.is_view_only(db, u)                                       # every write is refused
    every = TB.work(db, prog, person=None)
    assert {a["assigned"] for a in every["appointments"] if a.get("assigned")} >= {"Ann", "Bob"}
    assert not any(a["family"].startswith("Practice ") for a in every["appointments"])
    # the router refuses every non-GET for this login before any service runs
    from fastapi import HTTPException
    from types import SimpleNamespace as NS
    from app.routers import restland_bookit_router as RT
    guard = next(getattr(RT, n) for n in dir(RT) if n.startswith("_view_only"))
    with pytest.raises(HTTPException) as e:
        guard(NS(method="POST", url=NS(path="/restland-bookit/appointments/x/ticket")), db, u)
    assert e.value.status_code == 403



def test_demo_login_has_no_test_wording_and_still_saves_nothing(setter, sample_advisor):
    from fastapi import HTTPException
    from types import SimpleNamespace as NS
    from app.models.models import User
    from app.routers import restland_bookit_router as RT
    db, org, prog, sheet, appts, mine, other = _team(setter, sample_advisor)
    _live(db, prog)
    boss_user = db.query(User).filter(User.id == sample_advisor.id).first()
    boss = core.who(db, prog, _U("owner"), manager=True)
    logins.set_test_login(db, prog, boss, boss_user, "demo+bk@example.com", "Whole team")
    db.commit()
    u = db.query(User).filter(User.email == "demo+bk@example.com").one()
    u.full_name = "Mike Simmons (BookIT test)"
    db.commit()
    me = core.who(db, prog, u, manager=False).as_dict()
    assert me["demo"] and me["name"] == "Mike" and "test" not in me["name"].lower()
    assert core.is_demo(db, u)
    with pytest.raises(HTTPException) as e:
        RT._view_only_guard(NS(method="PUT", url=NS(path="/restland-bookit/appointments/x/ticket")), db, u)
    assert e.value.status_code == 403 and "test" not in str(e.value.detail).lower()
    # a single-advisor test login keeps its old behaviour
    logins.set_test_login(db, prog, boss, boss_user, None, "Ann")
    db.commit()
    assert not core.is_demo(db, u) and not core.who(db, prog, u, manager=False).as_dict()["demo"]


def test_lifetime_counts_every_appointment_including_upcoming(setter, sample_advisor):
    from app.services.bookit import insights
    db, org, prog, sheet, appts, mine, other = _team(setter, sample_advisor)
    from datetime import datetime, timedelta
    boss = core.who(db, prog, _U("owner"), manager=True)
    mine.booked_time = datetime.now() + timedelta(days=10)                    # one appointment still ahead
    db.commit()
    every = TB.work(db, prog, person=None)["appointments"]
    assert any(a["date"] > insights.today_ct().isoformat() for a in every)
    assert insights.performance(db, prog, boss, "lifetime")["metrics"]["assigned_appointments"] == len(every)
