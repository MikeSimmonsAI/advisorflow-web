# DEV-9: Fiber D2D Sales onboarding handoff and tracker

VOLT only recruits; Fiber Sales runs real onboarding on its own site. Opportunity name stays "Fiber D2D Sales".

- Applicant: existing register/sign-in + saved application (no duplicates; nothing overwritten). Once the Fiber
  application is submitted, the My Application page shows "Your VOLT application is saved. Next step: Complete your
  Fiber Sales onboarding." with **Continue to Fiber Sales Onboarding**, account info, link opened yes/no, and the
  manually verified status.
- Button calls authenticated `POST /volt/rep/{slug}/applications/{id}/onboarding/continue`: records the click
  server-side, then returns the exact URL `https://www.fibersales.co/apply?m=cmqaavele000104kvocj9aksw`; the browser
  redirects (no embedding). Page loads/refreshes never record clicks. Draft/withdrawn applications get 409.
- Storage: existing `volt_audit_events` (entity_type `fiber_onboarding`, entity = application id; actions
  `link_click`, `verification`). No new tables or columns. Count, first and last click derive from those rows.
- Operations: new tab "Fiber onboarding" (`GET /volt/ops/{org}/onboarding/fiber`) shows name, email, phone, city/state,
  application date, click count, first/last click, verification. `POST /volt/ops/{org}/applications/{id}/onboarding`
  (`status` confirmed | not_confirmed, optional `note`) needs write staff access (not viewers, not ACA-only logins);
  records the admin, time and note. Applicants never see staff notes or who confirmed, and cannot confirm.
- A click or a return to VOLT never marks anyone completed.
- Tests: `tests/test_volt_fiber_onboarding.py` (4 passed). Frontend build not run here (node_modules absent).
