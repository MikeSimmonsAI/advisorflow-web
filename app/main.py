"""
BookaBoost Web - Main Application Entry Point

Run locally:
    uvicorn app.main:app --reload --port 8000

Deploy target: Render or Railway (see DEPLOY.md)
Required env vars: DATABASE_URL, JWT_SECRET, ENCRYPTION_KEY, BOOKING_BASE_URL
"""

import asyncio
import time
import os

import logging

from dotenv import load_dotenv
load_dotenv()  # Load .env before any app imports read os.environ

from fastapi import Depends, FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from sqlalchemy import text as _text
from app.deps import engine
from app.models.models import Base
# EVERY model module, registered on that same Base, in ONE place.
#
# This import is REQUIRED and is not decorative: Base.metadata.create_all()
# below only creates tables whose module has been imported, so dropping this
# line makes whole families of tables silently never appear. The individual
# imports and the reasoning for each now live in app/models/registry.py, so
# that the test suite - which never imports this file - can register the same
# set instead of keeping a second copy that drifts.
import app.models.registry  # noqa: F401  (imported for side effects)
from app.services.entitlements import require_feature  # noqa: E402
# The SECOND gate pair. require_feature asks whether the customer may USE a
# service; require_capability asks whether this organization may ADMINISTER the
# infrastructure behind it AND whether this particular administrator holds it.
from app.services.capabilities import require_capability  # noqa: E402
from app.routers import (
    auth_router, leads_router, sms_router, admin_router,
    cadence_router, email_router, calendar_router, notification_router,
    settings_router, templates_router, ai_router, outcomes_router, microsoft_router,
    compliance_router, audit_log_router, sample_data_router,
    health_router, workqueue_router, campaign_router,
    google_contacts_router, availability_router, voice_router,
    concierge_router,
)
from app.routers.objection_router import router as objection_router
from app.routers import onboarding_router, ai_conversation_router, cadence_template_router, auto_send_router, org_settings_router
from app.routers import proposal_router
from app.routers import reports_router, crm_router, crm_inbound_router
from app.routers.crm_native_router import router as crm_native_router
from app.routers.survey_router import router as survey_router
from app.routers.visit_survey_router import router as visit_survey_router
from app.routers.pipeline_router import router as pipeline_router
from app.routers.tier_definitions_router import router as tier_definitions_router
from app.routers.dlc_router import router as dlc_router
from app.routers.case_file_router import router as case_file_router
from app.routers.social_webhooks_router import router as social_webhooks_router
from app.routers.fiber_leads_router import router as fiber_leads_router
from app.routers.setup_router import router as setup_router
from app.routers.contacts_router import router as contacts_router
from app.routers.compose_router import router as compose_router
from app.routers.timeline_router import router as timeline_router
from app.routers.activity_router import router as activity_router
from app.routers.branding_router import router as branding_router
from app.routers.god_router import router as god_router
from app.routers.god_diagnostics_calendar import router as god_calendar_diag_router
# One record at a time, dry-run first, communicating with nobody. See the
# module docstring for why the ordinary cancel flow is the wrong tool here.
from app.routers.god_maintenance_router import router as god_maintenance_router
from app.routers.god_sms_trace_router import router as god_sms_trace_router
from app.routers.god_sms_consent_router import router as god_sms_consent_router
from app.routers.god_access_setup_router import router as god_access_setup_router
# Checkpoint 6 control plane: sales operations, Won -> Customer provisioning,
# implementation lifecycle and the control-plane audit view. Separate module
# from god_router so the whole Checkpoint 6 surface reads as one thing.
from app.routers.god_ops_router import router as god_ops_router
from app.routers.god_relay_router import router as god_relay_router
from app.routers.god_launch_board_router import router as god_launch_board_router
# Pricing floors and compensation plans — the owner's commercial control panel.
# Separate module from god_router because it configures COMMERCIAL POLICY rather
# than operating on records, and because payroll configuration is worth being
# able to find, review and reason about in one file.
from app.routers.god_pricing_router import router as god_pricing_router
# Customer SaaS billing configuration — the brand-scoped plan catalogue, the
# brand's billing policy, and the revenue those produced. A separate module
# from god_pricing_router because they are two different economic objects that
# key on the same three words: that one configures what a SALESPERSON earns on
# a one-time package, this one configures what a CUSTOMER pays every month.
from app.routers.god_billing_router import router as god_billing_router
# The brand CATALOGUE: recurring add-ons and one-time products/services — what
# a brand sells ALONGSIDE the subscription. Separate from god_billing_router
# because a tier is what the customer IS and an add-on is something they also
# have, and collapsing the two would let an add-on be bought as a base plan.
from app.routers.god_catalog_router import router as god_catalog_router
# GOD MODE -> MANAGE ACCESS. One person, every context, corrected in place.
# Separate module from god_router deliberately: these are the platform's
# identity-provisioning routes and burying them at the bottom of 2,500 lines of
# diagnostics would hide the most consequential surface on the control plane.
from app.routers.god_access_router import router as god_access_router
# THE ADVISORFLOW MASTER LEAD DATABASE. The one router in the codebase that
# reads across tenants on purpose, which is exactly why it is its own module
# and every route in it is require_god. No customer-facing router imports
# `master_contact_models`; a customer's isolation does not depend on a filter
# being remembered here, because a customer cannot reach this router at all.
from app.routers.god_master_router import router as god_master_router
# THE DEMO SUITE. Two routers: the presenter's, gated by the `demo_suite`
# capability over a brand, and the owner's, for building the environments.
# NOT mounted under /demo - that prefix belongs to the APP_ENV=demo deployment
# and every one of its routes 404s outside it, deliberately.
from app.routers.demo_suite_router import router as demo_suite_router
from app.routers.demo_suite_router import god_router as god_demo_suite_router
# TRAINING. The learner's routes take no user id at all - the subject is always
# the caller - and the owner's routes assign and report readiness.
from app.routers.training_router import router as training_router
from app.routers.training_router import god_router as god_training_router
from app.routers.customer_lifecycle_router import router as customer_360_router
# Compensation Command Center — what the pricing/comp rules PRODUCED, and the
# settlement of it. Deliberately a separate module from god_pricing_router:
# that one defines the rules, this one reads the ledger they filled and pays it.
from app.routers.compensation_router import router as compensation_router
# Platform overview + brand/customer context selection for the platform owner.
# Separate from god_router because it is about WHERE the owner is operating,
# not what they are operating on.
from app.routers.platform_context_router import router as platform_context_router
# Customer provisioning: create, locate, staff, entitle, review, activate.
from app.routers.customers_router import router as customers_router
from app.routers.launch_router import router as launch_router
# Custom commercial agreements: the arrangements a catalogue cannot express
# (revenue share, hybrid, quoted), their terms and settlement readiness, and
# the onboarding milestone overrides that let a step completed before this
# workflow existed be recorded honestly. T2 stays authoritative commerce; this
# references it and never restates it.
from app.routers.commercial_router import router as commercial_router
# The customer launch experience: the configuration behind the branded
# onboarding shell, and the internal read-only preview of it. One shell at the
# platform layer, configured per industry, per brand and per customer — never a
# page per customer.
from app.routers.launch_experience_router import router as launch_experience_router
# Deal → billing: the join between what was sold and what gets charged.
from app.routers.deal_billing_router import router as deal_billing_router
# Seller-assisted catalogue sales. Sits on the SALES surface for the same
# reason deal billing does: a rep selling an add-on should not need God Mode.
# It runs the same catalog_purchase engine the customer's own Billing page
# uses, so a seller cannot produce an outcome the customer could not.
from app.routers.sales_catalog_router import router as sales_catalog_router
from app.routers.deal_builder_router import router as deal_builder_router
from app.routers.sales_team_router import router as sales_team_router
from app.routers.team_app_router import router as team_app_router
from app.routers.team_board_router import router as team_board_router
from app.routers.restland_bookit_router import router as restland_bookit_router
from app.routers.launcher_router import router as launcher_router
from app.routers.sales_demo_requests_router import router as sales_demo_requests_router
from app.routers.launch_router import god_router as launch_god_router
# Per-brand launch programme. Addressed by BRAND, not by customer, which is
# why it is its own router rather than another path under /god/launch.
from app.routers.launch_router import template_router as launch_template_router
from app.routers.email_tracking_router import router as email_tracking_router
from app.routers.billing_router import router as billing_router
from app.routers.lead_scraper_router import router as lead_scraper_router
from app.routers.sales_router import router as sales_router
from app.routers.sales_scheduling_router import router as sales_scheduling_router
from app.routers.calendar_connections_router import router as calendar_connections_router
from app.routers.sales_proposal_router import router as sales_proposal_router
from app.routers.sales_manager_router import router as sales_manager_router
from app.routers.integrations_router import router as integrations_router
# Retell voice lifecycle webhooks. A separate module from voice_router (the
# legacy Twilio voice stack), which stays fail-closed and untouched.
from app.routers.voice_webhooks_router import router as voice_webhooks_router
from app.routers.demo_router import router as demo_router
from app.routers.import_batch_router import router as import_batch_router
from app.routers.intake_router import router as intake_router
# RESTORED: dropped by the feature/lead-import-intelligence merge. Without it
# the entire qualification API - /qualification/preview, /qualification/lead/{id},
# /qualification/vocabulary and the organization rules CRUD - answers 404, and
# the God Mode Lead Qualification screen has nothing to call.
from app.routers import qualification_router  # noqa: E402
# WHOLESALE REAL ESTATE — a PLATFORM module, not a brand's feature.
#
# Two routers, one prefix (/wholesale) and one feature key
# (`wholesale_real_estate` in app/services/entitlements.py). Split by side of
# the deal: acquisition (properties, sellers, enrichment, analysis, offers,
# approvals, documents) and disposition (buyers, buy boxes, matching, outreach,
# assignment). Every route in both is gated by require_tenant_user AND
# require_feature, and every write additionally by require_not_observation.
#
# Nothing here is EvoSys-Pro-specific or BookaBoost-specific: a brand switches
# the module on per customer organization, and the code is shared. See
# app/models/wholesale_models.py for why the seller is a Lead rather than a
# second contact database.
from app.routers.wholesale_router import router as wholesale_router  # noqa: E402
from app.routers.wholesale_buyers_router import router as wholesale_buyers_router  # noqa: E402
from app.routers.wholesale_contact_lookup_router import router as wholesale_contact_lookup_router  # noqa: E402
from app.routers.wholesale_funding_router import router as wholesale_funding_router  # noqa: E402
from app.routers.wholesale_exceptions_router import router as wholesale_exceptions_router  # noqa: E402
from app.routers.wholesale_files_router import router as wholesale_files_router  # noqa: E402
# Phase 5. The investor room and the seller page. TWO routers from one module:
# `wholesale_rooms_router` carries the same gates as the rest of the module,
# `wholesale_rooms_public` carries none because the token in the URL is the
# entire authorisation — see that file's docstring for why they are not one.
from app.routers.wholesale_rooms_router import router as wholesale_rooms_router  # noqa: E402
from app.routers.wholesale_rooms_router import public_router as wholesale_rooms_public  # noqa: E402
# Phase 5. Contract templates, the document lifecycle and signature
# requests, plus the ready-made starter contracts (wholesale_contract_docs).
from app.routers.wholesale_contracts_router import router as wholesale_contracts_router  # noqa: E402
# Phase 7. EvoSense Acquisition Engine - strategies, discovery, cost-aware
# enrichment and seller intelligence BEFORE a deal exists. Same feature gate.
from app.routers.evosense_router import router as evosense_router  # noqa: E402
from app.routers.source_feed_router import router as source_feed_router  # noqa: E402
from app.routers.esign_webhook_router import router as esign_webhook_router  # noqa: E402
from app.routers.esign_public_router import router as esign_public_router  # noqa: E402
from app.routers.esign_owner_router import router as esign_owner_router  # noqa: E402
from app.routers.client_growth_router import router as client_growth_router  # noqa: E402
from app.routers.client_growth_router import god_router as client_growth_god_router  # noqa: E402
from app.routers.client_growth_router import public_router as client_growth_public_router  # noqa: E402
# Executive Suite — brand-scoped read-only portal for brand executives.
# Separate from god_router (owner control plane) and sales_router (brand sales
# workspace). No tenant Layout; no god controls; no cross-brand visibility.
from app.routers.executive_router import router as executive_router
# Executive Workspace — deal-room content for customer organizations.
from app.routers.exec_workspace_router import router as exec_workspace_router
# Support Intelligence — the customer's Help & Support surface and the God
# support command centre. Both consume the SAME engine (diagnostics, fixer,
# ticketing, SLA, correlation); the brand supplies only the name on the front.
from app.routers.support_router import router as support_router
from app.routers.god_support_router import router as god_support_router
# Mobile device support: push registration and the upload capability probe.
# Additive only — it adds routes under /me and changes none.
from app.routers.device_router import router as device_router
# THE AI WORKFORCE. Two routers, two authorities, ONE engine — the same shape
# Support Intelligence uses, and for the same reason.
#
# `workforce_router` (/workforce) is the CUSTOMER surface: Your AI Team, the
# work queue, handoffs, performance. No route accepts an organization id, so
# the tenant boundary is a property of the signatures rather than a filter
# every route has to remember.
#
# `god_workforce_router` (/god/workforce) EXTENDS GOD MODE and is not a second
# root — every route is `require_god`, the same guard the rest of the control
# plane uses. It administers PLATFORM CAPABILITY: the job library, the tool
# registry, activation staging, the kill switch, brand offerings, evaluation
# and simulation. It deliberately does not operate each customer's business
# configuration, which belongs on the customer's own screen.
#
# Deliberately NOT behind require_feature(): the workforce's own entitlement is
# answered per employee inside the engine, and a customer whose plan is missing
# a flag must still be able to see that their AI team is switched off rather
# than meet a 402 on the page that would tell them.
from app.routers.workforce_router import router as workforce_router
from app.routers.god_workforce_router import router as god_workforce_router
# AI Workforce Operations (T7) — the customer's operational console and the
# God-only platform state. Read-and-control only: there is no route here that
# makes an AI employee send anything, and every capability it exposes is
# disabled by default (AI_OPERATIONS_ENABLED unset).
#
# T7 SITS ON TOP OF THE ENGINE ABOVE, it does not compete with it. T6 decides
# who an employee is, what it may do and whether it may run; T7 is how an
# authorized employee reaches the world. Every workforce concept crosses into
# T7 through app/services/ai_operations/contracts.py, which until this commit
# resolved those imports to a DECLARED fallback because T6 was not on main
# yet. Both layers are now present, so that boundary loads the real thing —
# which is the arrangement T7 was written for, not a new one.
from app.routers.ai_operations_router import god_router as ai_operations_god_router
from app.routers.ai_operations_router import router as ai_operations_router
# AI Workforce DEPLOYMENT (T8) — how a brand OFFERS an AI employee and a
# customer HIRES, CONFIGURES, ACTIVATES, PAUSES and RETIRES one.
#
# T6 is the engine, T7 is its reach, and T8 is the product wrapped around both.
# It creates nothing that can act: an employee it provisions starts `draft` and
# `off`, the enclosing scopes are off, and the commercial gate it consults is
# T2's own — so a deployment can be prepared without anything becoming
# reachable. It adds no environment switch of its own, which is what keeps the
# dark-launch assertions T6 and T7 shipped describing the whole system.
#
# `ai_deployment_router` (/ai-workforce) is the CUSTOMER surface and takes no
# organization id, for the same reason `workforce_router` does not.
# `god_ai_deployment_router` (/god/ai-workforce) EXTENDS GOD MODE — every route
# is `require_god`, and it administers brand terms and deployment state rather
# than any customer's own configuration.
from app.routers.ai_deployment_router import router as ai_deployment_router
from app.routers.god_ai_deployment_router import router as god_ai_deployment_router
from app.routers.workforce_intelligence_router import (
    brand_router as ai_workforce_intelligence_brand_router)
from app.routers.workforce_intelligence_router import (
    god_router as ai_workforce_intelligence_god_router)
from app.routers.workforce_intelligence_router import (
    router as ai_workforce_intelligence_router)

_DEBUG = os.environ.get("DEBUG", "").lower() in ("1", "true", "yes")

# Every naive (UTC) datetime leaving the API is marked UTC ("...Z"); browsers
# otherwise read it as local time (5h wrong in Central). app/utils/time_fmt.py.
from app.utils.time_fmt import install_utc_json as _install_utc_json  # noqa: E402
_install_utc_json()

app = FastAPI(
    title="BookaBoost",
    version="0.1.0-phase1",
    # Hide /docs and /redoc in production so the API surface isn't discoverable.
    # Set DEBUG=true in the Render env vars on staging if you need Swagger UI.
    docs_url="/docs" if _DEBUG else None,
    redoc_url="/redoc" if _DEBUG else None,
    openapi_url="/openapi.json" if _DEBUG else None,
)

# ── Rate limiter (slowapi) ────────────────────────────────────────────────────
from app.limiter import limiter
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)


# ── Unhandled errors must still LOOK like errors ─────────────────────────────
# Without this, an uncaught exception is re-raised by Starlette's outermost
# error middleware, which sits ABOVE CORSMiddleware - so the 500 reaches the
# browser carrying no Access-Control-Allow-Origin header, the browser refuses
# to hand it to the page, and `fetch` rejects. The frontend's only honest
# reading of a rejected fetch is "Unable to reach the server", so every
# server-side crash was reported to users as a connection problem. A wrong
# column name in a CSV and a dead backend produced the identical message, and
# people went looking at their wifi.
#
# Returning a real JSONResponse keeps the exception INSIDE the middleware
# stack, so the CORS headers are applied and the browser lets the page read
# the status. The traceback is still logged in full; only the client-facing
# body is generic, because an exception message can carry internals.
def _error_reference() -> str:
    """A short id printed BOTH in the log line and in the response, so a
    customer's "it said reference 3f9c1a2b" finds the exact traceback."""
    import secrets
    return secrets.token_hex(4)


def _server_error_body(ref: str) -> dict:
    return {"detail": "Something went wrong on our end. The error has been logged "
                      "(reference %s)." % ref,
            "reference": ref}


@app.exception_handler(Exception)
async def _unhandled_exception_handler(request: Request, exc: Exception):
    ref = _error_reference()
    logging.getLogger(__name__).exception(
        "unhandled error [ref=%s] on %s %s", ref, request.method, request.url.path)
    return JSONResponse(status_code=500, content=_server_error_body(ref))


# ── Security headers middleware ───────────────────────────────────────────────
# Injected on every response. These headers harden the app against clickjacking,
# MIME sniffing, info leakage, and cross-origin data access.
class RequestContextMiddleware:
    """Publish the current request so lead_scope can read the workspace header.

    P0 put every lead query behind one function precisely so there would be one
    place to change. The context switcher adds one input to that function -
    which workspace this request selected - and threading it through the
    forty-five call sites would have thrown that property away, with the site
    that forgot failing silently rather than loudly.

    RAW ASGI, NOT BaseHTTPMiddleware, AND THAT IS THE WHOLE POINT.
    BaseHTTPMiddleware runs the rest of the app in a SEPARATE anyio task, and a
    ContextVar set in its `dispatch` does not reach the endpoint. Written that
    way first, this silently did nothing: the list route worked because it
    passes `request=` explicitly, and every by-id route fell back to the legacy
    tenant and 404'd on the caller's own lead. A plain ASGI class runs the
    downstream app in THIS task, so the value is there for the endpoint and for
    the threadpool call that anyio spawns for a sync route.

    It carries no authority: the header it exposes is a REQUEST for a workspace,
    and workspace_access refuses it unless an active membership backs it.
    """
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        from app.services import request_context
        token = request_context.set_current_request(Request(scope, receive=receive))
        try:
            await self.app(scope, receive, send)
        finally:
            request_context.reset_current_request(token)


# ── Security headers middleware ───────────────────────────────────────────────
# The exact header set, kept as data so the test suite can assert on it rather
# than re-typing the strings. Byte values because that is what ASGI carries.
SECURITY_HEADERS: tuple[tuple[bytes, bytes], ...] = (
    # Force HTTPS for 1 year; include subdomains so the whole domain is covered.
    # preload is intentionally omitted — see hstspreload.org before adding it.
    (b"strict-transport-security", b"max-age=31536000; includeSubDomains"),
    # Prevent the app from being embedded in iframes (clickjacking)
    (b"x-frame-options", b"DENY"),
    # Stop browsers from sniffing content types (MIME confusion attacks)
    (b"x-content-type-options", b"nosniff"),
    # Don't send Referer header to third-party sites
    (b"referrer-policy", b"strict-origin-when-cross-origin"),
    # Disable potentially dangerous browser features
    (b"permissions-policy", b"camera=(), microphone=(), geolocation=(), payment=()"),
)

# Server fingerprint header Uvicorn/Starlette adds by default. Stripped.
_STRIPPED_HEADERS = (b"server",)


class SecurityHeadersMiddleware:
    """Adds the security headers to every response. Raw ASGI, deliberately.

    WHY IT IS NO LONGER A BaseHTTPMiddleware.

    This ran on 100% of traffic - every API call, every CORS preflight, every
    `/ping`. BaseHTTPMiddleware implements `call_next` by starting an anyio task
    group and piping the downstream app's ASGI messages through a pair of memory
    object streams, then wrapping the result in a StreamingResponse. That is a
    task, two streams and a response object allocated per request, to set five
    constant headers and delete one.

    The backend was restarting out of memory on a 512 MB instance with a ~306 MB
    import-time baseline, so per-request allocation on the universal path was
    worth removing rather than explaining. A plain ASGI class edits the header
    list on the `http.response.start` message in place and allocates nothing
    else. The behaviour is identical and `test_security_headers.py` asserts it
    header by header, including on the 500 path and on preflights.

    The same reasoning is written out at length on RequestContextMiddleware
    above, for a different reason (ContextVars do not survive the task hop).
    Both are raw ASGI now; neither should be converted back.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                headers = [
                    (k, v) for (k, v) in message.get("headers", [])
                    if k.lower() not in _STRIPPED_HEADERS
                ]
                present = {k.lower() for (k, _v) in headers}
                headers.extend(
                    (k, v) for (k, v) in SECURITY_HEADERS if k not in present
                )
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_with_headers)


app.add_middleware(SecurityHeadersMiddleware)
# Added LAST, so Starlette runs it FIRST - the request must be published before
# any route or dependency that reads the selected workspace runs.
app.add_middleware(RequestContextMiddleware)

ALLOWED_ORIGINS = [
    "https://advisorflow-frontend.onrender.com",
    "https://advisorflow-booking.vercel.app",
    "https://bookaboost.com",
    "https://www.bookaboost.com",
    "https://bookaboost.live",
    "https://www.bookaboost.live",
    "https://app.bookaboost.live",
    "https://evosyspro.live",
    "https://www.evosyspro.live",
    "https://app.evosyspro.live",
    "https://voltmarketing.live",
    "https://www.voltmarketing.live",
    "https://coverage.voltmarketing.live",
    "http://localhost:5173",
    "http://localhost:5174",
    "http://localhost:3000",
]
# A STAGING (or other non-production) frontend declares its own origin here,
# comma separated. Unset in production, so the list above is unchanged there.
ALLOWED_ORIGINS += [o.strip().rstrip("/") for o in (os.environ.get("CORS_EXTRA_ORIGINS") or "").split(",")
                    if o.strip().startswith("https://")]

# ── EVERY HEADER THE BROWSER IS ALLOWED TO SEND ─────────────────────────────
#
# THIS LIST IS LOAD-BEARING AND IT FAILED SILENTLY ONCE. When the workspace
# work added X-Workspace-Id to every request the client makes, this list was
# not updated. Starlette's CORSMiddleware answers a preflight naming an
# unlisted header with 400 "Disallowed CORS headers" - a non-2xx - so the
# browser reported:
#
#   Response to preflight request doesn't pass access control check:
#   It does not have HTTP ok status.
#
# and then net::ERR_FAILED. The request never left the browser. The server
# never saw it, never refused it, and had nothing to log. From the page's side
# every call to the API simply rejected, which is why one advisor saw an empty
# dashboard and a screen telling him he had no access to his own workspace: the
# guard read a rejected fetch as a refusal, and the refusal had never happened.
#
# The trap is that this breaks ONLY for the people who send the new header.
# Anybody without a workspace selected - the owner in God Mode, a brand-sales
# user, anyone testing before the header was set - kept working perfectly, so
# the failure looked like a permissions bug affecting one person rather than a
# transport bug affecting one header.
#
# So the header is no longer typed twice. It comes from the same constant the
# server reads it with, and Gate 34 asserts that every custom header the
# frontend client sends appears here.
from app.services.workspace_access import WORKSPACE_HEADER
from app.services.workspace_location import LOCATION_HEADER as WORKSPACE_LOCATION_HEADER

from app.services.session_service import CLIENT_HEADERS as _CLIENT_HEADERS

BROWSER_HEADERS = [
    "Authorization", "Content-Type", "Accept", "Origin",
    "X-Org-Override", "X-Brand-Override",
    WORKSPACE_HEADER,
    WORKSPACE_LOCATION_HEADER,   # X-Workspace-Location (workspace-level entitlements)
    # Replay protection on god-only writes (Control Room launch board). Unlisted, the
    # cross-origin preflight fails and the browser never sends the write at all.
    "Idempotency-Key",
    # The device-description headers per-device sessions read. A NATIVE app is
    # not subject to CORS and would work without them being listed — which is
    # exactly why they are listed. The moment the web client adopts one, an
    # unlisted header turns every request into a preflight failure the server
    # never sees and cannot log, which is the trap the paragraph above records
    # X-Workspace-Id falling into. Listing them now costs nothing and removes
    # the trap in advance.
    *_CLIENT_HEADERS,
]

class ServerErrorInsideCORSMiddleware:
    """Turn an unhandled exception into a JSON 500 INSIDE the CORS layer.

    `@app.exception_handler(Exception)` above is not enough on its own:
    Starlette hands handlers for `Exception` to ServerErrorMiddleware, which is
    the OUTERMOST layer - above CORSMiddleware - so its 500 still left without
    Access-Control-Allow-Origin, the browser refused to show it to the page,
    and every server crash (e.g. a failed lead delete) reached the user as
    "Unable to reach the server ... it may be restarting". Registered before
    CORSMiddleware, this middleware is INSIDE it, so the 500 carries the CORS
    headers and the page can read the real status. If the response had already
    started, the exception is re-raised unchanged.
    """
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        started = False

        async def _send(message):
            nonlocal started
            if message.get("type") == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, receive, _send)
        except Exception:  # noqa: BLE001
            if started:
                raise
            ref = _error_reference()
            logging.getLogger(__name__).exception(
                "unhandled error [ref=%s] on %s %s", ref, scope.get("method"), scope.get("path"))
            resp = JSONResponse(status_code=500, content=_server_error_body(ref))
            await resp(scope, receive, send)


app.add_middleware(ServerErrorInsideCORSMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=BROWSER_HEADERS,
)


class ClientIPFromEdgeMiddleware:
    """THE CALLER'S REAL ADDRESS, from the edge that saw it.

    Production traffic reaches uvicorn through Cloudflare and Render's proxy
    (responses carry CF-RAY / Server: cloudflare). Uvicorn trusts forwarding
    headers only from 127.0.0.1, so `request.client.host` was the proxy's
    address for EVERY visitor. Everything keyed on it was quietly wrong:
      * the public-intake rate limit (slowapi, get_remote_address) was ONE
        budget shared by every visitor - a busy campaign could 429 real
        demo requests;
      * the login throttle (IP + email) degraded to per-email;
      * session and OAuth audit rows recorded the proxy, not the person.

    Cloudflare sets CF-Connecting-IP to the address it accepted the connection
    from and overwrites any copy a client sends, so it is the trustworthy
    source. Only a syntactically valid IP is accepted; without the header
    (local development, tests) nothing changes.
    """
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") in ("http", "websocket"):
            for k, v in scope.get("headers") or ():
                if k == b"cf-connecting-ip":
                    ip = _valid_ip(v.decode("latin-1").strip())
                    if ip:
                        port = (scope.get("client") or (None, 0))[1]
                        scope = dict(scope, client=(ip, port))
                    break
        await self.app(scope, receive, send)


def _valid_ip(value: str):
    import ipaddress
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        return None


class SlowRequestLogMiddleware:
    """One log line per SLOW request: method, path (no query string - it can
    carry tokens), status and milliseconds. Render keeps the logs; this makes
    "the app felt slow at 2pm" answerable. Threshold SLOW_REQUEST_MS (2000)."""
    def __init__(self, app):
        self.app = app
        try:
            self.threshold = float(os.environ.get("SLOW_REQUEST_MS") or 2000)
        except ValueError:
            self.threshold = 2000.0

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        import time as _t
        t0 = _t.perf_counter()
        status = {"code": None}

        async def _send(message):
            if message.get("type") == "http.response.start":
                status["code"] = message.get("status")
            await send(message)
        try:
            await self.app(scope, receive, _send)
        finally:
            ms = (_t.perf_counter() - t0) * 1000
            if ms >= self.threshold:
                logging.getLogger("slow_request").warning(
                    "slow request %.0f ms %s %s -> %s", ms, scope.get("method"), scope.get("path"),
                    status["code"])


app.add_middleware(SlowRequestLogMiddleware)

# PUBLIC WHOLESALE WEBSITE on its own hostname (wholesale.evosyspro.live, whose
# DNS points at this service). On that host only the site's pages and its form
# exist; elsewhere the site's routes 404. See wholesale_public_site_router.py.
from app.routers import wholesale_public_site_router  # noqa: E402
app.add_middleware(wholesale_public_site_router.WholesaleSiteHostMiddleware)

# Added LAST so it runs FIRST: every other middleware and the rate limiter see
# the real address.
app.add_middleware(ClientIPFromEdgeMiddleware)

# ── Public compliance pages - registered FIRST so nothing else intercepts them.
# Required for Twilio A2P 10DLC campaign registration.

@app.get("/privacy-policy", response_class=HTMLResponse, include_in_schema=False)
def privacy_policy():
    return HTMLResponse(content="""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Privacy Policy - EvoSys Pro</title>
<style>
  body{font-family:Arial,sans-serif;max-width:800px;margin:40px auto;padding:0 24px;color:#222;line-height:1.7}
  h1{color:#0a0a1a}h2{color:#1a2a4a;margin-top:32px;border-bottom:1px solid #ddd;padding-bottom:6px}
  .brand{color:#1565c0;font-weight:800}
</style>
</head>
<body>
<h1><span class="brand">EvoSys Pro</span> Privacy Policy</h1>
<p><strong>Last updated: August 2026</strong></p>
<p>This Privacy Policy describes how EVO Integrated Solutions LLC, operating as EvoSys Pro, collects, uses, and protects personal information in connection with our SMS appointment scheduling and outreach messaging program.</p>
<h2>Information We Collect</h2>
<p>We collect your name and mobile phone number when you voluntarily provide them to an EvoSys Pro advisor during an in-person consultation, phone inquiry, or scheduled appointment.</p>
<h2>How We Use Your Information</h2>
<p>We use your mobile phone number solely to send SMS messages related to appointment scheduling, reminders, and follow-up communications regarding services you have expressed interest in.</p>
<h2>SMS Messaging Program</h2>
<p>By providing your mobile phone number to an EvoSys Pro advisor, you consent to receive SMS text messages regarding your account, appointments, and related services. Message frequency varies. Standard message and data rates may apply.</p>
<p><strong>To opt out:</strong> Reply STOP to any message at any time.</p>
<p><strong>For help:</strong> Reply HELP to any message or contact us at support@evosyspro.live.</p>
<h2>Data Sharing</h2>
<p><strong>No mobile information will be shared with third parties or affiliates for marketing or promotional purposes. Your mobile opt-in data and consent will not be sold, rented, or transferred to any third party at any time.</strong></p>
<h2>Data Security</h2>
<p>We implement appropriate technical and organizational measures to protect your personal information against unauthorized access, alteration, disclosure, or destruction.</p>
<h2>Contact Us</h2>
<p>EVO Integrated Solutions LLC | DBA: EvoSys Pro | Dallas, TX | Email: support@evosyspro.live | evosyspro.live</p>
</body>
</html>""")


@app.get("/terms", response_class=HTMLResponse, include_in_schema=False)
@app.get("/terms-of-service", response_class=HTMLResponse, include_in_schema=False)
def terms_and_conditions():
    return HTMLResponse(content="""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Terms and Conditions - EvoSys Pro</title>
<style>
  body{font-family:Arial,sans-serif;max-width:800px;margin:40px auto;padding:0 24px;color:#222;line-height:1.7}
  h1{color:#0a0a1a}h2{color:#1a2a4a;margin-top:32px;border-bottom:1px solid #ddd;padding-bottom:6px}
  .brand{color:#1565c0;font-weight:800}
</style>
</head>
<body>
<h1><span class="brand">EvoSys Pro</span> SMS Program - Terms and Conditions</h1>
<p><strong>Last updated: August 2026</strong></p>
<p>These Terms and Conditions govern your participation in the EvoSys Pro SMS appointment scheduling and outreach messaging program, operated by EVO Integrated Solutions LLC.</p>
<h2>Program Description</h2>
<p>EVO Integrated Solutions LLC, operating as EvoSys Pro, operates an SMS messaging program to send appointment scheduling messages, reminders, and follow-up communications to customers and prospects who have provided their mobile phone number to an EvoSys Pro advisor.</p>
<h2>Consent to Receive Messages</h2>
<p>By providing your mobile phone number to an EvoSys Pro advisor, you consent to receive recurring SMS text messages related to your account, appointments, and related services. Consent is not required as a condition of any purchase.</p>
<h2>Message Frequency</h2>
<p>Message frequency varies. You may receive multiple messages per month.</p>
<h2>Message and Data Rates</h2>
<p><strong>Message and data rates may apply.</strong> Check with your mobile carrier for details.</p>
<h2>How to Opt Out</h2>
<p><strong>Reply STOP</strong> to any message at any time. You will receive one final confirmation and no further messages will be sent.</p>
<h2>How to Get Help</h2>
<p><strong>Reply HELP</strong> to any message, or contact EvoSys Pro: Email: support@evosyspro.live | evosyspro.live</p>
<h2>Carriers</h2>
<p>Mobile carriers are not liable for delayed or undelivered messages.</p>
<h2>Privacy</h2>
<p><strong>No mobile information will be shared with third parties or affiliates for marketing or promotional purposes at any time.</strong></p>
<p>See our full <a href="/privacy-policy">Privacy Policy</a> for complete details.</p>
<h2>Contact</h2>
<p>EVO Integrated Solutions LLC | DBA: EvoSys Pro | Dallas, TX | Email: support@evosyspro.live | evosyspro.live</p>
</body>
</html>""")


@app.get("/sms-consent-evidence", response_class=HTMLResponse, include_in_schema=False)
def sms_consent_evidence():
    return HTMLResponse(content="""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>SMS Consent Evidence - BookaBoost Pilot Client</title>
<style>
  body{font-family:Arial,sans-serif;max-width:900px;margin:40px auto;padding:0 24px;color:#222;line-height:1.7}
  h1{color:#0a0a1a}h2{color:#1a2a4a;margin-top:32px;border-bottom:2px solid #1565c0;padding-bottom:6px}
  .box{background:#f5f8ff;border:1px solid #c0d0ee;border-radius:8px;padding:20px 24px;margin:16px 0}
  .box p{margin:6px 0}
  .label{font-weight:700;color:#1a2a4a}
  .consent-text{background:#fff;border:2px solid #1565c0;border-radius:6px;padding:16px;margin:12px 0;font-size:15px}
  .checkbox-row{display:flex;align-items:flex-start;gap:10px;margin:10px 0}
  .checkbox-row input{margin-top:4px;width:16px;height:16px;flex-shrink:0}
  .step{background:#e8f0fe;border-left:4px solid #1565c0;padding:12px 16px;margin:12px 0;border-radius:0 6px 6px 0}
  table{width:100%;border-collapse:collapse;margin:12px 0}
  td,th{border:1px solid #ddd;padding:10px 14px;text-align:left}
  th{background:#1a2a4a;color:#fff}
</style>
</head>
<body>
<h1>SMS Consent Evidence</h1>
<p><strong>Business:</strong> BookaBoost Pilot Client — Funeral Services, Dallas, TX</p>
<p><strong>SMS Program:</strong> Appointment scheduling and follow-up outreach via Family Service Advisors</p>
<p><strong>Document purpose:</strong> This page documents all opt-in paths used for the A2P 10DLC SMS campaign and is provided for TCR campaign review purposes.</p>

<h2>Opt-In Path 1 — Website Form</h2>
<div class="box">
  <p class="label">How it works:</p>
  <p>Prospective customers visit the booking page and submit a contact form. The form includes an <strong>unchecked</strong> SMS consent checkbox that the user must actively check before submitting.</p>
  <p class="label">Form URL:</p>
  <p><a href="https://advisorflow-backend.onrender.com/book">https://advisorflow-backend.onrender.com/book</a></p>
  <p class="label">Consent language displayed on the form:</p>
  <div class="consent-text">
    <div class="checkbox-row">
      <input type="checkbox" disabled>
      <span>I agree to receive SMS text messages from our scheduling team regarding appointment scheduling and related services. Message frequency varies. Message and data rates may apply. Reply STOP to opt out at any time. Reply HELP for assistance. View our <a href="https://advisorflow-backend.onrender.com/privacy-policy">Privacy Policy</a> and <a href="https://advisorflow-backend.onrender.com/terms">Terms &amp; Conditions</a>.</span>
    </div>
  </div>
  <p><em>The checkbox is unchecked by default. The user must actively check it to provide consent. Form cannot be submitted without completing this field.</em></p>
</div>

<h2>Opt-In Path 2 — Verbal Consent (In-Person or Phone)</h2>
<div class="box">
  <p class="label">How it works:</p>
  <p>Family Service Advisors collect verbal consent from customers during in-person consultations, phone inquiries, or scheduled file review appointments.</p>
  <p class="label">Verbal disclosure script used by advisors:</p>
  <div class="step">
    "With your permission, we'd like to send you follow-up text messages regarding your appointment and our services. These messages are sent by our scheduling system and message and data rates may apply. You can opt out at any time by replying STOP. Do you consent to receive these text messages?"
  </div>
  <p class="label">Consent documentation:</p>
  <p>Advisor records verbal consent in the BookaBoost platform at the time of collection. The timestamp and advisor ID are logged in the system.</p>
</div>

<h2>Required Disclosures Present in Both Opt-In Paths</h2>
<table>
  <tr><th>Required Element</th><th>Present</th><th>Location</th></tr>
  <tr><td>Business name identified</td><td>✅ Yes</td><td>Both paths</td></tr>
  <tr><td>Message frequency disclosure</td><td>✅ Yes</td><td>Both paths</td></tr>
  <tr><td>Message and data rates may apply</td><td>✅ Yes</td><td>Both paths</td></tr>
  <tr><td>STOP opt-out instruction</td><td>✅ Yes</td><td>Both paths</td></tr>
  <tr><td>HELP instruction</td><td>✅ Yes</td><td>Both paths</td></tr>
  <tr><td>Privacy Policy link</td><td>✅ Yes</td><td>Website form + below</td></tr>
  <tr><td>Terms &amp; Conditions link</td><td>✅ Yes</td><td>Website form + below</td></tr>
  <tr><td>Checkbox unchecked by default</td><td>✅ Yes</td><td>Website form</td></tr>
  <tr><td>No third-party data sharing</td><td>✅ Yes</td><td>Privacy Policy</td></tr>
</table>

<h2>Legal Pages</h2>
<div class="box">
  <p><strong>Privacy Policy:</strong> <a href="https://advisorflow-backend.onrender.com/privacy-policy">https://advisorflow-backend.onrender.com/privacy-policy</a></p>
  <p><strong>Terms &amp; Conditions:</strong> <a href="https://advisorflow-backend.onrender.com/terms">https://advisorflow-backend.onrender.com/terms</a></p>
</div>

<h2>Contact</h2>
<div class="box">
  <p><strong>BookaBoost</strong></p>
  <p>Dallas, TX</p>
  <p>Phone: 469-553-7417 | Email: info@bookaboost.com</p>
</div>
</body>
</html>""")


# ── Public health / keep-alive endpoints (no auth required) ─────────────────
@app.get("/ping")
def ping():
    """Unauthenticated liveness probe. Used by the frontend keep-alive interval
    and external uptime monitors to prevent Render free-tier sleep."""
    return {"status": "ok"}


# ── Public endpoint for landing page demo requests (no auth required)
@app.get("/leads/demo-request")
def demo_request_docs():
    return {"message": "POST to this endpoint to submit a demo request"}


# ── All app routers
app.include_router(auth_router.router)
# Sign in with Google (#430). Inert (404 / enabled:false) until GOOGLE_SIGNIN_* is configured.
from app.routers.google_signin_router import router as google_signin_router  # noqa: E402
app.include_router(google_signin_router)
app.include_router(timeline_router)   # before leads_router — prevents /{lead_id} catch-all from shadowing /activity
app.include_router(leads_router.router)
app.include_router(sms_router.router)
# Read-only: what the composer may do with a lead, and the exact body it would
# send. Registered next to sms_router because it answers for the same send path.
app.include_router(compose_router)
app.include_router(admin_router.router)
# ── ENTITLEMENTS, ACTUALLY ENFORCED ────────────────────────────────────────
#
# `entitlements.FEATURES` registers twenty-two keys. Until now THREE of them
# were enforced anywhere in the application — campaigns, crm, case_files — so
# an organization configured with no features at all was refused on those
# three routers and served everything else normally: its lead book, its user
# administration, its reports, its imports, its cadence, its audit log, its
# tier configuration. Proven live against a zero-feature customer.
#
# Gated at include time, one key per router, and only for routers whose whole
# surface is that one customer module. Deliberately NOT gated:
#   * sms / voice / email routers  - they carry unauthenticated PROVIDER
#     WEBHOOKS (delivery receipts, inbound calls). A gate needing a signed-in
#     user would turn every carrier callback into a 403.
#   * crm_router                   - carries /crm/inbound/{org_id}, which is
#     authenticated by a per-organization API key, not by a user session.
#   * org_settings_router          - every customer surface reads its own
#     vocabulary and tier configuration from it, including a customer with no
#     modules enabled. Gating it would blank the app's own words.
#   * admin_router                 - mixed: /admin/users is `users`,
#     /admin/dashboard is `master_dashboard`, /admin/leads is `leads`. Gated
#     per route inside that file instead.
app.include_router(cadence_router.router,
                   dependencies=[Depends(require_feature("cadences"))])
app.include_router(email_router.router)
app.include_router(calendar_router.router)
app.include_router(notification_router.router)
app.include_router(settings_router.router)
app.include_router(templates_router.router)
app.include_router(ai_router.router)
app.include_router(concierge_router.router)
# PUBLIC WEBSITE INTAKE, server-to-server. A brand's marketing site posts its
# own form answers here; the configured destination decides which customer
# workspace they land in. No auth, no organization id on the wire, and it
# shares the one public-intake rate ceiling. See site_intake_router.py.
from app.routers import site_intake_router  # noqa: E402
app.include_router(site_intake_router.router)
# Two-journey brand inquiry (Max Life site: families vs agents/builders). Thin
# adapter over site_intake_router + public_capture; same rate ceiling, same
# configured-destination rule. See brand_site_inquiry_router.py.
from app.routers import brand_site_inquiry_router  # noqa: E402
app.include_router(brand_site_inquiry_router.router)
# PUBLIC SELLER INQUIRY (Wholesale) + the operator's seller SMS consent view.
# The destination organization comes only from a configured intake key. See
# wholesale_seller_intake_router.py and app/services/wholesale_sms.py.
from app.routers import wholesale_seller_intake_router  # noqa: E402
app.include_router(wholesale_seller_intake_router.public_router)
app.include_router(wholesale_seller_intake_router.ops_router)
app.include_router(wholesale_public_site_router.router)
# /permission/{token} - an owner gives (or declines) written permission for
# follow-up on a link a caller sent. Public: the link token IS the authorization.
from app.routers.permission_public_router import router as permission_public_router  # noqa: E402
app.include_router(permission_public_router)

# A CUSTOMER'S OWN PUBLIC WEBSITE, and the enquiries it takes. Different
# surface from the one above and the difference is the destination: the brand's
# marketing site posts to a brand slug and lands in that brand's configured
# intake organization, while these pages belong to one customer and file into
# that customer's own workspace. Registered here, beside the other public
# routes, because it shares their rate ceiling and their no-auth posture.
#
# Mounted BEFORE the authenticated routers for the same reason timeline_router
# precedes leads_router: /site/{slug} is a top-level path and nothing else may
# be allowed to claim it first.
from app.routers import customer_site_router  # noqa: E402
app.include_router(customer_site_router.router)
app.include_router(customer_site_router.god_router)

# ── PUBLIC DISCOVERY / DEMO BOOKING ────────────────────────────────────────
# Unauthenticated, and mounted beside site_intake deliberately: it is the same
# kind of surface - a brand's own marketing site talking to the platform - and
# it shares the one public-intake rate ceiling for the same reason. Everything
# that decides WHO a booking involves is resolved server-side; see the router's
# module docstring for the full posture.
from app.routers import public_booking_router  # noqa: E402
app.include_router(public_booking_router.router)
app.include_router(outcomes_router.router)
app.include_router(microsoft_router.router)
app.include_router(compliance_router.router)
app.include_router(audit_log_router.router,
                   dependencies=[Depends(require_feature("audit_log"))])
app.include_router(sample_data_router.router)
app.include_router(health_router.router)
app.include_router(workqueue_router.router)
# FEATURE ENTITLEMENT, ENFORCED SERVER-SIDE.
#
# `Organization.enabled_features` has existed for a long time and nothing in the
# backend consulted it — Layout.jsx decided whether to draw the nav item and that
# was the whole of it. Applying the dependency at include time gates every route
# in the router at once, which is the point: a per-route list is a list somebody
# forgets to add the next route to.
#
# Only routers whose every route is authenticated are gated this way. Anything
# carrying a public webhook (sms, voice, social, calendar booking) is not, because
# a 402 on an inbound provider callback would drop real traffic.
app.include_router(campaign_router.router,
                   dependencies=[Depends(require_feature("campaigns"))])
app.include_router(pipeline_router)
from app.routers.rate_requests_router import router as rate_requests_router  # noqa: E402
app.include_router(rate_requests_router)   # /rate-requests (energy work queue; gated by the `leads` feature)
from app.routers import energy_ops_router  # noqa: E402
app.include_router(energy_ops_router.router)   # /energy-ops/* follow-up & renewal queues, move concierge
from app.routers.agency_router import router as agency_router  # noqa: E402
app.include_router(agency_router)   # /agency (Max Life Command; gated by `insurance_agency`)
from app.routers.agency_retention_router import router as agency_retention_router  # noqa: E402
app.include_router(agency_retention_router)   # /agency/retention (Insurance retention workspace, #499)
from app.routers.agency_retention_router import invites_router as agency_invites_router  # noqa: E402
app.include_router(agency_invites_router)   # /agency-invites (accept an insurance team invitation, #523)
from app.routers import roofing_router  # noqa: E402
app.include_router(roofing_router.router)       # /roofing-ops (EvoSys Pro Roofing; gated by `roofing_program`)
app.include_router(roofing_router.god_router)   # /god/roofing/setup|demo (platform owner)
from app.routers import jewelry_router  # noqa: E402
app.include_router(jewelry_router.router)       # /jewelry-ops (EvoSys Gold & Jewelry; gated by `jewelry_program`)
app.include_router(jewelry_router.god_router)   # /god/jewelry/setup (platform owner)
# Managed client acquisition (Issue #452): client portal + platform-owner ops.
from app.routers import acquisition_router
app.include_router(acquisition_router.router)       # /acquisition
app.include_router(acquisition_router.god_router)   # /god/acquisition (setup, operator grants)
app.include_router(acquisition_router.ops_router)   # /acquisition-ops (god or granted operator)
app.include_router(acquisition_router.public_router)  # /acquisition-public (prospect walkthrough page)
from app.routers import service_ops_router
app.include_router(service_ops_router.router)        # /service-ops (company staff, workers, buyer portal)
app.include_router(service_ops_router.admin_router)  # EvoSys switch + buyer network
from app.routers.push_router import router as push_router  # noqa: E402
app.include_router(push_router)   # /push/* web push subscriptions (configured:false until VAPID keys + pywebpush)
from app.routers.god_demo_router import router as god_demo_router  # noqa: E402
app.include_router(god_demo_router)   # /god/demo/maxlife — provision the Max Life DEMO workspace (god only, sends nothing)
from app.routers import work_router  # noqa: E402
app.include_router(work_router.router)   # /communications/* and /work/* (notes, tasks, reply review)
from app.routers import conversation_intel_router  # noqa: E402
app.include_router(conversation_intel_router.router)   # /conversation-intel/* (memory, takeover, composer)
from app.routers.telephony_router import router as telephony_router  # noqa: E402
app.include_router(telephony_router)   # /voicemails, /calls/*, /telephony/*, /god/telephony/*, /voice/inbound/*, /voice/amd, /voice/human/*
# Same `imports` gate as /intake: this route stages a guided-intake batch, and
# without the gate it was a way into the importer for a plan that has none.
app.include_router(google_contacts_router.router,
                   dependencies=[Depends(require_feature("imports"))])
app.include_router(objection_router)
app.include_router(onboarding_router.router)
app.include_router(ai_conversation_router.router)
app.include_router(cadence_template_router.router)
app.include_router(auto_send_router.router)
app.include_router(org_settings_router.router)
app.include_router(availability_router.router)
app.include_router(voice_router.router)
app.include_router(reports_router.router,
                   dependencies=[Depends(require_feature("reports"))])
app.include_router(crm_router.router)
# Issuing, rotating and revoking the per-organization CRM inbound credentials,
# plus the usage view that answers "who is still on the legacy path?". God-gated
# on every route; deliberately NOT behind require_feature("crm") because an
# operator must be able to revoke a key for a customer whose CRM feature has
# since been turned off.
app.include_router(crm_inbound_router.router)
app.include_router(crm_native_router,
                   dependencies=[Depends(require_feature("crm"))])
app.include_router(survey_router)
app.include_router(visit_survey_router)   # Issue #507: Restland post-visit survey (public, token only)
app.include_router(tier_definitions_router,
                   dependencies=[Depends(require_feature("tier_config"))])
# A2P 10DLC — GOD-ONLY BY DEFAULT.
#
# Every route here was `_require_admin`, so holding org_admin meant being able
# to register the company's A2P brand and campaign. A brand binds permanently to
# the Twilio account that created it. `require_capability` needs BOTH gates: the
# organization must be permitted to self-manage A2P, and the caller must be one
# of its named authorized administrators. Neither follows from a role, and no
# customer has either until God says so.
app.include_router(dlc_router,
                   dependencies=[Depends(require_capability("a2p_10dlc"))])
app.include_router(case_file_router,
                   dependencies=[Depends(require_feature("case_files"))])
app.include_router(social_webhooks_router)
app.include_router(fiber_leads_router)
app.include_router(setup_router)
app.include_router(contacts_router)
app.include_router(activity_router)
# The configured workflow screens. Read-only, and every query it runs is built
# by lead_scope, so it is exactly as scoped as the Leads page it draws from.
# Deliberately NOT behind require_feature: a view is a way of looking at
# records the reader can already see, so gating it would hide a screen from
# somebody who can reach the same rows by other means.
from app.routers import workspace_views_router  # noqa: E402
app.include_router(workspace_views_router.router)
app.include_router(branding_router)
app.include_router(god_calendar_diag_router)  # read-only calendar wiring report
app.include_router(god_maintenance_router)   # one record, dry-run first, no messages sent
app.include_router(god_sms_trace_router)      # read-only provider forensics, sends nothing
app.include_router(god_access_setup_router)     # SCI workspace setup + EvoSys Wholesale named logins (god)
app.include_router(god_sms_consent_router)    # SMS Consent Center ledger + campaign registry, read-only
app.include_router(god_router)   # AdvisorFlow Command Center — god_admin only  # public — no auth, must stay after CORS middleware
app.include_router(god_relay_router)   # Control Room: relay status + Mike direction, god_admin only
app.include_router(god_launch_board_router)  # /god/launch-board — project portfolio, god_admin only
app.include_router(god_ops_router)   # Checkpoint 6 — god operations, provisioning, implementations
app.include_router(god_pricing_router)   # Pricing floors + compensation plans — god_admin only
app.include_router(god_billing_router)   # Customer SaaS plan catalogue + billing policy + revenue — god_admin only
app.include_router(god_catalog_router)   # Brand catalogue: recurring add-ons + one-time products/services — god_admin only
app.include_router(god_access_router)    # /god/access — Manage Access: footprint, preview, apply, audit. god_admin only
app.include_router(god_master_router)    # /god/master — the AdvisorFlow Master Lead Database. CROSS-TENANT BY DESIGN and god_admin only; no customer route reads these tables.
from app.routers.lead_intelligence_router import router as lead_intelligence_router  # noqa: E402
app.include_router(lead_intelligence_router)   # /god/lead-intelligence — god_admin only
app.include_router(god_demo_suite_router)  # /god/demo-suite — build and reset brands' demonstration environments
app.include_router(god_training_router)  # /god/training — assign training, readiness report. god_admin only
# The presenter's Demo Suite. Gated by the `demo_suite` capability over the
# brand being presented, resolved per request inside the router — NOT by a role
# and NOT by a router-level dependency, because the brand is a path parameter
# and the answer differs per brand for the same caller.
app.include_router(demo_suite_router)    # /demo-suite
app.include_router(training_router)      # /training — the learner's own path
app.include_router(customer_360_router)  # Customer 360 + customer lifecycle — god_admin only
app.include_router(compensation_router)  # Compensation Command Center + ledger + settlement
app.include_router(platform_context_router)   # Platform overview + brand/customer context selection
app.include_router(customers_router)          # Customer provisioning engine
# Overnight build 2026-09-28
from app.routers.entitlements_router import router as entitlements_router  # noqa: E402
app.include_router(entitlements_router)   # /god/entitlements — God-only (require_god on every route)
# Custom commercial agreements. Mounted beside the launch engine because that
# is what it serves: a customer whose commercial structure is still being
# negotiated has to be able to onboard anyway.
app.include_router(commercial_router)         # /commercial - custom agreements, terms, overrides
app.include_router(launch_experience_router)  # /launch-experience - the branded onboarding shell
# Launch Engine — the customer's onboarding intake, and the staff view of it.
# NOT mounted under /onboarding: that prefix belongs to public self-serve
# signup and has nothing to do with customer implementation despite the name.
app.include_router(launch_router)             # /launch  — customer, session-scoped
# Deal billing sits on the SALES surface: a rep closing a deal should not need
# God Mode to see whether the money side is ready, or to send the customer a
# link for the terms they negotiated. Guarded by require_sales_member plus a
# per-record opportunity check inside the router.
app.include_router(deal_billing_router)       # /sales/opportunities/{id}/billing
app.include_router(sales_catalog_router)      # /sales/catalog — seller-assisted add-ons and services
app.include_router(deal_builder_router)       # /deal-builder — salesperson own-commission + executive page (server-gated)
app.include_router(sales_demo_requests_router)  # /sales — custom demo requests: request, decide, queue
app.include_router(launcher_router)           # /launcher — Program Access pins + Needs Attention
app.include_router(sales_team_router)         # /sales-team — My Team + sales onboarding (server-gated)
app.include_router(team_app_router)           # /team-app — mobile Team Chat + Timekeeping (server-gated)
app.include_router(team_board_router)         # /program/team-board — the handoff sheet inside EvoSys (owner-only until opened)
app.include_router(restland_bookit_router)    # /restland-bookit — Restland BookIT (owner-only until opened to the team)
app.include_router(launch_god_router)         # /god/launch — staff, god_admin only
app.include_router(launch_template_router)    # /god/launch-templates/{brand}
app.include_router(email_tracking_router)
# Stripe billing: /billing/plans is public; subscription/checkout/portal are
# org_admin+ (each org manages its own card); /billing/all is god_admin only.
app.include_router(billing_router)
# Lead Scraper: god_admin only, enforced server-side inside the router.
app.include_router(lead_scraper_router)
# Sales Workspace: brand-sales members only. Guarded SERVER-SIDE by
# require_sales_member / require_sales_manager inside the router, plus a
# per-record check on every opportunity read. Hiding the nav item is not
# access control — the Lead Scraper already taught us that.
app.include_router(sales_router)
# Sales scheduling: availability, shared-time finding, appointments. Same /sales
# prefix, same server-side brand-sales guards. Distinct from the CUSTOMER-side
# booking surface (calendar_router / booking_links) — a brand-sales meeting has
# no customer organization and the two never share a table.
app.include_router(sales_scheduling_router)
# Per-USER calendar connection state (Checkpoint 3). A connection belongs to a
# person, not a tenant — every route in here reads only the caller's own rows.
app.include_router(calendar_connections_router, prefix="/sales/calendar")
# THE SAME ROUTER, mounted a second time for advisors outside the Sales
# Workspace. A funeral home's advisor has the same question about their own
# calendar and had no endpoint to ask it, so they could start an OAuth flow and
# never see the result or undo it. Mounting the existing router again is
# deliberate: a second implementation is how the two answers drift apart, and
# every endpoint is already scoped to the caller's own user id.
app.include_router(calendar_connections_router, prefix="/me/calendar")
# Sales proposals + the secure deal room (Checkpoint 4). Writes the SAME
# proposal tables as proposal_router below — this is the opportunity-scoped
# sales path, not a second portal. Its /deal-room/* half is public by design:
# the token is the authorization, because a customer must never need an account
# to read what we sent them.
app.include_router(sales_proposal_router)
# The manager command workspace (Checkpoint 5). Every route is gated by
# require_sales_manager and every query filters on one brand id explicitly. A
# manager runs a team inside a brand — this router reaches no platform data, no
# other brand, and no customer tenant.
app.include_router(sales_manager_router)
# Machine-facing integration bridge. Authenticated by a scoped SERVICE key, not
# a user JWT — the two credential systems are separate on purpose and neither
# opens the other's routes. Three routes only, one brand per key, rate limited
# per credential, every request audited. It computes no availability of its own:
# it calls the same engine /sales/availability/find uses.
app.include_router(integrations_router)
app.include_router(voice_webhooks_router)
# Mounted in every environment, and 404 in all but one. The routes check
# APP_ENV themselves rather than being conditionally mounted, so production and
# demo run the identical router table — a conditional mount would mean the two
# environments no longer serve the same application.
app.include_router(demo_router)
app.include_router(proposal_router.router)
app.include_router(import_batch_router,
                   dependencies=[Depends(require_feature("imports"))])
# Universal intake: the guided importer (stage -> analyze -> classify -> commit).
# Same feature gate as the batch router it supersedes.
app.include_router(intake_router,
                   dependencies=[Depends(require_feature("imports"))])
# #470 Stage B: God-only master prospect pool destination (platform_acquisition_pool)
from app.routers import platform_pool_intake_router  # noqa: E402
app.include_router(platform_pool_intake_router.router)
# #470 Stage B: explicit import destinations; EvoSys BookIt and customer Acquisition imports
from app.routers import business_intake_router  # noqa: E402
app.include_router(business_intake_router.router)
# RESTORED alongside it. Deliberately NOT behind require_feature: qualification
# is how the platform decides who may be contacted, and a customer whose plan
# does not include a feature flag must not thereby lose the guard that keeps
# outreach off a person who opted out.
app.include_router(qualification_router.router)
# Executive Suite: /executive/* — brand-scoped, read-only.
# god_admin only for /executive/admin/grant|revoke; require_brand_executive
# guards everything else. No tenant data; no cross-brand visibility.
app.include_router(executive_router)
app.include_router(exec_workspace_router)
# Support Intelligence.
#
# TWO ROUTERS, TWO AUTHORITIES, ONE ENGINE.
#
# `support_router` (/support) is the CUSTOMER surface: Ask [Brand], tickets,
# system status, help centre, support plan. Every route answers for the
# caller's own organization and none of them accepts an organization id, so
# the tenant boundary is a property of the signatures rather than of a filter
# each route remembers.
#
# `god_support_router` (/god/support) EXTENDS GOD MODE — it is not a second
# root. Its two guards come from the existing capability system: a
# brand-scoped support operator runs a queue, and god_admin alone changes
# platform configuration or approves a remediation.
#
# Deliberately NOT behind require_feature(): a customer whose plan does not
# include a feature flag must still be able to tell us the product is broken.
# Support entitlement is answered per package inside the router, which is a
# different question from whether a route may be reached at all.
app.include_router(support_router)
app.include_router(god_support_router)
# Mobile device support (/me/devices, /me/uploads). Registered last, so its
# routes cannot shadow anything and its absence cannot break anything.
app.include_router(device_router)
# AI Workforce (T6) — the authority layer. `/god/workforce` is registered
# BEFORE `/workforce` only for readability; the prefixes do not overlap, and
# neither can shadow the other. Registered before T7 below for the same
# reason: it is the layer T7 asks.
app.include_router(god_workforce_router)
app.include_router(workforce_router)
# AI Workforce Operations (T7).
#
# TWO ROUTERS, TWO AUTHORITIES, ONE ENGINE — the same shape as Support
# Intelligence above. `/ai-operations` answers only for the caller's own
# organization (no route on it accepts an organization id), and
# `/god/ai-operations` extends God Mode with the three genuinely
# platform-level things: the dark-launch state, inbound events that could not
# be attributed to any tenant, and the synthetic proofs.
#
# Deliberately NOT behind require_feature(): these routes STOP AI work as
# well as observe it, and a customer whose plan flag lapsed must not thereby
# lose the ability to stop an AI employee that is already running.
app.include_router(ai_operations_router)
app.include_router(ai_operations_god_router)

# AI WORKFORCE DEPLOYMENT (T8) — the product layer over the two above.
#
# `/ai-workforce` is the customer's own hiring and deployment surface and
# accepts no organization id; `/god/ai-workforce` extends God Mode with brand
# commercial terms, deployment state across organizations, reconciliation, the
# orphan sweep and the synthetic proofs.
#
# Deliberately NOT behind require_feature(), for the same reason the two
# routers above are not: these routes PAUSE AND RETIRE AI employees as well as
# create them, and a customer whose plan flag lapsed must not thereby lose the
# ability to stop one that is already running.
app.include_router(ai_deployment_router)
app.include_router(god_ai_deployment_router)
# T9 - AI Workforce Command: the management, intelligence, quality and
# exception layer above T6/T7/T8. It reads their authoritative records and
# produces authorized intelligence; every consequential change it offers is
# delegated back to the layer that owns it. Three routers, three authorities:
# the customer's own workspace, a white-label brand's customers, and God Mode.
app.include_router(ai_workforce_intelligence_router)
app.include_router(ai_workforce_intelligence_brand_router)
app.include_router(ai_workforce_intelligence_god_router)
# Wholesale Real Estate. Both routers carry require_feature on the APIRouter
# itself, so there is no route in either that a customer without the module can
# reach — the entitlement is not re-stated per handler, where one omission would
# be invisible in review.
app.include_router(wholesale_router)
app.include_router(wholesale_buyers_router)
app.include_router(wholesale_contact_lookup_router)
app.include_router(wholesale_funding_router)
app.include_router(wholesale_exceptions_router)
from app.routers.wholesale_appointments_router import router as wholesale_appointments_router  # noqa: E402
app.include_router(wholesale_appointments_router)   # /wholesale/appointments - field appointments
from app.routers.wholesale_underwriting_router import router as wholesale_underwriting_router  # noqa: E402
app.include_router(wholesale_underwriting_router)   # /wholesale/deals/{id}/underwriting - Analyze deal
from app.routers.wholesale_portfolio_router import router as wholesale_portfolio_router  # noqa: E402
app.include_router(wholesale_portfolio_router)   # /wholesale/portfolios - Portfolio Acquisitions
from app.routers.wholesale_buyer_intel_router import router as wholesale_buyer_intel_router  # noqa: E402
app.include_router(wholesale_buyer_intel_router)   # /wholesale/deals/{id}/buyer-intel - cash buyer intelligence
from app.routers.wholesale_package_router import router as wholesale_package_router  # noqa: E402
from app.routers.wholesale_package_router import public_router as wholesale_package_public  # noqa: E402
app.include_router(wholesale_package_router)   # /wholesale/deals/{id}/package - investor deal package
app.include_router(wholesale_package_public)   # public — token IS the authorization (package PDF)
from app.routers.wholesale_disposition_intel_router import router as wholesale_disposition_intel_router  # noqa: E402
app.include_router(wholesale_disposition_intel_router)   # /wholesale/deals/{id}/disposition-summary, /wholesale/disposition/analytics
from app.routers.wholesale_data_layer_router import router as wholesale_data_layer_router  # noqa: E402
app.include_router(wholesale_data_layer_router)   # /wholesale/data-sources, /wholesale/deals/{id}/provenance
from app.routers.wholesale_buyer_network_router import router as wholesale_buyer_network_router  # noqa: E402
app.include_router(wholesale_buyer_network_router)   # /wholesale/buyers/imports, /wholesale/buyers/network
from app.routers.wholesale_buyer_engine_router import router as wholesale_buyer_engine_router  # noqa: E402
app.include_router(wholesale_buyer_engine_router)   # /wholesale/buyer-intel/* - Buyer Intelligence Engine (#413)
from app.routers.deal_room_investor_router import public_router as deal_room_public_router  # noqa: E402
from app.routers.deal_room_investor_router import router as deal_room_investor_router  # noqa: E402
from app.routers.deal_room_staff_router import router as deal_room_staff_router  # noqa: E402
app.include_router(deal_room_public_router)     # /investor/invite/*, /investor/auth/login - Deal Room (#415)
app.include_router(deal_room_investor_router)   # /investor/* - investors only (fenced in deps)
app.include_router(deal_room_staff_router)      # /wholesale/deal-room/* - staff
from app.routers.volt_router import ops_router as volt_ops_router  # noqa: E402
from app.routers.volt_router import public_router as volt_public_router  # noqa: E402
from app.routers.volt_router import rep_router as volt_rep_router  # noqa: E402
app.include_router(volt_public_router)   # /volt/public/{slug}/* - VOLT Marketing applicant portal (#535)
app.include_router(volt_rep_router)      # /volt/rep/{slug}/* - VOLT applicants (volt_rep fenced in deps)
app.include_router(volt_ops_router)      # /volt/ops/{org_id}/* - VOLT recruiting staff + owner
# EvoSys Business Development (PR #663): its own paths, registered first so a
# fixed path such as /sales/evosys/contacts is never read as a lead id.
from app.routers.evosys_bd_router import router as evosys_bd_router  # noqa: E402
app.include_router(evosys_bd_router)            # /sales/evosys/* - today, contacts, picked campaigns, inbox, calls
from app.routers.evosys_sales_router import router as evosys_sales_router  # noqa: E402
from app.routers.evosys_sales_router import public_router as evosys_sales_public_router  # noqa: E402
app.include_router(evosys_sales_router)         # /sales/evosys/* - EvoSys BookIt program (EvoSys sales team)
from app.routers.evosys_sales_work_router import router as evosys_sales_work_router  # noqa: E402
app.include_router(evosys_sales_work_router)    # /sales/evosys/* - campaigns, lead review, AI help, intro calls
app.include_router(evosys_sales_public_router)  # /evosys-sales-public/* - opt-out link in outreach email
from app.routers.evosys_open_booking_router import router as evosys_open_booking_router  # noqa: E402
from app.routers.evosys_open_booking_router import public_router as evosys_open_booking_public_router  # noqa: E402
app.include_router(evosys_open_booking_router)         # /sales/evosys/open-booking - Mike's one booking link (team)
app.include_router(evosys_open_booking_public_router)  # /evosys-sales-public/meet - book a call with Mike, no lead needed
from app.routers.evosys_open_booking_router import short_router as evosys_walkthrough_short_router  # noqa: E402
app.include_router(evosys_walkthrough_short_router)    # /walkthrough - short link to the walkthrough request page
# VOLT Google Sheets mirror: queue every lead/application change in its own
# transaction (no Google call in any request; see sheets_outbox).
from app.services.volt import sheets_outbox as _volt_sheets_outbox  # noqa: E402
_volt_sheets_outbox.register_listeners()
from app.routers.volt_dev_router import api as volt_dev_api_router  # noqa: E402
from app.routers.volt_dev_router import console as volt_dev_console_router  # noqa: E402
from app.routers.volt_dev_router import runner as volt_dev_runner_router  # noqa: E402
app.include_router(volt_dev_api_router)      # /volt/dev/api/* - VOLT dev relay, personal access key (#571)
app.include_router(volt_dev_runner_router)   # /volt/dev/runner/* - GitHub Actions OIDC only (#571)
from app.routers.volt_dev_chatgpt_router import mcp as volt_dev_mcp_router  # noqa: E402
from app.routers.volt_dev_chatgpt_router import oauth as volt_dev_oauth_router  # noqa: E402
from app.routers.volt_dev_chatgpt_router import wellknown as volt_dev_wellknown_router  # noqa: E402
app.include_router(volt_dev_wellknown_router)  # /.well-known/oauth-* - ChatGPT sign-in discovery (#571)
app.include_router(volt_dev_oauth_router)      # /volt/dev/oauth/* - Connect ChatGPT (OAuth 2.1 + PKCE) (#571)
app.include_router(volt_dev_mcp_router)        # /volt/dev/mcp - MCP server for the ChatGPT plugin (#571)
app.include_router(volt_dev_console_router)  # /volt/dev/{org_id}/* - the two authorized principals (#571)
from app.routers.wholesale_intel_router import router as wholesale_intel_router  # noqa: E402
app.include_router(wholesale_intel_router)       # /wholesale/intel/* - verification, underwriting, report (#415)
from app.routers.wholesale_canvass_router import router as wholesale_canvass_router  # noqa: E402
app.include_router(wholesale_canvass_router)   # /wholesale/canvass - door-knocking routes
from app.routers.wholesale_team_router import router as wholesale_team_router  # noqa: E402
app.include_router(wholesale_team_router)   # /wholesale/team - team roles and who reports to whom
from app.routers.wholesale_team_router import accept_router as wholesale_invite_accept_router  # noqa: E402
app.include_router(wholesale_invite_accept_router)   # #439 /wholesale-invites/accept
from app.routers.wholesale_ops_router import router as wholesale_ops_router  # noqa: E402
app.include_router(wholesale_ops_router)   # /wholesale/ops — callbacks, temperature overrides, conversation control, pilot
from app.routers.skiptrace_cost_router import router as skiptrace_cost_router  # noqa: E402
app.include_router(skiptrace_cost_router)   # /wholesale/skip-trace — cost catalogue, estimates, compare, approval (never calls a vendor)
from app.routers.inbound_mailbox_router import router as inbound_mailbox_router  # noqa: E402
app.include_router(inbound_mailbox_router)   # /god/email/inbound-mailboxes — shared reply mailbox connect/status/poll
from app.routers.staging_harness_router import router as staging_harness_router  # noqa: E402
app.include_router(staging_harness_router)   # /god/staging/sci — 404 unless STAGING_TEST_HARNESS=on (staging only)
# Files — photos, documents, proof of funds. One upload path and one
# authenticated serve path for the whole module; see the router's docstring for
# why no stored object is ever given a public URL.
app.include_router(wholesale_files_router)
# Publication and external access. The gated half joins the module's own prefix;
# the public half is mounted on /wholesale-rooms so it can never inherit — or
# be assumed to inherit — the feature gate above it.
app.include_router(wholesale_rooms_router)
app.include_router(wholesale_rooms_public)  # public — token IS the authorization
# Contract templates and the document lifecycle. Same gates as the rest of
# the module; it stores the customer's own forms and fills the starter set.
app.include_router(wholesale_contracts_router)
# Phase 7 EvoSense - same gates as the rest of the Wholesale module.
app.include_router(evosense_router)
app.include_router(source_feed_router)   # /source-feeds - token-only file feed (TAD from the operator's PC)
app.include_router(esign_webhook_router)  # /esign/docuseal/webhook - provider callback; status re-read from DocuSeal
app.include_router(esign_public_router)   # /esign/sign/{token} - EvoSys e-signature, signer side; the link token IS the authorization
app.include_router(esign_owner_router)    # /esign/owner/... - platform owner sends any document for signature from an organization
app.include_router(client_growth_router)         # /client-growth - discovery questionnaires (God Mode, owners, client_growth grant)
app.include_router(client_growth_god_router)     # /god/client-growth - owner-only controls
app.include_router(client_growth_public_router)  # /client-growth-public - private invitation link; the token IS the authorization
# Location outreach programs (SCI): /program, hosted /program-assets/{token}, /god/programs.
from app.routers.program_router import (router as program_router,
                                        public_router as program_public_router,
                                        god_router as program_god_router)
from app.routers.sci_command_router import router as sci_command_router
app.include_router(sci_command_router)   # /program/command - SCI Command phone screens
from app.routers.sci_mobile_router import router as sci_mobile_router
app.include_router(sci_mobile_router)    # /program/command/mobile - EvoSys Pro Mobile program workspace
from app.routers.jarvis_router import router as jarvis_router
app.include_router(jarvis_router)         # /jarvis - owner-only J.A.R.V.I.S. voice assistant (read-only)
from app.routers.sms_recovery_router import router as sms_recovery_router
app.include_router(sms_recovery_router)  # /sms-recovery - SMS Delivery Recovery Queue (#482)
# /program/intake - the Intelligent Lead Importer's steps for an SCI workspace
# (SCI managers only, SCI batches only); the final write is SCI's own loader.
from app.routers.sci_intake_router import router as sci_intake_router  # noqa: E402
app.include_router(sci_intake_router)
app.include_router(program_router)
app.include_router(program_public_router)  # public - the token IS the authorization
app.include_router(program_god_router)
# God-granted demo previews (deal_preview_grants): /god/preview-grants (God only)
# and /program-access/previews/{grant_id} (the grantee, re-checked every open).
from app.routers.preview_grant_router import router as preview_grant_router  # noqa: E402
app.include_router(preview_grant_router)
# Resend delivery / bounce / complaint events (signed; inert until RESEND_WEBHOOK_SECRET is set).
from app.routers.email_events_router import router as email_events_router, unsubscribe_router as email_unsubscribe_router
app.include_router(email_events_router)
app.include_router(email_unsubscribe_router)  # public - the signed token IS the authorization


# ── Background asyncio loops ──────────────────────────────────────────────────
#
# EVERY PASS BELOW RUNS OFF THE EVENT LOOP, AND THAT IS NOT A STYLE CHOICE.
#
# THE PRODUCTION INCIDENT THIS RULE CAME FROM. These loops are `async def`
# because they are scheduled on the web server's event loop — the same single
# thread that accepts every HTTP request and answers Render's /health probe.
# Their bodies, though, are synchronous: SQLAlchemy sessions, the OpenAI SDK,
# Twilio, SMTP. Called directly from a coroutine, a synchronous call does not
# yield; it holds the thread until it returns, and nothing else runs.
#
# The AI conversation pass walks every due conversation and asks OpenAI to
# write a touch for each. When the OpenAI account ran out of credit, every one
# of those calls came back 429 after the SDK's own retry-with-backoff, a second
# or two apiece, and a failed touch does not advance `next_send_at` — so the
# whole due set was retried every two minutes. For the length of each pass the
# web server could not answer anything. Render's health check timed out after
# five seconds, the instance was marked failed and sent SIGTERM (exit 143), it
# restarted, refused connections while it booted, came up, waited thirty
# seconds, and did it again. From a browser that is a request that hangs for
# half a minute and then dies, followed by several that fail instantly: the
# app said "Unable to reach the server", and it was right.
#
# `_off_loop` runs the pass in a worker thread and awaits it, so the event
# loop stays free to serve requests however slow a provider, a database or a
# retry policy is. Each loop still runs one pass at a time — the await is
# sequential — so nothing about ordering, overlap or double-sending changes.
# Every pass opens its own session inside the thread, which is the only way a
# SQLAlchemy session may be used across threads.
async def _off_loop(fn, *args, **kwargs):
    """Run a synchronous background pass without blocking the web server."""
    return await asyncio.to_thread(fn, *args, **kwargs)


async def _pass_claimed(job_name, interval_seconds) -> bool:
    """True when THIS instance should run the loop's pass now. Fails CLOSED:
    if the lease cannot be taken, the pass is skipped and retried at the next
    interval (see job_run_service.claim_pass for why)."""
    try:
        from app.services.job_run_service import claim_pass
        from app.deps import SessionLocal
        return await asyncio.to_thread(claim_pass, job_name, interval_seconds, SessionLocal)
    except Exception:                                            # noqa: BLE001
        import logging as _log
        _log.getLogger(__name__).error("pass claim for %s failed; skipping this pass",
                                       job_name, exc_info=True)
        return False


# ── HEAVY PASSES TAKE TURNS (P0, 2026-10-29) ────────────────────────────────
#
# The EvoSense hunt (every 15 min), the Wholesale exception sweep (hourly) and
# Support Intelligence (6-hourly) each load thousands of rows in a worker
# thread. They are separate loops, so nothing stopped two of them running at
# the same moment - and on Oct 28-29 they did. In all eight of the backend's
# OOM kills an EvoSense hunt had started one to five minutes earlier and never
# finished; in seven of the eight a Wholesale sweep had started within about
# 30 seconds of that hunt (job_runs rows left 'running' by the killed
# process). Their memory peaks add up on a 512 MiB instance that already
# idles near 450 MB.
#
# One process-wide lock makes them take turns. Nothing about what a pass does
# changes, only that it never overlaps another heavy pass in this process. A
# pass that cannot get its turn within HEAVY_PASS_WAIT_SECONDS is skipped for
# this interval (logged) rather than run alongside - the loop tries again at
# its next tick, and every one of these passes is idempotent.
#
# After each heavy pass, memory_hygiene.after_heavy_pass() collects garbage
# and returns freed heap pages to the OS, so the next pass starts from the
# idle floor instead of the previous pass's high-water mark.
HEAVY_PASS_WAIT_SECONDS = 20 * 60
_heavy_pass_lock = None


def _get_heavy_pass_lock():
    global _heavy_pass_lock
    if _heavy_pass_lock is None:
        _heavy_pass_lock = asyncio.Lock()
    return _heavy_pass_lock


async def _heavy_turn(label: str) -> bool:
    """Wait for this process's heavy-pass turn. False = skip this interval.

    Polls rather than `asyncio.wait_for(lock.acquire())`: on Python 3.11 a
    timeout landing as the lock is granted can leave it held by nobody, which
    would stop every heavy pass for good. Acquiring an unlocked asyncio.Lock
    with no waiters completes without suspending, so check-then-acquire here
    cannot race on the single event-loop thread."""
    lock = _get_heavy_pass_lock()
    deadline = time.monotonic() + HEAVY_PASS_WAIT_SECONDS
    while True:
        if not lock.locked():
            await lock.acquire()
            return True
        if time.monotonic() >= deadline:
            import logging as _log
            _log.getLogger(__name__).warning(
                "%s: another heavy background pass held the turn for over %ds; skipping this "
                "interval rather than running both at once", label, HEAVY_PASS_WAIT_SECONDS)
            return False
        await asyncio.sleep(min(5.0, max(0.01, HEAVY_PASS_WAIT_SECONDS / 20.0)))


async def _release_heavy_turn(label: str) -> None:
    """Give memory back after a heavy pass, then hand the turn on. Never raises."""
    try:
        from app.services.memory_hygiene import after_heavy_pass
        await _off_loop(after_heavy_pass, label)
    except Exception:                                            # noqa: BLE001
        pass
    finally:
        lock = _get_heavy_pass_lock()
        if lock.locked():
            lock.release()


async def _support_intelligence_loop():
    """Support Intelligence's own pass. Runs every 6 hours.

    WHY NOT ONCE A DAY, FOR A "DAILY" BRIEF. Three of the four things this
    does are not daily work at all: refreshing cached SLA states keeps the
    "at risk" filter honest, correlation is how a cross-brand outage gets
    noticed EARLY, and the candidate scan feeds the same screen. Only the
    brief itself is per-day, and regenerating it is idempotent by (date,
    platform) — a brief written at 06:00 and again at 18:00 describes the
    whole day rather than leaving two contradictory rows.

    So the cadence is set by the fastest thing in the list, not the slowest.
    Waiting until midnight to notice that eleven organizations lost calendar
    sync at nine in the morning is not intelligence.

    Failures are logged and the loop continues, exactly like every other loop
    here: a support brief that did not generate must never take the web
    process down with it.
    """
    from app.services.job_run_service import record_job_run
    from app.models.job_models import JobName
    from app.deps import SessionLocal
    import logging as _log
    _logger = _log.getLogger("support_intelligence")
    await asyncio.sleep(180)  # let the app settle before the first heavy pass
    while True:
        # ONE PASS PER INTERVAL ACROSS ALL INSTANCES (a lease in the shared
        # database); a second web instance skips instead of repeating it.
        if not await _pass_claimed(JobName.SUPPORT_INTELLIGENCE, 6 * 3600):
            await asyncio.sleep(6 * 3600)
            continue
        if not await _heavy_turn(JobName.SUPPORT_INTELLIGENCE):
            await asyncio.sleep(6 * 3600)
            continue
        try:
            async with record_job_run(JobName.SUPPORT_INTELLIGENCE,
                                      db_factory=SessionLocal) as _m:
                from app.services import support_brief

                def _one_pass():
                    # Off the event loop — see `_off_loop`. The heaviest pass
                    # in the process, and the reason it waits three minutes.
                    db = SessionLocal()
                    try:
                        return support_brief.run_daily_intelligence(db)
                    finally:
                        db.close()
                result = await _off_loop(_one_pass)
                _m["briefs"] = len(result.get("briefs", []))
                _m["incidents_opened"] = len(
                    (result.get("correlation") or {}).get("incidents_opened", []))
                _m["candidates"] = len(
                    (result.get("learning") or {}).get("candidates", []))
        except Exception as exc:                               # noqa: BLE001
            _logger.warning("support_intelligence loop error: %s", exc,
                            exc_info=True)
        finally:
            await _release_heavy_turn(JobName.SUPPORT_INTELLIGENCE)
        await asyncio.sleep(6 * 3600)


async def _review_request_loop():
    """Send Google review request SMS after appointments end. Runs every 30 min."""
    from app.crons.review_request_cron import run_review_request_cron
    from app.services.job_run_service import record_job_run
    from app.models.job_models import JobName
    from app.deps import SessionLocal
    import logging as _log
    _logger = _log.getLogger("review_request_cron")
    await asyncio.sleep(60)  # brief startup delay
    while True:
        # ONE PASS PER INTERVAL ACROSS ALL INSTANCES (a lease in the shared
        # database); a second web instance skips instead of repeating it.
        if not await _pass_claimed(JobName.REVIEW_REQUEST, 1800):
            await asyncio.sleep(1800)
            continue
        try:
            async with record_job_run(JobName.REVIEW_REQUEST, db_factory=SessionLocal) as _m:
                # Off the event loop — see `_off_loop`. This one sends SMS.
                sent = await _off_loop(run_review_request_cron, engine)
                _m["sent"] = sent or 0
                if sent:
                    _logger.info("review_request_cron: sent %d messages", sent)
        except Exception as exc:
            _logger.error("review_request_cron error: %s", exc)
        await asyncio.sleep(1800)  # 30 minutes


async def _ai_conversation_loop():
    """Process AI conversation touches every 2 min — per-org isolated.

    Each org's touches run in its own try/except block so a failure,
    bad Twilio credential, or runaway query in one org cannot halt
    processing for any other org. The loop itself never crashes the
    web server process — all exceptions are caught and logged.
    """
    from app.routers.ai_conversation_router import process_scheduled_touches
    from app.services.job_run_service import record_job_run
    from app.models.job_models import JobName
    from app.deps import SessionLocal
    from app.models.models import Organization
    import logging as _log
    _logger = _log.getLogger("ai_conversation_loop")
    def _one_pass(_m):
        # THE WHOLE PASS, IN A WORKER THREAD. This is the loop whose blocking
        # took the web server down — see the note above `_off_loop`. Each org
        # still gets its own session and its own try/except, exactly as before.
        db = SessionLocal()
        try:
            orgs = db.query(Organization).filter(Organization.is_active == True).all()
            org_ids = [o.id for o in orgs]
        except Exception as exc:
            _logger.error("ai_conversation_loop: failed to fetch orgs: %s", exc)
            org_ids = []
            _m["fetch_error"] = str(exc)[:200]
        finally:
            db.close()

        _org_errors = 0
        for org_id in org_ids:
            try:
                db = SessionLocal()
                try:
                    process_scheduled_touches(db, org_id=org_id)
                finally:
                    db.close()
            except Exception as exc:
                _logger.error("ai_conversation_loop: org=%s error: %s", org_id, exc)
                _org_errors += 1
                # Isolation: continue to next org regardless of this error
        _m["orgs_processed"] = len(org_ids)
        _m["org_errors"] = _org_errors

    from app.services import ai_gateway

    def _gated_pass(_m):
        # One spend budget for the whole pass, across every org it walks.
        with ai_gateway.background_pass("ai_conversation_loop"):
            _one_pass(_m)

    await asyncio.sleep(30)  # brief startup delay
    while True:
        # ONE PASS PER INTERVAL ACROSS ALL INSTANCES (a lease in the shared
        # database); a second web instance skips instead of repeating it.
        if not await _pass_claimed(JobName.AI_CONVERSATION, 120):
            await asyncio.sleep(120)
            continue
        # THE MASTER BACKGROUND SWITCH. Off by default. With it off the pass
        # lists no orgs, queries no conversations, calls no provider, sends
        # nothing and changes nothing - and logs that ONCE per process, not
        # every two minutes. The job ledger still gets its row, marked
        # disabled with zero provider calls, so God Mode shows the loop as
        # alive-and-off rather than dead, and the ledger itself is the proof
        # of what it did not do. See app.services.ai_gateway.
        try:
            async with record_job_run(JobName.AI_CONVERSATION, db_factory=SessionLocal) as _m:
                if ai_gateway.check_background("ai_conversation_loop"):
                    await _off_loop(_gated_pass, _m)
                else:
                    _m["disabled"] = True
                    _m["provider_calls"] = 0
        except Exception as exc:                               # noqa: BLE001
            _logger.error("ai_conversation_loop error: %s", exc)

        await asyncio.sleep(120)  # 2 minutes


# EVERY 5 MINUTES, NOT EVERY HOUR (Oct 14 2026). Texts were only sent once an
# hour, so a slow drip spaced every 8 minutes went out in hourly clumps and,
# when a pass slipped its lease, waited two hours. A touch is only ever sent
# once it is due, inside the recipient's allowed hours and the sending window;
# running more often only stops them waiting.
CADENCE_PASS_SECONDS = 300


async def _cadence_loop():
    """Run due SMS cadence touches every 5 minutes — all orgs at once.

    run_due_cadences already applies with_for_update(skip_locked=True) so
    concurrent invocations (e.g. a manual admin trigger) cannot double-send.
    All exceptions are caught so a bad row never crashes the web server.
    """
    from app.services.cadence_service import run_due_cadences
    from app.services.job_run_service import record_job_run
    from app.models.job_models import JobName
    from app.deps import SessionLocal
    import logging as _log
    _logger = _log.getLogger("cadence_loop")
    def _one_pass():
        # Off the event loop — see `_off_loop`. The session is opened in the
        # worker thread that uses it, not handed across from this coroutine.
        db = SessionLocal()
        try:
            return run_due_cadences(db)  # organization_id=None → all orgs
        finally:
            db.close()

    await asyncio.sleep(90)  # brief startup delay — offset from other loops
    while True:
        # ONE PASS PER INTERVAL ACROSS ALL INSTANCES (a lease in the shared
        # database); a second web instance skips instead of repeating it.
        if not await _pass_claimed(JobName.CADENCE_LOOP, CADENCE_PASS_SECONDS - 30):
            await asyncio.sleep(CADENCE_PASS_SECONDS)
            continue
        try:
            async with record_job_run(JobName.CADENCE_LOOP, db_factory=SessionLocal) as _m:
                result = await _off_loop(_one_pass)
                _m["sent"]      = result.get("sent", 0)
                _m["completed"] = result.get("completed", 0)
                _m["errors"]    = result.get("errors", 0)
                if result.get("sent"):
                    _logger.info(
                        "cadence_loop: sent=%s completed=%s errors=%s",
                        result.get("sent", 0), result.get("completed", 0), result.get("errors", 0),
                    )
        except Exception as exc:
            _logger.error("cadence_loop: error: %s", exc)
        await asyncio.sleep(CADENCE_PASS_SECONDS)



# 15 s (was 30): a pass takes up to ~30 s on the current database, so a
# 30 s sleep meant one pass a minute and an occasional skipped minute - which
# is how a first text missed its slot on Nov 23.
TEXT_SLOT_PASS_SECONDS = 15


async def _program_text_slot_loop():
    """Programs on the text slot schedule (Restland, Issue #507): run their due
    texts every 30 seconds so each leaves in its own slot. Only organizations
    whose booking policy carries an "outreach" slot block are touched; every
    other workspace stays on the 5-minute cadence loop. The same claim rows
    and checks apply (run_due_cadences), so the two loops never double-send."""
    from app.services.cadence_service import run_due_cadences
    from app.models.job_models import JobName
    from app.deps import SessionLocal
    import logging as _log
    _logger = _log.getLogger("program_text_slot_loop")

    def _one_pass():
        db = SessionLocal()
        try:
            from app.models.program_models import OutreachProgram
            from app.services.programs import outreach_slots
            out = {}
            for prog in db.query(OutreachProgram).filter(OutreachProgram.is_active.is_(True)).all():
                if outreach_slots.config_from_policy(prog.booking_policy_json) is None:
                    continue
                r = run_due_cadences(db, organization_id=prog.organization_id)
                if r.get("sent"):
                    out[prog.organization_id] = r.get("sent")
            return out
        finally:
            db.close()

    await asyncio.sleep(75)
    while True:
        if not await _pass_claimed(JobName.PROGRAM_TEXT_SLOTS, TEXT_SLOT_PASS_SECONDS):
            await asyncio.sleep(TEXT_SLOT_PASS_SECONDS)
            continue
        try:
            res = await _off_loop(_one_pass)
            if res:
                _logger.info("text slots: sent %s", res)
        except Exception as exc:                         # noqa: BLE001
            _logger.error("text slot pass error: %s", exc)
        await asyncio.sleep(TEXT_SLOT_PASS_SECONDS)

async def _session_cleanup_loop():
    """Sweep long-dead `user_sessions` rows once a day.

    WHY THIS LOOP EXISTS AT ALL. Per-device sessions made the session table the
    first authentication table here that GROWS: a row per sign-in, and every
    revoked and expired one kept afterwards. Nothing deleted from it, so its
    only size limit was how long the platform had been running.

    WHY A LOOP AND NOT A NEW JOB ENGINE. There is already a durable job ledger
    (`record_job_run`) and four loops written against it. A retention sweep that
    invented a fifth mechanism would be a second thing to monitor for no gain,
    so this is the same shape as the others and reports through the same
    ledger: if it stops, `job_runs` says so.

    WHAT IT IS ALLOWED TO DELETE is decided in
    `session_service.purge_dead_sessions`, not here — live rows never, recently
    revoked ones never (the reason a device stopped working is a support
    answer), and at most a bounded batch per pass. The daily interval plus that
    ceiling is deliberately unhurried: a table that shrinks slowly is fine, a
    sweep that takes a long lock on the authentication path is not.
    """
    from app.services import session_service
    from app.services.job_run_service import record_job_run
    from app.models.job_models import JobName
    from app.deps import SessionLocal
    import logging as _log
    _logger = _log.getLogger("session_cleanup_loop")
    await asyncio.sleep(300)  # startup delay — offset from every other loop
    while True:
        # ONE PASS PER INTERVAL ACROSS ALL INSTANCES (a lease in the shared
        # database); a second web instance skips instead of repeating it.
        if not await _pass_claimed(JobName.SESSION_CLEANUP, 24 * 3600):
            await asyncio.sleep(24 * 3600)
            continue
        try:
            async with record_job_run(JobName.SESSION_CLEANUP,
                                      db_factory=SessionLocal) as _m:
                def _one_pass():
                    # Off the event loop — see `_off_loop`.
                    db = SessionLocal()
                    try:
                        return session_service.purge_dead_sessions(db)
                    finally:
                        db.close()
                removed = await _off_loop(_one_pass)
                _m["sessions_purged"] = removed
                _m["retain_days"] = session_service.SESSION_RETENTION_DAYS

                # Same daily pass, same ledger: job history past retention
                # (audit #650). Its own session, so a failure here never undoes
                # the session purge above.
                def _job_runs_pass():
                    from app.services.job_run_service import purge_old_job_runs
                    db = SessionLocal()
                    try:
                        n = purge_old_job_runs(db)
                        db.commit()
                        return n
                    except Exception:
                        db.rollback()
                        raise
                    finally:
                        db.close()
                try:
                    _m["job_runs_purged"] = await _off_loop(_job_runs_pass)
                except Exception as exc:                       # noqa: BLE001
                    _logger.error("job_runs retention error: %s", exc, exc_info=True)
                if removed:
                    _logger.info("session_cleanup: purged %d dead sessions",
                                 removed)
        except Exception as exc:                               # noqa: BLE001
            # A retention sweep must never be the reason the web process dies.
            _logger.error("session_cleanup error: %s", exc, exc_info=True)
        await asyncio.sleep(24 * 3600)


async def _sales_reminder_loop():
    """The 24-hour and one-hour reminders before a brand-sales appointment.

    WHY A LOOP AND NOT A NEW CRON SERVICE. There is already a durable job ledger
    and a set of loops written against it, and a scheduled task that has no
    entry in that ledger is one whose failure is invisible - which the email
    poller demonstrated for the platform's whole life. A separate Render cron
    for this would also be a sixth service to pay for and a second place
    ownership could be got wrong; `service_role.SCHEDULER_OWNER` already answers
    that question once.

    WHY FIFTEEN MINUTES. The reminder windows are 24 hours and one hour, and
    `sales_appointment_reminders.LATE_TOLERANCE_MINUTES` refuses to send one
    that has slipped far past its moment - a "your meeting is tomorrow" message
    arriving two hours beforehand is not a reminder, it is a confusing second
    email. A quarter-hour pass keeps every send comfortably inside tolerance
    while adding 96 runs a day rather than 1,440.

    NOTHING HERE DECIDES WHETHER TO SEND. `process_due` does, and its delivery
    goes through the platform's staff outbound gate, which is off by default.
    """
    from app.services import sales_appointment_reminders as reminders
    from app.services.job_run_service import record_job_run
    from app.models.job_models import JobName
    from app.deps import SessionLocal
    import logging as _log
    _logger = _log.getLogger("sales_reminder_loop")
    await asyncio.sleep(150)  # startup delay — offset from every other loop
    while True:
        # ONE PASS PER INTERVAL ACROSS ALL INSTANCES (a lease in the shared
        # database); a second web instance skips instead of repeating it.
        if not await _pass_claimed(JobName.SALES_REMINDERS, 900):
            await asyncio.sleep(900)
            continue
        try:
            async with record_job_run(JobName.SALES_REMINDERS,
                                      db_factory=SessionLocal) as _m:
                def _one_pass():
                    # Off the event loop — see `_off_loop`. Delivery here is
                    # SMTP, which is exactly the kind of call that can stall.
                    from app.services import no_contact_days as _ncd
                    if _ncd.quiet_now():
                        return {"sent": 0, "skipped": "no-contact day"}   # Thanksgiving: nothing goes out
                    db = SessionLocal()
                    try:
                        return reminders.process_due(db)
                    finally:
                        db.close()
                report = await _off_loop(_one_pass)
                _m.update({k: v for k, v in report.items() if k != "errors"})
                if report.get("sent") or report.get("failed"):
                    _logger.info("sales reminders: %s", report)
        except Exception as exc:                               # noqa: BLE001
            # A reminder pass must never be the reason the web process dies.
            _logger.error("sales_reminder error: %s", exc, exc_info=True)
        await asyncio.sleep(900)  # 15 minutes


async def _evosense_hunt_loop():
    """Wholesale Phase 7.1: EvoSense hunts on its own.

    Every 15 minutes: run each ACTIVE strategy that is due (daily by default,
    per-strategy cadence), and retry seller replies whose reading is pending.
    Same shape as every loop above - the platform job ledger records each pass,
    the work runs off the event loop, and nothing here decides anything:
    `evosense.scheduler.run_due` checks the kill switches, takes each strategy's
    atomic lock, and calls the SAME `hunt.run_strategy` as the Run hunt button.
    """
    from app.services.evosense import scheduler as evosense_scheduler
    from app.services.job_run_service import record_job_run
    from app.models.job_models import JobName
    from app.deps import SessionLocal
    import logging as _log
    _logger = _log.getLogger("evosense_hunt_loop")
    await asyncio.sleep(210)  # startup delay — offset from every other loop
    while True:
        # ONE PASS PER INTERVAL ACROSS ALL INSTANCES (a lease in the shared
        # database); a second web instance skips instead of repeating it.
        if not await _pass_claimed(JobName.EVOSENSE_HUNT, evosense_scheduler.TICK_SECONDS):
            await asyncio.sleep(evosense_scheduler.TICK_SECONDS)
            continue
        if not await _heavy_turn(JobName.EVOSENSE_HUNT):
            await asyncio.sleep(evosense_scheduler.TICK_SECONDS)
            continue
        try:
            async with record_job_run(JobName.EVOSENSE_HUNT,
                                      db_factory=SessionLocal) as _m:
                def _one_pass():
                    # Off the event loop — see `_off_loop`. A hunt calls data
                    # providers; that is exactly the kind of call that stalls.
                    db = SessionLocal()
                    try:
                        return evosense_scheduler.run_due(db)
                    finally:
                        db.close()
                report = await _off_loop(_one_pass)
                _m.update(report)
                if report.get("ran") or report.get("failed"):
                    _logger.info("evosense hunts: %s", report)
        except Exception as exc:                               # noqa: BLE001
            # A hunt pass must never be the reason the web process dies.
            _logger.error("evosense_hunt error: %s", exc, exc_info=True)
        finally:
            await _release_heavy_turn(JobName.EVOSENSE_HUNT)
        await asyncio.sleep(evosense_scheduler.TICK_SECONDS)


async def _wholesale_exception_loop():
    """Wholesale P6: raise the exceptions the data already shows, every hour.

    Same shape as the loops above - job ledger, work off the event loop, one
    pass at a time. `wholesale_exceptions.sweep_all` is idempotent (an open
    exception is never duplicated, a recently closed one is not reopened),
    leaves sandbox records alone, and contacts nobody.
    """
    from app.services import wholesale_exceptions as wholesale_ex
    from app.services.job_run_service import record_job_run
    from app.models.job_models import JobName
    from app.deps import SessionLocal
    import logging as _log
    _logger = _log.getLogger("wholesale_exception_loop")
    await asyncio.sleep(330)  # startup delay — offset from every other loop
    while True:
        # ONE PASS PER INTERVAL ACROSS ALL INSTANCES (a lease in the shared
        # database); a second web instance skips instead of repeating it.
        if not await _pass_claimed(JobName.WHOLESALE_EXCEPTIONS, wholesale_ex.AUTO_INTERVAL_SECONDS):
            await asyncio.sleep(wholesale_ex.AUTO_INTERVAL_SECONDS)
            continue
        if not await _heavy_turn(JobName.WHOLESALE_EXCEPTIONS):
            await asyncio.sleep(wholesale_ex.AUTO_INTERVAL_SECONDS)
            continue
        try:
            async with record_job_run(JobName.WHOLESALE_EXCEPTIONS,
                                      db_factory=SessionLocal) as _m:
                def _one_pass():
                    db = SessionLocal()
                    try:
                        return wholesale_ex.sweep_all(db)
                    finally:
                        db.close()
                report = await _off_loop(_one_pass)
                _m.update(report)
                if report.get("raised") or report.get("failed"):
                    _logger.info("wholesale exception sweep: %s", report)
        except Exception as exc:                               # noqa: BLE001
            _logger.error("wholesale_exception error: %s", exc, exc_info=True)
        finally:
            await _release_heavy_turn(JobName.WHOLESALE_EXCEPTIONS)
        await asyncio.sleep(wholesale_ex.AUTO_INTERVAL_SECONDS)


async def _web_push_loop():
    """Phone alerts: deliver what notifications queued (web_push_service).

    Every 20 seconds, one pass across instances (the same lease the other
    loops use). Does nothing at all until push is configured. The job ledger
    is written for a pass that had something to send, and once an hour while
    idle, so a quiet system neither fills job_runs nor reads as stopped.
    """
    from app.services import web_push_service as wps
    from app.services.job_run_service import record_job_run
    from app.models.job_models import JobName
    from app.models.push_models import EVENT_PENDING, PushEvent
    from app.deps import SessionLocal
    import logging as _log
    _logger = _log.getLogger("web_push_loop")
    await asyncio.sleep(45)  # startup delay - offset from every other loop
    import time as _time
    _last_logged = 0.0
    while True:
        try:
            def _pending() -> bool:
                db = SessionLocal()
                try:
                    return db.query(PushEvent.id).filter(PushEvent.status == EVENT_PENDING).first() is not None
                finally:
                    db.close()
            _due_checkin = (_time.monotonic() - _last_logged) >= 3600
            if await _off_loop(wps.is_configured) and (_due_checkin or await _off_loop(_pending)) \
                    and await _pass_claimed(JobName.WEB_PUSH, 20):
                _last_logged = _time.monotonic()
                async with record_job_run(JobName.WEB_PUSH, db_factory=SessionLocal) as _m:
                    def _one_pass():
                        db = SessionLocal()
                        try:
                            return wps.deliver_pending(db)
                        finally:
                            db.close()
                    report = await _off_loop(_one_pass)
                    _m.update(report)
        except Exception as exc:                               # noqa: BLE001
            _logger.error("web_push error: %s", exc, exc_info=True)
        await asyncio.sleep(20)


async def _volt_sheets_loop():
    """VOLT Google Sheets mirror (#571, PR #620): drains the outbox that every
    lead/application change fills (app/services/volt/sheets_outbox.py).

    Every 15 seconds while there is work, one instance at a time (lease plus a
    database advisory lock inside sync_pass); a check-in every hour while
    idle, so the ledger neither fills up nor reads as stopped. Every 30
    minutes an incremental reconciliation re-queues any recent change whose
    mirror is behind. Does nothing unless VOLT_SHEETS_SYNC_ENABLED=on and
    VOLT_SHEETS_ORG_ID is set. Talks only to the Google Sheets API.
    """
    from app.services.job_run_service import record_job_run
    from app.models.job_models import JobName
    from app.deps import SessionLocal
    from app.services.volt import sheets_outbox as _so
    import logging as _log
    import time as _time
    _logger = _log.getLogger("volt_sheets_loop")
    await asyncio.sleep(50)  # startup delay - offset from the other loops
    # -inf, not 0: time.monotonic() counts from the machine's boot, so on a
    # freshly started instance "0 seconds ago" could look recent and push the
    # first reconcile/check-in out by up to an hour. A new process reconciles
    # and checks in on its first pass (#630).
    _last_logged = float("-inf")
    _last_reconcile = float("-inf")
    while True:
        try:
            def _work() -> bool:
                db = SessionLocal()
                try:
                    return _so.has_work(db)
                finally:
                    db.close()
            _due_checkin = (_time.monotonic() - _last_logged) >= 3600
            _due_reconcile = (_time.monotonic() - _last_reconcile) >= 1800
            if _so.enabled() and _so.approved_org() and (_due_checkin or _due_reconcile or await _off_loop(_work)) \
                    and await _pass_claimed(JobName.VOLT_SHEETS, 15):
                _last_logged = _time.monotonic()
                async with record_job_run(JobName.VOLT_SHEETS, db_factory=SessionLocal) as _m:
                    def _one_pass():
                        db = SessionLocal()
                        try:
                            out = {}
                            if _due_reconcile:
                                org = _so.approved_org()
                                out["reconciled"] = sum(_so.reconcile(db, org, b) for b in _so.BUSINESSES)
                                db.commit()
                            out.update(_so.sync_pass(db))
                            return out
                        finally:
                            db.close()
                    report = await _off_loop(_one_pass)
                    if _due_reconcile:
                        _last_reconcile = _time.monotonic()
                    _m.update(report)
        except Exception as exc:                               # noqa: BLE001
            _logger.error("volt sheets loop error: %s", type(exc).__name__)
        await asyncio.sleep(15)


async def _ai_workforce_worker_loop():
    """AI Workforce queue worker: claim due AI work items and run them.

    Every 2 minutes, one instance at a time (_pass_claimed), recorded in
    job_runs as `ai_workforce_worker` so the customer and God screens can say
    whether it is really running. Also re-applies AI_WORKFORCE_TEST_MODE_BRANDS
    once at start. An AI employee nobody switched on claims nothing; real
    messages stay off unless AI_OPERATIONS_LIVE_SEND is set. Any emergency
    switch (AI_WORKFORCE_KILL / AI_OPERATIONS_KILL) stops the pass.
    """
    from app.services.job_run_service import record_job_run
    from app.models.job_models import JobName
    from app.deps import SessionLocal
    import logging as _log
    _logger = _log.getLogger("ai_workforce_worker_loop")
    interval = 120
    await asyncio.sleep(70)  # startup delay - offset from the other loops

    def _bootstrap():
        # AI_WORKFORCE_TEST_MODE_BRANDS: comma-separated brand ids or slugs
        # whose accounts get SAFE TEST MODE at every start (simulation only;
        # it can never switch on real messages). Unset = nothing is changed.
        entries = (os.environ.get("AI_WORKFORCE_TEST_MODE_BRANDS") or ""
                   ).split(",")
        if not any(e.strip() for e in entries):
            return
        db = SessionLocal()
        try:
            from app.services.ai_deployment import switchboard
            out = switchboard.apply_brands(db, entries)
            if out:
                _logger.info("AI workforce test mode applied at start: %s", out)
        finally:
            db.close()
    try:
        await _off_loop(_bootstrap)
    except Exception:                                        # noqa: BLE001
        _logger.exception("AI workforce test-mode bootstrap failed")

    while True:
        if not await _pass_claimed(JobName.AI_WORKFORCE_WORKER, interval):
            await asyncio.sleep(interval)
            continue
        try:
            async with record_job_run(JobName.AI_WORKFORCE_WORKER,
                                      db_factory=SessionLocal) as _m:
                def _one_pass():
                    from app.jobs import run_ai_workforce_worker as worker
                    db = SessionLocal()
                    try:
                        return worker.run_once(db)
                    finally:
                        db.close()
                summary = await _off_loop(_one_pass)
                _m.update(summary or {})
        except Exception:                                    # noqa: BLE001
            _logger.exception("AI workforce worker pass failed")
        await asyncio.sleep(interval)


async def _acquisition_workforce_loop():
    """#452 Harvey AI workforce: one bounded pass every 5 minutes.

    Does nothing unless the owner pressed Start in the Acquisition Control
    Center (state lives in acquisition_workforce_state, so a deploy or restart
    resumes exactly where the owner left it). One instance per pass
    (_pass_claimed); jobs cut off by a restart are recovered by their lease.
    The workers research, verify, draft and classify - they never send.
    """
    from app.services.job_run_service import record_job_run
    from app.models.job_models import JobName
    from app.deps import SessionLocal
    import logging as _log
    _logger = _log.getLogger("acquisition_workforce_loop")
    interval = 300
    await asyncio.sleep(95)  # startup delay - offset from the other loops
    while True:
        if not await _pass_claimed(JobName.ACQUISITION_WORKFORCE, interval):
            await asyncio.sleep(interval)
            continue
        try:
            async with record_job_run(JobName.ACQUISITION_WORKFORCE, db_factory=SessionLocal) as _m:
                def _one_pass():
                    from app.services.acquisition import workforce as WF
                    db = SessionLocal()
                    try:
                        return WF.run_pass(db)
                    finally:
                        db.close()
                summary = await _off_loop(_one_pass)
                _m.update({k: v for k, v in (summary or {}).items() if k in ("ran", "recovered", "skipped")})
        except Exception:                                    # noqa: BLE001
            _logger.exception("Acquisition workforce pass failed")
        await asyncio.sleep(interval)


async def _evosys_sales_outreach_loop():
    """EvoSys BookIt automatic follow-up: every 5 minutes, one claimed pass.
    Sends only when Mike approved the messages AND the switch is on, only on
    weekdays 8 AM - 6 PM Central, within the daily limit (outreach.run_pass)."""
    from app.services.job_run_service import record_job_run
    from app.models.job_models import JobName
    from app.deps import SessionLocal
    import logging as _log
    _logger = _log.getLogger("evosys_sales_outreach_loop")
    interval = 300
    await asyncio.sleep(170)  # startup delay - offset from the other loops
    while True:
        if not await _pass_claimed(JobName.EVOSYS_SALES_OUTREACH, interval):
            await asyncio.sleep(interval)
            continue
        try:
            async with record_job_run(JobName.EVOSYS_SALES_OUTREACH, db_factory=SessionLocal) as _m:
                def _one_pass():
                    from app.services.evosys_sales import outreach as _O
                    from app.services.evosys_sales import booking_page as _BP
                    from app.services import no_contact_days as _ncd
                    if _ncd.quiet_now():
                        return {"skipped": "no-contact day"}   # Thanksgiving: no outreach, no reminders
                    db = SessionLocal()
                    try:
                        out = _O.run_pass(db) or {}
                        try:
                            out.update(_BP.send_reminders(db))
                        except Exception:                    # noqa: BLE001 - never blocks the outreach pass
                            db.rollback()
                            _logger.exception("EvoSys BookIt reminders failed")
                        return out
                    finally:
                        db.close()
                summary = await _off_loop(_one_pass)
                _m.update(summary or {})
        except Exception:                                    # noqa: BLE001
            _logger.exception("EvoSys BookIt outreach pass failed")
        await asyncio.sleep(interval)


async def _service_ops_recurring_loop():
    """Service Operations (#452/#506): every 15 minutes, create the visits
    recurring agreements owe inside the 35-day horizon. One instance per pass
    (_pass_claimed); the unique (schedule, local date) key makes a repeat or
    concurrent pass create nothing. Never sends, invoices or charges."""
    from app.services.job_run_service import record_job_run
    from app.models.job_models import JobName
    from app.deps import SessionLocal
    import logging as _log
    _logger = _log.getLogger("service_ops_recurring_loop")
    interval = 900
    await asyncio.sleep(140)  # startup delay - offset from the other loops
    while True:
        if not await _pass_claimed(JobName.SERVICE_OPS_RECURRING, interval):
            await asyncio.sleep(interval)
            continue
        try:
            async with record_job_run(JobName.SERVICE_OPS_RECURRING, db_factory=SessionLocal) as _m:
                def _one_pass():
                    from app.services.service_ops import recurring as _R
                    db = SessionLocal()
                    try:
                        return _R.run_pass(db)
                    finally:
                        db.close()
                summary = await _off_loop(_one_pass)
                _m.update(summary or {})
        except Exception:                                    # noqa: BLE001
            _logger.exception("Service operations recurring pass failed")
        await asyncio.sleep(interval)


async def _volt_dev_relay_loop():
    """VOLT development relay (#571): every 2 minutes, one pass across
    instances - expire dead runner leases, verify deploys, re-send missed
    GitHub starts with backoff (Blocked after a bounded number), and once per
    process check the GitHub token. Idle passes are cheap (a few indexed
    queries); the ledger is written when there is relay work, and hourly
    while idle so a quiet relay never reads as stopped."""
    from app.services.volt import devdispatch as _vdd
    from app.services.job_run_service import record_job_run
    from app.models.job_models import JobName
    from app.models.volt_models import VoltDevJob
    from app.deps import SessionLocal
    import logging as _log
    _logger = _log.getLogger("volt_dev_relay_loop")
    import time as _time
    _last_logged = 0.0
    await asyncio.sleep(70)  # startup delay - offset from the other loops
    while True:
        try:
            if await _pass_claimed(JobName.VOLT_DEV_RELAY, 120):
                def _busy() -> bool:
                    db = SessionLocal()
                    try:
                        return (db.query(VoltDevJob.id).filter(VoltDevJob.status.in_(
                            ("queued", "merge_requested", "claude_working", "coding_completed", "merged"))).first() is not None
                                # a ready Consumer Leads job the release policy should look at
                                or bool(_vdd.waiting_for_auto_release(db)))
                    finally:
                        db.close()
                def _one_pass():
                    db = SessionLocal()
                    try:
                        return _vdd.watch_pass(db)
                    finally:
                        db.close()
                def _lead_retries():
                    # Consumer Leads: retry source deliveries that failed for a
                    # temporary reason (one indexed query when there are none).
                    from app.services.volt import lead_sources as _ls
                    db = SessionLocal()
                    try:
                        n = _ls.retry_pass(db)
                        db.commit()
                        return n
                    finally:
                        db.close()
                try:
                    await _off_loop(_lead_retries)
                except Exception as exc:                       # noqa: BLE001
                    _logger.error("consumer leads retry pass error: %s", exc, exc_info=True)
                _checkin = (_time.monotonic() - _last_logged) >= 3600
                if _checkin or not _vdd._SELFTEST["done"] or await _off_loop(_busy):
                    _last_logged = _time.monotonic()
                    async with record_job_run(JobName.VOLT_DEV_RELAY, db_factory=SessionLocal) as _m:
                        _m.update(await _off_loop(_one_pass))
        except Exception as exc:                               # noqa: BLE001
            _logger.error("volt dev relay watch error: %s", exc, exc_info=True)
        await asyncio.sleep(120)


async def _handoff_sheet_loop():
    """Restland handoff sheet (owner, Nov 23 2:33 PM: "The Google sheet isn't
    updating promptly after the appointment is booked").

    Every 15 seconds a cheap database check (restland_sheet.pending): has a
    booking, cancellation, move or family conversation changed since the last
    write, or are the team's edits due for their 2-minute read-back? Only then
    is the lease taken and the sheet written - one instance, one pass at a time.
    Talks only to the Google Sheets API; contacts nobody (a booking the team
    types in goes through the normal booking path).
    """
    from app.services.job_run_service import record_job_run
    from app.models.job_models import JobName
    from app.deps import SessionLocal
    from app.services.programs import restland_sheet as _rs
    import logging as _log
    _logger = _log.getLogger("handoff_sheet_loop")
    await asyncio.sleep(40)  # startup delay - offset from the other loops
    while True:
        try:
            def _work() -> bool:
                db = SessionLocal()
                try:
                    return _rs.pending(db)
                finally:
                    db.close()
            if await _off_loop(_work) and await _pass_claimed(JobName.HANDOFF_SHEET, 15):
                async with record_job_run(JobName.HANDOFF_SHEET, db_factory=SessionLocal) as _m:
                    def _one_pass():
                        db = SessionLocal()
                        try:
                            return _rs.run(db)
                        finally:
                            db.close()
                    out = await _off_loop(_one_pass)
                    _m["result"] = {k: (v if isinstance(v, dict) and "error" in v else "ok")
                                    for k, v in (out or {}).items()}
        except Exception as exc:                                 # noqa: BLE001
            _logger.error("handoff sheet loop error: %s", exc, exc_info=True)
        await asyncio.sleep(15)


async def _program_sla_loop():
    """Location outreach programs: re-alert HOT replies past their SLA, and
    (only when PROGRAM_EMAIL_TOUCHES_SENDING is on) send due campaign emails.

    Every two minutes, one pass across instances. Writes in-app alerts and the
    alert log; staff SMS/email only where a program has switched them on and
    configured a recipient. Contacts a customer only through the email-touch
    switch above.
    """
    from app.services.programs import responses as program_responses
    from app.services.job_run_service import record_job_run
    from app.models.job_models import JobName
    from app.deps import SessionLocal
    import logging as _log
    _logger = _log.getLogger("program_sla_loop")
    interval = 120
    await asyncio.sleep(95)  # startup delay - offset from the other loops
    while True:
        if not await _pass_claimed(JobName.PROGRAM_SLA, interval):
            await asyncio.sleep(interval)
            continue
        try:
            async with record_job_run(JobName.PROGRAM_SLA, db_factory=SessionLocal) as _m:
                def _one_pass():
                    db = SessionLocal()
                    try:
                        out = {"realerted": len(program_responses.sla_sweep(db))}
                        # Staff alerts that failed to send: retried on their
                        # own row, once claimed (alert_ledger.retry_failed).
                        try:
                            from app.services.programs import alert_ledger as _al
                            out["alert_retries"] = _al.retry_failed(db)
                        except Exception:                # noqa: BLE001
                            db.rollback()
                            _logger.exception("alert retry pass failed")
                        # SCI STAGING ONLY: refresh the made-up demo families once per
                        # Central day so "today" always has replies. A no-op
                        # (fails closed) anywhere but the SCI staging database.
                        try:
                            from app.services import sci_staging_demo as _demo
                            _d = _demo.ensure(db)
                            if _d.get("families"):
                                out["staging_demo"] = _d["families"]
                        except Exception:                # noqa: BLE001
                            db.rollback()
                        # Campaign email touches. Returns at once unless
                        # PROGRAM_EMAIL_TOUCHES_SENDING is on AND a campaign
                        # family is switched on; never raises out of the pass.
                        # STAGING ONLY: production reads the reply mailbox from
                        # the advisorflow-email-poller cron every 5 minutes. A
                        # staging stack without that cron sets
                        # INBOUND_MAILBOX_INPROCESS_POLL=on to read it here on
                        # the same 5-minute pace. Never set in production.
                        if (os.environ.get("INBOUND_MAILBOX_INPROCESS_POLL") or "").lower() in ("1", "true", "on", "yes"):
                            try:
                                from app.services.programs import email_touches as _et_pace
                                from datetime import timedelta as _td
                                if _et_pace.pass_due(key="mailbox_poll", every=_td(minutes=5)):
                                    from app.services.inbound_mailbox_service import poll_all_mailboxes
                                    mb = poll_all_mailboxes(db)
                                    out["mailbox"] = {k: mb[k] for k in ("mailboxes_polled", "mailbox_matched", "mailbox_errors")}
                            except Exception as exc:                 # noqa: BLE001
                                db.rollback()
                                _logger.error("in-process mailbox poll error: %s", exc, exc_info=True)
                        # Self-check: every 15 minutes compare plan with what
                        # happened; email the program's alert address once per
                        # problem per day.
                        try:
                            from app.services.programs import email_touches as _et_sc
                            from app.services.programs import self_check as _sc
                            from datetime import timedelta as _td_sc
                            if _et_sc.pass_due(key="self_check", every=_td_sc(minutes=15)):
                                out["self_check_alerts"] = _sc.alert_all(db)
                        except Exception as exc:                 # noqa: BLE001
                            db.rollback()
                            _logger.error("program self-check error: %s", exc, exc_info=True)
                        # Families who said yes to coming in and have no time
                        # an hour later: page the team (8 AM - 8 PM Central).
                        try:
                            from app.services.programs import email_touches as _et_sv
                            from app.services.programs import stuck_visits as _sv
                            from datetime import timedelta as _td_sv, datetime as _dt_sv
                            from zoneinfo import ZoneInfo as _ZI
                            _hr = _dt_sv.now(_ZI("America/Chicago")).hour
                            if 8 <= _hr < 20 and _et_sv.pass_due(key="stuck_visits", every=_td_sv(minutes=30)):
                                _n = _sv.alert_all(db)
                                if _n:
                                    out["stuck_visit_alerts"] = _n
                        except Exception as exc:                 # noqa: BLE001
                            db.rollback()
                            _logger.error("stuck-visit check error: %s", exc, exc_info=True)
                        # A family told a time by a person with nothing booked
                        # (Nov 16): page the team (7 AM - 9 PM Central).
                        try:
                            from app.services.programs import email_touches as _et_ub
                            from app.services.programs import unbooked_confirmations as _ub
                            from datetime import timedelta as _td_ub, datetime as _dt_ub
                            from zoneinfo import ZoneInfo as _ZI_ub
                            _hr_ub = _dt_ub.now(_ZI_ub("America/Chicago")).hour
                            if 7 <= _hr_ub < 21 and _et_ub.pass_due(key="unbooked", every=_td_ub(minutes=5)):
                                _n_ub = _ub.alert_all(db)
                                if _n_ub:
                                    out["unbooked_alerts"] = _n_ub
                        except Exception as exc:                 # noqa: BLE001
                            db.rollback()
                            _logger.error("unbooked-confirmation check error: %s", exc, exc_info=True)
                        # #385: the Central Alabama campaign exists (OFF, no copy).
                        try:
                            from app.services.programs import email_touches as _et_c385
                            from app.services.programs import campaigns as _c385
                            from datetime import timedelta as _td_c385
                            if _et_c385.pass_due(key="campaigns385", every=_td_c385(hours=6)):   # idempotent; retries
                                _c385.ensure_for_sci(db)
                                # #449: one-time undo of the Nov 1 resume (schedules only; runs once)
                                from app.services.programs import journey as _j449
                                _j449.repair_for_sci(db)
                                # #482: carrier failures recorded before the SMS
                                # recovery queue become reviewable holds (idempotent)
                                from app.services import sms_recovery as _rec482
                                _rec482.backfill_for_sci(db)
                        except Exception as exc:                 # noqa: BLE001
                            db.rollback()
                            _logger.error("campaign setup error: %s", exc, exc_info=True)
                        # Dec 7 2026: Restland File Review texts, ONE text each
                        # (exact old wording only; edited copy is kept). Idempotent.
                        try:
                            from app.services.programs import email_touches as _et_one
                            from app.services.programs import restland_one_text as _one
                            from datetime import timedelta as _td_one
                            if _et_one.pass_due(key="restland_one_text", every=_td_one(days=3650)):
                                _r_one = _one.apply(db)
                                if _r_one.get("changed"):
                                    out["restland_one_text"] = _r_one["changed"]
                        except Exception as exc:                 # noqa: BLE001
                            db.rollback()
                            _logger.error("restland one-text copy error: %s", exc, exc_info=True)
                        # Dec 7 2026: numbers the carrier says do not exist
                        # (30005) go on the do-not-contact list for now - also
                        # the ones that failed before the rule. Idempotent.
                        try:
                            from app.services.programs import email_touches as _et_dead
                            from app.services import sms_recovery as _rec_dead
                            from datetime import timedelta as _td_dead
                            if _et_dead.pass_due(key="dead_numbers", every=_td_dead(hours=6)):
                                _n_dead = _rec_dead.backfill_dead_numbers(db)
                                if _n_dead.get("suppressed"):
                                    out["dead_numbers_suppressed"] = _n_dead["suppressed"]
                        except Exception as exc:                 # noqa: BLE001
                            db.rollback()
                            _logger.error("dead-number backfill error: %s", exc, exc_info=True)
                        # #378 appointment-first copy: replaces ONLY the exact
                        # pre-#378 wording (edited copy is kept). Idempotent;
                        # after the first pass it changes nothing.
                        try:
                            from app.services.programs import email_touches as _et_c378
                            from app.services.programs import appointment_copy as _c378
                            from datetime import timedelta as _td_c378
                            if _et_c378.pass_due(key="copy378", every=_td_c378(days=3650)):   # once per start
                                _c = _c378.apply_for_sci(db)
                                if _c and _c.get("changed"):
                                    out["copy378"] = _c["changed"]
                        except Exception as exc:                 # noqa: BLE001
                            db.rollback()
                            _logger.error("appointment-first copy upgrade error: %s", exc, exc_info=True)
                        # Nightly practice run (about 6 AM Central): the setter
                        # answers the regression conversations in practice
                        # mode; the team is told only when one goes wrong.
                        try:
                            from app.services.programs import practice_run as _pr
                            _p = _pr.run_if_due(db)
                            if _p:
                                out["practice_run"] = _p
                        except Exception as exc:                 # noqa: BLE001
                            db.rollback()
                            _logger.error("practice run error: %s", exc, exc_info=True)
                        # Appointment setter: replies held for the family's
                        # contact hours go out once those hours open.
                        try:
                            from app.services.programs import ai_setter as _setter
                            _sw = _setter.sweep(db)
                            if _sw.get("sent"):
                                out["setter_sent"] = _sw["sent"]
                            # Contextual follow-ups that are due (times offered
                            # and unanswered, guide sent, "check back later").
                            _fu = _setter.followup_sweep(db)
                            if _fu.get("sent") or _fu.get("drafted"):
                                out["setter_followups"] = _fu
                        except Exception as exc:                 # noqa: BLE001
                            db.rollback()
                            _logger.error("appointment setter sweep error: %s", exc, exc_info=True)
                        # Restland handoff sheet: its own loop now
                        # (_handoff_sheet_loop), so a booking reaches the sheet
                        # within seconds instead of up to 7 minutes.
                        # Daily batch: programs whose manager switched it on
                        # approve the day's new people once, on sending days.
                        try:
                            from app.services.programs import daily_batch as _db_batch
                            done = _db_batch.run(db)
                            if done:
                                out["daily_batch"] = done
                        except Exception as exc:                 # noqa: BLE001
                            db.rollback()
                            _logger.error("program daily batch error: %s", exc, exc_info=True)
                        # Appointment messages (Issue #507): returns at once for
                        # every program that hasn't switched them on.
                        try:
                            from app.services.programs import appointment_notifications as _apn
                            _r = _apn.run(db)
                            if _r.get("sent") or _r.get("failed") or _r.get("skipped"):
                                out["appointment_messages"] = _r
                        except Exception as exc:                 # noqa: BLE001
                            db.rollback()
                            _logger.error("appointment messages error: %s", exc, exc_info=True)
                        # Owner, Nov 24: a booking made by a background job
                        # that could not reach Google Calendar is put on the
                        # calendar here (the web service has the calendar keys).
                        try:
                            from app.services.programs import appointment_ops as _aops
                            _cal = _aops.add_missing_calendar_events(db)
                            if _cal.get("added") or _cal.get("failed"):
                                out["calendar_repair"] = _cal
                        except Exception as exc:                 # noqa: BLE001
                            db.rollback()
                            _logger.error("calendar repair error: %s", exc, exc_info=True)
                        try:
                            from app.services.programs import email_touches as _et
                            if _et.sending_enabled() and _et.pass_due():
                                r = _et.run(db)
                                out["email_touches"] = {k: r[k] for k in ("sent", "failed", "blocked", "skipped")}
                        except Exception as exc:                 # noqa: BLE001
                            db.rollback()
                            _logger.error("program email touches error: %s", exc, exc_info=True)
                        return out
                    finally:
                        db.close()
                report = await _off_loop(_one_pass)
                _m.update(report)
        except Exception as exc:                               # noqa: BLE001
            _logger.error("program_sla error: %s", exc, exc_info=True)
        await asyncio.sleep(interval)


@app.on_event("startup")
async def on_startup():
    # 0. THE ENVIRONMENT BOUNDARY. Before the database is touched, before a
    #    migration runs, before a single router can serve anything.
    #
    #    In the demo environment this installs a default-deny egress firewall
    #    and then REFUSES TO BOOT if either the firewall did not install or the
    #    database looks like production. Both failures raise out of here on
    #    purpose: a demo process that came up attached to real data, or with no
    #    firewall, is far more dangerous than one that will not start at all.
    #
    #    In production and staging this is a no-op beyond one log line. Nothing
    #    below it changes behaviour for a non-demo process.
    from app.services import environment as _env
    _firewall_ok = False
    if _env.is_demo():
        from app.services import demo_firewall as _fw
        _firewall_ok = _fw.install()
    _env.assert_safe(firewall_installed=_firewall_ok)

    # 0b. THE EMERGENCY BRAKE. Wraps the provider transports so that, when
    #     OUTBOUND_EMERGENCY_STOP is set, no SMS, call or email can leave by any
    #     code path. Released (the default) it calls straight through.
    from app.services import outbound_brake as _brake
    _brake.install()

    # 1. Create any brand-new tables
    Base.metadata.create_all(bind=engine)

    # 1-volt. One-time VOLT prospect import from VOLT_PROSPECT_IMPORT (no-op when unset).
    try:
        from app.deps import SessionLocal as _SLp
        from app.services.volt import prospects as _vp
        _dbp = _SLp()
        try:
            _vp.import_from_env(_dbp)
        finally:
            _dbp.close()
    except Exception as _exc:                            # noqa: BLE001
        import logging as _lg
        _lg.getLogger(__name__).error("volt prospect import failed: %s", type(_exc).__name__)

    # 1a. A campaign day off (CAMPAIGN_PAUSE_UNTIL): set the listed workspaces'
    #     switches to resume on their own when the pause ends.
    try:
        from app.deps import SessionLocal as _SL
        _db = _SL()
        try:
            _brake.restore_switches_for_resume(_db)
        finally:
            _db.close()
    except Exception as _exc:                            # noqa: BLE001
        import logging as _lg
        _lg.getLogger(__name__).error("campaign pause restore failed: %s", _exc)

    # 2. Safe column/enum migrations (idempotent — no-ops if already applied)
    #
    # ══ THIS IS NOW THE BACKSTOP, NOT THE MIGRATION STRATEGY ══════════════
    #
    # `python -m app.migrate` runs as the service's preDeployCommand and owns
    # schema changes: it preflights, migrates, and fails the DEPLOY if the
    # database cannot take the change — before this process exists and before
    # the healthy old instance is retired. By the time startup gets here the
    # work is normally already done and every statement below is a no-op.
    #
    # It still runs, on purpose, for the environments that have no pre-deploy
    # step: local development, the test suite, and any service started without
    # one. Removing it would make a missing preDeployCommand fail silently as
    # a missing column hours later.
    #
    # SKIP_STARTUP_MIGRATIONS exists for processes that must never migrate —
    # `advisorflow-voice` runs this same ASGI app and has no business changing
    # the schema. It defaults to OFF so a service that is not configured keeps
    # today's behaviour rather than quietly skipping migrations it needed.
    import logging as _logging
    import os as _os
    from app.auto_migrate import RequiredSchemaMissing, run_auto_migrations
    if _os.environ.get("SKIP_STARTUP_MIGRATIONS", "").strip().lower() in (
            "1", "true", "yes"):
        _logging.getLogger(__name__).info(
            "SKIP_STARTUP_MIGRATIONS is set — this process will not change the "
            "schema. The pre-deploy migration step owns it.")
    else:
        try:
            run_auto_migrations(engine)
        except RequiredSchemaMissing as _schema_error:
            # DIE, IMMEDIATELY AND VISIBLY. A column missing from `users` or
            # `organizations` means every authenticated request 500s while
            # /health cheerfully reports "ok" — the process is running, after
            # all. Refusing to start is the only honest answer, and it puts
            # the reason in the deploy log instead of in a customer's face.
            #
            # Raising also stops the pile-up: a process that exits cannot sit
            # in "Waiting for application startup" adding another lock waiter
            # for every retry.
            _logging.getLogger(__name__).critical("%s", _schema_error)
            raise

    # 2a-acq. EVOSYS ACQUISITION ADMINS the owner named (ACQUISITION_ADMIN_EMAILS).
    #         Adds program_admin grants only; never revokes; never God. #452.
    try:
        from app.deps import SessionLocal as _SL
    except Exception:  # pragma: no cover
        _SL = None
    try:
        if _SL is not None:
            from app.services.acquisition.admins import bootstrap as _acq_bootstrap
            _s = _SL()
            try:
                _acq_bootstrap(_s)
            finally:
                _s.close()
    except Exception:
        import logging as _logging
        _logging.getLogger(__name__).warning("acquisition admin bootstrap skipped", exc_info=True)
    # 2a-acq-wf. HARVEY WORKFORCE first start (#452). ACQUISITION_WORKFORCE_AUTOSTART=practice
    #         starts the workforce in PRACTICE mode only if nobody has ever touched
    #         its controls; once anyone presses a button, the owner's choice stands.
    try:
        if _SL is not None:
            from app.services.acquisition.workforce import autostart as _wf_autostart
            _s = _SL()
            try:
                _wf_autostart(_s)
            finally:
                _s.close()
    except Exception:
        import logging as _logging
        _logging.getLogger(__name__).warning("acquisition workforce autostart skipped", exc_info=True)

    # 2a-pre. CRM CONNECTION SECRETS — encrypt any plaintext api_key_encrypted /
    #         webhook_secret rows left over from before crm_secrets.py existed.
    #         Idempotent: already-encrypted rows are detected and skipped. Fails
    #         soft: a migration error is logged but does not prevent startup.
    try:
        from app.services.crm_secrets import migrate_crm_connection_secrets
        _crm_sec = migrate_crm_connection_secrets(engine)
        if _crm_sec.get("encrypted", 0):
            import logging as _logging
            _logging.getLogger(__name__).warning(
                "crm_secrets startup migration: encrypted %d previously-plaintext "
                "secret(s) across %d scanned connection(s)",
                _crm_sec["encrypted"], _crm_sec["scanned"])
    except Exception:
        import logging as _logging
        _logging.getLogger(__name__).warning(
            "crm_secrets startup migration failed — existing rows unchanged",
            exc_info=True)

    # 2a. WORKSPACE MEMBERSHIP BACKFILL — the migration off the single column.
    #
    #     Customer tenancy was `users.organization_id` and nothing else, so
    #     `Membership` with SCOPE_CUSTOMER_ORG existed and granted nothing. It
    #     is the authority for workspace ENTRY now, which means every existing
    #     customer user needs the row their column already implies before the
    #     switcher can be right about them.
    #
    #     Writes only what the column says: no inference, no widening, nobody
    #     reaches anything they could not reach before it ran. Idempotent, so it
    #     is a no-op on every restart after the first, and it runs again per
    #     person at login so a user created between deploys is never stranded.
    # 2b. System config table — stores god_admin-controlled global settings
    #     (role permission overrides, feature flags, etc.)
    #
    #     CREATED BEFORE THE BACKFILL BELOW, DELIBERATELY. The backfill records
    #     its own completion here, and it fails soft on a missing table - so
    #     with the old ordering the marker silently never persisted and the
    #     legacy column would have stayed a live source forever while the code
    #     claimed otherwise.
    try:
        with engine.connect() as conn:
            conn.execute(_text("""
                CREATE TABLE IF NOT EXISTS system_config (
                    key   VARCHAR PRIMARY KEY,
                    value TEXT NOT NULL
                )
            """))
            conn.commit()
    except Exception as e:
        import logging as _logging
        _logging.getLogger(__name__).warning("system_config table migration note: %s", e)

    try:
        from app.deps import SessionLocal as _SL
        from app.services import workspace_access as _wa
        _db = _SL()
        try:
            _rep = _wa.backfill_from_legacy_column(_db)
            import logging as _logging
            _wl = _logging.getLogger(__name__)
            if not _rep["ran"]:
                _wl.info("workspace backfill already complete at %s - the legacy "
                         "column is no longer a source", _rep["complete_at"])
            else:
                # Reported at startup, not just counted: an operator needs to be
                # able to see WHICH memberships a migration created, and every
                # id it refused as stale or non-customer.
                _wl.info(
                    "workspace backfill: candidates=%d created=%d existing=%d "
                    "revoked-left=%d refused-stale=%d refused-platform=%d",
                    _rep["candidates"], _rep["created"], _rep["skipped_existing"],
                    _rep["skipped_revoked"], _rep["refused_stale_org"],
                    _rep["refused_platform_org"])
                for _row in _rep["created_rows"]:
                    _wl.info("  backfilled membership: user=%s org=%s role=%s",
                             _row["user_id"], _row["organization_id"], _row["role"])
        finally:
            _db.close()
    except Exception as e:
        import logging as _logging
        _logging.getLogger(__name__).warning("workspace membership backfill note: %s", e)

    # 3. AI-conversation columns on pipeline_conversations (IF NOT EXISTS)
    migration_sql = """
        ALTER TABLE pipeline_conversations
            ADD COLUMN IF NOT EXISTS touch_number            INTEGER     DEFAULT 0,
            ADD COLUMN IF NOT EXISTS next_send_at            TIMESTAMP   NULL,
            ADD COLUMN IF NOT EXISTS paused                  BOOLEAN     DEFAULT FALSE,
            ADD COLUMN IF NOT EXISTS paused_reason           VARCHAR     NULL,
            ADD COLUMN IF NOT EXISTS started_at              TIMESTAMP   NULL,
            ADD COLUMN IF NOT EXISTS completed_at            TIMESTAMP   NULL,
            ADD COLUMN IF NOT EXISTS messages_sent           INTEGER     DEFAULT 0,
            ADD COLUMN IF NOT EXISTS replies_received        INTEGER     DEFAULT 0,
            ADD COLUMN IF NOT EXISTS ai_responses_sent       INTEGER     DEFAULT 0,
            ADD COLUMN IF NOT EXISTS ai_responses_flagged    INTEGER     DEFAULT 0,
            ADD COLUMN IF NOT EXISTS last_outbound_at        TIMESTAMP   NULL,
            ADD COLUMN IF NOT EXISTS last_inbound_at         TIMESTAMP   NULL,
            ADD COLUMN IF NOT EXISTS booking_link_sent_at    TIMESTAMP   NULL,
            ADD COLUMN IF NOT EXISTS booked_at               TIMESTAMP   NULL,
            ADD COLUMN IF NOT EXISTS confirmed_at            TIMESTAMP   NULL,
            ADD COLUMN IF NOT EXISTS appointment_kept_at     TIMESTAMP   NULL,
            ADD COLUMN IF NOT EXISTS sale_recorded_at        TIMESTAMP   NULL,
            ADD COLUMN IF NOT EXISTS booking_notification_sent      BOOLEAN DEFAULT FALSE,
            ADD COLUMN IF NOT EXISTS confirmation_notification_sent BOOLEAN DEFAULT FALSE,
            ADD COLUMN IF NOT EXISTS ai_direction            VARCHAR     NULL,
            ADD COLUMN IF NOT EXISTS updated_at              TIMESTAMP   NULL;
    """
    try:
        with engine.connect() as conn:
            conn.execute(_text(migration_sql))
            conn.commit()
    except Exception as e:
        import logging as _logging
        _logging.getLogger(__name__).warning("pipeline_conversations migration note: %s", e)

    # 3b. Ensure all performance-critical indexes exist on the leads table.
    #     CREATE INDEX IF NOT EXISTS is idempotent — safe to run on every startup.
    #     These cover the filter + sort combos the leads page uses most.
    _index_migrations = [
        # Tier filter (very common on leads page)
        "CREATE INDEX IF NOT EXISTS ix_leads_org_tier ON leads (organization_id, tier);",
        # Engagement temperature filter (hot/warm/cold selector)
        "CREATE INDEX IF NOT EXISTS ix_leads_org_temp ON leads (organization_id, engagement_temperature);",
        # created_at ordering — every paginated query sorts by this
        "CREATE INDEX IF NOT EXISTS ix_leads_org_created ON leads (organization_id, created_at DESC);",
        # updated_at ordering — recent-leads endpoint
        "CREATE INDEX IF NOT EXISTS ix_leads_org_updated ON leads (organization_id, updated_at DESC);",
        # import_list_name — list management and dedup queries
        "CREATE INDEX IF NOT EXISTS ix_leads_org_import_list ON leads (organization_id, import_list_name);",
        # last_messaged_at — "sent today" badge on leads list
        "CREATE INDEX IF NOT EXISTS ix_leads_org_last_messaged ON leads (organization_id, last_messaged_at DESC);",
        # Messages table — conversation history loads per lead
        "CREATE INDEX IF NOT EXISTS ix_messages_lead_sent ON messages (lead_id, sent_at DESC);",
        # Replies table — inbound history per lead
        "CREATE INDEX IF NOT EXISTS ix_replies_lead_received ON replies (lead_id, received_at DESC);",
    ]
    for _idx_sql in _index_migrations:
        try:
            with engine.connect() as conn:
                conn.execute(_text(_idx_sql))
                conn.commit()
        except Exception as e:
            import logging as _logging
            _logging.getLogger(__name__).warning("Index migration note (%s): %s", _idx_sql[:60], e)

    # 3c. GOD-10 — durable job_runs table for background-loop lifecycle tracking.
    #     CREATE TABLE / INDEX IF NOT EXISTS are idempotent — safe every startup.
    _job_runs_ddl = [
        """
        CREATE TABLE IF NOT EXISTS job_runs (
            id            BIGSERIAL    PRIMARY KEY,
            job_name      VARCHAR(64)  NOT NULL,
            started_at    TIMESTAMP    NOT NULL DEFAULT NOW(),
            finished_at   TIMESTAMP    NULL,
            status        VARCHAR(16)  NOT NULL DEFAULT 'running',
            error_summary VARCHAR(512) NULL,
            duration_ms   INTEGER      NULL,
            metrics       JSONB        NULL
        );
        """,
        "CREATE INDEX IF NOT EXISTS ix_job_runs_job_name   ON job_runs (job_name);",
        "CREATE INDEX IF NOT EXISTS ix_job_runs_started_at ON job_runs (started_at DESC);",
    ]
    for _ddl in _job_runs_ddl:
        try:
            with engine.connect() as conn:
                conn.execute(_text(_ddl))
                conn.commit()
        except Exception as e:
            import logging as _logging
            _logging.getLogger(__name__).warning("job_runs DDL note: %s", e)

    # 4. Ensure the master super_admin account has the correct role.
    #    NOTE: password_hash is intentionally NOT set here — it would overwrite
    #    any password change made through the app on every deploy.
    #    Email is read from SUPER_ADMIN_EMAIL env var (not hardcoded) so it
    #    can be changed without a code deploy and never leaks in source.
    import os as _os
    _super_admin_email = _os.environ.get("SUPER_ADMIN_EMAIL", "")
    if _super_admin_email:
        try:
            with engine.connect() as conn:
                conn.execute(_text(
                    "UPDATE users SET role='super_admin', must_change_password=FALSE "
                    "WHERE email=:email"
                ), {"email": _super_admin_email})
                conn.commit()
        except Exception as e:
            import logging as _logging
            _logging.getLogger(__name__).warning("Super admin role migration note: %s", e)
    else:
        import logging as _logging
        _logging.getLogger(__name__).warning(
            "SUPER_ADMIN_EMAIL env var not set — skipping super_admin role grant on startup."
        )

    # 4b. Ensure the god_admin account exists and has the correct role.
    #     GOD_ADMIN_EMAIL must be set in Render env vars (never hardcoded).
    #     If the account doesn't exist yet it is created with the password from
    #     the GOD_ADMIN_INIT_PW env var. There is NO hardcoded fallback: when
    #     that var is unset we skip account creation entirely and only ensure
    #     the role on an account that already exists.
    #     This runs on every startup — idempotent, safe.
    _god_admin_email = _os.environ.get("GOD_ADMIN_EMAIL", "")
    if _god_admin_email:
        try:
            import bcrypt as _bcrypt
            # No hardcoded fallback. If GOD_ADMIN_INIT_PW is unset we never seed a
            # password — we only ensure the role on an account that already exists.
            _init_pw = _os.environ.get("GOD_ADMIN_INIT_PW", "")
            _pw_hash = (
                _bcrypt.hashpw(_init_pw.encode(), _bcrypt.gensalt()).decode()
                if _init_pw else None
            )
            with engine.connect() as conn:
                # NOTE (Aug 27 2026): this block used to INSERT an organization
                # called 'org-god-platform' and make the owner a member of it.
                # Both halves were wrong.
                #
                # The platform owner is not a customer, so giving them a
                # customer organization gave every unguarded
                # `organization_id == current_user.organization_id` filter a
                # real, query-visible org to match. A context-less owner then
                # read and wrote that pseudo-org's tenant data instead of
                # failing, which is how an imported lead could land somewhere
                # that belonged to nobody.
                #
                # New deployments no longer get the row, and new owner accounts
                # are created NEUTRAL (organization_id NULL). Existing rows are
                # deliberately NOT touched here: silently mutating production
                # identities on boot is exactly the "blindly modify production
                # records" failure this project forbids. The pseudo-org is made
                # inert instead (app/services/platform_owner.py), reported by
                # GET /god/platform-owner/state, and cleared only by an
                # explicit, audited POST /god/platform-owner/neutralize.
                #
                # Create the god_admin user only if they don't already exist.
                # Skipped when GOD_ADMIN_INIT_PW is unset, so we never create an
                # account with an empty password. The role UPDATE below still runs.
                if _pw_hash:
                  conn.execute(_text("""
                    INSERT INTO users (id, organization_id, email, full_name, password_hash,
                                       role, is_active, must_change_password, failed_login_attempts)
                    SELECT
                        gen_random_uuid(),
                        NULL,
                        :email,
                        'Mike Simmons',
                        :pw_hash,
                        'god_admin',
                        TRUE,
                        FALSE,
                        0
                    WHERE NOT EXISTS (SELECT 1 FROM users WHERE email = :email)
                """), {"email": _god_admin_email, "pw_hash": _pw_hash})
                # Always ensure the role is correct (upgrades pre-existing accounts too)
                conn.execute(_text(
                    "UPDATE users SET role='god_admin', must_change_password=FALSE, full_name='Mike Simmons' "
                    "WHERE email=:email"
                ), {"email": _god_admin_email})
                conn.commit()
        except Exception as e:
            import logging as _logging
            _logging.getLogger(__name__).warning("God admin upsert note: %s", e)
    else:
        import logging as _logging
        _logging.getLogger(__name__).warning(
            "GOD_ADMIN_EMAIL env var not set — skipping god_admin upsert on startup."
        )

    # 5. Seed default Platform records (idempotent — ON CONFLICT DO NOTHING)
    _platform_seed_sql = """
        INSERT INTO platforms (id, name, slug, domain, support_email, is_active)
        VALUES
            ('plt-bookaboost',    'BookaBoost',    'bookaboost',    'app.bookaboost.live',   'support@bookaboost.live',   TRUE),
            ('plt-evosyspro',     'EvoSys Pro',    'evosyspro',     'app.evosyspro.live',    'support@evosyspro.live',    TRUE),
            ('plt-harmonyhustle', 'Harmony Hustle','harmonyhustle', 'app.harmonyhustle.com', 'support@harmonyhustle.com', TRUE)
        ON CONFLICT (slug) DO NOTHING;
    """
    try:
        with engine.connect() as conn:
            conn.execute(_text(_platform_seed_sql))
            conn.commit()
    except Exception as e:
        import logging as _logging
        _logging.getLogger(__name__).warning("Platform seed note: %s", e)

    # 6. START ONLY THE SCHEDULERS THIS SERVICE OWNS.
    #
    # These five used to be started unconditionally. `advisorflow-voice` runs
    # this same ASGI app, so it started all five too, and every background job
    # in the platform ran at exactly twice its configured rate - 1,436
    # ai_conversation_loop runs in 24 hours against 720 configured, visible in
    # `job_runs` as pairs 1-2 seconds apart.
    #
    # Two runners a second apart on `pipeline_conversations WHERE next_send_at
    # <= now` is a double-send waiting for the gap between read and write to
    # widen. So this is a correctness fix, not only a cost one.
    #
    # Ownership lives in ONE table, app/service_role.py. A process whose role
    # is unknown starts nothing: every loop here can eventually text or email a
    # customer, and a process that cannot say what it is has no business doing
    # that.
    from app import service_role as _role
    from app.models.job_models import JobName
    _plan = _role.log_startup_plan()
    _loop_factories = {
        JobName.REVIEW_REQUEST:       _review_request_loop,
        JobName.AI_CONVERSATION:      _ai_conversation_loop,
        JobName.CADENCE_LOOP:         _cadence_loop,
        JobName.SUPPORT_INTELLIGENCE: _support_intelligence_loop,
        JobName.SESSION_CLEANUP:      _session_cleanup_loop,
        JobName.SALES_REMINDERS:      _sales_reminder_loop,
        JobName.EVOSENSE_HUNT:        _evosense_hunt_loop,
        JobName.WHOLESALE_EXCEPTIONS: _wholesale_exception_loop,
        JobName.PROGRAM_SLA:          _program_sla_loop,
        JobName.PROGRAM_TEXT_SLOTS:   _program_text_slot_loop,
        JobName.HANDOFF_SHEET:        _handoff_sheet_loop,
        JobName.WEB_PUSH:             _web_push_loop,
        JobName.VOLT_DEV_RELAY:       _volt_dev_relay_loop,
        JobName.VOLT_SHEETS:          _volt_sheets_loop,
        JobName.AI_WORKFORCE_WORKER:  _ai_workforce_worker_loop,
        JobName.ACQUISITION_WORKFORCE: _acquisition_workforce_loop,
        JobName.SERVICE_OPS_RECURRING: _service_ops_recurring_loop,
        JobName.EVOSYS_SALES_OUTREACH: _evosys_sales_outreach_loop,
    }
    # Rows left 'running' by a process that was killed mid-pass (OOM, deploy)
    # are closed as errors with the reason, by the process that owns the loops,
    # off the event loop. See job_run_service.close_abandoned_runs.
    if _plan["start"]:
        async def _close_abandoned():
            try:
                from app.services.job_run_service import close_abandoned_runs
                from app.deps import SessionLocal as _SL
                await asyncio.to_thread(close_abandoned_runs, _SL)
            except Exception:                                    # noqa: BLE001
                _logging.getLogger(__name__).warning("abandoned job-run close skipped", exc_info=True)
        asyncio.create_task(_close_abandoned())
    for _job_name in _plan["start"]:
        _factory = _loop_factories.get(_job_name)
        if _factory is None:
            # A name in the ownership table with no loop behind it. Refuse
            # silently-nothing: say so, because the alternative is a scheduler
            # everyone believes is running.
            _logging.getLogger(__name__).error(
                "service_role owns %r but app.main has no loop for it; it will "
                "not run.", _job_name)
            continue
        asyncio.create_task(_factory())


def _build_metadata() -> dict:
    """What commit is actually running, from the deployment environment.

    ═══════════════════════════════════════════════════════════════════════
    WHY THIS EXISTS
    ═══════════════════════════════════════════════════════════════════════

    Because "is my change live?" had no answer. A push, a green build and a
    healthy service prove that SOMETHING is deployed; they do not prove WHICH
    commit, and a change that adds no new route is invisible from outside.
    Verification degenerated into waiting a plausible number of minutes and
    assuming - which is exactly how a stale build gets signed off.

    Render sets RENDER_GIT_COMMIT on every deploy. It is read here, never
    hard-coded: a literal hash in source would be a number that agreed with
    itself and told nobody anything, and it would go stale the moment it
    mattered.

    NOTHING SENSITIVE. A commit SHA, a branch name and an environment label
    are already public in the repository. No token, no repository URL with
    credentials, no other environment variables - this endpoint is
    unauthenticated, so it may only ever say things that are safe for anyone
    to read.

    Absent metadata reports "unknown" rather than failing. Local development
    has no RENDER_GIT_COMMIT and must still boot and answer.
    """
    import os as _os

    commit = (_os.environ.get("RENDER_GIT_COMMIT")
              or _os.environ.get("GIT_COMMIT")
              or _os.environ.get("SOURCE_VERSION")   # generic PaaS fallback
              or "unknown")
    branch = _os.environ.get("RENDER_GIT_BRANCH") or "unknown"

    # RENDER_SERVICE_ID present means a Render deploy; its absence means local
    # or another host. Stated rather than guessed at from the hostname.
    # APP_ENV (app/services/environment.py) names staging/demo explicitly;
    # without it a Render deploy is production and anything else development.
    _app_env = (_os.environ.get("APP_ENV") or "").strip().lower()
    environment = (_app_env if _app_env in ("production", "staging", "demo")
                   else "production" if _os.environ.get("RENDER_SERVICE_ID")
                   else "development")

    return {
        "commit": commit,
        "commit_short": commit[:7] if commit != "unknown" else "unknown",
        "branch": branch,
        "environment": environment,
    }


# HEAD AS WELL AS GET, AND THAT IS NOT A PREFERENCE.
#
# RFC 9110: HEAD is identical to GET except that the server must not send a
# body. A resource that answers GET and refuses HEAD is answering incorrectly.
#
# Production was doing exactly that. An external uptime monitor probes this
# endpoint from several regions on a rotation, and the probes are split: some
# regions send GET and get 200, others send HEAD and got
#
#     "HEAD /health HTTP/1.1" 405 Method Not Allowed
#
# every few minutes, indefinitely - roughly half of every monitor's checks
# failing against a service that was perfectly healthy. Two costs: a log full
# of 405s that a real problem has to be spotted among, and an availability
# figure that was wrong in the direction that stops anyone believing it.
#
# FastAPI does not add HEAD to a GET route the way plain Starlette does, so it
# has to be said. `api_route` with both methods is the whole fix; the body is
# suppressed for HEAD by the protocol layer, so this function is unchanged.
@app.api_route("/health", methods=["GET", "HEAD"])
async def health_check():
    # ASYNC ON PURPOSE (Nov 23 outage): a plain `def` runs in the same worker
    # thread pool as every database-backed route, so when those threads were
    # all waiting on the database this probe waited too, timed out after 5 s,
    # and Render restarted a server that was busy, not dead - killing texts
    # mid-send. It touches nothing but the deploy environment, so it answers
    # from the event loop. /health/ready still checks the database.
    # `status` and `phase` are unchanged so nothing consuming this breaks;
    # `build` is added alongside them.
    return {"status": "ok", "phase": "1", "build": _build_metadata()}


from app.deps import get_db as _deps_get_db  # noqa: E402


@app.get("/health/ready")
def health_ready(db=Depends(_deps_get_db)):
    """Readiness, component by component - app, database, jobs. Public on
    purpose (a monitor needs it) and therefore says nothing about providers or
    secrets; the owner console's /god/system-health has the detail. Optional
    providers never make this unhealthy. See app/services/readiness.py."""
    from app.services import readiness
    return readiness.report(db, detail=False)


@app.get("/version")
def version():
    """The same build metadata on its own, for deploy verification.

    Separate from /health so a deploy check does not depend on the shape of a
    liveness probe, and so a monitor can poll one without parsing the other.
    """
    return _build_metadata()


# touched Thu Jul  9 12:08:59 UTC 2026


# LOCATION LINKS - registered LAST: one-part catch-all, answers only on a location host.
from app.routers.location_link_router import router as location_link_router  # noqa: E402
app.include_router(location_link_router)
