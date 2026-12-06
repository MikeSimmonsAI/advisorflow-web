# Google Sheet cutover: what is actually set, and what is still open

Checked Sun Dec 6, 2026, at 11:41 AM CST, with read-only database queries and the code on this branch.
No setting was changed and nothing was scheduled or turned off while writing this.

## 1. Where "the Sheet stops Monday" actually comes from

| What | Value (read from production, read-only) |
|---|---|
| Setting | `handoff_sheet.off_from = "2026-12-07"` in the Restland program's `booking_policy_json` (program `b4571c70…`) |
| How it was set | `PUT /restland-bookit/messaging` (BookIT Settings → Messaging), field `sheet_off_from` |
| Audit row | `bookit_audit` id `0143c14c…`: entity `messaging`, field `sheet_off_from`, `null` → `2026-12-07`, at **Dec 6, 2026 at 7:59:42 AM CST** (13:59:42 UTC) |
| Who | The audit row says "Mike Simmons" because the change went through Mike's owner login. **It was made by Claude** on Mike's chat instruction: "Monday morning … stop." No separate approval screen exists. |
| Authorization | Mike's chat instruction above, plus his earlier answer "Cut over on a set day". Nothing else (no ticket, no second approver). |

## 2. Exactly when it takes effect

`app_only()` compares **today's Central date** with `off_from`. So the switch happens at
**Mon Dec 7, 2026 at 12:00 AM CST (midnight)**, the first time the sync loop runs after midnight.

Mike said "Monday morning". Midnight comes before the start of the workday, so nobody loses
working time. But it is not literally "morning". **Unresolved decision 1:** keep midnight, or
add a time of day (for example 6:00 AM CST). Adding a time would need a small code change. Nothing was changed.

## 3. What stops and what stays

**Stops at midnight** (the sync loop takes the app-only branch in `restland_sheet.sync`):

- Every read from the Sheet: the main Appointments and Follow-ups tabs, the Team tab, and the New Families tab.
- Every write to the Sheet: row upserts, layout and person tabs, follow-up tabs, date-format repairs.
- Advisor workbooks: nothing more is written to the personal books listed under `advisor_books`.
- The Sheet no longer drives team membership or the rotation. Both come from BookIT's team list (`ProgramTeamMember`).

**Keeps working:**

- BookIT: appointments, follow-ups, assignment rules, round-robin, reviews and system messages run on what the app holds.
- The Google Sheet file itself. It is **not** deleted, locked, unshared or edited. People can still open it and type in it, but **nothing they type there after midnight reaches BookIT.**
- Google Apps Script triggers attached to the Sheet, if there are any. These are not managed by EvoSys and were not checked. **Unresolved decision 2.**

## 4. Final reconciliation (proposed, NOT scheduled)

**Last known state (production, read-only):**

- `handoff_pending_edits` has **0** edits waiting to go to the Sheet. The last one was created Dec 5 at 2:15 PM CST.
- In the last 24 hours the sync loop ran 699 times without an error and failed twice, both briefly during a deploy.
- A successful sync run only means the job finished. It does **not** prove that every edit typed in the Sheet arrived in BookIT and was written back correctly. No end-to-end round trip has been checked against the live Sheet.

**Proposed check, for Mike to approve before it is run:**

1. Sunday evening, after the last normal sync before midnight: export the Appointments and Follow-ups tabs as a dated copy into the Drive folder, so there is a snapshot.
2. Compare a sample of rows (Sheet vs BookIT) on assigned, outcome, notes, sold, follow-up date and result. Report every difference. Fix nothing automatically.
3. After midnight, confirm in the logs that the loop reports `app_only: true` and no Sheet calls are made.

**The gap that remains:** anything someone types into the Sheet between the last sync before midnight and Monday morning never reaches BookIT. Step 2 is what would catch it.

## 5. What was never in the Sheet

These exist only in BookIT. They were never synced, and they will not appear in the Sheet snapshot:

- Appointment reviews and follow-up updates (`bookit_interactions`), including corrections and their history
- Urgency (`staff_json._urgency`, a server-only key that is not written to the Sheet)
- The family timeline and activity
- Needs assessment, sales records, paperwork and mail requests
- Family Circle and Aftercare Circle contacts (shown on screen as "6 Block" before Dec 6)
- System-message state (scheduled, handed to the provider, blocked)

Only `APPT_KEYS` (assigned, link, outcome, notes, sold, sold_what) and `FU_KEYS` (assigned, done, notes,
appointment date/time/how/address, follow-up date and result) were ever exchanged with the Sheet.

## 6. Where advisors go instead

`app.evosyspro.live` → BookIT. Each advisor logs in with their own account and works their own Appointments and
Follow-ups there. **Unresolved decision 3:** how and when advisors are told. No message has been sent to them.

## 7. Recovery plan (if the Sheet has to come back)

- **Switch back:** clear "Sheet off from" in BookIT Settings → Messaging. This change is audited, and the next loop run reads and writes the Sheet again.
- **Risk:** once the Sheet is turned back on, any value in the Sheet that differs from BookIT is read as a **new edit**. That includes stale values from before the cutover, which would overwrite newer BookIT data. Before switching back, the Sheet must be refreshed from BookIT first, or the comparison in step 4 must be run.
- **Data preserved:** nothing is deleted on either side. The Sheet keeps its last synced values, and BookIT keeps everything, including the audit history.
- **Not covered by a switch-back:** reviews, urgency and the other items in section 5. They never had a Sheet column.

## 8. Unresolved decisions, for Mike

1. Midnight vs a set morning time on Dec 7.
2. Whether to lock the Sheet or set it to view-only, and whether any Apps Script triggers should be stopped. This needs Google access that EvoSys does not use. Not done.
3. When and how advisors are told to stop using the Sheet. No message has been sent.
4. Whether to run the final reconciliation in section 4, and who reviews the differences.
5. What happens to the advisor workbooks: keep them as read-only history, or archive them.
