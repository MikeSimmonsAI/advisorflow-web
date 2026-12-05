"""WHICH CUSTOMER WORKSPACES MAY THIS PERSON ENTER — and nothing else.

THE BUG THIS CLOSES
-------------------
Customer tenancy in this codebase has been ONE COLUMN: `users.organization_id`.
`Membership` with `SCOPE_CUSTOMER_ORG` has existed since the sales models were
written and grants nothing - two separate files say so in their own comments:

    customer_activation.py  "There is no customer membership table - Membership
                             with SCOPE_CUSTOMER_ORG exists but grants nothing"
    customer_provisioning.py "there is no additive customer membership"

BOTH OF THOSE COMMENTS ARE GONE NOW, and the second one took longer than it
should have. `customer_activation.add_existing_user` was migrated when this
module landed; `customer_provisioning.lookup_identity` was not, so it went on
refusing brand-sales staff and anybody homed in another customer for a reason
that had stopped being true. Every caller of `add_customer_user` inherited
that refusal, which is how the Launch Engine came to tell an operator to
invent a second email address for one human. Both now grant through
`grant_workspace_membership` below.

One column means one workspace per identity, forever. So D'Angelo, who sells
BookaBoost AND administers We Epic Game, could be one or the other and never
both: `add_existing_user` refuses outright with a 409 rather than move him, and
`HomeRedirect` sends anybody with a NULL organization_id to /sales. There was no
door into a workspace because there was nothing that could describe holding two.

WHAT IS AUTHORITATIVE NOW
-------------------------
An ACTIVE `Membership` row with `scope_type = customer_org`. That is the only
thing any function here reads. `users.organization_id` is not consulted by any
authorization decision in this module.

The column does not vanish - hundreds of routes still resolve the current tenant
through it, and P0's `active_workspace_org_id` is the seam where that resolution
happens. It is now a MIGRATION SOURCE rather than an authority:
`backfill_from_legacy_column` materialises it into real memberships, at startup
for everybody and again at login for the individual, so no existing customer
user loses access on the deploy that flips the authority over.

WHAT THIS MODULE DOES NOT ANSWER
--------------------------------
WHICH DATA a person may see once they are inside. Membership answers "can Jason
enter Restland". `lead_scope` answers "which Restland leads may Jason read", and
the answer is still his own. Two advisors in one workspace both hold a
membership and neither gets the other's book. Keeping those separate is the
whole point: mixing them is how "you are in this org" quietly became "you may
read this org".

WORKSPACE ROLE IS NOT PLATFORM ROLE
-----------------------------------
`Membership.role` on a customer_org row is the person's role IN THAT WORKSPACE.
It is never inferred from `users.role`, and `users.role` is never inferred from
it. D'Angelo is a sales_manager on the platform and an org_admin inside We Epic
Game; both are true, neither implies the other.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.deps import get_current_user, get_db
from app.models.models import Organization, Platform, User
from app.models.sales_models import (
    Membership, SCOPE_CUSTOMER_ORG, SCOPE_BRAND_SALES_ORG,
    SCOPE_PLATFORM, ROLE_BRAND_EXECUTIVE,
)

_log = logging.getLogger(__name__)
_sec = logging.getLogger("security.authz")

# Per-request memo, exactly as sales_access does it. Same name shape so the two
# are recognisably the same mechanism rather than two inventions.
_MEMBERSHIP_MEMO = "_workspace_memberships_memo"

# Roles a person can hold INSIDE a customer workspace. Deliberately the customer
# vocabulary and nothing else: no god_admin, because provisioning must never be
# able to mint one, and no sales_manager/sales_rep, because those are the BRAND
# sales vocabulary and reusing them here is how two scopes start sharing a
# meaning they do not have.
# "manager" (2026-10-06): a customer's sales/operations manager. Sees and works
# every lead, conversation, campaign and report in THAT workspace, like
# org_admin - but not the workspace's user administration or its organization
# settings / integration credentials (deps.require_org_admin). Granted to an
# EXISTING login through God -> Manage Access; never creates a user.
# "spectator" (2026-10-19): sees the workspace like a manager, changes nothing -
# every write is refused centrally (services/spectator.py, deps.get_current_user).
WORKSPACE_ROLES = ("org_admin", "advisor", "viewer", "super_admin", "manager", "spectator")
DEFAULT_WORKSPACE_ROLE = "advisor"

# The header a client uses to say which workspace it is currently in. It is a
# REQUEST, never a grant: every function below re-checks it against a real
# membership, so a hand-typed id gets the same answer as a clicked one.
WORKSPACE_HEADER = "X-Workspace-Id"


def is_god(user: User) -> bool:
    return getattr(user, "role", None) == "god_admin"


# ─────────────────────────────────────────────────────────────────────────────
# READING MEMBERSHIP
# ─────────────────────────────────────────────────────────────────────────────

def workspace_memberships(user: User, db: Session) -> List[Membership]:
    """Active customer-workspace memberships for this user.

    Empty for a platform-only identity, which is the correct answer and the one
    the Workspace button reads: no memberships, no button.
    """
    if not user:
        return []
    cached = getattr(user, _MEMBERSHIP_MEMO, None)
    if cached is not None:
        return cached
    rows = (
        db.query(Membership)
        .filter(
            Membership.user_id == user.id,
            Membership.scope_type == SCOPE_CUSTOMER_ORG,
            Membership.is_active.is_(True),
        )
        .all()
    )
    try:
        setattr(user, _MEMBERSHIP_MEMO, rows)
    except Exception:
        # An instance that will not take an attribute must not break
        # authorisation - it just costs a query.
        pass
    return rows


def invalidate_workspace_memberships(user: User) -> None:
    """Drop the memo after writing a membership for this user in this request.

    Invite acceptance does exactly that, and a memo with no way to clear it is a
    bug waiting for the one caller that needs it.
    """
    try:
        setattr(user, _MEMBERSHIP_MEMO, None)
    except Exception:
        pass


def workspace_org_ids(user: User, db: Session) -> List[str]:
    """Organization ids this person may enter.

    god_admin is NOT widened to every organization here. The owner reaches any
    customer through X-Org-Override and the God console, which is its own
    audited door with its own banner; quietly returning 400 workspaces in a
    switcher menu would be a different feature wearing this one's clothes.
    """
    return [m.scope_id for m in workspace_memberships(user, db)]


def has_workspace(user: User, db: Session, organization_id: str) -> bool:
    if not organization_id:
        return False
    return organization_id in workspace_org_ids(user, db)


def workspace_role(user: User, db: Session, organization_id: str) -> Optional[str]:
    """This person's role IN THAT WORKSPACE, or None. Never `users.role`."""
    for m in workspace_memberships(user, db):
        if m.scope_id == organization_id:
            return m.role
    return None


def platform_memberships(user: User, db: Session) -> List[Membership]:
    """Brand-sales memberships, read through the module that owns them."""
    from app.services import sales_access
    return sales_access.sales_memberships(user, db)


def has_back_office(user: User, db: Session) -> bool:
    """May this person stand in the brand sales back office?

    Asks sales_access rather than re-deriving it, so the button and the /sales
    routes can never disagree about who is allowed in.
    """
    from app.services import sales_access
    return sales_access.is_sales_member(user, db)


# ─────────────────────────────────────────────────────────────────────────────
# PLATFORM-LOGIN AUTHORITY — which brand hostnames may this identity log in from
# ─────────────────────────────────────────────────────────────────────────────

def user_authorized_platform_slugs(user: User, db: Session) -> set:
    """Every brand hostname slug this identity is authorized to authenticate from.

    Three independent sources — all respect is_active:

      A. LEGACY CUSTOMER TENANCY  — users.organization_id → Organization → Platform.
         Legacy orgs with no platform_id continue defaulting to 'bookaboost'.
         Preserved for backward compatibility; no existing user loses access.

      B. ACTIVE BRAND-SALES MEMBERSHIP — Membership(scope_type=brand_sales_org)
         → BrandSalesOrg → Platform. Covers salespeople who have no customer org.

      C. ACTIVE PLATFORM MEMBERSHIP — Membership(scope_type=platform)
         → Platform directly. Covers brand_executive and other platform-scoped
         roles (e.g. Michael: brand_executive on EvoSys Pro with NULL org).

    Returns empty set if the user has no platform authority at all. Callers MUST
    treat an empty set as a refusal — no default, no fallback slug.

    This is the canonical resolver. auth_router imports this function; it must
    never re-derive platform authority inline.
    """
    from app.models.sales_models import BrandSalesOrg

    slugs: set = set()

    # Source A: legacy customer tenancy
    if getattr(user, "organization_id", None):
        org = db.query(Organization).filter(
            Organization.id == user.organization_id
        ).first()
        if org:
            plat = (
                db.query(Platform).filter(Platform.id == org.platform_id).first()
                if org.platform_id else None
            )
            slugs.add(plat.slug if plat else "bookaboost")

    # Source B: active brand-sales memberships
    sales_rows = (
        db.query(Platform.slug)
        .join(BrandSalesOrg, BrandSalesOrg.platform_id == Platform.id)
        .join(Membership, Membership.scope_id == BrandSalesOrg.id)
        .filter(
            Membership.user_id == user.id,
            Membership.scope_type == SCOPE_BRAND_SALES_ORG,
            Membership.is_active.is_(True),
            BrandSalesOrg.is_active.is_(True),
        )
        .all()
    )
    slugs.update(r[0] for r in sales_rows)

    # Source C: active platform-scoped memberships (brand_executive and peers)
    platform_rows = (
        db.query(Platform.slug)
        .join(Membership, Membership.scope_id == Platform.id)
        .filter(
            Membership.user_id == user.id,
            Membership.scope_type == SCOPE_PLATFORM,
            Membership.is_active.is_(True),
        )
        .all()
    )
    slugs.update(r[0] for r in platform_rows)

    # Source D: active customer-workspace memberships. A login added to a
    # customer's workspace on Manage Access (Membership scope customer_org)
    # with no legacy users.organization_id - e.g. Kerry on SCI - must be able
    # to sign in on that customer's brand domain. Same default as Source A: an
    # organization with no platform_id is 'bookaboost'.
    org_rows = (
        db.query(Organization.platform_id)
        .join(Membership, Membership.scope_id == Organization.id)
        .filter(
            Membership.user_id == user.id,
            Membership.scope_type == SCOPE_CUSTOMER_ORG,
            Membership.is_active.is_(True),
        )
        .all()
    )
    pids = {r[0] for r in org_rows if r[0]}
    if any(not r[0] for r in org_rows):
        slugs.add("bookaboost")
    if pids:
        slugs.update(r[0] for r in db.query(Platform.slug).filter(Platform.id.in_(pids)).all())

    return slugs


# ─────────────────────────────────────────────────────────────────────────────
# THE AUTHORIZED CONTEXT LIST — built by the server, never by the browser
# ─────────────────────────────────────────────────────────────────────────────

def _is_sci_org(db, org_id) -> bool:
    try:
        from app.services import sms_programs
        return sms_programs.is_sci_org(db, org_id)
    except Exception:                                    # pragma: no cover
        return False


def _experience(db, user, org, is_program) -> str:
    try:
        from app.services.program_experience import experience_for
        return experience_for(db, user, org, is_program)
    except Exception:  # pragma: no cover - never let a hint break login
        _log.warning("could not resolve experience for %s", getattr(org, "id", None), exc_info=True)
        return "platform"


def _roofing_enabled(org) -> bool:
    """Opens the Roofing APP as this workspace's home: the program is switched
    on AND the business is a roofing company (or names no industry). A funeral
    home with the Roofing capability keeps its own identity - see
    program_experience.roofing_identity."""
    try:
        from app.services.program_experience import roofing_identity
        return roofing_identity(org)
    except Exception:  # pragma: no cover - never let a hint break login
        return False


def _jewelry_enabled(org) -> bool:
    """Opens the Gold & Jewelry app: explicit `jewelry_program` key and a
    jewelry (or neutral) identity - never by name or slug."""
    try:
        from app.services.program_experience import jewelry_identity
        return jewelry_identity(org)
    except Exception:  # pragma: no cover - never let a hint break login
        return False


def _acquisition_ops(db: Session, user: User) -> List[Dict[str, Any]]:
    try:
        from app.services.acquisition.common import acquisition_identity
        from app.services.acquisition.engine import operator_org_ids
        from app.services.acquisition.admins import is_master
        if is_master(db, user):
            # The platform owner gets ONE Program Access card: the EvoSys Acquisition
            # Hub (master pool + every client's operations). God-level rights are
            # still checked on every owner-only endpoint, not by this card.
            return [{"type": "acquisition_ops", "organization_id": "acquisition-hub",
                     "organization_name": "EvoSys Pro", "path": "/acquisition-ops", "hub": True}]
        ids = operator_org_ids(db, user)
        if not ids:
            return []
        orgs = db.query(Organization).filter(Organization.id.in_(ids)).all()
        return [{"type": "acquisition_ops", "organization_id": o.id, "organization_name": o.name,
                 "path": "/acquisition-ops"} for o in orgs if acquisition_identity(o) and o.is_active is not False]
    except Exception:  # pragma: no cover - never let a hint break login
        _log.warning("could not resolve acquisition operator access", exc_info=True)
        return []


def _volt_contexts(db: Session, user: User) -> List[Dict[str, Any]]:
    try:
        from app.services.volt.common import contexts_for
        return contexts_for(db, user)
    except Exception:  # pragma: no cover - never let a hint break login
        _log.warning("could not resolve VOLT access", exc_info=True)
        return []


def _consumer_leads_contexts(db: Session, user: User) -> List[Dict[str, Any]]:
    """Consumer Leads (a VOLT Marketing subsidiary): its own card, decided by
    its own access rules in app/services/volt/leads.py."""
    try:
        from app.services.volt.leads import contexts_for
        return contexts_for(db, user)
    except Exception:  # pragma: no cover - never let a hint break login
        _log.warning("could not resolve Consumer Leads access", exc_info=True)
        return []


def _client_growth_contexts(db: Session, user: User) -> List[Dict[str, Any]]:
    try:
        from app.services.client_growth.access import contexts_for
        return contexts_for(db, user)
    except Exception:  # pragma: no cover - never let a hint break login
        _log.warning("could not resolve Client Growth access", exc_info=True)
        return []


def _acquisition_enabled(org) -> bool:
    """Opens the managed-acquisition client portal (Issue #452) - explicit
    `client_acquisition` key and a cleaning identity, never by name or slug."""
    try:
        from app.services.program_experience import acquisition_identity
        return acquisition_identity(org)
    except Exception:  # pragma: no cover - never let a hint break login
        return False


def _retention_enabled(db: Session, org) -> bool:
    """Opens the insurance retention workspace (#499): an insurance agency
    (explicit `insurance_agency`) whose agency_retention_settings row is
    enabled. Max Life and every other agency keep their existing door."""
    try:
        from app.services.program_experience import insurance_identity
        if not insurance_identity(org):
            return False
        from app.models.agency_retention_models import AgencyRetentionSettings
        row = db.query(AgencyRetentionSettings.enabled).filter(
            AgencyRetentionSettings.organization_id == org.id).first()
        return bool(row and row[0])
    except Exception:  # pragma: no cover - never let a hint break login
        return False


def _agency_member(db: Session, user, org) -> bool:
    try:
        from app.models.agency_access_models import AgencyMemberAccess
        return db.query(AgencyMemberAccess.id).filter(AgencyMemberAccess.organization_id == org.id,
                                                      AgencyMemberAccess.user_id == user.id).first() is not None
    except Exception:  # noqa: BLE001 - presentation only
        return False


def _retention_presentation(db: Session, org) -> Optional[Dict[str, Any]]:
    if not _retention_enabled(db, org):
        return None
    try:
        from app.services.agency import retention
        settings = retention.get_settings(db, org.id)
        p = retention.presentation_for(settings, org)
        p["kind"] = "insurance_retention"
        return p
    except Exception:  # pragma: no cover - never let a hint break login
        return None


def program_brand(db: Session, user: User, host_slug: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """The brand whose look this person's Program Access should wear, or None.

    Decided by the server from real data, never per person:
      * a brand domain (the request's Origin names a brand) wins when this
        login belongs to that brand; a brand domain the login does not belong
        to gives None;
      * on any other address (localhost, a preview host) the login's EXPLICIT
        brand links decide - organizations with a platform set, brand sales
        teams, platform memberships - and only when they name exactly one brand.
        The legacy "no platform means BookaBoost" default is NOT used here, so
        an EvoSys operator never turns BookaBoost by accident;
      * god and super admins get None (their launcher is unchanged).

    None means "the existing look". Never raises.
    """
    try:
        if getattr(user, "role", None) in ("god_admin", "super_admin"):
            return None
        host = (host_slug or "").strip().lower() or None
        slug = None
        if host:
            slug = host if host in user_authorized_platform_slugs(user, db) else None
        else:
            from app.models.sales_models import BrandSalesOrg
            pids = set()
            org_ids = [m.scope_id for m in workspace_memberships(user, db)]
            if getattr(user, "organization_id", None):
                org_ids.append(user.organization_id)
            if org_ids:
                pids.update(r[0] for r in db.query(Organization.platform_id)
                            .filter(Organization.id.in_(org_ids),
                                    Organization.platform_id.isnot(None)).all())
            bso_ids = [m.scope_id for m in platform_memberships(user, db)]
            if bso_ids:
                pids.update(r[0] for r in db.query(BrandSalesOrg.platform_id)
                            .filter(BrandSalesOrg.id.in_(bso_ids)).all())
            pids.update(r[0] for r in db.query(Membership.scope_id).filter(
                Membership.user_id == user.id, Membership.scope_type == SCOPE_PLATFORM,
                Membership.is_active.is_(True)).all())
            pids.discard(None)
            if len(pids) == 1:
                row = db.query(Platform.slug).filter(Platform.id == next(iter(pids))).first()
                slug = row[0] if row else None
        if not slug:
            return None
        from app.services import brand_config
        cfg = brand_config.config_for_slug(db, slug)
        return {"slug": slug, "name": cfg.get("display_name") or slug,
                "theme": cfg.get("theme_slug") or slug}
    except Exception:                                    # pragma: no cover
        _log.warning("could not resolve program brand for %s",
                     getattr(user, "id", None), exc_info=True)
        return None


def _supervisor_orgs(db: Session, user: User) -> set:
    """Workspaces where this login is a Restland BookIT supervisor (owner,
    Dec 5): they see their own team in BookIT and nothing else there."""
    out = set()
    try:
        from app.services.programs import identity as _ident
        from app.services.bookit import core as _bk
        for (org,) in db.query(Membership.scope_id).filter(
                Membership.user_id == user.id, Membership.scope_type == SCOPE_CUSTOMER_ORG,
                Membership.is_active.is_(True)).all():
            prog = _ident.program_for_org(db, org)
            if prog is not None and _bk.supervisor_of(prog, user) is not None:
                out.add(org)
    except Exception:                                    # pragma: no cover - never break sign-in
        _log.warning("_supervisor_orgs failed for %s", getattr(user, "id", None), exc_info=True)
    return out


def bookit_only_orgs(db: Session, user: User) -> set:
    """Workspaces where this login exists ONLY for Restland BookIT (owner, Nov 26:
    a team or test login must see BookIT and nothing else of the workspace).

    A login linked to a BookIT team member whose role in that workspace is not a
    manager role. Owners, super/org admins and managers are never restricted."""
    if user is None or getattr(user, "role", None) in ("god_admin", "super_admin", "org_admin"):
        return set()
    try:
        from app.models.program_models import ProgramTeamMember as _TM
        orgs = {o for (o,) in db.query(_TM.organization_id).filter(_TM.user_id == user.id).all()}
        orgs |= _supervisor_orgs(db, user)               # a BookIT supervisor: their team view only (Dec 5)
        if not orgs:
            return set()
        mgr = {o for (o, r) in db.query(Membership.scope_id, Membership.role).filter(
            Membership.user_id == user.id, Membership.scope_type == SCOPE_CUSTOMER_ORG,
            Membership.is_active.is_(True)).all() if r in ("org_admin", "super_admin", "manager")}
        return orgs - mgr
    except Exception:                                    # pragma: no cover - never break sign-in
        _log.warning("bookit_only_orgs failed for %s", getattr(user, "id", None), exc_info=True)
        return set()


def _bookit_contexts(db: Session, user: User, workspaces: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """RESTLAND BOOKIT (owner directive v2.0, Nov 25): a card only for someone
    BookIT itself would let in - the owner's logins until it's opened to the
    team, then each linked advisor. /restland-bookit re-checks every call.
    Its own list (not a product context) so the Restland workspace card stays."""
    out: List[Dict[str, Any]] = []
    try:
        from app.models.program_models import OutreachProgram as _OP, ProgramTeamMember as _TM
        from app.services.bookit import core as _bk
        from app.services.programs import identity as _ident
        if is_god(user):
            # The owner's God Mode login holds no workspace membership; it
            # enters a customer by selecting it. One card per handoff-sheet program.
            for prog in db.query(_OP).all():
                if (json.loads(prog.booking_policy_json or "{}").get("handoff_sheet") or {}).get("id"):
                    org = db.query(Organization).filter(Organization.id == prog.organization_id).first()
                    out.append({"type": "restland_bookit", "label": "Restland BookIT",
                                "organization_id": prog.organization_id,
                                "organization_name": org.name if org else "Restland",
                                "path": "/program/restland-bookit"})
            return out
        for w in workspaces:
            if not w.get("is_program"):
                continue
            prog = _ident.program_for_org(db, w["organization_id"])
            if prog is None or not (json.loads(prog.booking_policy_json or "{}").get("handoff_sheet") or {}).get("id"):
                continue                                 # BookIT is the handoff-sheet program's (Restland)
            member = db.query(_TM.id).filter(_TM.organization_id == w["organization_id"],
                                             _TM.user_id == user.id).first()
            manager = w.get("role") in ("org_admin", "super_admin", "manager")
            test = (_bk.cfg(prog).get("test_login") or {}).get("user_id") == user.id   # owner's test login
            sup = _bk.supervisor_of(prog, user) is not None and _bk.is_live(prog)       # a supervisor (Dec 5)
            if (manager and (_bk.is_live(prog) or _bk.previewer(prog, user))) or (member and (_bk.is_live(prog) or test)) or sup:
                out.append({"type": "restland_bookit", "label": "Restland BookIT",
                            "organization_id": w["organization_id"], "path": "/program/restland-bookit"})
    except Exception:
        _log.warning("could not resolve Restland BookIT card for %s", user.id, exc_info=True)
    return out


def authorized_contexts(db: Session, user: User, host_slug: Optional[str] = None) -> Dict[str, Any]:
    """Every context this caller may enter, and where they should land.

    THE SERVER BUILDS THIS. The browser renders it. A context that is not in
    this list does not exist as far as the UI is concerned, and - separately,
    because button visibility is never the control - every route behind it
    re-checks membership on its own.
    """
    contexts: List[Dict[str, Any]] = []

    # ── platform / back office ──
    if is_god(user):
        contexts.append({
            "type": "platform",
            "label": "Platform Console",
            "role": "god_admin",
            "path": "/god",
        })
    for m in platform_memberships(user, db):
        contexts.append({
            "type": "platform",
            "label": _brand_sales_label(db, m.scope_id),
            "role": m.role,
            "brand_sales_org_id": m.scope_id,
            "path": "/sales",
        })

    # ── executive contexts ────────────────────────────────────────────────────
    # Two paths build this list — god root authority and normal membership.
    #
    # GOD ROOT AUTHORITY: god_admin sees every platform as an executive context.
    # God does not require a brand_executive membership row. Authority derives
    # from root platform ownership. The UI presents one entry per platform so
    # god explicitly selects which brand's Executive Suite to enter (brand
    # isolation is preserved through that explicit selection).
    #
    # NORMAL PATH: a user with an active Membership(scope_type=SCOPE_PLATFORM,
    # role=ROLE_BRAND_EXECUTIVE) gets the brands they hold that grant on.
    executive: List[Dict[str, Any]] = []

    if getattr(user, "role", None) == "god_admin":
        # God sees all platforms — one executive entry per platform.
        all_platforms = db.query(Platform).order_by(Platform.name).all()
        for plat in all_platforms:
            executive.append({
                "type": "executive",
                "label": "%s Executive Suite" % plat.name,
                "role": "brand_executive",
                "platform_id": str(plat.id),
                "platform_name": plat.name,
                "path": "/executive",
            })
    else:
        exec_mems = (
            db.query(Membership)
            .filter(
                Membership.user_id == user.id,
                Membership.scope_type == SCOPE_PLATFORM,
                Membership.role == ROLE_BRAND_EXECUTIVE,
                Membership.is_active.is_(True),
            )
            .all()
        )
        if exec_mems:
            plat_ids = [m.scope_id for m in exec_mems]
            plats = {
                str(p.id): p
                for p in db.query(Platform).filter(Platform.id.in_(plat_ids)).all()
            }
            for m in exec_mems:
                plat = plats.get(str(m.scope_id))
                if plat is None:
                    _log.warning(
                        "executive membership %s points at missing platform %s",
                        m.id, m.scope_id,
                    )
                    continue
                executive.append({
                    "type": "executive",
                    "label": "%s Executive Suite" % plat.name,
                    "role": "brand_executive",
                    "platform_id": str(plat.id),
                    "platform_name": plat.name,
                    "path": "/executive",
                })

    # ── customer workspaces ──
    rows = workspace_memberships(user, db)
    org_ids = [m.scope_id for m in rows]
    orgs = {}
    program_orgs = set()
    if org_ids:
        for o in db.query(Organization).filter(Organization.id.in_(org_ids)).all():
            orgs[o.id] = o
        # A program workspace (e.g. SCI) is its own suite: entering it opens the
        # program center, never the general workspace tools.
        try:
            from app.models.program_models import OutreachProgram
            program_orgs = {x for (x,) in db.query(OutreachProgram.organization_id)
                            .filter(OutreachProgram.organization_id.in_(org_ids)).all()}
        except Exception:                                # pragma: no cover
            _log.warning("could not resolve program workspaces", exc_info=True)
    for m in rows:
        org = orgs.get(m.scope_id)
        if org is None:
            # A membership pointing at an organization that no longer exists is
            # not an error to raise at the person - it is a row to skip, and to
            # leave for the operator to clean up. Offering it would produce a
            # menu entry that 404s.
            _log.warning("workspace membership %s points at missing org %s",
                         m.id, m.scope_id)
            continue
        if org.is_active is False:
            # A suspended customer is not a place to walk into.
            continue
        contexts.append({
            "type": "workspace",
            "label": org.name,
            "organization_id": org.id,
            "organization_name": org.name,
            "organization_slug": org.slug,
            "industry": (org.industry or "").strip().lower(),
            "role": m.role,
            "path": "/workspace/%s" % org.id,
            "is_program": org.id in program_orgs,
            # Which program it is (Issue #507): SCI keeps its SCI card; any
            # other program workspace (Restland, one location) keeps its own
            # identity on the launcher while opening the same program shell.
            "program_is_sci": (org.id in program_orgs) and _is_sci_org(db, org.id),
            # Only a workspace whose Roofing program is actually switched on
            # (explicit `roofing_program` entitlement) opens the Roofing app.
            # Never by industry or slug alone: a Roofing org whose program was
            # not set up opened a dead "isn't turned on" screen on every entry
            # (prod, 2026-10-20). /roofing-ops still enforces it server-side.
            "program_route": ("/program/roofing" if _roofing_enabled(org)
                              else "/program/jewelry" if _jewelry_enabled(org)
                              else "/program/acquisition" if _acquisition_enabled(org)
                              else "/program/insurance" if _retention_enabled(db, org) else None),
            # THE EXPERIENCE THIS WORKSPACE OPENS FOR THIS PERSON - the app
            # renders this shell and never the general platform for a program
            # workspace (program_experience enforces the Wholesale lock).
            "experience": _experience(db, user, org, org.id in program_orgs),
            # How a retention-enabled insurance workspace presents itself on
            # the launcher (#499). Presentation only; None everywhere else.
            "presentation": _retention_presentation(db, org),
            # An invited insurance team member (#523): this workspace opens only
            # the agency workspace for them. Presentation only - the server
            # fence (agency.access.refusal) refuses everything else anyway.
            "agency_member": _agency_member(db, user, org),
        })

    platform = [c for c in contexts if c["type"] == "platform"]
    workspaces = [c for c in contexts if c["type"] == "workspace"]

    # PRODUCT DESTINATIONS ARE NOT CUSTOMER MEMBERSHIPS. The Wholesale tile
    # appears only for an active named product seat *and* an independently
    # authorized workspace to host it. It never grants cross-tenant entry.
    product_contexts: List[Dict[str, Any]] = []
    try:
        from app.models.sales_models import SCOPE_PRODUCT
        from app.services.product_access import WHOLESALE
        named_wholesale = (db.query(Membership.id).filter(
            Membership.user_id == user.id,
            Membership.scope_type == SCOPE_PRODUCT,
            Membership.scope_id == WHOLESALE,
            Membership.is_active.is_(True)).first() is not None)
        # Wholesale product currently operates from EvoSys's internal org.
        # Never silently run it against a customer such as SCI or Roofing. The
        # host is that org when this person holds an active membership in it -
        # their home org (wholesale@) or an org_admin seat there (an operator
        # whose home column is empty, e.g. Michael).
        #
        # A SECOND WHOLESALE TENANT (#272, BookaBoost): an org explicitly set up
        # as a Wholesale workspace (program_experience.is_wholesale_host) hosts
        # it too - its own data, the same engine. Its workspace entry already
        # carries experience == "wholesale" for this person. Preference, so
        # EvoSys behaves exactly as before: the EvoSys host in the person's
        # home org, then the EvoSys host anywhere, then another Wholesale
        # workspace (home org first).
        from app.services.program_experience import WHOLESALE_HOST_SLUG

        def _is_evo(w):
            return w["organization_slug"] == WHOLESALE_HOST_SLUG

        def _is_other_host(w):
            return (not _is_evo(w)) and w.get("experience") == WHOLESALE

        host = next((w for w in workspaces
                     if w["organization_id"] == user.organization_id and _is_evo(w)), None) or \
            next((w for w in workspaces if _is_evo(w)), None) or \
            next((w for w in workspaces
                  if w["organization_id"] == user.organization_id and _is_other_host(w)), None) or \
            next((w for w in workspaces if _is_other_host(w)), None)
        if not named_wholesale:
            # Owner rule (#272): an org admin (or above) of a second-tenant
            # Wholesale workspace gets the tile for THAT workspace without a
            # named seat. Their workspace entry says experience == "wholesale"
            # only when program_experience applied exactly that rule; EvoSys's
            # own org never qualifies this way.
            host = next((w for w in workspaces
                         if w["organization_id"] == user.organization_id and _is_other_host(w)), None) or \
                next((w for w in workspaces if _is_other_host(w)), None)
        if host and (named_wholesale or _is_other_host(host)):
            product_contexts.append({
                "type": "product", "key": WHOLESALE, "label": "Wholesale Operations",
                "organization_id": host["organization_id"], "path": "/wholesale/evosense",
            })
    except Exception:
        _log.warning("could not resolve product launcher for %s", user.id, exc_info=True)

    # ── where login should land ──
    #
    # Priority (highest first):
    #   1. Platform Console (god_admin) — God's home is ALWAYS /god, regardless
    #      of what executive memberships or contexts exist. Executive Suite is
    #      entered only by explicit selection; alphabetical platform ordering
    #      must never determine login home.
    #   2. Executive Suite — brand_executive grant means this is their primary
    #      context; back-office is a secondary view they can switch into.
    #   3. Platform Console (non-god) — owner context stays first among platform rows.
    #   4. Back-office / Sales — sales_manager / sales_rep with no executive grant.
    #   5. Single workspace — straight in.
    #   6. Multiple workspaces — selector.
    #   7. No memberships — legacy tenant home (unchanged behaviour).
    if getattr(user, "role", None) == "god_admin":
        # God's canonical home is the platform console (/god).
        # Executive contexts exist so God can explicitly SELECT a brand's
        # Executive Suite; they must never become the login default.
        default = next((c for c in contexts if c["type"] == "platform" and c.get("path") == "/god"), None)
        if default is None:
            default = platform[0] if platform else (executive[0] if executive else {"type": "legacy_tenant", "path": "/"})
    elif (len(workspaces) + len(product_contexts) > 1) and (executive or platform):
        # A MULTI-PROGRAM OPERATOR who also has a back office / executive suite
        # starts at the program launcher ("Choose your business"), where Back
        # Office is one card among the programs - never dropped straight into
        # the back office (Michael, 2026-10-20, issue #268).
        default = {"type": "workspace_selector", "path": "/workspaces"}
    elif executive:
        default = executive[0]
    elif platform:
        default = platform[0]
    elif product_contexts and product_contexts[0]["organization_id"] == getattr(user, "organization_id", None):
        # A named product seat hosted by the person's OWN home organization is
        # their home program (wholesale@ -> Wholesale). Login opens it through
        # the verified product handoff; every other workspace they hold stays
        # one switch away. Never a customer workspace such as SCI or Roofing.
        p0 = product_contexts[0]
        default = {"type": "product", "key": p0["key"], "organization_id": p0["organization_id"],
                   "path": "/workspace/%s?product=%s" % (p0["organization_id"], p0["key"])}
    elif len(workspaces) == 1:
        default = workspaces[0]
    elif workspaces:
        default = {"type": "workspace_selector", "path": "/workspaces"}
    else:
        # No membership of either kind. Not an error: this is every ordinary
        # customer user until the backfill reaches them, and the legacy tenant
        # home is still theirs.
        default = {"type": "legacy_tenant", "path": "/"}

    # ── ENTITLEMENTS AND READINESS — the same truth, for web and for mobile ──
    #
    # ADDED AS SEPARATE TOP-LEVEL KEYS, NEVER INTO `contexts`. The mobile
    # application resolves which tab set to render by walking `contexts`, so an
    # entry appended there would change what the phone renders for people whose
    # authority has not changed at all. A new key is additive by construction:
    # a client that does not know about it is unaffected, and one that does gets
    # the answer from the server rather than deciding for itself.
    #
    # DEMO ENTITLEMENT IS NOT A CONTEXT for the same reason it is not a role.
    # It does not put anybody anywhere — it says which brand's demonstration
    # they may drive. Modelling it as a context would have made it look like a
    # place to be, which is exactly the confusion the entitlement exists to
    # avoid.
    demo_contexts: List[Dict[str, Any]] = []
    try:
        from app.services import demo_access
        for entry in demo_access.entitlement_summary(db, user)["brands"]:
            demo_contexts.append({
                "type": "demo",
                "label": "%s Demo Suite" % entry["platform_name"],
                "platform_id": entry["platform_id"],
                "platform_name": entry["platform_name"],
                "may_present": entry["may_present"],
                "may_admin": entry["may_admin"],
                "path": "/demo-suite/%s" % entry["platform_id"],
            })
    except Exception:                                    # pragma: no cover
        # Entitlement reporting must never be able to break sign-in. A client
        # that gets no demo list shows no demo button, which is the safe shape
        # of this failure.
        _log.warning("could not resolve demo entitlement for %s",
                     getattr(user, "id", None), exc_info=True)

    training: Dict[str, Any] = {"assigned": 0, "complete": 0, "paths": []}
    try:
        from app.services import training_service
        rows = [t for t in training_service.for_user(db, user) if t["is_active"]]
        training = {
            "assigned": len(rows),
            "complete": sum(1 for t in rows if t["status"] == "complete"),
            "paths": [{"path_key": t["path_key"], "name": t["name"],
                       "status": t["status"],
                       "completed_steps": t["completed_steps"],
                       "total_steps": t["total_steps"],
                       "due_at": t["due_at"]} for t in rows],
        }
    except Exception:                                    # pragma: no cover
        _log.warning("could not resolve training for %s",
                     getattr(user, "id", None), exc_info=True)

    # A BookIT-only login (team/test) gets the BookIT card and never the
    # workspace itself; it lands on BookIT.
    bookit = _bookit_contexts(db, user, workspaces)
    only = bookit_only_orgs(db, user)
    if only:
        workspaces = [w for w in workspaces if w.get("organization_id") not in only]
        contexts = [c for c in contexts if c.get("organization_id") not in only]
        if bookit and (not workspaces or (default or {}).get("organization_id") in only
                       or (default or {}).get("type") in ("workspace", "program", "legacy_tenant", "workspace_selector")):
            # Owner, Nov 26: Restland staff land on the Restland Program Access
            # page first; "Open BookIT" takes them to My Day.
            default = {"type": "workspace_selector", "path": "/workspaces"}

    return {
        "contexts": contexts + executive,
        "platform_contexts": platform,
        "executive_contexts": executive,
        "workspace_contexts": workspaces,
        "product_contexts": product_contexts,
        # Only program workspaces and nothing else (no back office, no
        # executive suite, not god): this login sees the program suite only.
        "program_only": bool(workspaces) and all(w.get("is_program") for w in workspaces)
                        and not product_contexts and not platform and not executive
                        and getattr(user, "role", None) != "god_admin",
        "has_back_office": bool(platform),
        # The launcher's Back Office card: the established entry, only when the
        # server confirms a back office (never derived in the browser).
        "back_office_path": (platform[0].get("path") or "/sales") if platform else None,
        # ONE BACK OFFICE PER BRAND (#272). Someone on more than one brand's
        # sales team gets one destination per brand, each naming its brand, so
        # they choose which Back Office to open. Entering one sends that brand
        # with every /sales request and the server narrows to it - only within
        # brands this person already sells for. Empty for anyone with no sales
        # membership; `back_office_path` above is unchanged.
        "back_office_destinations": back_office_destinations(db, platform),
        # ACQUISITION OPERATIONS (Issue #452): clients this login was granted
        # operator access to by the platform owner. Never God Mode.
        "acquisition_ops": _acquisition_ops(db, user),
        # VOLT MARKETING (#535): recruiting operations for the platform owner and
        # the VOLT organization's own org_admin/manager members. Never applicants.
        "volt_contexts": _volt_contexts(db, user),
        "consumer_leads_contexts": _consumer_leads_contexts(db, user),
        # CLIENT GROWTH: discovery questionnaires and proposals - God Mode, the
        # sales program owners and the client_growth grant. Never prospects.
        "client_growth_contexts": _client_growth_contexts(db, user),
        "bookit_contexts": bookit,
        # The Restland staff experience (Program Access landing in Restland's
        # look, no EvoSys branding): a login that exists only for BookIT.
        "restland_staff": bool(only and bookit and not workspaces and not platform and not executive),
        "workspace_count": len(workspaces),
        "default_context": default,
        # WHICH BRAND'S LOOK the launcher wears (e.g. BookaBoost), decided
        # here from the login's brand links - see program_brand. None keeps
        # the existing look. Presentation only: it grants nothing.
        "brand": program_brand(db, user, host_slug),
        # Entitlements and readiness. Not contexts, and deliberately named so.
        "demo_contexts": demo_contexts,
        "has_demo_access": bool(demo_contexts),
        "training": training,
        # PREVIEWS ARE NOT WORKSPACES. A live demo of an open deal, offered on
        # the launcher to that brand's sales managers so a mockup can be
        # opened where the businesses are - clearly labelled, never a tenant,
        # never a grant. A separate key, never in `contexts`, for the same
        # reason as demo_contexts above.
        "preview_contexts": _with_granted_previews(db, user, preview_contexts(db, user)),
    }


def _with_granted_previews(db: Session, user: User, own: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Add God-granted previews (deal_preview_grants) after the brand's own.

    A granted entry carries the grant id and a signed-in path only - NO token
    and NO public demo address. It is never a context, a workspace, a sales
    seat or a platform-login right. Never raises."""
    try:
        from app.services import preview_grants
        held = {p.get("opportunity_id") for p in own}
        return own + preview_grants.launcher_entries(db, user, skip_opportunity_ids=held)
    except Exception:                                    # pragma: no cover
        _log.warning("could not resolve granted previews for %s",
                     getattr(user, "id", None), exc_info=True)
        return own


# Stages before a deal is won. A deal that is won/onboarding/live is a customer
# (or becoming one) and belongs on a workspace card once its workspace exists;
# a lost deal shows nothing.
_PREVIEW_STAGES = ("prospect", "contacted", "discovery", "demo_build",
                   "demo_proposal", "closing")


def preview_contexts(db: Session, user: User) -> List[Dict[str, Any]]:
    """Live demo previews this person may open from the launcher.

    WHO: sales managers of the brand that owns the deal - the people who can
    already list and revoke that deal's demo links (/sales/opportunities/{id}/
    demo-sites). A rep, a customer user or an unrelated login gets nothing.

    WHAT: one entry per OPEN, pre-won deal that has no customer workspace and
    at least one live demo link (active, not revoked, not expired). The
    product walkthrough ("platform") is preferred over a website concept.
    The link is the deal's existing public demo address on the brand's own
    domain; nothing is created, provisioned or granted here.

    Never raises: a launcher that fails here simply shows no previews.
    """
    out: List[Dict[str, Any]] = []
    try:
        from app.models.sales_models import Opportunity, ROLE_SALES_MANAGER, STAGE_LABELS
        from app.models.demo_site_models import DemoSite
        from app.services import demo_sites as _demos
        from app.services.appointment_invites import brand_identity_for_brand, PUBLIC_BASE_URL

        brands = sorted({m.scope_id for m in platform_memberships(user, db)
                         if m.role == ROLE_SALES_MANAGER and m.is_active})
        if not brands:
            return out
        opps = (db.query(Opportunity)
                  .filter(Opportunity.brand_sales_org_id.in_(brands),
                          Opportunity.stage.in_(_PREVIEW_STAGES),
                          Opportunity.status == "open",
                          Opportunity.customer_organization_id.is_(None))
                  .all())
        if not opps:
            return out
        demos = (db.query(DemoSite)
                   .filter(DemoSite.opportunity_id.in_([o.id for o in opps]))
                   .order_by(DemoSite.created_at.desc()).all())
        now = datetime.utcnow()
        best: Dict[str, Any] = {}
        for d in demos:
            if not d.is_live(now):
                continue
            cur = best.get(d.opportunity_id)
            platform = (d.slot or _demos.DEFAULT_SLOT) == _demos.DEFAULT_SLOT
            if cur is None or (platform and (cur.slot or _demos.DEFAULT_SLOT) != _demos.DEFAULT_SLOT):
                best[d.opportunity_id] = d
        bases: Dict[str, str] = {}
        for o in opps:
            d = best.get(o.id)
            if d is None:
                continue
            if o.brand_sales_org_id not in bases:
                ident = brand_identity_for_brand(db, o.brand_sales_org_id) or {}
                bases[o.brand_sales_org_id] = ident.get("app_base_url") or PUBLIC_BASE_URL
            out.append({
                "type": "preview",
                "opportunity_id": o.id,
                "brand_sales_org_id": o.brand_sales_org_id,
                "company_name": o.company_name,
                "contact_name": o.contact_name,
                "industry": (getattr(o, "industry", None) or "").strip().lower() or None,
                "stage": o.stage,
                "stage_label": STAGE_LABELS.get(o.stage, o.stage),
                "proposal_sent": (o.proposal_status or "") == "sent",
                "demo_slot": d.slot or _demos.DEFAULT_SLOT,
                "url": _demos.public_url(bases[o.brand_sales_org_id], d.slug or d.token) + "?staff=1",
            })
        out.sort(key=lambda x: (x["company_name"] or "").lower())
    except Exception:                                    # pragma: no cover
        _log.warning("could not resolve launcher previews for %s",
                     getattr(user, "id", None), exc_info=True)
        return []
    return out


def demo_library(db: Session, user: User) -> List[Dict[str, Any]]:
    """EVERY DEMO BUILT for deals this person may already manage - the
    launcher's Demos page.

    WHO: exactly the people who get Prospect Previews - sales managers of the
    brand that owns the deal (they can already list and revoke these links at
    /sales/opportunities/{id}/demo-sites). Anyone else gets an empty list.

    WHAT: one entry per deal that has at least one demo link, whatever the
    deal's stage or status (open, won or lost) - unlike previews, which are
    open deals only. The best link is chosen as for previews (a live platform
    demo, then a live website concept); a deal whose links are all expired or
    revoked is still listed, marked not live, with no link. Nothing is created,
    extended or re-opened here.

    Never raises: on any error the page shows no demos.
    """
    out: List[Dict[str, Any]] = []
    try:
        from app.models.sales_models import Opportunity, ROLE_SALES_MANAGER, STAGE_LABELS
        from app.models.demo_site_models import DemoSite
        from app.services import demo_sites as _demos
        from app.services.appointment_invites import brand_identity_for_brand, PUBLIC_BASE_URL

        brands = sorted({m.scope_id for m in platform_memberships(user, db)
                         if m.role == ROLE_SALES_MANAGER and m.is_active})
        if not brands:
            return out
        demos = (db.query(DemoSite)
                   .filter(DemoSite.brand_sales_org_id.in_(brands))
                   .order_by(DemoSite.created_at.desc()).all())
        if not demos:
            return out
        opps = {o.id: o for o in db.query(Opportunity)
                .filter(Opportunity.id.in_({d.opportunity_id for d in demos if d.opportunity_id}),
                        Opportunity.brand_sales_org_id.in_(brands)).all()}
        now = datetime.utcnow()

        def rank(d):
            platform = (d.slot or _demos.DEFAULT_SLOT) == _demos.DEFAULT_SLOT
            return (1 if d.is_live(now) else 0, 1 if platform else 0)

        best: Dict[str, Any] = {}
        for d in demos:                                  # newest first
            if d.opportunity_id not in opps:
                continue
            cur = best.get(d.opportunity_id)
            if cur is None or rank(d) > rank(cur):
                best[d.opportunity_id] = d
        bases: Dict[str, str] = {}
        for opp_id, d in best.items():
            o = opps[opp_id]
            live = d.is_live(now)
            url = None
            if live:
                if o.brand_sales_org_id not in bases:
                    ident = brand_identity_for_brand(db, o.brand_sales_org_id) or {}
                    bases[o.brand_sales_org_id] = ident.get("app_base_url") or PUBLIC_BASE_URL
                url = _demos.public_url(bases[o.brand_sales_org_id], d.slug or d.token) + "?staff=1"
            out.append({
                "opportunity_id": o.id,
                "company_name": o.company_name,
                "contact_name": o.contact_name,
                "industry": (getattr(o, "industry", None) or "").strip().lower() or None,
                "stage": o.stage,
                "stage_label": STAGE_LABELS.get(o.stage, o.stage),
                "status": o.status,
                "customer": o.customer_organization_id is not None,
                "demo_slot": d.slot or _demos.DEFAULT_SLOT,
                "live": live,
                "expires_at": d.expires_at.isoformat() if d.expires_at else None,
                "created_at": d.created_at.isoformat() if getattr(d, "created_at", None) else None,
                "url": url,
            })
        out.sort(key=lambda x: (not x["live"], x["status"] != "open", (x["company_name"] or "").lower()))
    except Exception:                                    # pragma: no cover
        _log.warning("could not resolve the demo library for %s",
                     getattr(user, "id", None), exc_info=True)
        return []
    return out


def back_office_destinations(db: Session, platform_contexts: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """One Back Office destination per brand sales team in `platform_contexts`
    (the caller's own active sales memberships), carrying the brand."""
    from app.models.sales_models import BrandSalesOrg
    ids = [c.get("brand_sales_org_id") for c in platform_contexts if c.get("brand_sales_org_id")]
    if not ids:
        return []
    orgs = {o.id: o for o in db.query(BrandSalesOrg).filter(BrandSalesOrg.id.in_(ids)).all()}
    plats = {p.id: p for p in db.query(Platform).filter(
        Platform.id.in_([o.platform_id for o in orgs.values()])).all()} if orgs else {}
    out, seen = [], set()
    for c in platform_contexts:
        o = orgs.get(c.get("brand_sales_org_id"))
        if o is None or o.id in seen or o.is_active is False:
            continue
        seen.add(o.id)
        p = plats.get(o.platform_id)
        out.append({"type": "back_office", "brand_sales_org_id": o.id, "label": o.name,
                    "platform_id": o.platform_id, "platform_name": getattr(p, "name", None),
                    "platform_slug": getattr(p, "slug", None), "role": c.get("role"),
                    "path": c.get("path") or "/sales"})
    out.sort(key=lambda d: (str(d.get("platform_name") or ""), str(d.get("label") or "")))
    return out


def _brand_sales_label(db: Session, brand_sales_org_id: str) -> str:
    from app.models.sales_models import BrandSalesOrg
    row = (db.query(BrandSalesOrg)
             .filter(BrandSalesOrg.id == brand_sales_org_id).first())
    return row.name if row is not None else "Sales Back Office"


# ─────────────────────────────────────────────────────────────────────────────
# ENFORCEMENT
# ─────────────────────────────────────────────────────────────────────────────

def assert_workspace_membership(db: Session, user: User, organization_id: str,
                                request: Optional[Request] = None) -> Membership:
    """The caller holds an ACTIVE membership in this workspace, or 403.

    Every workspace-scoped route ends up here. Hiding the button is UX; this is
    the control, and it runs whether the client asked politely through the
    switcher or typed the id into the address bar.
    """
    if not organization_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="No workspace was named.")
    for m in workspace_memberships(user, db):
        if m.scope_id == organization_id:
            return m
    _sec.warning(
        "AUTHZ DENIED user=%s role=%s endpoint=%s workspace=%s reason=%s",
        getattr(user, "id", None), getattr(user, "role", None),
        (str(request.url.path) if request is not None else None),
        organization_id, "no active customer_org membership",
    )
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="You do not have access to that workspace.",
    )


def require_workspace_membership(organization_id_param: str = "organization_id"):
    """Dependency factory for routes carrying the workspace id in their path.

        @router.get("/workspace/{organization_id}/thing")
        def thing(m = Depends(require_workspace_membership())): ...

    god_admin is deliberately NOT exempted. The owner enters a customer through
    X-Org-Override, which is audited and banners the screen; letting god through
    this door as well would give the same access by a route that does neither.
    """
    def _dep(request: Request,
             db: Session = Depends(get_db),
             current_user: User = Depends(get_current_user)) -> Membership:
        org_id = request.path_params.get(organization_id_param)
        return assert_workspace_membership(db, current_user, org_id, request)
    return _dep


def selected_workspace_id(user: User, db: Session,
                          request: Optional[Request]) -> Optional[str]:
    """The workspace this request is in, IF the caller may be in it.

    Reads the client's X-Workspace-Id and then throws it away unless a
    membership backs it. A browser cannot select a workspace by asserting one -
    it can only choose among the ones it already holds.

    Returns None when the header is absent, so the caller falls back to the
    single-workspace or legacy answer rather than being refused for not sending
    a header the old client does not know about.
    """
    # An Acquisition admin inside a client portal (validated in
    # acquisition/client_view.py for this request): the client wins over any
    # workspace the browser still remembers selecting.
    forced = getattr(user, "_acq_client_org", None)
    if forced:
        return forced
    if request is None:
        return None
    requested = request.headers.get(WORKSPACE_HEADER)
    if not requested:
        return None
    if has_workspace(user, db, requested):
        return requested
    _sec.warning(
        "AUTHZ DENIED user=%s role=%s endpoint=%s workspace=%s reason=%s",
        getattr(user, "id", None), getattr(user, "role", None),
        str(request.url.path), requested,
        "X-Workspace-Id names a workspace the caller has no membership in",
    )
    return None


# ─────────────────────────────────────────────────────────────────────────────
# WRITING MEMBERSHIP
# ─────────────────────────────────────────────────────────────────────────────

def _is_evosys_operator(db: Session, user_id: str, organization_id: str) -> bool:
    """Same rule as plan_limits.usage_for: EvoSys staff seconded into a
    customer from outside it do not occupy one of that customer's seats."""
    from app.services import plan_limits
    u = db.query(User).filter(User.id == user_id).first()
    if u is None or u.organization_id == organization_id:
        return False
    return user_id in plan_limits._evosys_operator_ids(db, {user_id})


def heal_acquisition_client_membership(db: Session, user: Optional[User]) -> bool:
    """A SERVICE-CLIENT ADMIN WITHOUT A MEMBERSHIP (P0, 2026-11-18).

    The acquisition client's administrator login was created by
    onboarding.invite with `users.organization_id` only. The estate-wide
    legacy backfill had already completed, so no membership was ever minted:
    the login had no workspace, the app fell back to the general tenant home
    and drew the cleaning dashboard (Prospects, VA Activity, Reports) - screens
    the server refuses for this login anyway.

    This writes exactly what the login's own column says, for ONE kind of
    login only: a non-internal user whose home organization is an acquisition
    client. Same rules as the legacy backfill - a valid customer workspace
    only, never a duplicate, and NEVER resurrecting a membership somebody
    revoked (any existing row, active or not, means "leave it alone").
    """
    if user is None or getattr(user, "role", None) in ("god_admin", "super_admin"):
        return False
    home = getattr(user, "organization_id", None)
    if not home or not is_valid_customer_workspace(db, home):
        return False
    exists = db.query(Membership.id).filter(Membership.user_id == user.id,
                                            Membership.scope_type == SCOPE_CUSTOMER_ORG,
                                            Membership.scope_id == home).first()
    if exists is not None:
        return False
    org = db.query(Organization).filter(Organization.id == home).first()
    if org is None or not _acquisition_enabled(org):
        return False
    role = getattr(user, "role", None) if getattr(user, "role", None) in WORKSPACE_ROLES else "org_admin"
    grant_workspace_membership(db, user.id, home, role=role, granted_by=None, commit=True, check_capacity=False)
    invalidate_workspace_memberships(user)
    _log.info("acquisition client membership HEALED user=%s org=%s role=%s", user.id, home, role)
    return True


def grant_workspace_membership(db: Session, user_id: str, organization_id: str,
                               role: str = DEFAULT_WORKSPACE_ROLE,
                               granted_by: Optional[str] = None,
                               commit: bool = True,
                               check_capacity: bool = True) -> Membership:
    """Create or reactivate ONE customer_org membership. IDEMPOTENT.

    `check_capacity=False` is for the ONE case where the caller has already
    reserved this exact seat: it created the `users` row for this person in the
    same transaction, having called `plan_limits.require_capacity` first. By
    the time this function runs, `usage_for(max_users)` counts that flushed row
    as homed, so checking again with adding=1 asks for room for a second seat
    that nobody is taking — and refuses the last permitted user of a plan.
    Every other caller leaves it True, because for them a new membership really
    is a new person with access.

    Idempotent by lookup on (user, scope_type, scope_id) WITHOUT the role, not
    by the table's unique constraint - that constraint includes `role`, so
    inserting blind would give a person two live memberships in one workspace
    the moment their role changed, and `workspace_role` would then answer with
    whichever row came back first.

    Accepting the same invitation twice therefore updates one row rather than
    adding a second, which is exactly what Mike asked idempotent to mean here.
    """
    role = (role or DEFAULT_WORKSPACE_ROLE)
    if role not in WORKSPACE_ROLES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Workspace role must be one of: %s." % ", ".join(WORKSPACE_ROLES))

    existing = (
        db.query(Membership)
        .filter(
            Membership.user_id == user_id,
            Membership.scope_type == SCOPE_CUSTOMER_ORG,
            Membership.scope_id == organization_id,
        )
        .order_by(Membership.created_at.asc())
        .first()
    )
    if existing is not None:
        # A REVOKED membership coming back is a person regaining access, i.e.
        # a seat again - the guard below would never see them, because this
        # branch returns first. An already-active one (a re-role) adds nobody.
        if not existing.is_active and check_capacity and not _is_evosys_operator(db, user_id, organization_id):
            from app.services import plan_limits
            plan_limits.require_capacity_for_org_id(
                db, organization_id, plan_limits.LIMIT_USERS, adding=1)
        existing.is_active = True
        existing.role = role
        if granted_by and not existing.granted_by:
            existing.granted_by = granted_by
        if commit:
            db.commit()
            db.refresh(existing)
        return existing

    # PLAN LIMIT - THE SECOND SEAT DOOR.
    #
    # Only on this branch. The reactivate/re-role path above returns before
    # here, and it adds nobody: that person already had a membership in this
    # workspace, so charging them again would mean a role change could be
    # refused for want of capacity that they themselves are occupying.
    #
    # A new membership, though, is a new person with access to this customer's
    # workspace, and `plan_limits.usage_for` counts them for exactly that
    # reason. Guarding only `POST /admin/users` would have left this door -
    # the one a brand-sales operator actually walks through - wide open.
    # An EvoSys operator account is not a customer seat (plan_limits.usage_for
    # does not count it), so adding one never needs capacity either.
    if check_capacity and not _is_evosys_operator(db, user_id, organization_id):
        from app.services import plan_limits
        plan_limits.require_capacity_for_org_id(
            db, organization_id, plan_limits.LIMIT_USERS, adding=1)

    m = Membership(
        user_id=user_id,
        scope_type=SCOPE_CUSTOMER_ORG,
        scope_id=organization_id,
        role=role,
        is_active=True,
        granted_by=granted_by,
    )
    db.add(m)
    if commit:
        db.commit()
        db.refresh(m)
    else:
        db.flush()
    return m


def revoke_workspace_membership(db: Session, user_id: str, organization_id: str,
                                commit: bool = True) -> int:
    """Deactivate, never delete - the history of who could enter is worth keeping."""
    rows = (
        db.query(Membership)
        .filter(
            Membership.user_id == user_id,
            Membership.scope_type == SCOPE_CUSTOMER_ORG,
            Membership.scope_id == organization_id,
            Membership.is_active.is_(True),
        )
        .all()
    )
    for m in rows:
        m.is_active = False
    if commit and rows:
        db.commit()
    return len(rows)


# ─────────────────────────────────────────────────────────────────────────────
# MIGRATING OFF THE COLUMN
# ─────────────────────────────────────────────────────────────────────────────

def workspace_role_for_user_row(user: User) -> str:
    """The workspace role implied by a legacy `users.role`, for backfill only.

    Used in exactly one place: turning the old single-column tenancy into a real
    membership. It is not an inference anybody makes at request time - once the
    membership exists, the membership's own role is the answer and this function
    is never consulted about that person again.
    """
    r = getattr(user, "role", None)
    if r in ("org_admin", "super_admin", "advisor", "viewer"):
        return r
    return DEFAULT_WORKSPACE_ROLE


# The completion marker. Once this key exists, the legacy column is finished as
# a source of memberships and every backfill call returns without reading it.
BACKFILL_COMPLETE_KEY = "workspace_backfill_completed_at"


def _config_get(db: Session, key: str) -> Optional[str]:
    """Read a system_config value. Absent table or row both mean None."""
    from sqlalchemy import text as _text
    try:
        row = db.execute(_text("SELECT value FROM system_config WHERE key = :k"),
                         {"k": key}).fetchone()
        return row[0] if row else None
    except Exception:
        return None


def _config_set(db: Session, key: str, value: str) -> None:
    from sqlalchemy import text as _text
    try:
        db.execute(_text("DELETE FROM system_config WHERE key = :k"), {"k": key})
        db.execute(_text("INSERT INTO system_config (key, value) VALUES (:k, :v)"),
                   {"k": key, "v": value})
        db.commit()
    except Exception:
        _log.warning("could not record %s in system_config", key, exc_info=True)


def backfill_is_complete(db: Session) -> Optional[str]:
    """When the legacy column stopped being able to mint anything, or None."""
    return _config_get(db, BACKFILL_COMPLETE_KEY)


def is_valid_customer_workspace(db: Session, org_id: Optional[str]) -> bool:
    """Is this id a REAL customer workspace - not a dangling id, not the platform?

    `users.organization_id` is a nullable string column that has been written
    by a decade of different code paths. Before it is allowed to mint anything
    it has to be shown to point at an organization that actually exists and is
    actually a customer:

      - a NULL or empty value is not a workspace
      - an id with no Organization row is STALE. The org was deleted, or the
        value was never valid. Minting from it would create a membership
        pointing at nothing, which shows up in a switcher as a menu entry that
        404s and, worse, is a live grant to an id somebody could later reuse.
      - the platform's own pseudo-organization is not a customer. Recognised
        three ways, because `is_platform_pseudo_org` matches on the id and its
        own module says the plan is "how you recognise it if the id was ever
        changed": by id, by slug, and by plan.

    A SUSPENDED customer org DOES pass. It is a real workspace that is
    currently closed, and closed is `authorized_contexts`'s job - it already
    filters `is_active is False` out of the switcher. Refusing to write the
    membership here instead would mean a customer coming back from suspension
    has staff with no memberships and no obvious reason why. One concept, one
    place: membership says MAY ENTER, org.is_active says IS OPEN.
    """
    from app.services.platform_owner import (
        GOD_PLATFORM_ORG_ID, GOD_PLATFORM_ORG_SLUG, GOD_PLATFORM_ORG_PLAN,
        is_platform_pseudo_org,
    )
    if not org_id:
        return False
    if is_platform_pseudo_org(org_id) or str(org_id) == GOD_PLATFORM_ORG_ID:
        return False
    org = db.query(Organization).filter(Organization.id == org_id).first()
    if org is None:
        return False
    if org.slug == GOD_PLATFORM_ORG_SLUG or org.plan == GOD_PLATFORM_ORG_PLAN:
        return False
    return True


def backfill_from_legacy_column(db: Session, user: Optional[User] = None,
                                commit: bool = True,
                                force: bool = False) -> Dict[str, Any]:
    """Materialise `users.organization_id` into real customer_org memberships.

    THIS IS A MIGRATION, NOT A FALLBACK. It writes exactly what the column
    already says - no inference, no widening, nobody gains access to anything
    they could not already reach this morning. After it runs, membership is the
    authority and the column is only the thing that seeded it.

    THE SEVEN RULES IT IS HELD TO, AND HOW EACH IS ENFORCED:

    1. ONLY A VALID CUSTOMER WORKSPACE. `is_valid_customer_workspace` above.
       A stale id with no Organization row, or the platform pseudo-org by id,
       slug or plan, mints NOTHING and is counted in the report as refused.

    2. NEVER INFERRED FROM A PLATFORM OR BRAND-SALES RELATIONSHIP. The only
       input is `users.organization_id`. This function does not read
       Membership rows of any other scope, does not read BrandSalesOrg, does
       not read Platform, and does not consult `users.role` for anything except
       excluding god_admin and choosing the WORKSPACE role for a person the
       column already places inside a customer. A brand-sales identity has a
       NULL column and is never a candidate.

    3. NEVER OVERWRITES OR TRANSFERS `users.organization_id`. Nothing here
       assigns to a User at all. Read-only on that table, by construction.

    4. NEVER DUPLICATES. Existence is checked on (user, scope_type, scope_id)
       and a match short-circuits, so re-running produces nothing.

    5. NEVER RESURRECTS A REVOKED MEMBERSHIP. This is the subtle one, and it is
       deliberate rather than incidental: the existence check does NOT filter on
       `is_active`. A revoked row therefore COUNTS as existing, and the user is
       skipped - somebody whose access was deliberately taken away does not get
       it back because a legacy column still remembers where they used to work.
       Do not "fix" this query by adding `is_active.is_(True)`: that would turn
       every revocation into a temporary one, undone on the next restart.
       Reinstating access is `grant_workspace_membership`, called by a person.

    6. IDEMPOTENT. Rules 4 and 5 together mean a second run is a no-op, and the
       gate asserts the row count is unchanged after a repeat.

    7. IT STOPS BEING ABLE TO MINT. Once a full pass finds nothing left to
       create, a completion timestamp is written to `system_config` and every
       later call returns immediately without looking at the column at all.
       That is what "the column must not remain the long-term authority" means
       operationally: not a promise in a comment, a switch that flips itself.
       `force=True` is the deliberate override for an operator who needs to
       re-run it, and it is never set by the startup or login callers.

    Returns a REPORT rather than a bare count, so what it did is auditable:
    every created membership is listed, and every refusal is counted by reason.
    """
    report: Dict[str, Any] = {
        "ran": False, "complete_at": None, "created": 0, "created_rows": [],
        "skipped_existing": 0, "skipped_revoked": 0,
        "refused_stale_org": 0, "refused_platform_org": 0,
        "candidates": 0,
    }

    already = _config_get(db, BACKFILL_COMPLETE_KEY)
    if already and not force:
        # The column can no longer mint anything. Say so and touch nothing.
        report["complete_at"] = already
        return report
    report["ran"] = True

    q = db.query(User).filter(
        User.organization_id.isnot(None),
        User.is_active.is_(True),
        User.role != "god_admin",
    )
    if user is not None:
        q = q.filter(User.id == user.id)

    candidates = q.all()
    report["candidates"] = len(candidates)

    for u in candidates:
        org_id = u.organization_id
        if not is_valid_customer_workspace(db, org_id):
            from app.services.platform_owner import is_platform_pseudo_org
            if is_platform_pseudo_org(org_id):
                report["refused_platform_org"] += 1
            else:
                report["refused_stale_org"] += 1
                _log.warning(
                    "workspace backfill REFUSED user=%s: organization_id=%s is not "
                    "a valid customer workspace", u.id, org_id)
            continue

        # NO is_active FILTER HERE. See rule 5 above - a revoked membership
        # counts as existing precisely so that it is not resurrected.
        existing = (
            db.query(Membership)
            .filter(
                Membership.user_id == u.id,
                Membership.scope_type == SCOPE_CUSTOMER_ORG,
                Membership.scope_id == org_id,
            )
            .first()
        )
        if existing is not None:
            if existing.is_active:
                report["skipped_existing"] += 1
            else:
                report["skipped_revoked"] += 1
                _log.info(
                    "workspace backfill left a REVOKED membership revoked: "
                    "user=%s org=%s", u.id, org_id)
            continue

        role = workspace_role_for_user_row(u)
        db.add(Membership(
            user_id=u.id,
            scope_type=SCOPE_CUSTOMER_ORG,
            scope_id=org_id,
            role=role,
            is_active=True,
        ))
        report["created"] += 1
        report["created_rows"].append(
            {"user_id": u.id, "email": u.email, "organization_id": org_id,
             "role": role})
        _log.info("workspace backfill CREATED membership user=%s org=%s role=%s",
                  u.id, org_id, role)

    if commit and report["created"]:
        db.commit()

    _log.info(
        "workspace backfill: candidates=%d created=%d existing=%d revoked-left=%d "
        "refused-stale=%d refused-platform=%d",
        report["candidates"], report["created"], report["skipped_existing"],
        report["skipped_revoked"], report["refused_stale_org"],
        report["refused_platform_org"])

    # THE SWITCH FLIPS ITSELF. Only a FULL pass may declare completion - a
    # per-user call at login has seen one row and knows nothing about the rest
    # of the estate. When a full pass creates nothing, every legacy column that
    # could ever have produced a membership already has, and the column is done
    # being a source.
    if user is None and report["created"] == 0 and not already:
        stamp = datetime.utcnow().isoformat()
        _config_set(db, BACKFILL_COMPLETE_KEY, stamp)
        report["complete_at"] = stamp
        _log.info("workspace backfill COMPLETE at %s - the legacy column can no "
                  "longer create a membership", stamp)

    return report
