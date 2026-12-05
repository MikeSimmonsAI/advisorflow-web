"""Family Needs Assessment, opportunities and production approval (Dec 5
enhancement directive, sections 1, 8 and 9).

- The assessment is structured server data, one per appointment. Saving it
  as a draft never creates opportunities, production or outreach.
- Completing it creates one opportunity per outstanding need (Needed or
  Partial, or extra cemetery spaces). Re-completing never duplicates them:
  the opportunity key is the assessment id plus the category.
- Spaces available is calculated here (owned - occupied); the browser's
  number is ignored.
- A version number guards against two people saving over each other.
- Production is BookitSale. An opportunity's estimated value is never
  counted as a sale. Supervisors and management approve or reject sales;
  nobody approves their own.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.models.bookit_models import (APPROVAL_STATUSES, ASSESS_PRODUCT_LABELS, ASSESS_PRODUCTS, ASSESS_STATUS_LABELS,
                                      ASSESS_STATUSES, OPP_STATUSES, PRIORITIES, PTA_ASSESS, BookitAssessment,
                                      BookitOpportunity, BookitSale, BookitSaleLine)
from app.services.bookit.core import MANAGEMENT, BookitError, Who, audit, cfg, notify, save_cfg
from app.services.bookit.sales import cents

OPEN_NEEDS = ("needed", "partial")
OPP_LABELS = dict(ASSESS_PRODUCT_LABELS, spaces="Additional cemetery spaces")


def options() -> Dict[str, Any]:
    """Every dropdown the screens and the sheet need, from one place."""
    return {"products": [{"key": k, "label": ASSESS_PRODUCT_LABELS[k]} for k in ASSESS_PRODUCTS],
            "statuses": [{"key": k, "label": ASSESS_STATUS_LABELS[k]} for k in ASSESS_STATUSES],
            "pta": [{"key": k, "label": k.replace("_", " ").capitalize()} for k in PTA_ASSESS],
            "opportunity_statuses": list(OPP_STATUSES), "priorities": list(PRIORITIES),
            "approval_statuses": list(APPROVAL_STATUSES)}


# ── small validators ───────────────────────────────────────────────────────

def _count(v, label: str) -> Optional[int]:
    if v is None or v == "":
        return None
    try:
        n = int(str(v).strip())
    except ValueError:
        raise BookitError("%s must be a whole number." % label)
    if n < 0:
        raise BookitError("%s can't be negative." % label)
    if n > 500:
        raise BookitError("%s looks too large." % label)
    return n


def _day(v, label: str) -> Optional[date]:
    if not v:
        return None
    if isinstance(v, date):
        return v
    try:
        return datetime.strptime(str(v)[:10], "%Y-%m-%d").date()
    except ValueError:
        raise BookitError("%s must be a date." % label)


def _text(v, n: int) -> Optional[str]:
    return (str(v).strip()[:n] or None) if v not in (None, "") else None


def _products(raw: Any, have: Dict[str, Any]) -> Dict[str, Any]:
    out = {k: dict(have.get(k) or {}) for k in ASSESS_PRODUCTS}
    if raw is None:
        return out
    if not isinstance(raw, dict):
        raise BookitError("Products must be a list of product answers.")
    for k, row in raw.items():
        if k not in ASSESS_PRODUCTS:
            raise BookitError("Unknown product: %s" % k)
        row = row or {}
        cur = out[k]
        if "status" in row:
            st = row["status"] or None
            if st is not None and st not in ASSESS_STATUSES:
                raise BookitError("%s: pick one of the choices." % ASSESS_PRODUCT_LABELS[k])
            cur["status"] = st
        if "quantity" in row:
            cur["quantity"] = _count(row["quantity"], "%s quantity" % ASSESS_PRODUCT_LABELS[k])
        if "value" in row:
            c = cents(row["value"], "%s estimated value" % ASSESS_PRODUCT_LABELS[k]) if row["value"] not in (None, "") else None
            if c is not None and c < 0:
                raise BookitError("%s estimated value can't be negative." % ASSESS_PRODUCT_LABELS[k])
            cur["value_cents"] = c
        for f, n in (("details", 500), ("notes", 1000)):
            if f in row:
                cur[f] = _text(row[f], n)
        if "follow_up" in row:
            cur["follow_up"] = bool(row["follow_up"])
    return out


def to_dict(a: Optional[BookitAssessment]) -> Optional[Dict[str, Any]]:
    if a is None:
        return None
    prods = json.loads(a.products_json or "{}")
    return {"id": a.id, "appointment_id": a.appointment_id, "lead_id": a.lead_id, "advisor": a.advisor,
            "status": a.status, "spaces_owned": a.spaces_owned, "spaces_occupied": a.spaces_occupied,
            "spaces_available": a.spaces_available, "spaces_needed": a.spaces_needed,
            "products": {k: dict(prods.get(k) or {}, label=ASSESS_PRODUCT_LABELS[k]) for k in ASSESS_PRODUCTS},
            "pta_status": a.pta_status, "pta_completed_on": a.pta_completed_on.isoformat() if a.pta_completed_on else None,
            "next_action": a.next_action, "follow_up_on": a.follow_up_on.isoformat() if a.follow_up_on else None,
            "notes": a.notes, "version": a.version,
            "completed_at": a.completed_at.isoformat() + "Z" if a.completed_at else None,
            "updated_at": a.updated_at.isoformat() + "Z" if a.updated_at else None}


def get(db: Session, org: str, appointment_id: str) -> Optional[BookitAssessment]:
    return (db.query(BookitAssessment).filter(BookitAssessment.organization_id == org,
                                              BookitAssessment.appointment_id == appointment_id).first())


def save(db: Session, prog, w: Who, appointment_id: str, lead_id: Optional[str], owner: Optional[str],
         body: Dict[str, Any]) -> Dict[str, Any]:
    """Save the assessment as a draft, or complete it (`complete: true`).
    `version` must match what the caller loaded, or the save is refused as
    a conflict. The appointment's access was already checked by the caller."""
    org = prog.organization_id
    a = get(db, org, appointment_id)
    created = a is None
    if a is None:
        a = BookitAssessment(organization_id=org, appointment_id=appointment_id, lead_id=lead_id,
                             advisor=owner or w.name, created_by=w.user_id, version=0)
        db.add(a)
    else:
        sent = body.get("version")
        if sent is not None and int(sent) != a.version:
            raise BookitError("Someone else saved this assessment since you opened it. Reload to see their changes.",
                              409)
        if a.status == "completed" and not w.manager and not body.get("reopen"):
            pass  # the advisor may still correct their own completed assessment; every change is audited
    old = to_dict(a) if not created else None
    for f, label in (("spaces_owned", "Spaces owned"), ("spaces_occupied", "Spaces occupied"),
                     ("spaces_needed", "Additional spaces needed")):
        if f in body:
            setattr(a, f, _count(body[f], label))
    if a.spaces_owned is not None and a.spaces_occupied is not None and a.spaces_occupied > a.spaces_owned:
        raise BookitError("Spaces occupied can't be more than spaces owned.")
    a.spaces_available = (a.spaces_owned - (a.spaces_occupied or 0)) if a.spaces_owned is not None else None
    a.products_json = json.dumps(_products(body.get("products"), json.loads(a.products_json or "{}")))
    if "pta_status" in body:
        v = body["pta_status"] or None
        if v is not None and v not in PTA_ASSESS:
            raise BookitError("Permission to Access: pick one of the choices.")
        a.pta_status = v
    if "pta_completed_on" in body:
        a.pta_completed_on = _day(body["pta_completed_on"], "Permission to Access date")
    if "next_action" in body:
        a.next_action = _text(body["next_action"], 300)
    if "follow_up_on" in body:
        a.follow_up_on = _day(body["follow_up_on"], "Follow-up date")
    if "notes" in body:
        a.notes = _text(body["notes"], 4000)
    completing = bool(body.get("complete"))
    if completing:
        missing = []
        prods = json.loads(a.products_json)
        for k in ASSESS_PRODUCTS:
            if not (prods.get(k) or {}).get("status"):
                missing.append(ASSESS_PRODUCT_LABELS[k])
        if a.spaces_owned is None:
            missing.append("spaces owned")
        if not a.pta_status:
            missing.append("Permission to Access")
        elif a.pta_status == "completed" and not a.pta_completed_on:
            missing.append("the Permission to Access date")
        if not a.next_action:
            missing.append("the next action")
        if missing:
            raise BookitError("To complete the assessment, fill in: " + ", ".join(missing) + ".")
        a.status = "completed"
        a.completed_at = a.completed_at or datetime.utcnow()
        a.completed_by = a.completed_by or w.user_id
    a.updated_by = w.user_id
    a.version = (a.version or 0) + 1
    db.flush()
    new = to_dict(a)
    if created:
        audit(db, org, w, "assessment", a.id, "create", "status", None, a.status)
    else:
        for k in ("status", "spaces_owned", "spaces_occupied", "spaces_needed", "pta_status", "pta_completed_on",
                  "next_action", "follow_up_on", "notes"):
            if old.get(k) != new.get(k):
                audit(db, org, w, "assessment", a.id, "update", k, old.get(k), new.get(k))
        for k in ASSESS_PRODUCTS:
            o = {x: y for x, y in (old["products"].get(k) or {}).items() if x != "label"}
            n = {x: y for x, y in (new["products"].get(k) or {}).items() if x != "label"}
            if o != n:
                audit(db, org, w, "assessment", a.id, "update", "product:" + k, json.dumps(o), json.dumps(n))
    opps = _opportunities_from(db, org, w, a) if a.status == "completed" else []
    if a.pta_status == "completed" and lead_id:
        _sync_paperwork(db, org, w, a)
    db.flush()
    return {"assessment": to_dict(a), "opportunities_created": [opp_dict(o) for o in opps]}


def _sync_paperwork(db, org, w, a) -> None:
    """Keep the family's Permission to Access record (bookit_paperwork) in
    step when the assessment says it's done."""
    from app.services.bookit import workflow
    p = workflow.paperwork(db, org, a.lead_id)
    if p.pta_status != "completed":
        audit(db, org, w, "paperwork", p.id, "update", "pta_status", p.pta_status, "completed", "from assessment")
        p.pta_status = "completed"
    p.pta_completed_on = p.pta_completed_on or a.pta_completed_on
    p.pta_appointment_id = p.pta_appointment_id or a.appointment_id
    p.pta_advisor = p.pta_advisor or a.advisor
    p.updated_by = w.user_id


def _opportunities_from(db: Session, org: str, w: Who, a: BookitAssessment) -> List[BookitOpportunity]:
    prods = json.loads(a.products_json or "{}")
    wanted = []
    for k in ASSESS_PRODUCTS:
        row = prods.get(k) or {}
        if row.get("status") in OPEN_NEEDS:
            wanted.append((k, row.get("quantity"), row.get("value_cents"), row.get("notes")))
    if a.spaces_needed:
        wanted.append(("spaces", a.spaces_needed, None, None))
    made = []
    for cat, qty, val, notes in wanted:
        key = "assessment:%s:%s" % (a.id, cat)
        if db.query(BookitOpportunity.id).filter(BookitOpportunity.organization_id == org,
                                                 BookitOpportunity.idempotency_key == key).first():
            continue
        o = BookitOpportunity(organization_id=org, idempotency_key=key, lead_id=a.lead_id,
                              appointment_id=a.appointment_id, assessment_id=a.id, advisor=a.advisor, category=cat,
                              quantity=qty, est_value_cents=val, identified_on=date.today(),
                              status="follow_up_required" if a.follow_up_on else "identified",
                              next_action=a.next_action, follow_up_on=a.follow_up_on, notes=notes,
                              created_by=w.user_id, updated_by=w.user_id)
        db.add(o)
        db.flush()
        audit(db, org, w, "opportunity", o.id, "create", "category", None, cat)
        made.append(o)
    return made


# ── opportunities ───────────────────────────────────────────────────────────

def opp_dict(o: BookitOpportunity) -> Dict[str, Any]:
    return {"id": o.id, "lead_id": o.lead_id, "appointment_id": o.appointment_id, "assessment_id": o.assessment_id,
            "advisor": o.advisor, "category": o.category, "label": OPP_LABELS.get(o.category, o.category),
            "quantity": o.quantity, "est_value_cents": o.est_value_cents,
            "identified_on": o.identified_on.isoformat() if o.identified_on else None, "priority": o.priority,
            "status": o.status, "next_action": o.next_action,
            "follow_up_on": o.follow_up_on.isoformat() if o.follow_up_on else None, "notes": o.notes,
            "sale_id": o.sale_id, "updated_at": o.updated_at.isoformat() + "Z" if o.updated_at else None}


def opportunities(db: Session, org: str, w: Who, lead_id: Optional[str] = None, open_only: bool = False):
    q = db.query(BookitOpportunity).filter(BookitOpportunity.organization_id == org)
    if lead_id:
        q = q.filter(BookitOpportunity.lead_id == lead_id)
    if open_only:
        q = q.filter(BookitOpportunity.status.notin_(("sold", "declined", "closed")))
    return [o for o in q.order_by(BookitOpportunity.created_at.desc()).all() if w.sees(o.advisor)]


def save_opportunity(db: Session, org: str, w: Who, body: Dict[str, Any], opp_id: Optional[str] = None,
                     appt=None) -> Dict[str, Any]:
    """Create (needs idempotency_key and a lead or appointment) or update one."""
    if opp_id:
        o = db.query(BookitOpportunity).filter(BookitOpportunity.organization_id == org,
                                               BookitOpportunity.id == opp_id).first()
        if o is None or not w.sees(o.advisor):
            raise BookitError("Not found.", 404)
        created = False
    else:
        key = _text(body.get("idempotency_key"), 120)
        if not key:
            raise BookitError("Missing idempotency key.")
        have = db.query(BookitOpportunity).filter(BookitOpportunity.organization_id == org,
                                                  BookitOpportunity.idempotency_key == key).first()
        if have is not None:
            return {"opportunity": opp_dict(have), "duplicate": True}
        cat = body.get("category")
        if cat not in OPP_LABELS:
            raise BookitError("Pick what the family needs.")
        o = BookitOpportunity(organization_id=org, idempotency_key=key, category=cat, identified_on=date.today(),
                              created_by=w.user_id, lead_id=body.get("lead_id"),
                              appointment_id=body.get("appointment_id"))
        if appt is not None:
            o.lead_id, o.appointment_id, o.advisor = appt
        o.advisor = o.advisor or w.name
        db.add(o)
        created = True
    old = opp_dict(o) if not created else {}
    if "status" in body:
        if body["status"] not in OPP_STATUSES:
            raise BookitError("Opportunity status isn't one of the choices.")
        o.status = body["status"]
    if "priority" in body:
        if body["priority"] not in PRIORITIES:
            raise BookitError("Priority isn't one of the choices.")
        o.priority = body["priority"]
    if "quantity" in body:
        o.quantity = _count(body["quantity"], "Quantity")
    if "est_value" in body:
        o.est_value_cents = cents(body["est_value"], "Estimated value") if body["est_value"] not in (None, "") else None
    if "next_action" in body:
        o.next_action = _text(body["next_action"], 300)
    if "follow_up_on" in body:
        o.follow_up_on = _day(body["follow_up_on"], "Follow-up date")
    if "notes" in body:
        o.notes = _text(body["notes"], 2000)
    if "sale_id" in body:
        o.sale_id = _text(body["sale_id"], 60)
    if "advisor" in body and body["advisor"] != o.advisor:
        if not w.manager:
            raise BookitError("Only management reassigns an opportunity.", 403)
        o.advisor = body["advisor"]
    o.updated_by = w.user_id
    db.flush()
    new = opp_dict(o)
    if created:
        audit(db, org, w, "opportunity", o.id, "create", "category", None, o.category)
    for k, v in new.items():
        if not created and k != "updated_at" and old.get(k) != v:
            audit(db, org, w, "opportunity", o.id, "update", k, old.get(k), v)
    return {"opportunity": new, "duplicate": False}


# ── production approval ─────────────────────────────────────────────────────

def can_approve(w: Who, s: BookitSale) -> bool:
    who = s.closing_advisor or s.assigned_advisor
    if w.name and who == w.name:
        return False                                      # never your own
    return w.manager or bool(w.supervisor and who in w.team)


def decide(db: Session, org: str, w: Who, sale_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
    """approve | reject (reason) | request_correction (reason)."""
    from app.services.bookit import sales as S
    s = db.query(BookitSale).filter(BookitSale.organization_id == org, BookitSale.id == sale_id).first()
    if s is None or not w.sees(s.closing_advisor, s.assigned_advisor):
        raise BookitError("Not found.", 404)
    if not can_approve(w, s):
        raise BookitError("Only a supervisor or management approves production, and never their own.", 403)
    if s.status != "closed":
        raise BookitError("Only a closed sale is approved. A pending or void one isn't production.")
    action = body.get("action")
    to = {"approve": "approved", "reject": "rejected", "request_correction": "correction_requested"}.get(action)
    if to is None:
        raise BookitError("Choose approve, reject or request a correction.")
    reason = _text(body.get("reason"), 1000)
    if to != "approved" and not reason:
        raise BookitError("Please explain why.")
    if s.amount_missing and to == "approved":
        raise BookitError("This sale has no amount yet. Request a correction instead.")
    old = s.approval_status or "pending"
    if old == to:
        return {"sale": S.to_dict(s), "duplicate": True}
    s.approval_status, s.approved_by, s.approved_at, s.approval_note = to, (w.name or w.user_name), datetime.utcnow(), reason
    audit(db, org, w, "sale", s.id, "approval", "approval_status", old, to, reason)
    who = s.closing_advisor or s.assigned_advisor
    if who:
        title = {"approved": "Sale approved", "rejected": "Sale rejected",
                 "correction_requested": "Correction requested on a sale"}[to]
        notify(db, org, who, "production_" + to, title, body=reason or "", ref_type="sale", ref_id=s.id,
               dedupe="production:%s:%s:%s" % (s.id, to, s.approved_at.isoformat()))
    db.flush()
    return {"sale": S.to_dict(s), "duplicate": False}


# ── goals ───────────────────────────────────────────────────────────────────

def goals(prog) -> Dict[str, Any]:
    g = cfg(prog).get("goals") or {}
    return {"advisors": dict(g.get("advisors") or {}), "team_cents": g.get("team_cents")}


def set_goals(db: Session, prog, w: Who, body: Dict[str, Any]) -> Dict[str, Any]:
    """Management sets monthly production goals. Nothing is invented: an
    advisor with no goal set shows no goal."""
    if not w.manager:
        raise BookitError("Management only.", 403)
    from app.services.bookit.core import team_names
    names = set(team_names(db, prog.organization_id))
    c = cfg(prog)
    g = dict(c.get("goals") or {})
    adv = dict(g.get("advisors") or {})
    for name, v in (body.get("advisors") or {}).items():
        if name not in names:
            raise BookitError("%s isn't on the team." % name)
        new = cents(v, "%s's goal" % name) if v not in (None, "") else None
        if adv.get(name) != new:
            audit(db, prog.organization_id, w, "goal", name, "update", "monthly_cents", adv.get(name), new)
        if new is None:
            adv.pop(name, None)
        else:
            adv[name] = new
    g["advisors"] = adv
    if "team" in body:
        new = cents(body["team"], "Team goal") if body["team"] not in (None, "") else None
        audit(db, prog.organization_id, w, "goal", "team", "update", "monthly_cents", g.get("team_cents"), new)
        g["team_cents"] = new
    c["goals"] = g
    save_cfg(db, prog, c)
    return goals(prog)


# ── production ──────────────────────────────────────────────────────────────

def production(db: Session, prog, w: Who, person: Optional[str] = None, today: Optional[date] = None) -> Dict[str, Any]:
    """Recorded contracts only (status closed). Approved is the subset a
    supervisor or management approved. Open opportunity value is shown on
    its own line and never added to production."""
    org = prog.organization_id
    today = today or date.today()
    names = [person] if person else ([w.name] if (w.name and not w.manager and not w.supervisor) else None)
    q = db.query(BookitSale).filter(BookitSale.organization_id == org, BookitSale.status == "closed")
    rows = [s for s in q.all() if w.sees(s.closing_advisor, s.assigned_advisor)
            and (names is None or (s.closing_advisor or s.assigned_advisor) in names)]
    week0 = today - timedelta(days=today.weekday())
    month0 = today.replace(day=1)

    def tot(xs):
        return {"count": len(xs), "gross_cents": sum(x.net_cents or 0 for x in xs),
                "approved_cents": sum(x.net_cents or 0 for x in xs if x.approval_status == "approved")}

    dated = [s for s in rows if s.sale_date]
    by_cat: Dict[str, int] = {}
    ids = [s.id for s in rows]
    if ids:
        for ln in db.query(BookitSaleLine).filter(BookitSaleLine.sale_id.in_(ids)).all():
            by_cat[ln.category] = by_cat.get(ln.category, 0) + (ln.net_cents or 0)
    by_month: Dict[str, int] = {}
    for s in dated:
        k = s.sale_date.strftime("%Y-%m")
        by_month[k] = by_month.get(k, 0) + (s.net_cents or 0)
    g = goals(prog)
    month = tot([s for s in dated if s.sale_date >= month0])
    if names and len(names) == 1:
        goal = g["advisors"].get(names[0])
    elif names is None and (w.manager or w.supervisor):
        goal = g.get("team_cents")
    else:
        goal = None
    opps = [o for o in opportunities(db, org, w, open_only=True) if names is None or o.advisor in names]
    return {"today": tot([s for s in dated if s.sale_date == today]),
            "week": tot([s for s in dated if s.sale_date >= week0]),
            "month": month, "all": tot(rows),
            "average_cents": (tot(rows)["gross_cents"] // len(rows)) if rows else None,
            "by_category": [{"category": k, "net_cents": v} for k, v in sorted(by_cat.items(), key=lambda x: -x[1])],
            "by_month": [{"month": k, "net_cents": v} for k, v in sorted(by_month.items())],
            "pending_approval": sum(1 for s in rows if (s.approval_status or "pending") == "pending"),
            "corrections_requested": sum(1 for s in rows if s.approval_status == "correction_requested"),
            "missing_amounts": sum(1 for s in rows if s.amount_missing),
            "monthly_goal_cents": goal,
            "goal_pct": (round(100.0 * month["gross_cents"] / goal, 1) if goal else None),
            "open_opportunities": len(opps),
            "open_opportunity_value_cents": sum(o.est_value_cents or 0 for o in opps)}
