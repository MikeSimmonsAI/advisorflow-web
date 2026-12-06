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


def _on(db, prog):
    pol = json.loads(prog.booking_policy_json)
    pol.setdefault("bookit", {})["system_contacts"] = {"on": True}
    prog.booking_policy_json = json.dumps(pol)
    db.commit()


def test_advisor_writes_the_system_sends(setter, sample_advisor):
    """Dec 6 7:45 AM: the advisor writes what the family should hear; the
    system writes the message from it and sends it (never the advisor)."""
    from app.services.bookit.core import BookitError
    from app.services.programs import ai_setter as S
    from tests.test_restland_handoff_2026_11_22 import _prog
    db, org = setter["db"], setter["org"]
    prog = _prog(setter)
    lead = _lead_for(db, org, sample_advisor, "L001", first="Ida")
    conv = S.conversation_for(db, lead)
    conv.state = "human"
    rid = "FU-" + conv.id
    db.add(R(organization_id=org.id, row_id=rid, tab=RS.FOLLOW_UPS, lead_id=lead.id,
             staff_json=json.dumps({"assigned": "Ann"}), assigned_to="Ann"))
    db.commit()
    note = "She asked if the space next to her mother is open. It is; offer a time to sign."
    with pytest.raises(BookitError):                                            # switched off
        SC.advisor_note(db, prog, "Ann", False, rid, note)
    _on(db, prog)
    with pytest.raises(BookitError) as e:
        SC.advisor_note(db, prog, "Bob", False, rid, note)                     # not Bob's
    assert e.value.status == 403
    out = SC.advisor_note(db, prog, "Ann", False, rid, note)
    assert out["notes"][-1]["note"] == note
    c = db.query(type(conv)).get(conv.id)
    assert c.state == "waiting_future" and c.next_followup_at is not None
    assert "Ann" in c.followup_reason and note in c.followup_reason
    assert c.followups_sent < S.MAX_FOLLOWUPS
    snap = json.loads(db.query(R).filter_by(row_id=rid).one().staff_json)
    assert snap["assigned"] == "Ann" and snap[SC.MARK] == SC._today()
    # Do Not Contact: never
    lead.status = "dnc"
    db.commit()
    with pytest.raises(BookitError):
        SC.advisor_note(db, prog, "Ann", False, rid, note)
    # Check-up
    today = SC._today()
    fu = {"id": rid, "open": True, "done": False, "follow_up_on": today, "said": ""}
    took = dict(fu, system_took=today)
    assert CU.follow_up(took, today, True, "waiting_future")["kind"] == "system"
    assert CU.follow_up(took, today, True, "human")["kind"] == "system_failed"
    assert "system sends" in CU.follow_up(fu, today, True, "human")["todo"]
    assert "Call" in CU.follow_up(fu, today, False, "human")["todo"]


def test_no_show_words_come_from_what_the_advisor_recorded():
    class B:
        id = "bk1"
    class D:
        noshow_reason, contact_attempt = "Family called - something came up", "Waited - the system sends the rebook message"
        final_notes, next_action = "Daughter called at 10:05, her car broke down", "Rebook this week"
    class Q:
        def filter(self, *a):
            return self
        def first(self):
            return D()
    class DB:
        def query(self, *a):
            return Q()
    r = SC.no_show_reason(DB(), B())
    assert r.startswith(SC.NOSHOW_TAG % "bk1")
    assert "car broke down" in r and "something came up" in r and "Never blame" in r
