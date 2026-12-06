"""Front Desk Walk-In (owner's approved mockup, Dec 6).

A visitor asks where a loved one rests. The FSA types what they know and
saves; the server does the cross-referencing:

* The visitor is an ordinary family record (Lead). Matching is by normalized
  mobile / email only, inside this workspace and the same scope (practice
  families only match practice families). Names alone never link anyone.
* One trustworthy match -> the visit is linked to that family; only blank
  fields are filled in, nothing established is overwritten, and the family's
  advisor is not changed.
* Several or conflicting matches -> a new family record keeps the visit and
  the visit is flagged for review with the candidates. Nothing is merged.
* Every save carries an idempotency key: a retry or double click returns the
  first result (one visit, at most one follow-up).
* Garden, relationship, interest, source and contact answers are columns, so
  they can be filtered. Nothing here sends a message or starts a campaign.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.bookit_models import (CONTACT_METHODS, NEARBY_INTEREST, OTHER_SPACES, PERMISSION_STATUS, WALKIN_SOURCE,
                                      BookitLovedOne, BookitWalkIn)
from app.services.bookit import practice
from app.services.bookit.core import BookitError, Who, audit, ct_label, notify, team_names

RELATIONSHIPS = ("Spouse", "Daughter", "Son", "Parent", "Sibling", "Grandchild", "Grandparent", "Niece / nephew",
                 "Aunt / uncle", "Cousin", "In-law", "Friend", "Other")
CHANNEL_FIELD = {"phone": "allow_voice", "text": "allow_sms", "email": "allow_email"}
MAX_LOVED_ONES = 12


def options(db: Session, prog) -> Dict[str, Any]:
    """Choices for the form. Gardens are the names already saved here (no
    invented inventory)."""
    q = db.query(BookitLovedOne.garden).filter(BookitLovedOne.organization_id == prog.organization_id,
                                                BookitLovedOne.garden.isnot(None))
    q = practice.scope(q, BookitLovedOne.lead_id, db, prog.organization_id)
    gardens = sorted({g for (g,) in q.distinct().all() if g})
    return {"relationships": list(RELATIONSHIPS), "gardens": gardens, "other_spaces": list(OTHER_SPACES),
            "nearby_interest": list(NEARBY_INTEREST), "permission_status": list(PERMISSION_STATUS),
            "channels": list(CONTACT_METHODS)}


# ── cleaning ────────────────────────────────────────────────────────────────

def phone_e164(raw: Optional[str]) -> Optional[str]:
    """US numbers only, as +1XXXXXXXXXX. Empty -> None; anything else is an error."""
    t = (raw or "").strip()
    if not t:
        return None
    d = re.sub(r"\D", "", t)
    if len(d) == 10:
        d = "1" + d
    if len(d) != 11 or not d.startswith("1") or d[1] in "01" or d[4] in "01":
        raise BookitError("Mobile: enter a 10-digit US number, like (214) 555-0148.", 422, field="mobile")
    return "+" + d


def email_norm(raw: Optional[str]) -> Optional[str]:
    t = (raw or "").strip().lower()
    if not t:
        return None
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", t):
        raise BookitError("Email: that doesn't look like an email address.", 422, field="email")
    return t


def _text(v, n: int) -> Optional[str]:
    t = (v or "").strip() if isinstance(v, str) else ("" if v is None else str(v).strip())
    return t[:n] or None


def _one(v, allowed, label, field):
    v = (v or "").strip() or None
    if v is not None and v not in allowed:
        raise BookitError("%s: pick one of the choices." % label, 422, field=field)
    return v


def clean(body: Dict[str, Any]) -> Dict[str, Any]:
    v: Dict[str, Any] = {"first_name": _text(body.get("first_name"), 80), "last_name": _text(body.get("last_name"), 80)}
    if not v["first_name"]:
        raise BookitError("Visitor: enter their first name.", 422, field="first_name")
    if not v["last_name"]:
        raise BookitError("Visitor: enter their last name.", 422, field="last_name")
    v["phone"] = phone_e164(body.get("mobile"))
    v["email"] = email_norm(body.get("email"))
    v["contact_declined"] = bool(body.get("contact_declined"))
    if not v["phone"] and not v["email"] and not v["contact_declined"]:
        raise BookitError("Add a mobile number or email, or mark that the visitor declined to share contact information.",
                          422, field="mobile")
    loved = []
    for i, row in enumerate((body.get("loved_ones") or [])[:MAX_LOVED_ONES]):
        r = {k: _text((row or {}).get(k), 120) for k in ("deceased_name", "relationship", "garden", "section", "lot", "space")}
        if any(r.values()):
            if not (r["deceased_name"] or r["garden"]):
                raise BookitError("Loved one %d: add their name or the garden." % (i + 1), 422, field="loved_%d" % i)
            loved.append(r)
    if not loved:
        raise BookitError("Add the loved one's name or the garden.", 422, field="loved_0")
    v["loved_ones"] = loved
    v["other_spaces"] = _one(body.get("other_spaces"), OTHER_SPACES, "Other family spaces here", "other_spaces")
    v["nearby_interest"] = _one(body.get("nearby_interest"), NEARBY_INTEREST, "Interested in nearby family spaces",
                                "nearby_interest")
    v["permission_status"] = _one(body.get("permission_status"), PERMISSION_STATUS, "Contact permission",
                                  "permission_status") or "not_asked"
    chans = [c for c in (body.get("permitted_channels") or []) if c in CONTACT_METHODS]
    if v["permission_status"] != "granted":
        chans = []
    elif not chans:
        raise BookitError("Contact permission: pick which ways they said we may contact them.", 422,
                          field="permitted_channels")
    v["permitted_channels"] = chans
    v["preferred_contact"] = _one(body.get("preferred_contact"), CONTACT_METHODS, "Preferred contact", "preferred_contact")
    v["notes"] = _text(body.get("notes"), 2000)
    return v


# ── matching ────────────────────────────────────────────────────────────────

def _scope_leads(q, db: Session, org: str):
    from app.models.models import Lead
    if practice.active():
        return q.filter(Lead.is_test.is_(True), Lead.source == practice.MARK)
    return q.filter((Lead.is_test.is_(False)) | (Lead.is_test.is_(None)))


def match(db: Session, org: str, phone: Optional[str], email: Optional[str]) -> Tuple[Optional[Any], List[str], str]:
    """(lead, candidate ids, status) - status linked | new | review."""
    from app.models.models import Lead
    by_phone, by_email = set(), set()
    if phone:
        digits = phone[2:]
        q = db.query(Lead.id, Lead.phone).filter(Lead.organization_id == org, Lead.phone.isnot(None),
                                                 Lead.phone.like("%" + digits[-7:] + "%"))
        for lid, ph in _scope_leads(q, db, org).all():
            if re.sub(r"\D", "", ph or "")[-10:] == digits:
                by_phone.add(lid)
    if email:
        q = db.query(Lead.id).filter(Lead.organization_id == org, Lead.email.isnot(None),
                                     Lead.email.ilike(email))
        by_email = {lid for (lid,) in _scope_leads(q, db, org).all()}
    found = by_phone | by_email
    if not found:
        return None, [], "new"
    conflict = bool(by_phone and by_email and not (by_phone & by_email))
    if len(found) == 1 and not conflict:
        return db.query(Lead).filter(Lead.id == next(iter(found))).first(), [], "linked"
    return None, sorted(found), "review"


def _new_lead(db: Session, org: str, v: Dict[str, Any]):
    from app.models.models import Lead
    p = practice.active()
    lead = Lead(organization_id=org, first_name=v["first_name"], last_name=v["last_name"], phone=v["phone"],
                email=v["email"], is_test=p, source=practice.MARK if p else WALKIN_SOURCE)
    db.add(lead)
    db.flush()
    return lead


def _fill_blanks(lead, v: Dict[str, Any]) -> List[str]:
    """Only empty fields are filled; established values are never replaced."""
    changed = []
    for f in ("first_name", "last_name", "phone", "email"):
        if v.get(f) and not getattr(lead, f, None):
            setattr(lead, f, v[f])
            changed.append(f)
    return changed


def _permissions(lead, v: Dict[str, Any], who: str) -> List[str]:
    """Record what the visitor said. A NO is always kept; a YES only fills a
    permission nobody had recorded (never weakens an earlier refusal).
    'Not yet asked' changes nothing."""
    st = v["permission_status"]
    if st == "not_asked":
        return []
    changed = []
    for ch, col in CHANNEL_FIELD.items():
        cur = getattr(lead, col, None)
        if st == "declined" and cur is not False:
            setattr(lead, col, False)
            changed.append(col)
        elif st == "granted" and ch in v["permitted_channels"] and cur is None:
            setattr(lead, col, True)
            changed.append(col)
    if changed:
        lead.permission_source = ("front_desk_walk_in:%s" % who)[:120]
    return changed


# ── save ────────────────────────────────────────────────────────────────────

def _advisor(db: Session, prog, w: Who, wanted: Optional[str]) -> Optional[str]:
    names = team_names(db, prog.organization_id)
    wanted = (wanted or "").strip() or None
    if w.manager:
        if wanted is None:
            return w.name
        if wanted not in names and wanted != w.name:
            raise BookitError("Assigned advisor: pick someone on the team.", 422, field="assigned_advisor")
        return wanted
    if wanted not in (None, w.name):
        raise BookitError("Assigned advisor: only management can assign a walk-in to someone else.", 403,
                          field="assigned_advisor")
    return w.name


def to_dict(db: Session, wi: BookitWalkIn, lead=None) -> Dict[str, Any]:
    from app.models.models import Lead
    lead = lead or db.query(Lead).filter(Lead.id == wi.lead_id).first()
    loved = (db.query(BookitLovedOne).filter(BookitLovedOne.walk_in_id == wi.id)
             .order_by(BookitLovedOne.position).all())
    name = " ".join(x for x in ((lead.first_name if lead else ""), (lead.last_name if lead else "")) if x)
    return {"id": wi.id, "lead_id": wi.lead_id, "visitor": name or "Visitor", "phone": lead.phone if lead else None,
            "email": lead.email if lead else None, "source": wi.source,
            "visited_at": wi.visited_at.isoformat() + "Z" if wi.visited_at else None,
            "visited_label": ct_label(wi.visited_at) if wi.visited_at else None,
            "assisted_by": wi.assisted_by, "assigned_advisor": wi.assigned_advisor,
            "other_spaces": wi.other_spaces, "nearby_interest": wi.nearby_interest,
            "permission_status": wi.permission_status, "permitted_channels": json.loads(wi.permitted_channels or "[]"),
            "preferred_contact": wi.preferred_contact, "contact_declined": wi.contact_declined, "notes": wi.notes,
            "match_status": wi.match_status, "match_note": wi.match_note, "follow_up_id": wi.follow_up_id,
            "loved_ones": [{k: getattr(x, k) for k in ("id", "deceased_name", "relationship", "garden", "section", "lot",
                                                       "space")} for x in loved],
            "created_at": wi.created_at.isoformat() + "Z" if wi.created_at else None}


def save(db: Session, prog, w: Who, body: Dict[str, Any]) -> Dict[str, Any]:
    """Save one visit (and, with follow_up, exactly one linked follow-up)."""
    if w.view_only:
        raise BookitError("This login can't change anything.", 403)
    org = prog.organization_id
    key = (body.get("idempotency_key") or "").strip()
    if not key or len(key) > 120:
        raise BookitError("Missing save key - reload the form and try again.")
    have = db.query(BookitWalkIn).filter(BookitWalkIn.organization_id == org, BookitWalkIn.idempotency_key == key).first()
    if have is not None:
        return {"walk_in": to_dict(db, have), "duplicate": True, "results": ["Already saved - this is the same visit."]}
    v = clean(body)
    assigned = _advisor(db, prog, w, body.get("assigned_advisor"))
    want_fu = bool(body.get("follow_up"))
    fu_on = None
    if want_fu:
        try:
            fu_on = datetime.strptime((body.get("follow_up_on") or "").strip(), "%Y-%m-%d")
        except ValueError:
            raise BookitError("Follow-up date: pick the date.", 422, field="follow_up_on")
        if not assigned:
            raise BookitError("Assigned advisor: pick who will follow up.", 422, field="assigned_advisor")
    lead, cands, status = match(db, org, v["phone"], v["email"])
    lines: List[str] = []
    who = w.name or w.user_name
    if status == "linked":
        filled = _fill_blanks(lead, v)
        lines.append("Visit added to the existing family record (matched by %s)." % (
            "mobile" if v["phone"] and lead.phone and re.sub(r"\D", "", lead.phone)[-10:] == v["phone"][2:] else "email"))
        if filled:
            lines.append("Filled in what was missing: %s." % ", ".join(f.replace("_", " ") for f in filled))
        note = None
    else:
        lead = _new_lead(db, org, v)
        if status == "review":
            note = "Mobile or email matches %d family records; saved as a new record and flagged for review. " \
                   "Nothing was merged." % len(cands)
            lines.append(note)
        else:
            note = None
            lines.append("New family record created.")
    perm = _permissions(lead, v, who)
    wi = BookitWalkIn(organization_id=org, idempotency_key=key, lead_id=lead.id, source=WALKIN_SOURCE,
                      visited_at=datetime.utcnow(), assisted_by=who, assisted_by_user=w.user_id,
                      assigned_advisor=assigned, other_spaces=v["other_spaces"], nearby_interest=v["nearby_interest"],
                      permission_status=v["permission_status"], permitted_channels=json.dumps(v["permitted_channels"]),
                      preferred_contact=v["preferred_contact"], contact_declined=v["contact_declined"],
                      notes=v["notes"], match_status=status, match_note=note,
                      candidate_lead_ids=json.dumps(cands) if cands else None, created_by=w.user_id)
    db.add(wi)
    try:
        db.flush()
    except IntegrityError:                                # the same save arrived twice at once
        db.rollback()
        have = db.query(BookitWalkIn).filter(BookitWalkIn.organization_id == org,
                                             BookitWalkIn.idempotency_key == key).first()
        if have is None:
            raise
        return {"walk_in": to_dict(db, have), "duplicate": True, "results": ["Already saved - this is the same visit."]}
    for i, r in enumerate(v["loved_ones"]):
        db.add(BookitLovedOne(organization_id=org, walk_in_id=wi.id, lead_id=lead.id, position=i, **r))
    gardens = sorted({r["garden"] for r in v["loved_ones"] if r["garden"]})
    audit(db, org, w, "walk_in", wi.id, "create", "visit", None,
          "%s · %s" % (" / ".join(r["deceased_name"] or "?" for r in v["loved_ones"]), ", ".join(gardens) or "garden not known"),
          lead_id=lead.id, source="front_desk")
    if perm:
        audit(db, org, w, "family", lead.id, "update", "contact_permission", None,
              "%s: %s" % (v["permission_status"], ", ".join(perm)), lead_id=lead.id, source="front_desk")
    if status == "review":
        from app.services.bookit.core import MANAGEMENT
        notify(db, org, MANAGEMENT, "walk_in_review", "Walk-in visit needs a match review",
               body="%s %s - mobile/email matches %d records." % (v["first_name"], v["last_name"], len(cands)),
               ref_type="walk_in", ref_id=wi.id)
    lines.insert(0, "Visit saved %s by %s." % (ct_label(datetime.utcnow()), who))
    if want_fu:
        lines.append(_follow_up(db, prog, w, wi, lead, fu_on.date(), assigned, v))
    db.commit()
    return {"walk_in": to_dict(db, wi, lead), "duplicate": False, "results": lines}


def _follow_up(db: Session, prog, w: Who, wi: BookitWalkIn, lead, day, assigned: str, v: Dict[str, Any]) -> str:
    """Exactly one follow-up, on the family's existing follow-up road."""
    from app.services.bookit import quick
    from app.services.programs import ai_setter as S
    if day < (datetime.utcnow() - timedelta(hours=6)).date():
        raise BookitError("Follow-up date: pick today or a later date.", 422, field="follow_up_on")
    conv = S.conversation_for(db, lead)
    if conv.state == "stopped":
        return "Follow-up not created: this family asked us to stop contacting them. The visit is saved."
    rid = "FU-" + conv.id
    if conv.state == "human" and conv.next_followup_at is not None:
        wi.follow_up_id = rid
        from app.models.program_models import HandoffSheetRow as R
        rec = db.query(R).filter(R.organization_id == prog.organization_id, R.row_id == rid).first()
        owner = rec.assigned_to if rec else None
        return ("The family already has a follow-up (%s) with %s; this visit is on it. No second follow-up was made, "
                "and it was not reassigned." % (ct_label(conv.next_followup_at), owner or "its advisor"))
    garden = next((r["garden"] for r in v["loved_ones"] if r["garden"]), None)
    action = "Front desk walk-in: %s%s" % (v["loved_ones"][0]["deceased_name"] or "loved one",
                                          " (%s)" % garden if garden else "")
    r = quick.schedule_family_follow_up(db, prog, w, lead, day.isoformat(), action, assigned,
                                        ref=("walk_in", wi.id))
    wi.follow_up_id = r["follow_up_id"]
    return "Follow-up put on %s's list for %s (time not specified). No message goes to the family." % (
        r["assigned"], day.strftime("%b %-d, %Y"))


# ── reading ─────────────────────────────────────────────────────────────────

def _visible(db: Session, prog, w: Who):
    q = db.query(BookitWalkIn).filter(BookitWalkIn.organization_id == prog.organization_id)
    q = practice.scope(q, BookitWalkIn.lead_id, db, prog.organization_id)
    if not w.manager:
        q = q.filter((BookitWalkIn.assigned_advisor == w.name) | (BookitWalkIn.assisted_by_user == w.user_id))
    return q


def recent(db: Session, prog, w: Who, limit: int = 8, person: Optional[str] = None) -> Dict[str, Any]:
    q = _visible(db, prog, w)
    if person and w.manager:
        q = q.filter(BookitWalkIn.assigned_advisor == person)
    rows = q.order_by(BookitWalkIn.visited_at.desc()).limit(max(1, min(limit, 50))).all()
    return {"items": [to_dict(db, x) for x in rows]}


def search(db: Session, prog, w: Who, garden: Optional[str] = None, interest: Optional[str] = None,
           other_spaces: Optional[str] = None, source: Optional[str] = None, limit: int = 200) -> Dict[str, Any]:
    """Structured filters (garden / interest / source) - the base for later audiences.
    Lists families; it never sends anything."""
    q = _visible(db, prog, w)
    if source:
        q = q.filter(BookitWalkIn.source == source)
    if interest:
        q = q.filter(BookitWalkIn.nearby_interest == interest)
    if other_spaces:
        q = q.filter(BookitWalkIn.other_spaces == other_spaces)
    if garden:
        ids = [x for (x,) in db.query(BookitLovedOne.walk_in_id).filter(
            BookitLovedOne.organization_id == prog.organization_id, BookitLovedOne.garden.ilike(garden.strip())).all()]
        q = q.filter(BookitWalkIn.id.in_(ids or ["-"]))
    rows = q.order_by(BookitWalkIn.visited_at.desc()).limit(limit).all()
    return {"items": [to_dict(db, x) for x in rows]}


def for_family(db: Session, prog, w: Who, lead_id: str) -> Dict[str, Any]:
    from app.services.bookit.core import require_family
    require_family(db, prog, w, lead_id)
    rows = (db.query(BookitWalkIn).filter(BookitWalkIn.organization_id == prog.organization_id,
                                          BookitWalkIn.lead_id == lead_id)
            .order_by(BookitWalkIn.visited_at.desc()).all())
    return {"items": [to_dict(db, x) for x in rows]}
