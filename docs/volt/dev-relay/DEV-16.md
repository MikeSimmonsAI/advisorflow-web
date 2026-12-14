# DEV-16: V10 homepage, T-Fiber, 5G Home Internet, Team Shocks

Implemented (black/red/chrome V10 design, CSS scoped under `.volt--v10`):
- Public shell (chrome logo header, mobile menu, footer), homepage, T-Fiber page, 5G Home Internet page, Team Shocks page.
- Login, applicant pages and VOLT Operations dashboards share the dark theme and mobile rules (stacked forms, scrolling tables, 44px targets).
- Images copied to `frontend/public/brands/volt/uploads/dev-16/`.

Behavior kept / decided:
- T-Fiber and Team Shocks "Apply Now" -> `/volt/apply/fiber` (account signup, click record, Fiber Sales hand-off). Unchanged logic.
- 5G: page built, application button is disabled with "not open yet". No application link was invented.
- Team Shocks: personalized page only. No referral link, recruiter account, permissions or dashboard (need separate approval).
- ACA: removed from public lists, Apply Now picker and `/volt/projects/aca`; `/volt/apply/aca` only works for people who already have an ACA application. Backend, records and `/volt/me/applications/:id` untouched.
- `FiberOverview.jsx` and its tests are retained but no longer routed.

Verification: pytest (v10 layout, fiber overview) pass; the three JSX files and the CSS parse with esbuild.
test_volt_recruiting.py has 2 failures (zoom future-date, purge) that also fail on the unmodified branch.
NOT done: `npm run build`, browser checks and screenshots (no browser in this run), checking GitHub main/PRs/deployments (`gh` is not permitted here). Not deployed.
