"""The system contacts families, not the advisors (owner, Dec 6 1:23 AM: "I don't
want them contacting the customer on their own I want the system to do that
for them").

When a BookIT follow-up comes due, the system takes it: the family's
conversation goes back to the appointment setter as a follow-up, and the
setter's own follow-up sweep writes ONE contextual message with real times
(text and email, through the usual consent, hours and spacing checks) and
answers whatever the family writes back. Advisors get the visits it books.

Never handed to the system (a person decides):
- Do Not Contact / opted out / stopped
- the family asked for a call back
- someone passed away, wrong number, asked to stop, or says it's already handled
- a follow-up the system already took for this due date (once per due date)
If the setter can't write a good message it hands the family to a person, as it
always does - that shows in the Check-up as "The system couldn't; needs a person".

Off until the owner switches it on (bookit.system_contacts.on). At most
`daily_cap` families a day (default 25), oldest due first.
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


def run(db: Session, prog, now: Optional[datetime] = None) -> Dict[str, Any]:
    """One pass: hand today's due follow-ups to the system, up to the cap."""
    from app.models.models import Lead
    from app.models.program_models import HandoffSheetRow as R, ProgramConversation as C
    from app.services.programs import ai_setter as S
    from app.services.programs import team_board as TB
    out = {"taken": 0, "skipped": {}, "on": False}
    s = settings(prog)
    if not s["on"]:
        return out
    out["on"] = True
    now = now or datetime.utcnow()
    today = _today()
    org = prog.organization_id
    recs = {r.row_id: r for r in db.query(R).filter(R.organization_id == org, R.tab == "Follow-Ups").all()}
    taken_today = sum(1 for r in recs.values() if json.loads(r.staff_json or "{}").get(MARK_ON) == today)
    room = s["daily_cap"] - taken_today
    if room <= 0:
        out["skipped"]["daily limit reached"] = 1
        return out
    fus = [f for f in TB.work(db, prog)["follow_ups"] if f.get("open") and str(f.get("id", "")).startswith("FU-")]
    fus.sort(key=lambda f: (f.get("follow_up_on") or "0000", f.get("added") or ""))
    for f in fus:
        if room <= 0:
            break
        rid = f["id"]
        rec = recs.get(rid)
        if rec is None:
            continue
        snap = json.loads(rec.staff_json or "{}")
        due = f.get("follow_up_on") or today
        if snap.get(MARK) == due:
            continue                                     # once per due date
        conv = db.query(C).filter(C.id == rid[3:], C.organization_id == org).first()
        lead = db.query(Lead).filter(Lead.id == conv.lead_id).first() if conv else None
        why = eligible(f, conv, lead, today)
        if why:
            out["skipped"][why] = out["skipped"].get(why, 0) + 1
            continue
        reason = "BookIT follow-up due %s%s" % (due, (": " + f["why"]) if f.get("why") else "")
        conv.state = "waiting_future"
        conv.next_followup_at = now
        conv.followup_reason = reason[:250]
        conv.followups_sent = min(int(conv.followups_sent or 0), S.MAX_FOLLOWUPS - 1)
        conv.handoff_reason = None
        conv.owner_changed_at, conv.owner_changed_by = now, "BookIT system follow-up"
        conv.owner_note = "The system is following up (BookIT)"
        S._turn(db, conv, "system", None, action="owner_ai", reason="BookIT: the system takes this follow-up (due %s)"
                % due)
        snap[MARK], snap[MARK_ON] = due, today
        rec.staff_json = json.dumps(snap)
        out["taken"] += 1
        room -= 1
    db.commit()
    return out


def run_all(db: Session, now: Optional[datetime] = None) -> Dict[str, Any]:
    from app.models.program_models import OutreachProgram
    res = {}
    for prog in db.query(OutreachProgram).all():
        if is_on(prog):
            try:
                res[prog.organization_id] = run(db, prog, now)
            except Exception:                            # noqa: BLE001 - the next pass tries again
                db.rollback()
                raise
    return res
