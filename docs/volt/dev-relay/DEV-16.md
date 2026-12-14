# DEV-16: V10 public site

Implemented: homepage, T-Fiber, 5G Home Internet and Team Shocks pages and the site header/footer rebuilt to the V10 demo
(`VoltV10.jsx`, `volt-v10.css` scoped under `.t10`; logo, emblem and Shocks photo in `brands/volt/uploads/dev-16/`).
Routes: `/volt`, `/volt/projects/fiber`, `/volt/projects/5g`, `/volt/teams/shocks`.

- ACA is removed from public recruiting (home, pickers, project page, new applications) in the frontend only. No backend,
  record or data change; people with an existing ACA application still reach it from My Application.
- T-Fiber and Team Shocks Apply Now go to `/volt/apply/fiber` (account signup, click recording, Fiber Sales redirect), unchanged.
- 5G has no application link: Apply Now opens a notice offering Get Future Opportunities.
- Team Shocks is a personalized page only. Recruiter accounts, permissions and team attribution are NOT built (need approval).
- Sign-in, applicant and ops dashboards keep their screens under the new header/footer.

Verification: pytest (v10 layout, fiber overview, recruiting) run; two pre-existing test_volt_recruiting failures
(zoom session date, purge) also fail on main. esbuild parses the JSX. NOT done: full `npm run build` (no node_modules),
browser testing and screenshots. Nothing deployed.
