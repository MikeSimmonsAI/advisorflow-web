"""
AdvisorFlow Web - Database Models
SQLAlchemy models for multi-tenant SMS lead outreach platform.

Architecture notes:
- Organization = a company/cemetery group (e.g. "Restland", later "North Star Memorial Group")
- User = an individual advisor account, belongs to one Organization
- Lead = a contact record, scoped to an Organization (NOT globally shared across orgs)
- ContactRegistry = the org-wide dedup table. Phone+LastName is the dedup key.
  When ANY advisor in the org uploads a lead that matches an existing ContactRegistry
  entry, it is flagged as duplicate and skipped/merged rather than re-imported,
  and assigned to whichever advisor already owns it (or left with original owner).
- Message = outbound SMS log (tied to Twilio)
- Reply = inbound SMS log, linked back to the Lead it came from
- BookingLink = stateless token booking system (matches the existing Vercel booking backend)
"""

from sqlalchemy import (
    Column, Integer, String, Boolean, DateTime, Date, ForeignKey, Text,
    UniqueConstraint, Index, Enum as SAEnum, LargeBinary, Numeric
)
from sqlalchemy.orm import relationship, declarative_base, deferred
from sqlalchemy.sql import func
from sqlalchemy import text
from datetime import datetime
import enum
import uuid

Base = declarative_base()


def gen_uuid():
    return str(uuid.uuid4())


class LeadTier(str, enum.Enum):
    PRE_NEED = "pre_need"
    AT_NEED = "at_need"
    IMMINENT = "imminent"
    CONTRACT_SOLD = "contract_sold"
    EMAIL_ONLY = "email_only"
    ADDR_ONLY = "addr_only"
    PARTIAL = "partial"
    NEW_INQUIRY = "new_inquiry"  # brand-new web/cold lead, no prior relationship with Restland


class ReplyClassification(str, enum.Enum):
    """
    Richer reply categorization than the old binary is_hot flag - matches
    the desktop app's Interested/Callback/DNC/Neutral reply tagging,
    which the web app never had. Populated by
    reply_classification_service.classify_reply().

    NOT_INTERESTED, WRONG_NUMBER, and QUESTION were added per Mike's
    explicit request for a fuller reclassification set - the original
    four (interested/callback/dnc/neutral) didn't distinguish "actively
    doesn't want this" from a wrong-number bounce or an open question
    that doesn't fit hot/cold/dnc.
    """
    INTERESTED = "interested"  # shown to advisors as "Hot Lead" - drives is_hot=True
    CALLBACK = "callback"
    DNC = "dnc"
    NEUTRAL = "neutral"
    NOT_INTERESTED = "not_interested"
    WRONG_NUMBER = "wrong_number"
    QUESTION = "question"


class EngagementTemperature(str, enum.Enum):
    """
    Hot/warm/cold engagement classification - separate from LeadTier
    (which describes the lead's source/type like Pre-Need vs Contract
    Sold). This was a real gap flagged from the desktop app's
    Re-Engagement screen, which filters leads by HOT/WARM/COLD tabs -
    an axis the web version never had. Driven by reply recency and
    sentiment, not by lead source.
    """
    HOT = "hot"        # replied with interest, or imminent/urgent tier
    WARM = "warm"       # active in cadence, no reply yet but recently touched
    COLD = "cold"       # no engagement in a long stretch, or low-priority track
    UNKNOWN = "unknown"  # not yet classified (e.g. brand new import)


class LeadStatus(str, enum.Enum):
    NEW = "new"
    QUEUED = "queued"
    SENT = "sent"
    REPLIED = "replied"
    HOT = "hot"
    BOOKED = "booked"
    DNC = "dnc"
    DEAD = "dead"
    NEEDS_TIER_REVIEW = "needs_tier_review"
    # THESE TWO WERE ALREADY IN PRODUCTION, UNDECLARED.
    #
    # ai_conversation_service writes "cold" when an AI sequence runs out of
    # touches, and workforce/tool_impls writes "not_interested" when a contact
    # says no. Both are deliberate and both are meaningful - but neither was in
    # this enum, in the badge map, or in the leads filter, so a lead that
    # reached either one fell out of every status filter in the product and
    # rendered a raw snake_case badge. Declaring them changes no writer and no
    # stored row; it makes rows that already exist visible.
    #
    # "not_interested" is NOT an opt-out. tool_impls says so explicitly: "no
    # thanks" is not "never contact me again", and DNC remains its own value.
    COLD = "cold"
    NOT_INTERESTED = "not_interested"


class MessageTrack(str, enum.Enum):
    PRE_NEED_LOCK_PRICE = "pre_need_lock_price"
    AT_NEED_SUPPORT = "at_need_support"
    IMMINENT_SUPPORT = "imminent_support"
    UPSELL_EXISTING_CUSTOMER = "upsell_existing"
    EMAIL_ONLY_NURTURE = "email_only_nurture"
    NEEDS_REVIEW = "needs_review"
    NEW_INQUIRY_INTRO = "new_inquiry_intro"  # cold web/lead-gen lead, no prior file-review relationship


class MessageDirection(str, enum.Enum):
    OUTBOUND = "outbound"
    INBOUND = "inbound"


class CadenceStatus(str, enum.Enum):
    """State of a lead's position in the 9-touch re-engagement cadence."""
    ACTIVE = "active"          # still progressing through touches
    PAUSED = "paused"          # manually paused by advisor
    COMPLETED = "completed"    # finished all 9 touches with no resolution
    STOPPED_REPLIED = "stopped_replied"   # exited cadence because lead replied
    STOPPED_BOOKED = "stopped_booked"     # exited cadence because lead booked
    STOPPED_DNC = "stopped_dnc"           # exited cadence due to STOP/compliance


class NotificationType(str, enum.Enum):
    HOT_REPLY = "hot_reply"
    BOOKING_CONFIRMED = "booking_confirmed"
    CADENCE_COMPLETED = "cadence_completed"
    REPLY_RECEIVED = "reply_received"
    # A property owner asked a Wholesale workspace to look at their house
    # (the public seller form). In-app only; see wholesale_notify.
    WHOLESALE_INQUIRY = "wholesale_inquiry"
    # A website visitor asked for a demo without booking a time (Book a Demo
    # "send my information instead"). In-app, to the deal's owner.
    DEMO_REQUEST = "demo_request"
    # A field rep's offer above their limit waits for an admin, and the
    # admin's answer goes back to the rep (wholesale_field_offers).
    WHOLESALE_OFFER = "wholesale_offer"
    # A field appointment was booked for, moved for, or handed to a rep.
    WHOLESALE_APPOINTMENT = "wholesale_appointment"
    # An investor in the private Deal Room needs a person: a message, an
    # exclusive-review request, an upload or an interest (wholesale_deal_room).
    DEAL_ROOM = "deal_room"
    # A prospect submitted a Client Growth discovery questionnaire. In-app, to
    # the people who hold Client Growth access (God Mode and the owners).
    CLIENT_GROWTH = "client_growth"


# ---------------------------------------------------------------------------
# Platform — the brand layer above Organizations.
# Each spinoff (BookaBoost, EvoSys Pro, Harmony Hustle) is a Platform.
# Organizations belong to a Platform. Super admins are scoped to a Platform.
# AdvisorFlow (god_admin) sits above all Platforms and sees everything.
# ---------------------------------------------------------------------------
class Platform(Base):
    __tablename__ = "platforms"

    id = Column(String, primary_key=True, default=gen_uuid)
    name = Column(String, nullable=False)         # e.g. "BookaBoost"
    slug = Column(String, unique=True, nullable=False)  # bookaboost | evosyspro | harmonyhustle
    domain = Column(String, nullable=True)        # e.g. "app.bookaboost.live"
    support_email = Column(String, nullable=True) # e.g. "support@bookaboost.live"
    # WHERE THIS BRAND KEEPS A COPY OF ITS OWN OUTBOUND MAIL.
    #
    # Optional, nullable, and brand-scoped on purpose: one mailbox collecting
    # three brands' customer mail is the same category of mistake as one From
    # address for three brands, so there is deliberately no deployment-wide
    # equivalent of this column. NULL — the default everywhere — means no copy
    # is taken, which is exactly the behaviour every brand has today.
    #
    # NEVER receives a message carrying an activation link, a reset link or a
    # one-time code. See app/services/email_identity.py: those are recorded by
    # envelope instead, because BCCing a bearer credential into a shared
    # mailbox turns a single-use secret into a standing one.
    audit_bcc_email = Column(String, nullable=True)
    # BRAND PRESENTATION — the single source of truth.
    #
    # These values used to live in four unsynchronised places that never read
    # the database: BRAND_IDENTITY in appointment_invites, _BRAND_MAP in
    # branding_router, BRAND_CONFIG in frontend/src/theme.js, and a pre-bundle
    # IIFE in frontend/index.html. Adding a brand meant editing four files, and
    # they had already drifted — EvoSys Pro's accent was #087cff in two of them
    # and #1d4ed8 in the third.
    #
    # Every column is nullable: app/services/brand_config.py falls back field by
    # field to a frozen copy of the old literals, so a deployment that has not
    # been backfilled renders exactly as it did before.
    #
    # What is NOT here, deliberately: the [data-theme="<slug>"] block in
    # index.css. That is ~40 custom properties and ~28 component overrides per
    # brand — a stylesheet, not configuration. `theme_slug` names which one to
    # use; the stylesheet says what it looks like.
    short_name          = Column(String, nullable=True)   # "E", "BB", "HH"
    logo_initial        = Column(String, nullable=True)   # letter mark in the sidebar
    logo_url            = Column(String, nullable=True)   # full wordmark, data: or https:
    favicon_url         = Column(String, nullable=True)   # overrides the generated mark
    tagline             = Column(String, nullable=True)
    theme_slug          = Column(String, nullable=True)   # which index.css theme block
    accent_color        = Column(String, nullable=True)
    accent_color_2      = Column(String, nullable=True)
    green_color         = Column(String, nullable=True)
    bg_color            = Column(String, nullable=True)
    # Invite email has always used a different blue from the UI. Kept separate
    # rather than silently unified.
    invite_accent_color = Column(String, nullable=True)
    support_phone       = Column(String, nullable=True)
    website_url         = Column(String, nullable=True)   # marketing site
    app_base_url        = Column(String, nullable=True)   # customer-facing app host

    # WHERE THIS BRAND SERVES ITS CUSTOMERS' OWN WEBSITES, and it is NOT
    # `app_base_url`.
    #
    # THE DEFECT THIS CLOSES. A customer's public page is served by the
    # BACKEND at `/site/<slug>`. The publisher built its address from
    # `app_base_url`, which is the host the React app is served from — a
    # static site whose catch-all route answers every unknown path with the
    # SPA. So `https://app.evosyspro.live/site/atlantis-light-and-power`
    # resolved, returned 200, and rendered "That page doesn't exist" inside
    # the logged-in application. The publisher printed that URL as the address
    # to hand the customer, and nothing in the system disagreed with it.
    #
    # Two hosts, two jobs: the app host is where a person signs in, and this
    # is where their customers' visitors land. Conflating them is not a
    # configuration mistake anybody can see in a config file — it only shows
    # up when somebody opens the link.
    #
    # NULL IS A REFUSAL, NOT A FALLBACK. A brand with no site host configured
    # gets no absolute URL at all, and the publisher says so. Falling back to
    # `app_base_url` is exactly how the broken address was produced, and a URL
    # that 404s quietly is worse than an obviously missing one: it goes on
    # stationery.
    sites_base_url      = Column(String, nullable=True)   # customer public-site host

    # WHERE THIS BRAND'S PUBLIC LEADS LAND. Set by an operator, verified on
    # every use, and the ONLY thing allowed to answer that question.
    #
    # The demo-request form on a brand's marketing site posts with no
    # credential and no tenant context, so something has to decide which
    # workspace receives the person. That used to be a name `ilike` with a
    # "first organization in the table" fallback, which could and would put a
    # stranger's contact details into a paying customer's workspace. NULL here
    # means public intake for this brand is not configured, and the endpoint
    # refuses - see app/services/public_intake.py.
    #
    # NO ForeignKey ON PURPOSE. `organizations.platform_id` already points the
    # other way, so a database-level constraint here would make platforms and
    # organizations mutually dependent and create_all() cannot order a cycle.
    # The reference is verified in code instead, and more thoroughly than a
    # constraint would: public_intake._verify checks that the organization
    # exists, is active, AND belongs to this platform before a single lead is
    # written. A dangling id refuses exactly like an unset one.
    public_intake_organization_id = Column(String, nullable=True)

    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, server_default=func.now())

    organizations = relationship("Organization", back_populates="platform")


# ---------------------------------------------------------------------------
# PlatformEvent — AdvisorFlow's event bus table.
# Every spinoff emits standardized events here. AdvisorFlow reads them to
# power its Command Center intelligence layer (revenue, leads, AI ops, health).
# Platforms never query each other — they only write their own events.
# AdvisorFlow reads all of them. This is the isolation + visibility model.
# ---------------------------------------------------------------------------
class PlatformEvent(Base):
    __tablename__ = "platform_events"

    id = Column(String, primary_key=True, default=gen_uuid)
    event_type = Column(String, nullable=False)   # e.g. "lead.created", "appointment.booked"
    platform = Column(String, nullable=False)      # bookaboost | evosyspro | harmonyhustle
    org_id = Column(String, ForeignKey("organizations.id", ondelete="SET NULL"), nullable=True)
    user_id = Column(String, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    data = Column(Text, nullable=True)            # JSON payload (see app/events/schema.py)
    occurred_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    __table_args__ = (
        # AdvisorFlow: all events for a platform in time order
        Index("ix_platform_events_platform_time", "platform", "occurred_at"),
        # AdvisorFlow: all events for a specific org
        Index("ix_platform_events_org_time", "org_id", "occurred_at"),
        # AdvisorFlow: filter by event type across all platforms
        Index("ix_platform_events_type_time", "event_type", "occurred_at"),
    )


# ---------------------------------------------------------------------------
# Organization - top-level tenant. Restland today, North Star Memorial Group
# (and other cemeteries/funeral homes) later. Each org has its own isolated
# lead pool and dedup registry.
# ---------------------------------------------------------------------------
class Organization(Base):
    __tablename__ = "organizations"

    id = Column(String, primary_key=True, default=gen_uuid)
    name = Column(String, nullable=False)  # e.g. "Restland Cemetery & Funeral Home"
    slug = Column(String, unique=True, nullable=False)  # e.g. "restland"
    plan = Column(String, default="trial")  # trial, standard ($299/mo), enterprise

    # Platform this org belongs to (BookaBoost, EvoSys Pro, etc.)
    # Nullable for backward compat — existing orgs get assigned on migration.
    platform_id = Column(String, ForeignKey("platforms.id", ondelete="SET NULL"), nullable=True)

    # THE OPERATIONAL SWITCH. Can anybody walk into this workspace right now.
    # Unchanged in meaning: workspace_access filters a suspended org out of the
    # context switcher and integration credentials fail closed, while
    # memberships are deliberately preserved so a customer coming back does not
    # find their staff locked out.
    is_active = Column(Boolean, default=True)

    # ── IS THIS A DEMONSTRATION TENANT? ──────────────────────────────────
    #
    # FALSE for every organization that has ever existed, and false rather than
    # nullable-unknown on purpose: "we are not sure whether this is a real
    # customer" must never be a state an outbound send path has to interpret.
    # A NULL reads as False everywhere it is consulted.
    #
    # It is ONLY EVER THE BASIS OF A REFUSAL, never of a permission:
    #   * demo_guard refuses a Demo Suite write against an organization where
    #     this is false;
    #   * sms_service and email_service refuse to send for an organization
    #     where this is true.
    # Ordinary tenancy does the isolation — a demo lead is invisible to a real
    # customer for the same reason one customer's leads are invisible to
    # another. This flag adds the two refusals that tenancy alone cannot make.
    is_demo = Column(Boolean, nullable=False, default=False,
                     server_default="0")

    # THE COMMERCIAL FACT, which is a different question from the line above.
    # `is_active` cannot distinguish "paused this week" from "left us in March",
    # and before this column nothing could. A cancelled customer whose workspace
    # stays open through a notice period is an ordinary state that needs both
    # fields to express. See app/models/customer_lifecycle_models.py.
    #
    # NULL means `active`: every organization that existed before this column
    # was a live customer, and reading NULL as anything else would retroactively
    # cancel the entire book.
    lifecycle_status = Column(String, nullable=True, index=True)

    # The current chapter. History — including a customer who left, came back
    # and left again — lives in customer_lifecycle_events; these columns are the
    # latest values so the customer list can filter and sort without a join.
    cancellation_requested_at = Column(DateTime, nullable=True)
    cancellation_requested_by = Column(String, ForeignKey("users.id"), nullable=True)
    # WHEN SERVICE ACTUALLY ENDS, which is not when somebody clicked Cancel.
    # Notice periods and paid-through dates are real; collapsing the two is how
    # a customer gets cut off early or billed after they left.
    cancellation_effective_at = Column(DateTime, nullable=True)
    cancellation_reason = Column(String, nullable=True)
    cancellation_note = Column(Text, nullable=True)
    cancelled_at = Column(DateTime, nullable=True)
    archived_at = Column(DateTime, nullable=True)
    archived_by = Column(String, ForeignKey("users.id"), nullable=True)
    # Set when a customer comes back, and never cleared. "They left once" is
    # something an account manager needs to know.
    reactivated_at = Column(DateTime, nullable=True)

    created_at = Column(DateTime, server_default=func.now())

    # White label / branding
    # The CUSTOMER'S own display name. It does NOT replace the white-label
    # brand above it — that identity is resolved from `platform_id`. The
    # comment here used to name one brand as the thing this overrides, which
    # is how one brand's name ended up on another brand's settings page.
    brand_name = Column(String, nullable=True)            # customer display name
    brand_logo_url = Column(String, nullable=True)        # URL to org logo
    brand_color_primary = Column(String, nullable=True)   # hex e.g. "#2fb6ff"
    brand_color_accent = Column(String, nullable=True)    # hex e.g. "#1ef0a8"
    favicon_url = Column(String, nullable=True)           # URL to org favicon
    tagline = Column(String, nullable=True)               # short tagline shown in UI
    support_email = Column(String, nullable=True)         # support contact shown in app
    email_sender_name = Column(String, nullable=True)     # "From" name on outbound emails
    # THE DEFAULT WAS "funeral", AND THAT IS WHERE THE LEAK STARTED.
    #
    # Every code path that created an Organization without naming a business
    # type produced a row claiming to be a funeral home, and the three places
    # that read this column then handed that customer another vertical's lead
    # tiers, appointment types and AI vocabulary. The default is now the
    # neutral key from app/services/industry_templates.py; a funeral home says
    # so explicitly, like every other industry does.
    #
    # Existing rows are untouched: a column default applies to inserts only.
    industry = Column(String, default="generic")          # see industry_templates

    # The workspace's calendar: IANA name ("America/Chicago"). NULL = not set;
    # app/services/workspace_time.py resolves NULL to the advisors' shared
    # booking timezone, else the platform default. Never an abbreviation
    # ("CST" is not a timezone - it does not know about daylight saving).
    timezone = Column(String, nullable=True)

    # Org contact details — shown on public booking pages instead of hardcoded values
    org_address = Column(String, nullable=True)
    org_phone = Column(String, nullable=True)

    # ── how hard this customer is willing to chase one family ───────────────
    #
    # These were a module-level `MAX_CALL_ATTEMPTS = 3` in the orchestrator,
    # which meant a pilot could be blocked with no supported way to unblock it:
    # the constant counts call ROWS, so once a lead hit three there was no
    # remedy short of deleting call history or editing code and deploying.
    # That contradicts the standing rule that a customer must be operable
    # without a shell, a seed script or a developer.
    #
    # NULL means "not set here" and defers to the next level down; it never
    # means unlimited. The resolver clamps every level, so no value written
    # anywhere can produce an unbounded dial path.
    max_call_attempts = Column(Integer, nullable=True)        # LIVE conversations
    max_dial_attempts = Column(Integer, nullable=True)        # dials, incl. voicemail/no-answer
    redial_cooldown_minutes = Column(Integer, nullable=True)  # minimum gap between dials

    # Social media links — shown in post-appointment survey
    facebook_url = Column(String, nullable=True)
    google_review_url = Column(String, nullable=True)
    instagram_url = Column(String, nullable=True)
    linkedin_url = Column(String, nullable=True)

    # Industry-agnostic tier config — JSON array of tier definitions
    # e.g. [{"value": "pre_need", "label": "Pre-Need", "color": "blue"}, ...]
    tier_config = Column(Text, nullable=True)

    # Per-org appointment type options — JSON array of strings shown in the
    # "Appt type" dropdown on the lead detail page. When null the frontend
    # falls back to the built-in default list so existing orgs are unaffected.
    appointment_types = Column(Text, nullable=True)

    # Per-org product/service list for the Client Record "Products" tab —
    # JSON array of {key, label, icon}. NULL = inherit the industry template
    # (industry_templates.products_for_org), same contract as appointment_types.
    products = Column(Text, nullable=True)

    # Per-org feature flags (super admin only). JSON array of feature keys.
    # null = all features enabled (backward-compatible default).
    # [] = no optional features. ["campaigns", "reports", ...] = explicit allow-list.
    enabled_features = Column(Text, nullable=True)

    # GATE 1 OF ADMINISTRATIVE DELEGATION — and a DIFFERENT question from the
    # line above it, which is why it is a different column.
    #
    #   enabled_features        may this customer USE the service?
    #   delegated_capabilities  may this ORGANIZATION ADMINISTER the
    #                           infrastructure behind it?
    #
    # Restland has "sms" in enabled_features and nothing in this column: their
    # advisors send messages all day and nobody there can see the Twilio
    # account those messages go through. Keeping the two lists apart is what
    # makes that expressible - one merged list would mean enabling a feature
    # silently handed over its credentials.
    #
    # NULL and [] mean the same thing here: nothing delegated. That is the
    # opposite of enabled_features, where NULL means "legacy, keep everything",
    # and the asymmetry is deliberate - the safe reading of "God never said" is
    # NO for infrastructure and YES for a feature a working customer already
    # uses. Every existing customer therefore arrives at this gate closed.
    #
    # JSON array of keys from app/services/capabilities.py CAPABILITIES.
    delegated_capabilities = Column(Text, nullable=True)

    # WHICH REPAIRED OUTBOUND EMAIL PATHS THIS CUSTOMER MAY USE.
    #
    # A JSON list of app/services/send_source.py values, and it is deliberately
    # NOT `enabled_features`. That column's NULL means "legacy customer, keep
    # everything", which is the right failure for a screen and exactly the
    # wrong one for a sender: every organization that predates this column
    # would have had four dormant outbound paths switched on the moment one
    # was restored.
    #
    # `delegated_capabilities` above is the precedent that fits - NULL there
    # means God has never delegated anything and the safe reading of "never
    # said" is NO. Same shape, same reader, same fail-closed semantics.
    #
    # It is one half of the answer. app/services/outbound_email_gate.py holds
    # the deployment half, and a send needs both.
    outbound_email_sources = Column(Text, nullable=True)

    # What this org calls their non-admin users (e.g. "Agent", "Rep", "Advisor", "FSA").
    # Null = use industry default. Overrides the hardcoded "Advisor" label throughout the UI.
    member_label = Column(String(100), nullable=True)   # singular e.g. "Agent"
    members_label = Column(String(100), nullable=True)  # plural   e.g. "Agents"

    # Custom CRM pipeline stages — JSON array of {key, label, color}
    # Null = use industry default stages from INDUSTRY_STAGES map in crm_native_router.
    crm_stages = Column(Text, nullable=True)

    # Custom field schema for CRM contacts — JSON array of {key, label, type, options?}
    # type: "text" | "number" | "dropdown" | "date"
    crm_custom_fields = Column(Text, nullable=True)

    # The workflow screens this customer's own people recognise — JSON array of
    # view specs. See app/services/workspace_views.py for the shape.
    #
    # NULL and [] MEAN DIFFERENT THINGS. NULL is "nothing said about this
    # customer yet" and inherits the industry template's list, which is the
    # state every organization starts in. [] is a decision — this customer has
    # turned them all off — and is honoured as written. Same distinction as
    # enabled_features, for the same reason: a default is indistinguishable
    # from a choice to the person reading the screen.
    #
    # A view creates no table and can express nothing the lead and appointment
    # tables cannot already answer, so a screen only one customer wants costs
    # a row here rather than a page in the codebase.
    workspace_views = Column(Text, nullable=True)

    # Org-level email sender — overrides the global RESEND_API_KEY / EMAIL_FROM_ADDRESS
    # env vars so each brand sends from its own domain (e.g. support@bookaboost.live
    # for BookaBoost, support@evosyspro.live for EvoSys Pro).
    # resend_api_key is stored plaintext (it's an outbound API key, not a user secret).
    from_email = Column(String, nullable=True)       # e.g. "support@bookaboost.live"
    resend_api_key = Column(String, nullable=True)   # org-specific Resend API key

    # Where a REPLY goes, which is not the same question as where mail comes
    # FROM. The from-address must live on a domain verified with the sending
    # provider or nothing is delivered at all; a reply-to can be any mailbox a
    # human actually reads. Separating them lets a customer send from a
    # verified brand domain while replies land in their own inbox.
    reply_to_email = Column(String, nullable=True)

    # Optional second recipient on appointment/confirmation mail. Blank means
    # blank: nothing is copied anywhere unless an owner sets this, and there is
    # deliberately no default, because a hard-coded second recipient is how
    # someone's mail quietly reaches a mailbox they never chose.
    cc_email = Column(String, nullable=True)

    # Which calendar this organization's scheduling actually runs on.
    # "google" | "microsoft" | None.
    #
    # Before this column the answer was decided by the ORDER OF A TUPLE in
    # app/services/calendar_providers/__init__.py. An advisor connected to both
    # got Microsoft because Microsoft is written first, which is not a decision
    # anyone made about their business. When this is set it is obeyed, and a
    # provider that cannot be reached FAILS rather than quietly resolving to
    # the other one - a booking written to the wrong calendar is worse than a
    # booking that refuses to be written.
    calendar_provider = Column(String, nullable=True)

    # Social lead-capture webhook credentials. These columns already exist in the
    # database (added via auto_migrate.py) but were missing from this model, which
    # made every /webhooks/* endpoint fail with AttributeError before it ran.
    social_webhook_token     = Column(String, nullable=True)  # per-org URL token
    meta_page_access_token   = Column(String, nullable=True)  # Graph API lead fetch
    meta_webhook_verify_token = Column(String, nullable=True) # hub.verify_token
    meta_app_secret          = Column(String, nullable=True)  # HMAC signature check
    tiktok_webhook_secret    = Column(String, nullable=True)

    # ── CRM inbound: has this customer finished migrating off the bare UUID? ──
    #
    # POST /crm/inbound/{org_id} accepted the organization UUID as its entire
    # credential. That is being replaced by a real per-organization integration
    # key (IntegrationCredential, kind `crm_inbound`), but a customer's CRM may
    # be posting to the old URL RIGHT NOW and closing it without warning would
    # break a live integration silently - the CRM would keep succeeding locally
    # and simply stop delivering.
    #
    # So the two modes coexist, explicitly, per organization:
    #   False -> legacy accepted. Every legacy call is logged, audited and
    #            answered with a deprecation header. It is never treated as
    #            secure and never reported as secure.
    #   True  -> a valid credential is required. Nothing else gets in.
    #
    # THE TWO DEFAULTS DIFFER ON PURPOSE. The Python default is True, so every
    # organization created from now on is secure from its first day. The
    # server_default in auto_migrate is FALSE, so organizations that already
    # exist - the only ones that can possibly have a legacy integration - keep
    # working until an operator migrates them. There is no deadline here and no
    # automatic flip: closing legacy for a customer is a deliberate act by
    # someone who has checked that the customer's CRM is sending the key.
    crm_inbound_secure_required = Column(Boolean, nullable=False, default=True,
                                         server_default="0")

    # The organization's OWN Twilio account. These credentials — not an
    # advisor's — are what the whole tenant sends on, and what its A2P brand and
    # campaign below are registered against. An advisor row carries only the
    # number assigned to that person; it never needs a copy of this token.
    # See app/services/sms_service._resolve_twilio_creds for the resolution.
    #
    # org_twilio_phone_number is an OPTIONAL shared sender for teams who want
    # one number for the whole organization. Blank is a normal, supported state
    # and is not a gap: it simply means every send resolves through the
    # advisor's own assigned number. twilio_number_type ("toll_free" | "10dlc" |
    # "short_code") is informational, used in dashboards.
    org_twilio_account_sid        = Column(String, nullable=True)
    org_twilio_auth_token_encrypted = Column(String, nullable=True)  # encrypted at rest
    org_twilio_phone_number       = Column(String, nullable=True)   # e.g. "+18005550100"
    org_twilio_caller_id_name     = Column(String, nullable=True)   # the CUSTOMER's business name
    # "toll_free" | "10dlc" | "short_code" — informational, used in dashboards
    org_twilio_number_type        = Column(String, nullable=True, default="toll_free")

    # A2P 10DLC registration state — one brand and one campaign per customer
    # organization, under that organization's own Twilio account above.
    #
    # These columns are the reason app/routers/dlc_router.py guards every write
    # with `hasattr(org, ...)`. auto_migrate.COLUMNS_TO_ADD has created them in
    # the DATABASE since the 10DLC router was written — but they were never
    # declared on this model, so `hasattr` was False on every one of them:
    # every SID the registration flow obtained from Twilio was dropped on the
    # floor and GET /10dlc/status answered null forever. Declaring them here is
    # the whole fix; the columns are already there.
    #
    # Statuses are Twilio/TCR's own strings ("PENDING", "APPROVED",
    # "IN_PROGRESS", "FAILED"). Never display one as APPROVED that Twilio has
    # not returned as approved — an unregistered campaign that reads as
    # registered is how a customer's traffic gets carrier-filtered silently.
    twilio_messaging_service_sid  = Column(String, nullable=True)   # MG...
    twilio_a2p_brand_sid          = Column(String, nullable=True)   # BN...
    twilio_a2p_brand_status       = Column(String, nullable=True)
    twilio_a2p_campaign_sid       = Column(String, nullable=True)   # QE.../CM...
    twilio_a2p_campaign_status    = Column(String, nullable=True)
    twilio_a2p_campaign_use_case  = Column(String, nullable=True)   # e.g. "MIXED"
    twilio_a2p_registered_at      = Column(DateTime, nullable=True)

    # ── Stripe billing ────────────────────────────────────────────────────
    #
    # Mirrored from Stripe by the webhook. STRIPE IS THE PROCESSOR; THESE ARE A
    # CACHE OF WHAT IT TOLD US, not an independent source of truth. A webhook
    # is the only thing that writes them, because a browser redirect back from
    # Checkout is not proof of payment - the customer can close the tab, and
    # anyone can visit a success URL.
    #
    # `plan` (further up, original schema) remains the coarse tier string the
    # rest of the app reads. `billing_plan_key` is the SAME value resolved
    # against this brand's billing catalogue, kept separate so the legacy
    # column can keep its existing meaning while brand-scoped plans land.
    stripe_customer_id      = Column(String, nullable=True)
    # The SAME customer in Stripe LIVE mode (EvoSys Pro Sales checkout after the
    # Live cutover). Kept apart from the sandbox id above: a Stripe customer
    # exists in exactly one mode, and mixing them would send a Live checkout to
    # a sandbox customer that Live cannot see.
    stripe_live_customer_id = Column(String, nullable=True)
    stripe_subscription_id  = Column(String, nullable=True)
    stripe_plan_interval    = Column(String, nullable=True)  # 'month' | 'year'

    # ── WHICH RATE, NOT JUST HOW OFTEN ─────────────────────────────────────
    #
    # INTERVAL IS NOT COMMITMENT, and storing only the interval loses real
    # money on a screen. Starter sells at $500/mo on a committed term and
    # $597/mo month-to-month. BOTH are the MONTH interval — they differ in what
    # the customer promised, not in how often the card is charged. So
    # `stripe_plan_interval` alone cannot tell the two apart, and every reader
    # that priced a subscription from (plan, interval) silently fell through to
    # `price_cents_for`'s default: the TERM rate.
    #
    # That is exactly backwards. It hands a month-to-month customer the
    # discount they did not earn — in the REPORTING, not the charging. Stripe
    # billed $597 correctly; MRR read $500. A number that is wrong by precisely
    # the size of the term discount, on every month-to-month customer, is the
    # kind of error that survives for years because it looks plausible.
    #
    # Written by the webhook from the Stripe PRICE the subscription is actually
    # on, via billing_catalog.commitment_for_price_id — never inferred from
    # what was quoted, because a quote is an intention and the price is a fact.
    # NULL means a subscription that predates this column, or one whose price
    # is not in the brand's catalogue; readers treat NULL as "unknown" and fall
    # back to the previous behaviour rather than guessing.
    billing_commitment      = Column(String, nullable=True)  # BillingCommitment.ALL

    billing_status          = Column(String, nullable=True)  # 'active' | 'past_due' | 'canceled' | 'trialing'

    billing_plan_key            = Column(String, nullable=True)
    billing_current_period_end  = Column(DateTime, nullable=True)
    billing_cancel_at_period_end = Column(Boolean, default=False, nullable=True)

    # A DOWNGRADE THAT HAS NOT HAPPENED YET.
    #
    # The decided policy is that a downgrade takes effect at the END of the
    # period the customer already paid for, with no credit or refund - they
    # keep the tier they bought until it runs out. So between the request and
    # the period boundary there are two true answers to "what plan is this
    # organization on": the one they are entitled to now, and the one they will
    # drop to. Entitlements read `billing_plan_key`; the Billing screen shows
    # both. Collapsing them into one column would either take away access
    # somebody paid for, or hide a change they already made.
    billing_pending_plan_key    = Column(String, nullable=True)

    # ── AND WHICH RATE THE PENDING CHANGE LANDS ON ────────────────────────
    #
    # A TIER KEY ALONE CANNOT DESCRIBE A SCHEDULED CHANGE, because a change
    # can move the commitment without moving the tier: Growth committed-term
    # to Growth month-to-month is a real, scheduled, price-changing move whose
    # `billing_pending_plan_key` is "growth" — exactly what the customer is
    # already on.
    #
    # That collision had teeth. `apply_subscription` clears the pending markers
    # when the subscription arrives on the pending plan, which is how a landed
    # change stops being pending. With only the tier to compare, the VERY NEXT
    # subscription.updated cleared them — so this platform forgot a downgrade
    # that Stripe still had scheduled, and nothing would have said so until the
    # customer's rate changed on its own.
    #
    # NULL means a pending change that predates this column, or one where only
    # the tier moves. Readers compare it only when it is set.
    billing_pending_commitment  = Column(String, nullable=True)

    # WHEN the pending change actually takes effect, and the Stripe object that
    # will perform it.
    #
    # A downgrade is scheduled, not applied. Stripe performs it with a
    # Subscription Schedule whose second phase begins at the current period
    # end; `stripe_schedule_id` is that schedule, kept so a repeated downgrade
    # request UPDATES the existing one instead of creating a second contradictory
    # schedule, and so an upgrade can release it.
    #
    # `billing_pending_effective_at` is what the Billing screen shows the
    # customer ("Growth until 14 March, then Starter") and what entitlements
    # use to know the higher tier is still theirs.
    billing_pending_effective_at = Column(DateTime, nullable=True)
    stripe_schedule_id           = Column(String, nullable=True)

    billing_trial_end           = Column(DateTime, nullable=True)

    # ── Payment method, as a RECOGNISABLE SUMMARY and nothing more ────────
    #
    # A brand, four digits and an expiry. That is what a customer needs to
    # answer "which card is this billing?" and it is the most this platform
    # will ever hold: no card number, no CVC, no token that could charge
    # anything. The instrument itself lives at Stripe and is managed through
    # the Portal, which is also the only place it can be changed.
    #
    # Mirrored from what Stripe volunteers on a paid invoice. When Stripe
    # sends nothing, these stay NULL and the screen says the card is managed
    # in the Portal - it never guesses at a brand or invents four digits.
    billing_card_brand          = Column(String, nullable=True)   # "visa"
    billing_card_last4          = Column(String, nullable=True)   # "4242"
    billing_card_exp_month      = Column(Integer, nullable=True)
    billing_card_exp_year       = Column(Integer, nullable=True)

    platform = relationship("Platform", back_populates="organizations")
    # `foreign_keys` IS REQUIRED HERE, NOT DECORATIVE. There are now three
    # foreign keys between `organizations` and `users`: this one
    # (users.organization_id, "who belongs to this customer") and two on the
    # organization itself recording WHO ACTED — cancellation_requested_by and
    # archived_by. With more than one path between the tables SQLAlchemy cannot
    # guess which defines membership, and refuses to configure the mapper at
    # all, which takes down every model in the process rather than just this
    # relationship. Naming the column keeps "who belongs here" unambiguous.
    users = relationship("User", back_populates="organization",
                         foreign_keys="User.organization_id")
    leads = relationship("Lead", back_populates="organization")
    contact_registry_entries = relationship("ContactRegistry", back_populates="organization")


# ---------------------------------------------------------------------------
# User - an individual advisor. Each user has their own Twilio config so
# Mike isn't paying for anyone else's SMS usage.
# ---------------------------------------------------------------------------
class User(Base):
    __tablename__ = "users"

    id = Column(String, primary_key=True, default=gen_uuid)

    # NULLABLE as of Aug 25 2026 — approved architectural change.
    #
    # The old schema assumed every human belongs to a customer organization.
    # That is no longer true: brand-sales staff sell the product and never use a
    # customer tenant, and some global/god users have no tenant either.
    #
    #   organization_id SET   → customer-tenant user
    #   organization_id NULL  → non-tenant user; access comes from `memberships`
    #
    # A NULL here is NOT "unknown org" — it is a positive assertion that this
    # person has no customer tenancy. Never backfill it to make a query simpler,
    # and never let a write path default it. Tenant writes are gated by
    # app/services/lead_scope.py and Membership; see claude/SALES_WORKSPACE_ARCHITECTURE.md.
    organization_id = Column(String, ForeignKey("organizations.id"), nullable=True)
    email = Column(String, unique=True, nullable=False)
    password_hash = Column(String, nullable=False)
    must_change_password = Column(Boolean, default=True)
    full_name = Column(String, nullable=False)
    # Roles (ascending privilege):
    #   advisor      — sees only their own leads
    #   org_admin    — sees all leads/users in their org
    #   super_admin  — sees all orgs in their platform (scoped by platform_id)
    #   god_admin    — sees everything across all platforms (AdvisorFlow owner)
    role = Column(String, default="advisor")

    # For super_admin: which platform they administer. Null = not yet assigned.
    # god_admin ignores this — they bypass all scoping.
    platform_id = Column(String, ForeignKey("platforms.id", ondelete="SET NULL"), nullable=True)
    is_active = Column(Boolean, default=True)

    # Twilio config - each advisor brings their own account/number
    twilio_account_sid = Column(String, nullable=True)
    twilio_auth_token_encrypted = Column(String, nullable=True)  # encrypted at rest
    twilio_phone_number = Column(String, nullable=True)
    twilio_caller_id_name = Column(String, nullable=True)  # e.g. "Restland Cemetery"

    # Google Calendar OAuth - per-advisor, so bookings land on the right calendar
    google_oauth_refresh_token_encrypted = Column(String, nullable=True)
    google_calendar_id = Column(String, nullable=True)  # usually "primary" or a specific calendar ID
    google_calendar_connected = Column(Boolean, default=False)

    # Microsoft 365 OAuth - EMAIL ONLY, deliberately separate from Google
    # Calendar above. Per Mike's explicit instruction: the calendar stays
    # Google, but real outgoing email should send AS the advisor's real
    # Restland Outlook/Microsoft 365 address, not a generic SendGrid
    # sender. Both connections coexist independently per advisor - one
    # isn't a replacement for the other.
    microsoft_oauth_refresh_token_encrypted = Column(String, nullable=True)
    microsoft_email_address = Column(String, nullable=True)  # the real Outlook address mail gets sent FROM
    microsoft_365_connected = Column(Boolean, default=False)

    # Personal booking page — advisor's shareable booking URL (Calendly, Google, or BookaBoost)
    booking_page_url = Column(String, nullable=True)

    # Social media links — shown in post-appointment survey and outreach
    facebook_url = Column(String, nullable=True)
    google_review_url = Column(String, nullable=True)
    instagram_url = Column(String, nullable=True)
    linkedin_url = Column(String, nullable=True)

    # Notification preferences
    notification_email = Column(String, nullable=True)  # where HOT reply alerts go
    notify_on_hot_reply = Column(Boolean, default=True)

    # Auto-send phase — controls inbound-reply AI auto-draft behavior
    # "off"       (default) — feature disabled, normal inbox only
    # "candidate" — eligible inbound replies go to /auto-send review queue
    # "auto"      — eligible simple replies sent immediately, no human review
    auto_send_phase = Column(String, default="off")

    # Profile photo — stored as base64 data URL (e.g. "data:image/jpeg;base64,...")
    # so it's self-contained with no external storage dependency.
    # DEFERRED (audit #650, 2026-11-15): production photos run up to 2.48 MB
    # per row (11 MB across 10 users). get_current_user loads the User on every
    # authenticated request, so without this each API call from one of those
    # accounts read the whole photo. It now loads only when a screen reads it
    # (settings/profile, admin user list) - same request session, same value.
    profile_photo_url = deferred(Column(Text, nullable=True))

    # Personal contact info (NOT Twilio) — used for directory/profile display
    phone = Column(String, nullable=True)       # e.g. "+14155551234"
    job_title = Column(String, nullable=True)   # e.g. "Senior Advisor"

    # Booking / scheduling settings — advisor configures their own calendar availability
    appt_duration_minutes = Column(Integer, default=30, nullable=True)          # length of each appointment slot
    buffer_minutes = Column(Integer, default=0, nullable=True)                  # gap between back-to-back bookings
    max_bookings_per_day = Column(Integer, default=8, nullable=True)            # cap on same-day bookings
    available_start_time = Column(String, default="09:00", nullable=True)       # daily open time, HH:MM 24h
    available_end_time = Column(String, default="17:00", nullable=True)         # daily close time, HH:MM 24h
    available_days = Column(String, default="0,1,2,3,4", nullable=True)         # comma-sep weekday indices 0=Mon
    booking_timezone = Column(String, default="America/Chicago", nullable=True) # IANA tz for the advisor

    # This advisor's own calendar system of record, overriding their
    # organization's. "google" | "microsoft" | None (inherit the org).
    # Same fail-closed contract as Organization.calendar_provider.
    calendar_provider = Column(String, nullable=True)
    booking_confirmation_message = Column(Text, nullable=True)                  # custom message shown after booking

    # Brute-force / credential-stuffing protection.
    # Incremented on each failed password attempt; reset to 0 on success.
    # When failed_login_attempts reaches LOGIN_LOCKOUT_THRESHOLD (10),
    # lockout_until is set to now + 15 minutes and login is rejected until
    # the timestamp passes. is_active is deliberately NOT modified so an
    # attacker cannot permanently lock out an account with a handful of guesses.
    failed_login_attempts = Column(Integer, default=0, nullable=False)
    lockout_until = Column(DateTime, nullable=True)

    # Single-session enforcement.
    # On every login a new UUID is generated and stored here AND embedded as
    # the JWT's `jti` claim.  get_current_user rejects any token whose jti
    # doesn't match this column, so logging in elsewhere invalidates all
    # previous sessions.  Deactivating or force-logging-out a user clears
    # this value, which makes every outstanding token immediately invalid.
    session_token = Column(String, nullable=True)

    created_at = Column(DateTime, server_default=func.now())
    last_login_at = Column(DateTime, nullable=True)

    # The other half of the pair above — same reason, same column named.
    organization = relationship("Organization", back_populates="users",
                                foreign_keys="User.organization_id")
    leads_owned = relationship("Lead", back_populates="assigned_to")
    messages_sent = relationship("Message", back_populates="sender")


# ---------------------------------------------------------------------------
# ContactRegistry - the org-wide dedup ledger.
# Dedup key = normalized_phone + normalized_last_name.
# This is intentionally lightweight: we are NOT hosting full lead data here,
# just enough to detect "has anyone already contacted this person."
# ---------------------------------------------------------------------------
class ContactRegistry(Base):
    __tablename__ = "contact_registry"

    id = Column(String, primary_key=True, default=gen_uuid)
    organization_id = Column(String, ForeignKey("organizations.id"), nullable=False)
    normalized_phone = Column(String, nullable=False)  # E.164, digits only
    normalized_last_name = Column(String, nullable=False)  # lowercased, stripped
    first_seen_lead_id = Column(String, ForeignKey("leads.id"), nullable=True, index=True)
    owning_user_id = Column(String, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, server_default=func.now())

    organization = relationship("Organization", back_populates="contact_registry_entries")

    __table_args__ = (
        UniqueConstraint("organization_id", "normalized_phone", "normalized_last_name",
                          name="uq_contact_dedup_key"),
        Index("ix_contact_registry_lookup", "organization_id", "normalized_phone", "normalized_last_name"),
    )


# ---------------------------------------------------------------------------
# Lead - an individual contact/prospect record, scoped to one org and
# assigned to one advisor (the advisor who imported it / owns the relationship).
# ---------------------------------------------------------------------------
class Lead(Base):
    __tablename__ = "leads"

    id = Column(String, primary_key=True, default=gen_uuid)
    organization_id = Column(String, ForeignKey("organizations.id"), nullable=False)
    assigned_to_id = Column(String, ForeignKey("users.id"), nullable=True)

    first_name = Column(String, nullable=True)
    last_name = Column(String, nullable=True)
    phone = Column(String, nullable=True)  # E.164 normalized
    phone_raw = Column(String, nullable=True)  # original as imported
    email = Column(String, nullable=True)

    # ── the number they asked us to use, which is not the number we dialled ──
    #
    # A family on the phone often gives a different callback number than the
    # one in the file - a mobile instead of a landline, a spouse's phone. That
    # is new information about THIS family, not evidence of a different one.
    #
    # Before this existed, the booking bridge matched the spoken number against
    # every lead in the tenant and attached the appointment to whichever record
    # happened to carry it. A real appointment landed on a second Mike Simmons
    # row that had no email address, so no confirmation could be sent, and that
    # family's history was split across two records that neither of them owned
    # entirely. Storing it here keeps one family, one record.
    #
    # `phone` is NOT touched. It is the number the campaign dialled and the key
    # every prior message, suppression check and call attempt is reconciled
    # against; changing it silently from something a caller said out loud - and
    # a transcript heard - is how a lead's identity drifts. Promoting a callback
    # to primary is an explicit edit through PATCH /leads/{id}.
    callback_phone = Column(String, nullable=True)          # normalized, same format as `phone`
    callback_phone_source = Column(String, nullable=True)   # e.g. "voice:booking"
    callback_phone_at = Column(DateTime, nullable=True)

    tier = Column(String, nullable=True)  # pre_need, at_need, imminent, contract_sold, email_only, etc
    engagement_temperature = Column(SAEnum(EngagementTemperature), default=EngagementTemperature.UNKNOWN)
    message_track = Column(String, nullable=True)  # which offer/template track applies
    contact_channel = Column(String, default="sms")  # "sms" or "email_only" - drives queue routing
    # Twilio Lookup line type of `phone` (mobile / landline / voip / unknown / invalid),
    # the 10 digits it was checked for, and when. See app/services/programs/line_check.py.
    phone_line_type = Column(String, nullable=True)
    phone_line_number = Column(String, nullable=True)
    phone_line_checked_at = Column(DateTime, nullable=True)
    status = Column(String, default="new")  # new, sent, replied, hot, booked, dnc, etc
    source_year = Column(Integer, nullable=True)  # e.g. 2012, 2013 (which cohort batch)
    source_file = Column(String, nullable=True)  # original upload filename for traceability
    # WHERE THIS LEAD CAME FROM, for arrivals that are not a file.
    #
    # P0 DEFECT THIS FIXES. Four ingestion paths - social_webhooks_router,
    # fiber_intake_router, fiber_leads_router and lead_scraper_router - have
    # all been passing `source=` to Lead() against a column that did not
    # exist. SQLAlchemy's declarative constructor rejects unknown keyword
    # arguments, so EVERY social lead-gen webhook, every public fiber intake
    # submission, every field capture and every scraper import raised
    # TypeError at the moment of creating the lead. None of those four paths
    # had a single test, which is exactly why it survived: the suite was green
    # and the feature was dead.
    #
    # `source_file` was not reused for them. It means "the spreadsheet this
    # row came out of", and writing "facebook" into it would corrupt the one
    # column import traceability depends on.
    source = Column(String, nullable=True)  # "facebook" | "fiber_intake" | ...

    # WHICH FORM ON THAT SOURCE. `source` answers "where did this arrival come
    # from" at the level of a channel or a website - "EvoSys Pro Website". It
    # does not say WHICH form, and on a marketing site that difference is the
    # whole meaning of the record: a demo request is sales intent, an SMS
    # opt-in is a consent event that must not be treated as sales intent, and a
    # waitlist signup is neither. Collapsing the three into one string loses
    # the only fact that tells a seller what to do next.
    #
    # `source_category` was not reused for this. It is a CLASSIFICATION -
    # purchased, organic, referral, database - that qualification.py and the
    # audience builders match on, and writing "Request Demo" into it would
    # silently change which audiences a lead falls into.
    source_detail = Column(String, nullable=True)  # "Request Demo" | "SMS Opt-In" | ...

    # CRM history carried over from import - feeds the AI lead-quality analysis
    # Mike requested (last action taken + last contact date + original status
    # reason) so the AI can judge what kind of lead this really is, not just
    # rely on the Lead Type field alone.
    last_action_raw = Column(String, nullable=True)  # e.g. "Called: LM/No Answer"
    last_contact_date = Column(DateTime, nullable=True)
    status_reason_raw = Column(String, nullable=True)  # e.g. "Contract Sold", "Attempting Contact"
    ai_lead_quality_note = Column(Text, nullable=True)  # populated by AI analysis pass, Phase 2

    # ── duplicate handling ──────────────────────────────────────────────
    #
    # A DUPLICATE IS A DATA-QUALITY CONDITION. IT IS NOT A DNC.
    #
    # The importer used to set `status = "dnc"` alongside this flag. Those are
    # two different facts: DNC means a human asked not to be contacted, or a
    # STOP arrived, or an admin suppressed the number - a legal and ethical
    # state. Duplicate means "we may already hold this person under another
    # row". Conflating them put leads into the do-not-contact population for a
    # bookkeeping reason, where they were invisible to every send path and
    # impossible to get back out: the only endpoint that touched the flag
    # deleted the row.
    #
    # The three columns below exist so a flag can be explained and undone.
    # Without them a flagged lead said only "duplicate" - not of what, not on
    # which field - and `duplicate_of_lead_id` was left NULL by the in-file
    # dedup path, so even the parent was unknowable.
    is_duplicate = Column(Boolean, default=False)  # true if matched existing registry entry
    # WHY it matched: "registry_exact" (phone+last name), "registry_placeholder"
    # (phone-only, against a historical sent-log entry), "same_file_phone",
    # "same_file_email", "existing_email".
    duplicate_reason      = Column(String, nullable=True)
    duplicate_match_field = Column(String, nullable=True)  # "phone+last_name" | "email+last_name" | "phone"
    duplicate_match_value = Column(String, nullable=True)  # the value that actually matched
    # Set when a human says "keep these separate". The flag stays resolved and
    # the pair is not re-flagged unless the identifying data materially changes.
    duplicate_resolved_at = Column(DateTime, nullable=True)
    duplicate_resolved_by = Column(String, nullable=True)  # user id

    # ── Capacity hold ─────────────────────────────────────────────────────
    #
    # An inbound prospect that arrived while the customer was at their plan's
    # lead ceiling. THE LEAD IS KEPT. Refusing it would mean a real family who
    # filled in a form is thrown away because of a billing number, which is
    # not a decision a lead platform gets to make on the customer's behalf.
    #
    # Shaped like `is_duplicate` and for the same reason: a flag BESIDE
    # `status`, never a value inside it. `status` says what the lead is;
    # this says whether the plan can currently act on it. Overwriting status
    # would destroy the former and break every `status == "new"` filter.
    #
    # While held the lead is excluded from SMS, email, voice, cadence
    # enrollment, cadence steps, AI conversations and auto-send - by a direct
    # check at each of those sites, exactly as `dnc` and `is_duplicate` are
    # enforced, because this codebase has no single send chokepoint.
    #
    # It also does NOT count toward plan usage while held, so the ceiling
    # stays meaningful and "used" stays truthful about what is consuming it.
    capacity_state        = Column(String, nullable=True)   # None | "over_capacity"
    capacity_held_at      = Column(DateTime, nullable=True)
    capacity_hold_reason  = Column(String, nullable=True)   # e.g. "max_leads"
    capacity_released_at  = Column(DateTime, nullable=True)
    duplicate_of_lead_id = Column(String, ForeignKey("leads.id"), nullable=True, index=True)

    # Physical address — collected at import or via lead edit
    street_address = Column(String, nullable=True)
    city = Column(String, nullable=True)
    state = Column(String, nullable=True)
    zip_code = Column(String, nullable=True)

    # Relationship context — the PRIMARY AI guardrail for every message this lead receives.
    # "cold_lead"          — never heard of us, no prior relationship
    # "warm_lead"          — showed interest, responded before, or is a referral
    # "previous_prospect"  — was in the pipeline before but didn't close
    # "existing_customer"  — currently active customer (upsell / cross-sell context)
    # "past_customer"      — was a customer, relationship lapsed
    # "re_engagement"      — was contacted before (by us), went cold, trying again
    relationship_type = Column(String, default="cold_lead", nullable=True)

    # Extra import columns — any CSV columns not in the standard field map are
    # stored here as a JSON object so AI and UI can use them without schema changes.
    custom_fields = Column(Text, nullable=True)

    # Import batch metadata
    import_list_name = Column(String, nullable=True)  # user-supplied label, e.g. "2024 Purchased List"
    imported_by_name = Column(String, nullable=True)  # full name of the user who ran the import
    source_category = Column(String, nullable=True)   # purchased, organic, referral, database, etc.

    # UNIVERSAL INTAKE PROVENANCE. Nullable, no default, no backfill: a lead
    # created by any other path leaves both NULL and means exactly what it
    # always meant. Written only when the universal importer activates an
    # org contact as a real opportunity (app/services/intake/commit.py).
    org_contact_id = Column(String, nullable=True, index=True)
    import_batch_id = Column(String, nullable=True, index=True)

    # Manual flag — set by any advisor when auto-detection misses a bad contact
    # Values: null (clean), "bad_email" (hide from email/campaign but allow SMS),
    #         "remove_all" (hide from all outreach lists everywhere)
    manual_flag = Column(String, nullable=True)
    manual_flag_reason = Column(String, nullable=True)  # optional note from the advisor

    # Post-appointment case management — "open" until the appointment outcome is resolved
    # Values: open, pending_outcome, sold, lost, follow_up, closed
    case_status = Column(String, default="open", nullable=True)

    # ---- SALES PIPELINE TRUTH (2026-10-01, additive, all nullable) -------
    # stage_entered_at: when `tier` (the configurable pipeline stage) last
    #   changed. Recorded from the day this column shipped forward by the
    #   attribute listener in app/services/pipeline_stage.py; older leads are
    #   NULL and the board says "since <created>" for them, never a guess.
    # pipeline_lost_at / pipeline_lost_reason: set when a person marks the
    #   lead lost on the board (reason required); cleared on reopen.
    # enrolled_at: set by POST /rate-requests/{id}/enroll. Customers enrolled
    #   before it existed stay NULL ("date not recorded").
    stage_entered_at = Column(DateTime, nullable=True)
    pipeline_lost_at = Column(DateTime, nullable=True)
    pipeline_lost_reason = Column(String, nullable=True)
    enrolled_at = Column(DateTime, nullable=True)

    # ---- INTERNAL TEST RECORD --------------------------------------------
    # True = a staff member or QA fixture, NOT a real prospect.
    #
    # Exists because internal testers end up in production lead tables. A real
    # example: the EvoSys Pro Sales Manager sat in a funeral home's pre-need
    # queue with SMS enabled — one "start cadence for all eligible leads" away
    # from receiving automated funeral nurture messages.
    #
    # A lead with is_test = True MUST be excluded from:
    #   bulk cadence enrolment · campaigns · production SMS and email ·
    #   automated outreach · any reporting meant to reflect real performance
    #
    # Enforce via is_outreach_eligible() in app/services/test_records.py rather
    # than re-deriving the rule at each call site.
    is_test = Column(Boolean, default=False, nullable=False)
    test_note = Column(String, nullable=True)   # why it is flagged, and by whom

    # Denormalized timestamp of most recent outbound message (SMS or email).
    # Updated by sms_service.send_sms() and email_router send endpoints.
    # Used for "sent today" badge on Leads list.
    last_messaged_at = Column(DateTime, nullable=True)

    # ---- SMS consent of record (A2P 10DLC / TCPA) -------------------------
    # Do NOT send marketing SMS to a lead without sms_consent = True.
    # sms_consent_text stores the EXACT wording the person agreed to, because
    # in a carrier or TCPA dispute the wording is the evidence.
    # sms_consent_source records where it came from (web form, verbal, import).
    sms_consent           = Column(Boolean, default=False)
    sms_consent_timestamp = Column(DateTime, nullable=True)
    sms_consent_ip        = Column(String, nullable=True)
    sms_consent_text      = Column(Text, nullable=True)
    sms_consent_source    = Column(String, nullable=True)

    # ---- CHANNEL PERMISSION OF RECORD (from the source system) ------------
    #
    # TRI-STATE, AND THE THIRD STATE MATTERS: True = allowed, False = DENIED,
    # NULL = the source never said. NULL IS NOT PERMISSION. Every send path
    # must treat False as a hard stop and must not read NULL as a yes.
    #
    # These exist because the importer had exactly one permission field -
    # allow_calls - and no mapping at all for email, bulk email or SMS. Every
    # import the platform ever ran silently discarded those opt-outs while
    # reporting success. A CRM export that carries "Do Not Allow" on 5,612
    # email addresses landed 5,612 emailable leads.
    #
    # FOUR PERMISSIONS, NOT ONE. Bulk email is a separate fact from email: an
    # advisor writing to one family is not a campaign, and a person who opted
    # out of marketing has not refused correspondence. Interpretation lives in
    # app/services/permission_values.py and nowhere else.
    #
    # These are written by import and by an explicit human edit. They are
    # merged with more_restrictive() and can never be weakened by a later file.
    allow_email       = Column(Boolean, nullable=True)
    allow_bulk_email  = Column(Boolean, nullable=True)
    allow_sms         = Column(Boolean, nullable=True)
    allow_voice       = Column(Boolean, nullable=True)
    # An imported permission cell the platform could not interpret. Ambiguity is
    # surfaced for a human, never resolved into consent.
    permission_review = Column(Boolean, default=False, nullable=True)
    permission_source = Column(String, nullable=True)   # e.g. "import:<file>"
    # The raw cells the states above were derived from, kept verbatim so a
    # decision can be audited against the source rather than trusted.
    permission_raw    = Column(Text, nullable=True)     # JSON

    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())

    organization = relationship("Organization", back_populates="leads")
    assigned_to = relationship("User", back_populates="leads_owned")
    messages = relationship("Message", back_populates="lead", passive_deletes=True)
    replies = relationship("Reply", back_populates="lead", passive_deletes=True)
    cadence_state = relationship("CadenceState", back_populates="lead", uselist=False, passive_deletes=True)
    email_messages = relationship("EmailMessage", back_populates="lead", passive_deletes=True)
    outcomes = relationship("LeadOutcome", back_populates="lead", passive_deletes=True)

    __table_args__ = (
        Index("ix_leads_org_phone", "organization_id", "phone"),
        Index("ix_leads_org_status", "organization_id", "status"),
        # Advisor's own lead view — most common non-admin query
        Index("ix_leads_org_advisor", "organization_id", "assigned_to_id"),
        # Import batch management (list + delete by source_file)
        Index("ix_leads_org_source_file", "organization_id", "source_file"),
        # Cadence job queries for active / due leads
        Index("ix_leads_org_channel_status", "organization_id", "contact_channel", "status"),
    )


# ---------------------------------------------------------------------------
# Message - outbound SMS log
# ---------------------------------------------------------------------------
class Message(Base):
    __tablename__ = "messages"

    id = Column(String, primary_key=True, default=gen_uuid)
    lead_id = Column(String, ForeignKey("leads.id", ondelete="CASCADE"), nullable=False)
    sender_id = Column(String, ForeignKey("users.id"), nullable=False)

    body = Column(Text, nullable=False)
    twilio_sid = Column(String, nullable=True)  # Twilio's message SID for tracking
    twilio_status = Column(String, nullable=True)  # queued, sent, delivered, failed
    booking_link_id = Column(String, ForeignKey("booking_links.id", ondelete="SET NULL"), nullable=True)

    # Twilio delivery receipt — updated by the /sms/status-callback webhook
    # Values: pending (default), sent, delivered, failed, undelivered
    delivery_status = Column(String, default="pending", nullable=True)
    delivery_status_at = Column(DateTime, nullable=True)  # when Twilio last updated this

    # ── ATTRIBUTION. WHO ACTUALLY PRESSED SEND, AND WHY THE SEND HAPPENED ──
    #
    # sender_id above is NOT the actor. Every human path sets it from
    # compose_router.acting_advisor, i.e. the lead's ASSIGNED advisor, so the
    # message signs as the advisor the family deals with and a booking link
    # points at that advisor's calendar. That is deliberate and stays.
    #
    # The consequence was that nothing anywhere recorded who pressed the
    # button. An org_admin sending on a colleague's lead left a row naming the
    # colleague, and there was no second column to say otherwise.
    #
    # sent_by_user_id is that second column. NULL is meaningful and common: a
    # cron, a webhook and a background loop have no authenticated human in
    # them, and rows written before this column existed have no evidence of
    # one. Nothing backfills it - inferring an actor would be manufacturing
    # data. send_source says WHY the send happened; the vocabulary is defined
    # once in app/services/send_source.py and nowhere else.
    # A PLAIN STRING, NOT A ForeignKey, AND THAT IS DELIBERATE.
    #
    # Two reasons, and either one alone would be sufficient.
    #
    # It matches what production actually gets. auto_migrate adds this as
    # ("messages", "sent_by_user_id", "VARCHAR") - a bare column with no
    # constraint - which is how every column added to a live table in this
    # codebase is added, email_messages.sender_id included. Declaring a
    # ForeignKey here would describe a constraint the database does not have.
    #
    # And a second users -> messages foreign key makes the join between those
    # two tables ambiguous: SQLAlchemy can no longer infer the condition for
    # the existing Message.sender / User.messages_sent relationship, and every
    # one of them would need an explicit foreign_keys=. Paying that to declare
    # a constraint production will not have is the wrong trade.
    # app/models/ai_operations_models.py made the same call for the same
    # reason and says so.
    sent_by_user_id = Column(String, nullable=True, index=True)
    send_source = Column(String, nullable=True)

    # The five-state outcome vocabulary — see app/services/message_state.py.
    # blocked | queued | sent | delivered | failed. `delivery_status` above
    # stays raw Twilio for the existing activity feed; this column is the one
    # any human-facing surface reads, so a message that never reached the
    # carrier can never render as sent.
    send_state = Column(String, nullable=True)
    # Twilio's ErrorCode / ErrorMessage from the delivery receipt. Without
    # these, an undelivered message gave no reason at all — the operator had
    # to open the Twilio console to learn why a family never got their text.
    error_code = Column(String, nullable=True)
    error_message = Column(String, nullable=True)

    sent_at = Column(DateTime, server_default=func.now())

    lead = relationship("Lead", back_populates="messages")
    sender = relationship("User", back_populates="messages_sent")


# ---------------------------------------------------------------------------
# Reply - inbound SMS log
# ---------------------------------------------------------------------------
class Reply(Base):
    __tablename__ = "replies"

    id = Column(String, primary_key=True, default=gen_uuid)
    lead_id = Column(String, ForeignKey("leads.id", ondelete="CASCADE"), nullable=False)

    body = Column(Text, nullable=False)
    source = Column(String, default="sms")  # sms | email
    twilio_sid = Column(String, nullable=True)
    is_hot = Column(Boolean, default=False)
    hot_reason = Column(String, nullable=True)
    classification = Column(SAEnum(ReplyClassification), nullable=True, default=ReplyClassification.NEUTRAL)
    classification_confidence = Column(String, nullable=True)
    classification_reasoning = Column(Text, nullable=True)

    received_at = Column(DateTime, server_default=func.now())
    reviewed_at = Column(DateTime, nullable=True)
    # RFC 5322 Message-ID of an inbound email. Both email readers (and two
    # overlapping poller runs) can see the same message; a partial UNIQUE index
    # on (lead_id, source_message_id) makes the second insert fail instead of
    # creating a second Reply and a second AI answer. NULL for SMS/manual.
    source_message_id = Column(String, nullable=True)

    __table_args__ = (
        Index("uq_replies_twilio_sid", "twilio_sid", unique=True,
              postgresql_where=text("twilio_sid IS NOT NULL"),
              sqlite_where=text("twilio_sid IS NOT NULL")),
        Index("uq_replies_lead_source_message", "lead_id", "source_message_id", unique=True,
              postgresql_where=text("source_message_id IS NOT NULL"),
              sqlite_where=text("source_message_id IS NOT NULL")),
    )

    lead = relationship("Lead", back_populates="replies")


# ---------------------------------------------------------------------------
# BookingLink - stateless token booking system
# (mirrors the existing advisorflow-booking.vercel.app backend)
# ---------------------------------------------------------------------------
class BookingLink(Base):
    __tablename__ = "booking_links"

    id = Column(String, primary_key=True, default=gen_uuid)
    token = Column(String, unique=True, nullable=False, default=gen_uuid)
    lead_id = Column(String, ForeignKey("leads.id", ondelete="CASCADE"), nullable=False)
    user_id = Column(String, ForeignKey("users.id"), nullable=False)
    # 5-character code for the location link: https://<location>.<domain>/<code>
    short_code = Column(String, nullable=True, index=True)

    status = Column(String, default="pending")  # pending, booked, confirmed, expired, cancelled
    booked_time = Column(DateTime, nullable=True)
    calendar_event_id = Column(String, nullable=True)

    created_at = Column(DateTime, server_default=func.now())
    expires_at = Column(DateTime, nullable=True)
    review_request_sent_at = Column(DateTime, nullable=True)  # set by review_request_cron

    # What the appointment IS. These used to live inside the token itself: the
    # token was base64(json({lead, appt_type, duration, expires})) plus a
    # signature, which made it 379 characters. In an SMS that pushed a normal
    # message to 602 characters / 4 segments, and carriers filtered it -
    # Twilio error 30007, "message content flagged as going against carrier
    # guidelines", on every multi-segment send from the 10DLC number.
    #
    # The payload belongs in the row the token already keys. Every lookup in
    # the codebase is `BookingLink.token == token`, and lead and advisor were
    # always read from this row, never from the token - so the token never
    # needed to carry anything but identity.
    appt_label    = Column(String, nullable=True)   # e.g. "Pre-Need Planning Consultation"
    appt_duration = Column(Integer, nullable=True)  # minutes
    # Issue #507: where a program visit happens - "office" or "home" - and
    # the family's address when it is at their home.
    meeting_type  = Column(String, nullable=True)
    visit_address = Column(Text, nullable=True)
    # Issue #507 appointment follow-through: attendance and changes, recorded
    # by staff (completed | no_show live in `status`).
    completed_at  = Column(DateTime, nullable=True)   # when the visit actually ended (UTC)
    attendance_recorded_at = Column(DateTime, nullable=True)
    attendance_recorded_by = Column(String, nullable=True)
    cancelled_at  = Column(DateTime, nullable=True)
    rescheduled_at = Column(DateTime, nullable=True)

    # Appointment reminder tracking — set by appointment_reminder_cron.py
    confirmation_sent   = Column(Boolean, default=False)  # immediate lead confirmation on booking
    reminder_24hr_sent  = Column(Boolean, default=False)  # 24-hour reminder to lead
    reminder_1hr_sent   = Column(Boolean, default=False)  # 1-hour reminder to lead

    # DECLARED HERE BECAUSE THE COLUMN ALREADY EXISTS IN THE DATABASE.
    #
    # app/auto_migrate.py adds ("booking_links", "confirmed_at", "TIMESTAMP") to
    # every deployment at startup, and certification_service reads and writes it,
    # but the model never mapped it - so SQLAlchemy raised AttributeError on a
    # column that was sitting in Postgres the whole time. A model missing a column
    # auto_migrate creates is the same class of drift as a migration that drops
    # one: the schema and its mapping disagree, and only one of them is what the
    # code actually talks to.
    confirmed_at        = Column(DateTime, nullable=True)  # appointment confirmed by the family


# ---------------------------------------------------------------------------
# LeadOutcome - the "what does this family actually have/not have" tracker
# Mike specifically asked for, recorded after a completed file
# review/appointment. Real business value: knowing a family has no
# marker means the NEXT follow-up message can specifically reference
# markers instead of being generic - this data feeds directly back into
# future message drafting and into the sales-outcome analytics
# (engagement rate -> booking rate -> show rate -> close rate, broken
# down by what was actually sold).
#
# One row per appointment/visit, not one row per lead - a lead may have
# multiple appointments over time (e.g. a follow-up visit after buying
# a plot, to later discuss a marker), and each visit's outcome should be
# preserved as its own historical record rather than overwritten.
# ---------------------------------------------------------------------------
class LeadOutcome(Base):
    __tablename__ = "lead_outcomes"

    id = Column(String, primary_key=True, default=gen_uuid)
    lead_id = Column(String, ForeignKey("leads.id", ondelete="CASCADE"), nullable=False)
    recorded_by_id = Column(String, ForeignKey("users.id"), nullable=False)
    booking_link_id = Column(String, ForeignKey("booking_links.id", ondelete="SET NULL"), nullable=True)  # which appointment this outcome is from, if any

    appointment_date = Column(DateTime, nullable=True)

    # The actual checklist Mike described: what does this family have,
    # what don't they have. Each is nullable=True (not just boolean
    # default False) so "unknown/not asked" is distinguishable from
    # "confirmed they don't have one" - a real distinction Mike needs,
    # since "we never asked" shouldn't be treated the same as "we
    # confirmed they have none."
    has_funeral_arrangement = Column(Boolean, nullable=True)
    has_cemetery_property = Column(Boolean, nullable=True)
    has_marker = Column(Boolean, nullable=True)
    has_memorial = Column(Boolean, nullable=True)
    has_open_closed_status = Column(String, nullable=True)  # "open", "closed", or None if not applicable/unknown

    # Sales outcome - did this specific appointment result in a sale,
    # and what was sold. Feeds the Master Control Board revenue
    # reporting (step 6 of the build plan).
    resulted_in_sale = Column(Boolean, default=False)
    sale_items = Column(Text, nullable=True)  # free-text or comma-separated list of what was sold this visit
    sale_amount = Column(String, nullable=True)  # stored as string deliberately - this is a sales note field for the advisor, not a billing/accounting ledger; real currency math belongs in Restland's actual accounting system, not here

    notes = Column(Text, nullable=True)
    # What happened to the appointment itself (Oct 2026, Appointments screen):
    # completed | no_show | cancelled | follow_up_needed. NULL on every row
    # recorded before it existed - never back-filled or guessed.
    attendance = Column(String, nullable=True)

    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())

    lead = relationship("Lead", back_populates="outcomes")
    recorded_by = relationship("User")


# ---------------------------------------------------------------------------
# SuppressionEntry - the Compliance Center's permanent do-not-contact list,
# separate from (but feeding into) Lead.status == DNC. A number can be
# suppressed here even before any matching Lead exists, and the
# suppression check at send-time should consult this table directly,
# not just rely on individual Lead.status flags getting set correctly.
#
# NOTE ON ORIGIN: the core logic here (phone normalization to +1XXXXXXXXXX,
# source tracking, unique-per-org constraint) was drafted by ChatGPT in a
# separate compliance-center build task, then reviewed and corrected here
# before merging - the original draft used Integer primary keys/foreign
# keys, which do not match this codebase's String/UUID convention used
# everywhere else (Organization.id, Lead.id, User.id are all
# String/gen_uuid). Ported the logic, fixed the ID types.
# ---------------------------------------------------------------------------
class SuppressionSource(str, enum.Enum):
    MANUAL = "manual"
    REPLY_STOP = "reply_stop"
    ADVISOR_FLAGGED = "advisor_flagged"
    # Someone told the AI voice agent not to call again. Same table, same
    # enforcement, same uniqueness — only the provenance differs. A separate
    # provider-owned suppression list is exactly the failure mode this avoids:
    # Twilio saying DNC while Retell keeps dialling.
    VOICE_OPT_OUT = "voice_opt_out"
    # The carrier says the number does not exist (Twilio 30005). Owner
    # decision, Dec 7 2026: stop texting it and keep it on the do-not-contact
    # list for now. Removing the entry puts the number back in play.
    NUMBER_NOT_FOUND = "number_not_found"


class SuppressionEntry(Base):
    __tablename__ = "suppression_entries"

    id = Column(String, primary_key=True, default=gen_uuid)
    organization_id = Column(String, ForeignKey("organizations.id"), nullable=False)
    phone = Column(String, nullable=False)  # normalized to +1XXXXXXXXXX
    reason = Column(Text, nullable=False)
    source = Column(SAEnum(SuppressionSource), nullable=False, default=SuppressionSource.MANUAL)
    added_at = Column(DateTime, server_default=func.now())

    __table_args__ = (
        UniqueConstraint("organization_id", "phone", name="uq_suppression_org_phone"),
    )


class ContactSuppression(Base):
    """A do-not-contact block kept on the DESTINATION, not on a contact row
    (Issue #507, Nov 15 Restland reset).

    suppression_entries holds phone numbers for texting and calls only. This
    table holds what that one cannot: email addresses, and the FAMILY-WIDE
    scope of a do-not-contact - a family that asked not to be contacted stays
    blocked on every channel at every one of its phones and addresses, even
    after its contact rows are deleted and the family is imported again under
    a new record or in another format.

      kind   "phone" (11 digits, 1XXXXXXXXXX) | "email" (trimmed, lower case)
      scope  "family" - nothing to this family on any channel
             "email"  - no email to this address (a phone is unaffected)
      reason the minimum evidence, in plain words (no message text, no names)
    """
    __tablename__ = "contact_suppressions"

    id = Column(String, primary_key=True, default=gen_uuid)
    organization_id = Column(String, ForeignKey("organizations.id"), nullable=False)
    kind = Column(String, nullable=False)
    value = Column(String, nullable=False)
    scope = Column(String, nullable=False, default="family")
    reason = Column(Text, nullable=False)
    source = Column(String, nullable=False, default="manual")
    added_at = Column(DateTime, server_default=func.now())

    __table_args__ = (
        UniqueConstraint("organization_id", "kind", "value", name="uq_contact_suppression"),
    )




# ---------------------------------------------------------------------------
# UserCapabilityGrant - GATE 2 of the administrative delegation model.
#
# "This named administrator may administer this piece of infrastructure inside
# this organization." It is the second of two gates; the first is
# Organization.delegated_capabilities, which says whether the organization is
# permitted to self-manage the thing at all. A row here is inert until that one
# also says yes, which is deliberate: revoking an organization's
# self-management must not require finding and unpicking every personal grant.
#
# NOT `Membership`. That table's column is `role`, its documented vocabulary is
# sales_manager | sales_rep, and `sales_access` reads it to decide who runs a
# sales team. A role is who you ARE; a capability is what you MAY DO. Putting
# "manage_twilio" into a column called `role` puts a capability one careless
# query away from being read as a sales role.
#
# See app/services/capabilities.py for the resolution order and the registry.
# ---------------------------------------------------------------------------
class UserCapabilityGrant(Base):
    __tablename__ = "user_capability_grants"

    id = Column(String, primary_key=True, default=gen_uuid)
    user_id = Column(String, ForeignKey("users.id", ondelete="CASCADE"),
                     nullable=False)

    # ── WHERE THIS GRANT APPLIES ────────────────────────────────────────────
    #
    # THE SAME SCOPE VOCABULARY `Membership` ALREADY USES — platform,
    # brand_sales_org, customer_org — because a second scope model would be a
    # second answer to "where does this authority apply", and the two would
    # eventually disagree.
    #
    # NULL NEVER MEANS GLOBAL HERE. That is the whole point of adding these
    # columns rather than simply relaxing `organization_id` to nullable: a NULL
    # that means "everywhere" is one forgotten filter away from handing a
    # finance clerk every brand's payroll. Authority is always the PAIR
    # (scope_type, scope_id), and a row whose scope does not match the thing
    # being guarded grants nothing.
    #
    # Existing rows are customer-org grants, which is why the column defaults
    # to that: the column is added to a live table where every row already IS
    # one, and the default backfills them correctly on the ALTER itself.
    scope_type = Column(String, nullable=False, default="customer_org",
                        server_default="customer_org", index=True)
    # The id WITHIN that scope: a customer organization id, a brand sales org
    # id, or a platform id. For customer-org grants it mirrors
    # `organization_id`, which stays the column the original code reads — see
    # the note there.
    scope_id = Column(String, nullable=True, index=True)

    # NOW NULLABLE, AND ONLY FOR NON-CUSTOMER SCOPES. A brand-scoped grant has
    # no customer organization to point at; it is not a grant over "all"
    # organizations, and nothing reads a NULL here as permission. Customer-org
    # grants still populate it, still carry the FK, and the original
    # customer-org read path is unchanged.
    organization_id = Column(String, ForeignKey("organizations.id",
                                                ondelete="CASCADE"),
                             nullable=True)
    capability = Column(String, nullable=False)   # a key in CAPABILITIES

    # Revocation DEACTIVATES rather than deletes. "Who held the Twilio account
    # in June" is exactly the question an incident asks afterwards, and a
    # deleted row cannot answer it.
    is_active = Column(Boolean, default=True, nullable=False)
    granted_by = Column(String, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    __table_args__ = (
        UniqueConstraint("user_id", "organization_id", "capability",
                         name="uq_user_capability_grant"),
        Index("ix_user_capability_grants_lookup",
              "user_id", "organization_id", "is_active"),
    )


# ---------------------------------------------------------------------------
# AuditLogEntry - immutable admin/security activity ledger.
# Records who did what, to what object, inside which organization.
# This is intentionally generic so routers/services can log sensitive
# actions without creating a new table for every event type.
# ---------------------------------------------------------------------------
class AuditLogEntry(Base):
    __tablename__ = "audit_log_entries"

    id = Column(String, primary_key=True, default=gen_uuid)
    # NULLABLE SINCE CHECKPOINT 6, and that is the whole reason control-plane
    # actions can be audited at all.
    #
    # This column was NOT NULL, and every index on the table is prefixed by it.
    # A god_admin and a brand-sales user both have `users.organization_id =
    # NULL` by design, so neither could physically write a row here — provisioning
    # a customer, changing a brand's manager, or marking an implementation Live
    # would have been unauditable. `provision_client` only ever got away with an
    # audit write because a super_admin happens to have a tenant, and its call
    # sits inside `except Exception: pass`, so a failure would have been silent.
    #
    # Relaxing it does not weaken tenant auditing: every existing caller still
    # passes an organization_id, and the tenant-facing /audit-log route still
    # filters by it. It only permits the rows that previously could not exist.
    organization_id = Column(String, ForeignKey("organizations.id"), nullable=True)
    actor_user_id = Column(String, ForeignKey("users.id"), nullable=False)

    action = Column(String, nullable=False)  # e.g. "lead_reassigned", "password_reset"
    target_type = Column(String, nullable=False)  # e.g. "lead", "user", "suppression_entry"
    target_id = Column(String, nullable=False)
    details = Column(Text, nullable=True)

    # ── Checkpoint 6: the other two contexts an action can belong to ──
    #
    # An action is scoped to a customer tenant, a brand's sales organisation, or
    # a whole platform — and provisioning is the one operation that spans all
    # three. Separate columns rather than one polymorphic pair, because "show me
    # everything that happened to this brand" must be an indexed query and not a
    # scan with a string comparison in it.
    platform_id = Column(String, ForeignKey("platforms.id"), nullable=True)
    brand_sales_org_id = Column(String, nullable=True)

    # Before/after of what actually changed, and why. `details` remains free
    # JSON for everything else; these three exist because "who changed the
    # implementation owner, from whom, to whom, and on what grounds" is the
    # question an audit trail is for, and reconstructing it from a details blob
    # is guesswork.
    before_state = Column(Text, nullable=True)
    after_state = Column(Text, nullable=True)
    note = Column(Text, nullable=True)

    created_at = Column(DateTime, server_default=func.now())

    __table_args__ = (
        Index("ix_audit_log_org_created_at", "organization_id", "created_at"),
        Index("ix_audit_log_org_action", "organization_id", "action"),
        Index("ix_audit_log_brand_created", "brand_sales_org_id", "created_at"),
        Index("ix_audit_log_platform_created", "platform_id", "created_at"),
        Index("ix_audit_log_target", "target_type", "target_id"),
    )


# ---------------------------------------------------------------------------
# Campaign - saved admin lead filter plus optional message-track assignment.
# Used by the Campaign Builder to preview and apply cohort-level track/cadence
# changes without adding new Lead fields or rewriting the import pipeline.
# Filter criteria is stored as JSON text for portability with the current
# SQLite test/dev setup and Postgres production target.
# ---------------------------------------------------------------------------
class Campaign(Base):
    __tablename__ = "campaigns"

    id = Column(String, primary_key=True, default=gen_uuid)
    organization_id = Column(String, ForeignKey("organizations.id"), nullable=False)
    name = Column(String, nullable=False)
    created_by_id = Column(String, ForeignKey("users.id"), nullable=False)
    filter_criteria = Column(Text, nullable=False)
    message_track = Column(String, nullable=True)
    created_at = Column(DateTime, server_default=func.now())

    __table_args__ = (
        Index("ix_campaigns_org_created_at", "organization_id", "created_at"),
    )

# ---------------------------------------------------------------------------
# CadenceState - tracks a lead's position in the 9-touch re-engagement
# cadence over 60 days. One row per lead (1:1). The scheduler job reads
# this table to decide who's due for their next touch today.
#
# Default cadence schedule (days since cadence start, matching Mike's
# original "9-touch cadence over 60 days" spec): Day 1, 3, 7, 10, 14, 21,
# 30, 45, 60. Stored as a list of day-offsets on the org/track level via
# CADENCE_SCHEDULE_DAYS in the re_engagement_service, not hardcoded per-lead,
# so the schedule itself stays adjustable without a migration.
# ---------------------------------------------------------------------------
class CadenceState(Base):
    __tablename__ = "cadence_states"

    id = Column(String, primary_key=True, default=gen_uuid)
    lead_id = Column(String, ForeignKey("leads.id", ondelete="CASCADE"), nullable=False, unique=True)

    status = Column(String, default="active")  # active, paused, completed, cancelled
    current_touch_number = Column(Integer, default=0)  # 0 = not yet sent touch 1
    cadence_started_at = Column(DateTime, server_default=func.now())
    next_touch_due_at = Column(DateTime, nullable=True)
    last_touch_sent_at = Column(DateTime, nullable=True)
    completed_at = Column(DateTime, nullable=True)

    lead = relationship("Lead", back_populates="cadence_state")

    __table_args__ = (
        Index("ix_cadence_due", "status", "next_touch_due_at"),
    )


# ---------------------------------------------------------------------------
# EmailMessage - outbound email log for email-only leads (no phone number).
# Separate from Message (SMS) since it's a different channel/provider.
# ---------------------------------------------------------------------------
class EmailMessage(Base):
    __tablename__ = "email_messages"

    id = Column(String, primary_key=True, default=gen_uuid)
    lead_id = Column(String, ForeignKey("leads.id", ondelete="CASCADE"), nullable=False)
    sender_id = Column(String, ForeignKey("users.id"), nullable=False)

    subject = Column(String, nullable=False)
    body_html = Column(Text, nullable=False)
    # Attribution. Same two columns, same reasoning, and the same deliberate
    # absence of a ForeignKey, as on Message above.
    sent_by_user_id = Column(String, nullable=True, index=True)
    send_source = Column(String, nullable=True)

    provider_message_id = Column(String, nullable=True)  # e.g. SendGrid/SES message ID
    status = Column(String, default="queued")  # queued, sent, delivered, bounced, failed
    # Threaded replies (SCI Live): the real recipient and sending mailbox,
    # the original's Message-ID, the family reply answered, a send key that
    # makes a repeated tap a no-op, and the provider's refusal if any.
    to_email = Column(String, nullable=True)
    from_email = Column(String, nullable=True)
    in_reply_to = Column(String, nullable=True)
    idempotency_key = Column(String, nullable=True)
    response_id = Column(String, nullable=True)
    error = Column(Text, nullable=True)
    # #449: what the receiving side said when it did not deliver:
    # permanent | rejected | expired | temporary | sender_config (None = no
    # delivery-failure notice). `error` holds the receiving server's own words.
    bounce_type = Column(String, nullable=True)
    bounced_at = Column(DateTime, nullable=True)

    sent_at = Column(DateTime, server_default=func.now())

    # OPEN / CLICK TRACKING. Same story as BookingLink.confirmed_at above:
    # auto_migrate creates all three columns on every deployment and
    # app/routers/email_tracking_router.py reads and writes them on its two
    # public endpoints - the open pixel and the click redirect - but the model
    # declared none of them. Every tracked open and every tracked click was
    # therefore an unhandled AttributeError in production, which is what the
    # "unhandled error on GET /email-tracking/open/..." log lines are.
    opened_at = Column(DateTime, nullable=True)     # first open only; never overwritten
    click_count = Column(Integer, default=0)        # repeat clicks DO count, unlike opens
    last_clicked_at = Column(DateTime, nullable=True)

    lead = relationship("Lead", back_populates="email_messages")


# ---------------------------------------------------------------------------
# Notification - HOT reply alerts and other advisor-facing notifications.
# Delivered via email today (Phase 2); could add SMS-to-advisor or push
# later without changing this table.
# ---------------------------------------------------------------------------
class Notification(Base):
    __tablename__ = "notifications"

    id = Column(String, primary_key=True, default=gen_uuid)
    user_id = Column(String, ForeignKey("users.id"), nullable=False)
    lead_id = Column(String, ForeignKey("leads.id"), nullable=True)

    type = Column(SAEnum(NotificationType), nullable=False)
    message = Column(Text, nullable=False)
    # Where clicking it goes, when that is not the lead page (a Wholesale
    # inquiry opens its deal). NULL = the lead, as before.
    link = Column(String, nullable=True)
    is_sent = Column(Boolean, default=False)
    sent_at = Column(DateTime, nullable=True)
    is_read = Column(Boolean, default=False)

    created_at = Column(DateTime, server_default=func.now())


# ---------------------------------------------------------------------------
# MessageTemplate - org-customizable copy per message track, for both SMS
# and email channels. Falls back to the hardcoded defaults in
# cadence_service.py / email_service.py when no override exists for a
# given org+track+channel combination, so the system works out of the box
# without anyone touching this table, but Mike (or any org_admin) can
# customize the wording per tier without a code deploy.
# ---------------------------------------------------------------------------
class MessageTemplate(Base):
    __tablename__ = "message_templates"

    id = Column(String, primary_key=True, default=gen_uuid)
    organization_id = Column(String, ForeignKey("organizations.id"), nullable=False)
    message_track = Column(String, nullable=False)
    channel = Column(String, nullable=False)  # "sms" or "email"

    body_template = Column(Text, nullable=False)  # SMS: plain text. Email: HTML body.
    email_subject_template = Column(String, nullable=True)  # only used when channel="email"

    updated_by_user_id = Column(String, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, server_default=func.now())
    updated_at = Column(DateTime, server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        UniqueConstraint("organization_id", "message_track", "channel", name="uq_template_per_track_channel"),
    )


# ── Cadence Templates ──────────────────────────────────────────────────────────
# Org-level reusable cadence templates. Each template has N touches.
# Each touch defines: day offset, time of day, channel (sms/email/both).

class CadenceTouchLog(Base):
    """ONE ROW PER ATTEMPT AT ONE TOUCH. The cadence's missing history.

    Before this, a cadence was a single integer. `CadenceState.current_touch_number`
    said "4 of 9" and nothing anywhere said which four, on what channel, at what
    time, whether they arrived, or why the other five had not been tried. A
    cadence `Message` row was byte-identical to a manual one - same table, same
    columns, same sender - and a FAILED touch wrote no row at all, so the
    history could not be reconstructed even in principle.

    It is also the concurrency lock. `uq_cadence_touch_attempt` is inserted in a
    savepoint BEFORE the provider is called, so two runners racing on the same
    touch produce one IntegrityError and one send, rather than two sends and a
    counter that looks correct. That is the pattern
    app/services/ai_operations/idempotency.py already uses and the reason it
    uses a unique index rather than a check: a unique index is the only version
    of the guarantee that survives two processes.

    ATTEMPTS, NOT STEPS, is why the key carries `attempt_seq`. A touch that
    fails is retried on a backoff, and each retry is its own row with its own
    provider error, because "we tried three times and Twilio refused each time"
    and "we never tried" are different facts and an operator has to be able to
    tell them apart.

    body_preview, never the body. The full text is on the `messages` row this
    points at; duplicating it here would make the history a second copy of
    customer communication to secure, retain and redact.
    """

    __tablename__ = "cadence_touch_logs"

    id = Column(String, primary_key=True, default=gen_uuid)
    cadence_state_id = Column(String, ForeignKey("cadence_states.id", ondelete="CASCADE"),
                              nullable=False, index=True)
    lead_id = Column(String, ForeignKey("leads.id", ondelete="CASCADE"),
                     nullable=False, index=True)
    # Denormalised so the reporting queries never need the join. cadence_states
    # has no organization_id of its own.
    organization_id = Column(String, nullable=True, index=True)

    touch_number = Column(Integer, nullable=False)
    attempt_seq = Column(Integer, nullable=False, default=1)
    channel = Column(String, nullable=True)          # sms | email

    # See CADENCE_OUTCOMES in app/services/cadence_service.py for the vocabulary
    # and what each value means.
    outcome = Column(String, nullable=False)
    reason = Column(String, nullable=True)           # why skipped/suppressed/stopped

    scheduled_for = Column(DateTime, nullable=True)  # when this touch was due
    attempted_at = Column(DateTime, nullable=True)   # when we tried

    # The provider's own words, kept rather than collapsed into "failed".
    provider = Column(String, nullable=True)
    provider_message_id = Column(String, nullable=True)
    provider_error_code = Column(String, nullable=True)
    provider_error_message = Column(String, nullable=True)

    # The communication this produced, when it produced one.
    message_id = Column(String, nullable=True, index=True)
    email_message_id = Column(String, nullable=True)

    body_preview = Column(String(240), nullable=True)
    # Issue #507: which campaign round this attempt belongs to (Restland
    # rotation); NULL for everything else.
    cycle_key = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    __table_args__ = (
        UniqueConstraint("cadence_state_id", "touch_number", "attempt_seq",
                         name="uq_cadence_touch_attempt"),
        Index("ix_cadence_touch_lead", "lead_id", "touch_number"),
        Index("ix_cadence_touch_outcome", "organization_id", "outcome", "attempted_at"),
    )


class CadenceTemplate(Base):
    __tablename__ = "cadence_templates"

    id = Column(String, primary_key=True, default=gen_uuid)
    organization_id = Column(String, ForeignKey("organizations.id"), nullable=False)
    name = Column(String, nullable=False)
    description = Column(String, nullable=True)
    industry = Column(String, default="funeral")
    is_default = Column(Boolean, default=False)
    allow_advisor_override = Column(Boolean, default=False)
    created_by_id = Column(String, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    is_active = Column(Boolean, default=True)

    touches = relationship("CadenceTemplateTouch", back_populates="template", order_by="CadenceTemplateTouch.touch_number", cascade="all, delete-orphan")


class CadenceTemplateTouch(Base):
    __tablename__ = "cadence_template_touches"

    id = Column(String, primary_key=True, default=gen_uuid)
    template_id = Column(String, ForeignKey("cadence_templates.id"), nullable=False)
    touch_number = Column(Integer, nullable=False)  # 1-based
    day_offset = Column(Integer, nullable=False)    # days after cadence start
    send_hour = Column(Integer, default=10)         # 0-23 hour in advisor's timezone
    channel = Column(String, default="sms")         # sms | email | both
    message_template = Column(String, nullable=True)  # optional pre-filled message
    subject_template = Column(String, nullable=True)  # for email touches
    is_active = Column(Boolean, default=True)

    template = relationship("CadenceTemplate", back_populates="touches")


# ── Pipeline Conversations ─────────────────────────────────────────────────────
# Tracks the full AI conversation pipeline for each lead.
# Stage progression: outreach_sent → replied → ai_responding → booking_sent
#                  → booked → confirmed → kept → sale
# Replaces the old auto-send queue with a proper pipeline model.

class PipelineConversation(Base):
    __tablename__ = "pipeline_conversations"

    id = Column(String, primary_key=True, default=gen_uuid)
    organization_id = Column(String, ForeignKey("organizations.id"), nullable=False)
    lead_id = Column(String, ForeignKey("leads.id"), nullable=False)
    advisor_id = Column(String, ForeignKey("users.id"), nullable=False)

    # Current stage in the pipeline
    stage = Column(String, default="outreach_sent")
    # outreach_sent | replied | ai_responding | booking_sent |
    # booked | confirmed | kept | sale | stopped | dnc

    # Context set when pipeline was launched
    lead_type = Column(String, nullable=True)    # file_check, code_lead, new_inquiry, etc.
    channel = Column(String, default="sms")      # sms | email | both
    tone = Column(String, default="warm")        # cold | warm | hot | urgent
    ai_direction = Column(String, nullable=True) # custom instruction for AI

    # AI auto-conversation state
    auto_respond = Column(Boolean, default=True)       # AI responds automatically
    confidence_threshold = Column(Integer, default=85) # below this % → flag for review
    response_delay_seconds = Column(Integer, default=180)  # 2-5 min random delay

    # Flagged for human review
    flagged = Column(Boolean, default=False)
    flag_reason = Column(String, nullable=True)
    flagged_reply_body = Column(Text, nullable=True)
    flagged_suggested_response = Column(Text, nullable=True)
    flagged_at = Column(DateTime, nullable=True)
    reviewed_at = Column(DateTime, nullable=True)

    # Cadence schedule — Day 1(x2), 2, 4, 6, 8, 10, 12, 14
    touch_number = Column(Integer, default=0)          # which touch we're on (0=not started)
    next_send_at = Column(DateTime, nullable=True)     # when to send next touch
    paused = Column(Boolean, default=False)            # advisor paused AI
    paused_reason = Column(String, nullable=True)      # why paused
    started_at = Column(DateTime, nullable=True)       # when conversation started
    completed_at = Column(DateTime, nullable=True)     # when sequence finished

    # Engagement tracking
    messages_sent = Column(Integer, default=0)
    replies_received = Column(Integer, default=0)
    ai_responses_sent = Column(Integer, default=0)
    ai_responses_flagged = Column(Integer, default=0)
    last_outbound_at = Column(DateTime, nullable=True)
    last_inbound_at = Column(DateTime, nullable=True)

    # Outcome tracking
    booking_link_sent_at = Column(DateTime, nullable=True)
    booked_at = Column(DateTime, nullable=True)
    confirmed_at = Column(DateTime, nullable=True)
    appointment_kept_at = Column(DateTime, nullable=True)
    sale_recorded_at = Column(DateTime, nullable=True)

    # Notifications sent
    booking_notification_sent = Column(Boolean, default=False)
    confirmation_notification_sent = Column(Boolean, default=False)

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


# ── Advisor Availability Blocks ───────────────────────────────────────────────
# Stores date/time blocks when an advisor is unavailable for bookings.
# Checked by /calendar/available-slots before returning slots to booking app.

class BlockType(str, enum.Enum):
    DATE_RANGE = "date_range"   # vacation / full days off
    SLOT       = "slot"         # specific day+time blocked
    RECURRING  = "recurring"    # e.g. every Friday after 3pm


class AdvisorAvailabilityBlock(Base):
    __tablename__ = "advisor_availability_blocks"

    id              = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    advisor_id      = Column(String, ForeignKey("users.id"), nullable=False, index=True)
    organization_id = Column(String, ForeignKey("organizations.id"), nullable=False, index=True)
    block_type      = Column(SAEnum(BlockType), nullable=False)

    # Date range block (vacation)
    start_date      = Column(Date, nullable=True)
    end_date        = Column(Date, nullable=True)

    # Specific slot block
    block_date      = Column(Date, nullable=True)
    block_time      = Column(String, nullable=True)   # "09:00", "09:30", etc.

    # Recurring block
    recur_day_of_week = Column(Integer, nullable=True)    # 0=Mon … 6=Sun
    recur_after_time  = Column(String, nullable=True)     # block slots >= this time
    recur_before_time = Column(String, nullable=True)     # block slots <= this time

    reason          = Column(String, nullable=True)
    cancel_existing = Column(Boolean, default=False)

    created_at      = Column(DateTime, default=datetime.utcnow)
    created_by_id   = Column(String, ForeignKey("users.id"), nullable=True)


# ── Voice Calls ───────────────────────────────────────────────────────────────
# Records every AI voice call — outbound, voicemail, recording, transcript.

class VoiceCall(Base):
    __tablename__ = "voice_calls"

    id              = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    lead_id         = Column(String, ForeignKey("leads.id"), nullable=False, index=True)
    advisor_id      = Column(String, ForeignKey("users.id"), nullable=False, index=True)
    organization_id = Column(String, ForeignKey("organizations.id"), nullable=False, index=True)

    # Call details
    call_sid        = Column(String, nullable=True)          # Twilio call SID
    to_phone        = Column(String, nullable=False)
    from_phone      = Column(String, nullable=True)
    call_number     = Column(Integer, default=1)             # 1, 2, or 3 (max 3 attempts)
    status          = Column(String, default="initiating")   # initiating | ringing | in_progress | completed | failed
    twilio_status   = Column(String, nullable=True)          # Twilio's raw status

    # Outcome
    outcome         = Column(String, nullable=True)          # booked | no_answer | not_interested | completed | escalated | failed | booking_requested
    escalation_reason = Column(String, nullable=True)

    # Recording
    recording_url   = Column(String, nullable=True)
    recording_sid   = Column(String, nullable=True)
    duration_seconds = Column(Integer, nullable=True)

    # Transcript
    transcript      = Column(Text, nullable=True)

    # Booking
    booking_url_sent = Column(Boolean, default=False)

    # Voicemail
    voicemail_left  = Column(Boolean, default=False)
    voicemail_transcript = Column(Text, nullable=True)

    # Error
    error_message   = Column(String, nullable=True)

    # Timing
    started_at      = Column(DateTime, nullable=True)
    ended_at        = Column(DateTime, nullable=True)
    created_at      = Column(DateTime, default=datetime.utcnow)

    # ── PROVIDER-NEUTRAL LIFECYCLE ───────────────────────────────────────────
    # Added 2026-08-28 for the Retell integration. Every column here is
    # additive and nullable: this table already held ~all of Twilio's call
    # shape, and a second RetellCall table would have split "what happened on
    # a call" across two places that every reader would then have to union.
    #
    # The columns above stay exactly as they were. `call_sid` and
    # `twilio_status` remain Twilio's; `provider_call_id` is the neutral one
    # every provider fills in.
    provider          = Column(String, nullable=True, default="twilio")  # twilio | retell
    provider_call_id  = Column(String, nullable=True, index=True)        # Retell call_id — the webhook lookup key
    direction         = Column(String, nullable=True)                    # outbound | inbound
    agent_id          = Column(String, nullable=True)                    # which voice agent ran it (multi-agent)
    campaign_id       = Column(String, nullable=True, index=True)        # voice_call_campaigns.id, when part of one

    answered_at       = Column(DateTime, nullable=True)                  # distinct from started_at: picked up
    disconnect_reason = Column(String, nullable=True)                    # provider's own hangup reason

    summary           = Column(Text, nullable=True)                      # post-call analysis summary
    analysis_json     = Column(Text, nullable=True)                      # raw provider analysis incl. custom fields

    # Transfer. Recorded only to the depth the provider actually reports.
    transfer_requested   = Column(Boolean, default=False)
    transfer_destination = Column(String, nullable=True)
    transfer_status      = Column(String, nullable=True)                 # started | bridged | cancelled | ended

    callback_at       = Column(DateTime, nullable=True)                  # caller asked to be rung back then
    booking_link_id   = Column(String, nullable=True, index=True)        # the appointment this call produced

    # ── WHO, IF ANYONE, ACTUALLY PICKED UP ─────────────────────────────────
    #
    # `outcome` above answers "what came of the call". These answer the prior
    # question the attempt cap depends on: was there a person on the line?
    #
    # It mattered immediately. A test call reached a full voicemail box,
    # lasted thirteen seconds, held no conversation - and consumed the third
    # and final permitted attempt, because the cap counted rows. A family who
    # is simply out is not a family who has heard the pitch and declined.
    #
    # `answered_by` is the observed fact; `is_live_conversation` is the
    # single derived flag the cap reads, so the counting rule lives in one
    # place instead of being re-derived at each call site.
    answered_by         = Column(String, nullable=True)   # human | voicemail | no_answer | busy | failed | unknown
    is_live_conversation = Column(Boolean, nullable=True) # True only for `human`

    # ── TELEPHONY (stream XC, 2026-09-28) ──────────────────────────────────
    # Additive and nullable. `is_human_call` marks a person-to-person bridge
    # placed by the human dialer (POST /calls/human); `phone_number_id` is the
    # phone_numbers row the call went out on (NULL = a legacy org/user column);
    # `amd_status` is Twilio's raw AnsweredBy; the disposition fields are what
    # the caller recorded afterwards.
    is_human_call     = Column(Boolean, nullable=True)
    phone_number_id   = Column(String, nullable=True)
    amd_status        = Column(String, nullable=True)
    voicemail_drop_id = Column(String, nullable=True)
    disposition       = Column(String, nullable=True)
    disposition_notes = Column(Text, nullable=True)
    disposition_at    = Column(DateTime, nullable=True)
    disposition_by_id = Column(String, nullable=True)


# ── Voice agent configuration ─────────────────────────────────────────────────
# organization → provider → agent → outbound number.
#
# WHY THIS IS A TABLE AND NOT CONSTANTS. The File Check agent is the first
# configuration running through the voice layer, not the definition of it.
# Adding a second Retell agent later must cost one row plus business rules —
# not a new integration, webhook, or provider module. So no agent id and no
# outbound number may appear as a literal in application logic; both are read
# from here.

class VoiceAgentConfig(Base):
    __tablename__ = "voice_agent_configs"

    id              = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    organization_id = Column(String, ForeignKey("organizations.id"), nullable=False, index=True)

    provider        = Column(String, nullable=False, default="retell")   # matches a registered VoiceProvider key
    agent_id        = Column(String, nullable=False)                     # provider's agent identifier
    # WHICH VERSION OF THAT AGENT. Nullable only so the column can be added to
    # an existing table; a call with no version pinned is REFUSED rather than
    # sent, because "whatever the vendor considers newest" is not a decision
    # this system is entitled to make on a family's behalf. The first live File
    # Check call proved the cost: it ran an UNPUBLISHED DRAFT, because the
    # outbound request named an agent and not a version.
    agent_version   = Column(Integer, nullable=True)                     # provider agent version to pin
    from_number     = Column(String, nullable=False)                     # E.164, provider-owned or imported
    use_case        = Column(String, nullable=False, default="file_check")
    label           = Column(String, nullable=True)                      # human name for the console

    # THE USE-CASE OVERRIDE for attempt policy. A file check and a reminder
    # call do not deserve the same persistence, and this row is already where
    # "which agent, which number, for which use case" is decided. NULL defers
    # to the organization, then to the system default. Never unlimited.
    max_call_attempts = Column(Integer, nullable=True)
    max_dial_attempts = Column(Integer, nullable=True)

    # Per-org credential OVERRIDE. NULL means "use the platform key from the
    # environment", which is the normal case. This exists so a white-label
    # customer can bring their own provider account later without a schema
    # change. Encrypted with the same Fernet helper as the Twilio tokens.
    api_key_encrypted = Column(String, nullable=True)

    is_active       = Column(Boolean, default=True, nullable=False)
    created_at      = Column(DateTime, default=datetime.utcnow)
    updated_at      = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    created_by      = Column(String, ForeignKey("users.id"), nullable=True)

    __table_args__ = (
        Index("ix_voice_agent_org_usecase", "organization_id", "use_case"),
    )


# ── Voice Call Campaign ───────────────────────────────────────────────────────
# Bulk outbound call campaigns — fire AI calls to multiple leads at once.

class VoiceCallCampaign(Base):
    __tablename__ = "voice_call_campaigns"

    id              = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    organization_id = Column(String, ForeignKey("organizations.id"), nullable=False, index=True)
    advisor_id      = Column(String, ForeignKey("users.id"), nullable=False, index=True)

    # Campaign details
    name            = Column(String, nullable=False)
    description     = Column(String, nullable=True)
    status          = Column(String, default="pending")  # pending | running | paused | completed | cancelled

    # Lead targeting
    lead_ids        = Column(Text, nullable=True)        # JSON array of lead IDs
    tier_filter     = Column(String, nullable=True)      # e.g. "pre_need,at_need"
    total_leads     = Column(Integer, default=0)

    # THE MOST SPECIFIC attempt override there is: this campaign, these leads.
    # NULL defers to the use case, then the organization, then the system
    # default. Never unlimited - see `voice_attempt_policy`.
    max_call_attempts = Column(Integer, nullable=True)
    max_dial_attempts = Column(Integer, nullable=True)

    # Progress
    calls_initiated = Column(Integer, default=0)
    calls_completed = Column(Integer, default=0)
    calls_answered  = Column(Integer, default=0)
    calls_voicemail = Column(Integer, default=0)
    calls_failed    = Column(Integer, default=0)
    bookings_detected = Column(Integer, default=0)

    # Config
    concurrent_calls = Column(Integer, default=5)        # max simultaneous calls
    call_window_start = Column(String, default="09:00")  # CST
    call_window_end   = Column(String, default="17:00")  # CST

    # Scheduling
    scheduled_at    = Column(DateTime, nullable=True)    # null = run immediately
    started_at      = Column(DateTime, nullable=True)
    completed_at    = Column(DateTime, nullable=True)
    created_at      = Column(DateTime, default=datetime.utcnow)


# ── BookingFollowup — tracks post-appointment thank you + survey sends ────────
# One row per booking followup attempt. Prevents duplicate sends on every
# cron tick after the appointment time passes.

class BookingFollowup(Base):
    __tablename__ = "booking_followups"

    id              = Column(String, primary_key=True, default=gen_uuid)
    booking_link_id = Column(String, ForeignKey("booking_links.id", ondelete="CASCADE"), nullable=False)
    lead_id         = Column(String, ForeignKey("leads.id", ondelete="CASCADE"), nullable=False, index=True)
    advisor_id      = Column(String, ForeignKey("users.id"), nullable=False)

    # Which channel was used
    channel         = Column(String, default="sms")   # sms | email
    sent_at         = Column(DateTime, default=datetime.utcnow)

    # Survey token so we can look up the booking from the survey link
    survey_token    = Column(String, unique=True, default=gen_uuid)

    # Status
    thank_you_sent  = Column(Boolean, default=False)
    survey_link_sent = Column(Boolean, default=False)
    error           = Column(String, nullable=True)

    created_at      = Column(DateTime, default=datetime.utcnow)


# ── SurveyResponse — lead's answers to the post-appointment survey ────────────

class SurveyResponse(Base):
    __tablename__ = "survey_responses"

    id              = Column(String, primary_key=True, default=gen_uuid)
    booking_followup_id = Column(String, ForeignKey("booking_followups.id", ondelete="CASCADE"), nullable=False)
    lead_id         = Column(String, ForeignKey("leads.id", ondelete="CASCADE"), nullable=False, index=True)
    advisor_id      = Column(String, ForeignKey("users.id"), nullable=False)

    # Core satisfaction rating (1-5 stars)
    rating          = Column(Integer, nullable=True)
    # Open text feedback
    feedback        = Column(Text, nullable=True)
    # Lead's social handles (optional, soft ask)
    facebook_handle = Column(String, nullable=True)
    instagram_handle = Column(String, nullable=True)
    # Outreach program (SCI): the location the family dealt with.
    location_id     = Column(String, nullable=True, index=True)
    # The family ticked "OK to share my review" (first name + last initial only).
    share_ok        = Column(Boolean, nullable=True)
    # A 1-3 star answer is an ALERT on the dashboard until someone marks it handled.
    handled_at      = Column(DateTime, nullable=True)
    handled_by      = Column(String, nullable=True)

    submitted_at    = Column(DateTime, default=datetime.utcnow)
    created_at      = Column(DateTime, default=datetime.utcnow)


# ── TierDefinition — per-org tier/track configuration ─────────────────────────
# Replaces the old hardcoded LeadTier + MessageTrack Python enums with
# database-driven rows so each org can define its own tier names, track
# keys, and AI tone context without requiring a code change.
#
# create_all() creates this table fresh on any environment that doesn't
# have it yet; existing orgs get their defaults seeded via /tier-definitions/seed-defaults.

class TierDefinition(Base):
    __tablename__ = "tier_definitions"

    id                   = Column(String, primary_key=True, default=gen_uuid)
    organization_id      = Column(String, ForeignKey("organizations.id"), nullable=False, index=True)

    # Lowercase key used in code / DB matching (e.g. "pre_need", "at_need")
    tier_key             = Column(String, nullable=False)
    # Human-readable label shown in the UI (e.g. "Pre-Need", "At-Need")
    tier_label           = Column(String, nullable=False)

    # Which cadence track drives messaging for this tier
    track_key            = Column(String, nullable=False)   # e.g. "pre_need_lock_price"
    track_label          = Column(String, nullable=False)   # e.g. "Pre-Need Lock Price"

    # Optional prompt hint injected into AI message generation for this tier
    ai_tone_context      = Column(Text, nullable=True)

    # Whether advisors can manually assign this tier to a lead in the UI
    is_manual_selectable = Column(Boolean, default=True)

    # Soft-delete: inactive tiers are hidden from pickers but preserved historically
    is_active            = Column(Boolean, default=True)

    # Display order in the UI — lower numbers appear first
    sort_order           = Column(Integer, default=0)

    __table_args__ = (
        UniqueConstraint("organization_id", "tier_key", name="uq_org_tier_key"),
    )


# ---------------------------------------------------------------------------
# RevokedToken - JWT deny-list for token revocation (logout / compromise).
# When a token is revoked (logout, forced sign-out of a fired advisor, etc.)
# its jti (JWT ID) is written here. decode_access_token checks this table
# and rejects any token whose jti appears in the list.
# Rows whose expires_at is in the past can be pruned safely — an already-
# expired token is harmless whether its jti is here or not.
# ---------------------------------------------------------------------------
class RevokedToken(Base):
    __tablename__ = "revoked_tokens"

    jti = Column(String, primary_key=True)          # UUID from the token's jti claim
    expires_at = Column(DateTime, nullable=False)   # natural expiry of the original token
    revoked_at = Column(DateTime, server_default=func.now())

    __table_args__ = (
        Index("ix_revoked_tokens_expires_at", "expires_at"),
    )


# ── Client Proposal Portal ─────────────────────────────────────────────────────
#
# Proposals are rich, multi-block sales documents created by advisors/admins
# and shared with prospects/clients via a secure magic-link portal.
# Clients never touch the internal app — they land on /portal/view/:token
# and see a completely different, premium full-screen experience.
#
# Architecture:
#   Proposal        — the document (metadata, status, branding overrides)
#   ProposalBlock   — ordered content blocks (text / image / pdf / video / divider)
#   ProposalToken   — one-time or limited magic-link access tokens per recipient
#   ProposalView    — analytics: every open/scroll/download event
#
# White-label note: branding_override JSON is stored now but UI controls are
# not exposed yet. Future: per-proposal logo, accent color, company name override.

# ── Sales proposal lifecycle (Checkpoint 4) ──────────────────────────────────
# Deliberately NOT the same vocabulary as `Proposal.status` (draft/published/
# archived), which existing customer-portal rows already use. A proposal's
# status answers "where is this document with the buyer"; the opportunity's
# stage answers "where is this deal". Conflating them means a viewed proposal
# silently advances a deal nobody has agreed to.

PROP_DRAFT           = "draft"
PROP_INTERNAL_REVIEW = "internal_review"
PROP_READY           = "ready"
PROP_SENT            = "sent"
PROP_VIEWED          = "viewed"
PROP_ACCEPTED        = "accepted"
PROP_DECLINED        = "declined"
PROP_CHANGE_REQUESTED = "change_requested"
PROP_EXPIRED         = "expired"
PROP_SUPERSEDED      = "superseded"
PROPOSAL_STATUSES = (PROP_DRAFT, PROP_INTERNAL_REVIEW, PROP_READY, PROP_SENT,
                     PROP_VIEWED, PROP_ACCEPTED, PROP_DECLINED,
                     PROP_CHANGE_REQUESTED, PROP_EXPIRED, PROP_SUPERSEDED)

PROPOSAL_STATUS_LABELS = {
    PROP_DRAFT: "Draft",
    PROP_INTERNAL_REVIEW: "Internal review",
    PROP_READY: "Ready to send",
    PROP_SENT: "Sent",
    PROP_VIEWED: "Viewed by customer",
    PROP_ACCEPTED: "Accepted",
    PROP_DECLINED: "Declined",
    PROP_CHANGE_REQUESTED: "Change requested",
    PROP_EXPIRED: "Expired",
    PROP_SUPERSEDED: "Superseded",
}

# Still the live proposal on a deal. A superseded or declined one is history.
PROPOSAL_OPEN_STATUSES = (PROP_DRAFT, PROP_INTERNAL_REVIEW, PROP_READY,
                          PROP_SENT, PROP_VIEWED, PROP_CHANGE_REQUESTED)
# Editing after a customer has seen it must create a new VERSION, never mutate
# the document they are looking at.
PROPOSAL_EDITABLE_STATUSES = (PROP_DRAFT, PROP_INTERNAL_REVIEW, PROP_READY)


class Proposal(Base):
    __tablename__ = "proposals"

    id              = Column(String, primary_key=True, default=gen_uuid)
    # NULLABLE as of Checkpoint 4 (Aug 26 2026). It was NOT NULL, which made this
    # table unusable for sales: a brand-sales rep has organization_id = NULL by
    # design, and a pre-sale proposal must NOT point at a customer tenant that
    # does not exist until the deal is Won.
    #
    # A proposal is now scoped one of two ways, never both:
    #   organization_id     — an existing CUSTOMER's proposal (the original path)
    #   brand_sales_org_id  — a SALES proposal against an Opportunity (Checkpoint 4)
    #
    # The NOT NULL is dropped in auto_migrate via NULLABILITY_TO_RELAX.
    organization_id = Column(String, ForeignKey("organizations.id"), nullable=True, index=True)
    created_by_id   = Column(String, ForeignKey("users.id"), nullable=False)

    # ── Sales linkage (Checkpoint 4) ────────────────────────────────────────
    brand_sales_org_id = Column(String, ForeignKey("brand_sales_orgs.id", ondelete="CASCADE"),
                                nullable=True, index=True)
    opportunity_id     = Column(String, ForeignKey("opportunities.id", ondelete="CASCADE"),
                                nullable=True, index=True)

    # Human-facing identity. `proposal_number` is stable across versions —
    # EV-1007 v1 and EV-1007 v2 are the same proposal at different revisions,
    # which is exactly how a customer talks about it on the phone.
    proposal_number = Column(String, nullable=True, index=True)
    version         = Column(Integer, default=1, nullable=False)
    # The row this version replaced. Walking this backwards gives the full
    # history without a separate revisions table.
    supersedes_id   = Column(String, ForeignKey("proposals.id"), nullable=True)

    title           = Column(String, nullable=False)
    # Short subtitle shown on portal cover — e.g. "Prepared for Acme Corp"
    subtitle        = Column(String, nullable=True)
    # Client-facing name shown at top of portal ("Hi, Sarah 👋")
    client_name     = Column(String, nullable=True)
    client_email    = Column(String, nullable=True)
    client_company  = Column(String, nullable=True)

    # draft | published | archived  — the ORIGINAL customer-portal vocabulary.
    # Sales proposals use `sales_status` below instead. The two are kept apart
    # rather than merged: existing customer rows already hold these values, and
    # rewriting live data to fit a new state machine is how you lose history.
    status          = Column(String, default="draft", nullable=False)

    # ── Sales proposal lifecycle (Checkpoint 4) ─────────────────────────────
    # PROPOSAL STATUS IS NOT OPPORTUNITY STAGE. An opportunity can be in
    # CLOSING while its proposal is merely VIEWED; those answer different
    # questions and are never derived from each other.
    sales_status    = Column(String, nullable=True)   # PROPOSAL_STATUSES

    # Pricing. Numeric, not float — this is money.
    package_id      = Column(String, ForeignKey("brand_packages.id"), nullable=True)
    # Which billing option this proposal quotes, and the term it commits to.
    # Snapshotted so a later catalogue change cannot rewrite what was quoted.
    billing_option       = Column(String, nullable=True)
    contract_term_months = Column(Integer, nullable=True)

    # DELIBERATELY QUOTES NO PRICE. Not "the price is zero" and not "the price
    # is missing" — a considered decision to put the commercial terms in a
    # separate conversation, which is a real stage of a real deal.
    #
    # Suppresses the generated Investment section entirely. Without it the only
    # way to publish a document with no numbers was to leave the fields empty,
    # which renders "$0" — a figure nobody agreed to, on a page a customer reads.
    withhold_pricing     = Column(Boolean, default=False, nullable=False,
                                  server_default="0")

    # The per-deal recurring rate this proposal QUOTED, snapshotted from the
    # opportunity at creation. A later change on the deal must never rewrite a
    # document the customer has already read — same reason `contract_term_months`
    # above is a snapshot rather than a lookup.
    custom_unit_price    = Column(Numeric(12, 2), nullable=True)
    custom_unit_label    = Column(String, nullable=True)
    custom_min_units     = Column(Integer, nullable=True)
    custom_term_months   = Column(Integer, nullable=True)

    base_amount     = Column(Numeric(12, 2), nullable=True)
    # Signed: negative is a discount, positive an add-on. Kept separate from
    # final_amount so "what did we give away" is answerable without arithmetic
    # against a package price that may since have changed.
    adjustment      = Column(Numeric(12, 2), nullable=True)
    final_amount    = Column(Numeric(12, 2), nullable=True)
    currency        = Column(String, default="USD")
    # Manager-only, reason-required — same authority model as the opportunity's
    # deal_value override, reused rather than reinvented.
    price_override_by     = Column(String, ForeignKey("users.id"), nullable=True)
    price_override_at     = Column(DateTime, nullable=True)
    price_override_reason = Column(Text, nullable=True)

    # ── Structured content ──────────────────────────────────────────────────
    # Real columns, not one HTML blob. A blob cannot be diffed between versions,
    # cannot be reported on, and cannot be re-rendered in a new template.
    executive_summary   = Column(Text, nullable=True)
    business_need       = Column(Text, nullable=True)
    objectives          = Column(Text, nullable=True)
    recommended_solution = Column(Text, nullable=True)
    scope               = Column(Text, nullable=True)
    deliverables        = Column(Text, nullable=True)
    implementation_plan = Column(Text, nullable=True)
    terms               = Column(Text, nullable=True)

    # Future white-label: {"logo_url": "...", "accent": "#087cff", "company_name": "Acme"}
    branding_override = Column(Text, nullable=True)  # JSON string

    # Optional expiry for the whole proposal (not just tokens)
    expires_at      = Column(DateTime, nullable=True)

    # ── Lifecycle stamps ────────────────────────────────────────────────────
    # Separate columns rather than deriving from the event log: these are read
    # on every pipeline screen, and a timeline scan per row does not scale.
    sent_at       = Column(DateTime, nullable=True)
    first_viewed_at = Column(DateTime, nullable=True)
    last_viewed_at  = Column(DateTime, nullable=True)
    accepted_at   = Column(DateTime, nullable=True)
    declined_at   = Column(DateTime, nullable=True)
    change_requested_at = Column(DateTime, nullable=True)
    superseded_at = Column(DateTime, nullable=True)
    # What the customer actually said, in their words. Drives the follow-up.
    customer_response_note = Column(Text, nullable=True)
    # Who at the customer acted, as recorded from the token they used.
    responded_by_email = Column(String, nullable=True)

    # ── E-signature attachment point (Checkpoint 4 prepares, does not build) ─
    # A future DocuSign / Dropbox Sign / PandaDoc integration writes here. The
    # columns exist so acceptance does not have to be re-modelled when signing
    # arrives; nothing reads or writes them yet.
    signature_provider     = Column(String, nullable=True)
    signature_envelope_id  = Column(String, nullable=True)
    signature_status       = Column(String, nullable=True)
    signed_at              = Column(DateTime, nullable=True)

    # Soft-delete
    deleted_at      = Column(DateTime, nullable=True)

    created_at      = Column(DateTime, default=datetime.utcnow)
    updated_at      = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    blocks          = relationship("ProposalBlock", back_populates="proposal",
                                   order_by="ProposalBlock.position",
                                   cascade="all, delete-orphan")
    tokens          = relationship("ProposalToken", back_populates="proposal",
                                   cascade="all, delete-orphan")
    views           = relationship("ProposalView", back_populates="proposal",
                                   cascade="all, delete-orphan")


class ProposalBlock(Base):
    """
    A single content block inside a proposal.
    Blocks are ordered by `position` (0-indexed).

    block_type values:
        text        — rich text body (markdown stored, rendered client-side)
        image       — uploaded image; file_url points to stored file
        pdf         — uploaded PDF; file_url points to stored file
        video       — embed URL (YouTube / Vimeo / Loom)
        divider     — visual section break, no content
        cta         — call-to-action button with label + href
        website_url — live iframe embed of an external URL
    """
    __tablename__ = "proposal_blocks"

    id          = Column(String, primary_key=True, default=gen_uuid)
    proposal_id = Column(String, ForeignKey("proposals.id", ondelete="CASCADE"),
                         nullable=False, index=True)

    block_type  = Column(String, nullable=False)  # text|image|pdf|video|divider|cta
    position    = Column(Integer, nullable=False, default=0)

    # Primary content — meaning depends on block_type:
    #   text    → markdown string
    #   image   → caption
    #   pdf     → display title
    #   video   → optional title
    #   cta     → button label
    content     = Column(Text, nullable=True)

    # Secondary content — meaning depends on block_type:
    #   image / pdf → relative upload path or absolute URL
    #   video       → embed URL
    #   cta         → destination href
    file_url    = Column(String, nullable=True)

    # Original filename (for display in download UI)
    file_name   = Column(String, nullable=True)
    # Bytes — used to show file size in download badge
    file_size   = Column(Integer, nullable=True)

    created_at  = Column(DateTime, default=datetime.utcnow)

    proposal    = relationship("Proposal", back_populates="blocks")


class ProposalToken(Base):
    """
    Magic-link access token.  Each sent invite creates one row.
    Resolving the token starts a 48-hour portal session (stored client-side).
    Admins can revoke a token (redeemed_at = sentinel) or let it expire.
    """
    __tablename__ = "proposal_tokens"

    id              = Column(String, primary_key=True, default=gen_uuid)
    proposal_id     = Column(String, ForeignKey("proposals.id", ondelete="CASCADE"),
                             nullable=False, index=True)

    # The opaque token string in the magic link URL
    token           = Column(String, unique=True, nullable=False, default=gen_uuid)

    # Who this link was sent to (display only — no auth account required)
    recipient_email = Column(String, nullable=True)
    recipient_name  = Column(String, nullable=True)

    # Null = never expires (admin access), otherwise 48h from creation
    expires_at      = Column(DateTime, nullable=True)

    # Set on first redemption — subsequent hits still allowed until expiry
    first_redeemed_at = Column(DateTime, nullable=True)

    # Revocation: set to a past datetime to hard-block the token
    revoked_at      = Column(DateTime, nullable=True)

    # Content protection: disables right-click, drag, download buttons,
    # text selection, and keyboard save/print shortcuts in the portal
    protect_content = Column(Boolean, default=False, nullable=False)

    created_at      = Column(DateTime, default=datetime.utcnow)

    proposal        = relationship("Proposal", back_populates="tokens")
    views           = relationship("ProposalView", back_populates="token",
                                   cascade="all, delete-orphan")


class ProposalView(Base):
    """
    One row per portal session. Tracks open, scroll depth, and download.
    duration_seconds is computed when the client sends a 'close' event.
    """
    __tablename__ = "proposal_views"

    id              = Column(String, primary_key=True, default=gen_uuid)
    proposal_id     = Column(String, ForeignKey("proposals.id", ondelete="CASCADE"),
                             nullable=False, index=True)
    token_id        = Column(String, ForeignKey("proposal_tokens.id", ondelete="SET NULL"),
                             nullable=True, index=True)

    opened_at       = Column(DateTime, default=datetime.utcnow)
    closed_at       = Column(DateTime, nullable=True)
    duration_seconds = Column(Integer, nullable=True)

    # 0–100 — highest scroll percentage reached during session
    max_scroll_pct  = Column(Integer, default=0)

    # True once the client hits the download button for any block
    downloaded      = Column(Boolean, default=False)

    # Coarse location context (IP → city only, no street, never stored raw IP)
    viewer_city     = Column(String, nullable=True)

    proposal        = relationship("Proposal", back_populates="views")
    token           = relationship("ProposalToken", back_populates="views")


class ProposalFile(Base):
    """
    Stores uploaded files (images, PDFs) for proposal blocks.
    Files are kept in the database as binary data — fine for small-scale
    agency use (typically <5 MB per file, dozens of files total).
    Served via GET /proposals/files/{file_id} with no auth required so
    client portal links work without a session.
    """
    __tablename__ = "proposal_files"

    id              = Column(String, primary_key=True, default=gen_uuid)
    # NULLABLE as of Checkpoint 4, for the same reason as Proposal.organization_id:
    # a file attached to a SALES proposal belongs to the brand and the deal, not
    # to a customer tenant that does not exist until the deal is Won. Existing
    # customer-portal uploads keep their organization_id and are unaffected.
    organization_id = Column(String, ForeignKey("organizations.id", ondelete="CASCADE"),
                             nullable=True, index=True)
    proposal_id     = Column(String, ForeignKey("proposals.id", ondelete="CASCADE"),
                             nullable=False, index=True)
    filename        = Column(String, nullable=False)
    content_type    = Column(String, nullable=False)   # e.g. image/png, application/pdf
    file_size       = Column(Integer, nullable=False)
    file_data       = Column(LargeBinary, nullable=False)
    created_at      = Column(DateTime, default=datetime.utcnow)


# ---------------------------------------------------------------------------
# CRMContact — Native CRM master record.
# Lives alongside leads but is a richer, long-lived relationship record.
# A contact can optionally link to a Lead (lead_id) but is independent of it.
# Stages are org-specific; defaults are funeral-industry appropriate but can
# be overridden at the org level (future: org_crm_stages JSON column).
# ---------------------------------------------------------------------------
class CRMContact(Base):
    __tablename__ = "crm_contacts"

    id               = Column(String, primary_key=True, default=gen_uuid)
    organization_id  = Column(String, ForeignKey("organizations.id"), nullable=False)

    # Identity
    first_name       = Column(String, nullable=True)
    last_name        = Column(String, nullable=True)
    phone            = Column(String, nullable=True)
    email            = Column(String, nullable=True)

    # Address
    address_street   = Column(String, nullable=True)
    address_city     = Column(String, nullable=True)
    address_state    = Column(String, nullable=True)
    address_zip      = Column(String, nullable=True)

    # CRM pipeline stage
    stage            = Column(String, default="inquiry")
    # Default stages (funeral industry):
    #   inquiry | pre_need | at_need | arrangements | services_complete | aftercare | closed

    # Notes / history
    notes            = Column(Text, nullable=True)

    # Tags — comma-separated or JSON list stored as string for simplicity
    tags             = Column(String, nullable=True)

    # Link back to a lead record (optional)
    lead_id          = Column(String, ForeignKey("leads.id"), nullable=True)

    # Assigned advisor
    assigned_to_id   = Column(String, ForeignKey("users.id"), nullable=True)

    # Timestamps
    created_at       = Column(DateTime, default=datetime.utcnow)
    updated_at       = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    last_contacted_at = Column(DateTime, nullable=True)

    # Custom field values — JSON object keyed by field key defined in org.crm_custom_fields
    custom_data      = Column(Text, nullable=True)

    # Soft-delete
    is_archived      = Column(Boolean, default=False)

    __table_args__ = (
        Index("ix_crm_contacts_org", "organization_id"),
        Index("ix_crm_contacts_stage", "organization_id", "stage"),
        Index("ix_crm_contacts_lead", "lead_id"),
    )


# ---------------------------------------------------------------------------
# CRMNote — Timeline notes for a CRM contact.
# Stored separately so they accumulate as a feed rather than replacing
# the main notes text field.
# ---------------------------------------------------------------------------
class CRMNote(Base):
    __tablename__ = "crm_notes"

    id          = Column(String, primary_key=True, default=gen_uuid)
    contact_id  = Column(String, ForeignKey("crm_contacts.id", ondelete="CASCADE"), nullable=False)
    author_id   = Column(String, ForeignKey("users.id"), nullable=True)
    content     = Column(Text, nullable=False)
    created_at  = Column(DateTime, default=datetime.utcnow)

    __table_args__ = (
        Index("ix_crm_notes_contact", "contact_id"),
    )


# ---------------------------------------------------------------------------
# PortalEvent — defensible buyer activity in the secure deal room.
#
# Checkpoint 4, Part 11. Distinct from ProposalView, which is a SESSION (opened
# at, duration, scroll depth). This is a DISCRETE ACT: they opened the demo,
# they downloaded the SOW, they accepted.
#
# ONLY EVENTS THE SERVER ACTUALLY OBSERVES.
# Every row here is written by a request that reached our backend carrying a
# valid token. We do not record "read the proposal" from scroll depth, "spent
# 8 minutes considering pricing" from a timer, or anything else the browser
# cannot prove. A sales team that learns one of these numbers is invented stops
# trusting all of them — so the cheap, impressive, unfalsifiable metrics are
# deliberately absent.
# ---------------------------------------------------------------------------

PORTAL_OPENED         = "portal_opened"
PORTAL_PROPOSAL_VIEWED = "proposal_viewed"
PORTAL_DEMO_OPENED    = "demo_opened"
PORTAL_DOC_OPENED     = "document_opened"
PORTAL_DOC_DOWNLOADED = "document_downloaded"
PORTAL_LINK_OPENED    = "link_opened"
PORTAL_ACCEPTED       = "proposal_accepted"
PORTAL_DECLINED       = "proposal_declined"
PORTAL_CHANGE_REQUESTED = "change_requested"
PORTAL_EVENT_TYPES = (PORTAL_OPENED, PORTAL_PROPOSAL_VIEWED, PORTAL_DEMO_OPENED,
                      PORTAL_DOC_OPENED, PORTAL_DOC_DOWNLOADED, PORTAL_LINK_OPENED,
                      PORTAL_ACCEPTED, PORTAL_DECLINED, PORTAL_CHANGE_REQUESTED)

PORTAL_EVENT_LABELS = {
    PORTAL_OPENED:           "Opened the portal",
    PORTAL_PROPOSAL_VIEWED:  "Viewed the proposal",
    PORTAL_DEMO_OPENED:      "Opened the demo",
    PORTAL_DOC_OPENED:       "Opened a document",
    PORTAL_DOC_DOWNLOADED:   "Downloaded a document",
    PORTAL_LINK_OPENED:      "Opened a link",
    PORTAL_ACCEPTED:         "Accepted the proposal",
    PORTAL_DECLINED:         "Declined the proposal",
    PORTAL_CHANGE_REQUESTED: "Requested a change",
}


class PortalEvent(Base):
    __tablename__ = "portal_events"

    id          = Column(String, primary_key=True, default=gen_uuid)
    proposal_id = Column(String, ForeignKey("proposals.id", ondelete="CASCADE"),
                         nullable=False, index=True)
    # Denormalised so the opportunity timeline and the manager pipeline can read
    # buyer activity without joining through proposals on every row.
    opportunity_id = Column(String, ForeignKey("opportunities.id", ondelete="CASCADE"),
                            nullable=True, index=True)
    token_id    = Column(String, ForeignKey("proposal_tokens.id", ondelete="SET NULL"),
                         nullable=True)

    event_type  = Column(String, nullable=False)   # PORTAL_EVENT_TYPES
    # Which block/resource, when the event is about one. Never a file's bytes.
    block_id    = Column(String, nullable=True)
    label       = Column(String, nullable=True)    # "Demo site", "Statement of work"

    # The version the buyer was actually looking at. Without this, activity on a
    # superseded proposal becomes indistinguishable from activity on the current
    # one the moment a v2 is issued.
    proposal_version = Column(Integer, nullable=True)

    # Identity as far as we can honestly claim it: which token was used, and
    # therefore which recipient we sent it to. NOT proof of who held the device.
    recipient_email = Column(String, nullable=True)
    # Coarse only. No raw IP is stored — it is a personal identifier we have no
    # need for, and storing it to display "opened from Dallas" is not worth it.
    user_agent_family = Column(String, nullable=True)

    occurred_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    __table_args__ = (
        Index("ix_portal_events_prop_time", "proposal_id", "occurred_at"),
        Index("ix_portal_events_opp_time", "opportunity_id", "occurred_at"),
    )
