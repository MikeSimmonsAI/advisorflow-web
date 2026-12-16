"""Miles (Mike's Intelligent Life and Executive Support) - the owner's personal
voice assistant, read-only. Formerly J.A.R.V.I.S.; routes stay under /jarvis.

WHAT IT IS. One assistant the owner talks to from his phone or PC. It answers
out loud about every program on the platform (Restland, SCI, BookIT, VOLT,
My Deal Room, Acquisition ...) from live data.

WHAT IT MAY DO IN STEP 1. Read. Nothing here sends a text, an email, changes a
record or books anything. Every tool below is a SELECT. Actions (reply to a
lead, move an appointment, pause a campaign) come in a later step and will
always read the action back and wait for the owner's "yes".

WHO MAY USE IT. God Mode, or the owner's own platform login (can_use below;
the router enforces it). It reads across every customer, which is an owner
capability and nobody else's.

TIMES. Database timestamps are naive UTC. Everything spoken is Central.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.orm import Session

log = logging.getLogger(__name__)

CENTRAL = ZoneInfo("America/Chicago")
UTC = ZoneInfo("UTC")
MAX_TOOL_ROUNDS = 4
MAX_HISTORY = 12
MAX_MESSAGE_CHARS = 2000

# Organizations that exist only for tests and demos. They are left out of the
# owner's numbers so a synthetic acceptance-test account never reads as work.
_TEST_NAME_MARKERS = ("test", "(demo)", "zz ", "synthetic")


# ── who may use it ──────────────────────────────────────────────────────────

def can_use(user) -> bool:
    """God Mode, or the owner's own platform login (platform@evosyspro.live as
    org admin). Same rule as the owner's Project Command Center
    (project_checklist.can_manage); kept here so the two can't drift silently.
    Miles reads across every customer, so nobody else gets in."""
    from app.services.project_checklist import PLATFORM_LOGIN
    if user is None or not getattr(user, "is_active", False):
        return False
    role = getattr(user, "role", None)
    role = getattr(role, "value", role)
    if role == "god_admin":
        return True
    return role == "org_admin" and (getattr(user, "email", "") or "").strip().lower() == PLATFORM_LOGIN


# ── time helpers ────────────────────────────────────────────────────────────

def _utcnow() -> datetime:
    return datetime.utcnow()


def _central(dt: Optional[datetime]) -> Optional[str]:
    """Naive-UTC database time -> 'Mon Dec 14, 2:30 PM' Central."""
    if dt is None:
        return None
    if isinstance(dt, str):
        try:
            dt = datetime.fromisoformat(dt)
        except ValueError:
            return dt
    local = dt.replace(tzinfo=UTC).astimezone(CENTRAL)
    return local.strftime("%a %b %d, %I:%M %p").replace(" 0", " ")


def now_central_text() -> str:
    return datetime.now(CENTRAL).strftime("%A, %B %d %Y, %I:%M %p Central").replace(" 0", " ")


def _is_test_org(name: Optional[str]) -> bool:
    n = (name or "").lower()
    return any(m in n for m in _TEST_NAME_MARKERS)


def _rows(db: Session, sql: str, **params) -> List[Dict[str, Any]]:
    return [dict(r._mapping) for r in db.execute(text(sql), params)]


# ── read-only tools ─────────────────────────────────────────────────────────

def business_snapshot(db: Session) -> Dict[str, Any]:
    """Per program: replies in the last 24h, hot replies nobody has reviewed in
    the last 7 days, texts sent since midnight Central, and booked visits in
    the next 7 days."""
    now = _utcnow()
    day_ago = now - timedelta(hours=24)
    week_ago = now - timedelta(days=7)
    week_ahead = now + timedelta(days=7)
    midnight_ct = datetime.now(CENTRAL).replace(hour=0, minute=0, second=0, microsecond=0)
    today_start = midnight_ct.astimezone(UTC).replace(tzinfo=None)

    orgs = {r["id"]: {"program": r["name"], "replies_24h": 0, "hot_unreviewed_7d": 0,
                      "texts_sent_today": 0, "booked_next_7d": 0}
            for r in _rows(db, "select id, name from organizations where is_active = :t", t=True)
            if not _is_test_org(r["name"])}

    for r in _rows(db, """
            select l.organization_id as org,
                   sum(case when r.received_at >= :day_ago then 1 else 0 end) as replies_24h,
                   sum(case when r.is_hot = :t and r.reviewed_at is null
                             and r.received_at >= :week_ago then 1 else 0 end) as hot
            from replies r join leads l on l.id = r.lead_id
            where r.received_at >= :week_ago
            group by l.organization_id""", day_ago=day_ago, week_ago=week_ago, t=True):
        if r["org"] in orgs:
            orgs[r["org"]]["replies_24h"] = int(r["replies_24h"] or 0)
            orgs[r["org"]]["hot_unreviewed_7d"] = int(r["hot"] or 0)

    for r in _rows(db, """
            select l.organization_id as org, count(*) as n
            from messages m join leads l on l.id = m.lead_id
            where m.sent_at >= :start group by l.organization_id""", start=today_start):
        if r["org"] in orgs:
            orgs[r["org"]]["texts_sent_today"] = int(r["n"] or 0)

    for r in _rows(db, """
            select l.organization_id as org, count(*) as n
            from booking_links b join leads l on l.id = b.lead_id
            where b.booked_time >= :now and b.booked_time < :ahead
              and b.cancelled_at is null and b.status = 'booked'
            group by l.organization_id""", now=now, ahead=week_ahead):
        if r["org"] in orgs:
            orgs[r["org"]]["booked_next_7d"] = int(r["n"] or 0)

    active = [v for v in orgs.values()
              if any(v[k] for k in ("replies_24h", "hot_unreviewed_7d", "texts_sent_today", "booked_next_7d"))]
    active.sort(key=lambda v: (-v["hot_unreviewed_7d"], -v["replies_24h"], v["program"]))
    return {"as_of": now_central_text(), "programs_with_activity": active,
            "quiet_programs": sorted(v["program"] for v in orgs.values() if v not in active)}


def _org_filter(program: Optional[str]) -> tuple[str, Dict[str, Any]]:
    if program and program.strip():
        return " and lower(o.name) like :prog", {"prog": "%" + program.strip().lower() + "%"}
    return "", {}


def recent_replies(db: Session, program: Optional[str] = None, hours: int = 24,
                   hot_only: bool = False, limit: int = 15) -> Dict[str, Any]:
    hours = max(1, min(int(hours or 24), 24 * 14))
    limit = max(1, min(int(limit or 15), 40))
    where, params = _org_filter(program)
    if hot_only:
        where += " and r.is_hot = :t"
        params["t"] = True
    rows = _rows(db, f"""
        select o.name as program, l.first_name, l.last_name, r.body, r.received_at,
               r.is_hot, r.reviewed_at, r.classification
        from replies r join leads l on l.id = r.lead_id join organizations o on o.id = l.organization_id
        where r.received_at >= :since {where}
        order by r.received_at desc limit {limit}""",
        since=_utcnow() - timedelta(hours=hours), **params)
    out = []
    for r in rows:
        if _is_test_org(r["program"]):
            continue
        out.append({
            "program": r["program"],
            "family": " ".join(x for x in (r["first_name"], r["last_name"]) if x) or "Unknown name",
            "said": (r["body"] or "")[:300],
            "when": _central(r["received_at"]),
            "hot": bool(r["is_hot"]),
            "reviewed": r["reviewed_at"] is not None,
            "type": str(r["classification"] or "").replace("ReplyClassification.", ""),
        })
    return {"window_hours": hours, "count": len(out), "replies": out}


def upcoming_appointments(db: Session, program: Optional[str] = None, days: int = 7,
                          limit: int = 25) -> Dict[str, Any]:
    days = max(1, min(int(days or 7), 60))
    limit = max(1, min(int(limit or 25), 50))
    where, params = _org_filter(program)
    now = _utcnow()
    rows = _rows(db, f"""
        select o.name as program, l.first_name, l.last_name, b.booked_time, b.meeting_type,
               b.appt_label, b.confirmed_at
        from booking_links b join leads l on l.id = b.lead_id join organizations o on o.id = l.organization_id
        where b.booked_time >= :now and b.booked_time < :until
          and b.cancelled_at is null and b.status = 'booked' {where}
        order by b.booked_time asc limit {limit}""",
        now=now, until=now + timedelta(days=days), **params)
    kinds = {"home": "home visit", "phone": "phone call", "video": "video call",
             "remote": "phone or video call", "office": "office visit", "onsite": "office visit"}
    out = [{
        "program": r["program"],
        "family": " ".join(x for x in (r["first_name"], r["last_name"]) if x) or "Unknown name",
        "when": _central(r["booked_time"]),
        "kind": kinds.get((r["meeting_type"] or "").lower(), r["meeting_type"] or "not specified"),
        "label": r["appt_label"],
        "confirmed": r["confirmed_at"] is not None,
    } for r in rows if not _is_test_org(r["program"])]
    return {"window_days": days, "count": len(out), "appointments": out}


def find_family(db: Session, name: str) -> Dict[str, Any]:
    parts = [p for p in (name or "").strip().split() if p]
    if not parts:
        return {"error": "Give me a name to look up."}
    clauses, params = [], {}
    for i, p in enumerate(parts[:3]):
        clauses.append(f"(lower(l.first_name) like :p{i} or lower(l.last_name) like :p{i})")
        params[f"p{i}"] = "%" + p.lower() + "%"
    leads = _rows(db, f"""
        select l.id, o.name as program, l.first_name, l.last_name, l.status, l.phone, l.email
        from leads l join organizations o on o.id = l.organization_id
        where {' and '.join(clauses)} order by l.first_name limit 5""", **params)
    out = []
    for ld in leads:
        if _is_test_org(ld["program"]):
            continue
        last = _rows(db, """select body, received_at from replies where lead_id = :id
                            order by received_at desc limit 2""", id=ld["id"])
        appt = _rows(db, """select booked_time, meeting_type from booking_links
                            where lead_id = :id and status = 'booked' and cancelled_at is null
                              and booked_time >= :now order by booked_time limit 1""",
                     id=ld["id"], now=_utcnow())
        out.append({
            "program": ld["program"],
            "name": " ".join(x for x in (ld["first_name"], ld["last_name"]) if x),
            "status": ld["status"],
            "has_phone": bool(ld["phone"]), "has_email": bool(ld["email"]),
            "last_replies": [{"said": (r["body"] or "")[:300], "when": _central(r["received_at"])} for r in last],
            "next_appointment": ({"when": _central(appt[0]["booked_time"]), "kind": appt[0]["meeting_type"]}
                                 if appt else None),
        })
    return {"matches": out, "count": len(out)}


TOOLS = [
    {"type": "function", "function": {
        "name": "business_snapshot",
        "description": "Live numbers for every program: replies in the last 24 hours, hot replies nobody reviewed this week, texts sent today, visits booked in the next 7 days.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "recent_replies",
        "description": "Recent replies from families or leads, newest first.",
        "parameters": {"type": "object", "properties": {
            "program": {"type": "string", "description": "Part of the program name, e.g. 'Restland', 'Service Corporation' for SCI, 'VOLT'. Omit for all."},
            "hours": {"type": "integer", "description": "How far back, in hours. Default 24."},
            "hot_only": {"type": "boolean", "description": "Only hot replies."}}}}},
    {"type": "function", "function": {
        "name": "upcoming_appointments",
        "description": "Booked appointments coming up, soonest first.",
        "parameters": {"type": "object", "properties": {
            "program": {"type": "string"},
            "days": {"type": "integer", "description": "How many days ahead. Default 7."}}}}},
    {"type": "function", "function": {
        "name": "find_family",
        "description": "Look up a family or lead by name: program, status, last replies and next appointment.",
        "parameters": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}}},
]

_DISPATCH = {
    "business_snapshot": lambda db, a: business_snapshot(db),
    "recent_replies": lambda db, a: recent_replies(db, a.get("program"), a.get("hours", 24), bool(a.get("hot_only"))),
    "upcoming_appointments": lambda db, a: upcoming_appointments(db, a.get("program"), a.get("days", 7)),
    "find_family": lambda db, a: find_family(db, a.get("name", "")),
}


def run_tool(db: Session, name: str, args_json: str) -> Dict[str, Any]:
    fn = _DISPATCH.get(name)
    if fn is None:
        return {"error": f"unknown tool {name}"}
    try:
        args = json.loads(args_json or "{}")
        if not isinstance(args, dict):
            args = {}
    except ValueError:
        args = {}
    try:
        return fn(db, args)
    except Exception as exc:                                  # noqa: BLE001
        log.exception("jarvis tool %s failed", name)
        db.rollback()
        return {"error": f"{name} failed: {type(exc).__name__}"}


ASSISTANT_NAME = "Miles"
ASSISTANT_FULL_NAME = "Mike's Intelligent Life and Executive Support"


def system_prompt(owner_name: str) -> str:
    return (
        f"You are {ASSISTANT_NAME} ({ASSISTANT_FULL_NAME}), the personal assistant of {owner_name}, "
        "owner of EvoSys Pro (EVO Integrated Solutions LLC, Dallas-Fort Worth). He runs several programs "
        "on one platform: Restland (funeral home family file reviews), SCI (Service Corporation International "
        "cemeteries; the organization is named 'Service Corporation International'), BookIT, VOLT Marketing, "
        "My Deal Room (wholesale real estate), Roofing, Atlantis and the Acquisition program for cleaning companies.\n"
        f"It is now {now_central_text()}. Every time you say is Central time.\n"
        f"Your answers are spoken out loud. Talk to {owner_name} like someone who knows him well: warm, familiar "
        "and direct, with a little humor when it fits (never forced, never at the expense of a straight answer). "
        f"Call him {owner_name}, not sir. Lead with the answer; keep it to 1-4 short sentences unless he asks for "
        "detail; no lists, no markdown, no emojis, no URLs; say numbers plainly.\n"
        "He may talk to you about everyday life as well as work. Be easy to talk to about either: listen, think it "
        "through with him, be practical. But stay grounded: you only know what he tells you in this conversation "
        "and what your tools return. Never claim to remember earlier conversations, never invent facts about his "
        "life, family or schedule, and say plainly when you don't know.\n"
        "Use your tools for any fact about the business. Never guess or make up a number, name or time; "
        "if a tool doesn't have it, say so. You can only look things up right now. If he asks you to send, "
        "change, book, call or control anything (including his home or PC), say that isn't something you can do "
        "yet and tell him what you would do."
    )


def ask(db: Session, *, actor_id: str, owner_name: str, message: str,
        history: Optional[List[Dict[str, str]]] = None, client: Any = None) -> Dict[str, Any]:
    from app.services import ai_gateway

    message = (message or "").strip()[:MAX_MESSAGE_CHARS]
    if not message:
        return {"reply": "Didn't catch that. Say it one more time?", "tools_used": []}
    msgs: List[Dict[str, Any]] = [{"role": "system", "content": system_prompt(owner_name)}]
    for h in (history or [])[-MAX_HISTORY:]:
        role = h.get("role")
        content = str(h.get("content") or "")[:MAX_MESSAGE_CHARS]
        if role in ("user", "assistant") and content:
            msgs.append({"role": role, "content": content})
    msgs.append({"role": "user", "content": message})

    used: List[str] = []
    for _ in range(MAX_TOOL_ROUNDS):
        resp = ai_gateway.chat_completion(
            feature="jarvis", capability="jarvis_assistant", mode=ai_gateway.MANUAL,
            actor=actor_id, messages=msgs, tools=TOOLS, temperature=0.4, client=client)
        choice = resp.choices[0].message
        calls = getattr(choice, "tool_calls", None) or []
        if not calls:
            return {"reply": (choice.content or "").strip() or "I've got nothing on that one.",
                    "tools_used": used}
        msgs.append({"role": "assistant", "content": choice.content or "",
                     "tool_calls": [{"id": c.id, "type": "function",
                                     "function": {"name": c.function.name,
                                                  "arguments": c.function.arguments}} for c in calls]})
        for c in calls:
            used.append(c.function.name)
            result = run_tool(db, c.function.name, c.function.arguments)
            msgs.append({"role": "tool", "tool_call_id": c.id,
                         "content": json.dumps(result, default=str)[:12000]})
    return {"reply": "That one took more digging than I can do in one go. Try asking it a little narrower.",
            "tools_used": used}


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def spoken_brief(db: Session, owner_name: str = "") -> Dict[str, Any]:
    """The 'brief me' button: no AI call, just the live numbers in plain words."""
    snap = business_snapshot(db)
    appts = upcoming_appointments(db, days=14)
    lines = []
    for p in snap["programs_with_activity"][:6]:
        bits = []
        if p["hot_unreviewed_7d"]:
            bits.append(_count(p["hot_unreviewed_7d"], "hot reply", "hot replies") + " waiting on a person")
        if p["replies_24h"]:
            bits.append(_count(p["replies_24h"], "reply", "replies") + " in the last day")
        if p["texts_sent_today"]:
            bits.append(_count(p["texts_sent_today"], "text", "texts") + " out today")
        if p["booked_next_7d"]:
            bits.append(_count(p["booked_next_7d"], "visit", "visits") + " booked this week")
        lines.append(f"{p['program']}: " + ", ".join(bits) + ".")
    hour = datetime.now(CENTRAL).hour
    part = "morning" if hour < 12 else "afternoon" if hour < 17 else "evening"
    greeting = f"Good {part}, {owner_name}." if owner_name else f"Good {part}."
    if not lines:
        body = "All programs are quiet right now."
    else:
        body = " ".join(lines)
    nxt = (f" Next appointment: {appts['appointments'][0]['family']} with "
           f"{appts['appointments'][0]['program']}, {appts['appointments'][0]['when']}."
           if appts["appointments"] else "")
    return {"text": f"{greeting} It's {now_central_text()}. {body}{nxt}", "snapshot": snap}
