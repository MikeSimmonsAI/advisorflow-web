"""Manager report (owner add-on, Dec 5 s10): what needs a person's decision.

Everything comes from the records that already exist: the board's
appointments and follow-ups, availability, the appointment message log and
the BookIT audit. Nothing is estimated."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

OUTCOME_GRACE = timedelta(hours=2)       # after the scheduled end before an outcome counts as overdue


def build(db: Session, prog, team=None, now: Optional[datetime] = None) -> Dict[str, Any]:
    from app.models.bookit_models import BookitAudit
    from app.models.models import BookingLink
    from app.models.reset_models import AppointmentNotification as N
    from app.services.bookit import availability as AV
    from app.services.programs import team_board as TB
    org = prog.organization_id
    now = now or datetime.utcnow()
    ct_now = AV_now()
    board = TB.work(db, prog, person=None)
    keep = (lambda name: True) if team is None else (lambda name: (name or "") in team)

    def end(a):
        w = AV._when(a)
        return w + timedelta(minutes=int(a.get("minutes") or 45)) if w else None

    live = lambda a: str(a.get("status") or "").startswith(("Booked", "Confirmed")) and not a.get("outcome")
    unassigned_appts = [a for a in board["appointments"] if not a.get("assigned") and live(a)
                        and (a.get("date") or "") >= ct_now.date().isoformat()]
    unassigned_fus = [f for f in board["follow_ups"] if not f.get("assigned") and f.get("open")]
    overdue = [a for a in board["appointments"] if keep(a.get("assigned")) and live(a) and end(a)
               and end(a) + OUTCOME_GRACE < ct_now]
    cutoff = (ct_now - timedelta(days=14)).date().isoformat()
    no_shows = [a for a in board["appointments"] if keep(a.get("assigned"))
                and str(a.get("outcome") or a.get("status") or "").startswith("No-Show") and (a.get("date") or "") >= cutoff]
    follow = {}
    ids = [a["id"] for a in no_shows]
    if ids:
        for r in db.query(N).filter(N.booking_id.in_(ids), N.purpose == "no_show").all():
            follow.setdefault(r.booking_id, []).append(r.status if r.status != "skipped" else "not sent: %s" % r.reason)
    av = [r for r in AV.overview(db, prog) if keep(r["advisor"])]
    since = now - timedelta(days=30)
    handoffs = (db.query(BookitAudit).filter(BookitAudit.organization_id == org, BookitAudit.entity == "appointment",
                                             BookitAudit.action == "reassign", BookitAudit.at >= since)
                .order_by(BookitAudit.at.desc()).limit(50).all())
    pick = lambda a: {k: a.get(k) for k in ("id", "family", "date", "time", "assigned", "visit")}
    return {
        "unassigned": {"appointments": [pick(a) for a in unassigned_appts] if team is None else [],
                       "follow_ups": len(unassigned_fus) if team is None else 0},
        "availability_not_configured": [r["advisor"] for r in av if not r["configured"]],
        "time_off_conflicts": [dict(c, advisor=r["advisor"]) for r in av for c in r["conflicts"]],
        "outcomes_overdue": [pick(a) for a in sorted(overdue, key=lambda a: (a.get("date"), a.get("time") or ""))],
        "no_shows": [dict(pick(a), follow_up=", ".join(follow.get(a["id"], [])) or "none scheduled")
                     for a in no_shows],
        "handoffs": [{"at": h.at.isoformat() + "Z", "appointment": h.entity_id, "from": h.old_value, "to": h.new_value,
                      "why": h.reason, "by": h.user_name} for h in handoffs],
    }


def AV_now() -> datetime:
    """Central wall-clock now (naive), matching the board's dates and times."""
    from zoneinfo import ZoneInfo
    return datetime.now(ZoneInfo("America/Chicago")).replace(tzinfo=None)
