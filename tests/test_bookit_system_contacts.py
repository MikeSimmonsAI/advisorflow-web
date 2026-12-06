"""Dec 6 (owner, 1:23 AM): off the Google Sheet on a set day, and the system -
not the advisors - contacts families. Synthetic records only; nothing is sent."""
import json
from datetime import datetime, timedelta

import pytest

from app.models.program_models import HandoffPendingEdit, HandoffSheetRow as R, ProgramTeamMember
from app.services.bookit import checkup as CU, system_contact as SC
from app.services.programs import restland_sheet as RS
from tests.test_outreach_program import _lead_for, program  # noqa: F401
from tests.test_restland_bookit import _team
from tests.test_restland_team_board import _booking
from tests.test_sci_appointment_setter import setter  # noqa: F401


class _NoSheet:
    """Any call to the Google Sheet fails the test."""
    def __getattr__(self, name):
        raise AssertionError("the Sheet was used after the cutover (%s)" % name)


def _off(db, prog, day="2026-01-01"):
    hs = RS._cfg(prog)
    hs["off_from"] = day
    RS._save_cfg(prog, hs)
    db.commit()


def test_cutover_date_rules():
    p = lambda v: type("P", (), {"booking_policy_json": json.dumps({"handoff_sheet": {"id": "x" * 30, "off_from": v}})})()
    assert RS.sheet_off_from(p("2026-12-08")) == "2026-12-08"
    assert RS.sheet_off_from(p("next week")) is None
    assert RS.app_only(p("2026-12-08"), datetime(2026, 12, 8, 7, 0)) is True      # 1 AM Central on the 8th
    assert RS.app_only(p("2026-12-08"), datetime(2026, 12, 8, 5, 0)) is False     # still the 7th in Dallas
    assert RS.app_only(p(""), datetime(2027, 1, 1)) is False


def test_after_cutover_the_app_assigns_and_applies_edits_without_the_sheet(setter, sample_advisor):
    db, org, prog, sheet, appts, mine, other = _team(setter, sample_advisor)
    before = {r.row_id: r.assigned_to for r in db.query(R).filter_by(organization_id=org.id)}
    _off(db, prog)
    # a new family booked after the cutover
    _l3, b3 = _booking(db, org, sample_advisor, "L003", "Vic", day=datetime.utcnow() + timedelta(days=10))
    # an advisor's edit made in BookIT
    db.add(HandoffPendingEdit(organization_id=org.id, row_id=mine.id, tab=RS.APPOINTMENTS, key="notes",
                              value="Family asked for a home visit", by_name="Ann", created_at=datetime.utcnow()))
    db.commit()
    out = RS.sync(db, prog, client=_NoSheet())
    assert out["app_only"] is True
    recs = {r.row_id: r for r in db.query(R).filter_by(organization_id=org.id)}
    assert recs[b3.id].assigned_to in ("Ann", "Bob")                           # rotation still runs
    assert {k: recs[k].assigned_to for k in before} == before                  # nobody else moved
    assert json.loads(recs[mine.id].staff_json)["notes"] == "Family asked for a home visit"
    assert db.query(HandoffPendingEdit).filter_by(row_id=mine.id).one().applied_at is not None
    # BookIT's own team list decides the rotation now
    for m in db.query(ProgramTeamMember).filter_by(organization_id=org.id, name="Bob"):
        m.active = False
    _l4, b4 = _booking(db, org, sample_advisor, "L004", "Wes", day=datetime.utcnow() + timedelta(days=11))
    db.commit()
    RS._last_run.pop(prog.id, None)
    RS.sync(db, prog, client=_NoSheet())
    assert db.query(R).filter_by(organization_id=org.id, row_id=b4.id).one().assigned_to == "Ann"


class _Conv:
    def __init__(self, state="human"):
        self.state = state


class _Lead:
    status = "new"


def test_which_follow_ups_the_system_may_take():
    f = lambda **k: dict({"open": True, "done": False, "follow_up_on": "2026-12-06"}, **k)
    e = lambda fu, conv=_Conv(), lead=_Lead(): SC.eligible(fu, conv, lead, "2026-12-06")
    assert e(f()) is None
    assert e(f(follow_up_on="2026-12-09")) == "not due"
    dnc = _Lead()
    dnc.status = "dnc"
    assert e(f(), lead=dnc) == "do not contact"
    assert e(f(), conv=_Conv("callback_requested")) == "family asked for a call back"
    assert e(f(said="My father has passed away.")) is not None
    assert e(f(said="Stop. I have everything completed.")) is not None
    assert e(f(said="We already took care of it with Laura")) is not None
    assert e(f(done=True)) == "closed"


def test_the_system_takes_a_due_follow_up_once_and_checkup_shows_it(setter, sample_advisor, monkeypatch):
    from app.services.programs import ai_setter as S
    from app.services.programs import team_board as TB
    db, org = setter["db"], setter["org"]
    from tests.test_restland_handoff_2026_11_22 import _prog
    prog = _prog(setter)
    lead = _lead_for(db, org, sample_advisor, "L001", first="Ida")
    conv = S.conversation_for(db, lead)
    conv.state = "human"
    db.add(R(organization_id=org.id, row_id="FU-" + conv.id, tab=RS.FOLLOW_UPS, lead_id=lead.id,
             staff_json=json.dumps({"assigned": "Ann"}), assigned_to="Ann"))
    db.commit()
    today = SC._today()
    fu = {"id": "FU-" + conv.id, "open": True, "done": False, "follow_up_on": today, "why": "Wants to review the file",
          "added": today, "assigned": "Ann", "said": ""}
    monkeypatch.setattr(TB, "work", lambda *a, **k: {"follow_ups": [dict(fu)], "appointments": []})
    assert SC.run(db, prog)["on"] is False                                      # off until switched on
    assert db.query(type(conv)).get(conv.id).state == "human"
    pol = json.loads(prog.booking_policy_json)
    pol.setdefault("bookit", {})["system_contacts"] = {"on": True, "daily_cap": 5}
    prog.booking_policy_json = json.dumps(pol)
    db.commit()
    assert SC.run(db, prog)["taken"] == 1
    c = db.query(type(conv)).get(conv.id)
    assert c.state == "waiting_future" and c.next_followup_at is not None
    assert c.followups_sent < S.MAX_FOLLOWUPS and "BookIT follow-up due" in c.followup_reason
    assert SC.run(db, prog)["taken"] == 0                                       # once per due date
    snap = json.loads(db.query(R).filter_by(row_id="FU-" + conv.id).one().staff_json)
    assert snap["assigned"] == "Ann" and snap[SC.MARK] == today
    # Check-up: the system has it; if the setter hands it back, a person decides
    took = dict(fu, system_took=today)
    assert CU.follow_up(took, today, True, "waiting_future")["kind"] == "system"
    assert CU.follow_up(took, today, True, "human")["kind"] == "system_failed"
    assert "system" in CU.follow_up(fu, today, True, "human")["todo"]
    assert "Call" in CU.follow_up(fu, today, False, "human")["todo"]


def test_daily_limit(setter, sample_advisor, monkeypatch):
    from app.services.programs import ai_setter as S
    from app.services.programs import team_board as TB
    from tests.test_restland_handoff_2026_11_22 import _prog
    db, org = setter["db"], setter["org"]
    prog = _prog(setter)
    today = SC._today()
    fus = []
    for i in range(3):
        lead = _lead_for(db, org, sample_advisor, "L00%d" % (i + 1), first="Fam%d" % i)
        conv = S.conversation_for(db, lead)
        conv.state = "human"
        db.add(R(organization_id=org.id, row_id="FU-" + conv.id, tab=RS.FOLLOW_UPS, lead_id=lead.id,
                 staff_json="{}"))
        fus.append({"id": "FU-" + conv.id, "open": True, "done": False, "follow_up_on": today, "added": today})
    pol = json.loads(prog.booking_policy_json)
    pol.setdefault("bookit", {})["system_contacts"] = {"on": True, "daily_cap": 2}
    prog.booking_policy_json = json.dumps(pol)
    db.commit()
    monkeypatch.setattr(TB, "work", lambda *a, **k: {"follow_ups": [dict(f) for f in fus], "appointments": []})
    assert SC.run(db, prog)["taken"] == 2
    assert SC.run(db, prog)["taken"] == 0
