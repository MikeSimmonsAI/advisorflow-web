"""The system contacts families, not the advisors (owner, Dec 6).

1:23 AM: "I don't want them contacting the customer on their own I want the
system to do that for them". 7:45 AM: the advisors write each follow-up; the
system reads what they wrote (and what the family said) and writes the real
message, and the system sends it. The no-show rebook message is written the
same way from what the advisor recorded about that no-show.

Both go through the appointment setter's follow-up sweep, so consent, message
hours, spacing, Do Not Contact, the sender name and "only with real times"
all apply. Advisors never send.
"""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

DEFAULT_CAP = 25
MARK = "_system_checkin"        # the due date the system took (staff_json, server-only key)
MARK_ON = "_system_checkin_on"  # the Central day it took it
NO_HAND = ("callback_requested", "stopped", "closed", "booked")


def settings(prog) -> Dict[str, Any]:
    try:
        bk = (json.loads(getattr(prog, "booking_policy_json", None) or "{}").get("bookit") or {})
    except ValueError:
        bk = {}
    sc = bk.get("system_contacts") or {}
    try:
        cap = max(0, min(200, int(sc.get("daily_cap", DEFAULT_CAP))))
    except (TypeError, ValueError):
        cap = DEFAULT_CAP
    return {"on": bool(sc.get("on")), "daily_cap": cap}


def is_on(prog) -> bool:
    return settings(prog)["on"]


def _today() -> str:
    from app.services.bookit.checkup import _ct_now
    return _ct_now().date().isoformat()


def eligible(f: Dict[str, Any], conv, lead, today: str) -> Optional[str]:
    """None when the system may take this follow-up, else the reason it won't."""
    from app.services.bookit.checkup import follow_up as classify
    if not f.get("open") or f.get("done"):
        return "closed"
    due = f.get("follow_up_on") or ""
    if due and due > today:
        return "not due"
    if conv is None or lead is None:
        return "no conversation"
    if (getattr(lead, "status", None) or "").lower() == "dnc":
        return "do not contact"
    if conv.state in NO_HAND:
        return "family asked for a call back" if conv.state == "callback_requested" else "not open"
    v = classify(f, today)
    if v and v["kind"] in ("care", "handled"):
        return v["label"]
    return None


NOSHOW_TAG = "No-show [%s]"    # followup_reason prefix: the booking it belongs to


def hand_over(db: Session, prog, lead, reason: str, when: datetime, actor: str) -> Optional[str]:
    """Give the family's conversation to the system with what to say. The
    appointment setter's follow-up sweep writes the message from `reason` and
    the family's own words, and sends it (consent, hours, spacing, Do Not
    Contact and sender name all checked there). Returns why not, or None."""
    from app.services.programs import ai_setter as S
    if lead is None:
        return "no family record"
    if (getattr(lead, "status", None) or "").lower() in ("dnc", "do_not_contact", "opted_out"):
        return "the family asked not to be contacted"
    conv = S.conversation_for(db, lead)
    if conv.state == "stopped":
        return "the family asked us to stop"
    now = datetime.utcnow()
    conv.state = "waiting_future"
    conv.next_followup_at = when
    conv.followup_reason = reason[:3000]
    conv.followups_sent = min(int(conv.followups_sent or 0), S.MAX_FOLLOWUPS - 1)
    conv.handoff_reason = None
    conv.owner_changed_at, conv.owner_changed_by = now, actor[:120]
    conv.owner_note = "The system writes and sends this (BookIT)"
    S._turn(db, conv, "system", None, action="owner_ai", reason=("BookIT: " + reason)[:500])
    return None


def advisor_note(db: Session, prog, w_name: str, is_manager: bool, row_id: str, note: str) -> Dict[str, Any]:
    """Owner, Dec 6 7:45 AM: the advisor writes each follow-up; the system
    writes the actual message from it and sends it. Advisors never send."""
    from app.models.models import Lead
    from app.models.program_models import HandoffSheetRow as R
    from app.services.bookit.core import BookitError
    note = (note or "").strip()
    if len(note) < 5:
        raise BookitError("Write what the family should hear.")
    if not is_on(prog):
        raise BookitError("System messages are switched off. Ask management.", 409)
    org = prog.organization_id
    rec = db.query(R).filter(R.organization_id == org, R.row_id == row_id, R.tab == "Follow-Ups").first()
    if rec is None or rec.lead_id is None:
        raise BookitError("That follow-up is no longer on the list.", 404)
    if not is_manager and (rec.assigned_to or "") != w_name:
        raise BookitError("That one isn't assigned to you.", 403)
    lead = db.query(Lead).filter(Lead.id == rec.lead_id).first()
    who = w_name or "the advisor"
    reason = ("The family's advisor %s worked this follow-up and wrote what the family should hear: \"%s\". "
              "Write the message from that, in a warm, plain voice, true to what the advisor wrote and to what "
              "the family last said. Don't add promises the advisor didn't make. Offer times if it's about meeting."
              % (who, note[:1500]))
    why = hand_over(db, prog, lead, reason, datetime.utcnow(), "BookIT advisor note: %s" % who)
    if why:
        raise BookitError("The system can't message this family: %s." % why)
    snap = json.loads(rec.staff_json or "{}")
    today = _today()
    notes = list(snap.get("_family_notes") or [])[-19:]
    notes.append({"on": datetime.utcnow().isoformat(timespec="minutes"), "by": who, "note": note[:1500]})
    snap["_family_notes"] = notes
    snap[MARK] = max(snap.get(MARK) or "", today)
    snap[MARK_ON] = today
    rec.staff_json = json.dumps(snap)
    db.commit()
    return {"ok": True, "notes": notes}


def no_show_reason(db: Session, booking) -> str:
    """What the advisor recorded about a no-show, for the system to write from."""
    from app.models.bookit_models import BookitDisposition as D
    d = db.query(D).filter(D.appointment_id == booking.id).first()
    bits = []
    if d is not None:
        for label, v in (("why", d.noshow_reason), ("what was tried", d.contact_attempt),
                         ("notes", d.final_notes), ("next step", d.next_action)):
            if v:
                bits.append("%s: %s" % (label, str(v)[:600]))
    recorded = ("; ".join(bits)) if bits else "nothing beyond the no-show"
    return ((NOSHOW_TAG % booking.id) + " - the family missed their visit. The advisor recorded %s. "
            "Write one kind message that fits what actually happened (if they called or texted that something "
            "came up, acknowledge it; if we never heard from them, simply say we missed them). Never blame. "
            "Offer new times: at Restland, by phone, or at their home." % recorded)
