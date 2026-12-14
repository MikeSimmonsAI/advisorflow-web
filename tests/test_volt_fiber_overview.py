# -*- coding: utf-8 -*-
"""DEV-13: Fiber overview (V4 Vibrant Glass) source checks. No backend change."""
import pathlib
import re

P = pathlib.Path(__file__).resolve().parent.parent / "frontend/src/pages/volt"
OVERVIEW = (P / "FiberOverview.jsx").read_text()
PORTAL = (P / "VoltPortal.jsx").read_text()
CSS = (P / "volt.css").read_text()


def test_overview_has_all_seven_sections():
    for sid in ("fiber", "markets", "training", "pay", "receipts", "partners", "join"):
        assert 'id="%s"' % sid in OVERVIEW


def test_apply_now_everywhere_and_single_target():
    assert OVERVIEW.count("<ApplyNow") >= 8
    assert "/volt/apply/fiber" in OVERVIEW
    assert "Start application" not in OVERVIEW and "Continue Application" not in OVERVIEW
    assert "Finish Application" not in OVERVIEW


def test_portal_uses_overview_and_no_confirmation_screen():
    # DEV-16: the public T-Fiber page is the V10 page; FiberOverview is retained but unrouted.
    assert "<V10Fiber" in PORTAL and "function FiberOpportunity" not in PORTAL
    assert "Opening Fiber Sales" not in PORTAL
    assert "volt.fiberSalesClick()" in PORTAL and "window.location.assign(r.url)" in PORTAL


def test_no_earnings_guarantee_language():
    assert "not typical, guaranteed" in OVERVIEW
    assert not re.search(r"guaranteed (income|pay|earnings)\b(?<!not)", OVERVIEW.replace("not typical, guaranteed or expected income", ""))


def test_glass_theme_tokens():
    assert "#e51e3a" in CSS and "backdrop-filter" in CSS
    assert "@media (prefers-reduced-motion: reduce)" in CSS


def test_dev14_sitewide_glass_scoped_to_public_shell():
    assert "volt volt--v10" in PORTAL
    assert ".volt--glass .v-phero" in CSS and ".volt--glass .v-pcard" in CSS
    ops = (P / "VoltOps.jsx").read_text()
    assert "volt--glass" not in ops
    assert "volt--glass" not in (P / "ConsumerSite.jsx").read_text()


def test_dev14_fiber_apply_unchanged():
    assert "/volt/apply/fiber" in OVERVIEW and OVERVIEW.count("<ApplyNow") >= 8
