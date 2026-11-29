"""VOLT Applicants workspace and recruiting campaigns (2026-11-28).

Mounted under ops_router (/volt/ops) in volt_router.py, so every route also
passes ops_router's VOLT guard. Each route checks VOLT recruiting staff
access on the server: owner and staff may change things, view-only staff may
read, and ACA-applicant-only logins are refused (they keep their own limited
list). Consumer Leads are a separate workspace and are never read here.
"""
from __future__ import annotations

import uuid
from typing import Any, Dict

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.deps import get_current_user, get_db
from app.limiter import limiter
from app.models.models import User
from app.models.volt_models import VoltCampaign
from app.services.volt import applicants as A
from app.services.volt import campaigns as K
from app.services.volt import common as C

ops_router = APIRouter()
public_router = APIRouter()


def _staff(db, user, org_id, write=False):
    C.require_staff(db, user, org_id, write=write)
    return C.program_for_org(db, org_id)


def _camp(db, org_id, cid) -> VoltCampaign:
    c = db.get(VoltCampaign, cid)
    if c is None or c.organization_id != org_id:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    return c


# ── applicants ──────────────────────────────────────────────────────────────

@ops_router.get("/{org_id}/applicants")
def applicants_list(org_id: str, request: Request, db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)):
    _staff(db, user, org_id)
    return A.listing(db, org_id, dict(request.query_params))


@ops_router.post("/{org_id}/applicants/selection")
def applicants_selection(org_id: str, body: Dict[str, Any] = Body(...), db: Session = Depends(get_db),
                         user: User = Depends(get_current_user)):
    """Count (and list REP IDs of) everyone a filter-based selection covers."""
    _staff(db, user, org_id)
    f = A.clean_filters(body.get("filters") or {})
    snap = A.Snapshot(db, org_id, include_test=bool(f["include_test"]))
    now = C.now()
    hit = [r for r in snap.rows() if A.matches(r, f, now)]
    return {"count": len(hit), "serials": [r["serial"] for r in hit], "filters": f}


@ops_router.post("/{org_id}/applicants/bulk")
def applicants_bulk(org_id: str, body: Dict[str, Any] = Body(...), db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)):
    _staff(db, user, org_id, write=True)
    out = A.bulk(db, org_id, user, body)
    db.commit()
    return out


@ops_router.get("/{org_id}/applicants/{serial}")
def applicant_detail(org_id: str, serial: int, db: Session = Depends(get_db),
                     user: User = Depends(get_current_user)):
    _staff(db, user, org_id)
    return A.detail(db, org_id, serial)


@ops_router.patch("/{org_id}/applicants/{serial}/work")
def applicant_work(org_id: str, serial: int, body: Dict[str, Any] = Body(...), db: Session = Depends(get_db),
                   user: User = Depends(get_current_user)):
    _staff(db, user, org_id, write=True)
    A.set_work(db, org_id, user, serial, body)
    db.commit()
    return A.detail(db, org_id, serial)


@ops_router.post("/{org_id}/applicants/{serial}/notes")
def applicant_note(org_id: str, serial: int, body: Dict[str, Any] = Body(...), db: Session = Depends(get_db),
                   user: User = Depends(get_current_user)):
    _staff(db, user, org_id, write=True)
    A.add_note(db, org_id, user, serial, str(body.get("body") or ""))
    db.commit()
    return A.detail(db, org_id, serial)


@ops_router.post("/{org_id}/applicants/{serial}/applications/{app_id}/outcome")
def applicant_outcome(org_id: str, serial: int, app_id: str, body: Dict[str, Any] = Body(...),
                      db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _staff(db, user, org_id, write=True)
    A.record_outcome(db, org_id, user, serial, app_id, body)
    K.sweep_goals(db, org_id)
    db.commit()
    return A.detail(db, org_id, serial)


@ops_router.post("/{org_id}/applicants/{serial}/applications/{app_id}/onboarding")
def applicant_onboarding(org_id: str, serial: int, app_id: str, body: Dict[str, Any] = Body(...),
                         db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _staff(db, user, org_id, write=True)
    A.onboarding_task(db, org_id, user, serial, app_id, body)
    K.sweep_goals(db, org_id)
    db.commit()
    return A.detail(db, org_id, serial)


@ops_router.post("/{org_id}/applicants/{serial}/applications/{app_id}/start")
def applicant_start(org_id: str, serial: int, app_id: str, body: Dict[str, Any] = Body(default={}),
                    db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _staff(db, user, org_id, write=True)
    A.mark_started(db, org_id, user, serial, app_id, (body or {}).get("reason"))
    K.sweep_goals(db, org_id)
    db.commit()
    return A.detail(db, org_id, serial)


@ops_router.post("/{org_id}/applicants/{serial}/email-preference")
def applicant_email_pref(org_id: str, serial: int, body: Dict[str, Any] = Body(...), db: Session = Depends(get_db),
                         user: User = Depends(get_current_user)):
    _staff(db, user, org_id, write=True)
    A._rep(db, org_id, serial)
    if body.get("opt_out"):
        K.opt_out(db, org_id, serial, "staff", user)
    else:
        K.opt_in(db, org_id, serial, user)
    db.commit()
    return A.detail(db, org_id, serial)


@ops_router.post("/{org_id}/applicants/{serial}/email")
def applicant_email(org_id: str, serial: int, body: Dict[str, Any] = Body(...), db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)):
    """One email from staff to this person, sent from the VOLT support mailbox."""
    from app.services.volt import mail
    prog = _staff(db, user, org_id, write=True)
    rep = A._rep(db, org_id, serial)
    row = A.Snapshot(db, org_id, include_test=True, include_archived=True).person_row(rep)
    ch = A.channels(row)["email"]
    if not ch["available"]:
        raise HTTPException(status_code=409, detail=ch["reason"])
    subject = str(body.get("subject") or "").strip()[:200]
    text = str(body.get("text") or "").strip()[:10000]
    if not subject or not text:
        raise HTTPException(status_code=422, detail="Write a subject and a message.")
    key = "staff:%s" % (str(body.get("idempotency_key") or "")[:60] or uuid.uuid4())
    html = K.to_html(db, prog, org_id, rep.serial, subject, text)
    e = mail.queue(db, prog, kind="staff_email", key=key, to=row["email"], subject=subject, html=html,
                   rep_serial=rep.serial, is_test=rep.is_test)
    C.audit(db, org_id, user, "rep", rep.serial, "staff_email", new=subject)
    db.commit()
    if e is not None and e.state == "queued":
        mail.deliver(db, e)
    return {"state": e.state if e else None, "error": e.last_error if e else "No email on file",
            "person": A.detail(db, org_id, serial)}


# ── campaigns ───────────────────────────────────────────────────────────────

@ops_router.get("/{org_id}/campaigns")
def campaigns_list(org_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _staff(db, user, org_id)
    rows = (db.query(VoltCampaign).filter(VoltCampaign.organization_id == org_id)
            .order_by(VoltCampaign.created_at.desc()).limit(200).all())
    return {"items": [K.campaign_dict(db, c) for c in rows],
            "purposes": [{"key": k, "label": v["label"], "steps": v["steps"],
                          "eligible": [A.STAGE_LABEL.get(s, "Missed interview") for s in v["eligible"]]}
                         for k, v in K.PURPOSES.items()],
            "fields": list(K.TEMPLATE_FIELDS), "default_window": K.DEFAULT_WINDOW,
            "channels": [{"key": "email", "label": "Email", "available": True},
                         {"key": "text", "label": "Text message", "available": False,
                          "reason": "VOLT has no text-message sender set up."}]}


@ops_router.post("/{org_id}/campaigns")
def campaign_create(org_id: str, body: Dict[str, Any] = Body(...), db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)):
    _staff(db, user, org_id, write=True)
    c = K.save_draft(db, org_id, user, body)
    db.commit()
    return K.preview(db, c)


@ops_router.get("/{org_id}/campaigns/{cid}")
def campaign_get(org_id: str, cid: str, serial: int = 0, db: Session = Depends(get_db),
                 user: User = Depends(get_current_user)):
    _staff(db, user, org_id)
    c = _camp(db, org_id, cid)
    out = K.preview(db, c, serial or None) if c.status == "draft" else {"campaign": K.campaign_dict(db, c)}
    out["recipients"] = K.recipients(db, c)
    return out


@ops_router.patch("/{org_id}/campaigns/{cid}")
def campaign_update(org_id: str, cid: str, body: Dict[str, Any] = Body(...), db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)):
    _staff(db, user, org_id, write=True)
    c = K.save_draft(db, org_id, user, body, _camp(db, org_id, cid))
    db.commit()
    return K.preview(db, c)


@ops_router.post("/{org_id}/campaigns/{cid}/launch")
def campaign_launch(org_id: str, cid: str, body: Dict[str, Any] = Body(...), db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)):
    _staff(db, user, org_id, write=True)
    c = _camp(db, org_id, cid)
    out = K.launch(db, org_id, user, c, body)
    db.commit()
    return out


@ops_router.post("/{org_id}/campaigns/{cid}/status")
def campaign_status(org_id: str, cid: str, body: Dict[str, Any] = Body(...), db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)):
    _staff(db, user, org_id, write=True)
    c = _camp(db, org_id, cid)
    K.set_status(db, org_id, user, c, str(body.get("status") or ""))
    db.commit()
    return {"campaign": K.campaign_dict(db, c), "recipients": K.recipients(db, c)}


@ops_router.post("/{org_id}/campaigns/{cid}/retry")
def campaign_retry(org_id: str, cid: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _staff(db, user, org_id, write=True)
    c = _camp(db, org_id, cid)
    n = K.retry_failed(db, org_id, user, c)
    db.commit()
    return {"requeued": n, "campaign": K.campaign_dict(db, c)}


@ops_router.post("/{org_id}/campaigns/{cid}/recipients/{serial}/resume")
def campaign_resume(org_id: str, cid: str, serial: int, db: Session = Depends(get_db),
                    user: User = Depends(get_current_user)):
    _staff(db, user, org_id, write=True)
    c = _camp(db, org_id, cid)
    K.resume_recipient(db, org_id, user, c, serial)
    db.commit()
    return {"campaign": K.campaign_dict(db, c), "recipients": K.recipients(db, c)}


# ── public: unsubscribe page (a button press, so link scanners can't opt anyone out) ──

def _optout_target(db, slug, token):
    from app.models.volt_models import VoltProgram
    prog = db.query(VoltProgram).filter(VoltProgram.slug == slug).first()
    serial = K.read_optout_token(prog.organization_id, token) if prog else None
    if serial is None:
        raise HTTPException(status_code=404, detail="This unsubscribe link isn't valid.")
    return prog, serial


@public_router.get("/{slug}/optout")
@limiter.limit("30/minute")
def optout_state(request: Request, slug: str, t: str = "", db: Session = Depends(get_db)):
    from app.models.volt_models import VoltContactPreference
    prog, serial = _optout_target(db, slug, t)
    p = db.get(VoltContactPreference, (prog.organization_id, serial))
    return {"opted_out": bool(p and p.email_opt_out_at), "rep_id": C.rep_code(serial)}


@public_router.post("/{slug}/optout")
@limiter.limit("10/minute")
def optout_apply(request: Request, slug: str, body: Dict[str, Any] = Body(...), db: Session = Depends(get_db)):
    prog, serial = _optout_target(db, slug, str(body.get("t") or ""))
    K.opt_out(db, prog.organization_id, serial, "link")
    db.commit()
    return {"opted_out": True}
