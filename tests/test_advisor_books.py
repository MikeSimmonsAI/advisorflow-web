"""BookIT 2.0 advisor workbooks (owner, Dec 4): every save from an advisor's
private workbook is a request the server checks before anything changes."""
import json
from datetime import datetime
from types import SimpleNamespace

from app.services.programs import advisor_books as AB
from app.services.programs import restland_sheet as RS

NOW = datetime(2026, 12, 4, 20, 0)          # Fri Dec 4, 2:00 PM Central


class _Vals:
    def __init__(self, book):
        self.book = book

    def get(self, spreadsheetId, range):
        rows = self.book.sheets.get(spreadsheetId, [])
        return SimpleNamespace(execute=lambda: {"values": rows})

    def batchUpdate(self, spreadsheetId, body):
        self.book.writes.setdefault(spreadsheetId, []).extend(body["data"])
        return SimpleNamespace(execute=lambda: {})


class _Client:
    def __init__(self, sheets):
        self.sheets, self.writes = sheets, {}

    def spreadsheets(self):
        return SimpleNamespace(values=lambda: _Vals(self))


def _prog(on=True, email="kitty.arnold@nsmg.com"):
    pol = {"handoff_sheet": {"advisor_books_on": on,
                             "advisor_books": {"Kitty Arnold": {"id": "BOOK-K", "email": email}}}}
    return SimpleNamespace(booking_policy_json=json.dumps(pol), organization_id="org-1")


def _req(rid, kind, ref, changes, by="kitty.arnold@nsmg.com", base=""):
    return [rid, "2026-12-04 14:00:00", by, kind, ref, json.dumps(changes), base, "Pending", "", ""]


class _Db:
    def __init__(self):
        self.commits = 0

    def commit(self):
        self.commits += 1


def _run(rows, monkeypatch, prog=None, staff=None, known=None, ack=True, booking_results=None):
    prog = prog or _prog()
    notes = []
    monkeypatch.setattr(RS, "_lead_for", lambda db, tab, rid: "lead-" + rid)
    monkeypatch.setattr(RS, "_note", lambda db, org, lead, body: notes.append((lead, body)))
    staff = staff if staff is not None else {
        RS.APPOINTMENTS: {"A1": {"row": 2, "assigned": "Kitty Arnold", "outcome": ""},
                          "A2": {"row": 3, "assigned": "Laura Allen", "outcome": ""}},
        RS.FOLLOW_UPS: {"F1": {"row": 2, "assigned": "Kitty Arnold"}}}
    known = known if known is not None else {}
    client = _Client({"BOOK-K": [list(AB.REQ_HEAD)] + rows})
    out = AB.requests_in(None, prog, client, staff, known, NOW)
    if ack:                                      # team_pass calls this only after its own commit
        out["acked"] = AB.acknowledge(_Db(), prog, client, out["acks"], booking_results or {}, NOW)
    res = {w["range"]: w["values"][0] for w in client.writes.get("BOOK-K", [])}
    return out, res, notes, prog


def test_off_by_default_nothing_is_read():
    assert AB.books(_prog(on=False)) == {}


def test_closeout_on_own_appointment_is_accepted_and_goes_to_the_board(monkeypatch):
    out, res, notes, _ = _run([_req("R1-aaaaaaaa", "appointment", "A1",
                                    {"outcome": "Showed", "sold": "Yes", "sold_what": "Vault", "amount": "1450",
                                     "notes": "Great visit"})], monkeypatch)
    assert out["acked"]["accepted"] == 1 and out["rejected"] == 0
    assert (RS.APPOINTMENTS, "A1", "outcome", "Showed") in out["copy"]
    assert (RS.APPOINTMENTS, "A1", "sold_what", "Vault") in out["copy"]
    assert res["'Requests'!H2:J2"][0] == "Accepted"
    assert any("Amount sold: $1,450.00" in b for _, b in notes)


def test_another_advisors_family_is_rejected(monkeypatch):
    out, res, _, _ = _run([_req("R2-aaaaaaaa", "appointment", "A2", {"outcome": "Showed", "sold": "No"})], monkeypatch)
    assert out["copy"] == [] and res["'Requests'!H2:J2"][0] == "Rejected"
    assert "isn't assigned to you" in res["'Requests'!H2:J2"][1]


def test_wrong_google_account_is_rejected(monkeypatch):
    out, res, _, _ = _run([_req("R3-aaaaaaaa", "appointment", "A1", {"outcome": "Showed", "sold": "No"},
                                by="someone@gmail.com")], monkeypatch)
    assert out["copy"] == [] and "belongs to Kitty Arnold" in res["'Requests'!H2:J2"][1]


def test_blank_account_fails_closed(monkeypatch):
    out, res, _, _ = _run([_req("R4-aaaaaaaa", "appointment", "A1", {"outcome": "Showed", "sold": "No"}, by="")],
                          monkeypatch)
    assert out["copy"] == [] and res["'Requests'!H2:J2"][0] == "Rejected"


def test_the_same_request_twice_is_applied_once(monkeypatch):
    r = _req("R5-aaaaaaaa", "appointment", "A1", {"outcome": "No-Show"})
    out, _, _, prog = _run([r], monkeypatch)
    assert out["acked"]["accepted"] == 1 and len(out["copy"]) == 1
    out2, res2, _, _ = _run([r], monkeypatch, prog=prog)
    assert out2["copy"] == [] and res2["'Requests'!H2:J2"][1] == "Already applied."


def test_unknown_values_are_rejected(monkeypatch):
    out, res, _, _ = _run([_req("R6-aaaaaaaa", "appointment", "A1", {"outcome": "Sold everything"}),
                           _req("R7-aaaaaaaa", "appointment", "A1", {"outcome": "Showed", "sold": "Yes"}),
                           _req("R8-aaaaaaaa", "appointment", "A1", {"outcome": "Showed", "sold": "No",
                                                                    "amount": "-5"})], monkeypatch)
    assert out["rejected"] == 3 and out["copy"] == []


def test_followup_booking_maps_to_the_board_and_refuses_same_day(monkeypatch):
    ok = _req("R9-aaaaaaaa", "followup", "F1", {"fu_result": "Talked - booked appointment", "fu_date": "2026-12-04",
                                                 "appt_date": "2026-12-08", "appt_time": "2:30 PM",
                                                 "appt_how": "At Restland"})
    same = _req("R10-aaaaaaa", "followup", "F1", {"fu_result": "Talked - booked appointment",
                                                   "appt_date": "2026-12-04", "appt_time": "4:00 PM"})
    out, res, _, _ = _run([ok, same], monkeypatch)
    assert (RS.FOLLOW_UPS, "F1", "appt_date", "12/8/2026") in out["copy"]
    assert (RS.FOLLOW_UPS, "F1", "appt_time", "2:30 PM") in out["copy"]
    assert res["'Requests'!H3:J3"][0] == "Rejected" and "Same-day" in res["'Requests'!H3:J3"][1]


def test_record_changed_since_opened_is_not_overwritten(monkeypatch):
    known = {"A1": SimpleNamespace(assigned_to="Kitty Arnold", staff_changed_at=datetime(2026, 12, 4, 19, 0),
                                   assigned_at=None)}
    staff = {RS.APPOINTMENTS: {"A1": {"row": 2, "assigned": "Kitty Arnold", "outcome": "No-Show"}},
             RS.FOLLOW_UPS: {}}
    out, res, _, _ = _run([_req("R11-aaaaaaa", "appointment", "A1", {"outcome": "Showed", "sold": "No"},
                                base="2026-12-03T10:00:00")], monkeypatch, staff=staff, known=known)
    assert out["copy"] == [] and "changed this record" in res["'Requests'!H2:J2"][1]


def test_assessment_validates_spaces_and_is_recorded_on_the_family(monkeypatch):
    bad = _req("R12-aaaaaaa", "assessment", "A1", {"owned": "2", "occupied": "3"})
    good = _req("R13-aaaaaaa", "assessment", "A1", {"owned": "4", "occupied": "1", "available": "3",
                                                    "vault": "Needed", "pta": "Completed", "status": "Complete"})
    out, res, notes, _ = _run([bad, good], monkeypatch)
    assert res["'Requests'!H2:J2"][0] == "Rejected" and res["'Requests'!H3:J3"][0] == "Accepted"
    assert any("Spaces available: 3" in b and "Vault: Needed" in b for _, b in notes)


def test_referral_is_held_for_review_not_texted(monkeypatch):
    out, res, notes, _ = _run([_req("R14-aaaaaaa", "referral", "A1",
                                    {"source_ref": "A1", "name": "Pat Doe", "phone": "2145550100",
                                     "kind": "Bereavement - recent loss"})], monkeypatch)
    assert res["'Requests'!H2:J2"][0] == "Accepted" and out["copy"] == []
    assert any("not texted until checked" in b and "Bereavement" in b for _, b in notes)


def test_workbook_gets_only_that_advisors_rows(monkeypatch):
    monkeypatch.setattr(AB, "open_times", lambda db, prog: [])
    staff = {RS.APPOINTMENTS: {"A1": {"assigned": "Kitty Arnold"}, "A2": {"assigned": "Laura Allen"}},
             RS.FOLLOW_UPS: {"F1": {"assigned": "Kitty Arnold"}, "F2": {"assigned": "Laura Allen"}}}
    appt = lambda rid: [rid, 46350, 46360, 0.5, "Fri", "Fam " + rid, "214", "", "At Restland", "", "Booked", ""]
    fu = lambda rid: [rid, "", "Fam " + rid, "214", "", "Why", 46360, "said", "Open"]
    rows = {RS.APPOINTMENTS: [appt("A1"), appt("A2")], RS.FOLLOW_UPS: [fu("F1"), fu("F2")]}
    client = _Client({})
    out = AB.write_books(None, _prog(), client, rows, staff, {}, NOW)
    assert out["written"] == 1
    flat = json.dumps(client.writes["BOOK-K"])
    assert "Fam A1" in flat and "Fam F1" in flat
    assert "Fam A2" not in flat and "Fam F2" not in flat


# ── Accepted only after it is saved (owner directive, Dec 4 night) ──────────

def test_nothing_is_accepted_or_remembered_before_the_pass_commits(monkeypatch):
    """TEST K: the pass fails after the check - the request must stay Pending,
    no note written, its id not remembered, so the next pass tries again."""
    r = _req("R20-aaaaaaa", "appointment", "A1", {"outcome": "Showed", "sold": "Yes", "sold_what": "Vault", "amount": "1450"})
    out, res, notes, prog = _run([r], monkeypatch, ack=False)
    assert len(out["acks"]) == 1 and out["copy"]
    assert res == {} and notes == []
    assert "R20-aaaaaaa" not in AB._done_ids(prog)
    out2, res2, notes2, prog2 = _run([r], monkeypatch, prog=prog)        # next pass: applied, once
    assert res2["'Requests'!H2:J2"][0] == "Accepted" and len(notes2) == 1
    assert AB._done_ids(prog2) == ["R20-aaaaaaa"]


def test_a_refused_booking_is_not_reported_as_booked(monkeypatch):
    ok = _req("R21-aaaaaaa", "followup", "F1", {"fu_result": "Talked - booked appointment",
                                                 "appt_date": "2026-12-08", "appt_time": "2:30 PM",
                                                 "appt_how": "At Restland"})
    out, res, _, _ = _run([ok], monkeypatch,
                          booking_results={"F1": "Not booked: that time is taken - pick another"})
    assert res["'Requests'!H2:J2"][0] == "Problem" and "not booked" in res["'Requests'!H2:J2"][1]


def test_a_good_booking_says_booked(monkeypatch):
    ok = _req("R22-aaaaaaa", "followup", "F1", {"fu_result": "Talked - booked appointment",
                                                 "appt_date": "2026-12-08", "appt_time": "2:30 PM",
                                                 "appt_how": "At Restland"})
    out, res, _, _ = _run([ok], monkeypatch, booking_results={"F1": "Booked Tue Dec 8 2:30 PM"})
    assert res["'Requests'!H2:J2"][0] == "Accepted" and "Booked Tue Dec 8" in res["'Requests'!H2:J2"][1]


# ── the owner's TEST workbook: synthetic family, straight to the database (Dec 5) ──

def test_test_workbook_end_to_end_on_the_database(db_session, sample_org, sample_advisor, monkeypatch):
    """Create the synthetic family -> it is written to the test workbook only ->
    a closeout saved there changes the database record -> clear removes it all."""
    from app.models.models import BookingLink, Lead
    from app.models.program_models import HandoffSheetRow
    db = db_session
    pol = {"handoff_sheet": {"advisor_books_on": True, "advisor_books": {
        "BookIT Test (Mike)": {"id": "BOOK-T", "email": "simmonsmj242@gmail.com", "role": "owner", "test": True},
        "Kitty Arnold": {"id": "BOOK-K", "email": "kitty.arnold@nsmg.com"}}}}
    prog = SimpleNamespace(id="p1", organization_id=sample_org.id, booking_user_id=sample_advisor.id,
                           booking_policy_json=json.dumps(pol))
    monkeypatch.setattr(AB, "open_times", lambda db, prog: [])
    made = AB.test_family(db, prog, "create", now=NOW)
    assert AB.test_family(db, prog, "create", now=NOW)["existing"] is True          # never a second family
    lead = db.query(Lead).filter_by(id=made["lead_id"]).one()
    assert lead.is_test and not lead.phone and not lead.email                      # nothing can be sent
    assert made["appointment_time"] == "2026-12-03T20:00:00"                       # yesterday, outside booking hours
    # the team's board never shows it
    assert all(str(r[0]) != made["appointment_id"] for r in RS.appointment_rows(db, sample_org.id))
    # TEST A: written to the test workbook, and only there
    client = _Client({"BOOK-T": [list(AB.REQ_HEAD)], "BOOK-K": [list(AB.REQ_HEAD)]})
    AB.write_books(db, prog, client, {RS.APPOINTMENTS: [], RS.FOLLOW_UPS: []},
                   {RS.APPOINTMENTS: {}, RS.FOLLOW_UPS: {}}, {}, NOW)
    flat = lambda bid: json.dumps([w["values"] for w in client.writes.get(bid, [])])
    assert made["appointment_id"] in flat("BOOK-T") and made["follow_up_id"] in flat("BOOK-T")
    assert made["appointment_id"] not in flat("BOOK-K")
    # TEST B: a closeout saved in the workbook changes the database record
    client.sheets["BOOK-T"] = [list(AB.REQ_HEAD), _req("T1-aaaaaaaa", "appointment", made["appointment_id"],
                                                        {"outcome": "No-Show", "notes": "test closeout"},
                                                        by="simmonsmj242@gmail.com")]
    out = AB.requests_in(db, prog, client, {RS.APPOINTMENTS: {}, RS.FOLLOW_UPS: {}}, {}, NOW)
    assert out["copy"] == [] and len(out["acks"]) == 1                             # nothing goes to the board
    db.commit()
    AB.acknowledge(db, prog, client, out["acks"], {}, NOW)
    rec = db.query(HandoffSheetRow).filter_by(row_id=made["appointment_id"]).one()
    assert rec.assigned_to == "BookIT Test (Mike)" and json.loads(rec.staff_json)["outcome"] == "No-Show"
    assert db.query(BookingLink).filter_by(id=made["appointment_id"]).one().status == "no_show"   # the real record
    res = {w["range"]: w["values"][0] for w in client.writes["BOOK-T"] if w["range"].startswith("'Requests'")}
    assert res["'Requests'!H2:J2"][0] == "Accepted"
    from app.models.work_models import LeadNote
    assert db.query(LeadNote).filter_by(lead_id=made["lead_id"]).count() == 1   # one note per change, not two
    assert "assigned to" not in db.query(LeadNote).filter_by(lead_id=made["lead_id"]).one().body
    # TEST C: a change made in BookIT (the web app) reaches the test family's record and workbook
    from app.models.program_models import HandoffPendingEdit
    db.add(HandoffPendingEdit(organization_id=sample_org.id, row_id=made["appointment_id"], tab=RS.APPOINTMENTS,
                              key="notes", value="TEST C from BookIT", by_name="Mike"))
    db.commit()
    client.sheets["BOOK-T"] = [list(AB.REQ_HEAD)]
    AB.requests_in(db, prog, client, {RS.APPOINTMENTS: {}, RS.FOLLOW_UPS: {}}, {}, NOW)
    db.commit()
    assert json.loads(db.query(HandoffSheetRow).filter_by(row_id=made["appointment_id"]).one().staff_json)[
        "notes"] == "TEST C from BookIT"
    assert db.query(HandoffPendingEdit).filter_by(row_id=made["appointment_id"]).one().result == "applied"
    # TEST J: Kitty's workbook can't touch the test family
    client.sheets["BOOK-K"] = [list(AB.REQ_HEAD), _req("K1-aaaaaaaa", "appointment", made["appointment_id"],
                                                        {"outcome": "Showed", "sold": "No"})]
    out = AB.requests_in(db, prog, client, {RS.APPOINTMENTS: {}, RS.FOLLOW_UPS: {}}, {}, NOW)
    kres = {w["range"]: w["values"][0] for w in client.writes["BOOK-K"]}
    assert kres["'Requests'!H2:J2"][0] == "Rejected" and out["acks"] == []
    # a closeout before the visit's time is refused, not falsely Accepted
    bl = db.query(BookingLink).filter_by(id=made["appointment_id"]).one()
    bl.status, bl.booked_time = "booked", datetime(2026, 12, 9, 20, 0)
    db.commit()
    client.sheets["BOOK-T"] = [list(AB.REQ_HEAD), _req("T2-aaaaaaaa", "appointment", made["appointment_id"],
                                                        {"outcome": "Showed", "sold": "No"},
                                                        by="simmonsmj242@gmail.com")]
    client.writes["BOOK-T"] = []
    out = AB.requests_in(db, prog, client, {RS.APPOINTMENTS: {}, RS.FOLLOW_UPS: {}}, {}, NOW)
    tres = {w["range"]: w["values"][0] for w in client.writes["BOOK-T"]}
    assert out["acks"] == [] and "hasn't happened yet" in tres["'Requests'!H2:J2"][1]
    # cleanup
    gone = AB.test_family(db, prog, "clear")
    db.commit()
    assert gone["families"] == 1 and db.query(BookingLink).filter_by(lead_id=made["lead_id"]).count() == 0
    assert db.query(HandoffSheetRow).filter_by(row_id=made["appointment_id"]).count() == 0
