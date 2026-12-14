# -*- coding: utf-8 -*-
"""DEV-16: V10 public site source checks. No backend change; ACA records are untouched."""
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
P = ROOT / "frontend/src/pages/volt"
V10 = (P / "VoltV10.jsx").read_text()
PORTAL = (P / "VoltPortal.jsx").read_text()
CSS = (P / "volt-v10.css").read_text()
UP = ROOT / "frontend/public/brands/volt/uploads/dev-16"


def test_assets_present():
    for f in ("volt-logo.webp", "volt-emblem.webp", "team-shocks.webp"):
        assert (UP / f).stat().st_size > 1000


def test_v10_home_and_pages():
    for s in ("MAKE", "YOUR NEXT", "MOVE", "T-Fiber", "5G Home Internet", "Join a Team",
              "THE MOVE IS YOURS.", "JOIN TEAM", "SHOCKS.", "HOME INTERNET.", "GET IN THE FIELD."):
        assert s in V10
    assert "DESIGN DEMO" not in V10 and "Interactive design concept" not in V10


def test_aca_not_publicly_recruiting():
    assert "ACA" not in V10 and "aca" not in V10.lower().replace("placeholder", "")
    assert "filter((x) => x.key !== 'aca')" in PORTAL
    assert "fullPortal" in PORTAL            # existing ACA applications still reachable


def test_fiber_flow_kept_and_5g_has_no_link():
    assert "FIBER_APPLY = '/volt/apply/fiber'" in V10
    assert "volt.fiberSalesClick()" in PORTAL
    assert "volt.register(" in PORTAL
    five = V10[V10.index("export function V10FiveG"):V10.index("export function V10Team")]
    assert "to=" not in five and "href=\"http" not in five and "onNotice" in five


def test_routes_and_mobile_css():
    assert 'path="teams/shocks"' in PORTAL and "projects/:projectKey" in PORTAL
    assert "max-width:720px" in CSS and ".t10 .mobile-btn" in CSS and "prefers-reduced-motion" in CSS
