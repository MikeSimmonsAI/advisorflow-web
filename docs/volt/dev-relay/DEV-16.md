# DEV-16: V10 public design

Implemented: Home, T-Fiber, 5G Home Internet and Team Shocks pages in the V10 design
(`V10Site.jsx`, `v10.css` scoped under `.v10`; images in `frontend/public/brands/volt/uploads/dev-16/`).
Routes: `/volt`, `/volt/projects/fiber`, `/volt/projects/5g`, `/volt/projects/team-shocks`.

- ACA is hidden from public recruiting in the portal (`HIDDEN_PUBLIC`); backend, records and the existing applicant dashboard are untouched.
- T-Fiber and Team Shocks Apply Now go to `/volt/apply/fiber` (VOLT account, recorded click, Fiber Sales redirect unchanged).
- 5G has no application link (not configured): disabled "Application opening soon" plus Get Future Opportunities.
- Team Shocks is a personalized page only; no recruiter accounts, permissions or new referral links (need separate approval).
- Mobile: V10 menu/layout breakpoints; light mobile rules for sign-in, application and dashboards.
- NOT done: screenshots (no browser in this run); not deployed.
- Tests: `tests/test_volt_v10_layout.py` (replaces the V5 layout test); `npm run build` passes.
