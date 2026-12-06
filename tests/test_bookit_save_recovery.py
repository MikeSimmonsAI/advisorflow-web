"""Dec 6 (rev 4): the family file's two-write "Save review" must recover safely.
Failure injection on the server side; the browser order is tested in
frontend/src/pages/restlandBookit/saveFlow.test.mjs. Synthetic data, nothing sent."""
import json
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from app.models.bookit_models import BookitAudit, BookitInteraction
from app.models.program_models import HandoffPendingEdit as E
from app.services.bookit import core, interactions as I, workflow
from app.services.bookit.core import BookitError
from app.services.programs import team_board as TB
from tests.test_outreach_program import program  # noqa: F401
from tests.test_restland_bookit import _team
from tests.test_sci_appointment_setter import setter  # noqa: F401


def _mgr():
    return core.Who(SimpleNamespace(id="u-m", full_name="Kim"), True, None, None)


def _counts(db, org, appt):
    return (db.query(E).filter_by(organization_id=org.id, row_id=appt).count(),
            db.query(BookitAudit).filter_by(organization_id=org.id, entity="disposition", entity_id=appt).count())


def test_a_retried_outcome_save_adds_no_second_edit_or_audit(setter, sample_advisor):
    db, org, prog, sheet, appts, mine, other = _team(setter, sample_advisor)
    w = _mgr()
    body = {"outcome": "No-Show", "contact_attempt": "No attempt yet", "noshow_reason": None, "follow_up_on": None,
            "next_action": "Call back"}
    workflow.close_ticket(db, prog, w, mine.id, dict(body))
    db.commit()
    first = _counts(db, org, mine.id)
    # the browser timed out after the server saved it, and the advisor pressed Save review again
    workflow.close_ticket(db, prog, w, mine.id, dict(body))
    db.commit()
    assert _counts(db, org, mine.id) == first
    assert first[0] == 1                                     # one outcome edit -> one no-show path, not two
    # the list fields (sold / notes) behave the same way through the board
    who = {"manager": True, "name": None}
    TB.save(db, prog, who, "u-m", "Appointments", mine.id, {"notes": "Family will call"})
    TB.save(db, prog, who, "u-m", "Appointments", mine.id, {"notes": "Family will call"})
    assert db.query(E).filter_by(row_id=mine.id, key="notes").count() == 1


def test_a_retried_close_keeps_the_first_close_and_adds_nothing(setter, sample_advisor):
    db, org, prog, sheet, appts, mine, other = _team(setter, sample_advisor)
    w = _mgr()
    workflow.close_ticket(db, prog, w, mine.id, {"outcome": "Showed"})
    body = {"close": True, "sales_disposition": "no_sale", "pta_status": "completed", "ppg_status": "provided",
            "evo6_status": "partial", "evo6_reason": "Only 3 names today", "final_notes": "Good visit"}
    workflow.close_ticket(db, prog, w, mine.id, dict(body))
    db.commit()
    first = _counts(db, org, mine.id)
    closed = workflow.disposition_dict(db.query(workflow.BookitDisposition).filter_by(appointment_id=mine.id).one())["closed_at"]
    workflow.close_ticket(db, prog, w, mine.id, dict(body))
    db.commit()
    assert _counts(db, org, mine.id) == first
    assert workflow.disposition_dict(db.query(workflow.BookitDisposition).filter_by(appointment_id=mine.id).one())["closed_at"] == closed


def test_outcome_saved_then_review_fails_then_retry_submits_once(setter, sample_advisor):
    db, org, prog, sheet, appts, mine, other = _team(setter, sample_advisor)
    w = _mgr()
    workflow.close_ticket(db, prog, w, mine.id, {"outcome": "Showed"})
    db.commit()
    before = _counts(db, org, mine.id)
    # review submit fails validation: nothing submitted, the draft keeps what was typed
    with pytest.raises(BookitError) as e:
        I.save(db, prog, w, "u-m", "appointment_review", mine.id,
               {"data": {"attendees": "Belinda and Marcus"}, "submit": True, "submit_key": "rk-1"})
    assert e.value.status == 422
    d = db.query(BookitInteraction).filter_by(appointment_id=mine.id).one()
    assert d.status == "draft" and json.loads(d.data_json)["attendees"] == "Belinda and Marcus"
    # retry with the missing part: only the review is done; the outcome is not written again
    ok = I.save(db, prog, w, "u-m", "appointment_review", mine.id,
                {"data": {"arrangements_reviewed": "Two spaces on file"}, "submit": True, "submit_key": "rk-1"})
    assert ok["record"]["status"] == "submitted" and ok["record"]["data"]["attendees"] == "Belinda and Marcus"
    # the response is lost; the browser retries the same submit: the first result comes back, nothing new
    again = I.save(db, prog, w, "u-m", "appointment_review", mine.id,
                   {"data": {"arrangements_reviewed": "Two spaces on file"}, "submit": True, "submit_key": "rk-1"})
    assert again["already"] and again["record"]["id"] == ok["record"]["id"]
    assert db.query(BookitInteraction).filter_by(appointment_id=mine.id, status="submitted").count() == 1
    assert _counts(db, org, mine.id) == before
    subs = db.query(BookitAudit).filter_by(entity="interaction", entity_id=ok["record"]["id"], action="submitted").count()
    assert subs == 1


def test_a_retried_review_with_a_follow_up_date_does_not_make_a_second_follow_up(setter, sample_advisor):
    from app.models.program_models import ProgramConversation, ProgramConversationTurn as T
    db, org, prog, sheet, appts, mine, other = _team(setter, sample_advisor)
    past = other if other.booked_time < datetime.utcnow() else mine
    w = _mgr()
    day = (datetime.now() + timedelta(days=3)).strftime("%Y-%m-%d")
    body = {"data": {"arrangements_reviewed": "x", "next_on": day, "next_detail": "Pricing"}, "submit": True, "submit_key": "rk-2"}
    I.save(db, prog, w, "u-m", "appointment_review", past.id, dict(body))
    turns = db.query(T).filter_by(lead_id=past.lead_id).count()
    I.save(db, prog, w, "u-m", "appointment_review", past.id, dict(body))
    assert db.query(T).filter_by(lead_id=past.lead_id).count() == turns          # no second scheduling
    assert db.query(ProgramConversation).filter_by(lead_id=past.lead_id).count() == 1


def test_save_draft_starts_nothing(setter, sample_advisor, monkeypatch):
    db, org, prog, sheet, appts, mine, other = _team(setter, sample_advisor)
    from app.services.bookit import quick, system_contact as SC
    called = []
    monkeypatch.setattr(SC, "hand_over", lambda *a, **k: called.append("message"))
    monkeypatch.setattr(quick, "schedule_follow_up", lambda *a, **k: called.append("follow_up"))
    day = (datetime.now() + timedelta(days=3)).strftime("%Y-%m-%d")
    r = I.save(db, prog, _mgr(), "u-m", "appointment_review", mine.id,
               {"data": {"arrangements_reviewed": "x", "next_on": day}, "submit": False})
    assert r["saved"] == "draft" and not called
    assert r["record"]["official_state"] == "not_submitted"
