"""Appointment worklist quick actions (Dec 6, owner-approved mockup): row
indicators, notes and follow-ups tied to the appointment's own IDs, checked
against who may see what. Synthetic records; nothing is sent."""
import json
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from app.models.bookit_models import BookitReferralBatch, BookitReferralContact, BookitSale
from app.models.program_models import HandoffSheetRow as R, ProgramConversation
from app.models.work_models import LeadNote
from app.services.bookit import core, quick
from app.services.bookit.core import BookitError
from tests.test_outreach_program import program  # noqa: F401
from tests.test_restland_bookit import _team
from tests.test_sci_appointment_setter import setter  # noqa: F401

TOMORROW = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")


def _who(name, manager=False, view_only=False):
    return core.Who(SimpleNamespace(id="u-" + (name or "mgr").lower(), full_name=name or "Manager"), manager, name, None,
                    view_only=view_only)


def _owners(db, org, *bs):
    return {b.id: db.query(R).filter_by(organization_id=org.id, row_id=b.id).one().assigned_to for b in bs}


def test_indicators_come_from_saved_records_and_only_for_rows_you_may_see(setter, sample_advisor):
    db, org, prog, sheet, appts, mine, other = _team(setter, sample_advisor)
    own = _owners(db, org, mine, other)
    b = BookitReferralBatch(organization_id=org.id, idempotency_key="k1", kind="evo6", origin_lead_id=mine.lead_id,
                            source_appointment_id=mine.id, submitting_advisor=own[mine.id])
    db.add(b)
    db.flush()
    for i, st in enumerate(("valid", "pending", "invalid")):                    # an invalid one doesn't count
        db.add(BookitReferralContact(organization_id=org.id, batch_id=b.id, position=i, first_name="P%d" % i,
                                     validation_status=st))
    db.add(BookitSale(organization_id=org.id, idempotency_key="s1", lead_id=mine.lead_id, appointment_id=mine.id,
                      status="closed"))
    db.commit()
    got = quick.indicators(db, prog, _who(None, manager=True), [mine.id, other.id, "nope"])
    assert set(got) == {mine.id, other.id}
    assert got[mine.id]["evo6"]["collected"] == 2 and got[mine.id]["evo6"]["batch_id"] == b.id
    assert got[mine.id]["closed_sales"] == 1 and got[other.id]["evo6"] is None and got[other.id]["sales"] == 0
    assert got[mine.id]["lead_id"] == mine.lead_id and got[other.id]["lead_id"] == other.lead_id
    # an advisor gets only their own row back
    adv = quick.indicators(db, prog, _who(own[mine.id]), [mine.id, other.id])
    assert set(adv) == {mine.id}


def test_note_is_attributed_and_tied_to_the_family(setter, sample_advisor):
    db, org, prog, sheet, appts, mine, other = _team(setter, sample_advisor)
    own = _owners(db, org, mine, other)
    out = quick.add_note(db, prog, _who(own[mine.id]), "u-x", mine.id, "Daughter will bring the deed.")
    n = db.query(LeadNote).get(out["note"]["id"])
    assert n.lead_id == mine.lead_id and n.author_user_id == "u-x"
    assert n.body.startswith(own[mine.id]) and "Daughter will bring the deed." in n.body
    assert quick.notes(db, mine.lead_id)[0]["id"] == n.id
    with pytest.raises(BookitError) as e:                                       # someone else's family
        quick.add_note(db, prog, _who(own[mine.id]), "u-x", other.id, "hello")
    assert e.value.status == 404
    with pytest.raises(BookitError):
        quick.add_note(db, prog, _who(own[mine.id], view_only=True), "u-x", mine.id, "hello")


def test_follow_up_goes_to_the_appointments_advisor_and_never_messages(setter, sample_advisor):
    db, org, prog, sheet, appts, mine, other = _team(setter, sample_advisor)
    own = _owners(db, org, mine, other)
    from tests.test_restland_team_board import _booking
    past = other if other.booked_time < datetime.utcnow() else mine
    _l, future = _booking(db, org, sample_advisor, "L003", "Vic", day=datetime.utcnow() + timedelta(days=5))
    who = _who(None, manager=True)
    out = quick.schedule_follow_up(db, prog, who, past.id, TOMORROW, "Bring memorial options")
    assert out["assigned"] == own[past.id]
    conv = db.query(ProgramConversation).filter_by(lead_id=past.lead_id).one()
    assert conv.state == "human" and conv.next_followup_at is not None          # a person's follow-up, no sending
    rec = db.query(R).filter_by(row_id="FU-" + conv.id).one()
    assert rec.assigned_to == own[past.id] and json.loads(rec.staff_json)["source_appointment"] == past.id
    with pytest.raises(BookitError):                                            # a visit is booked ahead
        quick.schedule_follow_up(db, prog, who, future.id, TOMORROW, "Something")
    with pytest.raises(BookitError):
        quick.schedule_follow_up(db, prog, who, past.id, "2020-01-01", "Too late")
    with pytest.raises(BookitError):
        quick.schedule_follow_up(db, prog, who, past.id, "", "No date")
