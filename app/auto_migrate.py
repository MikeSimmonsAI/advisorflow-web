"""
Auto-migration: runs automatically on every app startup (wired into
main.py's on_startup handler), so a new column or enum value added to
the SQLAlchemy models never again requires someone to manually SSH into
Render's Shell tab and run a migration command by hand.

WHY THIS EXISTS: this project relies on Base.metadata.create_all() at
startup, which only creates brand-new TABLES - it never adds a new
COLUMN to a table that already exists, and it never adds a new VALUE to
a Postgres enum TYPE that already exists. Three separate times this
session, a new column or enum value got added to the Python models but
never reached the live database until someone manually ran a one-off
script - and the app silently broke in the meantime (every request
touching the affected table/column would fail) until that manual step
happened. Mike was explicit: he does not want to do that by hand every
single deploy.

THE FIX: consolidate every column-add and enum-add into the lists below,
and call run_auto_migrations() from main.py's startup handler, right
after create_all(). Every statement here is written to be safe to run
on EVERY boot, forever:
  - Column adds use "ADD COLUMN IF NOT EXISTS" - a no-op if it already exists.
  - Enum adds use "ADD VALUE IF NOT EXISTS" - same, a no-op if already present.
Neither ever drops, renames, or alters existing data - this module only
ever ADDS things, which is what makes it safe to run unconditionally on
every single startup rather than needing a human to decide when to run it.

ADDING A NEW COLUMN OR ENUM VALUE IN A FUTURE SESSION: add it to
COLUMNS_TO_ADD or ENUM_VALUES_TO_ADD below. That's the only step needed
- no separate one-off script, no manual Shell command, no "don't forget
to run this" note. The next deploy picks it up automatically.

SQLite (local/test) is skipped entirely for the enum step, since SQLite
doesn't enforce enum types at the database level at all - this only
matters for Postgres (production). The column-add step DOES run against
SQLite too, using SQLite's own ALTER TABLE ADD COLUMN syntax, so local
dev/test environments stay consistent with production without needing
a different code path.
"""

import time as _time
from datetime import datetime as _datetime
from typing import Any, Dict, List, Tuple

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, OperationalError, ProgrammingError

# ── How hard a column-add tries before it gives up ──────────────────────────
# Bounded by construction: at most three attempts, each capped at a five-second
# lock wait, with a short pause between. Worst case per column is a few seconds,
# so the whole list cannot add more than a bounded amount to boot time no matter
# how contended the database is. THAT BOUND IS THE POINT — an unbounded wait
# here is what took the platform down.
_COLUMN_ADD_ATTEMPTS = 3
_COLUMN_ADD_RETRY_SECONDS = 1.0

# Postgres SQLSTATEs worth trying again for. BOTH ARE TRANSIENT BY DEFINITION:
# 55P03 lock_not_available is what `lock_timeout` raises, and 40P01
# deadlock_detected resolves the moment the other party finishes.
_RETRYABLE_SQLSTATES = {"55P03", "40P01"}

# ── WHICH MISSING COLUMNS ARE WORTH REFUSING TO START OVER ──────────────────
# Item 3 of the hardening brief asks whether the app can safely continue
# without a column that could not be added. The honest answer differs by
# table, and the difference is REACHABILITY.
#
# A missing column on `billing_payments` breaks the billing screen. Bad, but
# the other ninety per cent of the product still works, the log says exactly
# what is missing, and the next boot fixes it. Starting is better than not.
#
# A missing column on `users`, `organizations` or `platforms` is different:
# every authenticated request loads a user and resolves a tenant, so the app
# would answer 500 to essentially everything while reporting itself healthy.
# Serving a platform that cannot authenticate anyone is worse than not
# starting, and — this is the part that matters — it is worse than saying so.
#
# So: core tables fail fast and loudly; everything else degrades and reports.
# This is deliberately a SMALL set. Making it large would rebuild the outage
# it exists to prevent, because then any contended table stops the platform.
CORE_TABLES = frozenset({"users", "organizations", "platforms"})

# The outcome of the last run, for the God diagnostic to read. A plain dict
# rather than a table: this has to be readable even when the database is the
# thing that is unwell.
LAST_RUN: Dict[str, Any] = {
    "ran_at": None, "elapsed_seconds": None, "columns_checked": 0,
    "skipped": [], "missing_required": [], "missing_optional": [],
    "outcome": "never_run",
}


class RequiredSchemaMissing(RuntimeError):
    """A column on a core table could not be added, so the app must not serve.

    Raised out of `run_auto_migrations` and deliberately NOT caught by the
    startup handler: an unhandled exception there kills the process quickly
    and visibly, which is exactly the behaviour wanted. Catching it would
    reproduce the failure this whole change exists to remove — a process that
    is technically alive and cannot do its job.
    """

    def __init__(self, columns):
        self.columns = list(columns)
        super().__init__(
            "Required schema is missing and the application will not start: %s. "
            "These columns are on core tables (%s), so every authenticated "
            "request would fail. The usual cause is a lock held by a "
            "long-lived transaction — check for idle-in-transaction sessions, "
            "resolve them deliberately, and redeploy."
            % (", ".join(self.columns), ", ".join(sorted(CORE_TABLES))))


def _safe_error(exc) -> str:
    """A one-line error summary with no room for a connection string.

    SQLAlchemy's `str(e)` includes the statement and can include connection
    details. Only the driver's own short message and SQLSTATE are reported.
    """
    code = getattr(getattr(exc, "orig", None), "pgcode", None)
    orig = getattr(exc, "orig", None)
    msg = str(orig) if orig is not None else str(exc)
    msg = " ".join(msg.split())[:160]
    return "%s%s" % (("[%s] " % code) if code else "", msg)


def _is_lock_contention(exc) -> bool:
    """Is this error worth a second attempt, or is retrying just sleeping?

    RETRYING THE WRONG ERRORS IS ITS OWN BUG, and it bit immediately: on a
    database where most tables do not exist yet — a fresh install, or any
    test that creates one table — every column-add fails for a permanent
    reason. Retrying each of several hundred of those with a pause between
    turns a fast no-op into minutes of dead time at boot, which is the same
    failure mode this whole change exists to remove, arrived at from the
    other direction.

    So: retry ONLY contention. A missing table, a bad definition, a
    permission error — those are answers, not delays, and are taken at once.
    """
    code = getattr(getattr(exc, "orig", None), "pgcode", None)
    if code in _RETRYABLE_SQLSTATES:
        return True
    if code:
        # A SQLSTATE that is not retryable is a definite answer. Trust it
        # rather than falling through to matching on message text.
        return False
    text_ = str(exc).lower()
    # "database is locked" is SQLite's version of the same condition, and it
    # is genuinely transient — the other writer commits and the lock clears.
    return "lock timeout" in text_ or "could not obtain lock" in text_ \
        or "deadlock detected" in text_ or "database is locked" in text_ \
        or "database table is locked" in text_

# (table, column, full column definition) - every column ever added to
# an EXISTING table that create_all() would never retroactively add to
# a live database. Append here, never remove (removing an entry doesn't
# undo it on databases that already have the column, and a stale no-op
# entry costs nothing to leave in place).
COLUMNS_TO_ADD = [
    ("esign_envelopes", "cc_emails", "TEXT"),
    ("esign_signers", "fields_json", "TEXT"),
    # #441 - per-touch campaign copy
    ("program_campaign_families", "touch_copy_json", "TEXT"),
    ("program_source_records", "journey_started_at", "TIMESTAMP"),
    ("program_source_records", "journey_started_by", "VARCHAR"),
    ("email_messages", "bounce_type", "VARCHAR"),
    ("email_messages", "bounced_at", "TIMESTAMP"),
    # Wholesale field app, works with bad signal (2026-10-11)
    ("wholesale_field_appointments", "outcome_ref", "VARCHAR"),
    ("wholesale_field_rules", "raise_limit_pct", "INTEGER DEFAULT 10"),
    ("wholesale_field_rules", "commission_pct", "NUMERIC(5,2) DEFAULT 5"),
    # ── Location outreach programs (SCI, 2026-10-06) ──
    # The program tables exist on the staging database already, so a column
    # added to them after first boot must be listed here (create_all only
    # creates missing TABLES).
    ("program_responses", "urgency", "VARCHAR"),
    ("outreach_programs", "customer_identity_locked", "BOOLEAN DEFAULT TRUE"),
    ("outreach_programs", "placement_seed_addresses", "TEXT"),
    ("location_profiles", "campus_key", "VARCHAR"),
    ("location_profiles", "campus_label", "VARCHAR"),
    # Choose & Send (2026-10-12): only approved contacts get automated outreach
    ("program_source_records", "approved_to_send_at", "TIMESTAMP"),
    ("program_source_records", "approved_to_send_by", "VARCHAR"),
    ("program_source_records", "send_mode", "VARCHAR"),
    ("program_source_records", "source_id_generated", "BOOLEAN DEFAULT FALSE"),
    ("program_source_records", "scheduled_start_at", "TIMESTAMP"),
    ("outreach_programs", "require_send_approval", "BOOLEAN DEFAULT FALSE"),
    ("outreach_programs", "send_via_mailbox", "VARCHAR"),
    ("outreach_programs", "email_hold_providers", "TEXT"),
    ("outreach_programs", "booking_user_id", "VARCHAR"),
    ("outreach_programs", "daily_batch_count", "INTEGER DEFAULT 0"),
    ("outreach_programs", "daily_batch_spacing", "INTEGER DEFAULT 8"),
    ("outreach_programs", "daily_batch_start", "VARCHAR DEFAULT '09:00'"),
    ("outreach_programs", "daily_batch_days", "VARCHAR DEFAULT '1234567'"),
    ("outreach_programs", "daily_batch_by", "VARCHAR"),
    ("outreach_programs", "daily_batch_last_date", "VARCHAR"),
    ("outreach_programs", "self_check_ack", "TEXT"),
    ("outreach_programs", "alert_title", "VARCHAR"),
    ("outreach_programs", "appointment_invitees", "TEXT"),
    ("outreach_programs", "ai_setter_mode", "VARCHAR DEFAULT 'off'"),
    # Issue #507: a program's own appointment rules (days, start times,
    # length, gap, office/home options). NULL = the platform's usual rules.
    ("outreach_programs", "booking_policy_json", "TEXT"),
    ("program_conversations", "memory", "TEXT"),
    ("program_conversations", "followups_sent", "INTEGER DEFAULT 0"),
    ("program_conversations", "followup_reason", "VARCHAR"),
    # Insurance retention workspace presentation (#499 follow-up)
    ("agency_retention_settings", "presentation", "TEXT"),
    ("program_conversations", "owner_changed_at", "TIMESTAMP"),
    ("program_conversations", "owner_changed_by", "VARCHAR"),
    ("program_conversations", "owner_note", "VARCHAR"),
    ("email_messages", "to_email", "VARCHAR"),
    ("email_messages", "from_email", "VARCHAR"),
    ("email_messages", "in_reply_to", "VARCHAR"),
    ("email_messages", "idempotency_key", "VARCHAR"),
    ("email_messages", "response_id", "VARCHAR"),
    ("email_messages", "error", "TEXT"),
    ("inbound_mailbox_messages", "from_name", "VARCHAR"),
    ("program_alerts", "provider_id", "VARCHAR"),
    ("program_alerts", "provider_status", "VARCHAR"),
    ("program_alerts", "provider_error", "VARCHAR"),
    ("program_alerts", "status_at", "TIMESTAMP"),
    # ONE REPLY, ONE ALERT (Oct 19) - services/programs/alert_ledger.py
    ("program_alerts", "lead_id", "VARCHAR"),
    ("program_alerts", "dedupe_key", "VARCHAR"),
    ("program_alerts", "send_state", "VARCHAR"),
    ("program_alerts", "attempts", "INTEGER"),
    ("program_alerts", "last_attempt_at", "TIMESTAMP"),
    ("program_alerts", "retry_payload", "TEXT"),
    ("program_source_records", "hide_location", "BOOLEAN DEFAULT FALSE"),
    ("booking_links", "short_code", "VARCHAR"),
    ("location_profiles", "link_key", "VARCHAR"),
    ("survey_responses", "location_id", "VARCHAR"),
    ("survey_responses", "share_ok", "BOOLEAN"),
    ("survey_responses", "handled_at", "TIMESTAMP"),
    ("survey_responses", "handled_by", "VARCHAR"),
    # @@PROGRAM_COLUMNS@@
    # ── Telephony (2026-09-28): human dialer, AMD, number record ──
    ("voice_calls", "is_human_call", "BOOLEAN"),
    ("voice_calls", "phone_number_id", "VARCHAR"),
    ("voice_calls", "amd_status", "VARCHAR"),
    ("voice_calls", "voicemail_drop_id", "VARCHAR"),
    ("voice_calls", "disposition", "VARCHAR"),
    ("voice_calls", "disposition_notes", "TEXT"),
    ("voice_calls", "disposition_at", "TIMESTAMP"),
    ("voice_calls", "disposition_by_id", "VARCHAR"),
    # ── The brand's outbound-mail audit mailbox (2026-09-14) ───────────────
    #
    # Nullable with no default, and NULL is the whole fleet's current state:
    # no brand takes a copy until an operator sets one. Reading it is
    # `email_identity.audit_bcc_for`, which refuses for anything carrying a
    # credential no matter what this column says.
    ("platforms", "audit_bcc_email", "VARCHAR"),

    # ── Stripe billing on organizations (2026-09-07) ───────────────────────
    #
    # THESE WERE NEVER IN THIS LIST AND SHOULD HAVE BEEN SINCE THE DAY THEY
    # WERE ADDED TO THE MODEL. billing_router.py writes all four - on checkout,
    # and on three webhook events - so they are live, load-bearing columns, not
    # aspirational ones. But `organizations` long predates them, and
    # create_all() only ever creates missing TABLES, never missing columns on a
    # table that already exists. That is stated a few entries below for
    # compensation_entries and it is just as true here.
    #
    # Any database whose `organizations` table was created before these landed
    # in models.py therefore did not get them, and because SQLAlchemy emits
    # every mapped column in its SELECT, `db.query(Organization)` there would
    # fail with UndefinedColumn - taking down far more than billing. The live
    # service is up, so production evidently has them. The point of adding them
    # now is that the migration authority must COVER them: the next Stripe
    # column added to Organization has to land somewhere real, and "it happened
    # to work last time" is not a migration strategy.
    #
    # ADD IF NOT EXISTS makes each of these a no-op where the column is already
    # present, which is every environment we know of.
    ("organizations", "stripe_customer_id", "VARCHAR"),
    ("organizations", "stripe_subscription_id", "VARCHAR"),
    ("organizations", "stripe_plan_interval", "VARCHAR"),
    # WHICH RATE the subscription is on, not just how often it is charged.
    # 'term' | 'month_to_month'. Nullable with no default on purpose: NULL
    # means "not known for this subscription" (it predates the column, or its
    # Stripe price is not in the brand's catalogue), which readers must be able
    # to tell apart from a customer who genuinely is on the term rate.
    ("organizations", "billing_commitment", "VARCHAR"),
    ("organizations", "billing_status", "VARCHAR"),

    # New billing state that the mirrored Stripe subscription needs a home for.
    # All nullable: an organization that has never subscribed has no period and
    # no plan, and NULL says that honestly where 0 or "" would not.
    ("organizations", "billing_plan_key", "VARCHAR"),
    ("organizations", "billing_current_period_end", "TIMESTAMP"),
    ("organizations", "billing_cancel_at_period_end", "BOOLEAN DEFAULT FALSE"),
    ("organizations", "billing_pending_plan_key", "VARCHAR"),
    # Which RATE the pending change lands on. Without it a commitment-only
    # downgrade has a pending plan key identical to the current one, and the
    # next subscription event clears the markers as though it had landed.
    ("organizations", "billing_pending_commitment", "VARCHAR"),
    ("organizations", "billing_trial_end", "TIMESTAMP"),
    # A scheduled downgrade: when it lands, and the Stripe Subscription
    # Schedule performing it. Kept so a repeated request updates one schedule
    # instead of creating a second contradictory one.
    ("organizations", "billing_pending_effective_at", "TIMESTAMP"),
    ("organizations", "stripe_schedule_id", "VARCHAR"),

    # ── The month-to-month rate (2026-09-10) ───────────────────────────────
    # A second monthly PRICE on the same tier, not a second tier. `monthly_cents`
    # is the committed (term-agreement) rate; these hold the no-commitment rate
    # and its own Stripe Price. Both nullable: a brand that only sells term
    # agreements has no month-to-month price, and `deal_billing` refuses such a
    # deal by name rather than falling back to the discounted term rate.
    #
    # `brand_billing_plans` is created by create_all, which never ADDS columns to
    # an existing table — so without these two lines every deployed environment
    # would query a column its database does not have and take down billing.
    ("brand_billing_plans", "month_to_month_cents", "INTEGER"),
    ("brand_billing_plans", "stripe_price_id_month_to_month", "VARCHAR"),
    # Old Stripe Prices kept recognisable after a price change (2026-11-15).
    ("brand_billing_plans", "stripe_price_ids_legacy", "TEXT"),
    # Stripe LIVE cutover for EvoSys Pro Sales checkout (2026-11-15). Live ids
    # kept in their own columns; the mode switch defaults to the sandbox.
    ("brand_billing_plans", "stripe_live_product_id", "VARCHAR"),
    ("brand_billing_plans", "stripe_live_price_id", "VARCHAR"),
    ("organizations", "stripe_live_customer_id", "VARCHAR"),
    ("brand_billing_configs", "sales_checkout_mode", "VARCHAR"),

    # ── Capacity a plan card may state, as CONFIGURATION (2026-09-11) ──────
    #
    # THE STALE-PACKAGE-CARD FIX. The customer Change Plan screen was showing
    # "AI voice 300 min/mo", "Up to 2 users" and "Priority support + 24-month
    # price lock" — sentences typed into a features list, several of them no
    # longer true, none of them changeable without a deploy. The capacity a
    # tier sells is DATA, so it gets columns: God Mode edits them and the card
    # changes with them.
    #
    # EVERY ONE NULLABLE, and NULL means NOT CONFIGURED rather than zero. The
    # card omits a dimension it has no number for instead of printing "0
    # emails" or inventing one — an honest gap beats a confident wrong figure
    # on a screen somebody buys from.
    #
    # NO VOICE COLUMN. AI Voice is a separate add-on in the catalogue, and a
    # `voice_minutes` column on the plan is exactly how the stale "300 min/mo"
    # line would grow back.
    ("brand_billing_plans", "max_locations", "INTEGER"),
    ("brand_billing_plans", "email_monthly_allowance", "INTEGER"),
    ("brand_billing_plans", "sms_monthly_allowance", "INTEGER"),
    # HOW LONG THE COMMITTED TERM ACTUALLY IS. The screen said "24-month"
    # because a human typed 24 into a marketing string. With a column, the
    # commitment label reads whatever the brand configured and says
    # "Term agreement" — not a number — when nobody has configured one.
    ("brand_billing_plans", "term_months", "INTEGER"),

    # ── Import batch options (2026-09-07) ──────────────────────────────────
    # POST /leads/upload/confirm accepted all four of these as multipart form
    # fields and then handed none of them to the pipeline, so a "Source year"
    # the user typed was parsed correctly and thrown away on every import.
    # They live on the batch because they are batch-level choices, and
    # import_batches predates them, so create_all will never add them to a
    # live database. force_new_inquiry is NOT NULL DEFAULT false: every batch
    # that already exists was imported without the override, which is exactly
    # what false means, so the backfill cannot change the meaning of history.
    ("import_batches", "source_year", "INTEGER"),
    ("import_batches", "force_new_inquiry", "BOOLEAN NOT NULL DEFAULT FALSE"),
    ("import_batches", "relationship_type", "VARCHAR"),
    ("import_batches", "import_list_name", "VARCHAR"),

    # ── UNIVERSAL INTAKE (2026-09-24) ──────────────────────────────────────
    # Additive and nullable, every one. A batch or staged row written by the
    # legacy upload paths leaves all of these NULL and behaves as before; the
    # universal importer (app/services/intake) is the only writer. `leads`
    # gains two provenance columns with no default and no backfill, so the
    # ALTER is metadata-only on Postgres even on a very large table.
    # THE ORIGINAL import_batches / import_staged_rows COLUMNS. Production's
    # tables predate the model they are read through (found 2026-09-26:
    # "column import_batches.created_by_id does not exist" the first time
    # Universal Intake wrote a batch). create_all never alters an existing
    # table, so every model column is listed here; IF NOT EXISTS makes the ones
    # already present a no-op.
    ("import_batches", "organization_id", "VARCHAR"),
    ("import_batches", "created_by_id", "VARCHAR"),
    ("import_batches", "created_by_name", "VARCHAR"),
    ("import_batches", "display_name", "VARCHAR"),
    ("import_batches", "source_type", "VARCHAR"),
    ("import_batches", "source_filename", "VARCHAR"),
    ("import_batches", "status", "VARCHAR"),
    ("import_batches", "total_rows", "INTEGER"),
    ("import_batches", "new_rows", "INTEGER"),
    ("import_batches", "matched_rows", "INTEGER"),
    ("import_batches", "warning_rows", "INTEGER"),
    ("import_batches", "rejected_rows", "INTEGER"),
    ("import_batches", "pending_rows", "INTEGER"),
    ("import_batches", "committed_rows", "INTEGER"),
    ("import_batches", "merged_rows", "INTEGER"),
    ("import_batches", "invalid_rows", "INTEGER"),
    ("import_batches", "error_message", "TEXT"),
    ("import_batches", "committed_at", "TIMESTAMP"),
    ("import_batches", "committed_by_id", "VARCHAR"),
    ("import_batches", "committed_by_name", "VARCHAR"),
    ("import_batches", "archived_at", "TIMESTAMP"),
    ("import_batches", "created_at", "TIMESTAMP"),
    ("import_batches", "updated_at", "TIMESTAMP"),
    ("import_staged_rows", "batch_id", "VARCHAR"),
    ("import_staged_rows", "organization_id", "VARCHAR"),
    ("import_staged_rows", "row_number", "INTEGER"),
    ("import_staged_rows", "raw_data", "TEXT"),
    ("import_staged_rows", "first_name", "VARCHAR"),
    ("import_staged_rows", "last_name", "VARCHAR"),
    ("import_staged_rows", "phone_raw", "VARCHAR"),
    ("import_staged_rows", "phone_normalized", "VARCHAR"),
    ("import_staged_rows", "email_raw", "VARCHAR"),
    ("import_staged_rows", "email_normalized", "VARCHAR"),
    ("import_staged_rows", "tier", "VARCHAR"),
    ("import_staged_rows", "relationship_type", "VARCHAR"),
    ("import_staged_rows", "source_category", "VARCHAR"),
    ("import_staged_rows", "street_address", "VARCHAR"),
    ("import_staged_rows", "city", "VARCHAR"),
    ("import_staged_rows", "state", "VARCHAR"),
    ("import_staged_rows", "zip_code", "VARCHAR"),
    ("import_staged_rows", "extra_fields", "TEXT"),
    ("import_staged_rows", "validation_status", "VARCHAR"),
    ("import_staged_rows", "validation_errors", "TEXT"),
    ("import_staged_rows", "duplicate_status", "VARCHAR"),
    ("import_staged_rows", "match_confidence", "VARCHAR"),
    ("import_staged_rows", "matched_lead_id", "VARCHAR"),
    ("import_staged_rows", "duplicate_of_staged_row_id", "VARCHAR"),
    ("import_staged_rows", "match_reason", "VARCHAR"),
    ("import_staged_rows", "review_status", "VARCHAR"),
    ("import_staged_rows", "review_note", "TEXT"),
    ("import_staged_rows", "reviewed_by_id", "VARCHAR"),
    ("import_staged_rows", "reviewed_at", "TIMESTAMP"),
    ("import_staged_rows", "committed_lead_id", "VARCHAR"),
    ("import_staged_rows", "merged_into_lead_id", "VARCHAR"),
    ("import_staged_rows", "committed_by_id", "VARCHAR"),
    ("import_staged_rows", "committed_at", "TIMESTAMP"),
    ("import_staged_rows", "created_at", "TIMESTAMP"),
    ("import_staged_rows", "updated_at", "TIMESTAMP"),
    ("import_batches", "pipeline", "VARCHAR"),
    ("import_batches", "batch_code", "VARCHAR"),
    ("import_batches", "stage", "VARCHAR"),
    ("import_batches", "progress_pct", "INTEGER"),
    ("import_batches", "heartbeat_at", "TIMESTAMP"),
    ("import_batches", "acting_user_id", "VARCHAR"),
    ("import_batches", "acting_user_name", "VARCHAR"),
    ("import_batches", "acting_role", "VARCHAR"),
    ("import_batches", "acted_as_platform_owner", "BOOLEAN"),
    ("import_batches", "source_label", "VARCHAR"),
    ("import_batches", "source_detail", "VARCHAR"),
    ("import_batches", "source_system", "VARCHAR"),
    ("import_batches", "campaign_purpose", "VARCHAR"),
    ("import_batches", "offer_hook", "VARCHAR"),
    ("import_batches", "tags_json", "TEXT"),
    ("import_batches", "original_row_count", "INTEGER"),
    ("import_batches", "headers_json", "TEXT"),
    ("import_batches", "mapping_json", "TEXT"),
    ("import_batches", "classification_json", "TEXT"),
    ("import_batches", "update_policy_json", "TEXT"),
    ("import_batches", "analysis_json", "TEXT"),
    ("import_batches", "commit_mode", "VARCHAR"),
    ("import_batches", "commit_report_json", "TEXT"),
    ("import_batches", "rolled_back_at", "TIMESTAMP"),
    ("import_batches", "rolled_back_by_id", "VARCHAR"),
    ("import_batches", "rollback_report_json", "TEXT"),
    ("import_batches", "completed_at", "TIMESTAMP"),
    ("import_staged_rows", "intake_status", "VARCHAR"),
    ("import_staged_rows", "status_reasons", "TEXT"),
    ("import_staged_rows", "record_class", "VARCHAR"),
    ("import_staged_rows", "classification", "VARCHAR"),
    ("import_staged_rows", "classification_source", "VARCHAR"),
    ("import_staged_rows", "classification_raw", "VARCHAR"),
    ("import_staged_rows", "creates_lead", "BOOLEAN"),
    ("import_staged_rows", "historical_customer", "BOOLEAN"),
    ("import_staged_rows", "needs_enrichment", "BOOLEAN"),
    ("import_staged_rows", "sms_status", "VARCHAR"),
    ("import_staged_rows", "email_status", "VARCHAR"),
    ("import_staged_rows", "email_status_raw", "VARCHAR"),
    ("import_staged_rows", "phone_line_type", "VARCHAR"),
    ("import_staged_rows", "full_name", "VARCHAR"),
    ("import_staged_rows", "company", "VARCHAR"),
    ("import_staged_rows", "company_norm", "VARCHAR"),
    ("import_staged_rows", "source_system", "VARCHAR"),
    ("import_staged_rows", "source_record_id", "VARCHAR"),
    ("import_staged_rows", "match_type", "VARCHAR"),
    ("import_staged_rows", "match_target_type", "VARCHAR"),
    ("import_staged_rows", "matched_contact_id", "VARCHAR"),
    ("import_staged_rows", "match_keys", "TEXT"),
    ("import_staged_rows", "duplicate_resolution", "VARCHAR"),
    ("import_staged_rows", "normalized_json", "TEXT"),
    ("import_staged_rows", "custom_fields_json", "TEXT"),
    ("import_staged_rows", "vertical_fields_json", "TEXT"),
    ("import_staged_rows", "tags_json", "TEXT"),
    ("import_staged_rows", "committed_contact_id", "VARCHAR"),
    ("import_staged_rows", "commit_action", "VARCHAR"),
    ("leads", "org_contact_id", "VARCHAR"),
    ("leads", "import_batch_id", "VARCHAR"),

    # ── Capability grant scope (brand-scoped compensation authority) ───────
    # NOT NULL DEFAULT 'customer_org' is doing real work: every row already in
    # this table IS a customer-org grant, so the ALTER backfills them correctly
    # on the way in and no existing grant changes meaning. `scope_id` is
    # backfilled from organization_id by the idempotent block further down.
    ("user_capability_grants", "scope_type",
     "VARCHAR NOT NULL DEFAULT 'customer_org'"),
    ("user_capability_grants", "scope_id", "VARCHAR"),

    # ── Compensation payment evidence (Command Center, 2026-09-06) ─────────
    # `compensation_entries` predates these, so create_all will never add them.
    # All nullable: a row paid before they existed keeps its reference and
    # simply has no method or authoriser recorded, which is honest.
    ("compensation_entries", "paid_by", "VARCHAR"),
    ("compensation_entries", "payment_method", "VARCHAR"),
    ("compensation_entries", "payment_note", "TEXT"),
    ("compensation_entries", "payment_batch_reference", "VARCHAR"),

    # ── Customer lifecycle (Customer 360, 2026-09-06) ──────────────────────
    # `organizations` has been in production since the beginning, so create_all
    # will never add these to it. Every one is nullable with no default, and a
    # NULL `lifecycle_status` reads as `active` — the alternative would
    # retroactively cancel every existing customer on the first boot after
    # deploy. See app/models/customer_lifecycle_models.py.
    ("organizations", "lifecycle_status", "VARCHAR"),
    ("organizations", "cancellation_requested_at", "TIMESTAMP"),
    ("organizations", "cancellation_requested_by", "VARCHAR"),
    ("organizations", "cancellation_effective_at", "TIMESTAMP"),
    ("organizations", "cancellation_reason", "VARCHAR"),
    ("organizations", "cancellation_note", "TEXT"),
    ("organizations", "cancelled_at", "TIMESTAMP"),
    ("organizations", "archived_at", "TIMESTAMP"),
    ("organizations", "archived_by", "VARCHAR"),
    ("organizations", "reactivated_at", "TIMESTAMP"),

    # ── Two-rate package pricing ───────────────────────────────────────────
    # brand_packages.price stays the MONTH-TO-MONTH rate. contract_price is the
    # lower rate earned by signing a term agreement, and is NULL for any package
    # that has no term option - which is refused rather than defaulted.
    # brand_packages.price keeps holding the ONE-TIME implementation charge.
    # These are the NEW recurring platform rates layered on top of it.
    # ── Demo mockups: one live link PER SLOT ───────────────────────────────
    # Existing rows predate slots and are all website concepts, which is what
    # the backfilled default says. New rows default to "platform" in the model,
    # so the product walkthrough does not retire the website concept.
    # ── Provider-neutral voice lifecycle (Retell integration, 2026-08-28) ────
    # All additive and nullable. `create_all()` never adds a column to an
    # existing table, so voice_calls — which has been in production since the
    # Twilio voice work — needs these here or they would only appear on a
    # freshly created database and fail on the first real webhook.
    ("voice_calls", "provider", "VARCHAR"),
    ("voice_calls", "provider_call_id", "VARCHAR"),
    ("voice_calls", "direction", "VARCHAR"),
    ("voice_calls", "agent_id", "VARCHAR"),
    ("voice_calls", "campaign_id", "VARCHAR"),
    ("voice_calls", "answered_at", "TIMESTAMP"),
    ("voice_calls", "disconnect_reason", "VARCHAR"),
    ("voice_calls", "summary", "TEXT"),
    ("voice_calls", "analysis_json", "TEXT"),
    ("voice_calls", "transfer_requested", "BOOLEAN DEFAULT FALSE"),
    ("voice_calls", "transfer_destination", "VARCHAR"),
    ("voice_calls", "transfer_status", "VARCHAR"),
    ("voice_calls", "callback_at", "TIMESTAMP"),
    ("voice_calls", "booking_link_id", "VARCHAR"),

    # Which published agent version an organization is approved to run.
    # Deliberately NOT defaulted: a backfilled version would be this file
    # guessing which conversation a customer's families should hear. NULL means
    # "not pinned yet", and the provider refuses to place the call rather than
    # letting the vendor pick whatever is newest.
    ("voice_agent_configs", "agent_version", "INTEGER"),

    # ── Customer-ready closeout, 2026-08-29 ────────────────────────────────
    #
    # The spoken callback number. A family who gives a different number on the
    # phone is still the same family; this holds what they said without
    # rewriting `leads.phone`, which every prior message, suppression check and
    # attempt count is reconciled against.
    ("leads", "callback_phone", "VARCHAR"),
    ("leads", "phone_line_type", "VARCHAR"),
    ("leads", "phone_line_number", "VARCHAR"),
    ("leads", "phone_line_checked_at", "TIMESTAMP"),
    ("leads", "callback_phone_source", "VARCHAR"),
    ("leads", "callback_phone_at", "TIMESTAMP"),

    # Channel permission of record. ALL NULL ON EXISTING ROWS BY DESIGN.
    #
    # NULL means "the source never said", which is NOT permission. Adding these
    # columns therefore changes nothing about any lead already in the database:
    # no row is granted a permission it did not have, and no send path may read
    # NULL as a yes. Existing rows gain a state only when a human sets one or a
    # future import supplies one, and a later import can only ever make the
    # state MORE restrictive (permission_values.more_restrictive).
    ("leads", "allow_email", "BOOLEAN"),
    ("leads", "allow_bulk_email", "BOOLEAN"),
    ("leads", "allow_sms", "BOOLEAN"),
    ("leads", "allow_voice", "BOOLEAN"),
    ("leads", "permission_review", "BOOLEAN"),
    ("leads", "permission_source", "VARCHAR"),
    ("leads", "permission_raw", "TEXT"),

    # Attempt policy, configurable instead of a constant in the orchestrator.
    # All NULL by default, which defers to the next level down and finally to
    # the system default of 3 - so this migration changes no live behaviour.
    ("organizations", "max_call_attempts", "INTEGER"),
    ("organizations", "max_dial_attempts", "INTEGER"),
    ("organizations", "redial_cooldown_minutes", "INTEGER"),
    ("voice_agent_configs", "max_call_attempts", "INTEGER"),
    ("voice_agent_configs", "max_dial_attempts", "INTEGER"),
    ("voice_call_campaigns", "max_call_attempts", "INTEGER"),
    ("voice_call_campaigns", "max_dial_attempts", "INTEGER"),

    # Was there a person on the line. NULL on every historical row, which the
    # attempt counter treats as a live conversation - the conservative reading,
    # because those rows predate the distinction and counting them keeps the
    # existing cap exactly as strict as it was.
    ("voice_calls", "answered_by", "VARCHAR"),
    ("voice_calls", "is_live_conversation", "BOOLEAN"),

    ("demo_sites", "slot", "VARCHAR(32) DEFAULT 'website' NOT NULL"),

    # ── Per-deal custom recurring rate ─────────────────────────────────────
    # The recurring counterpart to opportunities.implementation_fee. A "Custom"
    # package carries no catalogue rate on purpose; these let the DEAL state
    # one, priced per unit so the basis ("$250 per active paying customer,
    # 15 minimum") survives into the customer's document rather than being
    # flattened to a total nobody can check.
    #
    # Mirrored onto proposals as a SNAPSHOT: what was quoted must not move when
    # the deal is renegotiated.
    # The prospect's own logo for personal outreach - see
    # app/services/evosys_sales/logos.py. NULL on every existing row, which
    # means "no logo" and leaves every email exactly as it was.
    ("opportunities", "logo_png", "BYTEA"),
    # EvoSys BookIt texting number (owner request 2026-11-17). NULL = text steps
    # stay held exactly as before.
    ("evosys_outreach_settings", "sms_from_number", "VARCHAR(20)"),
    ("evosys_outreach_settings", "alert_phone", "VARCHAR(20)"),
    ("evosys_outreach_settings", "alert_email", "VARCHAR"),
    ("evosys_outreach_settings", "text_auto_reply", "BOOLEAN NOT NULL DEFAULT FALSE"),
    ("evosys_outreach_messages", "translation", "TEXT"),
    ("evosys_outreach_settings", "alert_also", "JSON"),
    ("evosys_outreach_settings", "reply_examples", "JSON"),
    ("evosys_outreach_settings", "voice_app_sid", "VARCHAR(64)"),
    ("evosys_outreach_settings", "voice_key_sid", "VARCHAR(64)"),
    ("evosys_outreach_settings", "voice_key_secret_enc", "TEXT"),
    ("evosys_outreach_settings", "voice_forward_to", "VARCHAR(20)"),
    ("opportunities", "logo_quality", "VARCHAR"),
    ("opportunities", "logo_updated_at", "TIMESTAMP"),
    ("opportunities", "custom_unit_price", "NUMERIC(12,2)"),
    ("opportunities", "custom_unit_label", "VARCHAR"),
    ("opportunities", "custom_min_units", "INTEGER"),
    ("opportunities", "custom_term_months", "INTEGER"),
    # A proposal that deliberately quotes no price yet. Defaults false, so every
    # existing proposal keeps showing exactly what it showed yesterday.
    ("proposals", "withhold_pricing", "BOOLEAN DEFAULT FALSE NOT NULL"),
    ("proposals", "custom_unit_price", "NUMERIC(12,2)"),
    ("proposals", "custom_unit_label", "VARCHAR"),
    ("proposals", "custom_min_units", "INTEGER"),
    ("proposals", "custom_term_months", "INTEGER"),
    ("brand_packages", "monthly_price", "NUMERIC(12,2)"),
    ("brand_packages", "contract_monthly_price", "NUMERIC(12,2)"),
    ("brand_packages", "contract_term_months", "INTEGER"),
    ("opportunities", "billing_option", "VARCHAR"),
    ("opportunities", "contract_term_months", "INTEGER"),
    ("opportunities", "implementation_fee", "NUMERIC(12,2)"),
    ("proposals", "billing_option", "VARCHAR"),
    ("proposals", "contract_term_months", "INTEGER"),
    ("implementations", "billing_option", "VARCHAR"),
    ("implementations", "contract_term_months", "INTEGER"),
    # The setup fee and the subscription are two separate obligations with two
    # separate Stripe objects and two separate states. Only a verified webhook
    # writes the paid columns; creating a checkout writes the session ones.
    ("implementations", "setup_payment_status", "VARCHAR DEFAULT 'not_sent'"),
    ("implementations", "setup_checkout_session_id", "VARCHAR"),
    ("implementations", "setup_checkout_url", "TEXT"),
    ("implementations", "setup_payment_intent_id", "VARCHAR"),
    ("implementations", "setup_paid_cents", "INTEGER"),
    ("implementations", "setup_paid_at", "TIMESTAMP"),
    ("implementations", "subscription_checkout_session_id", "VARCHAR"),
    ("implementations", "subscription_checkout_url", "TEXT"),
    ("implementations", "subscription_checkout_at", "TIMESTAMP"),
    ("users", "microsoft_oauth_refresh_token_encrypted", "VARCHAR"),
    ("users", "microsoft_email_address", "VARCHAR"),
    ("users", "microsoft_365_connected", "BOOLEAN DEFAULT FALSE"),
    ("users", "notification_phone", "VARCHAR"),
    ("users", "notify_via_sms", "BOOLEAN DEFAULT FALSE"),
    ("users", "can_import_leads", "BOOLEAN DEFAULT FALSE"),
    ("users", "feature_flags", "TEXT"),
    ("users", "auto_send_phase", "VARCHAR DEFAULT 'off'"),
    ("leads", "engagement_temperature", "VARCHAR"),
    ("leads", "google_contact_resource_name", "VARCHAR"),
    ("booking_links", "confirmed_at", "TIMESTAMP"),
    ("email_messages", "opened_at", "TIMESTAMP"),
    ("email_messages", "click_count", "INTEGER DEFAULT 0"),
    ("email_messages", "last_clicked_at", "TIMESTAMP"),
    ("replies", "classification", "VARCHAR"),
    ("replies", "classification_confidence", "VARCHAR"),
    ("replies", "classification_reasoning", "TEXT"),
    ("notifications", "send_failure_reason", "TEXT"),
    ("notifications", "link", "VARCHAR"),
    ("lead_outcomes", "has_preneed_planning", "BOOLEAN"),
    ("lead_outcomes", "has_insurance_funding", "BOOLEAN"),
    ("lead_outcomes", "is_veteran", "BOOLEAN"),
    ("lead_outcomes", "next_step", "TEXT"),
    # Appointment attendance (Oct 2026): completed | no_show | cancelled |
    # follow_up_needed. Nullable, additive; existing rows stay NULL.
    ("lead_outcomes", "attendance", "VARCHAR"),
    ("users", "booking_page_url", "VARCHAR"),
    ("organizations", "org_address", "VARCHAR"),
    ("organizations", "org_phone", "VARCHAR"),
    # Org social links
    ("organizations", "facebook_url", "VARCHAR"),
    ("organizations", "google_review_url", "VARCHAR"),
    ("organizations", "instagram_url", "VARCHAR"),
    ("organizations", "linkedin_url", "VARCHAR"),
    # Lead physical address
    ("leads", "street_address", "VARCHAR"),
    ("leads", "city", "VARCHAR"),
    ("leads", "state", "VARCHAR"),
    ("leads", "zip_code", "VARCHAR"),
    # Advisor social links
    ("users", "facebook_url", "VARCHAR"),
    ("users", "google_review_url", "VARCHAR"),
    ("users", "instagram_url", "VARCHAR"),
    ("users", "linkedin_url", "VARCHAR"),
    # Campaign stats — added for Campaign Builder overhaul so history shows results
    ("campaigns", "purpose", "VARCHAR"),
    ("campaigns", "tone", "VARCHAR"),
    ("campaigns", "sent_count", "INTEGER DEFAULT 0"),
    ("campaigns", "skipped_count", "INTEGER DEFAULT 0"),
    ("campaigns", "error_count", "INTEGER DEFAULT 0"),
    ("campaigns", "status", "VARCHAR DEFAULT 'draft'"),
    ("campaigns", "ai_direction", "TEXT"),
    ("campaigns", "sent_at", "TIMESTAMP"),
    # Google Calendar — advisor OAuth + calendar integration
    ("users", "google_oauth_refresh_token_encrypted", "VARCHAR"),
    ("users", "google_calendar_id", "VARCHAR"),
    ("users", "google_calendar_connected", "BOOLEAN DEFAULT FALSE"),
    # Twilio A2P 10DLC registration state per organization
    ("organizations", "twilio_messaging_service_sid", "VARCHAR"),
    ("organizations", "twilio_a2p_brand_sid", "VARCHAR"),
    ("organizations", "twilio_a2p_brand_status", "VARCHAR"),
    ("organizations", "twilio_a2p_campaign_sid", "VARCHAR"),
    ("organizations", "twilio_a2p_campaign_status", "VARCHAR"),
    ("organizations", "twilio_a2p_campaign_use_case", "VARCHAR"),
    ("organizations", "twilio_a2p_registered_at", "TIMESTAMP"),
    # Post-appointment case file — lead-level case status
    ("leads", "case_status", "VARCHAR DEFAULT 'open'"),
    # Duplicate traceability + resolution. A flag used to say only "duplicate"
    # with no parent and no reason, and the only way off the list was deletion.
    ("leads", "duplicate_reason", "VARCHAR"),
    ("leads", "duplicate_match_field", "VARCHAR"),
    ("leads", "duplicate_match_value", "VARCHAR"),
    ("leads", "duplicate_resolved_at", "TIMESTAMP"),
    ("leads", "duplicate_resolved_by", "VARCHAR"),
    # Capacity hold. An inbound prospect that arrived while the customer was at
    # their plan's lead ceiling is KEPT, flagged, and excluded from every
    # paid-resource path until capacity exists - never dropped, and never
    # counted against the plan while it is held.
    #
    # Deliberately shaped like the `duplicate_*` cluster above: a flag beside
    # `status`, not a value inside it. Overwriting `status` would destroy what
    # the lead actually is and break every `status == "new"` filter in the
    # product, and a parallel table would be the second lead system the design
    # forbids. NULL on every existing row, which is exactly right - no lead
    # that predates this is held.
    # P0. Four ingestion routers pass `source=` to Lead(); the column never
    # existed, so social webhooks, fiber intake, field capture and scraper
    # imports raised TypeError on every single arrival. See models.Lead.source.
    # Payment-method summary, mirrored from what Stripe sends on a paid
    # invoice. NEVER a card number, never a token that could charge anything -
    # a brand, the last four digits and an expiry, which is exactly what a
    # customer needs to recognise which card is on file. The card itself lives
    # at Stripe and is managed through the Portal.
    ("organizations", "billing_card_brand", "VARCHAR"),
    ("organizations", "billing_card_last4", "VARCHAR"),
    ("organizations", "billing_card_exp_month", "INTEGER"),
    ("organizations", "billing_card_exp_year", "INTEGER"),
    ("leads", "source", "VARCHAR"),
    ("leads", "capacity_state", "VARCHAR"),
    ("leads", "capacity_held_at", "TIMESTAMP"),
    ("leads", "capacity_hold_reason", "VARCHAR"),
    ("leads", "capacity_released_at", "TIMESTAMP"),
    # Post-appointment review request — track that we've sent the Google review SMS
    ("booking_links", "review_request_sent_at", "TIMESTAMP"),
    # Appointment details moved OUT of the booking token and onto the row it
    # keys. The old self-contained token was 379 characters, which made a normal
    # SMS 4 segments and got it filtered by carriers (Twilio 30007).
    ("booking_links", "appt_label", "VARCHAR"),
    ("booking_links", "appt_duration", "INTEGER"),
    # Issue #507: where a program visit happens (office | home) and the
    # family's home address for a home visit.
    ("booking_links", "meeting_type", "VARCHAR"),
    ("booking_links", "visit_address", "TEXT"),
    ("booking_links", "completed_at", "TIMESTAMP"),
    ("booking_links", "attendance_recorded_at", "TIMESTAMP"),
    ("booking_links", "attendance_recorded_by", "VARCHAR"),
    ("booking_links", "cancelled_at", "TIMESTAMP"),
    ("booking_links", "rescheduled_at", "TIMESTAMP"),
    # Issue #507 rotation: the round on every campaign touch.
    ("program_email_touches", "cycle_key", "VARCHAR"),
    ("cadence_touch_logs", "cycle_key", "VARCHAR"),
    ("campaign_cycle_members", "round_number", "INTEGER NOT NULL DEFAULT 1"),
    # Social media lead capture — org-level webhook credentials + token
    ("organizations", "social_webhook_token", "VARCHAR"),
    ("organizations", "meta_page_access_token", "VARCHAR"),
    ("organizations", "meta_webhook_verify_token", "VARCHAR"),
    ("organizations", "tiktok_webhook_secret", "VARCHAR"),
    ("organizations", "enabled_features", "TEXT"),
    # ── GATE 1 of administrative delegation (2026-09-01) ───────────────────
    # Separate from enabled_features on purpose: that column says the customer
    # may USE a service, this one says the ORGANIZATION may ADMINISTER the
    # infrastructure behind it. Nullable with no default, and NULL reads as
    # "nothing delegated", so every existing customer arrives at this gate
    # closed - which is the intended state for all of them.
    ("organizations", "delegated_capabilities", "TEXT"),
    # Fiber + generic intake form — service address and JSON blob for industry-specific fields
    ("leads", "service_address", "VARCHAR"),
    ("leads", "extra_data", "TEXT"),
    # Profile headshot — base64 data URL stored in DB (no external storage needed)
    ("users", "profile_photo_url", "TEXT"),
    # Dynamic member role label — what this org calls their staff (Agent, Rep, Advisor, etc.)
    ("organizations", "member_label", "VARCHAR(100)"),
    ("organizations", "members_label", "VARCHAR(100)"),
    # CRM contacts — pipeline stage for contacts table
    ("crm_contacts", "pipeline_stage", "VARCHAR DEFAULT 'new'"),
    ("crm_contacts", "company", "VARCHAR"),
    ("crm_contacts", "last_contact_at", "TIMESTAMP"),
    # Brute-force / credential-stuffing protection — added alongside auth_router lockout logic.
    # failed_login_attempts: resets to 0 on success, incremented on each bad password.
    # lockout_until: non-null while the account is temporarily locked; NULL = not locked.
    ("users", "failed_login_attempts", "INTEGER NOT NULL DEFAULT 0"),
    ("users", "lockout_until", "TIMESTAMP"),
    # SMS vs email-only queue routing — drives contact_channel logic in outreach scheduler
    ("leads", "contact_channel", "VARCHAR DEFAULT 'sms'"),
    # Lead relationship context — tells AI who this person is relative to the business.
    # This is the PRIMARY AI guardrail: cold_lead, warm_lead, previous_prospect,
    # existing_customer, past_customer, re_engagement. Set at import or manually.
    ("leads", "relationship_type", "VARCHAR DEFAULT 'cold_lead'"),
    # Extra import metadata — JSON blob of any extra CSV columns not in the standard
    # field map. Stored raw so AI and UI can access them without schema changes.
    ("leads", "custom_fields", "TEXT"),
    # Import list name — user-supplied label for the import batch (e.g. "2024 Purchased List")
    ("leads", "import_list_name", "VARCHAR"),
    # Source category — user-defined grouping (purchased, organic, referral, database, etc.)
    ("leads", "source_category", "VARCHAR"),
    # HOW A SUPPORT REQUEST REACHED US, and who to reply to when nobody signed
    # in. A public-website ticket has no submitting user, so without these the
    # acknowledgement had no address and the operator had no way to know the
    # sender was unauthenticated.
    ("support_tickets", "source", "VARCHAR DEFAULT 'in_app'"),
    ("support_tickets", "reporter_email", "VARCHAR"),
    ("support_tickets", "reporter_name", "VARCHAR"),
    # Source detail — WHICH form on the source produced the arrival: "Request
    # Demo", "SMS Opt-In", "Waitlist". Separate from source_category, which is
    # a classification the audience builders match on.
    ("leads", "source_detail", "VARCHAR"),
    # Manual flag — advisor-set flag when auto-detection misses a bad contact
    # Values: null (clean), "bad_email", "remove_all"
    ("leads", "manual_flag", "VARCHAR"),
    ("leads", "manual_flag_reason", "VARCHAR"),
    # Meta app secret for Meta webhook HMAC verification
    ("organizations", "meta_app_secret", "VARCHAR"),
    # Twilio delivery receipts — updated by /sms/status-callback webhook
    # Values: pending, sent, delivered, failed, undelivered
    ("messages", "delivery_status", "VARCHAR DEFAULT 'pending'"),
    ("messages", "delivery_status_at", "TIMESTAMP"),
    # Explicit send-state vocabulary + provider error detail.
    # blocked | queued | sent | delivered | failed — app/services/message_state.py
    # Brand presentation on the platform row — see app/services/brand_config.py.
    # All nullable; the resolver falls back to frozen literals field by field.
    ("platforms", "short_name", "VARCHAR"),
    ("platforms", "logo_initial", "VARCHAR"),
    ("platforms", "logo_url", "VARCHAR"),
    ("platforms", "favicon_url", "VARCHAR"),
    ("platforms", "tagline", "VARCHAR"),
    ("platforms", "theme_slug", "VARCHAR"),
    ("platforms", "accent_color", "VARCHAR"),
    ("platforms", "accent_color_2", "VARCHAR"),
    ("platforms", "green_color", "VARCHAR"),
    ("platforms", "bg_color", "VARCHAR"),
    ("platforms", "invite_accent_color", "VARCHAR"),
    ("platforms", "support_phone", "VARCHAR"),
    ("platforms", "website_url", "VARCHAR"),
    ("platforms", "app_base_url", "VARCHAR"),
    # The host a brand serves its CUSTOMERS' public pages from, which is the
    # backend, not the app. Nullable and deliberately not backfilled from
    # `app_base_url`: that value is the React host, and building customer site
    # addresses out of it is the defect this column exists to end. NULL means
    # "no site host configured for this brand" and the publisher refuses to
    # print an absolute URL. See the column comment on Platform.
    ("platforms", "sites_base_url", "VARCHAR"),
    # Attribution, added with the outbound-visibility work. Both nullable with
    # no default on purpose: NULL means "written before the platform recorded
    # this", which is a different fact from any real source value, and nothing
    # backfills them. See app/services/send_source.py.
    # Per-customer outbound email enablement. Nullable, and NULL means none -
    # see the column comment on Organization.
    ("organizations", "outbound_email_sources", "TEXT"),
    # Per-customer workflow screens. Nullable, and NULL means "inherit the
    # industry template's list" - see the column comment on Organization. No
    # backfill: every existing customer keeps inheriting, which is what they
    # were doing implicitly before the column existed.
    ("organizations", "workspace_views", "TEXT"),
    # Vanity demo links. Nullable: every existing demo keeps its token address
    # and simply has no readable name yet.
    ("demo_sites", "slug", "VARCHAR(48)"),
    # Demo confirmation status, tracked like the invitation beside it.
    ("sales_appointments", "demo_confirmation_sent_at", "TIMESTAMP"),
    ("sales_appointments", "demo_confirmation_error", "TEXT"),
    ("sales_appointments", "demo_confirmation_count", "INTEGER DEFAULT 0"),
    # See the column comment on BrandBillingPlan: on the Custom tier a NULL
    # ceiling means unrecorded, not unlimited.
    ("brand_billing_plans", "requires_entitlement_policy", "BOOLEAN DEFAULT FALSE"),
    ("messages", "sent_by_user_id", "VARCHAR"),
    ("messages", "send_source", "VARCHAR"),
    ("email_messages", "sent_by_user_id", "VARCHAR"),
    ("email_messages", "send_source", "VARCHAR"),
    ("messages", "send_state", "VARCHAR"),
    ("messages", "error_code", "VARCHAR"),
    ("messages", "error_message", "VARCHAR"),
    # last_messaged_at on leads — denormalized for fast "sent today" badge in Leads list
    ("leads", "last_messaged_at", "TIMESTAMP"),
    # Org-level email sender — each brand sends from its own domain/address.
    # BookaBoost: support@bookaboost.live / EvoSys Pro: support@evosyspro.live.
    # When set, these override the global RESEND_API_KEY / EMAIL_FROM_ADDRESS env vars
    # so each org's outbound email genuinely comes from their own domain.
    ("organizations", "from_email", "VARCHAR"),
    ("organizations", "resend_api_key", "VARCHAR"),
    # Reply-To is not the From address: the From must sit on a domain verified
    # with the sending provider, a Reply-To can be any mailbox a human reads.
    ("organizations", "reply_to_email", "VARCHAR"),
    # Optional second recipient. Deliberately no default - see the model.
    ("organizations", "cc_email", "VARCHAR"),
    # The calendar system of record, so it stops being decided by tuple order.
    ("organizations", "calendar_provider", "VARCHAR"),
    ("users", "calendar_provider", "VARCHAR"),
    # SMS consent of record — A2P 10DLC / TCPA. Verified missing from the
    # production database on Aug 25 2026: there was no queryable consent record
    # anywhere, despite the docs listing these as mandatory. Adding the columns
    # is the storage half; the capture-and-check logic still has to be written
    # at every opt-in point and before every send.
    # Internal test records — staff and QA fixtures living in production lead
    # tables. Excluded from every outreach path; see Lead.is_test.
    ("leads", "is_test", "BOOLEAN NOT NULL DEFAULT FALSE"),
    ("leads", "test_note", "VARCHAR"),
    ("leads", "sms_consent", "BOOLEAN DEFAULT FALSE"),
    ("leads", "sms_consent_timestamp", "TIMESTAMP"),
    ("leads", "sms_consent_ip", "VARCHAR"),
    ("leads", "sms_consent_text", "TEXT"),
    ("leads", "sms_consent_source", "VARCHAR"),

    # ── Sales Workspace, Checkpoint 1 (Aug 25 2026) ────────────────────────
    # `opportunities` and `discovery_records` were created by create_all() in
    # Phase 1, so they now EXIST in production and create_all() will never add
    # a column to them. Every field below therefore has to come through here.
    #
    # Demo build state — so a rep can see whether their demo is being built
    # without calling the owner to ask.
    ("opportunities", "demo_owner_user_id", "VARCHAR"),
    ("opportunities", "demo_requested_at",  "TIMESTAMP"),
    ("opportunities", "demo_due_at",        "TIMESTAMP"),
    ("opportunities", "demo_ready_at",      "TIMESTAMP"),
    ("opportunities", "demo_requirements",  "TEXT"),
    ("opportunities", "demo_url",           "VARCHAR"),
    ("opportunities", "demo_notes",         "TEXT"),
    # Discovery questions that were missing from the Phase 1 shape. All
    # nullable — an existing discovery record stays valid with them empty.
    ("discovery_records", "business_description",     "TEXT"),
    ("discovery_records", "automation_opportunities", "TEXT"),
    ("discovery_records", "desired_outcome",          "TEXT"),
    ("discovery_records", "demo_requirements",        "TEXT"),
    # ── Seller Opportunity UX (Sep 10 2026) ────────────────────────────────
    # The structured answers behind the prose. `discovery_records` predates
    # create_all() in production, so this has to come through here. Nullable
    # with no default: an existing discovery record is valid with it empty and
    # simply reads as "answered in long form", which is exactly what it is.
    ("discovery_records", "structured_json",          "TEXT"),

    # ── External calendar sync, Checkpoint 3 (Aug 25 2026) ─────────────────
    # sales_appointments and sales_appointment_participants were created by
    # create_all() in Checkpoint 2, so they EXIST in production now and
    # create_all() will never add a column to them.
    ("sales_appointment_participants", "external_calendar_provider", "VARCHAR"),
    ("sales_appointment_participants", "external_event_id", "VARCHAR"),
    ("sales_appointment_participants", "external_synced_at", "TIMESTAMP"),
    ("sales_appointment_participants", "sync_status",
     "VARCHAR NOT NULL DEFAULT 'not_connected'"),
    ("sales_appointment_participants", "sync_attempts", "INTEGER NOT NULL DEFAULT 0"),
    ("sales_appointment_participants", "sync_last_attempt", "TIMESTAMP"),
    ("sales_appointment_participants", "sync_error", "TEXT"),
    ("sales_appointment_participants", "ics_sent_at", "TIMESTAMP"),
    ("sales_appointments", "prospect_invite_sent_at", "TIMESTAMP"),
    ("sales_appointments", "prospect_invite_error", "TEXT"),
    ("sales_appointments", "rescheduled_count", "INTEGER NOT NULL DEFAULT 0"),
    ("sales_appointments", "rescheduled_at", "TIMESTAMP"),
    ("sales_appointments", "previous_starts_at", "TIMESTAMP"),
    ("sales_appointments", "reschedule_reason", "TEXT"),
    # calendar_connections is a NEW table, so create_all() builds it complete on
    # first deploy and these three are redundant there. They are listed anyway
    # because they were added after the table was first written, and a database
    # created between those two moments has the table WITHOUT them — which
    # create_all() will never repair.
    ("calendar_connections", "busy_window_start", "TIMESTAMP"),
    ("calendar_connections", "busy_window_end", "TIMESTAMP"),
    ("calendar_connections", "busy_fetched_at", "TIMESTAMP"),

    # ── Calendar + Sales Workspace scheduling (Sep 11 2026) ────────────────
    #
    # APPOINTMENT OUTCOME. T9 Intelligence reported appointment completion as
    # UNKNOWN because nothing in the schema recorded whether a meeting actually
    # happened — only what the calendar intended. These columns are where that
    # fact now lives, written by the person who was in the room.
    #
    # Every one is NULLABLE with no default, deliberately. A historical
    # appointment genuinely has no recorded outcome, and back-filling one would
    # be fabricating evidence: defaulting to 'completed' would invent meetings
    # that may never have taken place, and defaulting to 'no_show' would accuse
    # prospects who did attend. NULL is the honest answer, and the
    # pending-outcome queue is built on exactly that.
    ("sales_appointments", "outcome",             "VARCHAR"),
    ("sales_appointments", "outcome_notes",       "TEXT"),
    ("sales_appointments", "outcome_recorded_at", "TIMESTAMP"),
    ("sales_appointments", "outcome_recorded_by", "VARCHAR"),
    ("sales_appointments", "occurred",            "BOOLEAN"),
    ("sales_appointments", "completed_at",        "TIMESTAMP"),
    ("sales_appointments", "followup_appointment_id", "VARCHAR"),

    # EXTERNAL EDIT DETECTION. `pushed_*` is the state EvoSys last wrote to the
    # provider; a later read that disagrees with it is a genuine outside edit
    # rather than our own write echoing back. Without these there is nothing to
    # compare against, which is why a provider-side MOVE was previously
    # invisible while a provider-side DELETE was silently recreated.
    ("sales_appointment_participants", "pushed_starts_at",      "TIMESTAMP"),
    ("sales_appointment_participants", "pushed_ends_at",        "TIMESTAMP"),
    ("sales_appointment_participants", "pushed_at",             "TIMESTAMP"),
    ("sales_appointment_participants", "external_etag",         "VARCHAR"),
    ("sales_appointment_participants", "external_last_seen_at", "TIMESTAMP"),
    # DEFAULT FALSE, not NULL: every existing participant row is genuinely
    # not in conflict, and a nullable boolean here would make the conflict
    # queue's WHERE clause have to care about three states instead of two.
    ("sales_appointment_participants", "sync_conflict",
     "BOOLEAN NOT NULL DEFAULT FALSE"),
    ("sales_appointment_participants", "sync_conflict_kind",   "VARCHAR"),
    ("sales_appointment_participants", "sync_conflict_detail", "TEXT"),
    ("sales_appointment_participants", "sync_conflict_at",     "TIMESTAMP"),
    ("sales_appointment_participants", "conflict_provider_starts_at", "TIMESTAMP"),
    ("sales_appointment_participants", "conflict_provider_ends_at",   "TIMESTAMP"),

    # ── Sales execution, Checkpoint 4 (Aug 26 2026) ────────────────────────
    # `proposals` and `sales_meeting_types` BOTH already exist in production, so
    # create_all() will never add a column to either. Every one of these is
    # required for the proposal engine and the Zoom integration to function.
    ("sales_meeting_types", "requires_video", "BOOLEAN NOT NULL DEFAULT FALSE"),
    ("sales_meeting_types", "video_provider", "VARCHAR"),

    # Sales linkage — the columns that make a customer-portal proposal usable
    # as an Opportunity proposal without forking the table.
    ("proposals", "brand_sales_org_id", "VARCHAR"),
    ("proposals", "opportunity_id", "VARCHAR"),
    ("proposals", "proposal_number", "VARCHAR"),
    ("proposals", "version", "INTEGER NOT NULL DEFAULT 1"),
    ("proposals", "supersedes_id", "VARCHAR"),
    ("proposals", "sales_status", "VARCHAR"),
    # Money. NUMERIC(12,2), never FLOAT.
    ("proposals", "package_id", "VARCHAR"),
    ("proposals", "base_amount", "NUMERIC(12,2)"),
    ("proposals", "adjustment", "NUMERIC(12,2)"),
    ("proposals", "final_amount", "NUMERIC(12,2)"),
    ("proposals", "currency", "VARCHAR DEFAULT 'USD'"),
    ("proposals", "price_override_by", "VARCHAR"),
    ("proposals", "price_override_at", "TIMESTAMP"),
    ("proposals", "price_override_reason", "TEXT"),
    # Structured content — real columns so versions can be diffed and reported.
    ("proposals", "executive_summary", "TEXT"),
    ("proposals", "business_need", "TEXT"),
    ("proposals", "objectives", "TEXT"),
    ("proposals", "recommended_solution", "TEXT"),
    ("proposals", "scope", "TEXT"),
    ("proposals", "deliverables", "TEXT"),
    ("proposals", "implementation_plan", "TEXT"),
    ("proposals", "terms", "TEXT"),
    # Lifecycle stamps.
    ("proposals", "sent_at", "TIMESTAMP"),
    ("proposals", "first_viewed_at", "TIMESTAMP"),
    ("proposals", "last_viewed_at", "TIMESTAMP"),
    ("proposals", "accepted_at", "TIMESTAMP"),
    ("proposals", "declined_at", "TIMESTAMP"),
    ("proposals", "change_requested_at", "TIMESTAMP"),
    ("proposals", "superseded_at", "TIMESTAMP"),
    ("proposals", "customer_response_note", "TEXT"),
    ("proposals", "responded_by_email", "VARCHAR"),
    # E-signature attachment point. Nothing reads these yet — they exist so
    # acceptance does not need re-modelling when a provider is added.
    ("proposals", "signature_provider", "VARCHAR"),
    ("proposals", "signature_envelope_id", "VARCHAR"),
    ("proposals", "signature_status", "VARCHAR"),
    ("proposals", "signed_at", "TIMESTAMP"),
    # Platform isolation — added when Platform model was introduced.
    # platform_id on organizations and users links each org/user to their brand platform.
    ("organizations", "platform_id", "VARCHAR"),
    ("users", "platform_id", "VARCHAR"),
    # sender_id on email_messages — was in the SQLAlchemy model from the start but was
    # never added to this list, so any DB created before create_all() included it is
    # missing the column entirely. Every query on EmailMessage (especially the activity
    # feed join + the non-manager sender filter) crashes until this column exists.
    ("email_messages", "sender_id", "VARCHAR"),
    # provider_message_id + status on email_messages — both referenced in timeline_router
    # and email_router queries; missing from production DB on old installs.
    ("email_messages", "provider_message_id", "VARCHAR"),
    ("email_messages", "status", "VARCHAR DEFAULT 'queued'"),
    # User notification columns — email-based hot-reply alerts; the SMS equivalents
    # (notification_phone, notify_via_sms) are covered above but these email variants were missed.
    ("users", "notification_email", "VARCHAR"),
    ("users", "notify_on_hot_reply", "BOOLEAN DEFAULT TRUE"),
    # Login tracking — last_login_at added for security audit, Twilio caller ID for SMS display name
    ("users", "last_login_at", "TIMESTAMP"),
    ("users", "twilio_caller_id_name", "VARCHAR"),
    # White-label / multi-platform branding columns on organizations —
    # required by fetchAndStoreBranding() in client.js and by org-settings endpoints.
    ("organizations", "brand_name", "VARCHAR"),
    ("organizations", "brand_logo_url", "VARCHAR"),
    ("organizations", "brand_color_primary", "VARCHAR"),
    ("organizations", "brand_color_accent", "VARCHAR"),
    ("organizations", "industry", "VARCHAR DEFAULT 'funeral'"),
    # Per-org tier config JSON — used by TierDefinition feature
    ("organizations", "tier_config", "TEXT"),
    # Per-org appointment type options — JSON array of strings for the Appt type dropdown
    ("organizations", "appointment_types", "TEXT"),
    # Per-org product/service list override — JSON array of {key,label,icon}; NULL = industry template
    ("organizations", "products", "TEXT"),
    # AI lead quality note — Phase 2 field added to Lead model
    ("leads", "ai_lead_quality_note", "TEXT"),
    # Reply review tracking — when a reply was reviewed/actioned by an advisor
    ("replies", "reviewed_at", "TIMESTAMP"),
    # Inbound email Message-ID (2026-10-01): cross-reader / concurrent-run dedupe.
    ("replies", "source_message_id", "VARCHAR"),
    # CRM contacts — new master-record schema columns (first_name/last_name split,
    # address fields, funeral-appropriate stages, lead link, etc.)
    ("crm_contacts", "first_name", "VARCHAR"),
    ("crm_contacts", "last_name", "VARCHAR"),
    ("crm_contacts", "address_street", "VARCHAR"),
    ("crm_contacts", "address_city", "VARCHAR"),
    ("crm_contacts", "address_state", "VARCHAR"),
    ("crm_contacts", "address_zip", "VARCHAR"),
    ("crm_contacts", "stage", "VARCHAR DEFAULT 'inquiry'"),
    ("crm_contacts", "notes", "TEXT"),
    ("crm_contacts", "tags", "VARCHAR"),
    ("crm_contacts", "lead_id", "VARCHAR"),
    ("crm_contacts", "assigned_to_id", "VARCHAR"),
    ("crm_contacts", "updated_at", "TIMESTAMP DEFAULT NOW()"),
    ("crm_contacts", "last_contacted_at", "TIMESTAMP"),
    ("crm_contacts", "is_archived", "BOOLEAN DEFAULT FALSE"),
    # Custom CRM stages per org — JSON array of {key, label, color}
    ("organizations", "crm_stages", "TEXT"),
    # Custom field schema per org — JSON array of {key, label, type, options?}
    ("organizations", "crm_custom_fields", "TEXT"),
    # Custom field values per contact — JSON object {field_key: value}
    ("crm_contacts", "custom_data", "TEXT"),
    # Who uploaded each lead batch (full name of the user who ran the import)
    ("leads", "imported_by_name", "TEXT"),
    # Tenant-side Retell bridge. `integration_credentials` and
    # `integration_request_logs` were created whole by create_all() on the
    # deploy before this one, so they now EXIST and create_all() will never
    # retroactively add a column to them. Every column below is therefore a
    # migration, not a model change that happens to work on a fresh database.
    ("integration_credentials", "organization_id", "VARCHAR"),
    ("integration_request_logs", "organization_id", "VARCHAR"),
    ("integration_request_logs", "booking_link_id", "VARCHAR"),
    ("integration_request_logs", "lead_id", "VARCHAR"),
    # Checkpoint 6 — the audit engine learns about the control plane. Same
    # table, same helper; these columns are what let a god_admin or a
    # brand-sales actor be audited at all. See models.AuditLogEntry.
    ("audit_log_entries", "platform_id", "VARCHAR"),
    ("audit_log_entries", "brand_sales_org_id", "VARCHAR"),
    ("audit_log_entries", "before_state", "TEXT"),
    ("audit_log_entries", "after_state", "TEXT"),
    ("audit_log_entries", "note", "TEXT"),

    # Brand-sales staff management. Who a person reports to inside one brand.
    # `create_all()` creates TABLES only, never a column on a table that already
    # exists - `memberships` has existed since Checkpoint 1, so the column has to
    # be added here or it silently never appears in production.
    #
    # It is an org-chart fact and NOT an authorization input: no guard anywhere
    # reads it, and `is_sales_manager` still resolves from `role` alone.
    ("memberships", "reports_to_user_id", "VARCHAR"),

    # ── Lead Import Intelligence compliance fields ────────────────────────
    #
    # MOVED HERE FROM TABLES_TO_CREATE, WHERE THEY CRASHED THE BOOT.
    #
    # These seventeen arrived on the feature/lead-import-intelligence branch
    # appended to the END of TABLES_TO_CREATE, which is a list of CREATE TABLE
    # *strings*. `run_auto_migrations` does `text(create_sql)` over that list,
    # and `text()` on a tuple raises TypeError - which the loop's
    # `except (OperationalError, ProgrammingError)` does not catch. So the
    # startup handler raised and the backend could not boot at all. It is a
    # column list; it belongs in the column list. Nothing else was changed and
    # neither the columns nor their definitions were touched.
    ("import_staged_rows", "consent_email",           "BOOLEAN"),
    ("import_staged_rows", "consent_email_raw",       "VARCHAR"),
    ("import_staged_rows", "consent_bulk_email",      "BOOLEAN"),
    ("import_staged_rows", "consent_bulk_email_raw",  "VARCHAR"),
    ("import_staged_rows", "consent_sms",             "BOOLEAN"),
    ("import_staged_rows", "consent_sms_raw",         "VARCHAR"),
    ("import_staged_rows", "consent_voice",           "BOOLEAN"),
    ("import_staged_rows", "consent_voice_raw",       "VARCHAR"),
    ("import_staged_rows", "consent_review_required", "BOOLEAN DEFAULT FALSE"),
    ("import_staged_rows", "source_id",               "VARCHAR"),
    ("import_staged_rows", "source_id_type",          "VARCHAR"),
    ("import_staged_rows", "last_activity_date",      "TIMESTAMP"),
    ("import_staged_rows", "last_activity_date_raw",  "VARCHAR"),
    ("import_staged_rows", "mobile_phone_raw",        "VARCHAR"),
    ("import_staged_rows", "mobile_phone_normalized", "VARCHAR"),
    ("import_staged_rows", "phone_type",              "VARCHAR"),

    # ── Custom-deal pricing on the opportunity ──────────────────────────────
    # The custom RATE fields (custom_unit_price and friends) already exist and
    # are unchanged. These three are what the deal desk was missing: why the
    # price was agreed, what the customer may be told about it, and the setup
    # discount kept as a signed figure rather than buried inside an overridden
    # fee. All nullable - every existing deal keeps exactly the pricing it has,
    # and NULL means "nothing was negotiated", not "a discount of zero".
    ("opportunities", "pricing_notes_internal",       "TEXT"),
    ("opportunities", "pricing_description_customer", "TEXT"),
    ("opportunities", "setup_discount",               "NUMERIC(12,2)"),

    # ── Custom-deal pricing approval requests ───────────────────────────────
    # ONE QUEUE, NOT TWO. A separate table for custom-deal approvals would mean
    # a manager with two inboxes and two ways to be the bottleneck. `request_kind`
    # is NULL on every existing row and reads as "the proposal-adjustment request
    # this table was built for", so nothing already pending changes meaning.
    ("pricing_approval_requests", "request_kind",                 "VARCHAR"),
    ("pricing_approval_requests", "requested_implementation_fee", "NUMERIC(12,2)"),
    ("pricing_approval_requests", "requested_unit_price",         "NUMERIC(12,2)"),
    ("pricing_approval_requests", "requested_unit_label",         "VARCHAR"),
    ("pricing_approval_requests", "requested_min_units",          "INTEGER"),
    ("pricing_approval_requests", "requested_term_months",        "INTEGER"),
    ("pricing_approval_requests", "requested_billing_option",     "VARCHAR"),
    ("pricing_approval_requests", "floor_breach_detail",          "TEXT"),

    # ── Pricing policies gain dates and a below-floor mode ──────────────────
    # `pricing_policies` is created whole by create_all() on a fresh database,
    # but any database that already ran the previous deploy has the table
    # WITHOUT these three, and create_all() never adds a column to an existing
    # table. NOT NULL with a default on the boolean so existing rows keep the
    # routing behaviour they were written under rather than silently becoming
    # hard floors.
    ("pricing_policies", "below_floor_requires_approval",
     "BOOLEAN NOT NULL DEFAULT TRUE"),
    ("pricing_policies", "effective_from", "DATE"),
    ("pricing_policies", "effective_to",   "DATE"),

    # ── Public write-path hardening (2026-09-08) ────────────────────────────
    #
    # Where a brand's public, unauthenticated leads are allowed to land. NULL
    # means "not configured", and the demo-request endpoint refuses rather than
    # choosing an organization by name or by table order. No ForeignKey: see the
    # comment on Platform.public_intake_organization_id for why a constraint
    # here would make platforms and organizations mutually dependent.
    ("platforms", "public_intake_organization_id", "VARCHAR"),

    # Whether POST /crm/inbound/{org_id} still accepts the legacy bare-UUID
    # call for this organization.
    #
    # DEFAULT FALSE IS DELIBERATE AND IS NOT THE MODEL'S DEFAULT. Every row that
    # exists when this column lands is an organization that might already have a
    # customer CRM posting to the old URL; defaulting them to TRUE would close
    # that integration on the deploy, with no warning and no error the customer
    # would see. New organizations get TRUE from the model's Python-side default
    # instead, so nothing created from here on is ever open. Closing an existing
    # customer is then one deliberate flip by an operator who has checked.
    ("organizations", "crm_inbound_secure_required",
     "BOOLEAN NOT NULL DEFAULT FALSE"),

    # ── Workspace timezone (2026-10-02) ──────────────────────────────────────
    #
    # IANA name ("America/Chicago"), NULL = not configured. NULL is the honest
    # value for every existing workspace: app/services/workspace_time.py then
    # falls back to the old resolution (the advisors' shared booking timezone,
    # else the platform default), so nothing changes for anyone until a
    # timezone is chosen - and nothing is guessed into the column.
    ("organizations", "timezone", "VARCHAR NULL"),

    # ── Demo Suite tenancy flags (2026-09-10) ───────────────────────────────
    #
    # NOT NULL DEFAULT FALSE, and both halves matter. FALSE because every row
    # that exists when this column lands is a real tenant and must stay one;
    # NOT NULL because these two columns are read by a REFUSAL — the outbound
    # send guard asks "is this a demo organization?" and a NULL answer to that
    # question is not one a send path should have to interpret.
    #
    # `organizations` is a CORE table, so a lock this cannot beat fails the
    # deploy loudly rather than starting degraded. That is the correct
    # direction here: a platform running without `is_demo` would answer False
    # for the demo tenants as well, and False is the answer that lets a demo
    # organization reach Twilio.
    ("organizations", "is_demo", "BOOLEAN NOT NULL DEFAULT FALSE"),
    ("brand_sales_orgs", "is_demo", "BOOLEAN NOT NULL DEFAULT FALSE"),

    # ── INBOUND DISCOVERY / DEMO BOOKING (2026-09-17) ──────────────────────
    #
    # THIS BLOCK IS THE PUBLIC BOOKING FEATURE AND NOTHING ELSE. It is fenced
    # off deliberately: there is unrelated work in progress elsewhere in this
    # file, and a reviewer must be able to see at a glance which additions
    # belong to which change.
    #
    # Every column here is additive, and every default is chosen so that the
    # platform's behaviour on the deploy that lands them is IDENTICAL to its
    # behaviour today. Nothing switches on because a column appeared.
    #
    # sales_meeting_types — the leadership quorum policy.
    #   `leadership_policy` NULL means "this meeting type predates the feature",
    #   which is every row in every brand right now, and NULL is the value the
    #   quorum engine reads as "behave exactly as before". The numeric columns
    #   are inert while it is NULL. `public_bookable` FALSE is a security
    #   default, not a convenience one: until a brand deliberately opts a type
    #   in, the public endpoint will book none of them - which is what stops an
    #   internal pipeline review being bookable from the internet.
    ("sales_meeting_types", "leadership_policy", "VARCHAR"),
    ("sales_meeting_types", "owner_required", "BOOLEAN NOT NULL DEFAULT TRUE"),
    ("sales_meeting_types", "leadership_minimum", "INTEGER NOT NULL DEFAULT 0"),
    ("sales_meeting_types", "leadership_depth", "INTEGER NOT NULL DEFAULT 0"),
    ("sales_meeting_types", "include_additional_leaders",
     "BOOLEAN NOT NULL DEFAULT FALSE"),
    ("sales_meeting_types", "public_bookable", "BOOLEAN NOT NULL DEFAULT FALSE"),

    # sales_meeting_types - which writes were the system's own.
    #   NULL on every existing row, which is exactly right: the system has never
    #   stamped them, and since no endpoint or screen has ever been able to edit
    #   a meeting type, every `updated_at` on those rows is a system write by
    #   construction. See `meeting_roles._edited_by_a_person`.
    ("sales_meeting_types", "system_defaults_at", "TIMESTAMP"),

    # memberships — the salesperson's public booking code.
    #   All three NULL on every existing row, which means nobody has a link
    #   until somebody issues one. The UNIQUE index is in INDEXES_TO_CREATE
    #   below rather than inline here, because ADD COLUMN cannot carry it and a
    #   unique constraint on a nullable column has to be created separately.
    ("memberships", "booking_code", "VARCHAR"),
    ("memberships", "booking_code_issued_at", "TIMESTAMP"),
    ("memberships", "booking_code_revoked_at", "TIMESTAMP"),

    # brand_sales_orgs — where a booking with no rep code goes.
    #   NULL is a REFUSAL, not a fallback: the resolver returns a configuration
    #   error rather than choosing somebody. See
    #   sales_booking_codes.resolve_inbound_owner.
    ("brand_sales_orgs", "default_inbound_owner_user_id", "VARCHAR"),
    ("brand_sales_orgs", "inbound_assignment_mode", "VARCHAR"),

    # sales_appointments — how the booking arrived, and the retry guard.
    #   `booking_source` NULL means a salesperson booked it from inside the
    #   product, which is every row that exists. `booking_idempotency_key` is
    #   what makes a re-submitted web form return the original booking instead
    #   of creating a second meeting, a second Zoom room and a second
    #   confirmation email; its uniqueness is enforced by the index below,
    #   because a check-then-insert has a gap two simultaneous submissions both
    #   fit through.
    ("sales_appointments", "booking_source", "VARCHAR"),
    ("sales_appointments", "booking_idempotency_key", "VARCHAR"),

    # ── Wholesale buyer outreach: what the provider said (Phase 2) ──────────
    #
    # The table itself is created by `create_all` because it is new, so these
    # would normally not be needed. They are here because the table is NOT new
    # in every database that matters: a Phase 1 build has already booted and
    # created `wholesale_buyer_outreach` without them, and `create_all` never
    # adds a column to a table that already exists — which is the exact failure
    # this module's docstring was written about.
    ("wholesale_buyer_outreach", "provider_message_id", "VARCHAR"),
    ("wholesale_buyer_outreach", "provider_error", "VARCHAR"),
    ("wholesale_buyer_outreach", "provider_result", "TEXT"),
    ("wholesale_buyer_outreach", "attempts", "INTEGER DEFAULT 0"),
    ("wholesale_buyer_outreach", "last_attempt_at", "TIMESTAMP"),

    # ── Wholesale Phase 3 ───────────────────────────────────────────────────
    # Same reasoning as the Phase 2 block above: these tables exist in every
    # database that has already booted a Phase 1 or Phase 2 build, and
    # `create_all` does not add columns to a table it did not just create.
    # Every entry is ADDITIVE and nullable (or carries a default) — nothing
    # here drops, renames or rewrites a column.
    ("wholesale_buyer_outreach", "delivered_at", "TIMESTAMP"),
    ("wholesale_buyer_outreach", "opened_at", "TIMESTAMP"),
    ("wholesale_buyer_outreach", "pof_status", "VARCHAR"),
    ("wholesale_buyer_outreach", "pof_file_id", "VARCHAR"),
    ("wholesale_buyer_outreach", "is_selected", "BOOLEAN DEFAULT FALSE"),
    ("wholesale_buyer_outreach", "target_close_date", "DATE"),

    ("wholesale_comps", "year_built", "INTEGER"),

    ("wholesale_documents", "file_id", "VARCHAR"),
    ("wholesale_documents", "buyer_id", "VARCHAR"),

    ("wholesale_deals", "contract_date", "DATE"),
    ("wholesale_deals", "seller_signed_at", "DATE"),
    ("wholesale_deals", "buyer_signed_at", "DATE"),
    ("wholesale_deals", "effective_date", "DATE"),
    ("wholesale_deals", "earnest_money", "NUMERIC(14,2)"),
    ("wholesale_deals", "earnest_money_due", "DATE"),
    ("wholesale_deals", "earnest_money_received_at", "DATE"),
    ("wholesale_deals", "option_fee", "NUMERIC(12,2)"),
    ("wholesale_deals", "closing_deadline", "DATE"),
    ("wholesale_deals", "title_escrow_officer", "VARCHAR"),
    ("wholesale_deals", "title_phone", "VARCHAR"),
    ("wholesale_deals", "title_email", "VARCHAR"),
    ("wholesale_deals", "title_commitment_received_at", "DATE"),
    ("wholesale_deals", "title_issues", "TEXT"),
    ("wholesale_deals", "closing_time", "VARCHAR"),
    ("wholesale_deals", "closing_location", "VARCHAR"),
    ("wholesale_deals", "closing_status", "VARCHAR"),
    ("wholesale_deals", "other_costs", "NUMERIC(14,2)"),
    ("wholesale_deals", "lost_reason_detail", "TEXT"),
    ("wholesale_deals", "buyer_selected_at", "TIMESTAMP"),
    ("wholesale_deals", "buyer_selected_by_id", "VARCHAR"),
    ("wholesale_deals", "economics_locked", "BOOLEAN DEFAULT FALSE"),

    # ── Phase 5. The publication boundary and the money that actually landed.
    # Every boolean here defaults FALSE so an existing deal is published to
    # nobody until somebody publishes it. A migration that defaulted these to
    # TRUE would retroactively expose every deal in every workspace.
    ("wholesale_files", "category", "VARCHAR"),
    ("wholesale_files", "buyer_visible", "BOOLEAN DEFAULT FALSE"),

    # ── Phase 6. The owner-visible photo flag, and what an investor actually
    # said when they answered from their own link. Same rule as Phase 5: the
    # boolean defaults FALSE, so nothing already sitting in a workspace becomes
    # visible to anybody merely because a migration ran.
    ("wholesale_files", "seller_visible", "BOOLEAN DEFAULT FALSE"),
    ("wholesale_buyer_outreach", "offer_financing", "VARCHAR"),
    ("wholesale_buyer_outreach", "respondent_name", "VARCHAR"),
    ("wholesale_buyer_outreach", "respondent_email", "VARCHAR"),
    ("wholesale_buyer_outreach", "respondent_phone", "VARCHAR"),
    ("wholesale_settings", "ai_tone", "VARCHAR"),
    # Phase 7.3 closeout: the organization's own public Wholesale contact.
    # Nullable, no default: an existing organization shows no public contact
    # until somebody configures one.
    ("wholesale_settings", "public_contact_phone", "VARCHAR"),
    ("wholesale_settings", "public_contact_email", "VARCHAR"),
    # Public seller inquiry + seller SMS program. All additive. The program
    # defaults OFF, so an existing organization texts nobody under it until an
    # admin configures a Messaging Service and switches it on.
    ("wholesale_settings", "public_intake_key", "VARCHAR"),
    ("wholesale_settings", "public_business_name", "VARCHAR"),
    # Intake reconciliation: who a public seller inquiry is assigned to.
    ("wholesale_settings", "inquiry_assignee_id", "VARCHAR"),
    ("wholesale_settings", "inquiry_email_enabled", "BOOLEAN DEFAULT FALSE"),
    ("wholesale_settings", "inquiry_email_recipients", "TEXT"),
    ("wholesale_settings", "cold_seller_email_confirmed", "BOOLEAN DEFAULT FALSE"),
    # #272: this workspace's own switch for texting deal sheets to buyers. OFF
    # for every existing workspace; the server switch is still required too.
    ("wholesale_settings", "buyer_sms_enabled", "BOOLEAN DEFAULT FALSE"),
    ("wholesale_settings", "qualification_criteria", "TEXT"),
    ("wholesale_comps", "evosense_property_id", "VARCHAR"),
    ("wholesale_comps", "half_baths", "INTEGER"),
    ("wholesale_comps", "lot_size_sqft", "INTEGER"),
    ("wholesale_comps", "sale_type", "VARCHAR"),
    ("wholesale_comps", "latitude", "NUMERIC(10,7)"),
    ("wholesale_comps", "longitude", "NUMERIC(10,7)"),
    ("wholesale_comps", "provider_key", "VARCHAR"),
    ("wholesale_comps", "source_reference", "VARCHAR"),
    ("wholesale_comps", "retrieved_at", "TIMESTAMP"),
    ("wholesale_comps", "confidence", "INTEGER"),
    ("wholesale_comps", "verification_state", "VARCHAR DEFAULT 'manual'"),
    ("wholesale_comps", "verified_by_id", "VARCHAR"),
    ("wholesale_comps", "verified_at", "TIMESTAMP"),
    ("wholesale_comps", "exclusion_reason", "TEXT"),
    ("wholesale_comps", "excluded_by_id", "VARCHAR"),
    ("wholesale_comps", "adjustments", "TEXT"),
    ("wholesale_comps", "provenance", "TEXT"),
    ("wholesale_comps", "entered_by_id", "VARCHAR"),
    ("wholesale_comps", "attestation", "TEXT"),
    ("wholesale_comps", "is_test", "BOOLEAN DEFAULT FALSE"),
    ("wholesale_comps", "updated_at", "TIMESTAMP"),
    ("wholesale_deals", "repair_status", "VARCHAR"),
    ("wholesale_deals", "repair_low", "NUMERIC(14,2)"),
    ("wholesale_deals", "repair_high", "NUMERIC(14,2)"),
    ("wholesale_deals", "arv_version", "VARCHAR"),
    ("wholesale_deals", "arv_confidence", "VARCHAR"),
    ("wholesale_deals", "arv_detail", "TEXT"),
    ("wholesale_deals", "arv_calculated_at", "TIMESTAMP"),
    ("wholesale_deals", "mao_status", "VARCHAR"),
    ("wholesale_deals", "mao_detail", "TEXT"),
    ("wholesale_settings", "comp_rules", "TEXT"),
    ("wholesale_settings", "mao_policy", "TEXT"),
    ("wholesale_settings", "nurture_default_days", "INTEGER"),
    ("wholesale_seller_profiles", "seller_intent", "INTEGER"),
    ("wholesale_seller_profiles", "seller_intent_detail", "TEXT"),
    ("wholesale_seller_profiles", "qualification_status", "VARCHAR"),
    ("wholesale_seller_profiles", "qualification_detail", "TEXT"),
    ("wholesale_seller_profiles", "nurture_until", "TIMESTAMP"),
    ("wholesale_seller_profiles", "nurture_reason", "VARCHAR"),
    ("evosense_contact_points", "verified_at", "TIMESTAMP"),
    ("evosense_contact_points", "trust_state", "VARCHAR DEFAULT 'candidate'"),
    ("evosense_contact_points", "provider_reference", "VARCHAR"),
    ("evosense_contact_points", "looked_up_at", "TIMESTAMP"),
    ("evosense_contact_points", "source_last_seen", "VARCHAR"),
    ("evosense_contact_points", "match_evidence", "TEXT"),
    ("evosense_contact_points", "raw_evidence", "TEXT"),
    ("evosense_contact_points", "verified_by_id", "VARCHAR"),
    ("evosense_contact_points", "verification_note", "VARCHAR"),
    ("evosense_properties", "contactability", "VARCHAR"),
    ("evosense_properties", "first_contactable_at", "TIMESTAMP"),
    ("wholesale_seller_profiles", "qualified_at", "TIMESTAMP"),
    ("evosense_strategies", "enrichment_policy", "VARCHAR DEFAULT 'standard'"),
    ("evosense_provider_configs", "capability_health", "TEXT"),
    ("evosense_provider_configs", "truth_gate", "TEXT"),
    # P3: a cash buyer's identity lives in the shared contact database.
    ("wholesale_buyers", "org_contact_id", "VARCHAR"),
    # Buyer network import (2026-10-24): what the operator's own buyer file said.
    ("wholesale_buyers", "financing_preference", "VARCHAR"),
    ("wholesale_buyers", "purchase_evidence", "TEXT"),
    ("wholesale_buyers", "file_pof_status", "VARCHAR"),
    ("wholesale_buyers", "file_status", "VARCHAR"),
    ("wholesale_buyers", "file_last_contact_at", "TIMESTAMP"),
    ("wholesale_buyers", "file_last_response_at", "TIMESTAMP"),
    ("evosense_provider_evaluations", "mode", "VARCHAR"),
    ("evosense_provider_evaluations", "plan", "TEXT"),
    ("evosense_provider_evaluations", "max_spend_cents", "INTEGER"),
    ("evosense_provider_evaluations", "authorized_at", "TIMESTAMP"),
    ("evosense_provider_evaluations", "authorized_by_id", "VARCHAR"),
    ("evosense_enrichment_decisions", "policy", "VARCHAR"),
    ("evosense_enrichment_decisions", "opportunity_score", "INTEGER"),
    ("evosense_enrichment_decisions", "confidence_before", "INTEGER"),
    ("evosense_enrichment_decisions", "confidence_after", "INTEGER"),
    ("evosense_properties", "contactability_detail", "TEXT"),
    ("evosense_properties", "contactability_at", "TIMESTAMP"),
    ("wholesale_seller_profiles", "appointment_at", "TIMESTAMP"),
    ("wholesale_settings", "sms_program_enabled", "BOOLEAN DEFAULT FALSE"),
    ("wholesale_settings", "sms_sender_number", "VARCHAR"),
    ("wholesale_settings", "sms_messaging_service_sid", "VARCHAR"),
    ("wholesale_settings", "sms_campaign_sid", "VARCHAR"),
    ("wholesale_settings", "sms_brand_sid", "VARCHAR"),
    # EvoSense DFW acquisition (sources, raw evidence, pilot mode). All
    # additive and nullable / defaulted OFF: an existing strategy is not a
    # pilot, an existing observation simply has no raw evidence recorded.
    ("evosense_strategies", "pilot_mode", "BOOLEAN DEFAULT FALSE"),
    ("evosense_strategies", "pilot_max_properties", "INTEGER"),
    ("evosense_strategies", "pilot_max_spend_cents", "INTEGER"),
    ("evosense_strategies", "pilot_allow_paid", "BOOLEAN DEFAULT FALSE"),
    ("evosense_strategies", "houses_only", "BOOLEAN DEFAULT FALSE"),
    ("evosense_properties", "user_facts", "TEXT"),
    ("evosense_properties", "valuation_detail", "TEXT"),
    ("evosense_observations", "raw_payload", "TEXT"),
    ("evosense_observations", "content_hash", "VARCHAR"),
    ("evosense_observations", "adapter_version", "VARCHAR"),
    ("evosense_observations", "source_updated_at", "TIMESTAMP"),
    ("evosense_observations", "source_url", "VARCHAR"),
    ("evosense_observations", "processing_status", "VARCHAR"),
    ("evosense_observations", "processing_error", "VARCHAR"),
    ("evosense_properties", "archived_at", "TIMESTAMP"),
    # the opportunity view (evosense/opportunity.py) - derived and cached
    ("evosense_properties", "priority_score", "INTEGER"),
    ("evosense_properties", "urgency_score", "INTEGER"),
    ("evosense_properties", "economics_status", "VARCHAR"),
    ("evosense_properties", "spread_base", "INTEGER"),
    ("evosense_properties", "evidence_confidence", "VARCHAR"),
    ("evosense_properties", "opportunity_categories", "VARCHAR"),
    ("evosense_properties", "next_best_action", "VARCHAR"),
    ("evosense_properties", "workflow_state", "VARCHAR"),
    ("evosense_properties", "sale_deadline", "DATE"),
    ("evosense_properties", "work_priority", "VARCHAR"),
    ("evosense_properties", "work_priority_rank", "INTEGER"),
    ("evosense_properties", "auction_level", "VARCHAR"),
    ("evosense_properties", "opportunity_detail", "TEXT"),
    ("evosense_properties", "opportunity_hash", "VARCHAR"),
    ("evosense_properties", "opportunity_at", "TIMESTAMP"),
    ("evosense_properties", "archive_reason", "VARCHAR"),
    ("evosense_controls", "score_weights", "TEXT"),
    ("evosense_provider_configs", "last_attempt_at", "TIMESTAMP"),
    ("evosense_provider_configs", "last_record_count", "INTEGER"),
    ("evosense_provider_configs", "last_verified_at", "TIMESTAMP"),
    # EvoSense property truth (derivation rules v3). All additive and nullable
    # or defaulted FALSE: an existing row simply has no appraisal columns, no
    # deed-transfer date and no signal evidence basis until it is re-derived
    # (evosense_reprocess_runs), and its raw evidence is never touched.
    ("evosense_properties", "half_bathrooms", "INTEGER"),
    ("evosense_properties", "situs_city_basis", "VARCHAR"),
    ("evosense_properties", "appraisal_value", "INTEGER"),
    ("evosense_properties", "appraisal_land_value", "INTEGER"),
    ("evosense_properties", "appraisal_improvement_value", "INTEGER"),
    ("evosense_properties", "appraisal_year", "INTEGER"),
    ("evosense_properties", "appraisal_source", "VARCHAR"),
    ("evosense_properties", "appraisal_at", "TIMESTAMP"),
    ("evosense_properties", "last_deed_transfer_date", "DATE"),
    ("evosense_properties", "derivation_version", "VARCHAR"),
    ("evosense_properties", "property_category", "VARCHAR"),
    ("evosense_properties", "property_subtype", "VARCHAR"),
    ("evosense_properties", "property_class_confidence", "VARCHAR"),
    ("evosense_properties", "property_class_source", "VARCHAR"),
    ("evosense_properties", "property_class_code", "VARCHAR"),
    ("evosense_properties", "property_class_conflict", "VARCHAR"),
    ("evosense_properties", "property_class_person", "TEXT"),
    ("evosense_properties", "type_facts", "TEXT"),
    ("wholesale_properties", "property_category", "VARCHAR"),
    ("wholesale_properties", "property_subtype", "VARCHAR"),
    ("wholesale_properties", "acreage", "NUMERIC(14,3)"),
    ("wholesale_properties", "unit_count", "INTEGER"),
    ("wholesale_properties", "building_sqft", "INTEGER"),
    ("wholesale_buy_boxes", "min_acres", "NUMERIC(14,3)"),
    ("wholesale_buy_boxes", "max_acres", "NUMERIC(14,3)"),
    ("wholesale_buy_boxes", "min_units", "INTEGER"),
    ("wholesale_buy_boxes", "max_units", "INTEGER"),
    ("wholesale_buy_boxes", "min_building_sqft", "INTEGER"),
    ("wholesale_buy_boxes", "max_building_sqft", "INTEGER"),
    ("wholesale_buy_boxes", "min_cap_rate", "NUMERIC(6,2)"),
    ("wholesale_buy_boxes", "value_add", "BOOLEAN"),
    ("wholesale_buy_boxes", "distress_tolerance", "VARCHAR"),
    ("wholesale_buy_boxes", "criteria", "TEXT"),
    # Buyer Intelligence Engine (2026-10-27, #413): separate dated buyer facts; buy-box provenance.
    ("wholesale_buyers", "identity_status", "VARCHAR"),
    ("wholesale_buyers", "linked_to_buyer_id", "VARCHAR"),
    ("wholesale_buyers", "contact_verified_at", "TIMESTAMP"),
    ("wholesale_buyers", "contact_verified_how", "VARCHAR"),
    ("wholesale_buyers", "contact_bad_at", "TIMESTAMP"),
    ("wholesale_buyers", "decision_maker_name", "VARCHAR"),
    ("wholesale_buyers", "decision_maker_confirmed", "BOOLEAN"),
    ("wholesale_buyers", "stated_buying_status", "VARCHAR"),
    ("wholesale_buyers", "stated_buying_at", "TIMESTAMP"),
    ("wholesale_buyers", "stated_budget_min", "NUMERIC(14,2)"),
    ("wholesale_buyers", "stated_budget_max", "NUMERIC(14,2)"),
    ("wholesale_buyers", "stated_funding", "VARCHAR"),
    ("wholesale_buyers", "stated_close_days", "INTEGER"),
    ("wholesale_buyers", "stated_capacity", "VARCHAR"),
    ("wholesale_buyers", "qualification_status", "VARCHAR"),
    ("wholesale_buyers", "qualification_at", "TIMESTAMP"),
    ("wholesale_buyers", "last_interaction_at", "TIMESTAMP"),
    ("wholesale_buyers", "ai_paused", "BOOLEAN DEFAULT FALSE"),
    ("wholesale_buy_boxes", "source", "VARCHAR"),
    ("wholesale_buy_boxes", "confirmed_at", "TIMESTAMP"),
    ("wholesale_buy_boxes", "confirmed_by", "VARCHAR"),
    # Private Buyer Deal Room (2026-10-27, #415): portal threads on buyer conversations; investor files.
    ("wholesale_buyer_conversations", "kind", "VARCHAR"),
    ("wholesale_buyer_conversations", "deal_id", "VARCHAR"),
    ("wholesale_buyer_conversations", "account_id", "VARCHAR"),
    ("wholesale_buyer_conversations", "ai_enabled", "BOOLEAN DEFAULT TRUE"),
    ("wholesale_buyer_conversations", "assigned_user_id", "VARCHAR"),
    ("wholesale_buyer_conversations", "buyer_unread", "INTEGER DEFAULT 0"),
    ("wholesale_buyer_conversations", "staff_unread", "INTEGER DEFAULT 0"),
    ("wholesale_buyer_conversations", "last_message_at", "TIMESTAMP"),
    ("wholesale_files", "uploaded_by_investor_id", "VARCHAR"),
    ("wholesale_files", "investor_visible", "BOOLEAN DEFAULT FALSE"),
    ("wholesale_files", "review_status", "VARCHAR"),
    ("wholesale_files", "scan_status", "VARCHAR"),
    ("wholesale_files", "scan_detail", "VARCHAR"),
    ("deal_room_listings", "hidden_document_ids", "TEXT"),
    ("evosense_owners", "name_truncated", "BOOLEAN DEFAULT FALSE"),
    ("evosense_owners", "review_flags", "TEXT"),
    ("evosense_signals", "evidence_basis", "VARCHAR"),
    ("evosense_signals", "case_status", "VARCHAR"),
    ("evosense_signals", "rule_version", "VARCHAR"),
    ("evosense_signals", "retracted_reason", "VARCHAR"),
    ("evosense_signals", "retracted_at", "TIMESTAMP"),
    ("evosense_controls", "scoring_options", "TEXT"),

    ("wholesale_documents", "buyer_visible", "BOOLEAN DEFAULT FALSE"),
    ("wholesale_documents", "seller_visible", "BOOLEAN DEFAULT FALSE"),
    ("wholesale_documents", "viewed_at", "TIMESTAMP"),
    ("wholesale_documents", "superseded_by_id", "VARCHAR"),

    ("wholesale_deals", "buyer_room_published", "BOOLEAN DEFAULT FALSE"),
    ("wholesale_deals", "buyer_room_published_at", "TIMESTAMP"),
    ("wholesale_deals", "buyer_room_published_by_id", "VARCHAR"),
    ("wholesale_deals", "buyer_room_summary", "TEXT"),
    ("wholesale_deals", "buyer_room_condition", "TEXT"),
    ("wholesale_deals", "buyer_room_asking_price", "NUMERIC(14,2)"),
    ("wholesale_deals", "buyer_room_show_arv", "BOOLEAN DEFAULT FALSE"),
    ("wholesale_deals", "buyer_room_show_repairs", "BOOLEAN DEFAULT FALSE"),
    ("wholesale_deals", "buyer_room_show_comps", "BOOLEAN DEFAULT FALSE"),
    ("wholesale_deals", "seller_room_published", "BOOLEAN DEFAULT FALSE"),
    ("wholesale_deals", "seller_room_published_at", "TIMESTAMP"),
    ("wholesale_deals", "seller_room_published_by_id", "VARCHAR"),
    ("wholesale_deals", "seller_room_message", "TEXT"),
    ("wholesale_deals", "seller_room_contact_name", "VARCHAR"),
    ("wholesale_deals", "seller_room_contact_phone", "VARCHAR"),
    ("wholesale_deals", "seller_room_contact_email", "VARCHAR"),
    ("wholesale_deals", "title_file_number", "VARCHAR"),
    ("wholesale_deals", "funding_status", "VARCHAR"),
    ("wholesale_deals", "funded_at", "TIMESTAMP"),
    ("wholesale_deals", "fee_collected_at", "TIMESTAMP"),
    ("wholesale_deals", "fee_payment_method", "VARCHAR"),
    ("wholesale_deals", "fee_payment_reference", "VARCHAR"),
    ("wholesale_deals", "fee_recorded_by_id", "VARCHAR"),
    ("wholesale_deals", "fee_variance_note", "TEXT"),
    # ── Sales pipeline truth (2026-10-01): stage clock, loss, enrollment date ──
    ("leads", "stage_entered_at", "TIMESTAMP"),
    ("leads", "pipeline_lost_at", "TIMESTAMP"),
    ("leads", "pipeline_lost_reason", "VARCHAR"),
    ("leads", "enrolled_at", "TIMESTAMP"),
    # #470 Stage B: EvoSys BookIt import provenance on opportunities
    ("opportunities", "source_system", "VARCHAR"),
    ("opportunities", "source_record_id", "VARCHAR"),
    ("opportunities", "import_batch_id", "VARCHAR"),
    # #470 Stage B: platform master-pool import provenance on lead_intel_prospects
    ("lead_intel_prospects", "import_batch_id", "VARCHAR"),
    ("lead_intel_prospects", "source_record_id", "VARCHAR"),
    ("lead_intel_prospects", "source_url", "VARCHAR"),
    ("lead_intel_prospects", "researched_at", "TIMESTAMP"),
    ("lead_intel_prospects", "contact_name", "VARCHAR"),
    ("lead_intel_prospects", "contact_title", "VARCHAR"),
    ("lead_intel_prospects", "email_verified", "BOOLEAN"),
    ("lead_intel_prospects", "evidence_json", "TEXT"),
    ("lead_intel_prospects", "raw_json", "TEXT"),
    # #452 Harvey viability score + attack group on the master pool
    ("lead_intel_prospects", "viability_score", "INTEGER"),
    ("lead_intel_prospects", "viability_group", "VARCHAR"),
    ("lead_intel_prospects", "viability_json", "TEXT"),
    ("lead_intel_prospects", "viability_at", "TIMESTAMP"),
    # Divine Shine acquisition pilot P3 (#452): the client's postal address for the email footer
    ("acquisition_profiles", "mailing_address", "TEXT"),
    ("acquisition_profiles", "booking_user_id", "VARCHAR"),
    ("acquisition_profiles", "test_booking_user_id", "VARCHAR"),
    ("acquisition_profiles", "website", "VARCHAR"),
    ("acquisition_profiles", "service_zips", "TEXT"),
    ("acquisition_profiles", "service_radius_miles", "INTEGER"),
    ("acquisition_profiles", "service_states", "TEXT"),
    ("acquisition_profiles", "timezone", "VARCHAR"),
    ("acquisition_profiles", "recurring_pref", "VARCHAR"),
    ("acquisition_profiles", "capacity_note", "TEXT"),
    ("acquisition_profiles", "appointment_attendee", "VARCHAR"),
    ("acquisition_profiles", "business_description", "TEXT"),
    ("acquisition_profiles", "approved_offer", "TEXT"),
    ("acquisition_profiles", "qualification_questions", "TEXT"),
    ("acquisition_profiles", "offer_type", "VARCHAR"),
    ("acquisition_profiles", "offer_terms", "TEXT"),
    ("acquisition_profiles", "sales_opportunity_id", "VARCHAR"),
    ("acquisition_profiles", "setup_steps", "TEXT"),
    ("acquisition_profiles", "setup_completed_at", "TIMESTAMP"),
    ("acquisition_profiles", "offer_accepted_at", "TIMESTAMP"),
    ("acquisition_profiles", "offer_accepted_by", "VARCHAR"),
    ("acquisition_profiles", "offer_accepted_version", "VARCHAR"),
    # #452 Phase 5: per-grant worker permissions (NULL = legacy full operator).
    ("acquisition_operators", "permissions", "TEXT"),
    # #452 Phase 3: client calendar / booking configuration.
    ("acquisition_profiles", "min_notice_hours", "INTEGER"),
    ("acquisition_profiles", "buffer_minutes", "INTEGER"),
    ("acquisition_profiles", "booking_windows", "TEXT"),
    ("acquisition_profiles", "meeting_location", "TEXT"),
    ("acquisition_profiles", "booking_contact", "VARCHAR"),
    ("acquisition_profiles", "reschedule_rules", "TEXT"),
    ("acquisition_profiles", "confirmation_pref", "VARCHAR(40)"),
    # #452 Phase 4: won contracts as reported by the client, confirmed by EvoSys.
    ("acquisition_opportunities", "contract_type", "VARCHAR(40)"),
    ("acquisition_opportunities", "service_frequency", "VARCHAR(40)"),
    ("acquisition_opportunities", "contract_value", "DOUBLE PRECISION"),
    ("acquisition_opportunities", "contract_start", "TIMESTAMP"),
    ("acquisition_opportunities", "won_confirmed_at", "TIMESTAMP"),
    ("acquisition_opportunities", "won_confirmed_by_id", "VARCHAR"),
    ("acquisition_opportunities", "geo_status", "VARCHAR"),
    ("acquisition_opportunities", "geo_note", "VARCHAR"),
    # VOLT Marketing (#535): the applicant hiring file (person-level).
    ("volt_reps", "city", "VARCHAR"),
    ("volt_reps", "state", "VARCHAR"),
    ("volt_reps", "zip_code", "VARCHAR"),
    ("volt_reps", "preferred_regions", "TEXT"),
    ("volt_reps", "earliest_start", "DATE"),
    ("volt_reps", "availability", "TEXT"),
    ("volt_reps", "work_history", "TEXT"),
    ("volt_reps", "no_experience", "BOOLEAN"),
    ("volt_reps", "relevant_experience", "TEXT"),
    ("volt_reps", "additional_info", "TEXT"),
    ("volt_reps", "hiring_updated_at", "TIMESTAMP"),
    # VOLT support mailbox (2026-11-06)
    ("volt_programs", "support_email", "VARCHAR"),
    ("volt_programs", "sender_name", "VARCHAR"),
    ("volt_programs", "public_origin", "VARCHAR"),
    # VOLT recruitment funnel, People & Access, Zoom booking (2026-11-06, #535)
    ("volt_reps", "archived_at", "TIMESTAMP"),
    ("volt_reps", "archived_by", "VARCHAR"),
    ("volt_applications", "closed_from_status", "VARCHAR"),
    ("volt_applications", "closed_at", "TIMESTAMP"),
    ("volt_applications", "schedule_stage", "VARCHAR"),
    ("volt_applications", "schedule_enabled_at", "TIMESTAMP"),
    ("volt_applications", "schedule_enabled_by", "VARCHAR"),
    ("volt_sessions", "cancel_reason", "TEXT"),
    ("volt_sessions", "capacity", "INTEGER"),
    ("volt_sessions", "booking_open", "BOOLEAN DEFAULT FALSE"),
    ("volt_sessions", "booking_cutoff_minutes", "INTEGER"),
    ("volt_sessions", "rescheduled_at", "TIMESTAMP"),
    ("volt_session_attendees", "source", "VARCHAR"),
    ("volt_session_attendees", "application_id", "VARCHAR"),
    ("volt_session_attendees", "booking_status", "VARCHAR"),
    ("volt_session_attendees", "booked_at", "TIMESTAMP"),
    ("volt_session_attendees", "canceled_at", "TIMESTAMP"),
    ("volt_session_attendees", "cancel_reason", "TEXT"),
    # VOLT development relay, event-driven dispatch (2026-11-09, #571)
    ("volt_dev_jobs", "dispatch_state", "VARCHAR"),
    ("volt_dev_jobs", "dispatch_purpose", "VARCHAR"),
    ("volt_dev_jobs", "dispatched_at", "TIMESTAMP"),
    ("volt_dev_jobs", "dispatch_error", "TEXT"),
    ("volt_dev_jobs", "dispatch_count", "INTEGER DEFAULT 0"),
    ("volt_dev_jobs", "deploy_checked_at", "TIMESTAMP"),
    ("volt_dev_tokens", "kind", "VARCHAR DEFAULT 'key'"),
    ("volt_dev_tokens", "client_id", "VARCHAR"),
    ("volt_dev_tokens", "expires_at", "TIMESTAMP"),
    ("volt_dev_tokens", "refresh_hash", "VARCHAR"),
    ("volt_dev_tokens", "refresh_expires_at", "TIMESTAMP"),
    ("volt_dev_jobs", "blocked_reason", "TEXT"),
    ("volt_leads", "state", "VARCHAR(2)"),
    ("volt_leads", "income_range", "VARCHAR"),
    ("volt_leads", "contact_preference", "VARCHAR"),
    ("volt_leads", "best_time", "VARCHAR"),
    ("volt_leads", "channel", "VARCHAR"),
    ("volt_leads", "utm_source", "VARCHAR"),
    ("volt_leads", "utm_medium", "VARCHAR"),
    ("volt_leads", "utm_campaign", "VARCHAR"),
    ("volt_leads", "utm_content", "VARCHAR"),
    ("volt_leads", "utm_term", "VARCHAR"),
    ("volt_leads", "referrer_host", "VARCHAR"),
    ("volt_leads", "landing_path", "VARCHAR"),
    ("volt_leads", "appointment_at", "TIMESTAMP"),
    ("volt_leads", "enrolled_at", "TIMESTAMP"),
    ("volt_leads", "last_contact_at", "TIMESTAMP"),
    # Consumer Leads workspace (2026-11-14, #571): test partition, follow-ups,
    # lead sources, and manager/agent roles on grants. Additive only.
    ("volt_leads", "is_test", "BOOLEAN DEFAULT FALSE"),
    ("volt_leads", "next_follow_up_at", "TIMESTAMP"),
    ("volt_leads", "source_id", "VARCHAR"),
    ("volt_lead_grants", "role", "VARCHAR DEFAULT 'manager'"),
    # #619 Consumer Leads launch safeguards (additive, nullable)
    ("volt_lead_settings", "collector_name", "VARCHAR"),
    ("volt_lead_settings", "collector_address", "TEXT"),
    ("volt_lead_settings", "privacy_email", "VARCHAR"),
    ("volt_lead_settings", "privacy_phone", "VARCHAR"),
    ("volt_lead_settings", "collector_updated_by", "VARCHAR"),
    ("volt_lead_settings", "collector_updated_at", "TIMESTAMP"),
    ("volt_leads", "automated_contact_consent", "BOOLEAN"),
    ("volt_leads", "contact_opt_out_at", "TIMESTAMP"),
    ("volt_lead_grants", "license_npn", "VARCHAR"),
    ("volt_lead_grants", "licensed_states", "VARCHAR"),
    ("volt_lead_grants", "license_verified_by", "VARCHAR"),
    ("volt_lead_grants", "license_verified_at", "TIMESTAMP"),
    ("volt_dev_oauth_grants", "resource", "VARCHAR"),
    ("inbound_mailboxes", "purpose", "VARCHAR"),
    ("oauth_auth_transactions", "target_organization_id", "VARCHAR"),
    # EvoSys Business Development (PR #663): how a contact was met, kept on the
    # existing sales record so nothing is copied elsewhere.
    ("opportunities", "contact_role", "VARCHAR"),
    ("opportunities", "source_detail", "VARCHAR"),
    ("opportunities", "met_on", "DATE"),
    ("opportunities", "preferred_contact", "VARCHAR"),
    ("opportunities", "intro_note", "TEXT"),
    # Picked campaigns and held contacts (tables are new in this PR; these are
    # here so a database that already has them gets the columns too).
    ("evosys_campaigns", "kind", "VARCHAR(20) DEFAULT 'group' NOT NULL"),
    ("evosys_campaigns", "context", "VARCHAR(200)"),
    ("evosys_campaigns", "tone", "VARCHAR(20)"),
    ("evosys_campaigns", "archived_at", "TIMESTAMP"),
    ("evosys_outreach_states", "held_reason", "VARCHAR(60)"),
    # Dec 5 - BookIT production approval
    ("bookit_sales", "approval_status", "VARCHAR"),
    ("bookit_sales", "approved_by", "VARCHAR"),
    ("bookit_sales", "approved_at", "TIMESTAMP"),
    ("bookit_sales", "approval_note", "TEXT"),
    # Dec 5 - outcome-specific update fields
    ("bookit_dispositions", "noshow_reason", "VARCHAR"),
    ("bookit_dispositions", "contact_attempt", "VARCHAR"),
    ("bookit_dispositions", "cancel_reason", "VARCHAR"),
    ("bookit_dispositions", "further_follow_up", "BOOLEAN"),
    ("bookit_dispositions", "change_reason", "VARCHAR"),
    ("bookit_dispositions", "next_action", "VARCHAR"),
    # Dec 6 case file - paperwork evidence and mailing fulfillment
    ("bookit_paperwork", "pta_scope", "VARCHAR"),
    ("bookit_paperwork", "pta_verified_by", "VARCHAR"),
    ("bookit_paperwork", "pta_verified_on", "DATE"),
    ("bookit_paperwork", "ppg_channel", "VARCHAR"),
    ("bookit_paperwork", "ppg_recipient", "VARCHAR"),
    ("bookit_paperwork", "ppg_by", "VARCHAR"),
    ("bookit_paperwork", "mail_status", "VARCHAR"),
    ("bookit_paperwork", "mail_address", "VARCHAR"),
    ("bookit_paperwork", "mail_recipient", "VARCHAR"),
    ("bookit_paperwork", "mail_requested_at", "TIMESTAMP"),
    ("bookit_paperwork", "mail_requested_by", "VARCHAR"),
    ("bookit_paperwork", "mail_done_at", "TIMESTAMP"),
    ("bookit_paperwork", "mail_done_by", "VARCHAR"),
    ("bookit_paperwork", "mail_note", "VARCHAR"),
    # Dec 6 timestamps revision - the shared BookIT audit trail
    ("bookit_audit", "lead_id", "VARCHAR"),
    ("bookit_audit", "source", "VARCHAR"),
    ("bookit_audit", "outcome", "VARCHAR"),
]

# New whole tables to create — uses CREATE TABLE IF NOT EXISTS so safe on every boot.
TABLES_TO_CREATE = [
    # crm_contacts IS NOT HERE ANY MORE, AND THAT IS THE POINT.
    #
    # It was created BOTH here and by the ORM (models.CRMContact, tablename
    # "crm_contacts"). Two mechanisms owning one table is how a schema drifts:
    # whichever runs first wins, the other logs a skipped statement forever, and
    # a column added to the model silently never reaches the hand-written copy.
    # This statement was also invalid on SQLite (NOW()), so every local boot
    # printed a failure for a table that had already been created correctly.
    #
    # The ORM owns it. One owner per table.
    """
    CREATE TABLE IF NOT EXISTS crm_contact_notes (
        id VARCHAR PRIMARY KEY,
        contact_id VARCHAR NOT NULL REFERENCES crm_contacts(id) ON DELETE CASCADE,
        created_by_id VARCHAR REFERENCES users(id),
        content TEXT NOT NULL,
        created_at TIMESTAMP DEFAULT NOW()
    )
    """,
    # ── Executive Workspace deal-room tables (2026-09-08) ─────────────────────
    """
    CREATE TABLE IF NOT EXISTS exec_workspace_items (
        id VARCHAR PRIMARY KEY,
        organization_id VARCHAR NOT NULL REFERENCES organizations(id),
        platform_id VARCHAR NOT NULL REFERENCES platforms(id),
        title VARCHAR NOT NULL,
        status VARCHAR NOT NULL DEFAULT 'Draft',
        working_notes TEXT,
        created_by VARCHAR REFERENCES users(id),
        updated_by VARCHAR REFERENCES users(id),
        created_at TIMESTAMP DEFAULT NOW(),
        updated_at TIMESTAMP DEFAULT NOW()
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS exec_workspace_files (
        id VARCHAR PRIMARY KEY,
        item_id VARCHAR NOT NULL REFERENCES exec_workspace_items(id) ON DELETE CASCADE,
        organization_id VARCHAR NOT NULL REFERENCES organizations(id),
        platform_id VARCHAR NOT NULL REFERENCES platforms(id),
        filename VARCHAR NOT NULL,
        content_type VARCHAR NOT NULL DEFAULT 'application/octet-stream',
        file_size INTEGER NOT NULL DEFAULT 0,
        file_data BYTEA NOT NULL,
        is_current BOOLEAN NOT NULL DEFAULT TRUE,
        replaces_file_id VARCHAR REFERENCES exec_workspace_files(id),
        uploaded_by VARCHAR REFERENCES users(id),
        uploaded_at TIMESTAMP DEFAULT NOW()
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS exec_workspace_versions (
        id VARCHAR PRIMARY KEY,
        item_id VARCHAR NOT NULL REFERENCES exec_workspace_items(id) ON DELETE CASCADE,
        organization_id VARCHAR NOT NULL REFERENCES organizations(id),
        platform_id VARCHAR NOT NULL REFERENCES platforms(id),
        snapshot_title VARCHAR,
        snapshot_notes TEXT,
        snapshot_status VARCHAR,
        trigger VARCHAR NOT NULL DEFAULT 'patch',
        saved_by VARCHAR REFERENCES users(id),
        saved_at TIMESTAMP DEFAULT NOW()
    )
    """,
]

# (postgres enum type name, value to add) - SQLAlchemy's SAEnum writes
# the Python enum MEMBER NAME (e.g. "ADVISOR_FLAGGED"), not member.value
# (e.g. "advisor_flagged") - see the casing-bug history in
# migrate_add_advisor_flagged_enum_value.py for exactly how this went
# wrong once already. Always use the uppercase member NAME here.
ENUM_VALUES_TO_ADD = [
    ("suppressionsource", "ADVISOR_FLAGGED"),
    # A voice opt-out lands in the SAME suppression table as an SMS STOP; only
    # the provenance differs. Postgres needs the enum value to exist before a
    # row can carry it, so this must be here rather than implied by the model.
    ("suppressionsource", "VOICE_OPT_OUT"),
    # Twilio 30005 "number does not exist" -> do-not-contact for now (Dec 7 2026).
    ("suppressionsource", "NUMBER_NOT_FOUND"),
    ("notificationtype", "REPLY_RECEIVED"),
    ("notificationtype", "WHOLESALE_INQUIRY"),
    ("notificationtype", "DEMO_REQUEST"),
    ("notificationtype", "WHOLESALE_OFFER"),
    ("notificationtype", "WHOLESALE_APPOINTMENT"),
    ("notificationtype", "DEAL_ROOM"),
    ("notificationtype", "CLIENT_GROWTH"),
]


# Real, one-time column-type-change migrations - columns that changed
# from a hard database enum to a plain string when the per-organization
# tier/track configuration system (TierDefinition) replaced the old
# hardcoded LeadTier/MessageTrack Python enums. Each entry is
# (table, column, postgres_enum_type_name).
#
# CRITICAL, documented standing rule for this codebase: SQLAlchemy's
# SAEnum writes the Python enum member NAME (uppercase, e.g.
# "PRE_NEED") into Postgres, not .value (lowercase "pre_need"). A naive
# `ALTER COLUMN ... TYPE VARCHAR USING column::text` cast would
# therefore convert every existing lead's tier to its UPPERCASE name -
# which would then silently fail to match any TierDefinition.tier_key
# (all lowercase, e.g. "pre_need"), since nothing would ever look
# correct again despite the migration "succeeding." The LOWER() call
# below is what actually prevents that corruption.
ENUM_COLUMNS_TO_CONVERT_TO_STRING = [
    ("leads", "tier", "leadtier"),
    ("leads", "message_track", "messagetrack"),
    ("campaigns", "message_track", "messagetrack"),
    ("message_templates", "message_track", "messagetrack"),
]


# Indexes to create — each is a full CREATE INDEX IF NOT EXISTS statement.
# Safe to run on every boot; Postgres and SQLite both support IF NOT EXISTS.
# These cover the most expensive missing indexes: the activity feed does full
# table scans on messages and email_messages (potentially millions of rows)
# because neither table had any indexes on lead_id, sent_at, or sender_id.
INDEXES_TO_CREATE = [
    # #470 Stage B: imported Sales prospects are matched by source record id
    "CREATE INDEX IF NOT EXISTS ix_opportunities_source_record_id ON opportunities(source_record_id)",
    "CREATE INDEX IF NOT EXISTS ix_opportunities_import_batch_id ON opportunities(import_batch_id)",
    # One Reply per inbound email per lead, whichever reader or run saw it.
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_replies_lead_source_message ON replies(lead_id, source_message_id) WHERE source_message_id IS NOT NULL",
    # One stored reply per Twilio MessageSid, on every instance (2026-10-02).
    # If historical duplicates exist this statement fails and is logged; the
    # webhook's read-check still stops later retries.
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_replies_twilio_sid ON replies(twilio_sid) WHERE twilio_sid IS NOT NULL",
    # ── perf (2026-10-01): hot filter columns with no index ─────────────
    "CREATE INDEX IF NOT EXISTS ix_pipeline_conversations_lead_id ON pipeline_conversations(lead_id)",
    "CREATE UNIQUE INDEX IF NOT EXISTS ux_email_messages_idempotency_key ON email_messages(idempotency_key) WHERE idempotency_key IS NOT NULL",
    "CREATE INDEX IF NOT EXISTS ix_pipeline_conversations_org_stage ON pipeline_conversations(organization_id, stage)",
    "CREATE INDEX IF NOT EXISTS ix_leads_org_created ON leads(organization_id, created_at)",
    "CREATE INDEX IF NOT EXISTS ix_leads_org_tier ON leads(organization_id, tier)",
    # Universal intake: category drill-down and the lead provenance links.
    "CREATE INDEX IF NOT EXISTS ix_isr_batch_intake ON import_staged_rows(batch_id, intake_status)",
    # Self-FK lookup on every staged-row delete (re-analysis of a large batch).
    "CREATE INDEX IF NOT EXISTS ix_isr_duplicate_of ON import_staged_rows(duplicate_of_staged_row_id)",
    "CREATE INDEX IF NOT EXISTS ix_leads_org_contact_id ON leads(org_contact_id)",
    "CREATE INDEX IF NOT EXISTS ix_leads_import_batch_id ON leads(import_batch_id)",
    # Workspace contacts list (GET /intake/contacts): name sort and the
    # default newest-first page. Organization first, like every org_contacts index.
    "CREATE INDEX IF NOT EXISTS ix_org_contacts_org_name ON org_contacts(organization_id, last_name, first_name)",
    "CREATE INDEX IF NOT EXISTS ix_org_contacts_org_created ON org_contacts(organization_id, created_at)",
    # ONE LEAD PER ORG CONTACT. Backstops the conditional-UPDATE claim in
    # intake.promote against a concurrent import activation. Partial, so the
    # many leads with no org contact never collide. If production already holds
    # duplicates, creation fails with IntegrityError, is logged and skipped
    # (see the loop below) and the application-level guards still apply.
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_leads_org_contact ON leads(organization_id, org_contact_id) WHERE org_contact_id IS NOT NULL",
    # The webhook lookup key. Every Retell event resolves through this column,
    # several times per call, so it is indexed rather than scanned.
    "CREATE INDEX IF NOT EXISTS ix_voice_calls_provider_call_id ON voice_calls(provider_call_id)",
    "CREATE INDEX IF NOT EXISTS ix_voice_calls_campaign_id      ON voice_calls(campaign_id)",
    "CREATE INDEX IF NOT EXISTS ix_voice_calls_booking_link_id  ON voice_calls(booking_link_id)",
    # One organization per public seller-intake key. NULLs do not collide.
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_wholesale_settings_intake_key ON wholesale_settings(public_intake_key)",
    "CREATE INDEX IF NOT EXISTS ix_evosense_properties_archived ON evosense_properties(organization_id, archived_at)",
    # the opportunity view: ranked lists sort by these; the backfill finds stale rows by the last
    "CREATE INDEX IF NOT EXISTS ix_es_prop_org_priority ON evosense_properties(organization_id, priority_score)",
    "CREATE INDEX IF NOT EXISTS ix_es_prop_org_urgency ON evosense_properties(organization_id, urgency_score)",
    "CREATE INDEX IF NOT EXISTS ix_es_prop_org_workrank ON evosense_properties(organization_id, work_priority_rank)",
    "CREATE INDEX IF NOT EXISTS ix_es_prop_opportunity_at ON evosense_properties(opportunity_at)",
    "CREATE INDEX IF NOT EXISTS ix_es_prop_org_category ON evosense_properties(organization_id, property_category)",
    # DATA DEPTH: EvoSense properties read their sold comps by this pair.
    "CREATE INDEX IF NOT EXISTS ix_wscomp_org_esprop ON wholesale_comps(organization_id, evosense_property_id)",
    "CREATE INDEX IF NOT EXISTS ix_wsbuyer_org_contact ON wholesale_buyers(organization_id, org_contact_id)",
    "CREATE INDEX IF NOT EXISTS ix_messages_lead_id      ON messages(lead_id)",
    "CREATE INDEX IF NOT EXISTS ix_messages_sent_at      ON messages(sent_at)",
    "CREATE INDEX IF NOT EXISTS ix_messages_sender_id    ON messages(sender_id)",
    "CREATE INDEX IF NOT EXISTS ix_email_messages_lead_id   ON email_messages(lead_id)",
    # Reporting reads these by source over a date range ("what did the cadence
    # send today"), so the index leads with the filtered column.
    # CADENCE PER-STEP HISTORY. The table is new, so create_all() makes it on
    # the next deploy - but create_all() never adds an index to a table that
    # already exists, so these ship here from day one rather than after the
    # first production row makes it impossible.
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_cadence_touch_attempt ON cadence_touch_logs(cadence_state_id, touch_number, attempt_seq)",
    # ONE REPLY, ONE ALERT (Oct 19): one claim per page key, channel and
    # recipient. Existing rows have no key and are unaffected.
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_program_alerts_dedupe ON program_alerts(dedupe_key, channel, recipient) WHERE dedupe_key IS NOT NULL",
    "CREATE INDEX IF NOT EXISTS ix_program_alerts_lead_created ON program_alerts(lead_id, created_at)",
    # PIPELINE HEALTH (Phase Nine): per-tenant time-window reads.
    "CREATE INDEX IF NOT EXISTS ix_program_alerts_org_created ON program_alerts(organization_id, created_at)",
    "CREATE INDEX IF NOT EXISTS ix_program_conv_turns_org_created ON program_conversation_turns(organization_id, created_at)",
    "CREATE INDEX IF NOT EXISTS ix_program_responses_org_received ON program_responses(organization_id, received_at)",
    "CREATE INDEX IF NOT EXISTS ix_cadence_touch_lead ON cadence_touch_logs(lead_id, touch_number)",
    "CREATE INDEX IF NOT EXISTS ix_cadence_touch_outcome ON cadence_touch_logs(organization_id, outcome, attempted_at)",
    # Unique per BRAND, not globally: two brands may each have a prospect
    # called Countryside. NULL slugs do not collide under a unique index on
    # Postgres or SQLite, so existing rows are unaffected.
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_demo_site_brand_slug ON demo_sites(brand_sales_org_id, slug)",
    "CREATE INDEX IF NOT EXISTS ix_demo_sites_slug ON demo_sites(slug)",
    "CREATE INDEX IF NOT EXISTS ix_messages_send_source ON messages(send_source, sent_at)",
    "CREATE INDEX IF NOT EXISTS ix_email_messages_send_source ON email_messages(send_source, sent_at)",
    "CREATE INDEX IF NOT EXISTS ix_email_messages_sent_at   ON email_messages(sent_at)",
    "CREATE INDEX IF NOT EXISTS ix_email_messages_sender_id ON email_messages(sender_id)",
    "CREATE INDEX IF NOT EXISTS ix_replies_lead_id       ON replies(lead_id)",
    "CREATE INDEX IF NOT EXISTS ix_replies_received_at   ON replies(received_at)",
    # booking_links — looked up by lead (the token is already UNIQUE, so indexed).
    # The table has no organization_id or slug column (the org is reached
    # through lead_id), so the two indexes that named them failed on every
    # boot with "column does not exist"; removed rather than left to log.
    "CREATE INDEX IF NOT EXISTS ix_booking_links_lead_id       ON booking_links(lead_id)",
    # audit_log_entries — heavily filtered by org, action, actor, and time
    "CREATE INDEX IF NOT EXISTS ix_audit_log_org_created ON audit_log_entries(organization_id, created_at DESC)",
    "CREATE INDEX IF NOT EXISTS ix_audit_log_actor       ON audit_log_entries(actor_user_id)",
    "CREATE INDEX IF NOT EXISTS ix_audit_log_action      ON audit_log_entries(action)",
    # suppression_entries — looked up by org and by phone for every outbound send
    "CREATE INDEX IF NOT EXISTS ix_suppression_org_phone ON suppression_entries(organization_id, phone)",

    # ── Performance hardening: verified missing, not guessed ────────────────
    # Each of these was checked against the model definitions first; none of
    # them already existed under another name.
    #
    # users.organization_id had NO index at all, which is the single worst gap
    # in the schema. Every tenant user list, every advisor cohort, every
    # customer user count and every invite check filters on it, and on Postgres
    # each one was a sequential scan of the whole users table.
    # Rolling reports up by import list is how an operator keeps several
    # client businesses apart inside one tenant; without this the group-by
    # scans every lead in the org.
    "CREATE INDEX IF NOT EXISTS ix_leads_org_import_list ON leads(organization_id, import_list_name)",
    "CREATE INDEX IF NOT EXISTS ix_users_organization_id ON users(organization_id)",
    # ...and the same filter almost always carries a role or is_active
    # predicate alongside it.
    "CREATE INDEX IF NOT EXISTS ix_users_org_role   ON users(organization_id, role)",
    "CREATE INDEX IF NOT EXISTS ix_users_org_active ON users(organization_id, is_active)",

    # leads already has ix_leads_org_advisor(organization_id, assigned_to_id),
    # but a composite index cannot serve a query that does not filter on its
    # LEADING column - and the master dashboard counts leads by advisor with no
    # organisation predicate at all. That query could not use the composite one.
    "CREATE INDEX IF NOT EXISTS ix_leads_assigned_to_id ON leads(assigned_to_id)",

    # implementations.owner_user_id is indexed; sold_by_user_id is not, and the
    # rep's own /sales/implementations view filters on exactly that column.
    "CREATE INDEX IF NOT EXISTS ix_impl_sold_by_user_id ON implementations(sold_by_user_id)",

    # THE MASTER LEAD DATABASE. Both tables were created by create_all() on the
    # Stage 1 deploy, so they EXIST in production now and create_all() will
    # never add an index to them. These serve the God browser's filters and
    # the detail view's lineage lookup:
    #   - first/last seen: the date-range filters and the default sort
    #   - lead_id alone: the join from an occurrence back to its tenant lead
    #     for contactability. The unique (organization_id, lead_id) constraint
    #     leads on organization, so it cannot serve a lookup by lead_id alone.
    #   - needs_review: the conflict-review surface
    "CREATE INDEX IF NOT EXISTS ix_lead_occurrence_first_seen ON lead_occurrences(first_seen_at)",
    "CREATE INDEX IF NOT EXISTS ix_lead_occurrence_last_seen  ON lead_occurrences(last_seen_at)",
    "CREATE INDEX IF NOT EXISTS ix_lead_occurrence_lead_id    ON lead_occurrences(lead_id)",
    "CREATE INDEX IF NOT EXISTS ix_lead_occurrence_source     ON lead_occurrences(source)",
    "CREATE INDEX IF NOT EXISTS ix_lead_occurrence_synthetic  ON lead_occurrences(is_synthetic)",
    "CREATE INDEX IF NOT EXISTS ix_master_contacts_review     ON master_contacts(needs_review)",
    "CREATE INDEX IF NOT EXISTS ix_master_contacts_last_seen  ON master_contacts(last_seen_at)",
    "CREATE INDEX IF NOT EXISTS ix_master_contacts_occurrences ON master_contacts(occurrence_count)",

    # ── INBOUND DISCOVERY / DEMO BOOKING (2026-09-17) ──────────────────────
    # Separate block, same reason as the column block above.
    #
    # THE FIRST TWO ARE NOT PERFORMANCE INDEXES. They are the correctness
    # guarantee for two different retry problems, and both have to be UNIQUE
    # rather than checked in Python:
    #
    #   booking_code       - a second seat must not be able to hold a link that
    #                        already resolves to somebody else.
    #   idempotency key    - two simultaneous submissions of the same web form
    #                        both read "no existing booking" before either
    #                        commits. The unique index is what makes the second
    #                        INSERT fail so the handler can return the first
    #                        one's result instead of booking twice.
    #
    # Both are partial (WHERE ... IS NOT NULL) because the columns are NULL on
    # every existing row, and a plain UNIQUE index would treat those NULLs
    # correctly on Postgres but the intent is clearer said out loud.
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_memberships_booking_code "
    "ON memberships(booking_code) WHERE booking_code IS NOT NULL",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_sales_appt_idempotency "
    "ON sales_appointments(brand_sales_org_id, booking_idempotency_key) "
    "WHERE booking_idempotency_key IS NOT NULL",

    # The scheduler's own query: "which reminders are owed right now".
    "CREATE INDEX IF NOT EXISTS ix_sales_appt_reminder_due "
    "ON sales_appointment_reminders(status, scheduled_for)",
    # Reporting on where bookings come from, and the public booking flow's own
    # lookup of a brand's bookable meeting types.
    "CREATE INDEX IF NOT EXISTS ix_sales_appt_booking_source "
    "ON sales_appointments(brand_sales_org_id, booking_source)",

    # ── FOREIGN KEYS INTO leads (overnight audit #650, 2026-11-15) ─────────
    # Deleting a lead makes Postgres look up every row that points at it. With
    # no index on the pointing column that is a full scan of the child table
    # per deleted lead. The Restland clear deleted 10,576 leads in one
    # statement: 1,173 s, and while it held the database every program screen
    # and sign-in returned 500 for ~5 minutes (19:29-19:34 CT). Same cause and
    # cure as ix_isr_duplicate_of above. Every lead FK found unindexed in
    # production; each table is small (largest 14 MB), so building them is
    # sub-second. A table that does not exist yet is skipped by the loop.
    "CREATE INDEX IF NOT EXISTS ix_leads_duplicate_of_lead_id ON leads(duplicate_of_lead_id)",
    "CREATE INDEX IF NOT EXISTS ix_program_source_records_lead_id ON program_source_records(lead_id)",
    "CREATE INDEX IF NOT EXISTS ix_contact_registry_first_seen_lead_id ON contact_registry(first_seen_lead_id)",
    "CREATE INDEX IF NOT EXISTS ix_sms_consent_records_lead_id ON sms_consent_records(lead_id)",
    "CREATE INDEX IF NOT EXISTS ix_notifications_lead_id ON notifications(lead_id)",
    "CREATE INDEX IF NOT EXISTS ix_lead_outcomes_lead_id ON lead_outcomes(lead_id)",
    "CREATE INDEX IF NOT EXISTS ix_conversation_states_lead_id ON conversation_states(lead_id)",
    "CREATE INDEX IF NOT EXISTS ix_wholesale_deals_seller_lead_id ON wholesale_deals(seller_lead_id)",
    "CREATE INDEX IF NOT EXISTS ix_wholesale_seller_profiles_lead_id ON wholesale_seller_profiles(lead_id)",
    "CREATE INDEX IF NOT EXISTS ix_wholesale_field_appointments_lead_id ON wholesale_field_appointments(lead_id)",
    "CREATE INDEX IF NOT EXISTS ix_wholesale_enrichment_requests_lead_id ON wholesale_enrichment_requests(lead_id)",
    "CREATE INDEX IF NOT EXISTS ix_wholesale_seller_callbacks_lead_id ON wholesale_seller_callbacks(lead_id)",
    "CREATE INDEX IF NOT EXISTS ix_wholesale_conversation_controls_lead_id ON wholesale_conversation_controls(lead_id)",
    "CREATE INDEX IF NOT EXISTS ix_wholesale_temperature_overrides_lead_id ON wholesale_temperature_overrides(lead_id)",
    "CREATE INDEX IF NOT EXISTS ix_jewelry_ai_exchanges_lead_id ON jewelry_ai_exchanges(lead_id)",
    "CREATE INDEX IF NOT EXISTS ix_program_lead_files_lead_id ON program_lead_files(lead_id)",
    "CREATE INDEX IF NOT EXISTS ix_auto_send_candidates_lead_id ON auto_send_candidates(lead_id)",
    "CREATE INDEX IF NOT EXISTS ix_auto_send_queue_lead_id ON auto_send_queue(lead_id)",
    "CREATE INDEX IF NOT EXISTS ix_auto_sent_log_lead_id ON auto_sent_log(lead_id)",
    "CREATE INDEX IF NOT EXISTS ix_lead_referrals_source_lead_id ON lead_referrals(source_lead_id)",
    "CREATE INDEX IF NOT EXISTS ix_lead_referrals_referred_lead_id ON lead_referrals(referred_lead_id)",
]


# Columns whose NOT NULL constraint must be RELAXED.
#
# COLUMNS_TO_ADD can only add; it cannot change an existing column. Dropping a
# NOT NULL is backward-safe in exactly one direction: every existing row already
# satisfies the looser rule, and code that always supplied a value keeps working.
# It is NOT reversible without first proving no NULLs exist, so only relax a
# constraint the data model genuinely no longer requires.
#
# Postgres only. SQLite cannot drop NOT NULL without rebuilding the table, and
# does not need to — local/test databases are built fresh from the models by
# create_all(), which already reflects nullable=True.
NULLABILITY_TO_RELAX = [
    # Brand-sales staff and some global/god users have no customer tenant at all.
    # See User.organization_id and claude/SALES_WORKSPACE_ARCHITECTURE.md.
    ("users", "organization_id"),
    # A CUSTOMER WHO DID NOT COME FROM A DEAL STILL HAS A LAUNCH.
    # This column being NOT NULL meant the only way to hold a launch record was
    # to have been converted from a Won opportunity, so every operator-created
    # and every migrated customer was permanently invisible to the Launch
    # Engine — not listed, not onboardable, not previewable. The alternative to
    # relaxing it is inventing an opportunity to satisfy the key, which puts a
    # fake sale in the pipeline and in the Won metrics. See the Implementation
    # docstring. Uniqueness is unaffected: SQL unique indexes permit many NULLs.
    ("implementations", "opportunity_id"),
    # Custom-deal pricing. Pricing is negotiated on the DEAL, frequently before
    # any proposal document exists - a rep agrees a rate on a call and the
    # paperwork follows. Requiring a proposal to ask a question about a price
    # would have forced a placeholder document into existence, and a proposal
    # that exists only to satisfy a foreign key is one somebody eventually sends
    # by accident. `opportunity_id` stays NOT NULL and remains what every
    # request is actually about.
    ("pricing_approval_requests", "proposal_id"),
    # Same change, same reason: a custom-deal request is three negotiated
    # figures approved together, not one signed adjustment. Forcing a zero here
    # would put a meaningless "$0 adjustment" on the manager's queue next to
    # the real ask.
    ("pricing_approval_requests", "requested_adjustment"),
    # Checkpoint 4. A SALES proposal belongs to a brand_sales_org and an
    # opportunity, not to a customer tenant — the customer organization does not
    # exist until the deal is Won. Existing customer-portal proposals keep their
    # organization_id and are unaffected; this only permits the NULL that a
    # pre-sale proposal requires.
    ("proposals", "organization_id"),
    # Same reason, one table down: a file on a sales proposal has no customer
    # tenant either. Missing this relax means every upload fails on production
    # Postgres with a NOT NULL violation while passing on a fresh SQLite.
    ("proposal_files", "organization_id"),
    # BRAND-SCOPED CAPABILITY GRANTS. A grant over a brand sales organization
    # has no customer tenant to point at — the same shape as the sales proposal
    # above, and the same shape as the AuditLogEntry relax that made
    # control-plane actions auditable at all.
    #
    # THE NULL MEANS "NOT A CUSTOMER-ORG GRANT", NOT "EVERY ORGANIZATION".
    # Authority is the (scope_type, scope_id) pair; nothing anywhere reads a
    # NULL organization_id as permission over anything.
    ("user_capability_grants", "organization_id"),
    # Tenant-side Retell bridge. This column shipped NOT NULL, when a
    # credential could only ever be brand-scoped. A tenant key sets
    # `organization_id` instead and leaves this NULL; without the relax, every
    # tenant key insert fails on production Postgres with a NOT NULL violation
    # while passing on a fresh SQLite. `scope_kind()` is what keeps "both NULL"
    # from becoming a legal state.
    ("integration_credentials", "brand_sales_org_id"),
    # Checkpoint 6. This column shipped NOT NULL when every audited action
    # happened inside a customer tenant. A god_admin and a brand-sales user
    # both have users.organization_id = NULL by design, so provisioning a
    # customer, reassigning a brand manager or marking an implementation Live
    # could not be audited at all — the INSERT would violate NOT NULL. Every
    # existing caller still passes a tenant id; this only permits the rows that
    # previously could not exist.
    ("audit_log_entries", "organization_id"),
    # A comp may support an EvoSense property before there is a deal
    # (arv_engine / comp evidence). Promotion re-points it at the deal.
    ("wholesale_comps", "deal_id"),
    # LEGACY import_batches SHAPE. Production's import_batches was first created
    # by the historical-source-records model (f7a6b50), whose `kind` column was
    # NOT NULL with only a Python-side default. That model was replaced by the
    # Lead Import Intelligence / Universal Intake ImportBatch, which has no
    # `kind`, so every new batch INSERT on production failed with a NOT NULL
    # violation (found via the /sell fail-safe event after fcc335a). Nothing
    # reads import_batches.kind any more; existing rows keep their value.
    ("import_batches", "kind"),
]


# Postgres-only DDL that cannot be expressed portably in the models.
#
# Each entry is (label, sql). Run in order, each in its own transaction, each
# failure logged and skipped — exactly like every other list in this file. All
# of these must be idempotent on their own terms.
#
# THE DOUBLE-BOOKING CONSTRAINT
# -----------------------------
# Two people must not be able to book Michael for overlapping meetings. The
# service layer checks for a conflict inside the booking transaction, which
# catches every ordinary case and works on SQLite too — but two concurrent
# requests can both pass that check before either commits. Only the database
# can settle that race.
#
# `busy_start_at`/`busy_end_at` on a participant row are the meeting window
# already expanded by that person's buffers, so the range here is exactly the
# time they are unavailable. `is_blocking` is false for cancelled meetings, so
# cancelling frees the slot without deleting history.
#
# Requires btree_gist (for the `user_id WITH =` half). If the extension cannot
# be created — a managed Postgres that forbids it — the constraint is skipped
# and the in-transaction check remains the protection. That is a real
# degradation, so it is logged loudly rather than passing silently.
POSTGRES_ONLY_DDL = [
    ("btree_gist extension",
     "CREATE EXTENSION IF NOT EXISTS btree_gist"),
    ("no-overlap constraint on sales_appointment_participants", """
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_constraint
                WHERE conname = 'sales_participant_no_overlap'
            ) THEN
                ALTER TABLE sales_appointment_participants
                    ADD CONSTRAINT sales_participant_no_overlap
                    EXCLUDE USING gist (
                        user_id WITH =,
                        tsrange(busy_start_at, busy_end_at, '[)') WITH &&
                    ) WHERE (is_blocking);
            END IF;
        END $$;
    """),
]


def run_auto_migrations(engine) -> None:
    """
    Called once from main.py's startup handler, right after
    Base.metadata.create_all(). Safe to call on every single boot -
    every statement is a no-op if already applied.
    """
    is_sqlite = str(engine.url).startswith("sqlite")
    _started = _time.monotonic()

    with engine.connect() as conn:
        # Create any new whole tables first (before column adds, since COLUMNS_TO_ADD
        # may reference columns in these new tables).
        for create_sql in TABLES_TO_CREATE:
            try:
                conn.execute(text(create_sql))
                conn.commit()
            except (OperationalError, ProgrammingError) as e:
                conn.rollback()
                print(f"[auto_migrate] Table create skipped: {e}")

        # ══ ONE TRANSACTION PER COLUMN, AND A LOCK TIMEOUT ═══════════════
        #
        # THE OUTAGE THIS PREVENTS, which actually happened. A deploy adding
        # nine columns to `implementations` hung at "Waiting for application
        # startup" for fifteen minutes, never bound a port, and Render timed
        # the deploy out and tore down the old instance. The API was down.
        #
        # ADD COLUMN needs an ACCESS EXCLUSIVE lock, which conflicts with the
        # ACCESS SHARE every ordinary SELECT holds. During a deploy the OLD
        # instance is still serving traffic by design, so the lock request
        # queues — and with no timeout it queues FOREVER. Worse, running the
        # whole list in one transaction meant every lock already taken was
        # held while waiting for the next, so one contended table blocked the
        # boot and locked the tables ahead of it.
        #
        # Three changes, all about failing fast rather than hanging:
        #
        #   lock_timeout — an ALTER that cannot get its lock in five seconds
        #   raises instead of waiting. Booting without a column is recoverable;
        #   a service that never starts is not.
        #
        #   commit per statement — locks are released as soon as each column
        #   lands, so a contended table cannot hold anything else hostage,
        #   and a failure cannot poison the transaction for the columns after
        #   it.
        #
        #   a short bounded retry — contention during a deploy is usually the
        #   OLD instance finishing a request, which takes moments. Three tries
        #   over ~7 seconds converts almost every real-world collision into a
        #   success, while still being bounded by construction.
        #
        # WHAT IS DELIBERATELY NOT DONE: waiting longer. A column that arrives
        # one deploy later is a far smaller problem than a platform that is
        # down, and the verification pass below makes the shortfall loud rather
        # than silent.
        #
        # SQLite has no lock_timeout and no concurrent deploy; it is skipped.
        skipped = []
        for table, column, definition in COLUMNS_TO_ADD:
            last_error = None
            for attempt in range(_COLUMN_ADD_ATTEMPTS):
                try:
                    if is_sqlite:
                        # SQLite doesn't support "IF NOT EXISTS" on ADD COLUMN -
                        # check first, then add only if genuinely missing.
                        existing_cols = {row[1] for row in conn.execute(text(f"PRAGMA table_info({table})")).fetchall()}
                        if column not in existing_cols:
                            conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {definition}"))
                    else:
                        # LOCAL, so it applies to this statement's transaction
                        # only and never leaks into the pooled connection's later
                        # use by request handlers.
                        conn.execute(text("SET LOCAL lock_timeout = '5s'"))
                        conn.execute(text(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {definition};"))
                    conn.commit()
                    last_error = None
                    break
                except (OperationalError, ProgrammingError) as e:
                    # Logged, not raised - a single failed column-add (e.g.
                    # the table itself doesn't exist yet on a brand-new
                    # database, where create_all() just created it fresh
                    # with this column already included, or the lock was not
                    # available in time) should never crash the whole app on
                    # startup. Each statement is independent.
                    conn.rollback()
                    last_error = e
                    # Only contention is worth waiting on. Everything else is
                    # a permanent answer and is taken immediately — see
                    # `_is_lock_contention`.
                    if not _is_lock_contention(e):
                        break
                    if attempt + 1 < _COLUMN_ADD_ATTEMPTS:
                        _time.sleep(_COLUMN_ADD_RETRY_SECONDS)
            if last_error is not None:
                skipped.append((table, column, last_error))
                print(f"[auto_migrate] Skipped {table}.{column}: {last_error}")

        # ══ A SHORTFALL IS REPORTED, NOT SWALLOWED ═══════════════════════
        #
        # Skipping a column keeps the service up, which is the right trade —
        # but a column the ORM selects and the database does not have breaks
        # every query against that table. That has to be visible in the boot
        # log as a named, severe condition rather than inferred later from a
        # 500. Re-checked against the database rather than trusted from the
        # loop, because "the statement raised" and "the column is missing"
        # are not the same thing: a table that does not exist yet raises here
        # and is not a problem at all.
        missing_required: List[str] = []
        missing_optional: List[str] = []
        if skipped:
            # BOTH BACKENDS, DELIBERATELY. This check used to be Postgres-only,
            # which meant the one guard that decides whether the app may serve
            # was the one thing that could never be exercised outside
            # production. A safety net nobody can test is a safety net nobody
            # should trust.
            for table, column, _e in skipped:
                try:
                    if is_sqlite:
                        cols = conn.execute(
                            text("PRAGMA table_info(%s)" % table)).fetchall()
                        # AN ABSENT TABLE IS NOT AN ABSENT COLUMN, and PRAGMA
                        # does not distinguish them: it returns zero rows for
                        # both. Without this check every column of every table
                        # that does not exist yet — which on a fresh database
                        # is all of them — was reported as missing, and three
                        # of those tables are core, so a first boot would
                        # refuse to start. Caught by these tests, not by
                        # production, which is the point of testing the guard.
                        table_exists = bool(cols)
                        present = any(r[1] == column for r in cols)
                    else:
                        table_exists = bool(conn.execute(text(
                            "SELECT 1 FROM information_schema.tables "
                            "WHERE table_name = :t"), {"t": table}).scalar())
                        present = bool(conn.execute(text(
                            "SELECT 1 FROM information_schema.columns "
                            "WHERE table_name = :t AND column_name = :c"
                        ), {"t": table, "c": column}).scalar())
                    if table_exists and not present:
                        (missing_required if table in CORE_TABLES
                         else missing_optional).append("%s.%s" % (table, column))
                except (OperationalError, ProgrammingError):
                    # Could not ask. Not a missing column as far as anyone
                    # here can tell, and not worth refusing to start over.
                    conn.rollback()

            # ONE LINE PER FAILURE, NAMING THE STATEMENT AND WHY. The outage
            # was diagnosed from `pg_stat_activity`, not from these logs,
            # because these logs said nothing. Each line now carries the
            # table, the column and the lock condition — never the error's
            # full text, which can echo a connection string.
            for table, column, err in skipped:
                print("[auto_migrate] LOCK/ERROR on ALTER TABLE %s ADD COLUMN "
                      "%s — %s (contention=%s)"
                      % (table, column, _safe_error(err),
                         _is_lock_contention(err)))
            if missing_optional:
                print("[auto_migrate] !! DEGRADED - %d non-core column(s) still "
                      "missing: %s" % (len(missing_optional),
                                       ", ".join(missing_optional)))
                print("[auto_migrate] !! The service is STARTING ANYWAY. "
                      "Queries touching those columns will fail until a later "
                      "boot applies them. Check for a long-lived transaction "
                      "holding a lock on the affected table(s).")

        if not is_sqlite:
            # Relax NOT NULL where the data model no longer requires it.
            # Idempotent: information_schema is consulted first, so this is a
            # genuine no-op once applied. SQLite is skipped - it cannot drop a
            # NOT NULL without rebuilding the table, and local/test databases
            # are created fresh from the models, which already say nullable.
            for table, column in NULLABILITY_TO_RELAX:
                try:
                    nullable = conn.execute(text(
                        "SELECT is_nullable FROM information_schema.columns "
                        "WHERE table_name = :table AND column_name = :column"
                    ), {"table": table, "column": column}).scalar()

                    if nullable == "NO":
                        conn.execute(text(
                            f"ALTER TABLE {table} ALTER COLUMN {column} DROP NOT NULL;"
                        ))
                        conn.commit()
                        print(f"[auto_migrate] Relaxed NOT NULL on {table}.{column}.")
                    # else: already nullable, or the column/table does not exist yet.
                except (OperationalError, ProgrammingError) as e:
                    conn.rollback()
                    print(f"[auto_migrate] Skipped NOT NULL relax for {table}.{column}: {e}")

            # Postgres-only DDL: btree_gist plus the participant no-overlap
            # exclusion constraint that makes a double-booking race impossible.
            # See POSTGRES_ONLY_DDL for why this cannot live in the models.
            # SQLite skips it and relies on the in-transaction check alone.
            for _label, _sql in POSTGRES_ONLY_DDL:
                try:
                    conn.execute(text(_sql))
                    conn.commit()
                    print(f"[auto_migrate] OK: {_label}")
                except (OperationalError, ProgrammingError) as e:
                    conn.rollback()
                    print(f"[auto_migrate] !! DEGRADED - could not apply {_label}: {e}")
                    print("[auto_migrate] !! Double-booking now relies on the in-transaction "
                          "check alone; a concurrent race could slip through.")

        if not is_sqlite:
            # Real, one-time column-type conversions - enum columns that
            # became plain strings when TierDefinition replaced the old
            # hardcoded LeadTier/MessageTrack enums. Idempotent: checks
            # the column's CURRENT data type via information_schema
            # first, so this is a safe no-op on every later boot once
            # the conversion has already happened once. SQLite is
            # skipped entirely here since SQLite has no real column-type
            # enforcement to begin with - a SQLite column declared as
            # SAEnum already stores whatever Python handed it (which,
            # confirmed earlier in this project, is the lowercase
            # .value via SQLite's loose typing, not the uppercase NAME
            # quirk that's Postgres-specific), so there's nothing to
            # convert there.
            for table, column, enum_type in ENUM_COLUMNS_TO_CONVERT_TO_STRING:
                try:
                    current_type = conn.execute(text(
                        "SELECT data_type FROM information_schema.columns "
                        "WHERE table_name = :table AND column_name = :column"
                    ), {"table": table, "column": column}).scalar()

                    if current_type == "USER-DEFINED":
                        # Still the old enum type - convert now. LOWER()
                        # is the critical piece: Postgres holds the
                        # uppercase enum NAME (e.g. "PRE_NEED"), and
                        # every TierDefinition.tier_key/track_key is
                        # lowercase - a cast without LOWER() would
                        # silently corrupt every existing row to a value
                        # that matches nothing.
                        conn.execute(text(
                            f"ALTER TABLE {table} ALTER COLUMN {column} TYPE VARCHAR USING LOWER({column}::text);"
                        ))
                        conn.commit()
                        print(f"[auto_migrate] Converted {table}.{column} from enum to string (lowercased).")
                    # else: already a plain string (varchar/text) - genuinely nothing to do, not even a log line needed every single boot.
                except (OperationalError, ProgrammingError) as e:
                    conn.rollback()
                    print(f"[auto_migrate] Skipped enum-to-string conversion for {table}.{column}: {e}")

        if not is_sqlite:
            # Postgres enum ADD VALUE has historically had restrictions
            # running inside an explicit transaction in some versions -
            # run these in their own autocommit-style execution, separate
            # from the column-add transaction above.
            for enum_type, value in ENUM_VALUES_TO_ADD:
                try:
                    conn.execute(text("COMMIT"))  # ensure no open transaction before ALTER TYPE
                    conn.execute(text(f"ALTER TYPE {enum_type} ADD VALUE IF NOT EXISTS '{value}';"))
                    conn.execute(text("COMMIT"))
                except (OperationalError, ProgrammingError) as e:
                    print(f"[auto_migrate] Skipped enum {enum_type}.{value}: {e}")

        # Indexes — CREATE INDEX IF NOT EXISTS is idempotent on both Postgres
        # and SQLite. Run these after all columns are confirmed to exist so the
        # index can always find its target column. Each index is independent;
        # one failure doesn't block the rest.
        #
        # BOUNDED LOCK WAIT (audit #650 release, 2026-11-16). A plain
        # CREATE INDEX takes a SHARE lock - it waits for every open write on
        # the table and, while it waits, every new write queues behind it.
        # That holds even for `IF NOT EXISTS` on an index that already exists
        # (Postgres takes the lock before it notices), so every boot touched
        # every indexed table this way with no limit - the lock-queue hazard
        # the column loop above was hardened against. Same cure: give up
        # after 5 s, retry twice, and cap the build itself. A skipped index is
        # built on the next boot; the build is transactional, so a timeout
        # never leaves a half-built (INVALID) index behind.
        for idx_sql in INDEXES_TO_CREATE:
            for attempt in range(_COLUMN_ADD_ATTEMPTS):
                try:
                    if not is_sqlite:
                        conn.execute(text("SET LOCAL lock_timeout = '5s'"))
                        conn.execute(text("SET LOCAL statement_timeout = '120s'"))
                    conn.execute(text(idx_sql))
                    conn.commit()
                    break
                # IntegrityError: a UNIQUE index over rows that already collide.
                # It is reported and skipped - never a reason to refuse to boot.
                except (OperationalError, ProgrammingError, IntegrityError) as e:
                    conn.rollback()
                    if _is_lock_contention(e) and attempt + 1 < _COLUMN_ADD_ATTEMPTS:
                        _time.sleep(_COLUMN_ADD_RETRY_SECONDS)
                        continue
                    print(f"[auto_migrate] Index skipped: {e}")
                    break

    _elapsed = round(_time.monotonic() - _started, 2)
    print(f"[auto_migrate] Startup migration check complete ({len(COLUMNS_TO_ADD)} columns, {len(ENUM_VALUES_TO_ADD)} enum values, {len(INDEXES_TO_CREATE)} indexes checked) in {_elapsed}s.")

    # ══ THE OUTCOME IS RECORDED, AND SOMETIMES FATAL ═════════════════════
    #
    # ELAPSED TIME IS LOGGED because "did the migration step take four
    # seconds or four minutes" was the single most useful number during the
    # outage and nothing was recording it.
    LAST_RUN.update({
        "ran_at": _datetime.utcnow().isoformat() + "Z",
        "elapsed_seconds": _elapsed,
        "columns_checked": len(COLUMNS_TO_ADD),
        "skipped": ["%s.%s" % (t, c) for t, c, _e in skipped],
        "missing_required": missing_required,
        "missing_optional": missing_optional,
        "outcome": ("failed_required" if missing_required
                    else "degraded" if missing_optional else "ok"),
    })

    if missing_required:
        # FAIL FAST, LOUDLY, AND WITHOUT WAITING. A platform whose `users` or
        # `organizations` table is missing a column the ORM selects answers
        # 500 to every authenticated request — while its health endpoint says
        # "ok", because the process is running. Refusing to start is the only
        # honest outcome, and it is also the one that shows up in the deploy
        # log instead of in a customer's face.
        #
        # This raises rather than looping or sleeping: no endless "Waiting for
        # application startup", no queue of boots each adding another lock
        # waiter to the pile.
        raise RequiredSchemaMissing(missing_required)

    # ── Platform seed ─────────────────────────────────────────────────────────
    # Idempotent: ON CONFLICT (slug) DO NOTHING — safe to run on every boot.
    # These three rows are the canonical AdvisorFlow platforms. god_admin's
    # Command Center returns empty platform cards until these exist.
    PLATFORM_SEEDS = [
        {
            "slug":          "bookaboost",
            "name":          "BookaBoost",
            "domain":        "app.bookaboost.live",
            "support_email": "support@bookaboost.live",
        },
        {
            "slug":          "evosyspro",
            "name":          "EvoSys Pro",
            "domain":        "app.evosyspro.live",
            "support_email": "support@evosyspro.live",
        },
        {
            "slug":          "harmonyhustle",
            "name":          "Harmony Hustle",
            "domain":        "app.harmonyhustle.com",
            "support_email": "support@harmonyhustle.com",
        },
    ]
    with engine.connect() as conn:
        is_sqlite = str(engine.url).startswith("sqlite")
        for p in PLATFORM_SEEDS:
            try:
                if is_sqlite:
                    conn.execute(text("""
                        INSERT OR IGNORE INTO platforms (id, name, slug, domain, support_email, is_active)
                        VALUES (:id, :name, :slug, :domain, :support_email, 1)
                    """), {"id": __import__("uuid").uuid4().hex, **p})
                else:
                    conn.execute(text("""
                        INSERT INTO platforms (id, name, slug, domain, support_email, is_active)
                        VALUES (gen_random_uuid(), :name, :slug, :domain, :support_email, TRUE)
                        ON CONFLICT (slug) DO NOTHING
                    """), p)
                conn.commit()
            except Exception as e:
                conn.rollback()
                print(f"[auto_migrate] Platform seed skipped ({p['slug']}): {e}")
    print("[auto_migrate] Platform seed check complete.")

    # ── Brand presentation backfill ───────────────────────────────────────────
    # Copies the values that were live in the four hardcoded registries onto the
    # platform rows, so consolidation changes NOTHING visually on the way in.
    #
    # COALESCE means only NULL columns are written. Run it a hundred times and
    # it does nothing after the first; edit a brand's colour in the product and
    # this will never overwrite that choice. That is what makes the database the
    # source of truth rather than a cache of these literals.
    try:
        from app.services.brand_config import FROZEN_BRAND_DEFAULTS as _FROZEN
    except Exception as _e:                                        # noqa: BLE001
        _FROZEN = {}
        print(f"[auto_migrate] brand backfill skipped (import): {_e}")

    if _FROZEN:
        _FIELDS = ("short_name", "logo_initial", "tagline", "theme_slug",
                   "accent_color", "accent_color_2", "green_color", "bg_color",
                   "invite_accent_color", "support_phone", "website_url",
                   "app_base_url")
        with engine.connect() as conn:
            for _slug, _cfg in _FROZEN.items():
                try:
                    _sets = ", ".join(
                        "%s = COALESCE(%s, :%s)" % (f, f, f) for f in _FIELDS)
                    _params = {f: _cfg.get(f) for f in _FIELDS}
                    _params["slug"] = _slug
                    conn.execute(text(
                        "UPDATE platforms SET " + _sets + " WHERE slug = :slug"),
                        _params)
                    conn.commit()
                except Exception as _e:                            # noqa: BLE001
                    conn.rollback()
                    print(f"[auto_migrate] brand backfill skipped ({_slug}): {_e}")
        print("[auto_migrate] Brand presentation backfill complete.")

    # ── CRM connections table ─────────────────────────────────────────────────
    # Not managed via SQLAlchemy models — created here so it's always present
    # without requiring a manual migration step.
    with engine.connect() as conn:
        try:
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS crm_connections (
                    id                  VARCHAR PRIMARY KEY,
                    organization_id     VARCHAR NOT NULL,
                    name                VARCHAR NOT NULL,
                    crm_type            VARCHAR NOT NULL DEFAULT 'webhook',
                    webhook_url         VARCHAR,
                    webhook_secret      VARCHAR,
                    api_key_encrypted   VARCHAR,
                    api_base_url        VARCHAR,
                    sync_mode           VARCHAR DEFAULT 'push_only',
                    push_events         TEXT    DEFAULT '["booking","status_change"]',
                    annotation_tag      VARCHAR DEFAULT 'BookaBoost',
                    field_mapping       TEXT,
                    active              BOOLEAN DEFAULT TRUE,
                    last_push_at        TIMESTAMP,
                    last_pull_at        TIMESTAMP,
                    total_pushed        INTEGER DEFAULT 0,
                    total_pulled        INTEGER DEFAULT 0,
                    -- CURRENT_TIMESTAMP, not NOW(). NOW() is Postgres-only, so
                    -- this statement raised on every SQLite boot and the table
                    -- was never created there - which is why nothing could test
                    -- the CRM connection paths. CURRENT_TIMESTAMP is standard
                    -- and means the same thing on both.
                    created_at          TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """))
            conn.commit()
            print("[auto_migrate] crm_connections table ensured.")
        except (OperationalError, ProgrammingError) as e:
            conn.rollback()
            print(f"[auto_migrate] crm_connections table note: {e}")


    # ── booking_followups table ───────────────────────────────────────────────
    with engine.connect() as conn:
        try:
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS booking_followups (
                    id                  VARCHAR PRIMARY KEY,
                    booking_link_id     VARCHAR NOT NULL,
                    lead_id             VARCHAR NOT NULL,
                    advisor_id          VARCHAR NOT NULL,
                    channel             VARCHAR DEFAULT 'sms',
                    sent_at             TIMESTAMP DEFAULT NOW(),
                    survey_token        VARCHAR UNIQUE,
                    thank_you_sent      BOOLEAN DEFAULT FALSE,
                    survey_link_sent    BOOLEAN DEFAULT FALSE,
                    error               VARCHAR,
                    created_at          TIMESTAMP DEFAULT NOW()
                )
            """))
            conn.commit()
            print("[auto_migrate] booking_followups table ensured.")
        except (OperationalError, ProgrammingError) as e:
            conn.rollback()
            print(f"[auto_migrate] booking_followups table note: {e}")

    # ── survey_responses table ────────────────────────────────────────────────
    with engine.connect() as conn:
        try:
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS survey_responses (
                    id                      VARCHAR PRIMARY KEY,
                    booking_followup_id     VARCHAR NOT NULL,
                    lead_id                 VARCHAR NOT NULL,
                    advisor_id              VARCHAR NOT NULL,
                    rating                  INTEGER,
                    feedback                TEXT,
                    facebook_handle         VARCHAR,
                    instagram_handle        VARCHAR,
                    submitted_at            TIMESTAMP DEFAULT NOW(),
                    created_at              TIMESTAMP DEFAULT NOW()
                )
            """))
            conn.commit()
            print("[auto_migrate] survey_responses table ensured.")
        except (OperationalError, ProgrammingError) as e:
            conn.rollback()
            print(f"[auto_migrate] survey_responses table note: {e}")

    # ── appointment_case_files table ──────────────────────────────────────────
    with engine.connect() as conn:
        try:
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS appointment_case_files (
                    id                          VARCHAR PRIMARY KEY,
                    lead_id                     VARCHAR NOT NULL,
                    organization_id             VARCHAR NOT NULL,
                    recorded_by_id              VARCHAR NOT NULL,
                    booking_link_id             VARCHAR,
                    appointment_date            TIMESTAMP,
                    appointment_type            VARCHAR,
                    outcome_type                VARCHAR,
                    products_discussed          TEXT,
                    products_sold               TEXT,
                    policy_carrier              VARCHAR,
                    policy_number               VARCHAR,
                    coverage_amount             VARCHAR,
                    premium_monthly             VARCHAR,
                    premium_annual              VARCHAR,
                    application_date            TIMESTAMP,
                    issue_date                  TIMESTAMP,
                    chk_id_verified             BOOLEAN DEFAULT FALSE,
                    chk_beneficiary_named       BOOLEAN DEFAULT FALSE,
                    chk_app_signed              BOOLEAN DEFAULT FALSE,
                    chk_payment_collected       BOOLEAN DEFAULT FALSE,
                    chk_illustrations_reviewed  BOOLEAN DEFAULT FALSE,
                    chk_medical_history         BOOLEAN DEFAULT FALSE,
                    chk_hipaa_signed            BOOLEAN DEFAULT FALSE,
                    chk_replacement_form        BOOLEAN DEFAULT FALSE,
                    chk_beneficiary_reviewed    BOOLEAN DEFAULT FALSE,
                    chk_riders_explained        BOOLEAN DEFAULT FALSE,
                    advisor_notes               TEXT,
                    objections_raised           TEXT,
                    client_concerns             TEXT,
                    referral_potential          BOOLEAN DEFAULT FALSE,
                    referral_notes              TEXT,
                    case_status                 VARCHAR DEFAULT 'open',
                    next_action                 VARCHAR,
                    next_action_date            TIMESTAMP,
                    next_action_notes           TEXT,
                    crm_synced_at               TIMESTAMP,
                    crm_sync_status             VARCHAR,
                    crm_external_id             VARCHAR,
                    crm_error                   TEXT,
                    created_at                  TIMESTAMP DEFAULT NOW(),
                    updated_at                  TIMESTAMP DEFAULT NOW()
                )
            """))
            conn.commit()
            print("[auto_migrate] appointment_case_files table ensured.")
        except (OperationalError, ProgrammingError) as e:
            conn.rollback()
            print(f"[auto_migrate] appointment_case_files table note: {e}")

    # ── proposal_tokens.protect_content column ────────────────────────────────
    try:
        with engine.connect() as conn:
            conn.execute(text(
                "ALTER TABLE proposal_tokens ADD COLUMN IF NOT EXISTS protect_content BOOLEAN NOT NULL DEFAULT FALSE"
            ))
            conn.commit()
            print("[auto_migrate] proposal_tokens.protect_content ensured.")
    except (OperationalError, ProgrammingError) as e:
        conn.rollback()
        print(f"[auto_migrate] proposal_tokens.protect_content note: {e}")

    # ── proposal_files table ──────────────────────────────────────────────────
    try:
        with engine.connect() as conn:
            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS proposal_files (
                    id              VARCHAR PRIMARY KEY,
                    organization_id VARCHAR NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
                    proposal_id     VARCHAR NOT NULL REFERENCES proposals(id) ON DELETE CASCADE,
                    filename        VARCHAR NOT NULL,
                    content_type    VARCHAR NOT NULL,
                    file_size       INTEGER NOT NULL,
                    file_data       BYTEA   NOT NULL,
                    created_at      TIMESTAMP DEFAULT NOW()
                )
            """))
            conn.commit()
            print("[auto_migrate] proposal_files table ensured.")
    except (OperationalError, ProgrammingError) as e:
        conn.rollback()
        print(f"[auto_migrate] proposal_files table note: {e}")

    # ── Import capability key rename (idempotent) ─────────────────────────────
    #
    # The four Lead Import Intelligence capabilities were registered under
    # three overlapping spellings. The registry now holds one key per
    # permission (see capabilities.LEGACY_CAPABILITY_KEY_RENAMES). Grants are
    # stored as key STRINGS, so a grant row still carrying a legacy spelling
    # matches nothing and its holder silently loses import access. This
    # renames those rows 1:1 - same permission, current spelling. It never
    # creates a grant, never widens one, and never touches a row whose user
    # already holds the canonical key.
    try:
        from app.services.capabilities import LEGACY_CAPABILITY_KEY_RENAMES
        with engine.connect() as conn:
            renamed = 0
            for old_key, new_key in LEGACY_CAPABILITY_KEY_RENAMES.items():
                res = conn.execute(text("""
                    UPDATE user_capability_grants g
                       SET capability = :new_key
                     WHERE g.capability = :old_key
                       AND NOT EXISTS (
                           SELECT 1 FROM user_capability_grants d
                            WHERE d.user_id = g.user_id
                              AND d.organization_id = g.organization_id
                              AND d.capability = :new_key)
                """), {"old_key": old_key, "new_key": new_key})
                renamed += res.rowcount or 0
            conn.commit()
            if renamed:
                print(f"[auto_migrate] import capability grants renamed: {renamed}")
    except Exception as e:
        print(f"[auto_migrate] import capability key rename note: {e}")

    # ── Capability grant scope backfill (idempotent) ──────────────────────────
    #
    # `scope_type` backfills itself on the ALTER via its DEFAULT, because every
    # pre-existing row IS a customer-org grant. `scope_id` cannot: its value is
    # per-row, so it is copied from `organization_id` here.
    #
    # WHY THE COPY MATTERS. Without it a legacy grant has scope_type
    # 'customer_org' and scope_id NULL, and any check written against the PAIR
    # would match nothing — an administrator silently losing the capabilities
    # they hold today. Exactly the failure the capability-key rename above
    # records, in a different column.
    #
    # Idempotent by the WHERE: a row that already has a scope_id is untouched.
    try:
        with engine.connect() as conn:
            res = conn.execute(text("""
                UPDATE user_capability_grants
                   SET scope_id = organization_id
                 WHERE scope_id IS NULL
                   AND organization_id IS NOT NULL
            """))
            conn.commit()
            if res.rowcount:
                print("[auto_migrate] capability grant scope_id backfilled: %d"
                      % res.rowcount)
    except Exception as e:
        print(f"[auto_migrate] capability grant scope backfill note: {e}")

    # ONE-TIME ORG RENAME: Restland → Greenland (idempotent — no-op if already done)
    try:
        with engine.connect() as conn:
            conn.execute(text(
                "UPDATE organizations SET name = 'Greenland Cemetery and Funeral Home' "
                "WHERE name = 'Restland Cemetery & Funeral Home'"
            ))
            conn.commit()
    except Exception as e:
        # ASCII arrow deliberately. This line runs inside an exception handler
        # on every boot; on a console whose codepage is not UTF-8 (any plain
        # Windows shell) a U+2192 here raises UnicodeEncodeError *while
        # reporting an error*, turning a skipped no-op migration into a hard
        # crash. Render is UTF-8 so production never saw it — a local run did.
        print(f"[auto_migrate] Restland->Greenland rename note: {e}")

    # ONE-TIME PASSWORD RESET BLOCK REMOVED — security fix 2026-08-20
    # Reason: this block committed a bcrypt hash to source control and ran on
    # every deploy, overwriting any password change made through the app.
    # God-admin role enforcement is handled in main.py on_startup via
    # GOD_ADMIN_EMAIL env var (never hardcoded). Password is set once through
    # the app and is not touched by migrations.

    # Org-level shared Twilio credentials (toll-free / 10DLC fallback)
    _org_twilio_cols = {
        "org_twilio_account_sid":          "VARCHAR",
        "org_twilio_auth_token_encrypted": "VARCHAR",
        "org_twilio_phone_number":         "VARCHAR",
        "org_twilio_caller_id_name":       "VARCHAR",
        "org_twilio_number_type":          "VARCHAR DEFAULT 'toll_free'",
    }
    for col, col_type in _org_twilio_cols.items():
        try:
            with engine.connect() as conn:
                conn.execute(text(
                    f"ALTER TABLE organizations ADD COLUMN IF NOT EXISTS {col} {col_type}"
                ))
                conn.commit()
        except (OperationalError, ProgrammingError) as e:
            print(f"[auto_migrate] organizations.{col} note: {e}")
    print("[auto_migrate] org-level Twilio columns ensured.")

    # ── CRM connection secrets: plaintext -> Fernet ──────────────────────────
    #
    # `crm_connections.api_key_encrypted` and `.webhook_secret` were written in
    # PLAINTEXT despite the first column's name. This pass converts them in
    # place using the same helper every other credential in this codebase uses.
    #
    # It runs on EVERY boot on purpose, and converges to zero work: a row whose
    # value already decrypts is recognised and left alone, so re-running it is a
    # read. It must run after the crm_connections CREATE TABLE above, which is
    # why it sits at the end rather than beside the column list.
    try:
        from app.services.crm_secrets import migrate_crm_connection_secrets
        summary = migrate_crm_connection_secrets(engine)
        if summary.get("encrypted"):
            print("[auto_migrate] crm secrets: encrypted %d plaintext value(s) "
                  "across %d connection(s)."
                  % (summary["encrypted"], summary["scanned"]))
        else:
            print("[auto_migrate] crm secrets: nothing to convert (%d scanned)."
                  % summary.get("scanned", 0))
    except Exception as e:
        # A secret migration must never stop the service booting. The tolerant
        # reader in crm_secrets keeps every existing connection working whether
        # this pass ran or not.
        print(f"[auto_migrate] crm secrets note: {e}")

    # ── Addresses that keep bouncing stop being emailed (2026-11-20) ────────
    #
    # Same rule the live bounce handlers now apply (programs/bounces.py
    # PROVIDER_TRANSIENT_FLAG_AFTER / BLOCKED_FLAG_AFTER), run over the last
    # 30 days so the addresses that bounced BEFORE the rule existed are caught:
    # two bounces of any final kind, or three spam-filter blocks, for one
    # family flags the address bad_email (email only; texts untouched). A
    # person's correction (program.email_recovered after the last bounce) is
    # never undone. Converges to zero work: a flagged lead is skipped.
    if not is_sqlite:
        try:
            with engine.connect() as conn:
                res = conn.execute(text("""
                    UPDATE leads l
                       SET manual_flag = 'bad_email',
                           manual_flag_reason = 'email bounced ' || c.n || ' times - no more email until the address is corrected'
                      FROM (SELECT lead_id, count(*) AS n, max(sent_at) AS last_sent
                              FROM email_messages
                             WHERE status = 'bounced'
                               AND sent_at > now() - interval '30 days'
                             GROUP BY lead_id
                            HAVING count(*) FILTER (WHERE bounce_type IS NULL
                                                    OR bounce_type NOT IN ('blocked', 'temporary', 'sender_config')) >= 2
                                OR count(*) FILTER (WHERE bounce_type = 'blocked') >= 3) c
                     WHERE l.id = c.lead_id
                       AND l.manual_flag IS NULL
                       AND NOT EXISTS (SELECT 1 FROM audit_log_entries a
                                        WHERE a.target_id = l.id
                                          AND a.action = 'program.email_recovered'
                                          AND a.created_at >= c.last_sent)
                """))
                conn.commit()
                if res.rowcount:
                    print("[auto_migrate] repeat-bounce addresses flagged: %d" % res.rowcount)
        except Exception as e:
            print(f"[auto_migrate] repeat-bounce flag note: {e}")

    # ── SCI program email back through the email service (2026-11-21) ───────
    #
    # Owner, Nov 21: "SCI email needs to be switched back to resend just like
    # restland" (the paid email-service plan has no daily cap). SCI's
    # send_via_mailbox has been support@evosyspro.live since Oct; clearing it
    # sends SCI family email through the email service with the program's own
    # sender name. Replies still come to support@evosyspro.live (SCI has no
    # separate reply-to), which the mailbox poller reads.
    # ONE-TIME: only acts before 2026-11-23, so a later choice made in the app
    # (switching a mailbox back on) is never undone by a restart.
    if not is_sqlite:
        try:
            with engine.connect() as conn:
                res = conn.execute(text("""
                    UPDATE outreach_programs SET send_via_mailbox = NULL
                     WHERE id = 'caf4e523-0797-43b2-afb5-3752d4843d76'
                       AND send_via_mailbox IS NOT NULL
                       AND now() < timestamptz '2026-11-23 06:00:00+00'
                """))
                conn.commit()
                if res.rowcount:
                    print("[auto_migrate] SCI program email now goes through the email service")
        except Exception as e:
            print(f"[auto_migrate] SCI email path note: {e}")
