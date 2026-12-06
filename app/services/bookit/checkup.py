"""Check-up (owner, Dec 6 1 AM): were the no-shows real, and did we follow up?

Live version of the Dec 6 review. Every past visit and every unfinished
follow-up is sorted by what is actually recorded: the outcome, the advisor's
notes, and the family's own texts/emails (Reply) from 3 days before to 2 days
after the visit. Nothing is guessed: when the record can't tell, it says so.

Visits
- Real no-show: No-Show with notes that say what was tried (called, voicemail...)
- No proof: No-Show with no notes, or a note that only says "no show"
- Not a real no-show: the notes or the family say not interested / do not
  contact / wrong family / lives elsewhere / asked to move it
- We may have missed them: the family wrote that they were waiting, or that
  our call didn't happen
- Never updated: the visit is over and no outcome was recorded

Follow-ups (open ones only)
- Passed away / asked to stop / wrong number: needs care, not a routine call
- Already handled by someone else: the family says so
- Family replied, nobody answered
- Tried, not finished: a result was written but no next date and not closed
- No attempt recorded
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

WAITING = re.compile(r"(i was waiting|we were waiting|waiting for|i'?m here|we'?re here|i am here|arrived|where are you|"
                     r"supposed to be at|no one (came|showed|called)|nobody (came|showed|called)|didn'?t call|"
                     r"did not call|never called|no one showed up|nobody showed up)", re.I)
MOVE = re.compile(r"(resched|move (it|the)|another time|can'?t make|cannot make|change the time)", re.I)
NOT_INTERESTED = re.compile(r"(not interested|don'?t want to be contacted|do not contact|stop contacting|"
                            r"no longer interested|decided not to)", re.I)
WRONG = re.compile(r"(wrong number|wrong person|don'?t have anybody|do not have anybody|no one (of ours|buried))", re.I)
AWAY = re.compile(r"(lives? in|resident(s)? (at|in)|out of state|next year|moved to)", re.I)
TRIED = re.compile(r"(call|voicemail|vm\b|left (a )?message|text|no answer|not answering|number does not|"
                   r"phone|emailed|reached)", re.I)
PASSED = re.compile(r"(passed away|has passed|died|deceased|is buried|was buried|been dead|buried at)", re.I)
STOP = re.compile(r"(^\s*stop\b|don'?t send|do not send|please stop|decided not to|harass|leave (me|us) alone|"
                  r"not interested|piece of)", re.I)
HANDLED = re.compile(r"(already (did|done|took care|completed|have)|we (just )?met with|i met with|met at restland with|"
                     r"working with|is handling|taking care of our business with|found the documents)", re.I)


def _ct_now() -> datetime:
    from zoneinfo import ZoneInfo
    return datetime.now(ZoneInfo("America/Chicago")).replace(tzinfo=None)


def _to_ct(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    from zoneinfo import ZoneInfo
    if dt.tzinfo is None:
        from datetime import timezone
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(ZoneInfo("America/Chicago")).replace(tzinfo=None)


def _start(a: Dict[str, Any]) -> Optional[datetime]:
    try:
        return datetime.strptime("%s %s" % (a.get("date"), (a.get("time") or "00:00")[:5]), "%Y-%m-%d %H:%M")
    except (TypeError, ValueError):
        return None


def _family_msgs(db: Session, lead_ids: List[str], since: datetime) -> Dict[str, List[Dict[str, Any]]]:
    from app.models.models import Reply
    out: Dict[str, List[Dict[str, Any]]] = {}
    if not lead_ids:
        return out
    for i in range(0, len(lead_ids), 500):
        for r in db.query(Reply).filter(Reply.lead_id.in_(lead_ids[i:i + 500]), Reply.received_at >= since).all():
            out.setdefault(r.lead_id, []).append({"at": _to_ct(r.received_at), "body": (r.body or "").strip()})
    return out


def _quote(s: str, n: int = 160) -> str:
    s = re.sub(r"\s+", " ", s or "").strip()
    return s if len(s) <= n else s[:n - 1] + "…"


def visit(a: Dict[str, Any], msgs: List[Dict[str, Any]]) -> Optional[Dict[str, str]]:
    """Sort one past visit. None when it's fine (Showed / Cancelled / Rescheduled)."""
    out = (a.get("outcome") or "").strip()
    notes = (a.get("notes") or "").strip()
    st = _start(a)
    near = [m for m in msgs if st and m["at"] and st - timedelta(days=3) <= m["at"] <= st + timedelta(days=2)]
    after = [m for m in near if m["at"] >= st - timedelta(hours=1)]
    waiting = next((m for m in after if WAITING.search(m["body"])), None)
    moved = next((m for m in near if m["at"] < st + timedelta(hours=1) and MOVE.search(m["body"])), None)
    if out.lower().startswith("no-show") or out.lower().startswith("no show"):
        if waiting:
            return {"kind": "missed", "label": "We may have missed them", "why": "Family: \"%s\"" % _quote(waiting["body"]),
                    "todo": "Call the family and apologize; correct the outcome"}
        if moved:
            return {"kind": "not_real", "label": "Not a real no-show: the family asked to move it",
                    "why": "Family: \"%s\"" % _quote(moved["body"]), "todo": "Mark Rescheduled and set the new time"}
        if NOT_INTERESTED.search(notes):
            return {"kind": "not_real", "label": "Not a real no-show: not interested / do not contact",
                    "why": "Notes: " + _quote(notes), "todo": "Mark Cancelled; stop outreach if they asked"}
        if WRONG.search(notes):
            return {"kind": "not_real", "label": "Not a real no-show: wrong family or number",
                    "why": "Notes: " + _quote(notes), "todo": "Mark Cancelled and fix the record"}
        if AWAY.search(notes):
            return {"kind": "not_real", "label": "Not a real no-show: lives elsewhere / later date",
                    "why": "Notes: " + _quote(notes), "todo": "Mark Rescheduled with the later date"}
        if a.get("system_noshow"):
            return {"kind": "real", "label": "Real no-show: the system sent the rebook message",
                    "why": "Sent %s" % a["system_noshow"], "todo": "Nothing; the system answers if they reply"}
        if notes and TRIED.search(notes):
            return {"kind": "real", "label": "Real no-show: the advisor tried to reach them",
                    "why": "Notes: " + _quote(notes), "todo": "Follow up to reschedule"}
        return {"kind": "no_proof", "label": "No-Show, but nothing says what was tried",
                "why": ("Notes: " + _quote(notes)) if notes else "No notes",
                "todo": "Advisor writes what was tried (call, voicemail, text)"}
    if not out:
        if waiting:
            return {"kind": "missed", "label": "We may have missed them", "why": "Family: \"%s\"" % _quote(waiting["body"]),
                    "todo": "Call the family today and apologize; record the outcome"}
        return {"kind": "never", "label": "Outcome never recorded",
                "why": ("Notes: " + _quote(notes)) if notes else "No outcome and no notes",
                "todo": "Record Showed, No-Show, Cancelled or Rescheduled"}
    return None


def follow_up(f: Dict[str, Any], today: str, system_on: bool = False,
              conv_state: Optional[str] = None) -> Optional[Dict[str, str]]:
    """Sort one follow-up. None when it's done, booked, closed or not due yet.
    `system_on`: the system contacts families (Dec 6), so the job left for a
    person is different - advisors don't call on their own."""
    if f.get("done") or not f.get("open"):
        return None
    said = (f.get("said") or "").strip()
    res = (f.get("fu_result") or "").strip()
    due = f.get("follow_up_on") or ""
    if PASSED.search(said):
        return {"kind": "care", "label": "Someone in the family has passed away",
                "why": "Family: \"%s\"" % _quote(said), "todo": "Call personally with condolences; stop routine messages"}
    if "wrong number" in said.lower():
        return {"kind": "care", "label": "Wrong number", "why": "Family: \"%s\"" % _quote(said), "todo": "Mark Wrong number"}
    if STOP.search(said):
        return {"kind": "care", "label": "Asked to stop or declined", "why": "Family: \"%s\"" % _quote(said),
                "todo": "Mark Not interested; stop outreach"}
    if HANDLED.search(said):
        return {"kind": "handled", "label": "Family says it's already handled", "why": "Family: \"%s\"" % _quote(said),
                "todo": "Check the file and close it"}
    if f.get("system_took") and f["system_took"] >= (f.get("follow_up_on") or "0000"):
        if conv_state == "human":
            return {"kind": "system_failed", "label": "The system couldn't; needs a person",
                    "why": _quote(res or f.get("why") or "The system handed it back"),
                    "todo": "Management: decide who takes it"}
        return {"kind": "system", "label": "The system is following up",
                "why": "Given to the system %s" % f["system_took"], "todo": "Nothing; the system sent what the advisor wrote and answers replies"}
    if f.get("new_reply"):
        return {"kind": "unanswered", "label": "Family replied, nobody answered", "why": "Family: \"%s\"" % _quote(said),
                "todo": ("Write what they should hear; the system sends it" if system_on else "Answer the family")}
    if due and due > today:
        return None
    if res or f.get("fu_date"):
        return {"kind": "unfinished", "label": "Tried, not finished", "why": _quote(res or "Attempt on %s" % f["fu_date"]),
                "todo": "Set the next date or close it"}
    if system_on and conv_state == "callback_requested":
        return {"kind": "no_attempt", "label": "Family asked for a call back",
                "why": ("Family: \"%s\"" % _quote(said)) if said else _quote(f.get("why") or ""),
                "todo": "Write what they should hear; the system sends it"}
    return {"kind": "no_attempt", "label": "No call, text or note recorded",
            "why": ("Family: \"%s\"" % _quote(said)) if said else _quote(f.get("why") or ""),
            "todo": ("Write the follow-up in BookIT; the system sends the message" if system_on
                     else "Call or reply, then record what happened")}


VISIT_KINDS = ("missed", "not_real", "no_proof", "never", "real")
FU_KINDS = ("unanswered", "system_failed", "no_attempt", "unfinished", "handled", "care", "system")


def build(db: Session, prog, w, person: Optional[str] = None, now: Optional[datetime] = None) -> Dict[str, Any]:
    from app.services.bookit.core import team_names
    from app.services.programs import team_board as TB
    now = now or _ct_now()
    today = now.date().isoformat()
    board = TB.work(db, prog, person=None)
    keep = (lambda n: (n or "") == person) if person else (lambda n: w.sees(n) or (w.manager and not n))
    appts = [a for a in board["appointments"] if keep(a.get("assigned")) and _start(a) and _start(a) <= now]
    fus = [f for f in board["follow_ups"] if keep(f.get("assigned"))]
    oldest = min([_start(a) for a in appts] or [now]) - timedelta(days=3)
    # Reply times are UTC; Central is 5-6 hours behind, and the window has days of slack.
    msgs = _family_msgs(db, list({a["lead_id"] for a in appts if a.get("lead_id")}), oldest)
    visits, followups = [], []
    from app.models.reset_models import AppointmentNotification as _N
    sent_ns = {}
    ids = [a["id"] for a in appts]
    for i in range(0, len(ids), 500):
        for bid, at in db.query(_N.booking_id, _N.sent_at).filter(_N.booking_id.in_(ids[i:i + 500]),
                                                                    _N.purpose == "no_show", _N.status == "sent").all():
            if at is not None:
                sent_ns[bid] = _to_ct(at).strftime("%b %-d, %-I:%M %p")
    for a in appts:
        if a["id"] in sent_ns:
            a = dict(a, system_noshow=sent_ns[a["id"]])
        v = visit(a, msgs.get(a.get("lead_id"), []))
        if v:
            visits.append(dict(v, id=a["id"], lead_id=a.get("lead_id"), family=a.get("family"), date=a.get("date"),
                               time=a.get("time"), advisor=a.get("assigned") or "", outcome=a.get("outcome") or ""))
    from app.services.bookit import system_contact as SC
    from app.models.program_models import ProgramConversation as _C
    system_on = SC.is_on(prog)
    cids = [f["id"][3:] for f in fus if str(f.get("id", "")).startswith("FU-")]
    states = {}
    for i in range(0, len(cids), 500):
        states.update(dict(db.query(_C.id, _C.state).filter(_C.id.in_(cids[i:i + 500])).all()))
    for f in fus:
        st = states.get(str(f.get("id", ""))[3:]) if str(f.get("id", "")).startswith("FU-") else None
        v = follow_up(f, today, system_on, st)
        if v:
            followups.append(dict(v, id=f["id"], lead_id=f.get("lead_id"), family=f.get("family"),
                                  advisor=f.get("assigned") or "", added=(f.get("added") or "")[:10],
                                  due=f.get("follow_up_on") or ""))
    names = [person] if person else team_names(db, prog.organization_id, active_only=True) + [""]
    by = []
    for n in names:
        row = {"advisor": n or "Not assigned"}
        for k in VISIT_KINDS:
            row["v_" + k] = sum(1 for x in visits if x["advisor"] == n and x["kind"] == k)
        for k in FU_KINDS:
            row["f_" + k] = sum(1 for x in followups if x["advisor"] == n and x["kind"] == k)
        if n or any(v for k, v in row.items() if k != "advisor"):
            by.append(row)
    fine = {"showed": sum(1 for a in appts if (a.get("outcome") or "").startswith("Showed")),
            "followed_up": sum(1 for f in fus if f.get("done") or not f.get("open"))}
    visits.sort(key=lambda x: (VISIT_KINDS.index(x["kind"]), x["advisor"], x["date"] or ""))
    followups.sort(key=lambda x: (FU_KINDS.index(x["kind"]), x["advisor"], x["added"]))
    return {"checked_at": now.isoformat(timespec="minutes"), "system_on": system_on, "by_advisor": by, "visits": visits,
            "follow_ups": followups, "fine": fine}
