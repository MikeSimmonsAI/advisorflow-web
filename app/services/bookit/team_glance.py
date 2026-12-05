"""A supervisor's glance at their own team (owner, Dec 5).

"I need them to see a glance of daily and things upcoming and missed" - for
their advisors only. Built from the same work lists every advisor sees
(team_board.work, one advisor at a time), so a supervisor never sees a family
that isn't one of their advisors'.

* today     - every appointment dated today (Central), with its status;
* upcoming  - booked appointments after today, the next 14 days;
* missed    - no-shows in the last 14 days, past visits never closed out
              (still Booked, no outcome), and follow-ups past their date
              (or due now with no date).
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional

UPCOMING_DAYS = 14
LOOKBACK_DAYS = 14


def _d(s: Optional[str]) -> Optional[date]:
    try:
        return date.fromisoformat(str(s)[:10]) if s else None
    except ValueError:
        return None


def glance(db, prog, team: List[str], today: Optional[date] = None) -> Dict[str, Any]:
    from app.services.programs import restland_sheet as RS
    from app.services.programs import team_board as TB
    today = today or RS._central(datetime.utcnow()).date()
    soon, back = today + timedelta(days=UPCOMING_DAYS), today - timedelta(days=LOOKBACK_DAYS)
    out: Dict[str, Any] = {"date": today.isoformat(), "team": [], "today": [], "upcoming": [],
                           "missed": {"no_shows": [], "not_closed_out": [], "overdue_follow_ups": []}}
    for name in team:
        w = TB.work(db, prog, person=name)
        row = {"advisor": name, "today": 0, "upcoming": 0, "no_shows": 0, "not_closed_out": 0,
               "overdue_follow_ups": 0, "open_follow_ups": 0}
        for a in w.get("appointments") or []:
            if a.get("assigned") != name:
                continue
            d = _d(a.get("date"))
            item = {"advisor": name, "id": a.get("id"), "lead_id": a.get("lead_id"), "family": a.get("family"),
                    "date": a.get("date"), "time": a.get("time"), "how": a.get("how"), "status": a.get("status"),
                    "outcome": a.get("outcome") or "", "phone": a.get("phone")}
            if d == today:
                out["today"].append(item)
                row["today"] += 1
            elif d and today < d <= soon and a.get("status") == "Booked":
                out["upcoming"].append(item)
                row["upcoming"] += 1
            elif d and back <= d < today:
                if a.get("status") == "No-Show":
                    out["missed"]["no_shows"].append(item)
                    row["no_shows"] += 1
                elif a.get("status") == "Booked" and not a.get("outcome"):
                    out["missed"]["not_closed_out"].append(item)
                    row["not_closed_out"] += 1
        for f in w.get("follow_ups") or []:
            if f.get("assigned") != name or not f.get("open"):
                continue
            row["open_follow_ups"] += 1
            due = _d(f.get("follow_up_on"))
            # past its date, or due now with no date set (the board's own "due now")
            if (due and due < today) or (due is None and f.get("due_now")):
                out["missed"]["overdue_follow_ups"].append(
                    {"advisor": name, "id": f.get("id"), "lead_id": f.get("lead_id"), "family": f.get("family"),
                     "follow_up_on": f.get("follow_up_on"), "why": f.get("why"), "phone": f.get("phone")})
                row["overdue_follow_ups"] += 1
        out["team"].append(row)
    key = lambda x: ((x.get("date") or x.get("follow_up_on") or ""), x.get("time") or "")
    out["today"].sort(key=key)
    out["upcoming"].sort(key=key)
    for k in out["missed"]:
        out["missed"][k].sort(key=key, reverse=True)
    return out
