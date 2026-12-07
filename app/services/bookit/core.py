"""BookIT core: who is asking, what they may touch, audit and notifications.

AUTHORIZATION (docs/restland-bookit/permissions.md)
* Identity comes from the session (the User), never from the request body.
* A MANAGER is a manager of the Restland program workspace (the same check
  every program screen uses). Managers see the whole team.
* An ADVISOR is a ProgramTeamMember linked to this login (user_id). An
  advisor sees only records assigned to their own team name, and only while
  BookIT is open to the team (`bookit_live`) and their access isn't
  suspended. Until the owner opens it, BookIT is the owner's alone
  (standing order, Nov 21).
* Every read and write goes through `scope()`; a record outside it answers
  404 (not 403) so ids can't be probed.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from typing import List, Any, Dict, Iterable, Optional

from sqlalchemy.orm import Session

from app.services.programs import restland_sheet as RS

MANAGEMENT = "*management*"


class BookitError(Exception):
    def __init__(self, message: str, status: int = 400, field: Optional[str] = None):
        super().__init__(message)
        self.status = status
        self.field = field                               # the form field the message belongs beside


def cfg(prog) -> Dict[str, Any]:
    return (json.loads(prog.booking_policy_json or "{}").get("bookit") or {})


def save_cfg(db: Session, prog, c: Dict[str, Any]) -> None:
    pol = json.loads(prog.booking_policy_json or "{}")
    pol["bookit"] = c
    prog.booking_policy_json = json.dumps(pol)
    db.flush()


def is_live(prog) -> bool:
    return bool(cfg(prog).get("live"))


WHOLE_TEAM = "Whole team"            # test login: every advisor's work, view only

class Who:
    """The caller, decided on the server."""

    def __init__(self, user, manager: bool, name: Optional[str], member_id: Optional[str], view_only: bool = False,
                 team: Optional[List[str]] = None, supervisor: Optional[str] = None):
        self.user_id = user.id
        self.user_name = getattr(user, "full_name", None) or name or ""
        self.manager = manager
        self.name = name                                 # their team name (None for a manager with no seat)
        self.member_id = member_id
        self.view_only = view_only                       # the owner's test login: sees, never changes
        self.team = list(team or [])                     # a supervisor's advisors (Dec 5)
        self.supervisor = supervisor                     # the supervisor's code, e.g. SUP-001

    @property
    def admin(self) -> bool:
        """Management that may change settings - never a supervisor."""
        return self.manager and not self.supervisor

    def sees(self, *assignees: Optional[str]) -> bool:
        """May this caller see a record assigned to any of these names?"""
        names = [a for a in assignees if a]
        return (self.manager or (self.name is not None and self.name in names)
                or any(n in self.team for n in names))

    def as_dict(self) -> Dict[str, Any]:
        demo = bool(getattr(self, "demo", False))
        name = self.name or self.user_name
        if demo and name:
            name = re.sub(r"\s*\((?:BookIT )?test\)\s*$", "", name, flags=re.I).strip() or name
            name = name.split()[0] if name.split() else name          # owner, Dec 6: just "Mike" at the top
        return {"name": name, "manager": self.manager, "view_only": self.view_only, "demo": demo,
                "supervisor": self.supervisor, "team": self.team if self.supervisor else None}


# Standing order (Nov 21): a new feature is visible only to the owner's own
# logins until he approves it. Until BookIT is opened (`live`), a program
# manager gets in only with one of these logins (or `preview_emails` in the
# BookIT settings) - another org admin of the workspace does not.
OWNER_LOGINS = ("platform@evosyspro.live", "simmonsmj242@gmail.com", "michael.simmons@nsmg.com")


def preview_emails(prog) -> list:
    """The owner's logins plus anyone the owner added (e.g. his co-CEO, Nov 27)."""
    extra = [e.lower() for e in (cfg(prog).get("preview_emails") or []) if e]
    return list(dict.fromkeys([e.lower() for e in OWNER_LOGINS] + extra))


def set_preview_emails(db: Session, prog, w, emails) -> Dict[str, Any]:
    import re as _re
    clean = []
    for e in emails:
        e = str(e or "").strip().lower()
        if e and _re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", e) and e not in [o.lower() for o in OWNER_LOGINS]:
            clean.append(e)
    c = cfg(prog)
    before = c.get("preview_emails") or []
    c["preview_emails"] = list(dict.fromkeys(clean))
    save_cfg(db, prog, c)
    audit(db, prog.organization_id, w, "bookit", prog.id, "preview_access", "emails",
          ",".join(before), ",".join(c["preview_emails"]))
    return {"emails": preview_emails(prog)}


def previewer(prog, user) -> bool:
    emails = preview_emails(prog)
    return (getattr(user, "role", None) == "god_admin"
            or (getattr(user, "email", "") or "").lower() in emails)


def who(db: Session, prog, user, manager: bool) -> Who:
    from app.models.program_models import ProgramTeamMember as M
    m = (db.query(M).filter(M.organization_id == prog.organization_id, M.user_id == user.id).first())
    test = cfg(prog).get("test_login") or {}
    if m is not None and test.get("member_id") == m.id:
        # The owner's test login (Nov 26): BookIT exactly as the chosen advisor
        # sees it, view only - even before BookIT is opened to the team.
        if not test.get("mirrors"):
            raise BookitError("Pick which advisor the test login shows (Management > Settings).", 403)
        if test["mirrors"] == "Test Advisor":
            # Practice mode (Dec 6): works for real, on practice families only.
            from app.services.bookit import practice
            practice.turn_on()
            return Who(user, False, practice.NAME, m.id)
        if test["mirrors"] == WHOLE_TEAM:
            # Owner, Dec 6: the demo login sees every advisor's real work in one
            # place, the way management does - and still changes nothing.
            w = Who(user, True, None, m.id, view_only=True)
            w.demo = True
            return w
        return Who(user, False, test["mirrors"], m.id, view_only=True)
    sup = supervisor_of(prog, user)
    if sup is not None:
        # A supervisor (Dec 5): reads their own advisors' work only, changes nothing.
        code, s = sup
        if not is_live(prog):
            raise BookitError("Restland BookIT isn't open for this login yet.", 403)
        # Owner, Dec 5 4:34 PM: supervisors see ALL of BookIT (every advisor,
        # every record) - their own team is shown first - and the one thing
        # they can change is moving an appointment to someone else.
        return Who(user, True, s.get("name"), None, view_only=True, team=list(s.get("team") or []), supervisor=code)
    if manager:
        if not is_live(prog) and not previewer(prog, user):
            raise BookitError("Restland BookIT isn't open for this login yet.", 403)
        return Who(user, True, m.name if m else None, m.id if m else None)
    if m is None or not is_live(prog):
        raise BookitError("Restland BookIT isn't open for this login yet.", 403)
    if (cfg(prog).get("suspended") or {}).get(m.id):
        raise BookitError("Your BookIT access is paused. Please talk to your manager.", 403)
    return Who(user, False, m.name, m.id)


def assignee_of_lead(db: Session, org: str, lead_id: str) -> Iterable[str]:
    """Every team name a family is assigned to (appointments, follow-ups, new families)."""
    from app.models.program_models import HandoffSheetRow as R
    return [a for (a,) in db.query(R.assigned_to).filter(R.organization_id == org, R.lead_id == lead_id,
                                                          R.assigned_to.isnot(None)).distinct()]


def require_family(db: Session, prog, w: Who, lead_id: str) -> None:
    if not lead_id:
        raise BookitError("No family was picked.")
    from app.models.models import Lead
    lead = db.query(Lead.id).filter(Lead.id == lead_id, Lead.organization_id == prog.organization_id).first()
    if lead is None or not w.sees(*assignee_of_lead(db, prog.organization_id, lead_id),
                                  *_extra_owners(db, prog.organization_id, lead_id)):
        raise BookitError("Not found.", 404)


def _extra_owners(db: Session, org: str, lead_id: str) -> Iterable[str]:
    """Owners through BookIT's own records (a referral contact, an ADD case)."""
    from app.models.bookit_models import BookitAddCase, BookitReferralContact
    out = [a for (a,) in db.query(BookitReferralContact.assigned_advisor).filter(
        BookitReferralContact.organization_id == org, BookitReferralContact.lead_id == lead_id)]
    out += [a for (a,) in db.query(BookitAddCase.assigned_advisor).filter(
        BookitAddCase.organization_id == org, BookitAddCase.contact_lead_id == lead_id)]
    from app.models.bookit_models import BookitWalkIn
    out += [a for (a,) in db.query(BookitWalkIn.assigned_advisor).filter(          # Dec 6: front-desk visits
        BookitWalkIn.organization_id == org, BookitWalkIn.lead_id == lead_id)]
    return [a for a in out if a]


def supervisor_of(prog, user):
    """(code, profile) when this login is one of the program's supervisors."""
    for code, s in (cfg(prog).get("supervisors") or {}).items():
        if s.get("user_id") and s.get("user_id") == getattr(user, "id", None):
            return code, s
    return None


def is_demo(db: Session, user) -> bool:
    """The owner's demo login set to the whole team (Dec 6)."""
    from app.models.program_models import OutreachProgram as P, ProgramTeamMember as M
    from app.models.sales_models import Membership
    orgs = {o for (o,) in db.query(M.organization_id).filter(M.user_id == user.id).all()}
    orgs |= {o for (o,) in db.query(Membership.scope_id).filter(Membership.user_id == user.id,
                                                                 Membership.is_active.is_(True)).all()}
    for org in orgs:
        prog = db.query(P).filter(P.organization_id == org).first()
        t = (cfg(prog).get("test_login") or {}) if prog is not None else {}
        if t.get("user_id") == user.id and t.get("mirrors") == WHOLE_TEAM:
            return True
    return False


def is_view_only(db: Session, user) -> bool:
    """Is this login read-only in BookIT - the owner's test login, or a
    supervisor (who reads their team's work and changes nothing)?"""
    from app.models.program_models import OutreachProgram as P, ProgramTeamMember as M
    from app.models.sales_models import Membership
    orgs = {o for (o,) in db.query(M.organization_id).filter(M.user_id == user.id).all()}
    orgs |= {o for (o,) in db.query(Membership.scope_id).filter(Membership.user_id == user.id,
                                                                 Membership.is_active.is_(True)).all()}
    for org in orgs:
        prog = db.query(P).filter(P.organization_id == org).first()
        if prog is None:
            continue
        t = cfg(prog).get("test_login") or {}
        if t.get("user_id") == user.id and t.get("mirrors") == "Test Advisor":
            return False                                  # practice mode: may change practice families
        if t.get("user_id") == user.id or supervisor_of(prog, user) is not None:
            return True
    return False


def supervisor_code(db: Session, user) -> Optional[str]:
    """The login's supervisor code in any BookIT program it belongs to, or
    None. Used only to let a supervisor through to production approval."""
    from app.models.program_models import OutreachProgram as P
    from app.models.sales_models import Membership
    orgs = {o for (o,) in db.query(Membership.scope_id).filter(Membership.user_id == user.id,
                                                                 Membership.is_active.is_(True)).all()}
    for org in orgs:
        prog = db.query(P).filter(P.organization_id == org).first()
        hit = supervisor_of(prog, user) if prog is not None else None
        if hit:
            return hit[0]
    return None


def team_names(db: Session, org: str, active_only: bool = False):
    from app.models.program_models import ProgramTeamMember as M
    q = db.query(M.name).filter(M.organization_id == org, M.name != "Test Advisor")
    if active_only:
        q = q.filter(M.active.is_(True))
    return [n for (n,) in q.all()]


# ── audit ───────────────────────────────────────────────────────────────────

def audit(db: Session, org: str, w: Optional[Who], entity: str, entity_id: str, action: str,
          field: Optional[str] = None, old=None, new=None, reason: Optional[str] = None, *,
          lead_id: Optional[str] = None, source: Optional[str] = None, outcome: str = "succeeded",
          actor: Optional[str] = None) -> None:
    """The one BookIT audit trail. Time is always the server's (UTC). `actor`
    names a system process when there is no person (e.g. "Follow-up sweep")."""
    from app.models.bookit_models import BookitAudit
    src = source or ("automation" if w is None else ("manager" if w.manager else "advisor"))
    db.add(BookitAudit(organization_id=org, entity=entity, entity_id=entity_id, action=action, field=field,
                       old_value=None if old is None else str(old)[:2000],
                       new_value=None if new is None else str(new)[:2000], reason=(reason or None),
                       user_id=w.user_id if w else None,
                       user_name=(w.name or w.user_name) if w else (actor or "system"),
                       at=datetime.utcnow(), lead_id=lead_id, source=src, outcome=outcome))


CT_ZONE = "America/Chicago"


def ct_label(dt: Optional[datetime], seconds: bool = False) -> str:
    """'Dec 6, 2026 at 10:42 AM CST' from a UTC instant (naive = UTC).
    CST or CDT follows the date - never a fixed -6."""
    if dt is None:
        return "time not recorded"
    from datetime import timezone as _tz
    from zoneinfo import ZoneInfo
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_tz.utc)
    t = dt.astimezone(ZoneInfo(CT_ZONE))
    return t.strftime("%b %-d, %Y at %-I:%M" + (":%S" if seconds else "") + " %p ") + t.tzname()


def iso_utc(dt: Optional[datetime]) -> Optional[str]:
    """One serialization for instants: ISO 8601 in UTC with Z."""
    if dt is None:
        return None
    from datetime import timezone as _tz
    if dt.tzinfo is not None:
        dt = dt.astimezone(_tz.utc).replace(tzinfo=None)
    return dt.isoformat(timespec="seconds") + "Z"


# ── notifications ───────────────────────────────────────────────────────────

def notify(db: Session, org: str, recipient: str, kind: str, title: str, *, body: Optional[str] = None,
           ref_type: Optional[str] = None, ref_id: Optional[str] = None, dedupe: Optional[str] = None) -> bool:
    """One notification per event (dedupe). Bodies stay short and carry no
    more family detail than the recipient may already see."""
    from app.models.bookit_models import BookitNotification as N
    from app.services.bookit import practice as _pr
    if _pr.active():
        recipient = _pr.NAME                              # practice: never pages management or a real advisor
    key = dedupe or "%s:%s:%s:%s" % (kind, recipient, ref_type or "", ref_id or "")
    if db.query(N.id).filter(N.organization_id == org, N.dedupe_key == key).first():
        return False
    db.add(N(organization_id=org, recipient=recipient, kind=kind, title=title[:200], body=(body or "")[:500],
             ref_type=ref_type, ref_id=ref_id, dedupe_key=key[:250], created_at=datetime.utcnow()))
    db.flush()
    return True


def notifications(db: Session, org: str, w: Who, unread_only: bool = False, limit: int = 50):
    from app.models.bookit_models import BookitNotification as N
    mine = [w.name] if w.name else []
    if w.manager:
        mine.append(MANAGEMENT)
    q = db.query(N).filter(N.organization_id == org, N.recipient.in_(mine or ["-"]))
    if unread_only:
        q = q.filter(N.read_at.is_(None))
    rows = q.order_by(N.created_at.desc()).limit(min(max(limit, 1), 200)).all()
    return [{"id": n.id, "kind": n.kind, "title": n.title, "body": n.body, "ref_type": n.ref_type,
             "ref_id": n.ref_id, "for": "management" if n.recipient == MANAGEMENT else "me",
             "at": n.created_at.isoformat() + "Z" if n.created_at else None, "read": n.read_at is not None}
            for n in rows]


def mark_read(db: Session, org: str, w: Who, ids) -> int:
    from app.models.bookit_models import BookitNotification as N
    mine = [w.name] if w.name else []
    if w.manager:
        mine.append(MANAGEMENT)
    n = (db.query(N).filter(N.organization_id == org, N.id.in_(list(ids) or ["-"]), N.recipient.in_(mine or ["-"]),
                            N.read_at.is_(None)).update({N.read_at: datetime.utcnow()}, synchronize_session=False))
    db.flush()
    return n


def sheet_edit(db: Session, org: str, w: Who, tab: str, row_id: str, key: str, value: str,
               retry_safe: bool = False) -> bool:
    """Send a team field to the sheet + app through the board's road (one road).
    retry_safe (close-ticket saves): a repeat of the value already waiting or
    stored adds nothing. Callers that update the stored row themselves first
    (handoffs) leave it off so their edit still reaches the board."""
    import json as _json
    from app.models.program_models import HandoffPendingEdit as E, HandoffSheetRow as R
    from app.services.bookit import practice as _pr
    if _pr.active():
        return _pr.write_field(db, org, tab, row_id, key, value)
    last = (db.query(E.value).filter(E.organization_id == org, E.row_id == row_id, E.tab == tab, E.key == key,
                                     E.applied_at.is_(None)).order_by(E.created_at.desc()).first())
    if last is not None:
        have = last[0] or ""
    elif not retry_safe:
        have = None
    else:
        rec = db.query(R).filter(R.organization_id == org, R.row_id == row_id).first()
        have = (_json.loads(rec.staff_json or "{}").get(key) or "") if rec is not None else None
    if have is not None and str(have) == str(value or ""):
        return False
    db.add(E(organization_id=org, row_id=row_id, tab=tab, key=key, value=value, by_user_id=w.user_id,
             by_name=w.name or w.user_name, created_at=datetime.utcnow()))
    return True


def kick(prog) -> None:
    RS._last_run.pop(prog.id, None)
