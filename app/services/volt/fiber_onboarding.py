"""Fiber D2D Sales onboarding hand-off (DEV-9).

VOLT only recruits. Fiber Sales runs the real onboarding on its own site, so
VOLT never embeds or recreates it. This module records, server-side, when a
signed-in applicant is sent there, and lets VOLT staff mark onboarding as
confirmed BY HAND after checking the Fiber Sales dashboard (no export or API
exists yet). A click never means completion.

Storage: existing `volt_audit_events` rows (entity_type "fiber_onboarding",
entity_id = the application id). Nothing is added to or rewritten on the
applicant, application or project tables. Click count / first / last are
derived from `link_click` events; the status is the latest `verified` /
`unverified` event, with the admin, time and note on that event.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import HTTPException
from sqlalchemy import func

from app.models.models import User
from app.models.volt_models import VoltApplication, VoltAuditEvent, VoltProject, VoltRep
from app.services.volt import common as C

PROJECT_KEY = "fiber"
ENTITY = "fiber_onboarding"
DESTINATION_ID = "fibersales-apply-m-cmqaavele"
# Exact link, tracking parameter included. Never rebuilt or normalised.
ONBOARDING_URL = "https://www.fibersales.co/apply?m=cmqaavele000104kvocj9aksw"
# VOLT is only account capture for Fiber: a saved draft may continue to Fiber
# Sales without finishing the long VOLT application. Only withdrawn is closed.
_BLOCKED = ("withdrawn",)


def is_fiber(db, app: VoltApplication) -> bool:
    p = db.get(VoltProject, app.project_id)
    return p is not None and p.key == PROJECT_KEY


def _events(db, app_id: str, *actions: str):
    return (db.query(VoltAuditEvent).filter(VoltAuditEvent.entity_type == ENTITY,
                                            VoltAuditEvent.entity_id == app_id,
                                            VoltAuditEvent.action.in_(actions)))


def _summary(db, app_id: str) -> Dict[str, Any]:
    n, first, last = (db.query(func.count(VoltAuditEvent.id), func.min(VoltAuditEvent.at), func.max(VoltAuditEvent.at))
                      .filter(VoltAuditEvent.entity_type == ENTITY, VoltAuditEvent.entity_id == app_id,
                              VoltAuditEvent.action == "link_click").one())
    ver = (_events(db, app_id, "verified", "unverified")
           .order_by(VoltAuditEvent.at.desc(), VoltAuditEvent.id.desc()).first())
    confirmed = ver is not None and ver.action == "verified"
    out = {"click_count": int(n or 0), "first_click_at": C.iso(first), "last_click_at": C.iso(last),
           "link_clicked": bool(n), "destination": DESTINATION_ID,
           "status": "confirmed" if confirmed else "not_confirmed",
           "status_label": "Confirmed by VOLT" if confirmed else "Not confirmed yet",
           "verified_at": C.iso(ver.at) if confirmed else None,
           "verified_by": None, "note": ver.reason if ver is not None else None,
           "updated_at": C.iso(ver.at) if ver is not None else None}
    return out


def applicant_state(db, app: VoltApplication) -> Dict[str, Any]:
    """What the APPLICANT sees. No admin identity, no admin note."""
    s = _summary(db, app.id)
    return {"available": app.status not in _BLOCKED, "link_clicked": s["link_clicked"],
            "click_count": s["click_count"], "last_click_at": s["last_click_at"],
            "status": s["status"], "status_label": s["status_label"], "verified_at": s["verified_at"]}


def rep_application(db, rep: VoltRep) -> Optional[VoltApplication]:
    return (db.query(VoltApplication).join(VoltProject, VoltProject.id == VoltApplication.project_id)
            .filter(VoltApplication.rep_serial == rep.serial, VoltProject.key == PROJECT_KEY)
            .order_by(VoltApplication.created_at.asc()).first())


def rep_state(db, rep: VoltRep) -> Dict[str, Any]:
    """Applicant-facing Fiber hand-off state. Works with NO application record:
    the internal record is created only when the link is first used."""
    a = rep_application(db, rep)
    if a is None:
        return {"available": True, "link_clicked": False, "click_count": 0, "last_click_at": None,
                "status": "not_confirmed", "status_label": "Not confirmed yet", "verified_at": None}
    return applicant_state(db, a)


def handoff(db, prog, rep: VoltRep, user: User) -> Dict[str, Any]:
    """Apply / revisit: idempotently ensure the internal tracking record (never
    applicant-facing), record the click server-side, return the exact URL."""
    from app.services.volt import core
    a = rep_application(db, rep) or core.start_application(db, prog, rep, {"project_key": PROJECT_KEY})
    return record_click(db, prog, rep, user, a)


def record_click(db, prog, rep: VoltRep, user: User, app: VoltApplication) -> Dict[str, Any]:
    if app.status in _BLOCKED:
        raise HTTPException(status_code=409, detail={
            "message": "This application was withdrawn.", "code": "application_withdrawn"})
    C.audit(db, prog.organization_id, user, ENTITY, app.id, "link_click", field="destination",
            new=DESTINATION_ID)
    db.flush()
    return {"url": ONBOARDING_URL, "destination": DESTINATION_ID}


def set_verification(db, prog, admin: User, app: VoltApplication, verified: bool, note: Optional[str]) -> Dict[str, Any]:
    note = (note or "").strip()[:1000] or None
    cur = _summary(db, app.id)
    if (cur["status"] == "confirmed") == verified and not note:
        return staff_row(db, app)
    C.audit(db, prog.organization_id, admin, ENTITY, app.id, "verified" if verified else "unverified",
            field="status", old=cur["status"], new="confirmed" if verified else "not_confirmed", reason=note)
    db.flush()
    return staff_row(db, app)


def staff_row(db, app: VoltApplication) -> Dict[str, Any]:
    rep = db.get(VoltRep, app.rep_serial)
    user = db.get(User, rep.user_id) if rep else None
    s = _summary(db, app.id)
    ver = (_events(db, app.id, "verified", "unverified")
           .order_by(VoltAuditEvent.at.desc(), VoltAuditEvent.id.desc()).first())
    admin = db.get(User, ver.actor_user_id) if ver is not None and ver.actor_user_id else None
    s["verified_by"] = (admin.full_name or admin.email) if admin is not None else None
    s["last_changed_at"] = s.pop("updated_at")
    s["last_changed_by"] = s["verified_by"]
    return dict(s, application_id=app.id, reference=C.app_ref(app), rep_serial=app.rep_serial,
                applicant_id="REP-%s" % app.rep_serial,
                name=("%s %s" % (rep.first_name, rep.last_name)).strip() if rep else None,
                email=user.email if user else None, phone=rep.phone if rep else None,
                city=rep.city if rep else None, state=rep.state if rep else None,
                application_status=app.status, project=PROJECT_KEY, project_name="Fiber D2D Sales",
                applied_at=C.iso(app.submitted_at or app.created_at), is_test=bool(rep.is_test) if rep else False)


def tracker(db, org_id: str, include_test: bool = False, q: str = "") -> Dict[str, Any]:
    proj = (db.query(VoltProject).filter(VoltProject.organization_id == org_id, VoltProject.key == PROJECT_KEY).first())
    rows: List[Dict[str, Any]] = []
    if proj is not None:
        apps = (db.query(VoltApplication).filter(VoltApplication.organization_id == org_id,
                                                 VoltApplication.project_id == proj.id,
                                                 VoltApplication.status.notin_(_BLOCKED))
                .order_by(VoltApplication.created_at.desc()).all())
        rows = [staff_row(db, a) for a in apps]
    if not include_test:
        rows = [r for r in rows if not r["is_test"]]
    q = (q or "").strip().lower()
    if q:
        rows = [r for r in rows if q in " ".join(str(r.get(k) or "") for k in ("name", "email", "phone", "city", "state")).lower()]
    return {"rows": rows, "totals": {
        "applicants": len(rows), "clicked": sum(1 for r in rows if r["link_clicked"]),
        "not_clicked": sum(1 for r in rows if not r["link_clicked"]),
        "confirmed": sum(1 for r in rows if r["status"] == "confirmed")},
        "notice": "A click only shows the applicant opened the Fiber Sales link. Confirm onboarding by hand after "
                  "checking the Fiber Sales dashboard."}
