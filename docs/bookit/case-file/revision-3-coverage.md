# PR #914 revision 3: requirements coverage (Dec 6, 2026)

| # | Requirement | Where | Evidence | Remaining gap |
|---|---|---|---|---|
| 1 | Status text built from the family's real channels; company texting outage ≠ family problem; email only mentioned if the family has a usable email; practical next step | `interactions.family_channels`, `plain_block(reason, channels)`, `_guide`, `follow_up_cards`, `activity._plain` | `test_texting_outage_never_promises_email_to_a_family_without_one`, `test_planning_guide_by_email_needs_an_address`; screenshot `status-blocked.png` | Next-step text is advice only; no in-place "add email" control (edit the family record) |
| 1 | Saved status separate from messaging; honest states | `results_for` (save line first), `SYSTEM_LABELS` ("Submitted to the system (not sent yet)", "Scheduled (not sent yet)", "Handed to the provider (delivery not confirmed)", "Not sent (blocked)", "No message needed", "Unknown") | `test_messaging_states_come_from_what_actually_happened` | Conversation messages have no provider delivery receipts → "delivered" is never shown |
| 1 | Historical failures labeled as historical | cards `delivery_issue_at`; workspace banner "Earlier message not sent (time) … describes that earlier message, not your update"; `live_state` only looks after the submit time | `test_an_older_failed_message_does_not_describe_a_new_update` | — |
| 2 | One "Save review" saves outcome + review; section states; draft has no side effects; failed save keeps input; retries safe; post-save form behaviour stated | `ReviewWorkspace.saveAll`, `UpdateBlock.registerSave`, `SecState`, `useInteraction` (submit key reused on retry, form-cleared message) | `family-file-unsaved.png`, `family-file-saved.png`; `test_draft_saves_never_message_and_keep_partial_input`, `test_retry_does_not_submit_twice…` | **Not one database transaction**: the outcome goes through the appointment list/ticket path (calendar, list pass) and the review is its own record. Outcome saves first; if it fails nothing else is saved; if the review then fails the screen says the outcome was saved and the review was not. Both writes are idempotent. |
| 3 | Plain timeline titles, details folded, occurred vs recorded, "Not recorded", ordering/pagination/corrections, no staff notes | `activity.title`, `_e(details, occurred)`, `Timeline` component (used in family file, follow-up workspace, family panel) | timeline assertions in `test_retry_does_not_submit_twice…` (corrected title, occurred label, no internal notes, stable order); `activity-history.png` | — |
| 4 | Queue: contact + relationship from the same saved record, reason, message, next action or **Next action needed**, due/"Time not specified", advisor, last interaction, last update + who, flags | `fuBits`, `FuList`, `follow_up_cards.next_action_needed` | `test_missing_next_action_is_flagged_not_invented`; `follow-up-queue-desktop.png`, `follow-up-queue-mobile.png` | — |
| 4 | Urgency: explicit, person-set, Not set by default, audited, separate from overdue/new reply/delivery | `set_urgency`, `POST /follow-ups/{id}/urgency`, `UrgTag`, workspace picker | `test_urgency_is_set_by_a_person_persists_and_is_audited` | The existing computed "Priority" sort (time-based) is unchanged; explicit urgency doesn't reorder the list yet |
| 5 | What happened → What happens next → Save update; conditional fields; inline validation; "When you save" effect | `FollowUpWorkspace`, `fuProblems`, `effectOf` | `follow-up-validation.png`, `follow-up-workspace-desktop.png` | Client validation mirrors the server; the server remains the authority |
| 5 | DNC immediate; wrong number suppression; replacement verification | unchanged from revision 2 | `test_rules_that_stop_or_route_a_message`, `test_wrong_number_needs_no_replacement…` | — |
| 7 | No horizontal overflow; slim footer; keyboard; labels | CSS (`.bk-fut` fixed layout, phone footer), labels linked with `htmlFor` | measured: desktop 1500/1500, phone 390/390 scroll width; footer 59 px; last section above footer; footer static at 480 px height | Contrast not machine-audited |

## BookIT ↔ Google Sheets sync (B) — what is and isn't verified
- **Verified by automated tests (fake Sheet client, both directions):** 76 tests in `test_restland_handoff_2026_11_22.py`, `test_restland_team_board.py`, `test_advisor_books.py`, `test_restland_followup_app_events.py`, `test_bookit_system_contacts.py` pass on this branch. They cover assignment, outcome, notes, follow-up result/date/done, booking from the Sheet, advisor workbooks, stale/duplicate handling, and the app-only mode after the cutover.
- **Live job health (read-only):** `handoff_sheet_loop` ran 699 times successfully in the last 24 h. It errored twice: Dec 5 20:06 UTC, and Dec 6 13:58 UTC during a deploy restart.
- **Not verified live:** no round trip was made against the real Sheet. That would mean changing a real or shared record, which this work must not do.
- **Not synced by design:** the new records from this PR are not synced to the Sheet: reviews, follow-up updates, urgency and timeline. Only the existing fields are written to the Sheet: assigned, outcome, notes, sold, fu_result, fu_date, done and booking fields. The follow-up result, date and done fields set by "Save update" still go through the existing list path, so they reach the Sheet until the cutover.
- **Cutover:** the Sheet stops on **Mon Dec 7** (owner setting). After that, nothing is read from or written to it.
- **Proposal, if wanted:** none. The Sheet is being retired, so adding new fields to it would be wasted work.

## Restland official database (C)
No connection exists. Confirmation is manual, recorded per version with who, when and an optional reference. Manual confirmation is not evidence of Sheet sync (B).

## Test results (commands and SHAs)
- Base `b67320b90e23746d58ef1d116b66630179721f61` (main at branch point):
  `python3 -m pytest -q <5 tests>` → **5 failed**.
- Branch working tree (on `72ad0ec`, plus this revision), same command → **5 failed** at the same assertions:
  - `assert day["kpis"]["upcoming_appointments"] == 1`
  - `assert body["people"][0]["sms"]["state"] == "scheduled"`
  - `assert "again" in identity.cadence_text(...)`
  - `assert r.response_class == "wrong_person" …`
  - `assert flagged.needs_data_review …`

  The only differences are the random synthetic names and times.
- Related suites on the branch: `tests/test_bookit_*.py tests/test_restland_*.py tests/test_sci_appointment_setter.py tests/test_outreach_program.py tests/test_advisor_books.py` → **468 passed, 5 failed, 2 skipped**. The 5 failures are exactly the pre-existing ones above. **The suite is not passing.**
