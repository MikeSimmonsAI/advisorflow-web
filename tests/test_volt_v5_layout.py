# -*- coding: utf-8 -*-
"""DEV-15: V5 homepage + ACA Explore layout source checks. No backend change."""
import pathlib

P = pathlib.Path(__file__).resolve().parent.parent / "frontend/src/pages/volt"
PORTAL = (P / "VoltPortal.jsx").read_text()
CSS = (P / "volt.css").read_text()
FIBER = (P / "FiberOverview.jsx").read_text()


def test_home_v5_sections():
    for s in ("Your next move", "v5-stage", "v5-tile--", "DISCOVER", "CONNECT", "GROW",
              "Ready to see what", 'id="projects"', 'id="why"'):
        assert s in PORTAL
    assert "Good people." not in PORTAL
    assert "/volt/projects/${p.key}" in PORTAL        # explore opens the live overview


def test_aca_v5_sections_and_apply():
    for s in ("Connect people", "with coverage.", "v5-side", "Bring your people skills.",
              "Vision", "Ownership", "Leadership", "Tenacity", "Know before you apply.",
              "Ready to make your next move?", "No insurance license required"):
        assert s in PORTAL
    assert PORTAL.count("apply('") >= 4 and "/volt/apply/${p.key}" in PORTAL


def test_aca_wording_rules():
    low = PORTAL.lower()
    assert "vOLT does not sell insurance".lower() in low
    assert "guaranteed coverage" not in low and "free healthcare" not in low
    assert "Are free plans guaranteed?" in PORTAL


def test_no_demo_only_behaviour():
    assert "openModal" not in PORTAL and "DESIGN PREVIEW" not in PORTAL and "Interactive design concept" not in PORTAL


def test_fiber_untouched_and_css_scoped():
    assert FIBER.count("<ApplyNow") >= 8 and "/volt/apply/fiber" in FIBER
    assert "volt.fiberSalesClick()" in PORTAL
    assert ".v5-hero" in CSS and "prefers-reduced-motion" in CSS and "max-width: 640px" in CSS
