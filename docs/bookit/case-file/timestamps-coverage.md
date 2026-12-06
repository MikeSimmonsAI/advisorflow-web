# BookIT timestamps and activity: coverage matrix (PR #914 revision, Dec 6 2026)

All instants are written by the server in UTC (`datetime.utcnow()`, stored in the
existing naive-UTC `DateTime` columns, the convention across this codebase) and
serialized as ISO 8601 with `Z` (`core.iso_utc`). Screens show them in
America/Chicago with the correct **CST/CDT** (`core.ct_label` on the server,
`ctFull` in the browser), tested across both 2026 daylight-saving changes.
Date-only commitments (follow-up due dates) stay dates and read "Time not
specified". Visit times on `booking_links.booked_time` are Central wall-clock
values (existing convention) and are shown as such, never converted.

| Module / action | Where it is recorded | Who / what | Outcome recorded | Gaps |
|---|---|---|---|---|
| Appointment booked | `booking_links.created_at` | Booking | status | Booking actor not stored on the row |
| Reschedule / cancel / attendance (completed, no-show) / reassign | `audit_log_entries` (`appointment_ops._audit`), `bookit_audit` (reassign/handoff) | person (user id → name) | before/after JSON | — |
| Appointment outcome / notes / list edits (BookIT) | `handoff_pending_edits` (created, by, applied) | person | applied vs waiting | — |
| Appointment review (draft, submit, correction) | `bookit_interactions` + `bookit_audit` | advisor/manager | system state, events | Draft keystrokes are not logged (drafts: one audit row per save) |
| Follow-up update (draft, submit, correction) | `bookit_interactions` + `bookit_audit` | advisor/manager | messaging states with times (`events_json`) | — |
| Follow-up scheduled from an appointment | `bookit_audit` (appointment/follow_up), conversation turn | person | — | — |
| Follow-up assign / reassign | `bookit_audit` (assignment, availability.reassign) | person | before/after | Rotation auto-assignments come from the list pass (not per-row audited) |
| Notes | `lead_notes` (created_at, author) | person or system | — | — |
| Family wrote (customer time) | `program_conversation_turns` role=family | Family | received | — |
| System messages | `program_conversation_turns` role=ai | Appointment setter | sent / blocked / not sent (+ plain reason) | **Delivery confirmation is not tracked for these** – shown as "sent (delivery not confirmed)" |
| Confirmations / reminders / no-show (appointment messages) | `appointment_notifications` | Appointment messages | planned (`due_at`) vs sent (`sent_at`), failed + reason, `delivery_state` | — |
| Do Not Contact (no further contact) | `dnc.mark_do_not_contact` → `audit_log_entries` + `bookit_audit` | person | applied immediately | — |
| Wrong number / replacement number | suppression list + `bookit_audit` | person | replacement = pending verification | Replacement is not written onto the family record automatically |
| Needs (assessment items) | `bookit_assessments` + `bookit_audit` per item | person | before/after JSON | — |
| Opportunities | `bookit_opportunities` + `bookit_audit` | person | — | — |
| Permission to Access / planning guide / mailing | `bookit_paperwork` + `bookit_audit` | person | requested/queued/mailed/blocked/cancelled with who and when | — |
| Sales (record, void) | `bookit_sales` + `bookit_audit` | person | — | — |
| Six-Block (batch, contacts, assignment) | `bookit_referral_*` + `bookit_audit` | person | — | — |
| At-Need cases, service requests | `bookit_add_cases`, `bookit_service_requests` + `bookit_audit` | person | — | — |
| Messaging settings, team, availability, goals, test login | `bookit_audit` | management | before/after | Not shown in a family timeline (not family records) |
| Follow-up urgency (person-set) | `handoff_sheet_rows.staff_json` `_urgency/_urgency_by/_urgency_at` + `bookit_audit` | person | before/after ("not set" → level) | — |
| Official Restland record | `bookit_interactions.official_*` + `bookit_audit` | management | pending since / confirmed at / by / version / reference | **No connection to Restland's database exists** – manual confirmation only |

## Family timeline
`GET /restland-bookit/families/{id}/activity?limit=&before=` merges the sources
above for one family, newest first, paginated, ties ordered by kind then id.
Each entry has a plain title ("Family replied", "Message could not be sent", "Review corrected", "Restland record update confirmed", "Follow-up reassigned") and folded technical details. It carries what happened, the record, the actor (or named system
process), the time in UTC plus its Central label, the time kind (customer /
entered / system / provider), the status, and before → after where recorded.
Internal staff notes and draft saves are not in it.

## Migration / backfill
- New nullable columns `bookit_audit.lead_id, source, outcome` (auto-migrate).
  **Not back-filled**: older rows show "source not recorded – written before Dec 6".
- New table `bookit_interactions` (created on boot; empty – nothing invented).
- New nullable `bookit_paperwork` columns (from the first case-file pass).
- No existing timestamps are rewritten or re-attributed.

## Known limitations
- Instants stay in naive-UTC columns (codebase-wide convention); changing to
  timezone-aware column types is a separate migration across every table.
- System message delivery (as opposed to sending) isn't confirmed by a provider
  for conversation messages; BookIT says so instead of claiming delivery.
- Read receipts are not shown: no channel used here provides them.
