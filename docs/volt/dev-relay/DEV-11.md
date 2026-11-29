# DEV-11: Fiber D2D Sales needs only a VOLT account

The VOLT Fiber application is removed, not bypassed. Supersedes the DEV-9 flow and PR #884 (do not deploy #884 separately).

- Registering from Fiber "Apply" (`project_key: fiber`) creates the account and profile only. No application, draft, wizard, documents, Zoom or work history is created. `POST /applications` for Fiber returns 409 `no_application_needed` unless a legacy application already exists.
- `/volt/rep/{slug}/me` returns `fiber_onboarding` for every VOLT account (link visible immediately, even if the user never started a Fiber application). The prominent "Continue to Fiber Sales Onboarding" button is on the dashboard, the Fiber opportunity page and the Fiber Apply page.
- Click: `POST /volt/rep/{slug}/fiber-onboarding/click` (authenticated, own account). Recorded server-side in `volt_audit_events` (entity `fiber_onboarding`, id `rep-<serial>`). No new table or referral record. Legacy DEV-9 events keyed by application id are still read and added in, so there are no duplicates and no history loss. One tracker row per account.
- Ops: `GET /volt/ops/{org}/fiber-onboarding`; verification via `POST .../rep/{serial}/verification` (DEV-9 `.../{app_id}/verification` still works and writes to the same record). A click never confirms onboarding.
- Link kept exact: `https://www.fibersales.co/apply?m=cmqaavele000104kvocj9aksw`.
- Tests: `tests/test_volt_fiber_onboarding.py` (new account, existing user without a Fiber application, returning user, click tracker, restricted access, legacy records, negatives, mobile layout markers). Full `tests/test_volt*.py`: 212 passed. The frontend build was not run here (no node_modules in this environment).
- Not merged or deployed. Needs owner approval of the exact commit.
