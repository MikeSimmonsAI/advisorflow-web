# DEV-13: V4 Vibrant Glass + Fiber overview

- New `FiberOverview.jsx` (Fiber, Markets, Training, Pay, Receipts, Partners, Join) with Apply Now in the hero, each section and the close; all go to `/volt/apply/fiber` (register/sign-in, then server-side click record and same-tab redirect to the exact Fiber Sales URL). The "Opening Fiber Sales" confirmation screen is gone (spinner only; error with retry).
- Glass theme appended to `volt.css` (`#E51E3A`, translucent black, blur). Mobile keeps the existing bottom Apply Now bar.
- Backend, records and click tracking untouched. Figures are Fiber Sales public partner snapshots, not guarantees.
- Not done / needs review: frontend build and browser checks could not run (no node_modules in the runner); photography was not added (gradients only, no faces); ops workspace and ACA funnel CSS untouched; login/signup pages inherit the shared theme only.
