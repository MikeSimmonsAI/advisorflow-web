# -*- coding: utf-8 -*-
"""DEV-16: V10 public design (Home, T-Fiber, 5G, Team Shocks). Source checks; no backend change."""
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
P = ROOT / "frontend/src/pages/volt"
SITE = (P / "V10Site.jsx").read_text()
PORTAL = (P / "VoltPortal.jsx").read_text()
CSS = (P / "v10.css").read_text()
UP = ROOT / "frontend/public/brands/volt/uploads/dev-16"


def test_v10_assets_present():
    for f in ("logo.webp", "emblem.webp", "shocks.webp"):
        assert (UP / f).stat().st_size > 1000
        assert "/brands/volt/uploads/dev-16" in SITE


def test_home_sections_and_three_opportunities():
    for s in ("MAKE", "YOUR NEXT", "MOVE", "THE MOVE IS YOURS.", "HOW IT WORKS", "T-Fiber", "5G Home Internet", "Join a Team"):
        assert s in SITE
    assert "/volt/projects/5g" in SITE and "/volt/projects/team-shocks" in SITE


def test_design_language_kept():
    for s in ("Permanent Marker", "Barlow Condensed", "#ff173d", "backdrop-filter", "prefers-reduced-motion", "max-width:720px"):
        assert s in CSS
    assert "crown" in SITE


def test_fiber_apply_path_kept():
    assert 'FIBER_APPLY = "/volt/apply/fiber"'.replace('"', "'") in SITE
    assert SITE.count("to={FIBER_APPLY}") >= 4
    assert "volt.fiberSalesClick()" in PORTAL and "window.location.assign(r.url)" in PORTAL


def test_5g_has_no_application_link():
    five = SITE[SITE.index("export function V10FiveG"):SITE.index("export function V10Team")]
    assert "FIBER_APPLY" not in five and "/volt/apply" not in five and "href=\"http" not in five
    assert "aria-disabled" in five


def test_team_shocks_personalized_without_recruiter_accounts():
    assert "SHOCKS." in SITE and "shocks.webp" in SITE
    low = SITE.lower()
    assert "?ref=" not in SITE and "referral link" not in low


def test_aca_removed_from_public_but_not_deleted():
    assert "HIDDEN_PUBLIC = ['aca']" in PORTAL
    assert "ACA" not in SITE
    assert (ROOT / "app/services/volt/core.py").exists()


def test_no_demo_text():
    for s in ("DESIGN DEMO", "Interactive design concept", "not active in this demo"):
        assert s not in SITE


def test_mobile_rules_for_login_and_dashboards():
    assert "max-width: 640px" in CSS or "max-width:640px" in CSS
    assert ".volt input" in CSS
