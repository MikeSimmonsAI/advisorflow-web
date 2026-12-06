"""Restland BookIT (owner directive v2.0, Nov 25 2026) - additive tables.

BookIT is the handoff sheet's work inside EvoSys, plus what the sheet never
had: structured sales with line items and attribution, Permission to Access /
Planning Guide status, Evo 6 Block family networks (parent batch + child
contacts), ADD Lead family-care cases, family service requests, the close-
ticket disposition, notifications and an audit trail.

Everything here is ADDITIVE. Appointments stay BookingLink, follow-ups stay
ProgramConversation, families stay Lead, the team stays ProgramTeamMember,
assignment stays HandoffSheetRow - BookIT points at those by id and never
copies them, so the sheet, the app and BookIT read the same records.

Money is integer cents, calculated on the server (services/bookit/sales.py).
"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (Boolean, Column, Date, DateTime, ForeignKey, Index, Integer, String, Text,
                        UniqueConstraint)

from app.models.models import Base


def _uuid() -> str:
    return str(uuid.uuid4())


# ── vocabularies (strings, not DB enums: additive and SQLite-safe) ───────────

ACQUISITION_SOURCES = ("evosys_appointment", "evosys_follow_up", "evo6_block", "add_lead", "independent", "unknown")
SALE_STATUSES = ("closed", "pending", "void")
SALES_DISPOSITIONS = ("closed_sale", "no_sale", "pending_decision", "follow_up_needed")
DEFAULT_CATEGORIES = ("Cemetery property", "Funeral arrangements", "Mausoleum / niche", "Memorial / marker",
                      "Cremation arrangements", "Opening / closing", "Other products or services")
PTA_STATUSES = ("not_reviewed", "pending", "completed", "needs_update")
PPG_STATUSES = ("not_provided", "provided", "reviewed")
EVO6_COLLECTION = ("not_started", "partial", "complete", "declined")
CONTACT_VALIDATION = ("pending", "valid", "invalid", "duplicate")
ENROLLMENT_STATES = ("not_enrolled", "pending_approval", "enrolled", "paused", "stopped", "completed")
REFERRAL_KINDS = ("evo6", "add")
ADD_STATUSES = ("intake", "review", "contact", "assist", "waiting_family", "resolved")
SERVICE_STATUSES = ("new", "assigned", "in_progress", "waiting_info", "resolved", "closed")
PRIORITIES = ("normal", "high", "urgent")


class BookitSale(Base):
    """One contract (or a pending opportunity). Counted once however many
    appointments touch it. Lines hold the money; the header holds totals the
    server computed from them."""
    __tablename__ = "bookit_sales"
    __table_args__ = (UniqueConstraint("organization_id", "idempotency_key", name="uq_bookit_sale_idem"),
                      Index("ix_bookit_sales_org_status", "organization_id", "status"))

    id = Column(String, primary_key=True, default=_uuid)
    organization_id = Column(String, nullable=False, index=True)
    idempotency_key = Column(String, nullable=False)          # repeated submits -> one sale
    lead_id = Column(String, nullable=True, index=True)       # the family
    appointment_id = Column(String, nullable=True, index=True)   # BookingLink id
    follow_up_id = Column(String, nullable=True)              # FU-<conversation id> it came from
    acquisition_source = Column(String, nullable=False, default="unknown")
    booking_source = Column(String, nullable=True)            # ai | self_booked | follow_up | manual | public_link
    campaign_key = Column(String, nullable=True)
    referral_batch_id = Column(String, nullable=True)
    referral_contact_id = Column(String, nullable=True)
    add_case_id = Column(String, nullable=True)
    referring_advisor = Column(String, nullable=True)
    assigned_advisor = Column(String, nullable=True)
    closing_advisor = Column(String, nullable=True)
    contract_ref = Column(String, nullable=True)
    sale_date = Column(Date, nullable=True)
    gross_cents = Column(Integer, nullable=False, default=0)
    discount_cents = Column(Integer, nullable=False, default=0)   # line discounts + contract discount
    adjustment_cents = Column(Integer, nullable=False, default=0)
    net_cents = Column(Integer, nullable=False, default=0)
    currency = Column(String, nullable=False, default="USD")
    status = Column(String, nullable=False, default="closed")
    amount_missing = Column(Boolean, nullable=False, default=False)  # legacy "Sold? Yes" with no amount
    approval_status = Column(String, nullable=True)            # pending | approved | rejected | correction_requested
    approved_by = Column(String, nullable=True)
    approved_at = Column(DateTime, nullable=True)
    approval_note = Column(Text, nullable=True)
    notes = Column(Text, nullable=True)
    created_by = Column(String, nullable=True)
    updated_by = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class BookitSaleLine(Base):
    __tablename__ = "bookit_sale_lines"

    id = Column(String, primary_key=True, default=_uuid)
    sale_id = Column(String, ForeignKey("bookit_sales.id", ondelete="CASCADE"), nullable=False, index=True)
    position = Column(Integer, nullable=False, default=0)
    category = Column(String, nullable=False)
    description = Column(String, nullable=True)
    quantity = Column(Integer, nullable=False, default=1)
    unit_cents = Column(Integer, nullable=False, default=0)
    gross_cents = Column(Integer, nullable=False, default=0)
    discount_cents = Column(Integer, nullable=False, default=0)
    net_cents = Column(Integer, nullable=False, default=0)


class BookitAudit(Base):
    """Who changed what, when and why - ids and values, never message bodies."""
    __tablename__ = "bookit_audit"
    __table_args__ = (Index("ix_bookit_audit_entity", "organization_id", "entity", "entity_id"),)

    id = Column(String, primary_key=True, default=_uuid)
    organization_id = Column(String, nullable=False)
    entity = Column(String, nullable=False)                   # sale | disposition | referral | add_case | ...
    entity_id = Column(String, nullable=False)
    action = Column(String, nullable=False)                   # create | update | void | reassign | ...
    field = Column(String, nullable=True)
    old_value = Column(Text, nullable=True)
    new_value = Column(Text, nullable=True)
    reason = Column(Text, nullable=True)
    user_id = Column(String, nullable=True)
    user_name = Column(String, nullable=True)
    at = Column(DateTime, default=datetime.utcnow)      # UTC, set by the server
    # Dec 6 timestamps revision: which family it concerns, who/what did it,
    # and whether it worked. Rows written before this have none of these
    # (shown as "not recorded"; nothing is back-filled or guessed).
    lead_id = Column(String, nullable=True, index=True)
    source = Column(String, nullable=True)              # advisor | manager | automation | integration | import | migration
    outcome = Column(String, nullable=True)             # succeeded | failed | pending | blocked


class BookitPaperwork(Base):
    """Permission to Access and the Personal Planning Guide, per family.
    Separate from permission to send marketing (that stays on the lead)."""
    __tablename__ = "bookit_paperwork"
    __table_args__ = (UniqueConstraint("organization_id", "lead_id", name="uq_bookit_paperwork_lead"),)

    id = Column(String, primary_key=True, default=_uuid)
    organization_id = Column(String, nullable=False)
    lead_id = Column(String, nullable=False)
    pta_status = Column(String, nullable=False, default="not_reviewed")
    pta_completed_on = Column(Date, nullable=True)
    pta_advisor = Column(String, nullable=True)
    pta_appointment_id = Column(String, nullable=True)
    pta_document_ref = Column(String, nullable=True)
    pta_notes = Column(Text, nullable=True)
    ppg_status = Column(String, nullable=False, default="not_provided")
    ppg_on = Column(Date, nullable=True)
    # Dec 6 case file: evidence, how the guide went out, and mailing that is
    # only "mailed" once someone confirms it actually went
    pta_scope = Column(String, nullable=True)
    pta_verified_by = Column(String, nullable=True)
    pta_verified_on = Column(Date, nullable=True)
    ppg_channel = Column(String, nullable=True)          # in_person | emailed | mailed | requested
    ppg_recipient = Column(String, nullable=True)
    ppg_by = Column(String, nullable=True)
    mail_status = Column(String, nullable=True)          # requested | queued | mailed | blocked | cancelled
    mail_address = Column(String, nullable=True)
    mail_recipient = Column(String, nullable=True)
    mail_requested_at = Column(DateTime, nullable=True)
    mail_requested_by = Column(String, nullable=True)
    mail_done_at = Column(DateTime, nullable=True)
    mail_done_by = Column(String, nullable=True)
    mail_note = Column(String, nullable=True)
    updated_by = Column(String, nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class BookitDisposition(Base):
    """Closing an appointment ticket. One per appointment; saved as a draft
    until closed. The outcome also goes to the sheet's Outcome column."""
    __tablename__ = "bookit_dispositions"
    __table_args__ = (UniqueConstraint("organization_id", "appointment_id", name="uq_bookit_disposition_appt"),)

    id = Column(String, primary_key=True, default=_uuid)
    organization_id = Column(String, nullable=False)
    appointment_id = Column(String, nullable=False)
    lead_id = Column(String, nullable=True)
    outcome = Column(String, nullable=True)                   # Showed | No-Show | Rescheduled | Cancelled
    sales_disposition = Column(String, nullable=True)
    pta_status = Column(String, nullable=True)
    ppg_status = Column(String, nullable=True)
    evo6_status = Column(String, nullable=True)
    evo6_reason = Column(Text, nullable=True)
    follow_up_on = Column(Date, nullable=True)
    final_notes = Column(Text, nullable=True)
    # Dec 5 directive s2 - fields that depend on the outcome
    noshow_reason = Column(String, nullable=True)
    contact_attempt = Column(String, nullable=True)
    cancel_reason = Column(String, nullable=True)
    further_follow_up = Column(Boolean, nullable=True)
    change_reason = Column(String, nullable=True)            # why it was rescheduled
    next_action = Column(String, nullable=True)
    is_draft = Column(Boolean, nullable=False, default=True)
    closed_at = Column(DateTime, nullable=True)
    closed_by = Column(String, nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class BookitReferralBatch(Base):
    """An Evo 6 Block (or an ADD Lead's family network): the parent that
    groups contacts for reporting and lineage. Each contact is worked on its
    own."""
    __tablename__ = "bookit_referral_batches"
    __table_args__ = (UniqueConstraint("organization_id", "idempotency_key", name="uq_bookit_batch_idem"),)

    id = Column(String, primary_key=True, default=_uuid)
    organization_id = Column(String, nullable=False, index=True)
    idempotency_key = Column(String, nullable=False)
    kind = Column(String, nullable=False, default="evo6")      # evo6 | add
    origin_lead_id = Column(String, nullable=True, index=True)
    source_appointment_id = Column(String, nullable=True)
    add_case_id = Column(String, nullable=True)
    submitting_advisor = Column(String, nullable=True)
    original_campaign = Column(String, nullable=True)
    collection_status = Column(String, nullable=False, default="not_started")
    explanation = Column(Text, nullable=True)                 # fewer than six: why
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class BookitReferralContact(Base):
    __tablename__ = "bookit_referral_contacts"
    __table_args__ = (Index("ix_bookit_contact_batch", "batch_id"),
                      Index("ix_bookit_contact_norm", "organization_id", "norm_phone"))

    id = Column(String, primary_key=True, default=_uuid)
    organization_id = Column(String, nullable=False)
    batch_id = Column(String, ForeignKey("bookit_referral_batches.id", ondelete="CASCADE"), nullable=False)
    position = Column(Integer, nullable=False, default=0)
    first_name = Column(String, nullable=True)
    last_name = Column(String, nullable=True)
    relationship = Column(String, nullable=True)
    phone = Column(String, nullable=True)
    norm_phone = Column(String, nullable=True)                # digits, 1XXXXXXXXXX
    email = Column(String, nullable=True)
    norm_email = Column(String, nullable=True)
    street = Column(String, nullable=True)
    city = Column(String, nullable=True)
    state = Column(String, nullable=True)
    zip_code = Column(String, nullable=True)
    notes = Column(Text, nullable=True)
    validation_status = Column(String, nullable=False, default="pending")
    outreach_authorized = Column(Boolean, nullable=False, default=False)   # documented, by a person
    channels = Column(String, nullable=True)                  # "sms,email"
    suppressed = Column(Boolean, nullable=False, default=False)
    suppression_reason = Column(String, nullable=True)
    assigned_advisor = Column(String, nullable=True)
    lead_id = Column(String, nullable=True, index=True)       # the contact's own family record
    duplicate_of_lead_id = Column(String, nullable=True)
    enrollment_state = Column(String, nullable=False, default="not_enrolled")
    enrollment_step = Column(Integer, nullable=False, default=0)
    enrolled_at = Column(DateTime, nullable=True)
    follow_up_id = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class BookitAddCase(Base):
    """An ADD Lead: a reported recent death and the family to help. Human-led;
    nothing is sent automatically."""
    __tablename__ = "bookit_add_cases"
    __table_args__ = (UniqueConstraint("organization_id", "idempotency_key", name="uq_bookit_add_idem"),)

    id = Column(String, primary_key=True, default=_uuid)
    organization_id = Column(String, nullable=False, index=True)
    idempotency_key = Column(String, nullable=False)
    deceased_name = Column(String, nullable=False)
    deceased_lead_id = Column(String, nullable=True)
    date_of_passing = Column(Date, nullable=True)
    reported_at = Column(DateTime, default=datetime.utcnow)
    report_source = Column(String, nullable=True)
    verification_status = Column(String, nullable=False, default="unverified")
    arrangement_status = Column(String, nullable=True)
    contact_name = Column(String, nullable=True)
    contact_relationship = Column(String, nullable=True)
    contact_phone = Column(String, nullable=True)
    contact_email = Column(String, nullable=True)
    contact_lead_id = Column(String, nullable=True)
    preferred_channel = Column(String, nullable=True)
    preferred_time = Column(String, nullable=True)
    immediate_needs = Column(Text, nullable=True)
    assigned_advisor = Column(String, nullable=True)
    priority = Column(String, nullable=False, default="high")
    status = Column(String, nullable=False, default="intake")
    notes = Column(Text, nullable=True)
    resolution = Column(Text, nullable=True)
    created_by = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class BookitServiceRequest(Base):
    __tablename__ = "bookit_service_requests"

    id = Column(String, primary_key=True, default=_uuid)
    organization_id = Column(String, nullable=False, index=True)
    lead_id = Column(String, nullable=True)
    family_name = Column(String, nullable=True)
    description = Column(Text, nullable=False)
    received_at = Column(DateTime, default=datetime.utcnow)
    assigned_to = Column(String, nullable=True)
    priority = Column(String, nullable=False, default="normal")
    status = Column(String, nullable=False, default="new")
    notes = Column(Text, nullable=True)
    resolution = Column(Text, nullable=True)
    appointment_id = Column(String, nullable=True)
    created_by = Column(String, nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class BookitNotification(Base):
    """For one advisor (recipient = their team name) or management
    (recipient = '*management*'). dedupe_key keeps one per event."""
    __tablename__ = "bookit_notifications"
    __table_args__ = (UniqueConstraint("organization_id", "dedupe_key", name="uq_bookit_notification"),
                      Index("ix_bookit_notifications_recipient", "organization_id", "recipient", "read_at"))

    id = Column(String, primary_key=True, default=_uuid)
    organization_id = Column(String, nullable=False)
    recipient = Column(String, nullable=False)
    kind = Column(String, nullable=False)
    title = Column(String, nullable=False)
    body = Column(Text, nullable=True)
    ref_type = Column(String, nullable=True)
    ref_id = Column(String, nullable=True)
    dedupe_key = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    read_at = Column(DateTime, nullable=True)


class BookitCategory(Base):
    """Management-configurable product categories (defaults seeded once)."""
    __tablename__ = "bookit_categories"
    __table_args__ = (UniqueConstraint("organization_id", "name", name="uq_bookit_category"),)

    id = Column(String, primary_key=True, default=_uuid)
    organization_id = Column(String, nullable=False)
    name = Column(String, nullable=False)
    position = Column(Integer, nullable=False, default=0)
    active = Column(Boolean, nullable=False, default=True)


# ── Family Needs Assessment, opportunities, production approval (Dec 5) ──────

ASSESS_PRODUCTS = ("vault", "memorial", "memorial_additions", "opening_closing", "paf", "travel")
# Dec 6 case file: more categories, optional (an assessment completes on the six above)
ASSESS_OPTIONAL = ("space", "funeral", "cremation", "other")
ASSESS_ALL = ("space",) + ASSESS_PRODUCTS + ("funeral", "cremation", "other")
ASSESS_PRODUCT_LABELS = {"vault": "Vault", "memorial": "Memorial / marker", "memorial_additions": "Memorial additions",
                         "opening_closing": "Opening and Closing (O/C)", "paf": "PAF", "travel": "Travel",
                         "space": "Cemetery space", "funeral": "Funeral arrangements",
                         "cremation": "Cremation arrangements", "other": "Other"}
# "already_has" = confirmed on file. Not seeing it in BookIT never means "needed".
ASSESS_STATUSES = ("already_has", "customer_reported", "needed", "partial", "needs_verification", "unknown",
                   "not_applicable", "declined")
ASSESS_STATUS_LABELS = {"already_has": "Confirmed on file", "customer_reported": "Customer says they have it",
                        "needed": "Confirmed needed", "partial": "Partly covered",
                        "needs_verification": "Needs verification", "unknown": "Unknown",
                        "not_applicable": "Not applicable", "declined": "Declined"}
PTA_ASSESS = ("completed", "pending", "declined", "not_applicable")
OPP_STATUSES = ("identified", "follow_up_required", "appointment_scheduled", "proposal_discussed",
                "pending_decision", "sold", "declined", "closed")
APPROVAL_STATUSES = ("pending", "approved", "rejected", "correction_requested")


class BookitAssessment(Base):
    """One Family Needs Assessment per appointment. Structured columns, not
    notes. `products_json` holds the six product rows:
    {product: {status, quantity, value_cents, details, notes, follow_up}}.
    Spaces available is calculated on the server (owned - occupied)."""
    __tablename__ = "bookit_assessments"
    __table_args__ = (UniqueConstraint("organization_id", "appointment_id", name="uq_bookit_assessment_appt"),
                      Index("ix_bookit_assessments_lead", "organization_id", "lead_id"))

    id = Column(String, primary_key=True, default=_uuid)
    organization_id = Column(String, nullable=False)
    appointment_id = Column(String, nullable=False)
    lead_id = Column(String, nullable=True)
    advisor = Column(String, nullable=True)
    status = Column(String, nullable=False, default="draft")          # draft | completed
    spaces_owned = Column(Integer, nullable=True)
    spaces_occupied = Column(Integer, nullable=True)
    spaces_available = Column(Integer, nullable=True)                  # server: owned - occupied
    spaces_needed = Column(Integer, nullable=True)
    products_json = Column(Text, nullable=True)
    pta_status = Column(String, nullable=True)                         # completed | pending | declined | not_applicable
    pta_completed_on = Column(Date, nullable=True)
    next_action = Column(String, nullable=True)
    follow_up_on = Column(Date, nullable=True)
    notes = Column(Text, nullable=True)
    version = Column(Integer, nullable=False, default=1)               # concurrency check
    completed_at = Column(DateTime, nullable=True)
    completed_by = Column(String, nullable=True)
    created_by = Column(String, nullable=True)
    updated_by = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class BookitOpportunity(Base):
    """An outstanding family need someone could sell. Estimated value is never
    a sale; only a BookitSale is production."""
    __tablename__ = "bookit_opportunities"
    __table_args__ = (UniqueConstraint("organization_id", "idempotency_key", name="uq_bookit_opp_idem"),
                      Index("ix_bookit_opps_advisor", "organization_id", "advisor", "status"))

    id = Column(String, primary_key=True, default=_uuid)
    organization_id = Column(String, nullable=False)
    idempotency_key = Column(String, nullable=False)                   # assessment:<id>:<category> or client key
    lead_id = Column(String, nullable=True, index=True)
    appointment_id = Column(String, nullable=True)
    assessment_id = Column(String, nullable=True)
    advisor = Column(String, nullable=True)
    category = Column(String, nullable=False)                          # an ASSESS_PRODUCTS key or "spaces"
    quantity = Column(Integer, nullable=True)
    est_value_cents = Column(Integer, nullable=True)
    identified_on = Column(Date, nullable=True)
    priority = Column(String, nullable=False, default="normal")
    status = Column(String, nullable=False, default="identified")
    next_action = Column(String, nullable=True)
    follow_up_on = Column(Date, nullable=True)
    notes = Column(Text, nullable=True)
    sale_id = Column(String, nullable=True)
    created_by = Column(String, nullable=True)
    updated_by = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


# ── Dec 6 case file: appointment reviews and follow-up updates ──────────────

INTERACTION_KINDS = ("appointment_review", "follow_up")
CONTACT_RESULTS = ("Spoke with customer/family", "Inbound response received", "Left voicemail", "No answer",
                   "Wrong number", "Contact details updated", "Attempt failed", "Other - explain in notes")
TOPICS = ("File review", "Existing arrangements", "Opening and closing", "Cemetery space", "Funeral/cremation",
          "Memorial", "Pricing/payment questions", "Permission to access", "Planning guide", "Appointment",
          "Service/maintenance request", "Bereavement/immediate need", "Other")
FAMILY_DECISIONS = ("Needs information", "Needs clarification", "Considering options", "Not ready",
                    "Requested later contact", "Ready to schedule", "Ready to discuss purchase", "Declined this item",
                    "No further contact requested", "No decision yet", "Other")
NEXT_ACTIONS = ("System answers/clarifies question", "System provides verified information",
                "System follows up on pricing/options", "System offers appointment options",
                "Book/reschedule appointment", "Follow up on agreed date", "Request paperwork/signature",
                "Queue planning guide/document delivery", "Verify customer information", "Resolve need",
                "Close task with reason", "Escalate for staff action", "Other")
SYSTEM_STATES = ("awaiting_details", "needs_clarification", "submitted", "scheduled", "sent", "failed",
                 "no_message")
OFFICIAL_STATES = ("not_submitted", "pending", "confirmed", "failed")


class BookitInteraction(Base):
    """One dated appointment review or follow-up update. Never overwritten
    once submitted: a correction is a new row pointing at the one it fixes.
    `data_json` holds the structured fields and the advisor's narrative
    (internal - stored as data, never as instructions)."""
    __tablename__ = "bookit_interactions"

    id = Column(String, primary_key=True, default=_uuid)
    organization_id = Column(String, nullable=False, index=True)
    kind = Column(String, nullable=False)                               # INTERACTION_KINDS
    lead_id = Column(String, nullable=True, index=True)                 # the family record
    appointment_id = Column(String, nullable=True, index=True)          # BookingLink id
    follow_up_id = Column(String, nullable=True, index=True)            # FU-<conversation id>
    advisor = Column(String, nullable=True)
    status = Column(String, nullable=False, default="draft")            # draft | submitted
    version = Column(Integer, nullable=False, default=1)
    data_json = Column(Text, nullable=True)
    supersedes_id = Column(String, nullable=True)
    system_state = Column(String, nullable=True)                        # SYSTEM_STATES
    system_detail = Column(String, nullable=True)
    official_state = Column(String, nullable=False, default="not_submitted")
    official_by = Column(String, nullable=True)
    official_at = Column(DateTime, nullable=True)
    created_by = Column(String, nullable=True)
    created_by_user = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)            # entered (UTC)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    updated_by = Column(String, nullable=True)
    submitted_at = Column(DateTime, nullable=True)
    submitted_by = Column(String, nullable=True)
    occurred_at = Column(DateTime, nullable=True)                     # when the conversation happened, if not now
    submit_key = Column(String, nullable=True, index=True)            # a retried submit returns the first result
    events_json = Column(Text, nullable=True)                         # messaging state transitions [{state, at, detail}]
    official_pending_since = Column(DateTime, nullable=True)
    official_version = Column(Integer, nullable=True)                 # the version that was confirmed
    official_ref = Column(String, nullable=True)


# ── Dec 6: quote & outcome per reviewed item (owner's approved drawer) ──────

QUOTE_OUTCOMES = ("yes", "no", "pending")
QUOTE_REASONS = ("Price / budget", "Timing", "Talk to family", "Not interested", "Purchased elsewhere", "Other")
QUOTE_STATES = ("draft", "saved")
OWNERSHIP = ("yes", "no", "na")


class BookitQuote(Base):
    """One revision of the quote for one item (an ASSESS_ALL key) at one
    appointment. Saved revisions are never edited: a later change makes a new
    revision that points back to it, so earlier offers and prices stay in
    history. A draft revision may be corrected in place. Only a BookitSale
    is revenue; `sale_id` links the sale this quote turned into."""
    __tablename__ = "bookit_quotes"
    __table_args__ = (Index("ix_bookit_quotes_item", "organization_id", "appointment_id", "item"),
                      Index("ix_bookit_quotes_lead", "organization_id", "lead_id"))

    id = Column(String, primary_key=True, default=_uuid)
    organization_id = Column(String, nullable=False)
    appointment_id = Column(String, nullable=False)
    lead_id = Column(String, nullable=True)
    item = Column(String, nullable=False)
    revision = Column(Integer, nullable=False, default=1)
    supersedes_id = Column(String, nullable=True)
    state = Column(String, nullable=False, default="draft")           # draft | saved
    current = Column(Boolean, nullable=False, default=True)           # the latest revision of this item
    offered = Column(Boolean, nullable=True)                          # None = not answered
    no_offer_notes = Column(Text, nullable=True)
    offer_name = Column(String, nullable=True)
    offer_details = Column(Text, nullable=True)
    quoted_cents = Column(Integer, nullable=True)                     # None = no amount entered (0 is a real $0)
    quote_date = Column(Date, nullable=True)
    outcome = Column(String, nullable=True)                           # yes | no | pending | None
    reason = Column(String, nullable=True)
    reason_detail = Column(Text, nullable=True)
    target_cents = Column(Integer, nullable=True)
    next_step = Column(Text, nullable=True)
    follow_up_on = Column(Date, nullable=True)
    assigned_advisor = Column(String, nullable=True)
    pricing_notes = Column(Text, nullable=True)
    final_cents = Column(Integer, nullable=True)
    sale_date = Column(Date, nullable=True)
    contract_ref = Column(String, nullable=True)
    sale_id = Column(String, nullable=True)
    follow_up_id = Column(String, nullable=True)
    advisor = Column(String, nullable=True)                           # who entered this revision
    created_by = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


# ── Dec 6: Front Desk Walk-In (owner's approved mockup) ─────────────────────

WALKIN_SOURCE = "front_desk_walk_in"
OTHER_SPACES = ("yes", "no", "unsure")
NEARBY_INTEREST = ("yes", "maybe_later", "no", "not_asked")
PERMISSION_STATUS = ("not_asked", "granted", "declined")
CONTACT_METHODS = ("phone", "text", "email")


class BookitWalkIn(Base):
    """One front-desk visit. The visitor is an ordinary family record (Lead);
    a person may visit many times. Interest and contact answers are stored as
    fields (not notes) so they can be filtered later; nothing here sends."""
    __tablename__ = "bookit_walk_ins"
    __table_args__ = (UniqueConstraint("organization_id", "idempotency_key", name="uq_bookit_walkin_idem"),
                      Index("ix_bookit_walkins_lead", "organization_id", "lead_id"),
                      Index("ix_bookit_walkins_advisor", "organization_id", "assigned_advisor", "visited_at"))

    id = Column(String, primary_key=True, default=_uuid)
    organization_id = Column(String, nullable=False)
    idempotency_key = Column(String, nullable=False)
    lead_id = Column(String, nullable=False)                          # the visitor (family record)
    source = Column(String, nullable=False, default=WALKIN_SOURCE)
    visited_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    assisted_by = Column(String, nullable=True)                       # signed-in FSA (name)
    assisted_by_user = Column(String, nullable=True)
    assigned_advisor = Column(String, nullable=True)
    other_spaces = Column(String, nullable=True)                      # yes | no | unsure | None
    nearby_interest = Column(String, nullable=True)                   # yes | maybe_later | no | not_asked | None
    permission_status = Column(String, nullable=False, default="not_asked")
    permitted_channels = Column(Text, nullable=True)                  # JSON list: phone/text/email
    preferred_contact = Column(String, nullable=True)
    contact_declined = Column(Boolean, nullable=False, default=False)  # visitor declined to give contact info
    notes = Column(Text, nullable=True)
    match_status = Column(String, nullable=False, default="new")      # new | linked | review
    match_note = Column(Text, nullable=True)
    candidate_lead_ids = Column(Text, nullable=True)                  # JSON, when review is needed
    follow_up_id = Column(String, nullable=True)
    created_by = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class BookitLovedOne(Base):
    """A loved one the visitor asked about, and where they rest. Unknown
    location parts stay empty. A relative is information, never a recipient."""
    __tablename__ = "bookit_loved_ones"
    __table_args__ = (Index("ix_bookit_loved_ones_garden", "organization_id", "garden"),
                      Index("ix_bookit_loved_ones_lead", "organization_id", "lead_id"))

    id = Column(String, primary_key=True, default=_uuid)
    organization_id = Column(String, nullable=False)
    walk_in_id = Column(String, nullable=False, index=True)
    lead_id = Column(String, nullable=False)                          # the visitor
    position = Column(Integer, nullable=False, default=0)
    deceased_name = Column(String, nullable=True)
    relationship = Column(String, nullable=True)                      # the visitor is their ...
    garden = Column(String, nullable=True)
    section = Column(String, nullable=True)
    lot = Column(String, nullable=True)
    space = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
