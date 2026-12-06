"""Practice mode for the owner's test login (owner, Dec 6 1:24 PM: "I am not
able to test the functions like that").

The test login normally shows one real advisor's work, view only. When it is
set to show "Test Advisor" instead, it works BookIT for real on a handful of
made-up practice families:

* Practice families are leads with is_test = True and source = MARK. Every
  text and email path already refuses is_test leads (test_records.py,
  ai_setter._synthetic), so nothing reaches anyone.
* During a practice request (core.who turns it on) the lists show ONLY the
  practice families. Everywhere else - the team, managers, reports, the
  Sheet, the rotation - practice families are left out, as test leads
  always were.
* Changes to list fields go straight onto the practice row, never to the
  Sheet's pending edits. Notifications go to the test login, never to
  management or a real advisor.
"""
from __future__ import annotations

import contextvars
import json
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Set

from sqlalchemy.orm import Session

MARK = "bookit_practice"
NAME = "Test Advisor"

_on: contextvars.ContextVar = contextvars.ContextVar("bookit_practice", default=False)


def turn_on() -> None:
    _on.set(True)


def turn_off() -> None:
    _on.set(False)


def active() -> bool:
    return bool(_on.get())


def is_practice_lead(lead) -> bool:
    return bool(lead is not None and getattr(lead, "is_test", False) and getattr(lead, "source", None) == MARK)


def lead_ids(db: Session, org: str) -> Set[str]:
    from app.models.models import Lead
    return {i for (i,) in db.query(Lead.id).filter(Lead.organization_id == org, Lead.is_test.is_(True),
                                                   Lead.source == MARK).all()}


def scope(q, col, db: Session, org: str):
    """Practice request: only practice families. Anything else: none of them."""
    ids = lead_ids(db, org)
    if active():
        return q.filter(col.in_(list(ids) or ["-"]))
    return q.filter(~col.in_(list(ids))) if ids else q


def keep(lead_id: Optional[str], ids: Set[str]) -> bool:
    return (lead_id in ids) if active() else (lead_id not in ids)


# ── the practice families ──────────────────────────────────────────────────

FAMILIES = [
    # (first, last, kind, days from today, hour, said)
    ("Practice", "Alvarez", "upcoming", 3, 14, None),
    ("Practice", "Brooks", "past", -1, 10, None),
    ("Practice", "Carter", "past", -2, 15, None),
    ("Practice", "Dalton", "followup", None, None, "My mother is buried at Restland. What is the file review about?"),
    ("Practice", "Ellis", "followup", None, None, "We're not ready yet. Can you send pricing for opening and closing?"),
    ("Practice", "Foster", "followup", None, None, "Please call me after the holidays."),
]


def reset(db: Session, prog, booking_user_id: str) -> Dict[str, Any]:
    """Wipe every practice family (and only practice families) and make a
    fresh set. Returns what was made."""
    from app.models.models import BookingLink, Lead
    from app.models.program_models import (HandoffPendingEdit, HandoffSheetRow, ProgramConversation,
                                           ProgramConversationTurn)
    from app.models import bookit_models as BM
    from app.services.programs import restland_sheet as RS
    org = prog.organization_id
    old = list(lead_ids(db, org))
    if old:
        bids = [b for (b,) in db.query(BookingLink.id).filter(BookingLink.lead_id.in_(old)).all()]
        cids = [c for (c,) in db.query(ProgramConversation.id).filter(ProgramConversation.lead_id.in_(old)).all()]
        rows = bids + ["FU-" + c for c in cids]
        sale_ids = [x for (x,) in db.query(BM.BookitSale.id).filter(BM.BookitSale.lead_id.in_(old)).all()]
        if sale_ids:
            db.query(BM.BookitSaleLine).filter(BM.BookitSaleLine.sale_id.in_(sale_ids)).delete(synchronize_session=False)
        batch_ids = [x for (x,) in db.query(BM.BookitReferralBatch.id)
                     .filter(BM.BookitReferralBatch.origin_lead_id.in_(old)).all()]
        if batch_ids:
            db.query(BM.BookitReferralContact).filter(BM.BookitReferralContact.batch_id.in_(batch_ids)) \
                .delete(synchronize_session=False)
            db.query(BM.BookitReferralBatch).filter(BM.BookitReferralBatch.id.in_(batch_ids)).delete(synchronize_session=False)
        db.query(BM.BookitLovedOne).filter(BM.BookitLovedOne.lead_id.in_(old)).delete(synchronize_session=False)
        db.query(BM.BookitWalkIn).filter(BM.BookitWalkIn.lead_id.in_(old)).delete(synchronize_session=False)
        for model in (BM.BookitQuote, BM.BookitInteraction, BM.BookitSale, BM.BookitDisposition, BM.BookitAudit, BM.BookitPaperwork,
                      BM.BookitServiceRequest, BM.BookitAssessment, BM.BookitOpportunity):
            db.query(model).filter(model.lead_id.in_(old)).delete(synchronize_session=False)
        if bids:
            for model in (BM.BookitDisposition, BM.BookitAssessment, BM.BookitOpportunity, BM.BookitServiceRequest):
                db.query(model).filter(model.appointment_id.in_(bids)).delete(synchronize_session=False)
        if rows:
            db.query(HandoffSheetRow).filter(HandoffSheetRow.organization_id == org,
                                             HandoffSheetRow.row_id.in_(rows)).delete(synchronize_session=False)
            db.query(HandoffPendingEdit).filter(HandoffPendingEdit.organization_id == org,
                                                HandoffPendingEdit.row_id.in_(rows)).delete(synchronize_session=False)
        db.query(ProgramConversationTurn).filter(ProgramConversationTurn.lead_id.in_(old)).delete(synchronize_session=False)
        db.query(ProgramConversation).filter(ProgramConversation.lead_id.in_(old)).delete(synchronize_session=False)
        db.query(BookingLink).filter(BookingLink.lead_id.in_(old)).delete(synchronize_session=False)
        db.query(BM.BookitNotification).filter(BM.BookitNotification.organization_id == org,
                                               BM.BookitNotification.recipient == NAME).delete(synchronize_session=False)
        db.query(Lead).filter(Lead.id.in_(old)).delete(synchronize_session=False)
        db.flush()
    now_ct = RS._central(datetime.utcnow()).replace(tzinfo=None)
    made: List[str] = []
    for i, (first, last, kind, days, hour, said) in enumerate(FAMILIES):
        lead = Lead(organization_id=org, first_name=first, last_name=last, is_test=True, source=MARK,
                    phone="+1555010%04d" % (i + 1), email="practice%d@example.invalid" % (i + 1))
        db.add(lead)
        db.flush()
        made.append("%s %s" % (first, last))
        if kind in ("upcoming", "past"):
            when = (now_ct + timedelta(days=days)).replace(hour=hour, minute=0, second=0, microsecond=0)
            b = BookingLink(lead_id=lead.id, user_id=booking_user_id, status="booked", booked_time=when,
                            appt_duration=45, meeting_type="office")
            db.add(b)
            db.flush()
            db.add(HandoffSheetRow(organization_id=org, row_id=b.id, tab=RS.APPOINTMENTS, lead_id=lead.id,
                                   assigned_to=NAME, staff_json=json.dumps({"assigned": NAME})))
        else:
            c = ProgramConversation(organization_id=org, lead_id=lead.id, state="human", is_test=True,
                                    handoff_reason="Needs a person: " + said[:120],
                                    last_family_at=datetime.utcnow() - timedelta(hours=2 + i),
                                    next_followup_at=datetime.utcnow() - timedelta(hours=1))
            db.add(c)
            db.flush()
            db.add(ProgramConversationTurn(conversation_id=c.id, organization_id=org, lead_id=lead.id,
                                           role="family", text=said))
            db.add(HandoffSheetRow(organization_id=org, row_id="FU-" + c.id, tab=RS.FOLLOW_UPS, lead_id=lead.id,
                                   assigned_to=NAME, staff_json=json.dumps({"assigned": NAME})))
    db.flush()
    return {"families": made, "removed": len(old)}


def write_field(db: Session, org: str, tab: str, row_id: str, key: str, value: str) -> bool:
    """A list-field change on a practice row: straight onto the row (no Sheet)."""
    from app.models.program_models import HandoffSheetRow as R
    rec = db.query(R).filter(R.organization_id == org, R.row_id == row_id).first()
    if rec is None:
        rec = R(organization_id=org, row_id=row_id, tab=tab, staff_json="{}", assigned_to=NAME)
        db.add(rec)
    vals = json.loads(rec.staff_json or "{}")
    if str(vals.get(key) or "") == str(value or ""):
        return False
    vals[key] = value
    rec.staff_json = json.dumps(vals)
    if key == "assigned":
        rec.assigned_to = value
    return True
