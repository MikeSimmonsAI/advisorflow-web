"""FSA availability and appointment reassignment (owner add-on, Dec 5).

Availability lives in the BookIT settings per advisor (team name):

    {"accepting": true, "tz": "America/Chicago",
     "types": ["office", "phone", "offsite", "virtual"],
     "weekly": {"mon": [["09:00", "17:00"]], ...},        # working hours by weekday
     "overrides": {"2026-12-24": [["09:00", "12:00"]]},   # replaces that day's hours ([] = off)
     "off": [{"id", "from": "2026-12-20", "to": "2026-12-27", "start": null, "end": null, "reason"}],
     "updated_at", "updated_by"}

Rules:
- An advisor with nothing saved is "Availability not configured". The
  rotation still uses them (so today's work keeps flowing), and they are
  flagged to management; they are never treated as confirmed available by
  reassignment unless management overrides.
- Saving time off never moves or cancels anything: it returns the booked
  appointments that now fall in that time so a person decides.
- Reassignment checks the receiving advisor's availability and existing
  bookings on the server right before it commits.
"""
from __future__ import annotations

import json
import uuid
from datetime import date, datetime, time, timedelta
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.services.bookit.core import BookitError, Who, audit, cfg, notify, save_cfg, team_names

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
TYPES = ("office", "phone", "offsite", "virtual")
TYPE_LABELS = {"office": "Office", "phone": "Call-in / Phone", "offsite": "Offsite / Home", "virtual": "Virtual / Video"}
NOT_CONFIGURED = "Availability not configured"


def _hm(v: str, label: str) -> str:
    try:
        return datetime.strptime(str(v).strip()[:5], "%H:%M").strftime("%H:%M")
    except ValueError:
        raise BookitError("%s must be a time like 09:00." % label)


def _day(v, label: str) -> str:
    try:
        return datetime.strptime(str(v)[:10], "%Y-%m-%d").date().isoformat()
    except ValueError:
        raise BookitError("%s must be a date." % label)


def _blocks(raw, label: str) -> List[List[str]]:
    out = []
    for b in raw or []:
        if not isinstance(b, (list, tuple)) or len(b) != 2:
            raise BookitError("%s: each block needs a start and an end." % label)
        s, e = _hm(b[0], label), _hm(b[1], label)
        if e <= s:
            raise BookitError("%s: the end has to be after the start." % label)
        out.append([s, e])
    out.sort()
    for a, b in zip(out, out[1:]):
        if b[0] < a[1]:
            raise BookitError("%s: two blocks overlap." % label)
    return out


def all_of(prog) -> Dict[str, Any]:
    return dict(cfg(prog).get("availability") or {})


def of(prog, name: str) -> Optional[Dict[str, Any]]:
    return all_of(prog).get(name)


def visit_type(how_or_visit: Optional[str]) -> Optional[str]:
    """Map the board's visit values (office / phone / offsite / virtual /
    'Call In' / 'Onsite Visit' ...) to the four types."""
    v = (how_or_visit or "").strip().lower()
    if not v or v == "unknown":
        return None
    if v in TYPES:
        return v
    if "virtual" in v or "video" in v or "zoom" in v:
        return "virtual"
    if "call" in v or "phone" in v:
        return "phone"
    if "home" in v or "offsite" in v or "off-site" in v or "onsite" in v:
        return "offsite"
    if "office" in v or "restland" in v:
        return "office"
    return None


def check(prog, name: str, when: datetime, minutes: int = 60, visit: Optional[str] = None) -> Tuple[Optional[bool], str]:
    """(True, "") available; (False, why) not; (None, NOT_CONFIGURED) unknown.
    `when` is Central wall-clock time."""
    a = of(prog, name)
    if not a:
        return None, NOT_CONFIGURED
    if not a.get("accepting", True):
        return False, "Not accepting new appointments"
    vt = visit_type(visit)
    if vt and a.get("types") and vt not in a["types"]:
        return False, "Doesn't take %s appointments" % TYPE_LABELS[vt]
    d = when.date().isoformat()
    s, e = when.strftime("%H:%M"), (when + timedelta(minutes=minutes)).strftime("%H:%M")
    for o in a.get("off") or []:
        if o["from"] <= d <= o["to"]:
            if not o.get("start"):
                return False, "Off%s" % (": " + o["reason"] if o.get("reason") else "")
            if s < o["end"] and e > o["start"]:
                return False, "Blocked %s-%s%s" % (o["start"], o["end"], ": " + o["reason"] if o.get("reason") else "")
    hours = (a.get("overrides") or {}).get(d)
    if hours is None:
        hours = (a.get("weekly") or {}).get(DAYS[when.weekday()]) or []
    if not any(b[0] <= s and e <= b[1] for b in hours):
        return False, "Outside working hours" if hours else "Not working that day"
    return True, ""


def save(db: Session, prog, w: Who, name: str, body: Dict[str, Any]) -> Dict[str, Any]:
    """An advisor sets their own; management sets anyone's."""
    org = prog.organization_id
    if name not in team_names(db, org):
        raise BookitError("%s isn't on the team." % name, 404)
    if not w.manager and w.name != name:
        raise BookitError("You can only change your own availability.", 403)
    c = cfg(prog)
    av = dict(c.get("availability") or {})
    old = dict(av.get(name) or {})
    new = dict(old)
    if "accepting" in body:
        new["accepting"] = bool(body["accepting"])
    if "types" in body:
        t = [x for x in (body["types"] or [])]
        if any(x not in TYPES for x in t):
            raise BookitError("Appointment types must be office, phone, offsite or virtual.")
        if not t:
            raise BookitError("Pick at least one appointment type.")
        new["types"] = t
    if "weekly" in body:
        wk = {}
        for k, v in (body["weekly"] or {}).items():
            if k not in DAYS:
                raise BookitError("Unknown day: %s" % k)
            wk[k] = _blocks(v, k.capitalize())
        new["weekly"] = wk
    if "overrides" in body:
        ov = {}
        for k, v in (body["overrides"] or {}).items():
            ov[_day(k, "Override date")] = _blocks(v, k)
        new["overrides"] = ov
    added = []
    if "add_off" in body:
        o = body["add_off"] or {}
        f, t = _day(o.get("from"), "From"), _day(o.get("to") or o.get("from"), "To")
        if t < f:
            raise BookitError("The end date is before the start date.")
        st = _hm(o["start"], "Start") if o.get("start") else None
        en = _hm(o["end"], "End") if o.get("end") else None
        if (st is None) != (en is None) or (st and en <= st):
            raise BookitError("A partial-day block needs a start and a later end.")
        item = {"id": uuid.uuid4().hex[:10], "from": f, "to": t, "start": st, "end": en,
                "reason": (o.get("reason") or "").strip()[:120] or None, "kind": o.get("kind") or "off"}
        new["off"] = list(new.get("off") or []) + [item]
        added.append(item)
    if "remove_off" in body:
        new["off"] = [o for o in (new.get("off") or []) if o["id"] != body["remove_off"]]
    new["tz"] = "America/Chicago"
    new.setdefault("accepting", True)
    new.setdefault("types", list(TYPES))
    new["updated_at"] = datetime.utcnow().isoformat() + "Z"
    new["updated_by"] = w.name or w.user_name
    av[name] = new
    c["availability"] = av
    save_cfg(db, prog, c)
    for k in ("accepting", "types", "weekly", "overrides", "off"):
        if old.get(k) != new.get(k):
            audit(db, org, w, "availability", name, "update", k, old.get(k), new.get(k))
    return {"availability": new, "affected": affected(db, prog, name)}


def _appts(db: Session, prog, name: str) -> List[Dict[str, Any]]:
    from app.services.programs import team_board as TB
    return [a for a in TB.work(db, prog, person=name).get("appointments", []) if a.get("assigned") == name]


def _when(a: Dict[str, Any]) -> Optional[datetime]:
    try:
        return datetime.strptime("%s %s" % (a.get("date"), (a.get("time") or "00:00")[:5]), "%Y-%m-%d %H:%M")
    except (TypeError, ValueError):
        return None


def _booked(a: Dict[str, Any]) -> bool:
    return str(a.get("status") or "").startswith(("Booked", "Confirmed")) and not a.get("outcome")


def affected(db: Session, prog, name: str, today: Optional[date] = None) -> List[Dict[str, Any]]:
    """Booked, upcoming appointments that now fall outside this person's
    availability. Nothing is moved; this is the list to resolve."""
    if not of(prog, name):
        return []
    today = today or date.today()
    out = []
    for a in _appts(db, prog, name):
        when = _when(a)
        if when is None or when.date() < today or not _booked(a):
            continue
        ok, why = check(prog, name, when, visit=a.get("visit") or a.get("how"))
        if ok is False:
            out.append({"id": a["id"], "family": a.get("family"), "date": a.get("date"), "time": a.get("time"),
                        "visit": a.get("visit"), "why": why})
    return out


def overview(db: Session, prog) -> List[Dict[str, Any]]:
    """For management: each advisor's status and conflicts."""
    rows = []
    for n in team_names(db, prog.organization_id, active_only=True):
        a = of(prog, n)
        rows.append({"advisor": n, "configured": bool(a), "status": NOT_CONFIGURED if not a else
                     ("Accepting appointments" if a.get("accepting", True) else "Not accepting new appointments"),
                     "types": (a or {}).get("types"), "conflicts": affected(db, prog, n) if a else []})
    return rows


# ── reassignment ────────────────────────────────────────────────────────────

SCOPES = ("appointment", "case")


def candidates(db: Session, prog, appt: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Every active advisor and whether they can take this appointment."""
    when = _when(appt)
    out = []
    for n in team_names(db, prog.organization_id, active_only=True):
        if n == appt.get("assigned"):
            continue
        ok, why = (check(prog, n, when, visit=appt.get("visit") or appt.get("how")) if when else (None, "No time"))
        clash = None
        if when is not None:
            clash = next((x for x in _appts(db, prog, n) if _booked(x) and _when(x) and
                          abs((_when(x) - when).total_seconds()) < 3600), None)
        if clash is not None:
            ok, why = False, "Already booked at %s" % (clash.get("time") or "")
        out.append({"advisor": n, "eligible": ok is not False, "configured": ok is not None,
                    "why": why or ("Available" if ok else "")})
    return out


def reassign(db: Session, prog, w: Who, appt_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
    """Move an appointment (scope "appointment": coverage, the case stays with
    its owner) or the whole case (scope "case": the family's open follow-ups,
    future appointments, Six Block names and opportunities too). Takes effect
    immediately; both people are notified; history keeps every author."""
    from app.models.bookit_models import BookitOpportunity, BookitReferralBatch, BookitReferralContact
    from app.models.program_models import HandoffSheetRow as R
    from app.services.bookit import workflow
    from app.services.bookit.core import kick, sheet_edit
    from app.services.programs import restland_sheet as RS
    from app.services.programs import team_board as TB

    org = prog.organization_id
    b, owner = workflow.appointment(db, prog, w, appt_id)
    if not w.manager and owner != w.name:
        raise BookitError("You can hand off your own appointments. Ask management to move someone else's.", 403)
    to = (body.get("to") or "").strip()
    scope = body.get("scope")
    reason = (body.get("reason") or "").strip()[:500]
    if scope not in SCOPES:
        raise BookitError("Choose whether this covers only the appointment or moves the whole family.")
    if not reason:
        raise BookitError("Please give the reason for the handoff.")
    if to not in team_names(db, org, active_only=True):
        raise BookitError("Pick someone on the active team.")
    if to == owner:
        raise BookitError("%s already has this appointment." % to)
    rec = db.query(R).filter(R.organization_id == org, R.row_id == appt_id).with_for_update().first()
    if rec is None:
        raise BookitError("This appointment isn't on the board yet. Try again in a couple of minutes.", 409)
    if body.get("expected_owner") is not None and body["expected_owner"] != (rec.assigned_to or ""):
        raise BookitError("Someone else reassigned this appointment since you opened it. Reload it.", 409)
    appt = next((a for a in TB.work(db, prog, person=None)["appointments"] if a["id"] == appt_id), None) or {}
    if not _booked(appt):
        raise BookitError("Only a booked appointment can be handed off.")
    pick = next((c for c in candidates(db, prog, appt) if c["advisor"] == to), None)
    if pick is None or not pick["eligible"]:
        raise BookitError("%s can't take it: %s." % (to, (pick or {}).get("why") or "not available"), 409)
    if not pick["configured"] and not (w.manager and body.get("override_unconfigured")):
        raise BookitError("%s hasn't set their availability yet, so BookIT can't confirm they're free. "
                          "Management can still assign it." % to, 409)

    vals = json.loads(rec.staff_json or "{}")
    case_owner = vals.get("case_owner") or owner
    moved = {"appointment": appt_id, "follow_ups": [], "appointments": [], "referrals": 0, "opportunities": 0}
    vals["assigned"] = to
    if scope == "appointment":
        vals["case_owner"] = case_owner                       # coverage: the case stays put
        vals["host"] = to
    else:
        vals.pop("case_owner", None)
        vals.pop("host", None)
    hist = list(vals.get("handoffs") or [])
    hist.append({"at": datetime.utcnow().isoformat() + "Z", "from": owner, "to": to, "scope": scope,
                 "reason": reason, "by": w.name or w.user_name})
    vals["handoffs"] = hist
    rec.staff_json = json.dumps(vals)
    rec.assigned_to = to
    rec.staff_changed_at = datetime.utcnow()
    sheet_edit(db, org, w, RS.APPOINTMENTS, appt_id, "assigned", to)
    audit(db, org, w, "appointment", appt_id, "reassign", "assigned", owner, to, "%s: %s" % (scope, reason))

    if scope == "case" and b.lead_id:
        today = date.today().isoformat()
        board = TB.work(db, prog, person=None)
        fus = {f["id"]: f for f in board["follow_ups"]}
        aps = {a["id"]: a for a in board["appointments"]}
        for r in db.query(R).filter(R.organization_id == org, R.lead_id == b.lead_id, R.row_id != appt_id).all():
            if r.assigned_to != case_owner and r.assigned_to != owner:
                continue                                     # someone else's on purpose: leave it, report it
            if r.tab == RS.FOLLOW_UPS:
                fu = fus.get(r.row_id)
                if fu is not None and not fu.get("open"):
                    continue                                 # finished work keeps its author
                moved["follow_ups"].append(r.row_id)
            elif r.tab == RS.APPOINTMENTS:
                ap = aps.get(r.row_id)
                if ap is None or not _booked(ap) or (ap.get("date") or "") < today:
                    continue
                moved["appointments"].append(r.row_id)
            else:
                continue
            prev = r.assigned_to
            v2 = json.loads(r.staff_json or "{}")
            v2["assigned"] = to
            r.staff_json, r.assigned_to, r.staff_changed_at = json.dumps(v2), to, datetime.utcnow()
            sheet_edit(db, org, w, r.tab, r.row_id, "assigned", to)
            audit(db, org, w, "assignment", r.row_id, "reassign", "assigned", prev, to, "case transfer")
        for bt in db.query(BookitReferralBatch).filter(BookitReferralBatch.organization_id == org,
                                                       BookitReferralBatch.origin_lead_id == b.lead_id).all():
            for c in db.query(BookitReferralContact).filter(BookitReferralContact.batch_id == bt.id).all():
                if c.assigned_advisor in (None, owner, case_owner) and c.enrollment_state not in ("completed",):
                    audit(db, org, w, "referral", c.id, "reassign", "assigned_advisor", c.assigned_advisor, to,
                          "case transfer")
                    c.assigned_advisor = to
                    moved["referrals"] += 1
        for o in db.query(BookitOpportunity).filter(BookitOpportunity.organization_id == org,
                                                    BookitOpportunity.lead_id == b.lead_id,
                                                    BookitOpportunity.status.notin_(("sold", "declined", "closed"))).all():
            if o.advisor in (owner, case_owner):
                audit(db, org, w, "opportunity", o.id, "reassign", "advisor", o.advisor, to, "case transfer")
                o.advisor = to
                moved["opportunities"] += 1
    when = "%s %s" % (appt.get("date") or "", appt.get("time") or "")
    stamp = datetime.utcnow().isoformat()
    notify(db, org, to, "handoff_in", "New appointment handed to you",
           body="%s · %s · from %s (%s)." % (appt.get("family") or "A family", when.strip(), owner or "unassigned",
                                             "whole family" if scope == "case" else "this appointment only"),
           ref_type="appointment", ref_id=appt_id, dedupe="handoff_in:%s:%s" % (appt_id, stamp))
    if owner:
        notify(db, org, owner, "handoff_out", "Appointment handed off",
               body="%s · %s is now with %s (%s)." % (appt.get("family") or "A family", when.strip(), to,
                                                      "the family stays yours" if scope == "appointment"
                                                      else "whole family moved"),
               ref_type="appointment", ref_id=appt_id, dedupe="handoff_out:%s:%s" % (appt_id, stamp))
    db.flush()
    kick(prog)
    return {"ok": True, "scope": scope, "host": to, "case_owner": case_owner if scope == "appointment" else to,
            "moved": moved, "family_notified": False}
