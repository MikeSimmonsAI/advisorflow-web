"""Appointment worklist quick actions (owner-approved mockup, Dec 6).

Row indicators in one batch (6 Block progress, sales, needs assessment),
an attributed note on the family, and a scheduled follow-up - all tied to the
appointment's own IDs and checked against what the caller may see. Nothing
here messages a family."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.services.bookit.core import BookitError, Who, audit
from app.services.bookit.workflow import appointment

MAX_IDS = 100


def indicators(db: Session, prog, w: Who, ids: List[str]) -> Dict[str, Any]:
    """{appointment id: {...}} for the ids the caller may see (others left out)."""
    from app.models.bookit_models import (BookitAssessment, BookitReferralBatch as B, BookitReferralContact as C,
                                          BookitSale)
    from app.services.programs import team_board as TB
    org = prog.organization_id
    ids = [i for i in dict.fromkeys(ids or []) if i][:MAX_IDS]
    if not ids:
        return {}
    seen = {a["id"]: a for a in TB.work(db, prog, person=None if w.manager else w.name)["appointments"]}
    ids = [i for i in ids if i in seen]
    out: Dict[str, Any] = {i: {"lead_id": seen[i].get("lead_id"), "evo6": None, "sales": 0, "closed_sales": 0,
                               "need": None} for i in ids}
    if not ids:
        return out
    batches = db.query(B).filter(B.organization_id == org, B.kind == "evo6", B.source_appointment_id.in_(ids)).all()
    counts = dict(db.query(C.batch_id, func.count(C.id)).filter(
        C.batch_id.in_([b.id for b in batches] or ["-"]), C.validation_status.in_(("pending", "valid")))
        .group_by(C.batch_id).all())
    for b in batches:
        out[b.source_appointment_id]["evo6"] = {"batch_id": b.id, "collected": int(counts.get(b.id, 0)),
                                                "status": b.collection_status}
    for aid, st in db.query(BookitSale.appointment_id, BookitSale.status).filter(
            BookitSale.organization_id == org, BookitSale.appointment_id.in_(ids)).all():
        if st not in ("void", "cancelled"):
            out[aid]["sales"] += 1
            out[aid]["closed_sales"] += 1 if st == "closed" else 0
    for aid, st in db.query(BookitAssessment.appointment_id, BookitAssessment.status).filter(
            BookitAssessment.organization_id == org, BookitAssessment.appointment_id.in_(ids)).all():
        out[aid]["need"] = st
    return out


def add_note(db: Session, prog, w: Who, user_id: str, appointment_id: str, text: str) -> Dict[str, Any]:
    """A person's note on the family, stamped with who and which visit."""
    from app.models.work_models import LeadNote
    from app.services.programs.restland_sheet import _central
    text = (text or "").strip()
    if len(text) < 2:
        raise BookitError("Write the note first.")
    if w.view_only:
        raise BookitError("This login can't add notes.", 403)
    b, owner = appointment(db, prog, w, appointment_id)
    if not b.lead_id:
        raise BookitError("This appointment isn't linked to a family record. Ask management to link it.", 409)
    when = _central(b.booked_time).strftime("%b %-d") if getattr(b, "booked_time", None) else "?"
    n = LeadNote(organization_id=prog.organization_id, lead_id=b.lead_id, author_user_id=user_id,
                 body=("%s (visit %s): %s" % (w.name or w.user_name or "BookIT", when, text))[:4000], kind="note")
    db.add(n)
    db.flush()
    audit(db, prog.organization_id, w, "appointment", appointment_id, "update", "note", None, n.id)
    db.commit()
    return {"ok": True, "note": note_dict(n)}


def note_dict(n) -> Dict[str, Any]:
    return {"id": n.id, "at": n.created_at.isoformat() + "Z" if n.created_at else None, "body": n.body[:1000],
            "by_person": bool(n.author_user_id)}


def notes(db: Session, lead_id: str, limit: int = 10) -> List[Dict[str, Any]]:
    from app.models.work_models import LeadNote
    if not lead_id:
        return []
    return [note_dict(n) for n in db.query(LeadNote).filter(LeadNote.lead_id == lead_id, LeadNote.author_user_id.isnot(None))
            .order_by(LeadNote.created_at.desc()).limit(limit).all()]


def schedule_follow_up(db: Session, prog, w: Who, appointment_id: str, on: str, action: str,
                       assign_to: Optional[str] = None) -> Dict[str, Any]:
    """Put the family on the follow-up list for the appointment's advisor, due
    `on` (a Central date). It is a needs-a-person follow-up: it shows in the
    queue and never messages the family by itself."""
    import json
    from zoneinfo import ZoneInfo
    from app.models.models import BookingLink, Lead
    from app.models.program_models import HandoffSheetRow as R
    from app.services.programs import ai_setter as S
    if w.view_only:
        raise BookitError("This login can't schedule follow-ups.", 403)
    try:
        day = datetime.strptime((on or "").strip(), "%Y-%m-%d")
    except ValueError:
        raise BookitError("Pick the follow-up date.")
    action = (action or "").strip()
    if len(action) < 3:
        raise BookitError("Say what the follow-up is for.")
    b, owner = appointment(db, prog, w, appointment_id)
    lead = db.query(Lead).filter(Lead.id == b.lead_id).first() if b.lead_id else None
    if lead is None:
        raise BookitError("This appointment isn't linked to a family record. Ask management to link it.", 409)
    ct = ZoneInfo("America/Chicago")
    if day.date() < datetime.now(ct).date():
        raise BookitError("Pick today or a later date.")
    conv = S.conversation_for(db, lead)
    if conv.state == "stopped":
        raise BookitError("This family asked us to stop contacting them.")
    upcoming = (db.query(BookingLink.id).filter(BookingLink.lead_id == lead.id, BookingLink.status.in_(("booked", "confirmed")),
                                                BookingLink.booked_time > datetime.utcnow()).first())
    if upcoming is not None:
        raise BookitError("This family has a visit booked ahead. Schedule the follow-up after that visit.")
    due = day.replace(hour=9, tzinfo=ct).astimezone(ZoneInfo("UTC")).replace(tzinfo=None)
    before = (conv.state, conv.next_followup_at.isoformat() if conv.next_followup_at else None)
    conv.state, conv.next_followup_at = "human", due
    conv.handoff_reason = ("Follow-up from the %s visit: %s" % (b.booked_time.strftime("%b %-d") if b.booked_time else "",
                                                               action))[:500]
    conv.owner_changed_at, conv.owner_changed_by = datetime.utcnow(), ("BookIT: %s" % (w.name or w.user_name))[:120]
    S._turn(db, conv, "system", None, action="owner_human", reason=("BookIT follow-up scheduled for %s by %s"
                                                                   % (on, w.name or w.user_name))[:500])
    # the follow-up belongs to the appointment's advisor - never the rotation
    rid = "FU-" + conv.id
    rec = db.query(R).filter(R.organization_id == prog.organization_id, R.row_id == rid).first()
    if rec is None:
        rec = R(organization_id=prog.organization_id, row_id=rid, tab="Follow-Ups", lead_id=lead.id,
                staff_json="{}")
        db.add(rec)
    snap = json.loads(rec.staff_json or "{}")
    who = assign_to or owner
    if who and (not snap.get("assigned") or (assign_to and snap.get("assigned") != assign_to)):
        _may_assign(db, prog, w, who, owner)
        snap["assigned"], rec.assigned_to = who, who
        if assign_to and assign_to != owner:
            from app.services.bookit.core import sheet_edit
            sheet_edit(db, prog.organization_id, w, "Follow-Ups", rid, "assigned", who)   # same road as a handoff
    snap["source_appointment"] = appointment_id
    rec.staff_json = json.dumps(snap)
    audit(db, prog.organization_id, w, "appointment", appointment_id, "update", "follow_up", str(before),
          "%s: %s" % (on, action[:200]))
    if rec.assigned_to and rec.assigned_to != (w.name or ""):
        from app.services.bookit.core import notify
        notify(db, prog.organization_id, rec.assigned_to, "follow_up_assigned", "Follow-up assigned to you",
               body="Due %s: %s" % (on, action[:200]), ref_type="follow_up", ref_id=rid)
    db.commit()
    return {"ok": True, "follow_up_id": rid, "due": on, "assigned": rec.assigned_to}


def _may_assign(db: Session, prog, w: Who, who: str, owner: Optional[str]) -> None:
    """Management may give a follow-up to anyone on the team; an advisor only
    to themselves or to the appointment's advisor."""
    from app.services.bookit.core import team_names
    if w.manager:
        if who not in team_names(db, prog.organization_id) and who != w.name:
            raise BookitError("Assigned advisor: pick someone on the team.")
        return
    if who not in (w.name, owner):
        raise BookitError("Only management can assign a follow-up to someone else.", 403)


def assign_follow_up(db: Session, prog, w: Who, row_id: str, who: Optional[str]) -> str:
    """Point an existing open follow-up at `who` (same permission rule). Returns a plain line."""
    import json
    from app.models.program_models import HandoffSheetRow as R
    from app.services.bookit.core import notify
    if not who:
        return ""
    rec = db.query(R).filter(R.organization_id == prog.organization_id, R.row_id == row_id).first()
    current = (rec.assigned_to if rec else None)
    if current == who:
        return "It's assigned to %s." % who
    try:
        _may_assign(db, prog, w, who, current)
    except BookitError as e:
        return "It stays with %s: %s" % (current or "its advisor", e)
    if rec is None:
        rec = R(organization_id=prog.organization_id, row_id=row_id, tab="Follow-Ups", staff_json="{}")
        db.add(rec)
    snap = json.loads(rec.staff_json or "{}")
    snap["assigned"], rec.assigned_to = who, who
    rec.staff_json = json.dumps(snap)
    from app.services.bookit.core import sheet_edit
    sheet_edit(db, prog.organization_id, w, "Follow-Ups", row_id, "assigned", who)   # same road as a handoff
    audit(db, prog.organization_id, w, "follow_up", row_id, "reassign", "assigned", current, who)
    notify(db, prog.organization_id, who, "follow_up_assigned", "Follow-up assigned to you", ref_type="follow_up", ref_id=row_id)
    return "Now assigned to %s (was %s)." % (who, current or "unassigned")


def schedule_family_follow_up(db: Session, prog, w: Who, lead, on: str, action: str, assign_to: str,
                              ref=None) -> Dict[str, Any]:
    """A needs-a-person follow-up for a family that may have no appointment
    (Dec 6: front-desk walk-ins). Same road as schedule_follow_up: the
    family's one conversation, due 9 AM Central on `on`, on the assigned
    advisor's list; it never messages the family by itself."""
    import json
    from zoneinfo import ZoneInfo
    from app.models.program_models import HandoffSheetRow as R
    from app.services.programs import ai_setter as S
    if w.view_only:
        raise BookitError("This login can't schedule follow-ups.", 403)
    day = datetime.strptime(on, "%Y-%m-%d")
    ct = ZoneInfo("America/Chicago")
    if day.date() < datetime.now(ct).date():
        raise BookitError("Pick today or a later date.")
    _may_assign(db, prog, w, assign_to, None)
    conv = S.conversation_for(db, lead)
    due = day.replace(hour=9, tzinfo=ct).astimezone(ZoneInfo("UTC")).replace(tzinfo=None)
    before = (conv.state, conv.next_followup_at.isoformat() if conv.next_followup_at else None)
    conv.state, conv.next_followup_at = "human", due
    conv.handoff_reason = action[:500]
    conv.owner_changed_at, conv.owner_changed_by = datetime.utcnow(), ("BookIT: %s" % (w.name or w.user_name))[:120]
    S._turn(db, conv, "system", None, action="owner_human",
            reason=("BookIT follow-up scheduled for %s by %s" % (on, w.name or w.user_name))[:500])
    rid = "FU-" + conv.id
    rec = db.query(R).filter(R.organization_id == prog.organization_id, R.row_id == rid).first()
    if rec is None:
        rec = R(organization_id=prog.organization_id, row_id=rid, tab="Follow-Ups", lead_id=lead.id, staff_json="{}")
        db.add(rec)
    snap = json.loads(rec.staff_json or "{}")
    snap["assigned"], rec.assigned_to = assign_to, assign_to
    if ref:
        snap["source_" + ref[0]] = ref[1]
    rec.staff_json = json.dumps(snap)
    audit(db, prog.organization_id, w, "follow_up", rid, "create", "follow_up", str(before), "%s: %s" % (on, action[:200]),
          lead_id=lead.id)
    if assign_to != (w.name or ""):
        from app.services.bookit.core import notify
        notify(db, prog.organization_id, assign_to, "follow_up_assigned", "Follow-up assigned to you",
               body="Due %s: %s" % (on, action[:200]), ref_type="follow_up", ref_id=rid)
    db.flush()
    return {"ok": True, "follow_up_id": rid, "due": on, "assigned": assign_to}
