# -*- coding: utf-8 -*-
"""DEV-16: V10 (black / red / chrome) layout source checks. No backend change."""
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
P = ROOT / "frontend/src/pages/volt"
PORTAL = (P / "VoltPortal.jsx").read_text()
PAGES = (P / "VoltV10Pages.jsx").read_text()
CSS = (P / "voltV10.css").read_text()
UP = ROOT / "frontend/public/brands/volt/uploads/dev-16"


def test_brand_assets_present():
    for f in ("volt-logo-chrome.webp", "volt-lightning-emblem.webp", "team-shocks.webp"):
        assert (UP / f).stat().st_size > 1000
    assert "/brands/volt/uploads/dev-16" in PAGES


def test_three_main_opportunities():
    for s in ("T-Fiber", "5G Home Internet", "Join a Team", "MAKE", "YOUR NEXT", "MOVE", "THE MOVE IS YOURS."):
        assert s in PAGES
    assert "/volt/projects/5g" in PAGES and "/volt/teams/shocks" in PAGES
    for r in ('path="projects/5g"', 'path="teams/shocks"'):
        assert r in PORTAL


def test_fiber_signup_and_handoff_preserved():
    assert PAGES.count("APPLY_FIBER") >= 3 and "'/volt/apply/fiber'" in PAGES
    assert "volt.fiberSalesClick()" in PORTAL and "window.location.assign(r.url)" in PORTAL


def test_5g_has_no_invented_application_link():
    five = PAGES[PAGES.index("export function V10FiveG"):PAGES.index("export function V10Shocks")]
    assert "<Link className=\"cta\"" not in five and "/volt/apply" not in five
    assert "disabled" in five and "isn’t open yet" in five


def test_team_shocks_has_no_recruiter_features():
    shocks = PAGES[PAGES.index("export function V10Shocks"):]
    assert "TEAM SHOCKS." in shocks and "APPLY_FIBER" in shocks
    low = shocks.lower()
    assert "referral link" not in low and "dashboard" not in low


def test_aca_removed_from_public_but_backend_kept():
    assert "'aca'" in PORTAL and "publicProjects" in PORTAL      # hidden from public lists / apply
    assert "ACA Healthcare Outreach" not in PORTAL and "Connect people" not in PORTAL
    assert "aca" not in "\n".join(l for l in PAGES.lower().splitlines() if not l.startswith("//"))
    assert (ROOT / "app/services/volt/applicants.py").exists()
    assert "existing ? " in PORTAL                               # existing ACA applications still open


def test_css_scoped_and_mobile():
    assert ".volt--v10 .hero" in CSS and "max-width:720px" in CSS and "prefers-reduced-motion" in CSS
    assert "Barlow+Condensed" in CSS and "Permanent+Marker" in CSS
    assert "DESIGN DEMO" not in PORTAL + PAGES and "Interactive design concept" not in PORTAL + PAGES
    ops = (P / "VoltOps.jsx").read_text()
    assert "volt volt--v10" in ops and "voltV10.css" in ops
