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
from app.services.bookit.interactions import SYSTEM_LABELS

KIND_ORDER = {"customer": 0, "system": 1, "provider": 2, "entry": 3, "audit": 4}
ACTION_TEXT = {
    "create": "created", "update": "changed", "void": "voided", "reassign": "reassigned", "submitted": "submitted",
    "draft_saved": "draft saved", "corrected": "corrected", "official_confirmed": "official Restland record confirmed",
    "do_not_contact": "Do Not Contact applied", "wrong_number": "wrong number reported",
    "replacement_number": "replacement number recorded (needs verification)", "close": "closed",
}


def _e(at, kind: str, what: str, actor: str, record: Dict[str, Any], status: str = "", before=None, after=None,
       eid: str = "", time_kind: str = "", note: str = "", details: Optional[Dict[str, Any]] = None,
       occurred=None) -> Dict[str, Any]:
    """`what` is a plain title; `details` keeps the technical audit facts."""
    return {"at": iso_utc(at), "at_label": ct_label(at) if at else "Not recorded",
            "at_seconds": ct_label(at, seconds=True) if at else "Not recorded",
            "occurred_at": iso_utc(occurred), "occurred_label": ct_label(occurred) if occurred else None,
            "kind": kind, "what": what, "actor": actor or "Not recorded", "record": record, "status": status,
            "before": before, "after": after, "id": eid, "time_kind": time_kind, "note": note,
            "details": dict(details or {}, entry_id=eid)}


def title(entity: str, action: str, field: Optional[str], new=None) -> str:
    """Plain words an advisor understands."""
    f = (field or "")
    if entity == "walk_in":
        return "Front desk walk-in visit"
    if entity == "quote":
        from app.models.bookit_models import ASSESS_PRODUCT_LABELS as _L
        item = _L.get(f, f or "Item")
        return {"created": "%s quote recorded", "revised": "%s quote revised (earlier price kept)",
                "corrected": "%s draft quote corrected"}.get(action, "%s quote updated") % item
    if action == "do_not_contact":
        return "Do Not Contact applied"
    if action == "wrong_number":
        return "Number reported wrong"
    if action == "replacement_number":
        return "Replacement number recorded (to be verified)"
    if action == "official_confirmed":
        return "Restland record update confirmed"
    if action == "corrected":
        return "Entry corrected"
    if action == "submitted":
        return "Update submitted"
    if f in ("assigned", "assigned_to", "assigned_advisor") or action in ("reassign", "handoff"):
        return "%s reassigned" % entity.replace("_", "-").capitalize().replace("Follow-up", "Follow-up")
    if f == "urgency":
        return "Urgency changed"
    if f == "mail_status":
        return "Planning guide mailing: %s" % (new or "changed")
    if f == "ppg_channel":
        return "Planning guide delivery recorded"
    if f.startswith("pta"):
        return "Permission to Access updated"
    if entity == "sale":
        return {"create": "Sale recorded", "void": "Sale voided"}.get(action, "Sale changed")
    if entity == "note" or f == "note":
        return "Note added"
    if entity in ("referral_batch", "referral_contact", "referral"):
        return "Family Circle %s" % {"create": "started" if entity == "referral_batch" else "contact added"}.get(action, "updated")
    if entity == "assessment" or f.startswith("product:"):
        return "Needs updated"
    if entity == "service_request":
        return "Service request %s" % ("created" if action == "create" else "updated")
    if entity == "follow_up":
        return "Follow-up %s" % ("updated" if action == "update" else action.replace("_", " "))
    return "%s %s" % (entity.replace("_", " ").capitalize(), {"create": "created", "update": "updated"}.get(action, action.replace("_", " ")))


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
        out.append(_e(a.at, "audit", title(a.entity, a.action, a.field, a.new_value),
                      a.user_name if a.user_name not in (None, "", "system") else ("BookIT system" if a.source == "automation" else "Not recorded"),
                      rec_of.get(a.entity_id, {"type": a.entity, "id": a.entity_id}),
                      a.outcome or "", a.old_value, a.new_value, "audit:" + a.id,
                      "system" if (a.source == "automation") else "entry", note=a.reason or "",
                      details={"event": "%s.%s" % (a.entity, a.action), "field": a.field, "record_id": a.entity_id,
                               "source": a.source or "Not recorded (written before Dec 6)",
                               "outcome": a.outcome or "Not recorded", "recorded": ct_label(a.at, seconds=True)}))
    # platform audit: appointments, Do Not Contact
    names = {}
    for e in (db.query(AuditLogEntry).filter(AuditLogEntry.organization_id == org,
                                             AuditLogEntry.target_id.in_(appt_ids + [lead_id])).all() if appt_ids or lead_id else []):
        if e.actor_user_id not in names:
            u = db.query(User).filter(User.id == e.actor_user_id).first()
            names[e.actor_user_id] = (u.full_name or u.email) if u else "not recorded"
        act = e.action.replace("program.", "").replace("sci.", "")
        nice = {"appointment_attendance": "Attendance recorded", "appointment_cancel": "Appointment cancelled",
                "appointment_cancelled": "Appointment cancelled", "appointment_move": "Appointment rescheduled",
                "appointment_rescheduled": "Appointment rescheduled", "do_not_contact": "Do Not Contact applied",
                "appointment_reassign": "Appointment reassigned"}.get(act, act.replace("_", " ").capitalize())
        out.append(_e(e.created_at, "audit", nice, names[e.actor_user_id],
                      rec_of.get(e.target_id, {"type": e.target_type, "id": e.target_id}),
                      "succeeded", _short(e.before_state), _short(e.after_state), "log:" + e.id, "entry",
                      details={"event": e.action, "record_id": e.target_id, "recorded": ct_label(e.created_at, seconds=True)}))
    # appointments booked
    for b in bookings:
        # booked_time is the visit's own Central wall-clock time (not an instant)
        visit = b.booked_time.strftime("%b %-d, %Y at %-I:%M %p CT") if b.booked_time else "a time not recorded"
        out.append(_e(b.created_at, "system", "Appointment booked", "Booking (person not recorded)",
                      {"type": "appointment", "id": b.id}, b.status or "", None, "Visit %s" % visit, "bk:" + b.id, "system",
                      details={"event": "booking.created", "record_id": b.id}))
    # list edits made in BookIT (appointments / follow-ups): who, when, applied or waiting
    from app.models.program_models import HandoffPendingEdit as E
    for e in (db.query(E).filter(E.organization_id == org, E.row_id.in_(appt_ids + fu_ids)).all() if appt_ids or fu_ids else []):
        nice = {"assigned": "Reassigned", "outcome": "Outcome recorded", "notes": "Notes changed", "fu_result": "Follow-up result recorded",
                "done": "Follow-up marked done", "fu_date": "Follow-up date recorded"}.get(e.key, e.key.replace("_", " ").capitalize() + " changed")
        out.append(_e(e.created_at, "entry", nice, e.by_name or "Not recorded",
                      rec_of.get(e.row_id, {"type": "record", "id": e.row_id}),
                      "applied" if getattr(e, "applied_at", None) else "waiting to apply",
                      None, (e.value or "")[:120] if e.key != "done" else None, "edit:" + str(e.id), "entry",
                      details={"event": "list_edit." + e.key, "record_id": e.row_id,
                               "applied": ct_label(e.applied_at) if getattr(e, "applied_at", None) else "not yet"}))
    # notes (person or system)
    for n in db.query(LeadNote).filter(LeadNote.lead_id == lead_id).all():
        out.append(_e(n.created_at, "entry", "Note added" if n.author_user_id else "System note",
                      _name(db, n.author_user_id) if n.author_user_id else "BookIT system",
                      {"type": "family", "id": lead_id}, "", None, n.body[:600], "note:" + n.id,
                      "entry" if n.author_user_id else "system", details={"event": "note", "record_id": n.id}))
    # messages: the family's (customer time) and the system's (with what happened)
    from app.models.models import Lead
    from app.services.bookit.interactions import family_channels
    chans = family_channels(db.query(Lead).filter(Lead.id == lead_id).first())
    for t in db.query(T).filter(T.lead_id == lead_id, T.role.in_(("family", "ai", "staff"))).all():
        if t.role == "family":
            out.append(_e(t.created_at, "customer", "Family replied", "Family", {"type": "conversation", "id": t.conversation_id},
                          "received", None, (t.text or "")[:400], "turn:" + t.id, "customer",
                          details={"event": "message.inbound", "record_id": t.id}))
        else:
            ttl = {"sent": "Message handed to the provider", "blocked": "Message could not be sent",
                   "dropped": "Message not sent", "held": "Message held", "draft": "Message drafted"}.get(t.delivery or "", "Message")
            st = {"sent": "delivery not confirmed", "blocked": "blocked", "dropped": "not sent", "held": "held",
                  "draft": "draft"}.get(t.delivery or "", t.delivery or "unknown")
            out.append(_e(t.created_at, "system", ttl if t.role == "ai" else "Staff message",
                          "Appointment setter (system)" if t.role == "ai" else "Not recorded", {"type": "conversation", "id": t.conversation_id},
                          st, None, (t.text or "")[:400], "turn:" + t.id, "system",
                          note=_plain(t.reason, chans) if t.delivery in ("blocked", "dropped") else "",
                          details={"event": "message.outbound", "delivery": t.delivery or "Not recorded",
                                   "process": "appointment setter", "record_id": t.id}))
    # confirmations / reminders: planned vs sent, provider result if any
    for n in (db.query(N).filter(N.booking_id.in_(appt_ids)).all() if appt_ids else []):
        what = "%s by %s" % (n.purpose.replace("_", " ").replace("reminder 24h", "Reminder (day before)").replace("reminder 2h", "Reminder (2 hours before)").capitalize(), n.channel)
        st = {"sent": "handed to the provider", "failed": "could not be sent", "skipped": "not sent", "scheduled": "scheduled"}.get(n.status, n.status)
        if n.delivery_state:
            st += " · provider: %s" % n.delivery_state
        out.append(_e(n.sent_at or n.attempted_at or n.created_at, "provider" if n.sent_at else "system", what,
                      "Appointment messages (system)", {"type": "appointment", "id": n.booking_id}, st,
                      None, None, "an:" + n.id, "provider" if n.sent_at else "system",
                      note=_plain(n.error, chans) if n.status == "failed" else "",
                      details={"event": "appointment_message." + n.purpose, "planned": ct_label(n.due_at) if n.due_at else "Not recorded",
                               "sent": ct_label(n.sent_at) if n.sent_at else "not sent", "record_id": n.id}))
    # reviews / follow-up updates: when it happened vs when entered; corrections linked
    for i in inter:
        if i.status != "submitted":
            continue
        d = json.loads(i.data_json or "{}")
        summary = " · ".join(x for x in (d.get("contact_result"), d.get("decision"), d.get("next_action")) if x) \
            or (d.get("arrangements_reviewed") or d.get("what_said") or "")[:200]
        is_rev = i.kind == "appointment_review"
        ttl = ("Review corrected" if is_rev else "Follow-up update corrected") if i.supersedes_id else \
            ("Appointment review saved" if is_rev else "Follow-up update saved")
        out.append(_e(i.submitted_at, "entry", ttl, i.submitted_by or i.created_by or "Not recorded",
                      {"type": i.kind, "id": i.id, "corrects": i.supersedes_id}, SYSTEM_LABELS.get(i.system_state or "", ""),
                      None, summary, "int:" + i.id, "entry", occurred=i.occurred_at,
                      details={"event": i.kind + ".submitted", "record_id": i.id, "version": i.version,
                               "corrects": i.supersedes_id or "—", "recorded": ct_label(i.submitted_at, seconds=True),
                               "conversation_occurred": ct_label(i.occurred_at) if i.occurred_at else "same as recorded",
                               "official": i.official_state}))
        for ev in json.loads(i.events_json or "[]")[1:]:
            out.append(_e(_dt(ev.get("at")), "system", "Message could not be sent" if ev.get("state") == "failed"
                          else "Message status: %s" % ev.get("label", ev.get("state")), "BookIT system",
                          {"type": i.kind, "id": i.id}, ev.get("state", ""), None, ev.get("detail"),
                          "ev:%s:%s" % (i.id, ev.get("at")), "system",
                          details={"event": "messaging." + str(ev.get("state")), "record_id": i.id}))
    out.sort(key=lambda e: (e["at"] or "", -KIND_ORDER.get(e["kind"], 9), e["id"]), reverse=True)
    if before:
        out = [e for e in out if (e["at"] or "") < before]
    page = out[:max(1, min(int(limit or 50), 200))]
    return {"items": page, "more": len(out) > len(page), "next_before": page[-1]["at"] if len(out) > len(page) else None,
            "zone": "America/Chicago"}


def _name(db, user_id: Optional[str]) -> str:
    from app.models.models import User
    u = db.query(User).filter(User.id == user_id).first() if user_id else None
    return (u.full_name or u.email) if u else "Not recorded"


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


def _plain(reason: Optional[str], chans=None) -> str:
    from app.services.bookit.interactions import plain_block
    return plain_block(reason, chans)
