"""Restland BookIT logins for the team, and the owner's test advisor login
(owner, Nov 26: "we need to get that built in ... before we do anything, I
need a test account so I can see what it looks like on their side").

* create_login: management only. Finds or creates the person's EvoSys account
  for the email on the Team tab (the existing staff identity path - unknown
  password, must set their own), gives it advisor access to the Restland
  workspace, and links it to their team name. Their work, follow-ups and
  6 Blocks are found by that name, so they see exactly their own.
  It sends nothing by itself; send_setup emails the one-time set-password link
  from the platform's sending address, or hands the link back to pass on.
* Nobody on the team gets in until BookIT is opened to the team (core.who).
* The test login: one extra team member ("Test Advisor", not on the sheet,
  never in the rotation) linked to a login of the owner's choosing. It shows
  BookIT exactly as the chosen advisor sees it, VIEW ONLY, even before BookIT
  is opened (core.who + the router's view-only guard).
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.services.bookit.core import BookitError, Who, audit, cfg, save_cfg, team_names

TEST_NAME = "Test Advisor"


def _member(db: Session, org: str, member_id: str):
    from app.models.program_models import ProgramTeamMember as M
    m = db.query(M).filter(M.organization_id == org, M.id == member_id).first()
    if m is None:
        raise BookitError("Not found.", 404)
    return m


def _account(db: Session, org: str, email: str, full_name: str, actor) -> Any:
    """The person's EvoSys login (found or created) with advisor access to this workspace."""
    from fastapi import HTTPException
    from app.services import sales_staff
    from app.services.workspace_access import grant_workspace_membership
    try:
        email_n = sales_staff.assert_email(email)
        user = sales_staff.find_identity(db, email_n)
        created = user is None
        if created:
            user = sales_staff.create_identity(db, email_n, full_name, actor)
        if getattr(user, "role", None) == "god_admin":
            raise BookitError("That email is an owner login; pick a different one.", 409)
        grant_workspace_membership(db, user.id, org, role="advisor", granted_by=actor.id, commit=False)
    except HTTPException as e:
        raise BookitError(str(e.detail), e.status_code)
    return user, created


def create_login(db: Session, prog, w: Who, actor, member_id: str, email: Optional[str] = None) -> Dict[str, Any]:
    from app.models.program_models import ProgramTeamMember as M
    if not w.manager:
        raise BookitError("Management only.", 403)
    org = prog.organization_id
    m = _member(db, org, member_id)
    email = (email or m.email or "").strip()
    if not email:
        raise BookitError("Add an email for %s on the Team tab first." % m.name)
    user, created = _account(db, org, email, m.name, actor)
    other = db.query(M).filter(M.organization_id == org, M.user_id == user.id, M.id != m.id).first()
    if other is not None:
        raise BookitError("That email's login already belongs to %s." % other.name, 409)
    old = m.user_id
    m.user_id = user.id
    audit(db, org, w, "member", m.id, "login", "user_id", old, user.id)
    db.flush()
    return {"member_id": m.id, "name": m.name, "email": user.email, "new_account": created,
            "has_signed_in": user.last_login_at is not None}


def send_setup(db: Session, prog, w: Who, actor, member_id: str, base_url: str, email_it: bool) -> Dict[str, Any]:
    """A one-time link to set their password (3 days). Emailed, or handed back to pass on."""
    from app.models.models import User
    from app.services import staff_activation
    from app.models.staff_models import PURPOSE_SETUP
    if not w.manager:
        raise BookitError("Management only.", 403)
    m = _member(db, prog.organization_id, member_id)
    user = db.query(User).filter(User.id == m.user_id).first() if m.user_id else None
    if user is None:
        raise BookitError("Create %s's login first." % m.name)
    _row, raw = staff_activation.issue(db, user, actor, purpose=PURPOSE_SETUP)
    url = staff_activation.activation_url(base_url, raw) + "&brand=restland"
    sent = _email(user, url, base_url) if email_it else False
    audit(db, prog.organization_id, w, "member", m.id, "setup_link", "emailed", None, bool(sent))
    db.flush()
    return {"emailed": sent, "to": user.email, "setup_url": None if sent else url}


RESTLAND_SENDER = "Restland BookIT"


def sender():
    """Sent from the support address (owner rule: outgoing email only from
    support@evosyspro.live) under Restland's name. Set explicitly: left empty it
    fell back to the server's default sender, noreply@bookaboost.live (Nov 27)."""
    from types import SimpleNamespace
    from app.services.brand_config import FROZEN_BRAND_DEFAULTS
    return SimpleNamespace(resend_api_key=None, from_name=RESTLAND_SENDER,
                           from_email=FROZEN_BRAND_DEFAULTS["evosyspro"]["support_email"])


def setup_email(first: str, url: str, base_url: str) -> str:
    """The setup email, also shown to the owner before anything is sent."""
    signin = base_url.rstrip("/") + "/restland"
    return ("<p>Hi %s,</p>"
            "<p>Your Restland BookIT login is ready. BookIT is where you'll see your appointments, "
            "follow-ups and Family Circle, all in one place.</p>"
            "<p><b>1.</b> <a href=\"%s\">Set your password</a> - this link works once and expires in 3 days.<br>"
            "<b>2.</b> Sign in at <a href=\"%s\">%s</a> with this email address and your new password.<br>"
            "<b>3.</b> Choose <b>Open BookIT</b> to go to My Day.</p>"
            "<p>On your phone, open the same sign-in page and add it to your home screen.</p>"
            "<p>Questions? Ask your manager.</p><p>Restland BookIT</p>" % (first, url, signin, signin))


def _email(user, url: str, base_url: str) -> bool:
    try:
        from app.services.email_service import send_email_via_provider
    except Exception:  # pragma: no cover
        return False
    first = (user.full_name or "").split(" ")[0] or "there"
    try:
        r = send_email_via_provider(to_email=user.email, subject="Your Restland BookIT login",
                                    body_html=setup_email(first, url, base_url), org=sender(),
                                    message_type="transactional")
        return bool(r and r.get("success"))
    except Exception:
        return False


# ── the owner's test login ──────────────────────────────────────────────────

def test_login(db: Session, prog) -> Dict[str, Any]:
    from app.models.models import User
    t = cfg(prog).get("test_login") or {}
    user = db.query(User).filter(User.id == t.get("user_id")).first() if t.get("user_id") else None
    return {"email": user.email if user else None, "mirrors": t.get("mirrors"),
            "member_id": t.get("member_id"), "has_signed_in": bool(user and user.last_login_at)}


def set_test_login(db: Session, prog, w: Who, actor, email: Optional[str], mirrors: Optional[str]) -> Dict[str, Any]:
    from app.models.program_models import ProgramTeamMember as M
    from app.services.bookit.core import team_names
    if not w.manager:
        raise BookitError("Management only.", 403)
    org = prog.organization_id
    c = cfg(prog)
    t = dict(c.get("test_login") or {})
    if mirrors is not None:
        from app.services.bookit.core import WHOLE_TEAM
        if mirrors not in (TEST_NAME, WHOLE_TEAM) and mirrors not in team_names(db, org):
            raise BookitError("Pick someone on the team, the whole team, or practice mode.")
        t["mirrors"] = mirrors
    if email:
        m = db.query(M).filter(M.organization_id == org, M.name == TEST_NAME).first()
        if m is None:
            m = M(organization_id=org, name=TEST_NAME, source="board", active=False)
            db.add(m)
            db.flush()
        from app.models.models import User
        existing = db.query(User).filter(User.email == email.strip().lower()).first()
        if existing is not None and (existing.role in ("god_admin", "super_admin", "org_admin")
                                     or existing.id == actor.id):
            raise BookitError("Use a separate email for the test login (for example yourname+bookittest@gmail.com), "
                              "not one of your real logins.", 409)
        user, _created = _account(db, org, email, "Mike Simmons (BookIT test)", actor)
        other = db.query(M).filter(M.organization_id == org, M.user_id == user.id, M.id != m.id).first()
        if other is not None:
            raise BookitError("That email's login already belongs to %s." % other.name, 409)
        m.user_id = user.id
        t.update({"member_id": m.id, "user_id": user.id})
    if not t.get("member_id"):
        raise BookitError("Give the test login an email first.")
    audit(db, org, w, "test_login", t["member_id"], "update", "test_login", (c.get("test_login") or {}), t)
    c["test_login"] = t
    save_cfg(db, prog, c)
    if t.get("mirrors") == TEST_NAME:
        from app.services.bookit import practice
        if not practice.lead_ids(db, org):
            practice.reset(db, prog, getattr(prog, "booking_user_id", None) or t.get("user_id") or actor.id)
    return test_login(db, prog)


# ── supervisors (owner, Dec 5) ──────────────────────────────────────────────
#
# A supervisor sees ONLY their own advisors' work (owner, Dec 5: "they need
# to only see their team"), read-only, on one screen: today, upcoming and
# missed. They are never in the rotation and never an advisor, and they are
# NOT workspace managers - their access is a plain workspace seat plus their
# profile here (code, phone, team), which BookIT checks on every request.

import re as _re

_SUP_CODE = _re.compile(r"^SUP-\d{3}$")


def supervisors(db: Session, prog) -> List[Dict[str, Any]]:
    from app.models.models import User
    out = []
    for code, s in sorted((cfg(prog).get("supervisors") or {}).items()):
        u = db.query(User).filter(User.id == s.get("user_id")).first() if s.get("user_id") else None
        out.append({"code": code, "name": s.get("name"), "email": u.email if u else s.get("email"),
                    "phone": s.get("phone"), "team": list(s.get("team") or []), "has_login": u is not None,
                    "signed_in": bool(u and u.last_login_at), "active": bool(u and u.is_active)})
    return out


def add_supervisor(db: Session, prog, actor, code: str, name: str, email: str, phone: Optional[str],
                   base_url: str, email_it: bool, team: Optional[List[str]] = None) -> Dict[str, Any]:
    """Owner only (checked by the router). Find or create the login, give it
    manager access to this workspace, save the profile, and - if they have
    never signed in - send (or hand back) a one-time set-password link."""
    from app.services import sales_staff, staff_activation
    from app.services.workspace_access import grant_workspace_membership
    from app.models.staff_models import PURPOSE_SETUP
    from app.models.program_models import ProgramTeamMember as M
    from fastapi import HTTPException
    code = (code or "").strip().upper()
    name = " ".join((name or "").split())
    if not _SUP_CODE.match(code):
        raise BookitError("Supervisor code looks like SUP-001.")
    if not name or len(name) > 80:
        raise BookitError("Add the supervisor's name.")
    org = prog.organization_id
    try:
        email_n = sales_staff.assert_email(email)
        user = sales_staff.find_identity(db, email_n)
        created = user is None
        if created:
            user = sales_staff.create_identity(db, email_n, name, actor)
        if getattr(user, "role", None) == "god_admin":
            raise BookitError("That email is an owner login; pick a different one.", 409)
        if db.query(M).filter(M.organization_id == org, M.user_id == user.id).first() is not None:
            raise BookitError("That login belongs to an advisor on the team.", 409)
        # a plain seat - never manager: what they see is decided by their team below
        grant_workspace_membership(db, user.id, org, role="advisor", granted_by=actor.id, commit=False)
    except HTTPException as e:
        raise BookitError(str(e.detail), e.status_code)
    c = cfg(prog)
    sups = dict(c.get("supervisors") or {})
    for other, s in sups.items():
        if other != code and s.get("user_id") == user.id:
            raise BookitError("That login is already supervisor %s." % other, 409)
    before = sups.get(code)
    names = team_names(db, org)
    if team is None:
        team = list((before or {}).get("team") or [])
    bad = [t for t in team if t not in names]
    if bad:
        raise BookitError("Not on the Restland team: %s." % ", ".join(bad))
    sups[code] = {"name": name, "email": user.email, "phone": (phone or "").strip()[:30] or None,
                  "user_id": user.id, "team": list(dict.fromkeys(team))}
    c["supervisors"] = sups
    save_cfg(db, prog, c)
    audit(db, org, None, "supervisor", code, "add" if before is None else "update", "profile", before, sups[code],
          reason="by %s" % (getattr(actor, "email", None) or "owner"))
    link = {"emailed": False, "setup_url": None}
    # A new set-password link cancels the earlier one, so only make one when
    # this is a new account or the owner asked for the email (Dec 5: changing
    # teams re-issued Kirk's and Tisdale's links).
    if user.last_login_at is None and (created or email_it):
        _row, raw = staff_activation.issue(db, user, actor, purpose=PURPOSE_SETUP)
        url = staff_activation.activation_url(base_url, raw) + "&brand=restland"
        sent = _email(user, url, base_url) if email_it else False
        link = {"emailed": sent, "setup_url": None if sent else url}
    db.flush()
    return {"code": code, "name": name, "email": user.email, "new_account": created, **link}
