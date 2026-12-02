import re

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from pydantic import BaseModel
from typing import Optional

from app.deps import get_db, get_current_user, require_tenant_user, load_org_in_scope
from app.services.platform_owner import require_tenant_context
from app.services import capabilities
from app.models.models import User
from app.utils.crypto import encrypt_value
from app.routers.audit_log_router import log_action

# Only http/https URLs are safe to store — javascript:, data:, vbscript: etc.
# are blocked to prevent stored-XSS via social-link or booking-page fields.
_SAFE_URL_SCHEMES = ("http://", "https://")


def _validate_url(url: Optional[str], field: str) -> Optional[str]:
    """Return url stripped+lowered if scheme is safe, else raise 400."""
    if url is None:
        return None
    url = url.strip()
    if not url:
        return None
    if not url.lower().startswith(_SAFE_URL_SCHEMES):
        raise HTTPException(
            status_code=400,
            detail=f"{field} must be an http or https URL.",
        )
    return url


# Profile-photo data-URL: only allow safe raster image MIME types (no SVG).
_SAFE_PHOTO_MIME_RE = re.compile(r'^data:image/(jpeg|jpg|png|gif|webp);base64,')

router = APIRouter(prefix="/settings", tags=["settings"])


class ProfileResponse(BaseModel):
    full_name: str
    email: str
    role: str
    twilio_account_sid: Optional[str] = None
    twilio_phone_number: Optional[str] = None
    twilio_caller_id_name: Optional[str] = None
    twilio_configured: bool = False
    notification_email: Optional[str] = None
    notify_on_hot_reply: bool = True
    google_calendar_connected: bool = False
    microsoft_365_connected: bool = False
    microsoft_email_address: Optional[str] = None
    booking_page_url: Optional[str] = None
    facebook_url: Optional[str] = None
    google_review_url: Optional[str] = None
    instagram_url: Optional[str] = None
    linkedin_url: Optional[str] = None
    profile_photo_url: Optional[str] = None
    phone: Optional[str] = None
    job_title: Optional[str] = None
    # Booking / scheduling settings
    appt_duration_minutes: int = 30
    buffer_minutes: int = 0
    max_bookings_per_day: int = 8
    available_start_time: str = "09:00"
    available_end_time: str = "17:00"
    available_days: str = "0,1,2,3,4"
    booking_timezone: str = "America/Chicago"
    booking_confirmation_message: Optional[str] = None


class TwilioConfigRequest(BaseModel):
    twilio_account_sid: str
    twilio_auth_token: str
    twilio_phone_number: str
    twilio_caller_id_name: Optional[str] = None


class AdminTwilioAssignRequest(BaseModel):
    twilio_account_sid: Optional[str] = None
    twilio_auth_token: Optional[str] = None
    twilio_phone_number: str
    twilio_caller_id_name: Optional[str] = None


class NotificationConfigRequest(BaseModel):
    notification_email: Optional[str] = None
    notify_on_hot_reply: bool = True


class BookingPageRequest(BaseModel):
    booking_page_url: Optional[str] = None


class SocialLinksRequest(BaseModel):
    facebook_url: Optional[str] = None
    google_review_url: Optional[str] = None
    instagram_url: Optional[str] = None
    linkedin_url: Optional[str] = None


@router.get("/profile", response_model=ProfileResponse)
def get_profile(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """
    Returns the advisor's own settings - never returns the encrypted
    Twilio auth token itself, only whether it's configured, since that
    token should never be exposed back to the frontend once stored.
    """
    return ProfileResponse(
        full_name=current_user.full_name,
        email=current_user.email,
        role=current_user.role,
        twilio_account_sid=current_user.twilio_account_sid,
        twilio_phone_number=current_user.twilio_phone_number,
        twilio_caller_id_name=current_user.twilio_caller_id_name,
        twilio_configured=bool(current_user.twilio_account_sid and current_user.twilio_auth_token_encrypted),
        notification_email=current_user.notification_email,
        notify_on_hot_reply=current_user.notify_on_hot_reply,
        google_calendar_connected=current_user.google_calendar_connected,
        microsoft_365_connected=current_user.microsoft_365_connected,
        microsoft_email_address=current_user.microsoft_email_address,
        booking_page_url=getattr(current_user, 'booking_page_url', None),
        facebook_url=getattr(current_user, 'facebook_url', None),
        google_review_url=getattr(current_user, 'google_review_url', None),
        instagram_url=getattr(current_user, 'instagram_url', None),
        linkedin_url=getattr(current_user, 'linkedin_url', None),
        # The photo is a deferred column and current_user is no longer bound to
        # a session here, so it is read directly (a DetachedInstanceError 500'd
        # this whole screen, Dec 1).
        profile_photo_url=db.query(User.profile_photo_url).filter(User.id == current_user.id).scalar(),
        phone=getattr(current_user, 'phone', None),
        job_title=getattr(current_user, 'job_title', None),
        appt_duration_minutes=getattr(current_user, 'appt_duration_minutes', None) or 30,
        buffer_minutes=getattr(current_user, 'buffer_minutes', None) or 0,
        max_bookings_per_day=getattr(current_user, 'max_bookings_per_day', None) or 8,
        available_start_time=getattr(current_user, 'available_start_time', None) or '09:00',
        available_end_time=getattr(current_user, 'available_end_time', None) or '17:00',
        available_days=getattr(current_user, 'available_days', None) or '0,1,2,3,4',
        booking_timezone=getattr(current_user, 'booking_timezone', None) or 'America/Chicago',
        booking_confirmation_message=getattr(current_user, 'booking_confirmation_message', None),
    )


class SelfProfileRequest(BaseModel):
    full_name: Optional[str] = None
    phone: Optional[str] = None
    job_title: Optional[str] = None


@router.patch("/profile")
def update_own_profile(
    req: SelfProfileRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Any authenticated user can update their own display name."""
    if req.full_name is not None:
        name = req.full_name.strip()
        if not name:
            raise HTTPException(status_code=400, detail="Name cannot be empty.")
        current_user.full_name = name
    if req.phone is not None:
        current_user.phone = req.phone.strip() or None
    if req.job_title is not None:
        current_user.job_title = req.job_title.strip() or None
    db.commit()
    return {"success": True, "full_name": current_user.full_name}


class BookingSettingsRequest(BaseModel):
    appt_duration_minutes: Optional[int] = None
    buffer_minutes: Optional[int] = None
    max_bookings_per_day: Optional[int] = None
    available_start_time: Optional[str] = None
    available_end_time: Optional[str] = None
    available_days: Optional[str] = None
    booking_timezone: Optional[str] = None
    booking_confirmation_message: Optional[str] = None


@router.patch("/booking")
def update_booking_settings(
    req: BookingSettingsRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_tenant_user),
):
    """Self-service booking / availability settings for any authenticated advisor."""
    if req.appt_duration_minutes is not None:
        current_user.appt_duration_minutes = req.appt_duration_minutes
    if req.buffer_minutes is not None:
        current_user.buffer_minutes = req.buffer_minutes
    if req.max_bookings_per_day is not None:
        current_user.max_bookings_per_day = req.max_bookings_per_day
    if req.available_start_time is not None:
        current_user.available_start_time = req.available_start_time.strip()
    if req.available_end_time is not None:
        current_user.available_end_time = req.available_end_time.strip()
    if req.available_days is not None:
        current_user.available_days = req.available_days.strip()
    if req.booking_timezone is not None:
        current_user.booking_timezone = req.booking_timezone.strip()
    if req.booking_confirmation_message is not None:
        current_user.booking_confirmation_message = req.booking_confirmation_message.strip() or None
    db.commit()
    return {"success": True}


@router.get("/my-capabilities")
def get_my_capabilities(
    db: Session = Depends(get_db),
    # `require_tenant_user`, NOT `get_current_user`. This is a customer-workspace
    # question, and a brand-sales identity (organization_id NULL by positive
    # assertion) has no customer to hold capabilities in. Answering them with an
    # empty 200 would repeat exactly the mistake `require_tenant_user`'s own
    # docstring describes: a route that looks authorized because it happens to
    # return nothing, rather than because anything refused it. GATE 24's
    # brand-owner sweep caught this the first time it ran.
    # god_admin passes through, which is what makes the God sidebar work.
    current_user: User = Depends(require_tenant_user),
):
    """What the CALLER may actually administer, decided by the server.

    THE SIDEBAR USED TO DECIDE THIS ITSELF, from `user.role` plus a hardcoded
    list of feature keys, and that is how it came to disagree with the server:
    seven of the nine keys it gated on had never existed in the backend
    registry. A screen that computes its own version of an authorization rule
    will eventually compute a different answer from the route it is guarding.

    So the answer comes from `capabilities.resolve` - the SAME function
    `require_capability` calls - and the frontend renders what it is told.

    This is not access control. Hiding a nav item never was: every capability
    below is enforced on its own routes, and this endpoint exists so the UI
    stops offering doors that open onto a 403.
    """
    return capabilities.my_capabilities(db, current_user)


@router.put("/twilio")
def update_twilio_config(
    req: TwilioConfigRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_tenant_context),
):
    """ANY ADVISOR COULD WRITE THEIR OWN TWILIO ACCOUNT SID AND AUTH TOKEN HERE.

    This route carried `require_tenant_context` and no role check at all - not
    even `require_admin` - so every advisor in every customer could set the
    credentials their own sends resolve through. It dates from an earlier
    design in which each advisor genuinely brought their own Twilio account and
    their own bill. That design is gone: `_get_twilio_client` and the A2P router
    both resolve the ORGANIZATION's credentials now, one account and one A2P
    brand per customer, with numbers handed out to staff underneath it. The
    per-user credential columns survive only as a fallback for advisors who
    brought their own before that change.

    What was left was a route that let an advisor point their sends at any
    Twilio account they liked, off the organization's registered A2P campaign
    and its carrier reputation, and bill it wherever they wanted. Nothing in the
    product needs that, so the write is gone rather than gated: a capability
    nobody should hold is better deleted than delegated.

    THE NUMBER, NOT THE CREDENTIALS, IS THE PART STAFF ACTUALLY NEED, and it
    already has a correct home - `PUT /org-settings/twilio/numbers/{user_id}`,
    which writes a number only, never a SID or token, and now requires the
    `twilio_numbers` capability. `PUT /settings/admin/twilio/{user_id}` below
    remains for an org admin assigning a number within their own organization.

    410 rather than 403: this is not a permission you might be given, it is a
    route that no longer does anything.
    """
    raise HTTPException(
        status_code=410,
        detail="Twilio credentials belong to the organization, not to an "
               "individual user. Ask an administrator to assign you a sending "
               "number; the account itself is configured in Organization "
               "Settings by an authorized administrator.",
    )


@router.put("/admin/twilio/{user_id}")
def admin_assign_twilio(
    user_id: str,
    req: AdminTwilioAssignRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_tenant_context),
):
    """
    Org admin endpoint — assign a Twilio phone number to any advisor
    in the same org. This unblocks cadence for advisors who haven't
    set up their own Twilio credentials.

    If twilio_account_sid and twilio_auth_token are provided they are
    used for that advisor's account. If omitted, only the phone number
    is updated — useful when all advisors share one Twilio account but
    have different phone numbers.
    """
    if current_user.role not in ('org_admin', 'super_admin', 'god_admin'):
        raise HTTPException(status_code=403, detail="Admin access required.")

    target = db.query(User).filter(
        User.id == user_id,
        User.organization_id == current_user.organization_id,
    ).first()

    if not target:
        raise HTTPException(status_code=404, detail="User not found in your organization.")

    target.twilio_phone_number = req.twilio_phone_number.strip()
    target.twilio_caller_id_name = req.twilio_caller_id_name

    if req.twilio_account_sid:
        # Not the platform's SID, not another organization's (webhook attribution).
        from app.utils.twilio_webhook_guard import assert_sid_assignable
        if req.twilio_account_sid.strip() != (target.twilio_account_sid or "").strip():
            assert_sid_assignable(db, req.twilio_account_sid, organization_id=target.organization_id)
        target.twilio_account_sid = req.twilio_account_sid.strip()
    if req.twilio_auth_token:
        target.twilio_auth_token_encrypted = encrypt_value(req.twilio_auth_token)

    db.commit()
    log_action(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="settings.admin_assign_twilio",
        target_type="user",
        target_id=user_id,
        details={"twilio_phone_number": req.twilio_phone_number, "assigned_by": current_user.id},
    )
    return {
        "success": True,
        "user_id": user_id,
        "twilio_phone_number": target.twilio_phone_number,
        "twilio_configured": bool(target.twilio_phone_number),
    }


@router.put("/notifications")
def update_notification_config(
    req: NotificationConfigRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    current_user.notification_email = req.notification_email
    current_user.notify_on_hot_reply = req.notify_on_hot_reply
    db.commit()
    return {"success": True}


@router.put("/booking-page")
def update_booking_page(
    req: BookingPageRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_tenant_user),
):
    """Save the advisor's personal booking page URL."""
    current_user.booking_page_url = _validate_url(req.booking_page_url, "booking_page_url")
    db.commit()
    return {"success": True}


@router.put("/social-links")
def update_social_links(
    req: SocialLinksRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_tenant_user),
):
    """
    DEPRECATED — social links have moved to the org level (PATCH /org-settings/social-links).
    The org-level links are what gets pushed out in surveys and outreach.
    This advisor-level endpoint is kept for backwards compatibility but is no longer
    wired up in the frontend Settings page. Will be removed in a future cleanup.
    """
    current_user.facebook_url = _validate_url(req.facebook_url, "facebook_url")
    current_user.google_review_url = _validate_url(req.google_review_url, "google_review_url")
    current_user.instagram_url = _validate_url(req.instagram_url, "instagram_url")
    current_user.linkedin_url = _validate_url(req.linkedin_url, "linkedin_url")
    db.commit()
    return {"success": True}


class ProfilePhotoRequest(BaseModel):
    # base64 data URL from the browser — e.g. "data:image/jpeg;base64,/9j/..."
    # The frontend encodes it via FileReader.readAsDataURL() so no multipart
    # upload is needed. Max size enforced in frontend (< 2MB before encoding).
    photo_data_url: str


@router.patch("/profile-photo")
def update_profile_photo(
    req: ProfilePhotoRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Store the advisor's profile headshot as a base64 data URL.
    Encoded in the browser before sending so no file storage / S3 is needed.
    The data URL is served directly as the <img> src everywhere the avatar appears.
    """
    # Enforce a strict MIME allowlist (jpeg/png/gif/webp only).
    # Rejecting image/svg+xml prevents stored XSS — SVG can embed <script>.
    if not _SAFE_PHOTO_MIME_RE.match(req.photo_data_url):
        raise HTTPException(
            status_code=400,
            detail="photo_data_url must be a valid JPEG, PNG, GIF, or WebP data URL."
        )
    # Rough size guard — base64 of a ~9MB file is ~12MB of text; frontend
    # compresses to 900px max at 85% quality, so real payloads are tiny.
    if len(req.photo_data_url) > 12_000_000:
        raise HTTPException(status_code=400, detail="Photo too large. Please use an image under 9MB.")
    current_user.profile_photo_url = req.photo_data_url
    db.commit()
    db.refresh(current_user)
    return {"success": True, "profile_photo_url": current_user.profile_photo_url}


@router.delete("/profile-photo")
def delete_profile_photo(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Remove the advisor's profile photo, reverting to the initials avatar."""
    current_user.profile_photo_url = None
    db.commit()
    return {"success": True}


# ── Booking settings — any advisor can configure their own schedule ────────────

class BookingSettingsRequest(BaseModel):
    appt_duration_minutes: Optional[int] = None
    buffer_minutes: Optional[int] = None
    max_bookings_per_day: Optional[int] = None
    available_start_time: Optional[str] = None   # HH:MM 24h
    available_end_time: Optional[str] = None     # HH:MM 24h
    available_days: Optional[str] = None         # comma-sep weekday indices, e.g. "0,1,2,3,4"
    booking_timezone: Optional[str] = None       # IANA, e.g. "America/Chicago"
    booking_confirmation_message: Optional[str] = None


@router.patch("/booking-settings")
def update_booking_settings(
    req: BookingSettingsRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_tenant_user),
):
    """Advisors update their own booking / scheduling preferences."""
    if req.appt_duration_minutes is not None:
        if req.appt_duration_minutes < 5 or req.appt_duration_minutes > 480:
            raise HTTPException(status_code=400, detail="appt_duration_minutes must be 5–480.")
        current_user.appt_duration_minutes = req.appt_duration_minutes
    if req.buffer_minutes is not None:
        if req.buffer_minutes < 0 or req.buffer_minutes > 120:
            raise HTTPException(status_code=400, detail="buffer_minutes must be 0–120.")
        current_user.buffer_minutes = req.buffer_minutes
    if req.max_bookings_per_day is not None:
        if req.max_bookings_per_day < 1 or req.max_bookings_per_day > 50:
            raise HTTPException(status_code=400, detail="max_bookings_per_day must be 1–50.")
        current_user.max_bookings_per_day = req.max_bookings_per_day
    if req.available_start_time is not None:
        current_user.available_start_time = req.available_start_time
    if req.available_end_time is not None:
        current_user.available_end_time = req.available_end_time
    if req.available_days is not None:
        current_user.available_days = req.available_days
    if req.booking_timezone is not None:
        current_user.booking_timezone = req.booking_timezone
    if req.booking_confirmation_message is not None:
        current_user.booking_confirmation_message = req.booking_confirmation_message or None
    db.commit()
    db.refresh(current_user)
    return {"success": True}


# ── Admin: full profile setup for any team member ─────────────────────────────

class AdminProfileRequest(BaseModel):
    full_name: Optional[str] = None
    email: Optional[str] = None
    role: Optional[str] = None
    booking_page_url: Optional[str] = None
    notification_email: Optional[str] = None
    notify_on_hot_reply: Optional[bool] = None
    profile_photo_url: Optional[str] = None  # base64 data URL or None to clear
    twilio_phone_number: Optional[str] = None
    twilio_caller_id_name: Optional[str] = None
    twilio_account_sid: Optional[str] = None
    twilio_auth_token: Optional[str] = None   # plaintext — encrypted before storage


def _admin_profile_target(db: Session, current_user: User, user_id: str) -> User:
    """The user an admin may view/edit here, else 404.

    super_admin is a BRAND-scoped operator: it goes through load_user_in_scope
    (own platform only, never another elevated account). This endpoint used to
    let any super_admin edit ANY user on the box - email included, which is an
    account takeover via the reset link. An org_admin stays inside its own org
    and may not edit an elevated account there either (own account is fine).
    """
    from app.deps import load_user_in_scope, ELEVATED_ROLES
    if current_user.role in ("god_admin", "super_admin"):
        return load_user_in_scope(db, current_user, user_id)
    target = (db.query(User).filter(User.id == user_id,
                                    User.organization_id == current_user.organization_id)
              .first())
    if (not target or current_user.organization_id is None
            or (target.id != current_user.id and target.role in ELEVATED_ROLES)):
        raise HTTPException(status_code=404, detail="User not found.")
    return target


@router.patch("/admin/profile/{user_id}")
def admin_update_profile(
    user_id: str,
    req: AdminProfileRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_tenant_context),
):
    """
    Org admin / super admin endpoint — set up any team member's full profile
    without that advisor needing to log in first. Covers name, photo, booking
    page, notification preferences, and Twilio phone assignment.
    Super admins can update users in any org; org admins are restricted to
    their own org.
    """
    if current_user.role not in ("org_admin", "super_admin", "god_admin"):
        raise HTTPException(status_code=403, detail="Admin access required.")

    target = _admin_profile_target(db, current_user, user_id)

    if req.full_name is not None:
        target.full_name = req.full_name.strip() or target.full_name
    if req.email is not None:
        target.email = req.email.strip().lower() or target.email
    if req.role is not None and req.role in ("advisor", "org_admin", "super_admin"):
        # Org admins can't promote to super_admin
        if current_user.role == "org_admin" and req.role == "super_admin":
            raise HTTPException(status_code=403, detail="Org admins cannot assign super_admin role.")
        target.role = req.role
    if req.booking_page_url is not None:
        target.booking_page_url = req.booking_page_url.strip() or None
    if req.notification_email is not None:
        target.notification_email = req.notification_email.strip() or None
    if req.notify_on_hot_reply is not None:
        target.notify_on_hot_reply = req.notify_on_hot_reply
    if req.twilio_phone_number is not None:
        target.twilio_phone_number = req.twilio_phone_number.strip() or None
    if req.twilio_caller_id_name is not None:
        target.twilio_caller_id_name = req.twilio_caller_id_name.strip() or None
    if req.twilio_account_sid is not None:
        # Not the platform's SID, not another organization's (webhook attribution).
        from app.utils.twilio_webhook_guard import assert_sid_assignable
        if req.twilio_account_sid.strip() != (target.twilio_account_sid or "").strip():
            assert_sid_assignable(db, req.twilio_account_sid, organization_id=target.organization_id)
        target.twilio_account_sid = req.twilio_account_sid.strip() or None
    if req.twilio_auth_token:
        target.twilio_auth_token_encrypted = encrypt_value(req.twilio_auth_token)
    if req.profile_photo_url is not None:
        if req.profile_photo_url == "":
            target.profile_photo_url = None
        else:
            if not req.profile_photo_url.startswith("data:image/"):
                raise HTTPException(status_code=400, detail="profile_photo_url must be an image data URL.")
            if len(req.profile_photo_url) > 3_000_000:
                raise HTTPException(status_code=400, detail="Photo too large (max 2MB).")
            target.profile_photo_url = req.profile_photo_url

    db.commit()
    db.refresh(target)
    changed_fields = {k: v for k, v in req.model_dump().items() if v is not None and k not in ("twilio_auth_token", "profile_photo_url")}
    log_action(
        db,
        organization_id=current_user.organization_id,
        actor_user_id=current_user.id,
        action="admin.profile_updated",
        target_type="user",
        target_id=user_id,
        details=changed_fields,
    )
    return {
        "success": True,
        "user_id": target.id,
        "full_name": target.full_name,
        "email": target.email,
        "role": target.role,
        "profile_photo_url": target.profile_photo_url,
        "booking_page_url": getattr(target, "booking_page_url", None),
        "twilio_phone_number": target.twilio_phone_number,
        "notification_email": target.notification_email,
    }


@router.get("/admin/profile/{user_id}")
def admin_get_profile(
    user_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_tenant_user),
):
    """Load a user's full profile for admin editing."""
    if current_user.role not in ("org_admin", "super_admin", "god_admin"):
        raise HTTPException(status_code=403, detail="Admin access required.")

    target = _admin_profile_target(db, current_user, user_id)

    return {
        "id": target.id,
        "full_name": target.full_name,
        "email": target.email,
        "role": target.role,
        "profile_photo_url": getattr(target, "profile_photo_url", None),
        "booking_page_url": getattr(target, "booking_page_url", None),
        "notification_email": target.notification_email,
        "notify_on_hot_reply": target.notify_on_hot_reply,
        "twilio_phone_number": target.twilio_phone_number,
        "twilio_account_sid": target.twilio_account_sid,
        "twilio_caller_id_name": target.twilio_caller_id_name,
        "twilio_configured": bool(target.twilio_account_sid and target.twilio_auth_token_encrypted),
        "google_calendar_connected": target.google_calendar_connected,
        "microsoft_365_connected": target.microsoft_365_connected,
    }


# ── Per-org appointment types ────────────────────────────────────────────────

# THE APPOINTMENT VOCABULARY COMES FROM THE INDUSTRY REGISTRY.
#
# This map was declared here, and it was one of three industry maps in the
# codebase. Its fallback was the funeral list, so a customer whose industry
# this map did not recognise was shown "At-Need Arrangement Conference" and
# "Pre-Need Planning Consultation" on the day their workspace was created.
#
# The names below are kept because other modules and tests import them; the
# data now lives in app/services/industry_templates.py, and an unrecognised
# industry resolves to a neutral service-business list.
from app.services import industry_templates
from app.services.industry_templates import (  # noqa: F401  (re-export)
    INDUSTRY_APPT_TYPES,
    UNIVERSAL_APPOINTMENT_TYPES as _UNIVERSAL_APPT_TYPES,
)

# Kept for callers that import it. NOT a funeral list any more: an unknown
# industry is a generic service business, not somebody else's vertical.
DEFAULT_APPT_TYPES = industry_templates.appointment_types(None)



def _resolve_appt_org(current_user: User, org_id: Optional[str], db) -> "Organization":
    """Return the org to operate on, scoped to the caller's own platform.

    Second copy of the org_settings_router pattern, and it had the same hole:
    `?org_id=` was loaded by id alone for any super_admin, letting one brand's
    operator read and WRITE another brand's appointment types. Routed through
    the same existing guard. See `_resolve_org` in org_settings_router.py.

    With no `?org_id=`, the org is the ACTIVE workspace (X-Workspace-Id backed
    by a membership, else the home org) - the same workspace `_is_admin_here`
    evaluates the admin role in. Using the home column here let an admin check
    pass in one workspace while the write landed in another.
    """
    from app.models.models import Organization
    from app.services.lead_scope import active_workspace_org_id
    if org_id and current_user.role in ("super_admin", "god_admin"):
        return load_org_in_scope(db, current_user, org_id)
    active = active_workspace_org_id(current_user, db)
    if active is None:
        return None
    return db.query(Organization).filter_by(id=active).first()


def _is_admin_here(current_user: User, db) -> bool:
    """Workspace-aware admin check (same answer as deps.require_admin):
    the caller's role IN the selected workspace, not the account-global
    `users.role`. The request is read from the request context middleware."""
    from app.services.lead_scope import is_manager_here
    return is_manager_here(current_user, db)


@router.get("/appointment-types")
def get_appointment_types(
    org_id: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_tenant_user),
):
    """Return this org's configured appointment types (falls back to industry defaults).
    Super admin / god admin can pass ?org_id= to inspect any org's types.
    """
    import json
    org = _resolve_appt_org(current_user, org_id, db)
    if org and org.appointment_types:
        try:
            types = json.loads(org.appointment_types)
            if isinstance(types, list) and types:
                return {"appointment_types": types, "is_custom": True}
        except Exception:
            pass
    # No funeral fallback, and no KeyError on an industry this map has never
    # seen: the registry resolves an unknown industry to a neutral list and
    # says so, so the screen can tell the customer these are generic defaults
    # rather than a decision somebody made about their business.
    industry = getattr(org, "industry", None) if org else None
    return {"appointment_types": industry_templates.appointment_types(industry),
            "is_custom": False,
            "industry": industry_templates.normalize(industry),
            "industry_matched": industry_templates.is_known(industry)}


class ApptTypesRequest(BaseModel):
    appointment_types: list[str]


@router.put("/appointment-types")
def update_appointment_types(
    req: ApptTypesRequest,
    org_id: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_tenant_user),
):
    """Save org-specific appointment type list. Admin only.
    Super admin / god admin can pass ?org_id= to manage any org.
    """
    import json
    if not _is_admin_here(current_user, db):
        raise HTTPException(status_code=403, detail="Admin access required.")
    if not req.appointment_types:
        raise HTTPException(status_code=400, detail="At least one appointment type required.")
    org = _resolve_appt_org(current_user, org_id, db)
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found.")
    org.appointment_types = json.dumps(req.appointment_types)
    db.commit()
    log_action(db, org.id, current_user.id,
               action="settings.appointment_types_updated", target_type="organization",
               target_id=str(org.id))
    return {"appointment_types": req.appointment_types, "is_custom": True}


@router.delete("/appointment-types")
def reset_appointment_types(
    org_id: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_tenant_user),
):
    """Reset to industry defaults.
    Super admin / god admin can pass ?org_id= to manage any org.
    """
    if not _is_admin_here(current_user, db):
        raise HTTPException(status_code=403, detail="Admin access required.")
    org = _resolve_appt_org(current_user, org_id, db)
    if org:
        previous = org.appointment_types
        org.appointment_types = None
        log_action(db, org.id, current_user.id,
                   action="settings.appointment_types_reset", target_type="organization",
                   target_id=str(org.id), before={"appointment_types": previous},
                   commit=False)
        db.commit()
    industry = getattr(org, "industry", None) if org else None
    return {"appointment_types": industry_templates.appointment_types(industry),
            "is_custom": False,
            "industry": industry_templates.normalize(industry),
            "industry_matched": industry_templates.is_known(industry)}


# -- Per-org products / services (Client Record -> Products tab) ---------------
#
# Same contract as appointment types above: `Organization.products` is a JSON
# override (NULL = inherit), the industry registry supplies the default, and an
# unrecognised industry gets the neutral generic list - never insurance.
# `legacy_labels` names every key the retired hard-coded list could have stored
# on a case file, so an old selection never renders as a bare key or vanishes.

MAX_PRODUCTS = 100
_PRODUCT_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9_]{0,63}$")


class ProductItem(BaseModel):
    key: str
    label: str
    icon: Optional[str] = None


class ProductsRequest(BaseModel):
    products: list[ProductItem]


def _clean_products(items: list) -> list:
    """Validate and dedupe (first occurrence of a key wins). Raises 400."""
    if not items:
        raise HTTPException(status_code=400, detail="At least one product required.")
    if len(items) > MAX_PRODUCTS:
        raise HTTPException(status_code=400,
                            detail=f"At most {MAX_PRODUCTS} products allowed.")
    out, seen = [], set()
    for item in items:
        key = (item.key or "").strip()
        label = (item.label or "").strip()
        icon = (item.icon or "").strip()
        if not _PRODUCT_KEY_RE.match(key):
            raise HTTPException(
                status_code=400,
                detail=f"Invalid product key {key!r}: use lowercase letters, "
                       "digits and underscores (max 64).")
        if not label or len(label) > 80:
            raise HTTPException(status_code=400,
                                detail=f"Product {key!r} needs a label of 1-80 characters.")
        if len(icon) > 16:
            raise HTTPException(status_code=400,
                                detail=f"Product {key!r} icon is too long.")
        if key in seen:
            continue
        seen.add(key)
        out.append({"key": key, "label": label, "icon": icon})
    return out


@router.get("/products")
def get_products(
    org_id: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_tenant_user),
):
    """Return this org's product/service list (falls back to industry defaults).
    Super admin / god admin can pass ?org_id= to inspect any org in scope.
    """
    org = _resolve_appt_org(current_user, org_id, db)
    return industry_templates.products_for_org(org)


@router.put("/products")
def update_products(
    req: ProductsRequest,
    org_id: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_tenant_user),
):
    """Save an org-specific product/service list. Admin only."""
    import json
    if not _is_admin_here(current_user, db):
        raise HTTPException(status_code=403, detail="Admin access required.")
    cleaned = _clean_products(req.products)
    org = _resolve_appt_org(current_user, org_id, db)
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found.")
    org.products = json.dumps(cleaned)
    db.commit()
    log_action(db, org.id, current_user.id,
               action="settings.products_updated", target_type="organization",
               target_id=str(org.id))
    return industry_templates.products_for_org(org)


@router.delete("/products")
def reset_products(
    org_id: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_tenant_user),
):
    """Reset to the industry default product list. Admin only."""
    if not _is_admin_here(current_user, db):
        raise HTTPException(status_code=403, detail="Admin access required.")
    org = _resolve_appt_org(current_user, org_id, db)
    if org:
        previous = org.products
        org.products = None
        log_action(db, org.id, current_user.id,
                   action="settings.products_reset", target_type="organization",
                   target_id=str(org.id), before={"products": previous},
                   commit=False)
        db.commit()
    return industry_templates.products_for_org(org)
