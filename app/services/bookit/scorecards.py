"""Supervisor scorecards (owner, Dec 5 4:34 PM).

Every supervisor sees the whole booking team and the company totals; their
own team comes first and is highlighted. One card per advisor: today's and
upcoming visits, no-shows and visits not closed out (14 days), follow-ups
open and overdue, and recorded sales (this month and this year). Money is
recorded sales only - never estimates."""
from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session


def build(db: Session, prog, w, today: Optional[date] = None) -> Dict[str, Any]:
    from app.models.bookit_models import BookitOpportunity, BookitSale
    from app.services.bookit import team_glance as G
    from app.services.bookit.core import cfg, team_names
    from app.services.bookit.insights import today_ct
    org = prog.organization_id
    today = today or today_ct()
    names = team_names(db, org, active_only=True)
    g = G.glance(db, prog, names, today=today)
    rows = {r["advisor"]: dict(r) for r in g.get("team") or []}
    month0, year0 = today.replace(day=1), today.replace(month=1, day=1)
    for n in names:
        r = rows.setdefault(n, {"advisor": n, "today": 0, "upcoming": 0, "no_shows": 0, "not_closed_out": 0,
                                "open_follow_ups": 0, "overdue_follow_ups": 0})
        r.update(sales_month_cents=0, sales_month=0, sales_year_cents=0, sales_year=0, open_opps=0,
                 open_opp_value_cents=0)
    from app.services.bookit import practice as _pr
    for s in _pr.scope(db.query(BookitSale).filter(BookitSale.organization_id == org, BookitSale.status == "closed"),
                       BookitSale.lead_id, db, org).all():
        who = s.closing_advisor or s.assigned_advisor
        r = rows.get(who)
        if r is None or s.sale_date is None:
            continue
        if s.sale_date >= year0:
            r["sales_year_cents"] += s.net_cents or 0
            r["sales_year"] += 1
        if s.sale_date >= month0:
            r["sales_month_cents"] += s.net_cents or 0
            r["sales_month"] += 1
    for o in db.query(BookitOpportunity).filter(BookitOpportunity.organization_id == org,
                                                BookitOpportunity.status.notin_(("sold", "declined", "closed"))).all():
        r = rows.get(o.advisor)
        if r is not None:
            r["open_opps"] += 1
            r["open_opp_value_cents"] += o.est_value_cents or 0
    sups = cfg(prog).get("supervisors") or {}
    teams = [{"code": c, "supervisor": s.get("name"), "advisors": [n for n in (s.get("team") or []) if n in rows]}
             for c, s in sorted(sups.items())]

    def total(members: List[str]) -> Dict[str, int]:
        keys = ("today", "upcoming", "no_shows", "not_closed_out", "open_follow_ups", "overdue_follow_ups",
                "sales_month_cents", "sales_month", "sales_year_cents", "sales_year", "open_opps",
                "open_opp_value_cents")
        return {k: sum(rows[m].get(k, 0) for m in members if m in rows) for k in keys}

    mine = w.supervisor
    for t in teams:
        t["totals"] = total(t["advisors"])
        t["mine"] = t["code"] == mine
    teams.sort(key=lambda t: (not t["mine"], t["code"]))
    my_team = next((t["advisors"] for t in teams if t["mine"]), [])
    advisors = sorted(rows.values(), key=lambda r: (r["advisor"] not in my_team, r["advisor"]))
    for r in advisors:
        r["on_my_team"] = r["advisor"] in my_team
        r["team"] = next((t["supervisor"] for t in teams if r["advisor"] in t["advisors"]), None)
    return {"today": today.isoformat(), "my_team": mine, "teams": teams, "advisors": advisors,
            "company": total(list(rows))}
