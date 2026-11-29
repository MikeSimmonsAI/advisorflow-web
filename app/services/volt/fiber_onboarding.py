"""Fiber D2D Sales onboarding hand-off (DEV-9, account-only since DEV-11).

VOLT only recruits. Fiber Sales runs the real onboarding on its own site, so
VOLT never embeds or recreates it. This module records, server-side, when a
signed-in applicant is sent there, and lets VOLT staff mark onboarding as
confirmed BY HAND after checking the Fiber Sales dashboard (no export or API
exists yet). A click never means completion.

Storage: existing `volt_audit_events` rows (entity_type "fiber_onboarding",
entity_id = the application id). Nothing is added to or rewritten on the
applicant, application or project tables.

DEV-11: VOLT no longer has a Fiber application. Any VOLT account (a VoltRep) may
use the link at once. New events are keyed by the account (entity_id
"rep-<serial>"); DEV-9 events keyed by a Fiber application id are still read, so
legacy click history and confirmations are kept and nothing is duplicated. Click count / first / last are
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


def is_fiber(db, app: VoltApplication) -> bool:
    p = db.get(VoltProject, app.project_id)
    return p is not None and p.key == PROJECT_KEY


def rep_key(rep_serial) -> str:
    return "rep-%s" % rep_serial


def _legacy_ids(db, rep_serial) -> List[str]:
    """Ids of this account's DEV-9 Fiber applications (any status)."""
    return [a.id for a in (db.query(VoltApplication).join(VoltProject, VoltProject.id == VoltApplication.project_id)
                           .filter(VoltApplication.rep_serial == rep_serial, VoltProject.key == PROJECT_KEY).all())]


def _ids(db, rep_serial) -> List[str]:
    return [rep_key(rep_serial)] + _legacy_ids(db, rep_serial)


def _events(db, ids: List[str], *actions: str):
    return (db.query(VoltAuditEvent).filter(VoltAuditEvent.entity_type == ENTITY,
                                            VoltAuditEvent.entity_id.in_(ids),
                                            VoltAuditEvent.action.in_(actions)))


def _summary(db, rep_serial) -> Dict[str, Any]:
    ids = _ids(db, rep_serial)
    n, first, last = (_events(db, ids, "link_click")
                      .with_entities(func.count(VoltAuditEvent.id), func.min(VoltAuditEvent.at),
                                     func.max(VoltAuditEvent.at)).one())
    ver = (_events(db, ids, "verified", "unverified")
           .order_by(VoltAuditEvent.at.desc(), VoltAuditEvent.id.desc()).first())
    confirmed = ver is not None and ver.action == "verified"
    return {"click_count": int(n or 0), "first_click_at": C.iso(first), "last_click_at": C.iso(last),
            "link_clicked": bool(n), "destination": DESTINATION_ID,
            "status": "confirmed" if confirmed else "not_confirmed",
            "status_label": "Confirmed by VOLT" if confirmed else "Not confirmed yet",
            "verified_at": C.iso(ver.at) if confirmed else None,
            "verified_by": None, "note": ver.reason if ver is not None else None,
            "updated_at": C.iso(ver.at) if ver is not None else None}


def applicant_state(db, rep: VoltRep) -> Dict[str, Any]:
    """What the ACCOUNT HOLDER sees. No admin identity, no admin note. Always
    available: no application, draft or saved form is needed."""
    s = _summary(db, rep.serial)
    return {"available": True, "url": ONBOARDING_URL, "link_clicked": s["link_clicked"],
            "click_count": s["click_count"], "last_click_at": s["last_click_at"],
            "status": s["status"], "status_label": s["status_label"], "verified_at": s["verified_at"]}


def record_click(db, prog, rep: VoltRep, user: User) -> Dict[str, Any]:
    C.audit(db, prog.organization_id, user, ENTITY, rep_key(rep.serial), "link_click", field="destination",
            new=DESTINATION_ID)
    db.flush()
    return {"url": ONBOARDING_URL, "destination": DESTINATION_ID}


def set_verification(db, prog, admin: User, rep: VoltRep, verified: bool, note: Optional[str]) -> Dict[str, Any]:
    note = (note or "").strip()[:1000] or None
    cur = _summary(db, rep.serial)
    if (cur["status"] == "confirmed") == verified and not note:
        return staff_row(db, rep)
    C.audit(db, prog.organization_id, admin, ENTITY, rep_key(rep.serial), "verified" if verified else "unverified",
            field="status", old=cur["status"], new="confirmed" if verified else "not_confirmed", reason=note)
    db.flush()
    return staff_row(db, rep)


def staff_row(db, rep: VoltRep) -> Dict[str, Any]:
    user = db.get(User, rep.user_id) if rep else None
    s = _summary(db, rep.serial)
    ver = (_events(db, _ids(db, rep.serial), "verified", "unverified")
           .order_by(VoltAuditEvent.at.desc(), VoltAuditEvent.id.desc()).first())
    admin = db.get(User, ver.actor_user_id) if ver is not None and ver.actor_user_id else None
    s["verified_by"] = (admin.full_name or admin.email) if admin is not None else None
    s["last_changed_at"] = s.pop("updated_at")
    s["last_changed_by"] = s["verified_by"]
    legacy = (db.query(VoltApplication).filter(VoltApplication.id.in_(_legacy_ids(db, rep.serial)))
              .order_by(VoltApplication.created_at.asc()).first())
    return dict(s, rep_serial=rep.serial, applicant_id="REP-%s" % rep.serial,
                application_id=legacy.id if legacy else None,       # DEV-9 record, if the person had one
                reference=C.app_ref(legacy) if legacy else None,
                name=("%s %s" % (rep.first_name, rep.last_name)).strip(),
                email=user.email if user else None, phone=rep.phone, city=rep.city, state=rep.state,
                application_status=legacy.status if legacy else None, project=PROJECT_KEY,
                project_name="Fiber D2D Sales",
                applied_at=C.iso(rep.created_at), is_test=bool(rep.is_test))


def tracker(db, org_id: str, include_test: bool = False, q: str = "") -> Dict[str, Any]:
    """Accounts that opened the link, were confirmed, or had a DEV-9 Fiber
    application. One row per account, never per click or per record."""
    serials = set()
    for (eid,) in (db.query(VoltAuditEvent.entity_id).filter(VoltAuditEvent.organization_id == org_id,
                                                              VoltAuditEvent.entity_type == ENTITY).distinct().all()):
        if eid.startswith("rep-") and eid[4:].isdigit():
            serials.add(int(eid[4:]))
    proj = db.query(VoltProject).filter(VoltProject.organization_id == org_id, VoltProject.key == PROJECT_KEY).first()
    if proj is not None:
        serials.update(r for (r,) in db.query(VoltApplication.rep_serial)
                       .filter(VoltApplication.organization_id == org_id, VoltApplication.project_id == proj.id,
                               VoltApplication.status != "draft").all())
    reps = (db.query(VoltRep).filter(VoltRep.organization_id == org_id, VoltRep.serial.in_(serials)).all()
            if serials else [])
    rows = [staff_row(db, r) for r in reps]
    rows.sort(key=lambda r: r["last_click_at"] or r["applied_at"] or "", reverse=True)
    if not include_test:
        rows = [r for r in rows if not r["is_test"]]
    q = (q or "").strip().lower()
    if q:
        rows = [r for r in rows if q in " ".join(str(r.get(k) or "") for k in ("name", "email", "phone", "city", "state")).lower()]
    return {"rows": rows, "totals": {
        "applicants": len(rows), "clicked": sum(1 for r in rows if r["link_clicked"]),
        "not_clicked": sum(1 for r in rows if not r["link_clicked"]),
        "confirmed": sum(1 for r in rows if r["status"] == "confirmed")},
        "notice": "A click only shows the account holder opened the Fiber Sales link. Confirm onboarding by hand "
                  "after checking the Fiber Sales dashboard."}
