# DEV-9: Fiber D2D Sales onboarding hand-off

VOLT only recruits; Fiber Sales runs real onboarding on its own site (redirect, never embedded or recreated).

- Link (exact, tracking parameter kept): `https://www.fibersales.co/apply?m=cmqaavele000104kvocj9aksw`
  (`app/services/volt/fiber_onboarding.py`). Project name stays "Fiber D2D Sales".
- Applicant: sign-in + saved VOLT application are required (existing register/apply flow, no duplicate
  applicants). "Continue to Fiber Sales Onboarding" on My Application calls
  `POST /volt/rep/{slug}/applications/{id}/fiber-onboarding/click`, which records the click server-side
  (authenticated, own Fiber application only, submitted or later) and returns the link; the browser then leaves.
  Loading/refreshing the dashboard never records a click. Dashboard shows saved message, next step, link
  opened yes/no, manually verified status.
- Storage: no schema change. Events go in the existing `volt_audit_events` (entity_type `fiber_onboarding`,
  entity_id = application id; actions `link_click`, `verified`, `unverified`). Count/first/last are derived.
- Ops: new "Fiber onboarding" tab (`GET /volt/ops/{org}/fiber-onboarding`) with name, email, phone, city/state,
  applied date, click count, first/last click, status. `POST .../{app_id}/verification {verified, note}`
  needs owner/staff write access (view-only, ACA-only and applicants are refused); admin, time and note
  are recorded on the event. A click never confirms onboarding.
- Tests: `tests/test_volt_fiber_onboarding.py`.
- Not merged or deployed.
