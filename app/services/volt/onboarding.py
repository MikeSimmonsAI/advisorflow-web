"""VOLT - Fiber D2D Sales external-onboarding handoff and manual verification.

VOLT only recruits. Fiber Sales runs the real onboarding on its own website,
so VOLT records two separate facts and never conflates them:

* LINK CLICKS - each time a signed-in applicant uses the tracked button, the
  server records it BEFORE the applicant is sent on. A click proves nothing
  about completion.
* VERIFICATION - an authorized VOLT staff member, after checking the Fiber
  Sales dashboard by hand, marks the applicant confirmed (who, when, notes).
  Applicants can never do this, and a click never changes it.

Both are stored as rows in the existing `volt_audit_events` table
(entity_type "fiber_onboarding", entity_id = the application id), so no schema
change is needed and every change is attributable.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.models import User
from app.models.volt_models import VoltApplication, VoltAuditEvent, VoltProject, VoltRep
from app.services.volt import common as C

PROJECT_KEY = "fiber"
ENTITY = "fiber_onboarding"
# The owner's own onboarding link. The tracking parameter (?m=...) must be kept
# exactly as given.
ONBOARDING_URL = "https://www.fibersales.co/apply?m=cmqaavele000104kvocj9aksw"
DESTINATION_ID = "fibersales.co/apply?m=cmqaavele000104kvocj9aksw"

CLICK = "link_click"
VERIFY = "verification"
CONFIRMED = "confirmed"
NOT_CONFIRMED = "not_confirmed"
NOTE_MAX = 1000


def _events(db: Session, app_ids: List[str]) -> Dict[str, List[VoltAuditEvent]]:
    out: Dict[str, List[VoltAuditEvent]] = {a: [] for a in app_ids}
    if not app_ids:
        return out
    rows = (db.query(VoltAuditEvent)
            .filter(VoltAuditEvent.entity_type == ENTITY, VoltAuditEvent.entity_id.in_(app_ids))
            .order_by(VoltAuditEvent.at.asc(), VoltAuditEvent.id.asc()).all())
    for r in rows:
        out[r.entity_id].append(r)
    return out


def _summary(events: List[VoltAuditEvent]) -> Dict[str, Any]:
    clicks = [e for e in events if e.action == CLICK]
    verifications = [e for e in events if e.action == VERIFY]
    last_v = verifications[-1] if verifications else None
    confirmed = last_v is not None and last_v.new_value == CONFIRMED
    return {
        "link_clicked": bool(clicks),
        "click_count": len(clicks),
        "first_click_at": C.iso(clicks[0].at) if clicks else None,
        "last_click_at": C.iso(clicks[-1].at) if clicks else None,
        "destination": (clicks[-1].new_value if clicks else None) or DESTINATION_ID,
        "verification": CONFIRMED if confirmed else NOT_CONFIRMED,
        "verification_label": "Confirmed manually" if confirmed else "Not verified",
        "verified_at": C.iso(last_v.at) if confirmed else None,
        "verified_by_user_id": last_v.actor_user_id if confirmed else None,
        "verification_note": last_v.reason if last_v is not None else None,
    }


def is_fiber(db: Session, app: VoltApplication) -> bool:
    project = db.get(VoltProject, app.project_id)
    return project is not None and project.key == PROJECT_KEY


def state_for(db: Session, app: VoltApplication) -> Dict[str, Any]:
    """Applicant-facing state. Never exposes who verified or staff notes."""
    s = _summary(_events(db, [app.id])[app.id])
    for k in ("verified_by_user_id", "verification_note"):
        s.pop(k, None)
    s["eligible"] = eligible(app)
    return s


def eligible(app: VoltApplication) -> bool:
    """The VOLT application must be saved and submitted, and still open."""
    return app.status not in ("draft", "withdrawn") and app.closed_at is None


def record_click(db: Session, prog, user: User, rep: VoltRep, app: VoltApplication) -> str:
    if not is_fiber(db, app):
        raise HTTPException(status_code=404, detail="There is no onboarding link for this application.")
    if not eligible(app):
        raise HTTPException(status_code=409, detail={
            "message": "Finish and submit your VOLT application first, then continue to Fiber Sales.",
            "code": "application_not_ready"})
    C.audit(db, prog.organization_id, user, ENTITY, app.id, CLICK, new=DESTINATION_ID)
    return ONBOARDING_URL


def set_verification(db: Session, org_id: str, actor: User, app: VoltApplication, status: Any, note: Any) -> Dict[str, Any]:
    status = str(status or "").strip().lower()
    if status not in (CONFIRMED, NOT_CONFIRMED):
        raise HTTPException(status_code=400, detail="Status must be confirmed or not_confirmed.")
    if not is_fiber(db, app):
        raise HTTPException(status_code=404, detail="This is not a Fiber D2D Sales application.")
    note = str(note or "").strip()[:NOTE_MAX] or None
    current = _summary(_events(db, [app.id])[app.id])["verification"]
    if current == status and not note:
        return current_row(db, app)
    C.audit(db, org_id, actor, ENTITY, app.id, VERIFY, field="onboarding_verification",
            old=current, new=status, reason=note)
    db.flush()
    return current_row(db, app)


def current_row(db: Session, app: VoltApplication) -> Dict[str, Any]:
    return _summary(_events(db, [app.id])[app.id])


def tracker(db: Session, org_id: str) -> Dict[str, Any]:
    """Operations tracker: one row per Fiber D2D Sales application."""
    project = (db.query(VoltProject).filter(VoltProject.organization_id == org_id,
                                            VoltProject.key == PROJECT_KEY).first())
    if project is None:
        return {"rows": [], "metrics": {"registered": 0, "clicked": 0, "clicks": 0, "confirmed": 0},
                "destination": DESTINATION_ID}
    apps = (db.query(VoltApplication).filter(VoltApplication.organization_id == org_id,
                                             VoltApplication.project_id == project.id)
            .order_by(VoltApplication.created_at.desc()).all())
    events = _events(db, [a.id for a in apps])
    users: Dict[str, User] = {}
    rows = []
    for a in apps:
        rep = db.get(VoltRep, a.rep_serial)
        if rep is None or rep.archived_at is not None:
            continue
        u = users.get(rep.user_id) or db.get(User, rep.user_id)
        users[rep.user_id] = u
        s = _summary(events[a.id])
        actor = None
        if s["verified_by_user_id"]:
            actor = users.get(s["verified_by_user_id"]) or db.get(User, s["verified_by_user_id"])
            s["verified_by"] = (getattr(actor, "full_name", None) or getattr(actor, "email", None)) if actor else None
        else:
            s["verified_by"] = None
        rows.append({
            "application_id": a.id, "reference": C.app_ref(a), "rep_code": C.rep_code(rep.serial),
            "name": C.display_name(rep), "email": getattr(u, "email", None), "phone": rep.phone,
            "city": rep.city, "state": rep.state, "opportunity": project.short_name or project.name,
            "application_status": a.status, "is_test": bool(rep.is_test),
            "account_created_at": C.iso(rep.created_at), "applied_at": C.iso(a.created_at),
            "submitted_at": C.iso(a.submitted_at), **s})
    return {"rows": rows, "destination": DESTINATION_ID,
            "metrics": {"registered": len(rows),
                        "clicked": sum(1 for r in rows if r["link_clicked"]),
                        "clicks": sum(r["click_count"] for r in rows),
                        "confirmed": sum(1 for r in rows if r["verification"] == CONFIRMED)}}
