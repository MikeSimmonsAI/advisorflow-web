# VOLT Applicants workspace: operator guide

VOLT Operations now has two new tabs, **Applicants** and **Campaigns**. The **Recruiter directory** tab (formerly "Reps") stays separate.

## Applicants

- **The list.** There is one row per person (one REP ID). A person who applied to ACA and Fiber has both applications in that row, each with its own stage.
- **Search.** Find someone by name, REP ID (for example `REP-1087`), phone digits or email.
- **Tiles and views.** The counts on the tiles and view buttons come from the same list you see, so they always add up. Test records stay hidden unless you tick **Show test records**.
- **Stages.** Every stage comes from stored records. Hover over a stage in the Stage filter to see its rule.

| Stage | Rule |
|---|---|
| New signup | Has an account and an application, with nothing filled in yet |
| Incomplete | Started the application but hasn't submitted it |
| Update requested | Staff sent the application back |
| Missing documents | Submitted, but a required document hasn't been uploaded or needs replacing |
| In review | Submitted and waiting for staff review |
| Interview ready | Approved by staff, with nothing missing |
| Invited to interview | Staff opened the interview Zoom step; no time booked yet |
| Interview booked | Has a live booking at a scheduled interview |
| Interviewed | Marked attended; no outcome recorded yet |
| Onboarding | Moved forward; onboarding tasks are still open (or at the orientation step) |
| Ready to start | Every onboarding task is done |
| Started | Staff set the application to Started |
| Closed | Withdrawn or closed |

A REP ID or a listing in the Recruiter directory never makes anyone "ready" or "hired."

- **Selecting people.** Tick people one by one, or tick the header box to select the page. Then **Select all N matching** covers every page. Changing a filter or view clears the selection.
- **Bulk actions:**
  - Send message (opens a campaign)
  - Invite to interview (only people staff have approved; anyone else is listed as skipped, with the reason)
  - Assign owner
  - Set next step

  When you've selected every matching person, the server re-checks the count before anything happens. If the count has changed, nothing happens and you see the new number.
- **Person drawer.** Click a name to open it. It shows:
  - Contact details, referral, owner and the next step (with a due date and note)
  - Each application's readiness checklist, documents and interview
  - Interview outcome and onboarding tasks
  - Notes, conversation, campaigns and the activity log

  To use it:
  - **Email** sends from support@voltmarketing.live, and replies come back to Support email. This is blocked if the person has opted out.
  - **Call** opens your phone's dialer and logs the call.
  - **Text** is greyed out: VOLT has no text-message sender set up.
- **Started.** After an interview, choose **Move forward to onboarding**. This approves the application and opens onboarding tasks you can edit. **Mark Started** unlocks only when every task is done.

## Campaigns

1. **Create campaign** (or **Send message** from a selection). Pick what it's for:
   - Welcome
   - Finish the application
   - Missing documents
   - Interview invite and reminder
   - Missed interview
   - Onboarding
2. Edit the messages. Fill-ins like `{first_name}` and `{link}` are personal to each person.
3. Set the sending window (Central time).
4. Click **Review audience and preview**. You see:
   - how many people get message 1, after duplicates are removed
   - every excluded person and the reason (opted out, no email, not a fit for this purpose, already in another active campaign for the same purpose)
   - the sender
   - each message as one real person will see it
5. Click **Launch to N**, then confirm. If the audience has changed since your preview, nothing is sent and you see the new count. A double click launches only once.

**While it runs** (checked every time the support mailbox is read, about every 5 minutes):

- Each person is checked again before every message. If they opted out, finished what the campaign asks, or no longer fit, their sequence stops.
- A real reply pauses that person's messages. Staff can resume them from the campaign page.
- A booked interview, a submitted application or accepted documents end reminders at the next check (about 5 minutes), before any further message.
- Each message for each person is sent at most once. **Retry failed** resends the same message and never creates a second copy.
- **Pause** or **Cancel** holds anything that hasn't gone out yet.
- Every email has an **Unsubscribe** link. Pressing it, or replying **STOP**, ends recruiting emails to that person.

**Tracking.** The campaign page shows enrolled, replied, did it, stopped, sent, waiting and failed. Microsoft 365 confirms each email was sent but doesn't report delivery, so bounces show as failed when the bounce notice comes back.

## What isn't set up

- **Texting:** VOLT has no text-message sender, so Text is unavailable everywhere and text campaigns can't launch.
- **Delivered status:** M365 doesn't provide it. The workspace shows sent, failed and bounced.
- **Interview times:** Zoom sessions are created in Zoom availability. There are none in production today, so interview invites have no times to choose until one is added.
- **Sending:** campaigns need the VOLT support mailbox to be connected (it is in production). If it's disconnected, Launch is blocked and the reason is shown.

## Access

- **Owner and recruiting staff** can make changes.
- **View-only staff** can read.
- **ACA-applicant-only logins** keep their own limited list and can't open this workspace.

Another organization's staff get a 403 error. Consumer Leads are a separate workspace and are never read here. Google Sheets sync keeps working as before; the new tables don't depend on Google.
