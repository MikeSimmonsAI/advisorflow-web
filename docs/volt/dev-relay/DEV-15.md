# DEV-15: V5 homepage + ACA Explore

Implemented: homepage and ACA Explore rebuilt to the V5 layout (new `v5-*` markup and CSS scoped under `.v5`).
Fiber Explore, /volt/apply/* routes, the Fiber Sales redirect and the ACA application are unchanged.

Verification: pytest (v5 layout, fiber overview, recruiting) pass; VoltPortal.jsx parses with esbuild.
NOT done: full `npm run build`, browser interaction tests, and before/after screenshots (no node_modules or browser in this run).
Remaining differences from V5: demo-only modals/page switcher replaced by real routes; the mobile bottom Apply bar is the existing production bar; the homepage header Apply Now opens the existing opportunity picker.
