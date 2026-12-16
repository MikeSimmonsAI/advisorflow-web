import time
import threading
from collections import defaultdict
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session
from pydantic import BaseModel, Field

from app.deps import get_db, get_current_user
from app.limiter import limiter
from app.services.auth_service import authenticate_user, create_access_token, hash_password, verify_password
from app.models.models import User, Organization, Platform
from app.models.sales_models import Membership, BrandSalesOrg, SCOPE_BRAND_SALES_ORG
from app.services.workspace_access import user_authorized_platform_slugs

import logging

_log = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["auth"])

# ---------------------------------------------------------------------------
# Simple in-memory brute-force throttle for /auth/login
# Tracks failed attempts per (IP, email) key. After MAX_FAILURES failures
# within WINDOW_SECONDS the endpoint returns 429 until the window resets.
# This is per-process (fine for a single Render worker). For multi-process
# deployments swap _login_failures for a Redis-backed counter.
# ---------------------------------------------------------------------------
_MAX_FAILURES = 10        # attempts before lockout
_WINDOW_SECONDS = 900     # 15-minute sliding window
_LOCKOUT_SECONDS = 900    # 15-minute lockout once limit hit
_login_lock = threading.Lock()
_login_failures: dict[str, list[float]] = defaultdict(list)  # key -> [timestamp, ...]


def _throttle_key(request: Request, email: str) -> str:
    ip = request.client.host if request.client else "unknown"
    return f"{ip}:{(email or '').lower()}"[:300]


# SHARED BY EVERY INSTANCE (login_failures table, 2026-10-02). The in-memory
# counter this replaces was per process: with N web instances behind the load
# balancer an attacker got N x 10 guesses per window. The thresholds are
# unchanged; only where the count lives moved. `_login_failures`/_login_lock
# remain as names because tests/conftest.py clears them between tests.

def _login_throttle_check(request: Request, email: str, db: Session = None) -> None:
    """Raise 429 if the (IP, email) pair has too many recent failures."""
    if db is None:
        return
    from datetime import datetime as _dt, timedelta as _td
    from app.models.idempotency_models import LoginFailure
    since = _dt.utcnow() - _td(seconds=_WINDOW_SECONDS)
    n = (db.query(LoginFailure.id)
         .filter(LoginFailure.throttle_key == _throttle_key(request, email),
                 LoginFailure.failed_at >= since).count())
    if n >= _MAX_FAILURES:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed login attempts. Please wait 15 minutes before trying again.",
            headers={"Retry-After": str(_LOCKOUT_SECONDS)},
        )


def _login_record_failure(request: Request, email: str, db: Session = None) -> None:
    """Committed on its own session: the request is about to fail with 401 and
    its own transaction will not be committed."""
    if db is None:
        return
    from datetime import datetime as _dt, timedelta as _td
    from sqlalchemy.orm import Session as _S
    from app.models.idempotency_models import LoginFailure
    s = _S(bind=db.get_bind())
    try:
        s.add(LoginFailure(throttle_key=_throttle_key(request, email)))
        # prune this key's rows that have aged out of the window
        s.query(LoginFailure).filter(
            LoginFailure.throttle_key == _throttle_key(request, email),
            LoginFailure.failed_at < _dt.utcnow() - _td(seconds=_WINDOW_SECONDS * 2)
        ).delete(synchronize_session=False)
        s.commit()
    except Exception:                                            # noqa: BLE001
        s.rollback()
    finally:
        s.close()


def _login_clear_failures(request: Request, email: str, db: Session = None) -> None:
    if db is None:
        return
    from app.models.idempotency_models import LoginFailure
    try:
        db.query(LoginFailure).filter(
            LoginFailure.throttle_key == _throttle_key(request, email)).delete(synchronize_session=False)
    except Exception:                                            # noqa: BLE001
        pass


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    role: str
    full_name: str
    # OPTIONAL as of Aug 25 2026. A brand-sales user has no customer tenancy,
    # so this is legitimately null. It was a required `str`, which meant such a
    # user authenticated successfully and then the RESPONSE failed validation,
    # returning 500 on a correct password.
    organization_id: Optional[str] = None
    must_change_password: bool = False


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=1)
    new_password: str = Field(..., min_length=1)

    # THE CONFIRMATION IS CHECKED ON THE SERVER, NOT ONLY IN THE BROWSER.
    # The form has always compared these two fields, but a check only the form
    # performs is not one this endpoint can rely on - anything calling the API
    # directly skips it, and a mistyped new password locks somebody out of
    # their own account with nothing to compare against afterwards.
    # Optional so every caller written before this field keeps working;
    # enforced whenever it is sent.
    confirm_password: str | None = None


def _detect_platform_slug(request: Request) -> str | None:
    """
    Detect which platform the login is coming from by reading the Origin
    or Referer header.  Returns a slug like 'bookaboost' or 'evosyspro',
    or None if the request comes from an unrecognised or local origin
    (localhost / 127.0.0.1) — localhost is always allowed through so
    development & testing aren't broken.
    """
    origin = request.headers.get("origin") or request.headers.get("referer") or ""
    origin = origin.lower()

    # Local dev — no platform restriction
    if not origin or "localhost" in origin or "127.0.0.1" in origin:
        return None

    # AdvisorFlow god domain — god_admin only, no platform restriction needed
    if "advisorflow" in origin:
        return "advisorflow"
    if "evosyspro" in origin:
        return "evosyspro"
    if "harmonyhustle" in origin:
        return "harmonyhustle"
    if "bookaboost" in origin:
        return "bookaboost"

    # Unknown origin — treat as BookaBoost (the default / legacy domain)
    return "bookaboost"


# _user_platform_slugs has been promoted to the canonical workspace_access service
# as user_authorized_platform_slugs(). Import above; call below.


# ── THE PER-ADDRESS CEILING, ON TOP OF THE PER-ACCOUNT ONE ABOVE ────────────
#
# `_login_throttle_check` keys on (IP, EMAIL). That stops someone grinding one
# account's password, and it is the right shape for that attack. It does
# nothing at all about the more common one: PASSWORD SPRAYING - a single
# plausible password tried against hundreds of different addresses. Every one of
# those attempts lands in its own (IP, email) bucket, none of them ever reaches
# ten failures, and the throttle never fires.
#
# So this adds a second ceiling on the caller's address alone, using the
# limiter the rest of this codebase already uses rather than a second mechanism.
# The two are complementary and neither replaces the other.
#
# THE NUMBERS ARE CHOSEN FOR A SHARED OFFICE, NOT FOR A LONE BROWSER. A funeral
# home's whole staff arrives behind one NAT address; a per-minute allowance that
# assumed one person per IP would lock out a team at 9am. 30/minute absorbs that
# comfortably. The hourly ceiling is what actually bites a sprayer: sustained
# attempts at machine speed run out of budget while a real office never
# approaches it. Neither limit persists past its window, so nobody is ever
# locked out permanently - which is the whole reason this is a throttle and not
# a lockout.
LOGIN_IP_LIMIT = "30/minute;200/hour"

# ONE BUDGET SHARED BY BOTH ENTRY POINTS, NOT ONE EACH.
#
# `limiter.limit` namespaces its counter by ENDPOINT, so decorating /auth/login
# and /auth/verify separately gives each its own 30/minute - and since verify is
# a straight alias for login, that is a documented way to get 60. A test caught
# it: the alias answered 401 while login was already refusing at 429.
#
# `shared_limit` takes an explicit scope, so both routes draw down the same
# counter and the ceiling means what it says regardless of which door is used.
LOGIN_LIMIT_SCOPE = "auth-login"


@router.post("/login", response_model=TokenResponse)
@limiter.shared_limit(LOGIN_IP_LIMIT, scope=LOGIN_LIMIT_SCOPE)
def login(request: Request, form_data: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    return _do_login(request, form_data, db)


def _do_login(request: Request, form_data: OAuth2PasswordRequestForm, db: Session):
    """The actual sign-in. Undecorated on purpose.

    `/auth/verify` is an alias that has to consume the same budget without
    charging it twice, which it cannot do by calling a decorated `login`. Both
    public entry points are decorated; this is not.
    """
    # Rate-limit check BEFORE hitting the DB so we don't waste queries on locked-out attackers
    _login_throttle_check(request, form_data.username, db)

    user = authenticate_user(db, form_data.username, form_data.password)
    if not user:
        _login_record_failure(request, form_data.username, db)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Incorrect email or password")

    # Successful login — clear failure counter
    _login_clear_failures(request, form_data.username, db)

    # --------------------------------------------------------------------------
    # Platform isolation: god_admin can log in from anywhere.
    # For everyone else, verify the login domain matches the user's platform.
    # This stops a BookaBoost advisor from authenticating on app.evosyspro.live.
    # --------------------------------------------------------------------------
    if user.role != "god_admin":
        request_platform = _detect_platform_slug(request)
        # advisorflow domain is god-only — non-god users blocked
        if request_platform == "advisorflow":
            raise HTTPException(status_code=401, detail="Incorrect email or password")
        if request_platform is not None:
            # Which platforms is this person entitled to? Customer tenancy AND
            # brand-sales membership both count; a salesperson has only the
            # latter. An empty set means neither — refuse rather than fall back
            # to a default, which is how a NULL-org user used to land on the
            # wrong brand's domain.
            allowed_slugs = user_authorized_platform_slugs(user, db)

            if request_platform not in allowed_slugs:
                # Return the same error as a bad password — don't leak that the
                # account exists on a different platform.
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Incorrect email or password",
                )

    # SELF-HEALING BACKFILL, for this one person, at the one moment it matters.
    #
    # Customer tenancy used to be the single column `users.organization_id`.
    # Workspace entry now reads customer_org Membership rows instead, and
    # startup materialises the column into those rows for everybody. A user
    # created BETWEEN restarts would otherwise sign in to an empty switcher and
    # no workspace - so the same idempotent migration runs for them here.
    # It writes only what their own column already says: nobody gains access to
    # anything they could not reach before it ran.
    # Once the estate-wide pass has completed, this returns immediately without
    # reading the column at all - the migration is over and the column is no
    # longer a source. It refuses a stale or non-customer organization_id, and
    # it never resurrects a membership somebody deliberately revoked.
    try:
        from app.services import workspace_access
        rep = workspace_access.backfill_from_legacy_column(db, user=user)
        for row in rep.get("created_rows", []):
            _log.info("workspace backfill at login CREATED membership "
                      "user=%s org=%s role=%s",
                      row["user_id"], row["organization_id"], row["role"])
    except Exception:
        # A migration must never be the reason a valid password is refused.
        _log.warning("workspace backfill at login failed for user=%s", user.id,
                     exc_info=True)

    # `request` is passed so the new session row is labelled with the device
    # that opened it. Every value it reads is optional and none of it is
    # trusted — see session_service.describe_client.
    token = create_access_token(user, db, request=request)
    return TokenResponse(
        access_token=token,
        role=user.role,
        full_name=user.full_name,
        organization_id=user.organization_id,
        must_change_password=user.must_change_password,
    )


@router.get("/my-contexts")
def my_contexts(request: Request,
                db: Session = Depends(get_db),
                current_user: User = Depends(get_current_user)):
    """EVERY CONTEXT THIS CALLER MAY ENTER — built by the server.

    The browser renders navigation from this and invents nothing. It does not
    read `users.organization_id`, it does not read localStorage, and it does not
    derive a workspace from a role label. A context absent from this response
    does not exist as far as the UI is concerned.

    And the response is not the control. Every route behind every entry here
    re-checks membership on its own, so hiding a button and refusing a request
    are two independent answers to the same question - which is the only
    arrangement where typing the URL fails too.
    """
    from app.services import workspace_access
    try:
        # An acquisition client's admin created without a membership (P0).
        workspace_access.heal_acquisition_client_membership(db, current_user)
    except Exception:
        _log.warning("acquisition membership heal failed for user=%s", current_user.id, exc_info=True)
        db.rollback()
    ctx = workspace_access.authorized_contexts(db, current_user,
                                               host_slug=_brand_domain_slug(request))
    from app.services.project_checklist import can_manage
    ctx["project_checklist"] = can_manage(current_user)
    # J.A.R.V.I.S. menu entry: the same rule the /jarvis endpoints enforce.
    from app.services.jarvis_service import can_use as _jarvis_can_use
    ctx["jarvis"] = _jarvis_can_use(current_user)
    # TEAM PRICING DEAL BUILDERS — two booleans from the same checks the
    # /deal-builder routes enforce, so the launcher can count them as
    # destinations (and not auto-skip Program Access) without a second call.
    # Booleans only: nothing about compensation travels here.
    try:
        from app.routers.deal_builder_router import access_summary
        a = access_summary(db, current_user)
        ctx["deal_builder"] = {k: a[k] for k in ("sales", "executive", "team_view",
                                                 "seat_label")}
    except Exception:  # pragma: no cover - never let this break sign-in
        _log.exception("deal_builder context failed for user=%s", current_user.id)
        ctx["deal_builder"] = {"sales": False, "executive": False}
    # My Team / Sales Onboarding cards - booleans only.
    try:
        from app.services import sales_onboarding, sales_team
        rights = sales_team.actor_rights(db, current_user)
        brand = sales_team.program_brand(db)
        rec = sales_onboarding.record(db, current_user.id, brand.id) if brand else None
        ctx["sales_team"] = {"my_team": bool(rights["can_view_team"]),
                             # Existing members with no record yet still need to
                             # onboard (no grandfathering), so they get the card too.
                             "onboarding": bool((rec is None or rec.status != "approved")
                                                and rights["seat"] not in (None, "god", "owner"))}
    except Exception:  # pragma: no cover
        _log.exception("sales_team context failed for user=%s", current_user.id)
        ctx["sales_team"] = {"my_team": False, "onboarding": False}
    return ctx


def _brand_domain_slug(request: Request) -> str | None:
    """The brand a request's Origin/Referer explicitly names, or None.

    Unlike _detect_platform_slug this never guesses: an unknown or local
    address is None, so the login's own brand links decide the launcher look."""
    origin = (request.headers.get("origin") or request.headers.get("referer") or "").lower()
    for slug in ("bookaboost", "evosyspro", "harmonyhustle"):
        if slug in origin:
            return slug
    return None


@router.get("/workspace/{organization_id}")
def enter_workspace(organization_id: str, request: Request,
                    db: Session = Depends(get_db),
                    current_user: User = Depends(get_current_user)):
    """MAY I ENTER THIS WORKSPACE — the check the URL bar has to pass too.

    The switcher calls this before it navigates, but that is not why it exists.
    It exists so that typing /workspace/some-other-org gets the same answer as
    clicking a button that was never rendered: `assert_workspace_membership`
    raises 403 unless an ACTIVE customer_org membership backs the id.

    Returns the workspace's own identity plus the caller's role IN IT - which is
    not `users.role` and is never derived from it. D'Angelo is a sales_manager
    on the platform and whatever his membership says inside We Epic Game.
    """
    from app.services import workspace_access
    m = workspace_access.assert_workspace_membership(
        db, current_user, organization_id, request)
    org = db.query(Organization).filter(Organization.id == organization_id).first()
    if org is None:
        raise HTTPException(status_code=404, detail="Workspace not found.")
    return {
        "organization_id": org.id,
        "organization_name": org.name,
        "organization_slug": org.slug,
        "workspace_role": m.role,
        "has_back_office": workspace_access.has_back_office(current_user, db),
    }


@router.post("/verify", response_model=TokenResponse)
@limiter.shared_limit(LOGIN_IP_LIMIT, scope=LOGIN_LIMIT_SCOPE)
def verify(request: Request, form_data: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    """Alias for /auth/login — keeps older frontend builds working.

    Carries the same per-address ceiling. An alias that skipped it would be a
    documented way around the limit, which is worse than not having one.
    """
    return _do_login(request, form_data, db)


@router.post("/refresh")
def refresh_token(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Issue a fresh JWT for the currently authenticated device.

    THIS ROTATES ONE SESSION. IT DOES NOT MINT A NEW ONE.
    -----------------------------------------------------
    It used to call create_access_token, which wrote a brand-new UUID over
    `users.session_token` — so the web client's silent refresh, running every 30
    minutes in whatever tab happened to be open, was ending every other session
    the person had. That is what made a phone and a desktop mutually exclusive.

    Now the caller's OWN session row gets a new jti and a fresh expiry. The old
    token dies because its jti no longer exists; every other device's row is
    untouched, and the table does not gain a row every half hour.

    A revoked or expired session cannot rotate — session_service.rotate refuses
    it. Falling through to a fresh session there would let a dead credential
    resurrect itself, which would make revocation decorative.

    Callers holding a token minted before `user_sessions` existed have no row to
    rotate, so they get a new session in the normal way. That is the one path
    that still behaves like the old endpoint, and only until they next sign in.
    """
    from app.services import session_service

    sess = getattr(request.state, "auth_session", None)
    if sess is not None:
        try:
            new_jti = session_service.rotate(db, sess)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Session expired. Please log in again.",
            )
        token = create_access_token(current_user, db, session=sess)
        _ = new_jti
    else:
        token = create_access_token(current_user, db, request=request)
    return {"access_token": token, "token_type": "bearer"}


@router.post("/logout")
def logout(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Sign out THIS device. Other devices stay signed in.

    Before per-device sessions, the only available logout was "clear the one
    column", which ended every session the person had — signing out of a shared
    desktop in the office also signed out the phone in their pocket. That is now
    an explicit choice (`POST /auth/logout-all`) rather than the only behaviour.

    The legacy column is still cleared when the caller has no session row, which
    is a pre-migration token: for that caller the column IS the session, and
    leaving it set would mean a logout that logged nobody out.
    """
    from app.services import session_service
    from app.models.session_models import REVOKE_LOGOUT

    sess = getattr(request.state, "auth_session", None)
    if sess is not None:
        session_service.revoke(db, sess, REVOKE_LOGOUT)
        return {"success": True, "scope": "this_device"}

    real_user = db.query(User).filter(User.id == current_user.id).first()
    if real_user:
        real_user.session_token = None
        db.commit()
    return {"success": True, "scope": "legacy_all"}


@router.post("/logout-all")
def logout_all(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Sign out everywhere — every device, including this one.

    This is the "I lost my phone" button, and it is why per-device sessions did
    not cost anything in safety. Both halves are needed: revoking the rows ends
    every modern session, and clearing the column ends any token old enough to
    predate the table.
    """
    from app.services import session_service
    from app.models.session_models import REVOKE_LOGOUT_ALL

    ended = session_service.revoke_all_for_user(
        db, current_user.id, REVOKE_LOGOUT_ALL, commit=False)
    real_user = db.query(User).filter(User.id == current_user.id).first()
    if real_user:
        real_user.session_token = None
    db.commit()
    return {"success": True, "sessions_ended": ended}


@router.get("/sessions")
def list_sessions(
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """The caller's own live sessions — one entry per signed-in device.

    Scoped to `current_user.id` in the query itself. There is no parameter to
    name somebody else, because a session list is exactly the shape of endpoint
    that grows one by accident.

    `jti` is never returned; `to_public_dict` decides what a holder may see
    about their own credentials, and the credential identifier is not on that
    list.
    """
    from app.services import session_service

    current = getattr(request.state, "auth_session", None)
    current_id = getattr(current, "id", None)
    rows = session_service.live_sessions_for_user(db, current_user.id)
    out = []
    for r in rows:
        d = r.to_public_dict()
        d["is_current"] = (r.id == current_id)
        out.append(d)
    return {"sessions": out, "count": len(out)}


@router.delete("/sessions/{session_id}")
def revoke_session(
    session_id: str,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """End one of the caller's own sessions — "sign out my old iPad".

    The lookup filters on user_id as well as session id, so naming another
    person's session returns 404 and confirms nothing about whether it exists.
    """
    from app.services import session_service
    from app.models.session_models import REVOKE_LOGOUT

    ok = session_service.revoke_by_id(db, current_user.id, session_id,
                                      REVOKE_LOGOUT)
    if not ok:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail="Session not found.")
    current = getattr(request.state, "auth_session", None)
    return {"success": True,
            "was_current": bool(current is not None and current.id == session_id)}


@router.post("/change-password")
@limiter.limit("10/hour")
def change_password(
    request: Request,
    req: ChangePasswordRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Lets an advisor change their own password - covers the gap flagged
    in the frontend README: advisors were stuck with the temp password
    from app/seed.py with no way to change it themselves. Requires the
    current password to confirm identity, even though the JWT already
    authenticates them, since changing a password is a sensitive action
    worth a second check.
    """
    # Re-fetch the real user row from the DB. current_user may be detached from
    # the SQLAlchemy session when the caller is a god_admin or super_admin with an
    # active X-Org-Override header — get_current_user() calls db.expunge(user) in
    # that case, so any writes to current_user are silently dropped on commit.
    real_user = db.query(User).filter(User.id == current_user.id).first()
    if not real_user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    # IDENTITY IS RE-PROVEN BEFORE ANYTHING IS WRITTEN. The JWT says who is
    # calling; it does not say the person holding the laptop is them. An
    # unlocked browser is enough to take an account permanently if this check
    # is not here, which is also why the administrative reset on /admin is a
    # separate endpoint and is never pointed at your own account.
    if not verify_password(req.current_password, real_user.password_hash):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Current password is incorrect")
    if req.confirm_password is not None and req.confirm_password != req.new_password:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail="New password and confirmation do not match")
    from app.services import password_policy as _pp
    if len(req.new_password) < _pp.min_length():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=_pp.too_short_message())

    # hash_password is the application's single bcrypt entry point. No literal,
    # no hash computed anywhere else, no direct UPDATE.
    real_user.password_hash = hash_password(req.new_password)
    real_user.must_change_password = False

    # EVERY SESSION FOR THIS ACCOUNT DIES HERE, INCLUDING THE CALLER'S.
    #
    # Changing the password used to leave every existing JWT working, because
    # get_current_user validates a token's `jti` against users.session_token and
    # neither was touched. So the one action a person takes when they believe
    # their password is known to somebody else did not remove that somebody
    # else - the intruder stayed signed in until the token expired on its own.
    #
    # Clearing session_token rather than rotating it is the deliberate choice.
    # Rotating would hand the caller a replacement and keep them signed in,
    # which is smoother; it also means the person cannot tell whether the
    # change actually took effect anywhere, and it leaves the browser holding a
    # credential minted from a session that began under the OLD password. A
    # fresh sign-in with the new password is the unambiguous end state: every
    # token in existence for this account is now refused, and the only way back
    # in is the password just set. Nobody else's account is touched.
    real_user.session_token = None
    # AND EVERY PER-DEVICE SESSION ROW, which is where a session actually lives
    # now. Clearing the column alone would have ended only pre-migration tokens
    # and left the phone, the tablet and the second browser signed in — turning
    # the one paragraph above into a comment about something that no longer
    # happened. Per-device sessions must never make the password-change kill
    # switch weaker than it was when there was only one session to kill.
    from app.services import session_service as _sessions
    from app.models.session_models import REVOKE_PASSWORD_CHANGE as _WHY
    _sessions.revoke_all_for_user(db, real_user.id, _WHY, commit=False)
    db.commit()

    # No token is returned on purpose - see above. `success` is kept so callers
    # written before this change keep working; `reauthenticate` is what tells a
    # client to drop its stored token and send the person to sign in again.
    return {"success": True, "reauthenticate": True}


# ══ customer activation (Checkpoint 6 §9 / §10) ═════════════════════════════
#
# The customer's first administrator sets their OWN password here, using a
# one-time link an operator sent them. No temporary password exists at any point
# - the account was created with a random secret that was hashed and discarded
# inside one function and is knowable to nobody, including this codebase.
#
# Both routes are public by necessity: the person using them has no account they
# can log into yet. They are therefore rate limited, and every rejection returns
# the SAME message, so a token cannot be probed for "expired" versus "never
# existed" and an email address cannot be confirmed by trying links.

class ActivationAcceptRequest(BaseModel):
    token: str
    new_password: str


# -- brand-sales / staff access activation -----------------------------------
#
# Separate from the customer activation routes because it reads a separate
# table. `customer_activations.organization_id` is NOT NULL, which is right for
# a tenant invitation and structurally wrong for a brand-sales user whose
# `organization_id` is NULL on purpose. See app/models/staff_models.py.
#
# The two token families are distinguishable by their leading characters -
# `act_` for a customer, `stf_` for staff - so the front end routes on the
# token itself rather than guessing or trying both.

class StaffActivationAcceptRequest(BaseModel):
    token: str
    new_password: str


@router.get("/staff-activation")
@limiter.limit("20/hour")
def staff_activation_preview(request: Request, token: str,
                             db: Session = Depends(get_db)):
    """Confirm a sales access link is live and say who it is for.

    Returns the person's own name, their own email and the brand - all of which
    they already know. No user id, no role, no membership internals.
    """
    from app.services import staff_activation as _staff
    return _staff.preview(db, token)


@router.post("/staff-activation/accept")
@limiter.limit("10/hour")
def staff_activation_accept(request: Request, req: StaffActivationAcceptRequest,
                            db: Session = Depends(get_db)):
    """Exchange the one-time token for a password the person chose.

    Deliberately returns no session token: they sign in through the normal front
    door afterwards, so every login keeps one code path with one set of lockout,
    single-session and audit behaviour.
    """
    from app.services import staff_activation as _staff
    user = _staff.accept(db, req.token, req.new_password)
    return {"ok": True, "email": user.email,
            "message": "Password set. You can now sign in."}


@router.get("/activation")
@limiter.limit("20/hour")
def activation_preview(request: Request, token: str, db: Session = Depends(get_db)):
    """Confirm a link is live and say who it is for, before they type a password.

    Returns the invited person's own name, their own email and their own
    organisation's name - all three of which they already know. It returns no
    user id, no organisation id, no role and nothing about the sale.
    """
    from app.services import customer_activation as _act
    from app.models.models import Organization as _Org

    row = _act.resolve(db, token)
    user = db.query(User).filter(User.id == row.user_id).first()
    org = db.query(_Org).filter(_Org.id == row.organization_id).first()
    if user is None or org is None or not user.is_active:
        raise HTTPException(status_code=400,
                            detail="This activation link is invalid or has expired.")
    return {"full_name": user.full_name, "email": user.email,
            "organization_name": org.name, "expires_at": row.expires_at}


@router.post("/activation/accept")
@limiter.limit("10/hour")
def activation_accept(request: Request, req: ActivationAcceptRequest,
                      db: Session = Depends(get_db)):
    """Exchange the one-time token for a password the customer chose.

    Deliberately does NOT return a session token. The customer logs in through
    the normal front door afterwards, which keeps every login through one code
    path with one set of lockout, single-session and audit behaviour.
    """
    from app.services import customer_activation as _act
    user = _act.accept(db, req.token, req.new_password)
    return {"ok": True, "email": user.email,
            "message": "Password set. You can now sign in."}


# -- self-service password reset ---------------------------------------------
#
# "I can't remember my password" had no answer except an administrator. This
# is the standard one: the person asks with their email, and IF an active
# account has that email, a one-time link (1 hour, single use, any earlier
# pending link revoked) goes to THAT inbox. The response is identical either
# way, so the form cannot be used to discover who has an account. The link
# never appears in a response, a log line or an audit record; the token is
# stored only as a hash (services/staff_activation). Nothing else about the
# account changes - not its role, organization or memberships.

class ForgotPasswordRequest(BaseModel):
    email: str
    next: Optional[str] = None


_FORGOT_OK = {"ok": True, "message": "If an account uses that email, a reset link is on its way. It works once, for one hour."}


def _safe_next(path: Optional[str]) -> Optional[str]:
    p = (path or "").strip()
    return p if p.startswith("/") and not p.startswith("//") and len(p) < 200 else None


@router.post("/forgot-password")
@limiter.limit("5/hour")
def forgot_password(request: Request, req: ForgotPasswordRequest, db: Session = Depends(get_db)):
    import os
    from urllib.parse import quote
    from app.services import staff_activation as _staff
    from app.models.staff_models import PURPOSE_RESET
    email = (req.email or "").strip().lower()
    if not email or "@" not in email:
        return _FORGOT_OK
    from sqlalchemy import func as _f
    user = (db.query(User).filter(_f.lower(User.email) == email, User.is_active.is_(True)).first())
    if user is None:
        _log.info("forgot-password: no active account for the address given")
        return _FORGOT_OK
    try:
        _row, raw = _staff.issue(db, user, user, purpose=PURPOSE_RESET, ttl_hours=1)
        base = (os.environ.get("FRONTEND_URL") or "").rstrip("/")
        nxt = _safe_next(req.next)
        env = (os.environ.get("APP_ENV") or "production").lower()
        where = "EvoSys Pro (staging)" if env == "staging" else "EvoSys Pro"
        if getattr(user, "role", None) == "volt_rep":
            from app.models.volt_models import VoltAccess as _VA
            if db.query(_VA).filter(_VA.user_id == user.id, _VA.state != "active").first() is not None:
                # VOLT access suspended/removed: no reset link (same answer either way).
                _log.info("forgot-password: VOLT access not active for user %s; no link", user.id)
                return _FORGOT_OK
            # A VOLT applicant: VOLT's own sender, VOLT's domain, back to the
            # VOLT sign-in afterwards. The shared reset token is unchanged.
            from app.services.volt import mail as _volt_mail
            if _volt_mail.password_reset(db, user, raw, _row.id):
                _log.info("forgot-password: VOLT reset link emailed to user %s", user.id)
                return _FORGOT_OK
            v = _volt_mail.reset_link_for(db, user)
            if v and v["origin"]:
                base, nxt, where = v["origin"], v["next"], v["brand"]
        # Restland BookIT staff never see the platform's name (owner, Nov 27).
        sender = None
        restland = False
        try:
            from app.services.workspace_access import bookit_only_orgs as _bk_only
            restland = bool(_bk_only(db, user))
        except Exception:                                # noqa: BLE001
            restland = False
        if restland:
            from app.services.bookit.logins import RESTLAND_SENDER, sender as _rl_sender
            where, sender = RESTLAND_SENDER, _rl_sender()
        link = "%s/activate?token=%s%s%s" % (base, raw, ("&next=" + quote(nxt)) if nxt else "",
                                             "&brand=restland" if restland else "")
        html = ("<p>Someone asked to reset the password for your %s account.</p>"
                "<p><a href=\"%s\">Choose a new password</a> - this link works once, for one hour.</p>"
                "<p>If you didn't ask for this, ignore this email; your password stays the same.</p>"
                % (where, link))
        from app.services.email_service import send_email_via_provider
        send_email_via_provider(user.email, "Reset your %s password" % where, html, org=sender)
        _log.info("forgot-password: reset link emailed to user %s", user.id)
    except Exception:                                    # noqa: BLE001 - same answer either way
        db.rollback()
        _log.exception("forgot-password: could not issue a reset link")
    return _FORGOT_OK
