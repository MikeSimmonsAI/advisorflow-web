"""/restland-bookit - Restland BookIT (owner directive v2.0, Nov 25 2026).

Every route: a signed-in tenant user (require_tenant_user) -> the Restland
program of their workspace -> core.who() decides manager / advisor from the
session -> every record is checked against that before it is read or
written. Responses are no-store. See docs/restland-bookit/permissions.md.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.deps import get_db, require_tenant_user
from app.models.models import User
from app.routers.program_router import _program, _sees_program
from app.services.bookit import (alerts, assessment, availability, core, insights, interactions, network, quick, sales,
                                  workflow)
from app.services.programs import restland_sheet as RS
from app.services.programs import team_board as TB

def _view_only_guard(request: Request, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    """The owner's test login reads everything its advisor would, and changes
    nothing (FSA Coach questions excepted - they change no record)."""
    if request.method in ("GET", "HEAD", "OPTIONS") or request.url.path.rstrip("/").endswith("/coach"):
        return
    # A supervisor's one write (owner, Dec 5): moving an appointment to someone
    # else on the booking team. The service re-checks who may move what.
    if request.method == "POST" and request.url.path.rstrip("/").endswith("/reassign") and \
            core.supervisor_code(db, user):
        return
    if core.is_view_only(db, user):
        if core.supervisor_code(db, user):
            raise HTTPException(status_code=403, detail="Supervisors can see everything and move appointments "
                                                        "(Hand off). Other changes are made by the advisor.")
        if core.is_demo(db, user):
            raise HTTPException(status_code=403, detail="Saving is turned off on this account. Nothing was changed.")
        raise HTTPException(status_code=403, detail="This is the test login - it shows the advisor's side but can't change anything.")


router = APIRouter(prefix="/restland-bookit", tags=["restland-bookit"], dependencies=[Depends(_view_only_guard)])


class Body(BaseModel):
    data: Dict[str, Any] = {}


def _nostore(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store, private"
    response.headers["Pragma"] = "no-cache"


def _ctx(db: Session, user: User):
    try:
        prog = _program(db, user, managers_only=False)
        w = core.who(db, prog, user, _sees_program(db, user, prog.organization_id))
    except core.BookitError as e:
        raise HTTPException(status_code=e.status, detail=str(e))
    return prog, w


def _run(db: Session, fn, *a, **k):
    try:
        out = fn(*a, **k)
        db.commit()
        return out
    except (core.BookitError, TB.BoardError) as e:
        db.rollback()
        raise HTTPException(status_code=getattr(e, "status", 400), detail=str(e))


def _admin(w) -> None:
    """Owner/management settings - not supervisors (who read everything else)."""
    if not w.admin:
        raise HTTPException(status_code=403, detail="Management only.")


def _mgr(w) -> None:
    if not w.manager:
        raise HTTPException(status_code=403, detail="Management only.")


# ── who am I ────────────────────────────────────────────────────────────────

@router.get("/me")
def me(response: Response, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    _nostore(response)
    prog, w = _ctx(db, user)
    cats = sales.categories(db, prog.organization_id)
    db.commit()
    from app.services.bookit import system_contact as _SC
    return {"me": w.as_dict(), "live_for_team": core.is_live(prog),
            "system_contacts": _SC.is_on(prog),          # Dec 6: advisors don't contact families on their own
            "sheet_off": RS.app_only(prog),
            "practice": _practice_mod.active(),
            "team": core.team_names(db, prog.organization_id) if w.manager else None,
            "choices": {"outcomes": list(workflow.OUTCOMES), "sold": list(RS.SOLD_CHOICES),
                        "what_happened": list(RS.WHAT_HAPPENED), "times": list(RS.TIME_CHOICES),
                        "how": list(RS.HOW_PICK), "categories": cats,
                        "sales_dispositions": ["closed_sale", "no_sale", "pending_decision", "follow_up_needed"],
                        "pta": ["not_reviewed", "pending", "completed", "needs_update"],
                        "ppg": ["not_provided", "provided", "reviewed"],
                        "evo6": ["not_started", "partial", "complete", "declined"],
                        "noshow_reasons": list(workflow.NOSHOW_REASONS),
                        "contact_attempts": list(workflow.CONTACT_ATTEMPTS),
                        "cancel_reasons": list(workflow.CANCEL_REASONS),
                        "reschedule_reasons": list(workflow.RESCHEDULE_REASONS),
                        "add_status": ["intake", "review", "contact", "assist", "waiting_family", "resolved"],
                        "service_status": ["new", "assigned", "in_progress", "waiting_info", "resolved", "closed"]}}


# ── My Day, work lists ──────────────────────────────────────────────────────

@router.get("/my-day")
def my_day(response: Response, person: Optional[str] = None, db: Session = Depends(get_db),
           user: User = Depends(require_tenant_user)):
    _nostore(response)
    prog, w = _ctx(db, user)
    return insights.my_day(db, prog, w, person)


@router.get("/work")
def work(response: Response, person: Optional[str] = None, db: Session = Depends(get_db),
         user: User = Depends(require_tenant_user)):
    _nostore(response)
    prog, w = _ctx(db, user)
    return TB.work(db, prog, person=person if w.manager else w.name)


@router.get("/appointments-set")
def appointments_set(response: Response, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    """Appointments set - today, 7, 30, 45, 60 days and all time, cancelled ones
    included - with what became of them (owner, Nov 27). The same numbers as
    Performance; the whole team's, so managers only."""
    from app.services.programs import sci_analytics as SA
    _nostore(response)
    prog, w = _ctx(db, user)
    if not w.manager:
        raise HTTPException(status_code=403, detail="Team totals are for managers.")
    return {"spans": SA.appointments_set(SA.ledger(db, prog.organization_id), {})}


def _board_who(w):
    return {"manager": w.manager, "name": w.name}


@router.patch("/appointments/{row_id}")
def edit_appointment(row_id: str, body: Body, db: Session = Depends(get_db),
                     user: User = Depends(require_tenant_user)):
    prog, w = _ctx(db, user)
    return _run(db, TB.save, db, prog, _board_who(w), user.id, RS.APPOINTMENTS, row_id, body.data)


@router.get("/follow-ups/cards")
def follow_up_cards(response: Response, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    """Queue details in one batch (Dec 6 case file)."""
    _nostore(response)
    prog, w = _ctx(db, user)
    return interactions.follow_up_cards(db, prog, w)


@router.get("/interaction-options")
def interaction_options(user: User = Depends(require_tenant_user)):
    return interactions.options()


@router.get("/interactions/official-pending")
def interactions_official(response: Response, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    _nostore(response)
    prog, w = _ctx(db, user)
    try:
        return {"pending": interactions.official_pending(db, prog, w)}
    except core.BookitError as e:
        raise HTTPException(status_code=e.status, detail=str(e))


@router.post("/interactions/{rec_id}/official-confirm")
def interactions_official_confirm(rec_id: str, body: Optional[Body] = None, db: Session = Depends(get_db),
                                  user: User = Depends(require_tenant_user)):
    prog, w = _ctx(db, user)
    d = (body.data or {}) if body else {}
    try:
        return interactions.official_confirm(db, prog, w, rec_id, d.get("version"), d.get("ref"))
    except core.BookitError as e:
        raise HTTPException(status_code=e.status, detail=str(e))


@router.get("/interactions/{kind}/{target_id}")
def interaction_records(kind: str, target_id: str, response: Response, db: Session = Depends(get_db),
                        user: User = Depends(require_tenant_user)):
    _nostore(response)
    prog, w = _ctx(db, user)
    try:
        return interactions.records(db, prog, w, kind, target_id)
    except core.BookitError as e:
        raise HTTPException(status_code=e.status, detail=str(e))


@router.post("/interactions/{kind}/{target_id}")
def interaction_save(kind: str, target_id: str, body: Body, db: Session = Depends(get_db),
                     user: User = Depends(require_tenant_user)):
    """Save draft, or Save update & submit to system (`submit: true`)."""
    prog, w = _ctx(db, user)
    try:
        return interactions.save(db, prog, w, user.id, kind, target_id, body.data or {})
    except core.BookitError as e:
        raise HTTPException(status_code=e.status, detail=str(e))


@router.post("/families/{lead_id}/mail")
def family_mail(lead_id: str, body: Body, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    """Planning guide mailing: request (advisor) / queue, mailed, block, cancel (management)."""
    prog, w = _ctx(db, user)
    try:
        core.require_family(db, prog, w, lead_id)
        out = workflow.mail_request(db, prog.organization_id, w, lead_id, body.data or {})
        db.commit()
        return out
    except core.BookitError as e:
        db.rollback()
        raise HTTPException(status_code=e.status, detail=str(e))


@router.post("/follow-ups/{row_id}/urgency")
def follow_up_urgency(row_id: str, body: Body, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    """Set or clear a follow-up's urgency (high / normal / low / not set). Audited."""
    prog, w = _ctx(db, user)
    try:
        return interactions.set_urgency(db, prog, w, row_id, (body.data or {}).get("level"))
    except core.BookitError as e:
        raise HTTPException(status_code=e.status, detail=str(e))


@router.patch("/follow-ups/{row_id}")
def edit_follow_up(row_id: str, body: Body, db: Session = Depends(get_db),
                   user: User = Depends(require_tenant_user)):
    prog, w = _ctx(db, user)
    return _run(db, TB.save, db, prog, _board_who(w), user.id, RS.FOLLOW_UPS, row_id, body.data)


@router.post("/follow-ups/{row_id}/message")
def follow_up_message(row_id: str, body: Body, db: Session = Depends(get_db),
                      user: User = Depends(require_tenant_user)):
    """Dec 6: the advisor writes what the family should hear; the system writes
    the message from it and sends it. Advisors never send to families."""
    from app.services.bookit import system_contact as SC
    prog, w = _ctx(db, user)
    try:
        out = SC.advisor_note(db, prog, w.name, w.manager, row_id, (body.data or {}).get("note", ""))
    except core.BookitError as e:
        raise HTTPException(status_code=e.status, detail=str(e))
    core.audit(db, prog.organization_id, w, "follow_up", row_id, "update", "family_note", None, "sent to the system")
    db.commit()
    return out


@router.get("/appointments/quick")
def appointment_quick(response: Response, ids: str = "", db: Session = Depends(get_db),
                      user: User = Depends(require_tenant_user)):
    """Row indicators for the worklist in one call (6 Block progress, sales, needs)."""
    _nostore(response)
    prog, w = _ctx(db, user)
    return quick.indicators(db, prog, w, [x for x in ids.split(",") if x])


@router.post("/appointments/{row_id}/note")
def appointment_note(row_id: str, body: Body, db: Session = Depends(get_db),
                     user: User = Depends(require_tenant_user)):
    prog, w = _ctx(db, user)
    try:
        return quick.add_note(db, prog, w, user.id, row_id, (body.data or {}).get("note", ""))
    except core.BookitError as e:
        raise HTTPException(status_code=e.status, detail=str(e))


@router.post("/appointments/{row_id}/follow-up")
def appointment_follow_up(row_id: str, body: Body, db: Session = Depends(get_db),
                          user: User = Depends(require_tenant_user)):
    prog, w = _ctx(db, user)
    d = body.data or {}
    try:
        return quick.schedule_follow_up(db, prog, w, row_id, d.get("on", ""), d.get("action", ""))
    except core.BookitError as e:
        raise HTTPException(status_code=e.status, detail=str(e))


@router.get("/appointments/{row_id}")
def appointment_detail(row_id: str, response: Response, db: Session = Depends(get_db),
                       user: User = Depends(require_tenant_user)):
    _nostore(response)
    prog, w = _ctx(db, user)
    try:
        b, owner = workflow.appointment(db, prog, w, row_id)
    except core.BookitError as e:
        raise HTTPException(status_code=e.status, detail=str(e))
    org = prog.organization_id
    from app.models.bookit_models import BookitDisposition, BookitPaperwork, BookitSale, BookitSaleLine
    row = next((a for a in TB.work(db, prog, person=None if w.manager else w.name)["appointments"]
                if a["id"] == row_id), None)
    d = db.query(BookitDisposition).filter_by(organization_id=org, appointment_id=row_id).first()
    p = db.query(BookitPaperwork).filter_by(organization_id=org, lead_id=b.lead_id).first()
    ss = db.query(BookitSale).filter(BookitSale.organization_id == org, BookitSale.appointment_id == row_id).all()
    import json as _json
    from app.models.program_models import HandoffSheetRow as _R
    _rec = db.query(_R).filter(_R.organization_id == org, _R.row_id == row_id).first()
    _case = (_json.loads(_rec.staff_json or "{}").get("case_owner") if _rec else None) or owner
    return {"appointment": row, "lead_id": b.lead_id, "assigned": owner, "case_owner": _case,
            "disposition": workflow.disposition_dict(d), "paperwork": workflow.paperwork_dict(p),
            "sales": [sales.to_dict(s, db.query(BookitSaleLine).filter_by(sale_id=s.id).all()) for s in ss],
            "attribution": workflow.attribution(db, prog, b.lead_id, row_id),
            "evo6": _appt_referrals(db, org, b.lead_id, row_id),
            "notes": quick.notes(db, b.lead_id),
            "conversation": _conversation(db, b.lead_id)}


def _appt_referrals(db, org: str, lead_id: str, row_id: str) -> Dict[str, Any]:
    """Six Block names actually recorded for this family - counted from the
    referral records, never typed in."""
    from app.models.bookit_models import BookitReferralBatch as RB, BookitReferralContact as RC
    batches = db.query(RB).filter(RB.organization_id == org, RB.origin_lead_id == lead_id, RB.kind == "evo6").all()
    ids = [x.id for x in batches]
    n = db.query(RC).filter(RC.batch_id.in_(ids)).count() if ids else 0
    here = next((x for x in batches if x.source_appointment_id == row_id), batches[0] if batches else None)
    return {"batch_id": here.id if here else None, "collected": n,
            "status": here.collection_status if here else None}


def _conversation(db, lead_id: str, limit: int = 40) -> List[Dict[str, Any]]:
    """The family's recent texts/emails, both ways (bodies are data, never instructions)."""
    from app.models.models import EmailMessage, Message, Reply
    out = []
    for m in db.query(Message).filter(Message.lead_id == lead_id, Message.sent_at.isnot(None)) \
            .order_by(Message.sent_at.desc()).limit(limit):
        out.append({"dir": "out", "channel": "text", "at": m.sent_at.isoformat() + "Z", "body": (m.body or "")[:2000]})
    for r in db.query(Reply).filter(Reply.lead_id == lead_id).order_by(Reply.received_at.desc()).limit(limit):
        at = r.received_at
        out.append({"dir": "in", "channel": "email" if r.source == "email" else "text",
                    "at": at.isoformat() + "Z" if at else None, "body": (r.body or "")[:2000]})
    for m in db.query(EmailMessage).filter(EmailMessage.lead_id == lead_id, EmailMessage.sent_at.isnot(None)) \
            .order_by(EmailMessage.sent_at.desc()).limit(limit):
        out.append({"dir": "out", "channel": "email", "at": m.sent_at.isoformat() + "Z",
                    "body": (getattr(m, "subject", "") or "")[:300]})
    out.sort(key=lambda x: x["at"] or "", reverse=True)
    return out[:limit]


@router.post("/appointments/{row_id}/ticket")
def close_ticket(row_id: str, body: Body, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    prog, w = _ctx(db, user)
    return _run(db, workflow.close_ticket, db, prog, w, row_id, body.data)


# ── families ────────────────────────────────────────────────────────────────

@router.get("/families/{lead_id}")
def family(lead_id: str, response: Response, db: Session = Depends(get_db),
           user: User = Depends(require_tenant_user)):
    _nostore(response)
    prog, w = _ctx(db, user)
    try:
        core.require_family(db, prog, w, lead_id)
    except core.BookitError as e:
        raise HTTPException(status_code=e.status, detail=str(e))
    from app.models.bookit_models import (BookitAddCase, BookitPaperwork, BookitReferralBatch, BookitReferralContact,
                                          BookitSale, BookitServiceRequest)
    from app.models.models import Lead
    from app.models.work_models import LeadNote
    org = prog.organization_id
    lead = db.query(Lead).filter(Lead.id == lead_id).first()
    data = TB.work(db, prog, person=None if w.manager else w.name)
    notes = (db.query(LeadNote).filter(LeadNote.lead_id == lead_id).order_by(LeadNote.created_at.desc()).limit(60).all())
    return {
        "family": {"id": lead.id, "first_name": lead.first_name, "last_name": lead.last_name, "phone": lead.phone,
                   "email": lead.email, "street": lead.street_address, "city": lead.city, "state": lead.state,
                   "zip": lead.zip_code, "source": lead.source, "status": lead.status,
                   "allow_sms": getattr(lead, "allow_sms", None), "allow_email": getattr(lead, "allow_email", None)},
        "appointments": [a for a in data["appointments"] if a.get("lead_id") == lead_id],
        "follow_ups": [f for f in data["follow_ups"] if f.get("lead_id") == lead_id],
        "paperwork": workflow.paperwork_dict(db.query(BookitPaperwork).filter_by(organization_id=org,
                                                                                lead_id=lead_id).first()),
        "sales": [sales.to_dict(s) for s in db.query(BookitSale).filter_by(organization_id=org, lead_id=lead_id)
                  if w.sees(s.closing_advisor, s.assigned_advisor)],
        "evo6": [network.batch_dict(db, w, b) for b in db.query(BookitReferralBatch).filter_by(
            organization_id=org, origin_lead_id=lead_id)],
        "named_in": [{"batch_id": c.batch_id, "relationship": c.relationship} for c in
                     db.query(BookitReferralContact).filter_by(organization_id=org, lead_id=lead_id)],
        "add_cases": [network.case_dict(c) for c in db.query(BookitAddCase).filter_by(
            organization_id=org, contact_lead_id=lead_id) if w.sees(c.assigned_advisor)],
        "service_requests": [workflow.sr_dict(r) for r in db.query(BookitServiceRequest).filter_by(
            organization_id=org, lead_id=lead_id) if w.sees(r.assigned_to)],
        "conversation": _conversation(db, lead_id),
        "timeline": [{"at": n.created_at.isoformat() + "Z" if n.created_at else None, "body": n.body[:1000],
                      "by_person": bool(n.author_user_id)} for n in notes],
    }


@router.get("/families/{lead_id}/activity")
def family_activity(lead_id: str, response: Response, limit: int = 50, before: Optional[str] = None,
                    db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    """The family's activity, newest first, paginated (Dec 6 timestamps)."""
    from app.services.bookit import activity
    _nostore(response)
    prog, w = _ctx(db, user)
    try:
        core.require_family(db, prog, w, lead_id)
    except core.BookitError as e:
        raise HTTPException(status_code=e.status, detail=str(e))
    return activity.family(db, prog, w, lead_id, limit=limit, before=before)


@router.patch("/families/{lead_id}/paperwork")
def family_paperwork(lead_id: str, body: Body, db: Session = Depends(get_db),
                     user: User = Depends(require_tenant_user)):
    prog, w = _ctx(db, user)

    def go():
        core.require_family(db, prog, w, lead_id)
        return workflow.set_paperwork(db, prog.organization_id, w, lead_id, body.data)
    return _run(db, go)


# ── sales ───────────────────────────────────────────────────────────────────

@router.get("/sales")
def list_sales(response: Response, status: Optional[str] = None, db: Session = Depends(get_db),
               user: User = Depends(require_tenant_user)):
    _nostore(response)
    prog, w = _ctx(db, user)
    return {"sales": [sales.to_dict(s) for s in sales.visible(db, prog.organization_id, w, status)]}


@router.post("/sales")
def record_sale(body: Body, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    """Body.data: idempotency_key, appointment_id or lead_id, status, lines[], contract_discount,
    adjustment, contract_ref, sale_date, notes. Attribution is decided by the server."""
    prog, w = _ctx(db, user)

    def go():
        appt, lead_id = body.data.get("appointment_id"), body.data.get("lead_id")
        if appt:
            b, _owner = workflow.appointment(db, prog, w, appt)
            lead_id = b.lead_id
        elif lead_id:
            core.require_family(db, prog, w, lead_id)
        else:
            raise core.BookitError("Pick the appointment or family this sale belongs to.")
        att = workflow.attribution(db, prog, lead_id, appt)
        if body.data.get("follow_up_id"):
            att["follow_up_id"] = body.data["follow_up_id"]
        return sales.record(db, prog.organization_id, w, body.data, att)
    return _run(db, go)


@router.patch("/sales/{sale_id}")
def correct_sale(sale_id: str, body: Body, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    prog, w = _ctx(db, user)
    return _run(db, sales.correct, db, prog.organization_id, w, sale_id, body.data)


@router.put("/categories")
def set_categories(body: Body, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    prog, w = _ctx(db, user)
    _mgr(w)
    from app.models.bookit_models import BookitCategory
    names = [str(n).strip()[:120] for n in (body.data.get("categories") or []) if str(n).strip()]
    if not names:
        raise HTTPException(status_code=400, detail="Give at least one category.")
    org = prog.organization_id
    have = {c.name: c for c in db.query(BookitCategory).filter_by(organization_id=org)}
    for c in have.values():
        c.active = c.name in names                      # never deleted: old sales keep their category
    for i, n in enumerate(names):
        if n in have:
            have[n].position = i
        else:
            db.add(BookitCategory(organization_id=org, name=n, position=i))
    db.commit()
    return {"categories": sales.categories(db, org)}


# ── File Review 6 Block / family networks ───────────────────────────────────────────

@router.get("/networks")
def list_networks(response: Response, kind: Optional[str] = None, db: Session = Depends(get_db),
                  user: User = Depends(require_tenant_user)):
    _nostore(response)
    prog, w = _ctx(db, user)
    return {"networks": network.batches(db, prog, w, kind)}


@router.post("/networks")
def create_network(body: Body, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    prog, w = _ctx(db, user)
    return _run(db, network.create_batch, db, prog, w, body.data)


@router.get("/networks/reviews")
def network_reviews(response: Response, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    """Completed file reviews in scope, each with its network if one exists."""
    _nostore(response)
    prog, w = _ctx(db, user)
    try:
        return network.reviews(db, prog, w)
    except core.BookitError as e:
        raise HTTPException(status_code=e.status, detail=str(e))


@router.get("/networks/{batch_id}")
def get_network(batch_id: str, response: Response, db: Session = Depends(get_db),
                user: User = Depends(require_tenant_user)):
    _nostore(response)
    prog, w = _ctx(db, user)
    try:
        return network.batch_dict(db, w, network._batch(db, prog, w, batch_id))
    except core.BookitError as e:
        raise HTTPException(status_code=e.status, detail=str(e))


@router.patch("/networks/{batch_id}")
def edit_network(batch_id: str, body: Body, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    prog, w = _ctx(db, user)
    return _run(db, network.set_batch, db, prog, w, batch_id, body.data)


@router.post("/networks/{batch_id}/contacts")
def add_contact(batch_id: str, body: Body, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    prog, w = _ctx(db, user)
    return _run(db, network.save_contact, db, prog, w, batch_id, body.data)


@router.patch("/networks/{batch_id}/contacts/{contact_id}")
def edit_contact(batch_id: str, contact_id: str, body: Body, db: Session = Depends(get_db),
                 user: User = Depends(require_tenant_user)):
    prog, w = _ctx(db, user)
    return _run(db, network.save_contact, db, prog, w, batch_id, body.data, contact_id)


@router.post("/contacts/{contact_id}/enrollment")
def enrollment(contact_id: str, body: Body, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    """action: request | approve (management) | pause | stop."""
    prog, w = _ctx(db, user)
    return _run(db, network.enroll, db, prog, w, contact_id, body.data.get("action") or "", body.data.get("reason"))


# ── At-Need 6 Blocks ───────────────────────────────────────────────────────────────

@router.get("/add-leads")
def list_cases(response: Response, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    _nostore(response)
    prog, w = _ctx(db, user)
    return {"cases": network.cases(db, prog, w)}


@router.post("/add-leads")
def create_case(body: Body, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    prog, w = _ctx(db, user)
    return _run(db, network.create_case, db, prog, w, body.data)


@router.patch("/add-leads/{case_id}")
def update_case(case_id: str, body: Body, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    prog, w = _ctx(db, user)
    return _run(db, network.update_case, db, prog, w, case_id, body.data)


# ── service requests ────────────────────────────────────────────────────────

@router.get("/service-requests")
def list_requests(response: Response, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    _nostore(response)
    prog, w = _ctx(db, user)
    from app.models.bookit_models import BookitServiceRequest as S
    q = db.query(S).filter(S.organization_id == prog.organization_id)
    from app.services.bookit import practice as _pr
    q = _pr.scope(q, S.lead_id, db, prog.organization_id)
    if not w.manager:
        q = q.filter(S.assigned_to == (w.name or "-"))
    return {"requests": [workflow.sr_dict(r) for r in q.order_by(S.received_at.desc()).limit(500)]}


@router.post("/service-requests")
def create_request(body: Body, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    prog, w = _ctx(db, user)
    return _run(db, workflow.save_service_request, db, prog, w, body.data)


@router.patch("/service-requests/{rid}")
def update_request(rid: str, body: Body, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    prog, w = _ctx(db, user)
    return _run(db, workflow.save_service_request, db, prog, w, body.data, rid)


# ── notifications ───────────────────────────────────────────────────────────

@router.get("/notifications")
def list_notifications(response: Response, unread: bool = False, db: Session = Depends(get_db),
                       user: User = Depends(require_tenant_user)):
    _nostore(response)
    prog, w = _ctx(db, user)
    alerts.safe_sweep(db, prog)             # a family's new incoming message -> the assigned advisor's bell
    return {"notifications": core.notifications(db, prog.organization_id, w, unread)}


@router.post("/notifications/read")
def read_notifications(body: Body, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    prog, w = _ctx(db, user)
    return {"marked": _run(db, core.mark_read, db, prog.organization_id, w, body.data.get("ids") or [])}


# ── analytics ───────────────────────────────────────────────────────────────

@router.get("/performance")
def performance(response: Response, range: Optional[str] = Query(None, alias="range"), person: Optional[str] = None,
                start: Optional[str] = None, end: Optional[str] = None, db: Session = Depends(get_db),
                user: User = Depends(require_tenant_user)):
    _nostore(response)
    prog, w = _ctx(db, user)
    return insights.performance(db, prog, w, range, person, start, end)


@router.get("/command-center")
def command_center(response: Response, range: Optional[str] = Query(None, alias="range"),
                   person: Optional[str] = None, source: Optional[str] = None, start: Optional[str] = None,
                   end: Optional[str] = None, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    _nostore(response)
    prog, w = _ctx(db, user)
    _mgr(w)
    return insights.command_center(db, prog, w, range, person, source, start, end)


# ── management: team, settings, audit ───────────────────────────────────────

@router.get("/team")
def team(response: Response, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    _nostore(response)
    prog, w = _ctx(db, user)
    _mgr(w)
    rows = [r for r in TB.team(db, prog) if r["name"] != "Test Advisor"]
    susp = core.cfg(prog).get("suspended") or {}
    from app.models.models import User as _U
    from app.models.program_models import ProgramTeamMember as _M
    links = {m.id: m.user_id for m in db.query(_M).filter(_M.organization_id == prog.organization_id)}
    from app.services.programs import restland_sheet as _RS
    held = set(_RS._cfg(prog).get("held") or [])
    for r in rows:
        r["access_suspended"] = bool(susp.get(r["id"]))
        r["held"] = r["name"] in held
        u = db.query(_U).filter(_U.id == links.get(r["id"])).first() if links.get(r["id"]) else None
        r["login_email"] = u.email if u else None
        r["signed_in"] = bool(u and u.last_login_at)
    return {"team": rows, "live_for_team": core.is_live(prog)}


@router.patch("/team/{member_id}")
def edit_member(member_id: str, body: Body, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    """Management: access_suspended, role (member | lead). Names, phones,
    emails and Active? (the rotation) still come from the sheet's Team tab
    until cutover, so the two never disagree."""
    prog, w = _ctx(db, user)
    _mgr(w)
    from app.models.program_models import ProgramTeamMember as M
    m = db.query(M).filter(M.organization_id == prog.organization_id, M.id == member_id).first()
    if m is None:
        raise HTTPException(status_code=404, detail="Not found.")
    c = core.cfg(prog)
    if "access_suspended" in body.data:
        susp = dict(c.get("suspended") or {})
        if body.data["access_suspended"]:
            susp[m.id] = True
        else:
            susp.pop(m.id, None)
        c["suspended"] = susp
        core.audit(db, prog.organization_id, w, "member", m.id, "access", "suspended", None,
                   bool(body.data["access_suspended"]))
    if body.data.get("role") in ("member", "lead"):
        core.audit(db, prog.organization_id, w, "member", m.id, "update", "role", m.role, body.data["role"])
        m.role = body.data["role"]
    core.save_cfg(db, prog, c)
    db.commit()
    return {"ok": True}


@router.get("/audit")
def audit_log(response: Response, entity: Optional[str] = None, entity_id: Optional[str] = None,
              db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    _nostore(response)
    prog, w = _ctx(db, user)
    _mgr(w)
    from app.models.bookit_models import BookitAudit as A
    q = db.query(A).filter(A.organization_id == prog.organization_id)
    if entity:
        q = q.filter(A.entity == entity)
    if entity_id:
        q = q.filter(A.entity_id == entity_id)
    return {"audit": [{"entity": a.entity, "entity_id": a.entity_id, "action": a.action, "field": a.field,
                       "old": a.old_value, "new": a.new_value, "reason": a.reason, "by": a.user_name,
                       "at": a.at.isoformat() + "Z" if a.at else None}
                      for a in q.order_by(A.at.desc()).limit(300)]}


@router.get("/quick-view")
def quick_view(response: Response, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    """My Quick View on the Program Access landing: the caller's own next 7 days."""
    _nostore(response)
    prog, w = _ctx(db, user)
    return insights.quick_view(db, prog, w)


@router.post("/families/new")
def family_new(body: Body, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    """Management: put a family into the system by hand (matched, never duplicated)."""
    prog, w = _ctx(db, user)
    _mgr(w)
    return _run(db, workflow.add_family, db, prog, w, body.data)


@router.post("/appointments/new")
def appointment_new(body: Body, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    """Book a new appointment for a family the caller may work (same booking path
    as everywhere else; success only once the calendar confirms it)."""
    prog, w = _ctx(db, user)
    return _run(db, workflow.new_appointment, db, prog, w, body.data)


@router.get("/preview-access")
def preview_access(response: Response, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    """Who may open BookIT before it is opened to the team (owner logins only)."""
    _nostore(response)
    prog, w = _ctx(db, user)
    if not w.manager or not core.previewer(prog, user):
        raise HTTPException(status_code=403, detail="Owner only.")
    return {"emails": core.preview_emails(prog), "fixed": list(core.OWNER_LOGINS), "live": core.is_live(prog)}


@router.put("/preview-access")
def set_preview_access(body: Body, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    prog, w = _ctx(db, user)
    if not w.manager or not core.previewer(prog, user):
        raise HTTPException(status_code=403, detail="Owner only.")
    return _run(db, core.set_preview_emails, db, prog, w, body.data.get("emails") or [])


@router.put("/open-to-team")
def open_to_team(body: Body, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    """Owner only: open BookIT to the team (each advisor then signs in to their own
    side), or close it back to the owner's preview. Audited."""
    prog, w = _ctx(db, user)
    if not w.manager or not core.previewer(prog, user):
        raise HTTPException(status_code=403, detail="Owner only.")
    c = core.cfg(prog)
    before = bool(c.get("live"))
    c["live"] = bool(body.data.get("live"))
    core.save_cfg(db, prog, c)
    core.audit(db, prog.organization_id, w, "bookit", prog.id, "open_to_team", "live", before, c["live"])
    db.commit()
    return {"live_for_team": c["live"]}


@router.post("/appointments/{row_id}/reschedule")
def appointment_reschedule(row_id: str, body: Body, db: Session = Depends(get_db),
                           user: User = Depends(require_tenant_user)):
    """Move an appointment the caller may open (their own; managers any). The same
    path as the command center: the time must be open, the calendar event moves
    and the family gets the usual "moved" confirmation."""
    from datetime import datetime as _dt
    from app.services.programs import appointment_ops as OPS
    prog, w = _ctx(db, user)
    try:
        b, _owner = workflow.appointment(db, prog, w, row_id)
    except core.BookitError as e:
        raise HTTPException(status_code=e.status, detail=str(e))
    try:
        slot = _dt.fromisoformat(str(body.data.get("slot") or "")[:16])
    except ValueError:
        raise HTTPException(status_code=422, detail="Pick a date and time.")
    try:
        out = OPS.reschedule(db, prog, b, slot, user)
    except OPS.OpError as e:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(e))
    core.audit(db, prog.organization_id, w, "appointment", row_id, "reschedule", "booked_time", None, slot.isoformat())
    db.commit()
    return out


@router.post("/appointments/{row_id}/cancel")
def appointment_cancel(row_id: str, body: Body, db: Session = Depends(get_db),
                       user: User = Depends(require_tenant_user)):
    """Cancel an appointment the caller may open; by default the family gets the
    usual cancellation note, and the family goes back to a person for a new time."""
    from app.services.programs import appointment_ops as OPS
    prog, w = _ctx(db, user)
    try:
        b, _owner = workflow.appointment(db, prog, w, row_id)
    except core.BookitError as e:
        raise HTTPException(status_code=e.status, detail=str(e))
    try:
        out = OPS.cancel(db, prog, b, user, acknowledge=bool(body.data.get("notify", True)))
    except OPS.OpError as e:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(e))
    core.audit(db, prog.organization_id, w, "appointment", row_id, "cancel", "status", None, "cancelled")
    db.commit()
    return out


@router.patch("/team/{member_id}/rotation")
def set_rotation(member_id: str, body: Body, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    """Management: take a person out of the appointment/follow-up rotation, or put
    them back. The next board pass applies it; their existing work stays theirs."""
    from app.models.program_models import ProgramTeamMember as M
    from app.services.programs import restland_sheet as RS
    prog, w = _ctx(db, user)
    _mgr(w)
    m = db.query(M).filter(M.organization_id == prog.organization_id, M.id == member_id).first()
    if m is None:
        raise HTTPException(status_code=404, detail="Not found.")
    cfg = RS._cfg(prog)
    held = [n for n in (cfg.get("held") or []) if n != m.name]
    if not body.data.get("in_rotation", True):
        held.append(m.name)
    before = list(cfg.get("held") or [])
    cfg["held"] = held
    RS._save_cfg(prog, cfg)
    core.audit(db, prog.organization_id, w, "member", m.id, "rotation", "held", before, held)
    db.commit()
    return {"name": m.name, "in_rotation": m.name not in held,
            "note": "The board applies it on its next pass (within about two minutes)."}


# ── logins ──────────────────────────────────────────────────────────────────

def _base(request: Request) -> str:
    origin = request.headers.get("origin") or ""
    return origin if origin.startswith("https://") else "https://app.evosyspro.live"


@router.post("/team/{member_id}/login")
def create_login(member_id: str, body: Body, request: Request, db: Session = Depends(get_db),
                 user: User = Depends(require_tenant_user)):
    """Management: make (or connect) this person's BookIT login. Sends nothing."""
    from app.services.bookit import logins
    prog, w = _ctx(db, user)
    return _run(db, logins.create_login, db, prog, w, user, member_id, body.data.get("email"))


@router.post("/team/{member_id}/setup-link")
def setup_link(member_id: str, body: Body, request: Request, db: Session = Depends(get_db),
               user: User = Depends(require_tenant_user)):
    """Management: a one-time set-password link - emailed (email: true) or handed back."""
    from app.services.bookit import logins
    prog, w = _ctx(db, user)
    return _run(db, logins.send_setup, db, prog, w, user, member_id, _base(request), bool(body.data.get("email")))


from app.services.bookit import practice as _practice_mod


@router.post("/practice/reset")
def practice_reset(db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    """Fresh practice families (owner, or the test login in practice mode)."""
    prog, w = _ctx(db, user)
    if not (w.admin or _practice_mod.active()):
        raise HTTPException(status_code=403, detail="Owner or the practice login only.")
    t = core.cfg(prog).get("test_login") or {}
    booker = getattr(prog, "booking_user_id", None) or t.get("user_id") or user.id
    out = _practice_mod.reset(db, prog, booker)
    core.audit(db, prog.organization_id, w, "practice", prog.id, "reset", "families", None, str(len(out["families"])))
    db.commit()
    return out


@router.get("/test-login")
def get_test_login(response: Response, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    _nostore(response)
    from app.services.bookit import logins
    prog, w = _ctx(db, user)
    _admin(w)
    return logins.test_login(db, prog)


@router.put("/test-login")
def put_test_login(body: Body, request: Request, db: Session = Depends(get_db),
                   user: User = Depends(require_tenant_user)):
    from app.services.bookit import logins
    prog, w = _ctx(db, user)
    out = _run(db, logins.set_test_login, db, prog, w, user, body.data.get("email"), body.data.get("mirrors"))
    if body.data.get("send_link"):
        t = logins.test_login(db, prog)
        out["link"] = _run(db, logins.send_setup, db, prog, w, user, t["member_id"], _base(request), True)
    return out


# ── Quote & outcome per reviewed item (Dec 6 drawer) ────────────────────────

@router.get("/appointments/{appt_id}/quotes")
def appointment_quotes(appt_id: str, response: Response, db: Session = Depends(get_db),
                       user: User = Depends(require_tenant_user)):
    _nostore(response)
    from app.services.bookit import quotes
    prog, w = _ctx(db, user)
    return _run(db, quotes.for_appointment, db, prog, w, appt_id)


@router.put("/appointments/{appt_id}/quotes/{item}")
def save_quote(appt_id: str, item: str, body: Body, db: Session = Depends(get_db),
               user: User = Depends(require_tenant_user)):
    from app.services.bookit import quotes
    prog, w = _ctx(db, user)
    try:
        return quotes.save(db, prog, w, appt_id, item, body.data)
    except core.BookitError as e:
        db.rollback()
        raise HTTPException(status_code=e.status, detail={"message": str(e), "field": e.field}
                            if e.field else str(e))


@router.put("/appointments/{appt_id}/ownership/{item}")
def save_ownership(appt_id: str, item: str, body: Body, db: Session = Depends(get_db),
                   user: User = Depends(require_tenant_user)):
    from app.services.bookit import quotes
    prog, w = _ctx(db, user)
    return _run(db, quotes.ownership, db, prog, w, appt_id, item, body.data.get("has"),
                body.data.get("assessment_version"))


@router.get("/families/{lead_id}/open-quotes")
def family_open_quotes(lead_id: str, response: Response, db: Session = Depends(get_db),
                       user: User = Depends(require_tenant_user)):
    _nostore(response)
    from app.services.bookit import quotes
    prog, w = _ctx(db, user)
    core.require_family(db, prog, w, lead_id)
    return {"items": quotes.open_for_family(db, prog, lead_id)}


# ── Front Desk Walk-In (Dec 6) ──────────────────────────────────────────────

def _field_error(db, e):
    db.rollback()
    raise HTTPException(status_code=e.status, detail={"message": str(e), "field": e.field} if e.field else str(e))


@router.get("/walk-ins/options")
def walk_in_options(response: Response, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    _nostore(response)
    from app.services.bookit import walkins
    prog, w = _ctx(db, user)
    return dict(walkins.options(db, prog), me=w.name, team=core.team_names(db, prog.organization_id) if w.manager else None)


@router.post("/walk-ins")
def save_walk_in(body: Body, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    """FSAs record front-desk visits (no owner/admin rights needed)."""
    from app.services.bookit import walkins
    prog, w = _ctx(db, user)
    try:
        return walkins.save(db, prog, w, body.data)
    except core.BookitError as e:
        _field_error(db, e)


@router.get("/walk-ins/recent")
def recent_walk_ins(response: Response, limit: int = 8, person: Optional[str] = None, db: Session = Depends(get_db),
                    user: User = Depends(require_tenant_user)):
    _nostore(response)
    from app.services.bookit import walkins
    prog, w = _ctx(db, user)
    return walkins.recent(db, prog, w, limit, person)


@router.get("/walk-ins")
def find_walk_ins(response: Response, garden: Optional[str] = None, interest: Optional[str] = None,
                  other_spaces: Optional[str] = None, source: Optional[str] = None, db: Session = Depends(get_db),
                  user: User = Depends(require_tenant_user)):
    _nostore(response)
    from app.services.bookit import walkins
    prog, w = _ctx(db, user)
    return walkins.search(db, prog, w, garden, interest, other_spaces, source)


@router.get("/families/{lead_id}/walk-ins")
def family_walk_ins(lead_id: str, response: Response, db: Session = Depends(get_db),
                    user: User = Depends(require_tenant_user)):
    _nostore(response)
    from app.services.bookit import walkins
    prog, w = _ctx(db, user)
    return _run(db, walkins.for_family, db, prog, w, lead_id)


# ── FSA Coach ───────────────────────────────────────────────────────────────

@router.get("/coach")
def coach_status(response: Response, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    _nostore(response)
    from app.services.bookit import coach
    prog, w = _ctx(db, user)
    return coach.remaining(db, prog, w)


@router.post("/coach")
def coach_ask(body: Body, response: Response, db: Session = Depends(get_db),
              user: User = Depends(require_tenant_user)):
    _nostore(response)
    from app.services.bookit import coach
    prog, w = _ctx(db, user)
    return _run(db, coach.ask, db, prog, w, user, body.data.get("question") or "", body.data.get("history") or [])


@router.get("/coach/usage")
def coach_usage(response: Response, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    _nostore(response)
    from app.services.bookit import coach
    prog, w = _ctx(db, user)
    _admin(w)
    return coach.usage_report(db, prog)


@router.patch("/coach/settings")
def coach_settings(body: Body, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    from app.services.bookit import coach
    prog, w = _ctx(db, user)
    return _run(db, coach.save_settings, db, prog, w, body.data)


@router.get("/settings")
def get_settings(response: Response, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    _nostore(response)
    prog, w = _ctx(db, user)
    _admin(w)
    c = core.cfg(prog)
    return {"live_for_team": bool(c.get("live")), "campaigns": c.get("campaigns") or {}}


# ── BookIT 2.0: which private Google Sheets workbook belongs to whom (owner only) ──

class AdvisorBooksIn(BaseModel):
    on: bool = False
    books: Dict[str, Dict[str, str]] = {}


def _owner_only(user: User) -> None:
    from app.services.capabilities import is_god
    if not is_god(user):
        raise HTTPException(status_code=403, detail="Owner only.")


def _books_view(prog) -> Dict[str, Any]:
    cfg = RS._cfg(prog)
    return {"on": bool(cfg.get("advisor_books_on")), "books": cfg.get("advisor_books") or {},
            "requests_remembered": len(cfg.get("advisor_books_done") or [])}


@router.get("/advisor-books")
def advisor_books_get(response: Response, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    _nostore(response)
    _owner_only(user)
    return _books_view(_program(db, user))


@router.post("/advisor-books")
def advisor_books_set(body: AdvisorBooksIn, response: Response, db: Session = Depends(get_db),
                      user: User = Depends(require_tenant_user)):
    """Owner only. Maps each private BookIT workbook to ONE advisor name (the
    name the board assigns work to) and the Google account that may save in
    it. The workbook must already be shared with the sync account. Changes
    nothing else; the board's next pass (about two minutes) fills it in."""
    import re as _re
    from app.routers.audit_log_router import log_action
    _nostore(response)
    _owner_only(user)
    prog = _program(db, user)
    clean: Dict[str, Dict[str, str]] = {}
    seen = set()
    for name, b in (body.books or {}).items():
        name = " ".join(str(name).split())
        bid = str((b or {}).get("id") or "").strip()
        email = str((b or {}).get("email") or "").strip().lower()
        role = str((b or {}).get("role") or "advisor").strip().lower()
        test = str((b or {}).get("test") or "").strip().lower() in ("1", "true", "yes")
        if not name or len(name) > 60:
            raise HTTPException(status_code=422, detail="Each workbook needs the advisor's name.")
        if not _re.fullmatch(r"[A-Za-z0-9_-]{25,80}", bid):
            raise HTTPException(status_code=422, detail="%s: that isn't a Google Sheets id." % name)
        if not _re.fullmatch(r"[^@\s]+@[^@\s]+\.[A-Za-z]{2,}", email):
            raise HTTPException(status_code=422, detail="%s: a Google account email is required." % name)
        if role not in ("advisor", "owner", "supervisor"):
            raise HTTPException(status_code=422, detail="%s: role is advisor, supervisor or owner." % name)
        if bid in seen or bid == RS.sheet_id(prog):
            raise HTTPException(status_code=422, detail="%s: each advisor needs their own workbook." % name)
        seen.add(bid)
        if test and role != "owner":
            raise HTTPException(status_code=422, detail="%s: only the owner's workbook can be the test workbook." % name)
        clean[name] = {"id": bid, "email": email, "role": role}
        if test:
            clean[name]["test"] = True
    cfg = RS._cfg(prog)
    before = {"on": bool(cfg.get("advisor_books_on")), "books": cfg.get("advisor_books") or {}}
    cfg["advisor_books_on"], cfg["advisor_books"] = bool(body.on), clean
    RS._save_cfg(prog, cfg)
    log_action(db, prog.organization_id, user.id, action="bookit.advisor_books", target_type="outreach_program",
               target_id=prog.id, before=before, after={"on": bool(body.on), "books": clean}, commit=False)
    db.commit()
    return _books_view(prog)



class TestFamilyIn(BaseModel):
    action: str = "create"


@router.post("/advisor-books/test-family")
def advisor_books_test_family(body: TestFamilyIn, response: Response, db: Session = Depends(get_db),
                              user: User = Depends(require_tenant_user)):
    """Owner only: create (or clear) the one synthetic family the owner's TEST
    workbook works on. No phone, no email, marked test everywhere - nothing
    can be sent and the team's board never shows it."""
    from app.routers.audit_log_router import log_action
    from app.services.programs import advisor_books as AB
    _nostore(response)
    _owner_only(user)
    prog = _program(db, user)
    if body.action not in ("create", "clear"):
        raise HTTPException(status_code=422, detail="action is create or clear.")
    try:
        out = AB.test_family(db, prog, body.action)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(e))
    log_action(db, prog.organization_id, user.id, action="bookit.test_family." + body.action,
               target_type="outreach_program", target_id=prog.id, before=None, after=out, commit=False)
    db.commit()
    from app.services.bookit.core import kick
    kick(prog)
    return out


# ── supervisors (owner, Dec 5) ──────────────────────────────────────────────

@router.get("/supervisors")
def supervisors_list(response: Response, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    from app.services.bookit import logins
    _nostore(response)
    prog, w = _ctx(db, user)
    _mgr(w)
    return {"supervisors": logins.supervisors(db, prog)}


@router.post("/supervisors")
def supervisors_add(body: Body, request: Request, db: Session = Depends(get_db),
                    user: User = Depends(require_tenant_user)):
    """Owner only: add (or update) a supervisor - their login with manager
    access to Restland, their code and phone; the set-password link is emailed
    when email is true."""
    from app.services.bookit import logins
    _owner_only(user)
    prog = _program(db, user)
    d = body.data or {}
    team = d.get("team")
    if team is not None and not isinstance(team, list):
        raise HTTPException(status_code=422, detail="team is a list of advisor names.")
    return _run(db, logins.add_supervisor, db, prog, user, d.get("code"), d.get("name"), d.get("email"),
                d.get("phone"), _base(request), bool(d.get("email_link")), team)


@router.get("/team-glance")
def team_glance(response: Response, supervisor: Optional[str] = None, db: Session = Depends(get_db),
                user: User = Depends(require_tenant_user)):
    """A supervisor's own team at a glance (today, upcoming, missed). A
    manager may look at any supervisor's glance with ?supervisor=SUP-001."""
    from app.services.bookit import team_glance as G
    _nostore(response)
    prog, w = _ctx(db, user)
    if w.supervisor:
        return {"supervisor": w.supervisor, "name": w.name, **G.glance(db, prog, w.team)}
    _mgr(w)
    sups = core.cfg(prog).get("supervisors") or {}
    s = sups.get((supervisor or "").upper())
    if s is None:
        raise HTTPException(status_code=404, detail="No such supervisor.")
    return {"supervisor": supervisor.upper(), "name": s.get("name"), **G.glance(db, prog, list(s.get("team") or []))}


# ── Family Needs Assessment, opportunities, production (Dec 5) ─────────────

@router.get("/assessment-options")
def assessment_options(response: Response, user: User = Depends(require_tenant_user)):
    return assessment.options()


@router.get("/appointments/{row_id}/assessment")
def get_assessment(row_id: str, response: Response, db: Session = Depends(get_db),
                   user: User = Depends(require_tenant_user)):
    _nostore(response)
    prog, w = _ctx(db, user)
    try:
        b, _owner = workflow.appointment(db, prog, w, row_id)
    except core.BookitError as e:
        raise HTTPException(status_code=e.status, detail=str(e))
    a = assessment.get(db, prog.organization_id, row_id)
    return {"assessment": assessment.to_dict(a), "options": assessment.options(),
            "opportunities": [assessment.opp_dict(o) for o in assessment.opportunities(
                db, prog.organization_id, w, lead_id=b.lead_id)]}


@router.put("/appointments/{row_id}/assessment")
def save_assessment(row_id: str, body: Body, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    """Body.data: spaces_owned, spaces_occupied, spaces_needed, products{key: {status, quantity, value,
    details, notes, follow_up}}, pta_status, pta_completed_on, next_action, follow_up_on, notes,
    version, complete."""
    prog, w = _ctx(db, user)

    def go():
        b, owner = workflow.appointment(db, prog, w, row_id)
        return assessment.save(db, prog, w, row_id, b.lead_id, owner, body.data)
    return _run(db, go)


@router.get("/opportunities")
def list_opportunities(response: Response, lead_id: Optional[str] = None, open_only: bool = False,
                       db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    _nostore(response)
    prog, w = _ctx(db, user)
    return {"opportunities": [assessment.opp_dict(o) for o in assessment.opportunities(
        db, prog.organization_id, w, lead_id=lead_id, open_only=open_only)]}


@router.post("/opportunities")
def create_opportunity(body: Body, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    prog, w = _ctx(db, user)

    def go():
        appt = None
        if body.data.get("appointment_id"):
            b, owner = workflow.appointment(db, prog, w, body.data["appointment_id"])
            appt = (b.lead_id, b.id, owner)
        elif body.data.get("lead_id"):
            core.require_family(db, prog, w, body.data["lead_id"])
        else:
            raise core.BookitError("Pick the family or the appointment.")
        return assessment.save_opportunity(db, prog.organization_id, w, body.data, appt=appt)
    return _run(db, go)


@router.patch("/opportunities/{opp_id}")
def update_opportunity(opp_id: str, body: Body, db: Session = Depends(get_db),
                       user: User = Depends(require_tenant_user)):
    prog, w = _ctx(db, user)
    return _run(db, assessment.save_opportunity, db, prog.organization_id, w, body.data, opp_id)



@router.get("/production")
def production(response: Response, person: Optional[str] = None, db: Session = Depends(get_db),
               user: User = Depends(require_tenant_user)):
    _nostore(response)
    prog, w = _ctx(db, user)
    if person and not w.sees(person):
        raise HTTPException(status_code=404, detail="Not found.")
    return assessment.production(db, prog, w, person=person)


@router.get("/goals")
def get_goals(response: Response, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    _nostore(response)
    prog, w = _ctx(db, user)
    g = assessment.goals(prog)
    if not (w.manager or w.supervisor):
        g = {"advisors": {k: v for k, v in g["advisors"].items() if k == w.name}, "team_cents": None}
    return g


@router.put("/goals")
def put_goals(body: Body, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    prog, w = _ctx(db, user)
    return _run(db, assessment.set_goals, db, prog, w, body.data)


# ── availability and handoffs (Dec 5 add-on) ───────────────────────────────

@router.get("/availability")
def get_availability(response: Response, advisor: Optional[str] = None, db: Session = Depends(get_db),
                     user: User = Depends(require_tenant_user)):
    _nostore(response)
    prog, w = _ctx(db, user)
    name = advisor or w.name
    if not name or not w.sees(name):
        raise HTTPException(status_code=404, detail="Not found.")
    return {"advisor": name, "availability": availability.of(prog, name), "types": availability.TYPE_LABELS,
            "days": list(availability.DAYS), "not_configured": availability.of(prog, name) is None,
            "affected": availability.affected(db, prog, name)}


@router.put("/availability")
def put_availability(body: Body, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    """Body.data: advisor (management only), accepting, types[], weekly{mon:[[start,end]]}, overrides{date:[...]},
    add_off{from,to,start,end,reason,kind}, remove_off (id). Never moves a booking; returns the ones affected."""
    prog, w = _ctx(db, user)
    name = body.data.get("advisor") or w.name
    if not name:
        raise HTTPException(status_code=400, detail="Pick the advisor.")
    return _run(db, availability.save, db, prog, w, name, body.data)


@router.get("/availability/overview")
def availability_overview(response: Response, db: Session = Depends(get_db),
                          user: User = Depends(require_tenant_user)):
    _nostore(response)
    prog, w = _ctx(db, user)
    if not (w.manager or w.supervisor):
        raise HTTPException(status_code=403, detail="Management only.")
    rows = availability.overview(db, prog)
    if w.supervisor:
        rows = [r for r in rows if r["advisor"] in w.team]
    return {"advisors": rows}


@router.get("/appointments/{row_id}/handoff")
def handoff_options(row_id: str, response: Response, db: Session = Depends(get_db),
                    user: User = Depends(require_tenant_user)):
    _nostore(response)
    import json as _json
    from app.models.program_models import HandoffSheetRow as R
    prog, w = _ctx(db, user)
    try:
        b, owner = workflow.appointment(db, prog, w, row_id)
    except core.BookitError as e:
        raise HTTPException(status_code=e.status, detail=str(e))
    appt = next((a for a in TB.work(db, prog, person=None)["appointments"] if a["id"] == row_id), None) or {}
    rec = db.query(R).filter(R.organization_id == prog.organization_id, R.row_id == row_id).first()
    vals = _json.loads(rec.staff_json or "{}") if rec else {}
    return {"host": owner, "case_owner": vals.get("case_owner") or owner, "history": vals.get("handoffs") or [],
            "appointment": {k: appt.get(k) for k in ("family", "date", "time", "visit", "how", "status")},
            "candidates": availability.candidates(db, prog, appt) if appt else [],
            "can_hand_off": w.manager or owner == w.name}  # managers and supervisors: anyone's


@router.post("/appointments/{row_id}/reassign")
def reassign(row_id: str, body: Body, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    """Body.data: to, scope (appointment | case), reason, expected_owner, override_unconfigured (management)."""
    prog, w = _ctx(db, user)
    return _run(db, availability.reassign, db, prog, w, row_id, body.data)


# ── family messaging switches (Dec 5 add-on) - OFF until the owner approves ──

def _messaging(prog) -> Dict[str, Any]:
    c = core.cfg(prog)
    from app.services.programs import appointment_notifications as AN
    from app.services.bookit import system_contact as SC
    from app.services.programs import restland_sheet as _RS
    sc = SC.settings(prog)
    return {"advisor_identity": bool(c.get("advisor_identity")), "noshow_recovery": bool(c.get("noshow_recovery")),
            "noshow_delay_minutes": int(c.get("noshow_delay_minutes") or AN.NO_SHOW_DELAY_MINUTES),
            "system_contacts": sc["on"], "system_contacts_cap": sc["daily_cap"],
            "sheet_off_from": _RS.sheet_off_from(prog) or "", "sheet_off": _RS.app_only(prog)}


@router.get("/messaging")
def get_messaging(response: Response, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    """The switches and the exact wording families would get, with a real advisor's name."""
    _nostore(response)
    prog, w = _ctx(db, user)
    _admin(w)
    names = core.team_names(db, prog.organization_id, active_only=True)
    ex = names[0] if names else "Your advisor"
    base = (prog.primary_contact_name or "").strip()
    return dict(_messaging(prog), program_contact=base, example_advisor=ex, preview={
        "text_signoff_now": "- %s, Restland Cemetery & Funeral Home" % base,
        "text_signoff_with_advisor": "- %s, Restland Cemetery & Funeral Home" % ex,
        "reminder_with_advisor": "Hi Pat, a reminder that your appointment with %s is tomorrow: ..." % ex,
        "no_show": ("Hi Pat, this is %s with Restland. We missed connecting for your appointment today. Would you "
                    "like to choose another time? We can meet in the office, by phone, or at your home. Just reply "
                    "here." % ex)})


@router.put("/messaging")
def put_messaging(body: Body, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    """Management: advisor_identity, noshow_recovery (bools), noshow_delay_minutes (15-240)."""
    prog, w = _ctx(db, user)
    _mgr(w)
    c = core.cfg(prog)
    for k in ("advisor_identity", "noshow_recovery"):
        if k in body.data:
            core.audit(db, prog.organization_id, w, "messaging", prog.id, "update", k, c.get(k), bool(body.data[k]))
            c[k] = bool(body.data[k])
    if "noshow_delay_minutes" in body.data:
        try:
            m = int(body.data["noshow_delay_minutes"])
        except (TypeError, ValueError):
            raise HTTPException(status_code=422, detail="Minutes must be a number.")
        if not 15 <= m <= 240:
            raise HTTPException(status_code=422, detail="Pick between 15 and 240 minutes.")
        core.audit(db, prog.organization_id, w, "messaging", prog.id, "update", "noshow_delay_minutes",
                   c.get("noshow_delay_minutes"), m)
        c["noshow_delay_minutes"] = m
    # Owner switches (Dec 6): the system contacts families; the day the Sheet stops.
    if any(k in body.data for k in ("system_contacts", "system_contacts_cap", "sheet_off_from")):
        _admin(w)
    if "system_contacts" in body.data or "system_contacts_cap" in body.data:
        sc = dict(c.get("system_contacts") or {})
        if "system_contacts" in body.data:
            core.audit(db, prog.organization_id, w, "messaging", prog.id, "update", "system_contacts",
                       bool(sc.get("on")), bool(body.data["system_contacts"]))
            sc["on"] = bool(body.data["system_contacts"])
        if "system_contacts_cap" in body.data:
            try:
                cap = int(body.data["system_contacts_cap"])
            except (TypeError, ValueError):
                raise HTTPException(status_code=422, detail="The daily limit must be a number.")
            if not 1 <= cap <= 200:
                raise HTTPException(status_code=422, detail="Pick a daily limit between 1 and 200.")
            core.audit(db, prog.organization_id, w, "messaging", prog.id, "update", "system_contacts_cap",
                       sc.get("daily_cap"), cap)
            sc["daily_cap"] = cap
        c["system_contacts"] = sc
    core.save_cfg(db, prog, c)
    if "sheet_off_from" in body.data:
        import re as _re
        from app.services.programs import restland_sheet as _RS
        v = str(body.data["sheet_off_from"] or "").strip()
        if v and not _re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
            raise HTTPException(status_code=422, detail="Pick a date.")
        hs = _RS._cfg(prog)
        core.audit(db, prog.organization_id, w, "messaging", prog.id, "update", "sheet_off_from",
                   hs.get("off_from"), v or None)
        if v:
            hs["off_from"] = v
        else:
            hs.pop("off_from", None)
        _RS._save_cfg(prog, hs)
    db.commit()
    return _messaging(prog)


@router.get("/manager-report")
def manager_report(response: Response, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    """Unassigned work, availability gaps, time-off conflicts, overdue outcomes,
    recent no-shows with their follow-up status, and handoffs (30 days)."""
    from app.services.bookit import manager_report as MR
    _nostore(response)
    prog, w = _ctx(db, user)
    if not (w.manager or w.supervisor):
        raise HTTPException(status_code=403, detail="Management only.")
    return MR.build(db, prog, team=None if w.manager else w.team)


@router.get("/scorecards")
def scorecards(response: Response, db: Session = Depends(get_db), user: User = Depends(require_tenant_user)):
    """Every advisor's card, each supervisor's team totals (the caller's own
    team first) and the company totals. Supervisors and management."""
    from app.services.bookit import scorecards as SC
    _nostore(response)
    prog, w = _ctx(db, user)
    _mgr(w)
    return SC.build(db, prog, w)


@router.get("/checkup")
def checkup(response: Response, person: Optional[str] = None, db: Session = Depends(get_db),
            user: User = Depends(require_tenant_user)):
    """Were the no-shows real, and did we follow up? Advisors see their own;
    supervisors and management see everyone (or one advisor with ?person=)."""
    from app.services.bookit import checkup as CU
    _nostore(response)
    prog, w = _ctx(db, user)
    if not w.manager:
        person = w.name
    elif person and person not in core.team_names(db, prog.organization_id):
        raise HTTPException(status_code=404, detail="Not found.")
    return CU.build(db, prog, w, person=person)
