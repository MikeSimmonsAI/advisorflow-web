"""Quote & outcome per reviewed item (owner's approved drawer, Dec 6).

Three separate questions, never inferred from each other:
  * Does the family have this?  -> the assessment row's `has` (yes/no/na/None)
  * Was an offer made?           -> BookitQuote.offered (True/False/None)
  * Did it sell?                 -> BookitQuote.outcome (yes/no/pending/None)

History: a saved revision is never edited. Saving changes to it makes a new
revision (supersedes_id -> the old one), so every earlier offer and price
stays. A draft revision is corrected in place.

Sales: a "yes" saved revision records a sale through the existing Sales path,
one per item per appointment (idempotency key), prefilled with the family,
appointment, advisor, item, final amount and sale date. Revenue comes only
from that sale; the quoted amount is never revenue.

Follow-up: a saved "no" or "pending" with a follow-up date uses the existing
appointment follow-up (one per family; an open follow-up is reused, never
duplicated). Nothing here messages a family or changes a price on its own.
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.models.bookit_models import (ASSESS_PRODUCT_LABELS, QUOTE_OUTCOMES, QUOTE_REASONS, BookitQuote, BookitSale)
from app.services.bookit.core import BookitError, Who, audit, ct_label

ITEMS = ("space", "vault", "memorial", "memorial_additions", "opening_closing", "paf", "travel", "funeral",
         "cremation")
TEXT_FIELDS = (("offer_name", 200), ("offer_details", 2000), ("reason_detail", 2000), ("next_step", 2000),
               ("pricing_notes", 2000), ("no_offer_notes", 2000), ("contract_ref", 120))
MONEY_FIELDS = ("quoted_cents", "target_cents", "final_cents")
DATE_FIELDS = ("quote_date", "follow_up_on", "sale_date")
COMPARE = ("offered", "no_offer_notes", "offer_name", "offer_details", "quoted_cents", "quote_date", "outcome",
           "reason", "reason_detail", "target_cents", "next_step", "follow_up_on", "assigned_advisor", "pricing_notes",
           "final_cents", "sale_date", "contract_ref")


FIELD_OF = {"Quoted amount": "quoted_amount", "Family's target price": "target_amount",
            "Final sale amount": "final_amount", "Quote date": "quote_date", "Follow-up date": "follow_up_on",
            "Sale date": "sale_date"}


def money(v, label: str) -> Optional[int]:
    """Dollars -> cents. Empty stays empty (None); 0 is a real zero."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    t = str(v).strip().replace("$", "").replace(",", "")
    if not re.fullmatch(r"\d+(\.\d{1,2})?", t):
        raise BookitError("%s: enter an amount like 2,495.00." % label, 422, field=FIELD_OF.get(label, label))
    return int(round(float(t) * 100))


def day(v, label: str) -> Optional[date]:
    if v in (None, ""):
        return None
    try:
        return datetime.strptime(str(v)[:10], "%Y-%m-%d").date()
    except ValueError:
        raise BookitError("%s: pick a date." % label, 422, field=FIELD_OF.get(label, label))


def summary(q: Optional[BookitQuote]) -> Optional[str]:
    """One plain line for history: offer · price · outcome (· final)."""
    if q is None:
        return None
    if q.offered is False:
        return "No offer made" + (": " + q.no_offer_notes if q.no_offer_notes else "")
    parts = [q.offer_name or "Offer not named",
             ("$" + format(q.quoted_cents / 100, ",.2f")) if q.quoted_cents is not None else "no amount",
             status_of(q)[1]]
    if q.outcome == "yes" and q.final_cents is not None:
        parts.append("final $" + format(q.final_cents / 100, ",.2f"))
    if q.outcome == "no" and q.reason:
        parts.append(q.reason)
    return " · ".join(parts)


def status_of(q: Optional[BookitQuote]) -> Tuple[str, str]:
    if q is None or q.offered is None:
        return "not_quoted", "Not quoted"
    if q.offered is False:
        return "not_offered", "No offer made"
    if q.state == "draft":
        return "draft", "Draft quote"
    return {"yes": ("sold", "Sold"), "no": ("not_sold", "Quoted · Not sold"),
            "pending": ("pending", "Quoted · Pending")}.get(q.outcome or "", ("draft", "Draft quote"))


def to_dict(q: Optional[BookitQuote]) -> Optional[Dict[str, Any]]:
    if q is None:
        return None
    st, lbl = status_of(q)
    d = {k: getattr(q, k) for k in ("id", "appointment_id", "lead_id", "item", "revision", "supersedes_id", "state",
                                    "current", "offered", "no_offer_notes", "offer_name", "offer_details",
                                    "quoted_cents", "outcome", "reason", "reason_detail", "target_cents", "next_step",
                                    "assigned_advisor", "pricing_notes", "final_cents", "contract_ref", "sale_id",
                                    "follow_up_id", "advisor")}
    for k in DATE_FIELDS:
        v = getattr(q, k)
        d[k] = v.isoformat() if v else None
    d.update(status=st, status_label=lbl, label=ASSESS_PRODUCT_LABELS.get(q.item, q.item),
             created_at=q.created_at.isoformat() + "Z" if q.created_at else None,
             created_label=ct_label(q.created_at) if q.created_at else None)
    return d


def _thread(db: Session, org: str, appt: str, item: str) -> List[BookitQuote]:
    return (db.query(BookitQuote).filter(BookitQuote.organization_id == org, BookitQuote.appointment_id == appt,
                                         BookitQuote.item == item).order_by(BookitQuote.revision).all())


def item_view(db: Session, org: str, appt: str, item: str) -> Dict[str, Any]:
    t = _thread(db, org, appt, item)
    cur = next((q for q in reversed(t) if q.current), t[-1] if t else None)
    st, lbl = status_of(cur)
    return {"item": item, "label": ASSESS_PRODUCT_LABELS[item], "status": st, "status_label": lbl,
            "quote": to_dict(cur), "history": [to_dict(q) for q in reversed(t) if q.state == "saved"]}


def for_appointment(db: Session, prog, w: Who, appt: str) -> Dict[str, Any]:
    from app.services.bookit import assessment as AS, workflow
    workflow.appointment(db, prog, w, appt)                      # access check (404 if not theirs)
    a = AS.get(db, prog.organization_id, appt)
    prods = json.loads(a.products_json or "{}") if a else {}
    items = []
    for k in ITEMS:
        v = item_view(db, prog.organization_id, appt, k)
        v["has"] = (prods.get(k) or {}).get("has")               # None stays None - never defaulted to No
        items.append(v)
    return {"items": items, "assessment_version": a.version if a else None,
            "reasons": list(QUOTE_REASONS), "outcomes": list(QUOTE_OUTCOMES)}


def open_for_family(db: Session, prog, lead_id: str) -> List[Dict[str, Any]]:
    """Unsold and pending quotes for a family (the follow-up shows these)."""
    rows = (db.query(BookitQuote).filter(BookitQuote.organization_id == prog.organization_id,
                                         BookitQuote.lead_id == lead_id, BookitQuote.current.is_(True),
                                         BookitQuote.state == "saved", BookitQuote.offered.is_(True),
                                         BookitQuote.outcome.in_(("no", "pending")))
            .order_by(BookitQuote.created_at).all())
    out = []
    for q in rows:
        v = item_view(db, prog.organization_id, q.appointment_id, q.item)
        v["appointment_id"] = q.appointment_id
        v["has"] = _has_now(db, prog.organization_id, q.appointment_id, q.item)
        out.append(v)
    return out


def _clean(body: Dict[str, Any], who_names: List[str]) -> Dict[str, Any]:
    v: Dict[str, Any] = {}
    off = body.get("offered")
    v["offered"] = None if off in (None, "") else (off is True or str(off).lower() in ("yes", "true", "1"))
    for f, n in TEXT_FIELDS:
        t = (body.get(f) or "").strip()
        v[f] = t[:n] or None
    v["quoted_cents"] = money(body.get("quoted_amount"), "Quoted amount")
    v["target_cents"] = money(body.get("target_amount"), "Family's target price")
    v["final_cents"] = money(body.get("final_amount"), "Final sale amount")
    v["quote_date"] = day(body.get("quote_date"), "Quote date")
    v["follow_up_on"] = day(body.get("follow_up_on"), "Follow-up date")
    v["sale_date"] = day(body.get("sale_date"), "Sale date")
    o = body.get("outcome") or None
    if o is not None and o not in QUOTE_OUTCOMES:
        raise BookitError("Did it sell: pick Yes, No or Pending.", 422, field="outcome")
    v["outcome"] = o
    r = body.get("reason") or None
    if r is not None and r not in QUOTE_REASONS:
        raise BookitError("Why didn't it sell: pick one of the choices.", 422, field="reason")
    v["reason"] = r
    a = (body.get("assigned_advisor") or "").strip() or None
    if a is not None and who_names and a not in who_names:
        raise BookitError("Assigned advisor: pick someone on the team.", 422, field="assigned_advisor")
    v["assigned_advisor"] = a
    if v["offered"] is not True:                                 # never quoted: nothing about a price or sale
        for f in ("offer_name", "offer_details", "quoted_cents", "quote_date", "outcome", "reason", "reason_detail",
                  "target_cents", "next_step", "follow_up_on", "assigned_advisor", "pricing_notes", "final_cents",
                  "sale_date", "contract_ref"):
            v[f] = None
    else:
        v["no_offer_notes"] = None
        if v["outcome"] != "no":
            v["reason"] = v["reason_detail"] = v["target_cents"] = None
        if v["outcome"] != "yes":
            v["final_cents"] = v["sale_date"] = v["contract_ref"] = None
        if v["outcome"] not in ("no", "pending"):
            v["follow_up_on"] = v["assigned_advisor"] = v["next_step"] = None
        if v["outcome"] == "no":
            v["next_step"] = None
    return v


def missing(v: Dict[str, Any]) -> List[Tuple[str, str]]:
    """What a finished (not draft) quote needs: (field, message)."""
    out: List[Tuple[str, str]] = []
    if v["offered"] is None:
        out.append(("offered", "Say whether an offer was made."))
        return out
    if v["offered"] is False:
        return out
    if not v["offer_name"]:
        out.append(("offer_name", "Say what you offered."))
    if v["quoted_cents"] is None:
        out.append(("quoted_amount", "Enter the quoted amount."))
    if v["quote_date"] is None:
        out.append(("quote_date", "Pick the quote date."))
    if not v["outcome"]:
        out.append(("outcome", "Say whether it sold."))
    if v["outcome"] == "yes":
        if v["final_cents"] is None:
            out.append(("final_amount", "Enter the final sale amount."))
        if v["sale_date"] is None:
            out.append(("sale_date", "Pick the sale date."))
    if v["outcome"] == "no" and not v["reason"]:
        out.append(("reason", "Say why it didn't sell."))
    return out


def save(db: Session, prog, w: Who, appt: str, item: str, body: Dict[str, Any]) -> Dict[str, Any]:
    """Save details for one item. `base_id` = the revision the caller opened
    (None if none); if someone saved since, the save is refused (409) and
    nothing is changed. Incomplete details are kept as a draft."""
    from app.services.bookit import core, workflow
    if w.view_only:
        raise BookitError("This login can't change anything.", 403)
    if item not in ITEMS:
        raise BookitError("Unknown item.", 404)
    org = prog.organization_id
    b, owner = workflow.appointment(db, prog, w, appt)
    names = core.team_names(db, org) + ([w.name] if w.name else [])
    v = _clean(body, names)
    t = _thread(db, org, appt, item)
    cur = next((q for q in reversed(t) if q.current), None)
    base = body.get("base_id") or None
    if (cur.id if cur else None) != base:
        raise BookitError("This item was saved by someone else since you opened it. Close it and open it again "
                          "to see their changes; nothing was saved.", 409)
    if v["outcome"] in ("no", "pending") and v["assigned_advisor"] is None:
        v["assigned_advisor"] = owner or w.name
    if not w.manager and v["assigned_advisor"] not in (None, w.name, owner):
        raise BookitError("Assigned advisor: only management can assign someone else.", 403, field="assigned_advisor")
    gaps = missing(v)
    state = "draft" if gaps else "saved"
    label = ASSESS_PRODUCT_LABELS[item]
    lines: List[str] = []
    # Ownership staged in the drawer is saved with Save details (and only then).
    has_out = _has_now(db, org, appt, item)
    if "has" in body and (body.get("has") or None) != has_out:
        from app.services.bookit import assessment as AS
        r = AS.save(db, prog, w, appt, b.lead_id, owner, {"products": {item: {"has": body.get("has") or None}},
                                                        "version": body.get("assessment_version")})
        has_out = (r["assessment"]["products"].get(item) or {}).get("has")
        lines.append("Does the family have this: %s." % {"yes": "Yes", "no": "No", "na": "Not applicable"}.get(has_out, "not answered"))
    quote_same = cur is not None and all(getattr(cur, k) == v[k] for k in COMPARE) and cur.state == state
    if quote_same or (cur is None and v["offered"] is None):
        db.commit()
        out = item_view(db, org, appt, item)
        out["has"] = has_out
        done = ["%s details saved %s by %s." % (label, ct_label(datetime.utcnow()), w.name or w.user_name)] + lines \
            if lines else ["Nothing changed."]
        return {"item": out, "unchanged": not lines, "saved": "saved", "missing": [m for _, m in gaps] if cur else [],
                "fields": {f: m for f, m in gaps} if cur else {}, "results": done,
                "assessment_version": _assess_version(db, org, appt)}
    if cur is not None and cur.state == "draft":
        q, action = cur, "corrected"                             # a draft is corrected in place
    else:
        q = BookitQuote(organization_id=org, appointment_id=appt, lead_id=b.lead_id, item=item,
                        revision=(t[-1].revision + 1) if t else 1, supersedes_id=cur.id if cur else None)
        if cur is not None:
            cur.current = False
            q.sale_id, q.follow_up_id = cur.sale_id, cur.follow_up_id
        db.add(q)
        action = "revised" if cur is not None else "created"
    for k in COMPARE:
        setattr(q, k, v[k])
    q.state, q.current, q.advisor, q.created_by = state, True, w.name or w.user_name, w.user_id
    if action == "corrected":
        q.created_at = datetime.utcnow()
    db.flush()
    audit(db, org, w, "quote", q.id, action, item, summary(cur) if cur else None, summary(q), lead_id=b.lead_id)
    lines = ["%s details saved %s by %s%s." % (label, ct_label(datetime.utcnow()), w.name or w.user_name,
                                                " as a draft" if state == "draft" else "")] + lines
    if state == "draft" and v["offered"] is not None:
        lines.append("To finish: " + " ".join(m for _, m in gaps))
    sale = None
    if state == "saved" and v["outcome"] == "yes":
        sale, msg = _sale(db, prog, w, b, q, label)
        lines.append(msg)
    if state == "saved" and v["outcome"] in ("no", "pending") and v["follow_up_on"]:
        lines.append(_follow_up(db, prog, w, appt, q, label))
    db.commit()
    out = item_view(db, org, appt, item)
    out["has"] = has_out
    return {"item": out, "saved": state, "action": action, "results": lines,
            "missing": [m for _, m in gaps], "fields": {f: m for f, m in gaps},
            "sale": sale, "assessment_version": _assess_version(db, org, appt)}


def _has_now(db: Session, org: str, appt: str, item: str) -> Optional[str]:
    from app.services.bookit import assessment as AS
    a = AS.get(db, org, appt)
    return ((json.loads(a.products_json or "{}").get(item) or {}).get("has")) if a else None


def _assess_version(db: Session, org: str, appt: str) -> Optional[int]:
    from app.services.bookit import assessment as AS
    a = AS.get(db, org, appt)
    return a.version if a else None


def _sale(db: Session, prog, w: Who, b, q: BookitQuote, label: str):
    """One sale per item per appointment, through the existing Sales path."""
    from app.services.bookit import sales, workflow
    key = "quote:%s:%s" % (q.appointment_id, q.item)
    have = db.query(BookitSale).filter(BookitSale.organization_id == prog.organization_id,
                                       BookitSale.idempotency_key == key).first()
    if have is not None:
        q.sale_id = have.id
        if have.net_cents != q.final_cents:
            return ({"id": have.id, "net_cents": have.net_cents, "duplicate": True},
                    "A sale for this item is already recorded at $%s. It was not changed; correct it in Sales & Revenue "
                    "if the final amount changed." % format(have.net_cents / 100, ",.2f"))
        return {"id": have.id, "net_cents": have.net_cents, "duplicate": True}, "Linked to the sale already recorded."
    att = workflow.attribution(db, prog, b.lead_id, b.id)
    body = {"idempotency_key": key, "status": "closed",
            "lines": [{"category": label, "quantity": 1, "unit_price": "%.2f" % (q.final_cents / 100),
                       "description": q.offer_name}],
            "sale_date": q.sale_date.isoformat(), "contract_ref": q.contract_ref,
            "notes": "From the %s quote (quoted $%s on %s)." % (label, format((q.quoted_cents or 0) / 100, ",.2f"),
                                                                 q.quote_date.isoformat() if q.quote_date else "?")}
    r = sales.record(db, prog.organization_id, w, body, att)
    q.sale_id = r["sale"]["id"]
    return ({"id": q.sale_id, "net_cents": r["sale"].get("net_cents"), "duplicate": r["duplicate"]},
            "Sale recorded in Sales & Revenue: $%s." % format(q.final_cents / 100, ",.2f"))


def _follow_up(db: Session, prog, w: Who, appt: str, q: BookitQuote, label: str) -> str:
    """Use the family's existing follow-up; make one only if none is open."""
    from app.services.bookit import quick
    from app.services.programs import ai_setter as S
    from app.models.models import Lead
    lead = db.query(Lead).filter(Lead.id == q.lead_id).first() if q.lead_id else None
    if lead is None:
        return "Follow-up not scheduled: this appointment isn't linked to a family record."
    conv = S.conversation_for(db, lead)
    if conv.state == "human" and conv.next_followup_at is not None:
        # One follow-up per family: this quote joins the open one.
        q.follow_up_id = "FU-" + conv.id
        msg = "The family already has a follow-up (%s); this quote is on it. No second follow-up was made." \
            % ct_label(conv.next_followup_at)
        return msg + " " + quick.assign_follow_up(db, prog, w, q.follow_up_id, q.assigned_advisor)
    try:
        r = quick.schedule_follow_up(db, prog, w, appt, q.follow_up_on.isoformat(),
                                     "%s quote: %s" % (label, q.offer_name or "follow up"),
                                     assign_to=q.assigned_advisor)
        q.follow_up_id = r.get("follow_up_id")
        return "Follow-up put on %s's list for %s (time not specified). No message goes to the family." % (
            r.get("assigned") or "the advisor", q.follow_up_on.strftime("%b %-d, %Y"))
    except BookitError as e:
        return "Follow-up not scheduled: %s The quote is saved." % e


def ownership(db: Session, prog, w: Who, appt: str, item: str, value: Optional[str], version) -> Dict[str, Any]:
    """Does the family have this? Saved on its own, through the assessment."""
    from app.services.bookit import assessment as AS, workflow
    if item not in ITEMS:
        raise BookitError("Unknown item.", 404)
    b, owner = workflow.appointment(db, prog, w, appt)
    r = AS.save(db, prog, w, appt, b.lead_id, owner, {"products": {item: {"has": value}}, "version": version})
    db.commit()
    return {"has": (r["assessment"]["products"].get(item) or {}).get("has"), "assessment_version": r["assessment"]["version"]}
