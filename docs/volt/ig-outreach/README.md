# VOLT Instagram outreach (2026-11-29)

A light, manual outreach list inside VOLT Operations → **Instagram outreach**.

- **Add handles:** paste handles, @handles or profile links, one per line. Add a name after a comma (`kylefuchs_, Kyle Fuchs`) to fill in `{first_name}`. Duplicates are skipped.
- **Work a batch:** shows the next 5/10/15/20/25 people who haven't been messaged. *Copy & open chat* copies that person's message and opens `ig.me/m/<handle>` in a new tab. The person paste-sends from VOLT's Instagram account, then marks **Sent** or **Skip** here.
- **All handles:** search, filter by status, change status (Not messaged / Sent / Replied / Not interested / Skipped).
- **Message & settings:** the saved message (`{first_name}`, `{name}`, `{handle}`) and the default batch size.

Nothing here sends a DM by itself. Instagram restricts automated messaging.

**Owner preview:** God Mode and the platform login (platform@evosyspro.live) always see the tab; staff see it only after one of them ticks *Show this tab to VOLT staff*. The server enforces this on every request (404 for staff until then). Viewers can read but not change anything. Every query is scoped to the organization.

Tables (created at startup by `create_all`): `volt_social_prospects`, `volt_outreach_settings`.

Tests: `tests/test_volt_ig_outreach.py`. Browser checks: `qa/ig_shots.py` (11/11 pass locally, synthetic handles). Screenshots are in `screenshots/`.
