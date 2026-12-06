"""One family's activity, in order (Dec 6 timestamps revision).

Every entry answers: what happened, to which record, who or what did it,
when (server time, UTC, shown in Central with CST/CDT), what changed, and
whether it worked. It reads the records BookIT already keeps - nothing is
copied, back-filled or guessed:

  bookit_audit          BookIT changes (sales, paperwork, needs, referrals,
                        reviews, follow-up updates, assignments, Do Not Contact)
  audit_log_entries     appointment moves, cancellations, attendance, DNC
  lead_notes            notes people wrote (and the system's own notes)
  conversation turns    the family's messages (customer time) and the system's
                        messages with what happened to them
  appointment notices   confirmations / reminders: planned time vs sent time
  bookit_interactions   reviews and follow-up updates: when the conversation
                        happened vs when it was entered; corrections linked
  booking_links         appointment booked (created time)

Internal staff notes are never in this feed. Ties on the same second are
ordered by kind then id, so the order never changes between loads.
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.services.bookit.core import Who, ct_label, iso_utc

KIND_ORDER = {"customer": 0, "system": 1, "provider": 2, "entry": 3, "audit": 4}
ACTION_TEXT = {
    "create": "created", "update": "changed", "void": "voided", "reassign": "reassigned", "submitted": "submitted",
    "draft_saved": "draft saved", "corrected": "corrected", "official_confirmed": "official Restland record confirmed",
    "do_not_contact": "Do Not Contact applied", "wrong_number": "wrong number reported",
    "replacement_number": "replacement number recorded (needs verification)", "close": "closed",
}


def _e(at, kind: str, what: str, actor: str, record: Dict[str, Any], status: str = "", before=None, after=None,
       eid: str = "", time_kind: str = "", note: str = "") -> Dict[str, Any]:
    return {"at": iso_utc(at), "at_label": ct_label(at, seconds=True) if at else "time not recorded",
            "kind": kind, "what": what, "actor": actor or "not recorded", "record": record, "status": status,
            "before": before, "after": after, "id": eid, "time_kind": time_kind, "note": note}


def family(db: Session, prog, w: Who, lead_id: str, limit: int = 50, before: Optional[str] = None) -> Dict[str, Any]:
    from app.models.bookit_models import (BookitAudit, BookitInteraction, BookitPaperwork, BookitReferralBatch,
                                          BookitSale, BookitServiceRequest)
    from app.models.models import AuditLogEntry, BookingLink, User
    from app.models.program_models import HandoffSheetRow as R, ProgramConversationTurn as T
    from app.models.reset_models import AppointmentNotification as N
    from app.models.work_models import LeadNote
    org = prog.organization_id
    out: List[Dict[str, Any]] = []
    bookings = db.query(BookingLink).filter(BookingLink.lead_id == lead_id).all()
    appt_ids = [b.id for b in bookings]
    fu_ids = [r for (r,) in db.query(R.row_id).filter(R.organization_id == org, R.lead_id == lead_id,
                                                       R.tab == "Follow-Ups").all()]
    inter = db.query(BookitInteraction).filter(BookitInteraction.organization_id == org,
                                               BookitInteraction.lead_id == lead_id).all()
    sales = db.query(BookitSale).filter(BookitSale.organization_id == org, BookitSale.lead_id == lead_id).all()
    batches = db.query(BookitReferralBatch).filter(BookitReferralBatch.organization_id == org,
                                                   BookitReferralBatch.origin_lead_id == lead_id).all()
    srs = db.query(BookitServiceRequest).filter(BookitServiceRequest.organization_id == org,
                                                BookitServiceRequest.lead_id == lead_id).all()
    pw = db.query(BookitPaperwork).filter(BookitPaperwork.organization_id == org, BookitPaperwork.lead_id == lead_id).first()
    related = set(appt_ids + fu_ids + [i.id for i in inter] + [s.id for s in sales] + [b.id for b in batches]
                  + [r.id for r in srs] + [lead_id] + ([pw.id] if pw else []))
    rec_of = {**{i: {"type": "appointment", "id": i} for i in appt_ids}, **{i: {"type": "follow_up", "id": i} for i in fu_ids},
              **{x.id: {"type": "sale", "id": x.id} for x in sales}, **{x.id: {"type": "six_block", "id": x.id} for x in batches},
              **{x.id: {"type": "service_request", "id": x.id} for x in srs}, **{x.id: {"type": x.kind, "id": x.id} for x in inter}}
    # BookIT audit trail
    q = db.query(BookitAudit).filter(BookitAudit.organization_id == org)
    q = q.filter((BookitAudit.lead_id == lead_id) | (BookitAudit.entity_id.in_(list(related))))
    for a in q.all():
        if a.action == "draft_saved":
            continue                                       # drafts stay out of the normal timeline
        what = "%s %s%s" % (a.entity.replace("_", " ").capitalize(), ACTION_TEXT.get(a.action, a.action.replace("_", " ")),
                            (": " + a.field.replace("_", " ")) if a.field and a.action in ("update",) else "")
        out.append(_e(a.at, "audit", what, a.user_name if a.user_name != "system" else "BookIT system",
                      rec_of.get(a.entity_id, {"type": a.entity, "id": a.entity_id}),
                      a.outcome or "", a.old_value, a.new_value, "audit:" + a.id,
                      "system" if (a.source == "automation") else "entry",
                      note=(a.reason or "") + ("" if a.source else " (source not recorded - written before Dec 6)")))
    # platform audit: appointments, Do Not Contact
    names = {}
    for e in (db.query(AuditLogEntry).filter(AuditLogEntry.organization_id == org,
                                             AuditLogEntry.target_id.in_(appt_ids + [lead_id])).all() if appt_ids or lead_id else []):
        if e.actor_user_id not in names:
            u = db.query(User).filter(User.id == e.actor_user_id).first()
            names[e.actor_user_id] = (u.full_name or u.email) if u else "not recorded"
        out.append(_e(e.created_at, "audit", e.action.replace("program.", "").replace("_", " ").capitalize(),
                      names[e.actor_user_id], rec_of.get(e.target_id, {"type": e.target_type, "id": e.target_id}),
                      "succeeded", _short(e.before_state), _short(e.after_state), "log:" + e.id, "entry"))
    # appointments booked
    for b in bookings:
        # booked_time is the visit's own Central wall-clock time (not an instant)
        visit = b.booked_time.strftime("%b %-d, %Y at %-I:%M %p CT") if b.booked_time else "a time not recorded"
        out.append(_e(b.created_at, "system", "Appointment booked for %s" % visit, "Booking",
                      {"type": "appointment", "id": b.id}, b.status or "", eid="bk:" + b.id, time_kind="system"))
    # list edits made in BookIT (appointments / follow-ups): who, when, applied or waiting
    from app.models.program_models import HandoffPendingEdit as E
    for e in (db.query(E).filter(E.organization_id == org, E.row_id.in_(appt_ids + fu_ids)).all() if appt_ids or fu_ids else []):
        out.append(_e(e.created_at, "entry", "%s set to \"%s\"" % (e.key.replace("_", " ").capitalize(), (e.value or "")[:80]),
                      e.by_name or "not recorded", rec_of.get(e.row_id, {"type": "record", "id": e.row_id}),
                      "applied %s" % ct_label(e.applied_at) if getattr(e, "applied_at", None) else "waiting to apply",
                      None, None, "edit:" + str(e.id), "entry"))
    # notes (person or system)
    for n in db.query(LeadNote).filter(LeadNote.lead_id == lead_id).all():
        out.append(_e(n.created_at, "entry", "Note", "a person" if n.author_user_id else "BookIT system",
                      {"type": "family", "id": lead_id}, "", None, n.body[:600], "note:" + n.id,
                      "entry" if n.author_user_id else "system"))
    # messages: the family's (customer time) and the system's (with what happened)
    for t in db.query(T).filter(T.lead_id == lead_id, T.role.in_(("family", "ai", "staff"))).all():
        if t.role == "family":
            out.append(_e(t.created_at, "customer", "Family wrote", "Family", {"type": "conversation", "id": t.conversation_id},
                          "received", None, (t.text or "")[:400], "turn:" + t.id, "customer"))
        else:
            st = {"sent": "sent (delivery not confirmed)", "blocked": "blocked", "dropped": "not sent",
                  "held": "held", "draft": "draft"}.get(t.delivery or "", t.delivery or "")
            out.append(_e(t.created_at, "system", "System message" if t.role == "ai" else "Staff message",
                          "Appointment setter" if t.role == "ai" else "a person", {"type": "conversation", "id": t.conversation_id},
                          st, None, (t.text or "")[:400], "turn:" + t.id, "system",
                          note=_plain(t.reason) if t.delivery in ("blocked", "dropped") else ""))
    # confirmations / reminders: planned vs sent, provider result if any
    for n in (db.query(N).filter(N.booking_id.in_(appt_ids)).all() if appt_ids else []):
        planned = "planned for %s" % ct_label(n.due_at) if n.due_at else ""
        out.append(_e(n.sent_at or n.attempted_at or n.created_at, "provider" if n.sent_at else "system",
                      "%s %s (%s)" % (n.purpose.replace("_", " ").capitalize(), n.channel, planned or "no planned time"),
                      "Appointment messages", {"type": "appointment", "id": n.booking_id},
                      (n.delivery_state or n.status) + (" " + ct_label(n.sent_at) if n.sent_at else ""),
                      eid="an:" + n.id, time_kind="provider" if n.sent_at else "system",
                      note=_plain(n.error) if n.status == "failed" else ""))
    # reviews / follow-up updates: when it happened vs when entered; corrections linked
    for i in inter:
        if i.status != "submitted":
            continue
        d = json.loads(i.data_json or "{}")
        summary = " · ".join(x for x in (d.get("contact_result"), d.get("decision"), d.get("next_action")) if x) \
            or (d.get("arrangements_reviewed") or d.get("what_said") or "")[:200]
        when = ("Conversation happened %s; " % ct_label(i.occurred_at)) if i.occurred_at else ""
        out.append(_e(i.submitted_at, "entry", ("Appointment review" if i.kind == "appointment_review" else "Follow-up update")
                      + (" (correction)" if i.supersedes_id else ""), i.submitted_by or i.created_by,
                      {"type": i.kind, "id": i.id, "corrects": i.supersedes_id}, i.system_state or "", None, summary,
                      "int:" + i.id, "entry", note=when + "recorded %s" % ct_label(i.submitted_at)))
        for ev in json.loads(i.events_json or "[]")[1:]:
            out.append(_e(_dt(ev.get("at")), "system", "Messaging: %s" % ev.get("label", ev.get("state")), "BookIT system",
                          {"type": i.kind, "id": i.id}, ev.get("state", ""), None, ev.get("detail"),
                          "ev:%s:%s" % (i.id, ev.get("at")), "system"))
    out.sort(key=lambda e: (e["at"] or "", -KIND_ORDER.get(e["kind"], 9), e["id"]), reverse=True)
    if before:
        out = [e for e in out if (e["at"] or "") < before]
    page = out[:max(1, min(int(limit or 50), 200))]
    return {"items": page, "more": len(out) > len(page), "next_before": page[-1]["at"] if len(out) > len(page) else None,
            "zone": "America/Chicago"}


def _dt(s: Optional[str]) -> Optional[datetime]:
    try:
        return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ") if s else None
    except ValueError:
        return None


def _short(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    try:
        v = json.loads(raw)
        if isinstance(v, dict):
            return ", ".join("%s: %s" % (k, v[k]) for k in list(v)[:6])[:300]
    except ValueError:
        pass
    return str(raw)[:300]


def _plain(reason: Optional[str]) -> str:
    from app.services.bookit.interactions import plain_block
    return plain_block(reason)
