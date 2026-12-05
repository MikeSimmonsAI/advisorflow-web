"""Dec 5 add-on: FSA availability, handoffs (coverage vs whole family),
rotation respecting availability. Synthetic records only."""
import json
from datetime import date, datetime, timedelta

import pytest

from app.models.bookit_models import BookitNotification
from app.models.program_models import HandoffPendingEdit, HandoffSheetRow as R
from app.services.bookit import availability as AV, core
from app.services.programs import restland_sheet as RS
from app.services.programs import team_board as TB
from tests.test_outreach_program import _lead_for, program  # noqa: F401
from tests.test_restland_bookit import _U, _live, _team
from tests.test_restland_handoff_2026_11_22 import _run_team
from tests.test_restland_team_board import NOW
from tests.test_sci_appointment_setter import setter  # noqa: F401

ALL_WEEK = {d: [["08:00", "18:00"]] for d in AV.DAYS}


def test_check_rules():
    prog = type("P", (), {"booking_policy_json": json.dumps({"bookit": {"availability": {"Ann": {
        "accepting": True, "types": ["office", "phone"], "weekly": {"mon": [["09:00", "12:00"], ["13:00", "17:00"]]},
        "overrides": {"2026-12-14": []},
        "off": [{"id": "x", "from": "2026-12-21", "to": "2026-12-21", "start": "10:00", "end": "11:00", "reason": "Dentist"}]}}}})})()
    mon = datetime(2026, 12, 7, 9, 0)
    assert AV.check(prog, "Ann", mon) == (True, "")
    assert AV.check(prog, "Ann", mon.replace(hour=12))[0] is False            # lunch break
    assert AV.check(prog, "Ann", datetime(2026, 12, 8, 9))[1] == "Not working that day"
    assert AV.check(prog, "Ann", datetime(2026, 12, 14, 9))[0] is False        # override: day off
    assert AV.check(prog, "Ann", datetime(2026, 12, 21, 10, 30))[0] is False   # partial-day block
    assert AV.check(prog, "Ann", datetime(2026, 12, 21, 13, 0))[0] is True
    assert "Offsite" in AV.check(prog, "Ann", mon, visit="Onsite Visit")[1]
    assert AV.check(prog, "Nobody", mon) == (None, AV.NOT_CONFIGURED)


def _appt(db, prog, rid):
    return next(a for a in TB.work(db, prog, person=None)["appointments"] if a["id"] == rid)


def test_availability_save_flags_bookings_and_never_moves_them(setter, sample_advisor):
    db, org, prog, sheet, appts, mine, other = _team(setter, sample_advisor)
    _live(db, prog)
    ann = core.who(db, prog, _U("u-ann"), manager=False)
    bob = core.who(db, prog, _U("u-bob"), manager=False)
    with pytest.raises(core.BookitError):
        AV.save(db, prog, bob, "Ann", {"accepting": False})                     # not yours
    with pytest.raises(core.BookitError):
        AV.save(db, prog, ann, "Ann", {"weekly": {"mon": [["10:00", "09:00"]]}})
    a = _appt(db, prog, mine.id)
    AV.save(db, prog, ann, "Ann", {"weekly": ALL_WEEK})
    out = AV.save(db, prog, ann, "Ann", {"add_off": {"from": a["date"], "to": a["date"], "reason": "Vacation"}})
    db.commit()
    assert out["affected"] == []                       # past visits aren't flagged
    assert [x["id"] for x in AV.affected(db, prog, "Ann", today=date(2026, 11, 1))] == [mine.id]
    assert _appt(db, prog, mine.id)["assigned"] == "Ann" and _appt(db, prog, mine.id)["status"].startswith("Booked")
    ov = {r["advisor"]: r for r in AV.overview(db, prog)}
    assert ov["Bob"]["status"] == AV.NOT_CONFIGURED and ov["Ann"]["configured"]


def test_handoff_coverage_keeps_the_case_and_survives_the_sync(setter, sample_advisor):
    db, org, prog, sheet, appts, mine, other = _team(setter, sample_advisor)
    _live(db, prog)
    ann = core.who(db, prog, _U("u-ann"), manager=False)
    bob = core.who(db, prog, _U("u-bob"), manager=False)
    boss = core.who(db, prog, _U("owner"), manager=True)
    body = {"to": "Bob", "scope": "appointment", "reason": "Out sick"}
    with pytest.raises(core.BookitError):
        AV.reassign(db, prog, bob, mine.id, body)                                # not Bob's to give away
    db.rollback()
    with pytest.raises(core.BookitError):
        AV.reassign(db, prog, ann, mine.id, dict(body, scope=None))             # scope is required
    db.rollback()
    # availability settings never block a handoff (owner, Dec 5 4:34 PM)
    a = _appt(db, prog, mine.id)
    AV.save(db, prog, bob, "Bob", {"weekly": {}, "add_off": {"from": a["date"], "to": a["date"]}})
    db.commit()
    out = AV.reassign(db, prog, ann, mine.id, body)
    db.commit()
    assert out["host"] == "Bob" and out["case_owner"] == "Ann"
    rec = db.query(R).filter_by(organization_id=org.id, row_id=mine.id).one()
    assert rec.assigned_to == "Bob" and json.loads(rec.staff_json)["case_owner"] == "Ann"
    assert db.query(HandoffPendingEdit).filter_by(row_id=mine.id, key="assigned", value="Bob").count() == 1
    assert {n.recipient for n in db.query(BookitNotification).filter(
        BookitNotification.kind.in_(("handoff_in", "handoff_out")))} == {"Ann", "Bob"}
    with pytest.raises(core.BookitError):                                        # stale screen
        AV.reassign(db, prog, boss, mine.id, {"to": "Ann", "scope": "appointment", "reason": "x",
                                              "expected_owner": "Ann"})
    db.rollback()
    # the next sheet pass must not erase who owns the family
    _run_team(db, prog, sheet, appts, [], NOW + timedelta(minutes=3))
    rec = db.query(R).filter_by(organization_id=org.id, row_id=mine.id).one()
    assert json.loads(rec.staff_json).get("case_owner") == "Ann"
    assert json.loads(rec.staff_json)["handoffs"][0]["reason"] == "Out sick"


def test_nobody_is_double_booked_and_a_supervisor_moves_anyones(setter, sample_advisor):
    db, org, prog, sheet, appts, mine, other = _team(setter, sample_advisor)
    _live(db, prog)
    # Bob's own visit at the same time as Ann's -> Bob can't take Ann's
    a, o = _appt(db, prog, mine.id), _appt(db, prog, other.id)
    clash = {"assigned": "Ann", "date": o["date"], "time": o["time"], "visit": "office"}
    pick = {c["advisor"]: c for c in AV.candidates(db, prog, clash)}
    assert pick["Bob"]["eligible"] is False and "Already booked" in pick["Bob"]["why"]
    pol = json.loads(prog.booking_policy_json)
    pol["bookit"]["supervisors"] = {"SUP-002": {"name": "Kirk Taylor", "user_id": "u-kirk", "team": ["Bob"]}}
    prog.booking_policy_json = json.dumps(pol)
    db.commit()
    kirk = core.who(db, prog, _U("u-kirk"), manager=False)
    assert kirk.manager and kirk.view_only and kirk.supervisor == "SUP-002" and not kirk.admin
    assert kirk.sees("Ann") and kirk.sees("Bob")                                 # sees everyone
    owner = a["assigned"]
    to = "Bob" if owner == "Ann" else "Ann"
    out = AV.reassign(db, prog, kirk, mine.id, {"to": to, "scope": "appointment", "reason": "Covering"})
    assert out["host"] == to


def test_whole_family_transfer(setter, sample_advisor):
    db, org, prog, sheet, appts, mine, other = _team(setter, sample_advisor)
    _live(db, prog)
    boss = core.who(db, prog, _U("owner"), manager=True)
    owner = _appt(db, prog, mine.id)["assigned"]
    to = "Bob" if owner == "Ann" else "Ann"
    out = AV.reassign(db, prog, boss, mine.id, {"to": to, "scope": "case", "reason": "Leaving the team"})
    db.commit()
    assert out["case_owner"] == to and "case_owner" not in json.loads(
        db.query(R).filter_by(organization_id=org.id, row_id=mine.id).one().staff_json)


def test_rotation_skips_someone_who_is_off_and_flags_when_nobody_is_free(setter):
    from tests.test_restland_handoff_2026_11_22 import _appt as row, _board, _c, _prog
    from app.services.volt.sheets_export import central_serial
    db = setter["db"]
    prog = _prog(setter)
    now = datetime(2026, 11, 23, 15, 0)
    today = int(central_serial(now))
    pol = json.loads(prog.booking_policy_json)
    pol.setdefault("bookit", {})["availability"] = {
        "Ann": {"accepting": True, "types": list(AV.TYPES), "weekly": {}, "off": []},          # never working
        "Bob": {"accepting": True, "types": list(AV.TYPES), "weekly": ALL_WEEK, "off": []}}
    prog.booking_policy_json = json.dumps(pol)
    db.commit()
    sheet = _board([("Ann", "TRUE"), ("Bob", "TRUE")])
    appts = [row("a1", today + 1), row("a2", today + 2), row("a3", today + 3)]
    _run_team(db, prog, sheet, appts, [], now)
    got = {r[0]: _c(r, 12) for r in sheet[RS.APPOINTMENTS][1:]}
    assert [got["a1"], got["a2"], got["a3"]] == ["Bob", "Bob", "Bob"]
    # Bob stops taking office visits: nobody is free - left unassigned and flagged, never made up
    pol["bookit"]["availability"]["Bob"]["types"] = ["phone"]
    prog.booking_policy_json = json.dumps(pol)
    db.commit()
    appts.append(row("a4", today + 4))
    _run_team(db, prog, sheet, appts, [], now + timedelta(minutes=5))
    got = {r[0]: _c(r, 12) for r in sheet[RS.APPOINTMENTS][1:]}
    assert got.get("a4", "") == ""
    assert db.query(BookitNotification).filter_by(kind="nobody_available", ref_id="a4").count() == 1


def test_manager_report_lists_what_needs_a_decision(setter, sample_advisor):
    from app.services.bookit import manager_report as MR
    db, org, prog, sheet, appts, mine, other = _team(setter, sample_advisor)
    _live(db, prog)
    r = MR.build(db, prog)
    assert {a["id"] for a in r["outcomes_overdue"]} == {mine.id, other.id}      # past visits, no outcome
    assert set(r["availability_not_configured"]) == {"Ann", "Bob"}
    only_ann = MR.build(db, prog, team=["Ann"])
    owner_of_mine = _appt(db, prog, mine.id)["assigned"]
    assert all(a["assigned"] == "Ann" for a in only_ann["outcomes_overdue"])
    assert only_ann["unassigned"]["appointments"] == [] and owner_of_mine


def test_scorecards_put_my_team_first_and_show_company_money(setter, sample_advisor):
    from app.services.bookit import sales, scorecards as SC
    db, org, prog, sheet, appts, mine, other = _team(setter, sample_advisor)
    _live(db, prog)
    pol = json.loads(prog.booking_policy_json)
    pol["bookit"]["supervisors"] = {"SUP-001": {"name": "Donald Sharp", "user_id": "u-don", "team": ["Ann"]},
                                    "SUP-003": {"name": "Mike Tisdale", "user_id": "u-tis", "team": ["Bob"]}}
    prog.booking_policy_json = json.dumps(pol)
    db.commit()
    ann = core.who(db, prog, _U("u-ann"), manager=False)
    sales.record(db, org.id, ann, {"idempotency_key": "k9", "sale_date": date.today().isoformat(), "lines": [
        {"category": "Memorial / marker", "quantity": 1, "unit_price": "1,500"}]},
        {"lead_id": mine.lead_id, "appointment_id": mine.id, "assigned_advisor": "Ann"})
    db.commit()
    tis = core.who(db, prog, _U("u-tis"), manager=False)
    sc = SC.build(db, prog, tis)
    assert sc["teams"][0]["code"] == "SUP-003" and sc["teams"][0]["mine"]          # his team first
    assert sc["advisors"][0]["advisor"] == "Bob" and sc["advisors"][0]["on_my_team"]
    assert {a["advisor"] for a in sc["advisors"]} == {"Ann", "Bob"}                 # everyone is listed
    assert sc["company"]["sales_month_cents"] == 150000
    don = next(t for t in sc["teams"] if t["code"] == "SUP-001")
    assert don["totals"]["sales_month_cents"] == 150000 and sc["teams"][0]["totals"]["sales_month_cents"] == 0
