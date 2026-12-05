"""Supervisors see only their own team, read-only (owner, Dec 5)."""
import json
from datetime import date
from types import SimpleNamespace

from app.services.bookit import core, team_glance as G
from app.services.programs import team_board as TB


def _prog(sups):
    return SimpleNamespace(id="p", organization_id="org", booking_policy_json=json.dumps(
        {"bookit": {"live": True, "supervisors": sups}}))


def test_supervisor_sees_only_their_team():
    w = core.Who(SimpleNamespace(id="u1", full_name="Kirk Taylor"), False, "Kirk Taylor", None, view_only=True,
                 team=["Jeremy Vize", "Laura Allen"], supervisor="SUP-002")
    assert w.sees("Laura Allen") and w.sees(None, "Jeremy Vize")
    assert not w.sees("Kitty Arnold") and not w.sees() and not w.manager and w.view_only
    assert w.as_dict()["team"] == ["Jeremy Vize", "Laura Allen"]


def test_supervisor_of_matches_the_login_only():
    prog = _prog({"SUP-003": {"name": "Mike Tisdale", "user_id": "u3", "team": ["Kitty Arnold"]}})
    assert core.supervisor_of(prog, SimpleNamespace(id="u3"))[0] == "SUP-003"
    assert core.supervisor_of(prog, SimpleNamespace(id="u9")) is None


def test_glance_today_upcoming_missed(monkeypatch):
    work = {"Kitty Arnold": {"appointments": [
        {"id": "a1", "assigned": "Kitty Arnold", "date": "2026-12-05", "time": "10:00", "status": "Booked"},
        {"id": "a2", "assigned": "Kitty Arnold", "date": "2026-12-08", "time": "11:00", "status": "Booked"},
        {"id": "a3", "assigned": "Kitty Arnold", "date": "2026-12-02", "time": "09:00", "status": "No-Show"},
        {"id": "a4", "assigned": "Kitty Arnold", "date": "2026-12-01", "time": "09:00", "status": "Booked", "outcome": ""},
        {"id": "a5", "assigned": "Kitty Arnold", "date": "2026-12-01", "time": "13:00", "status": "Showed"},
        {"id": "a6", "assigned": "Kitty Arnold", "date": "2027-02-01", "time": "13:00", "status": "Booked"}],
        "follow_ups": [
            {"id": "F1", "assigned": "Kitty Arnold", "open": True, "follow_up_on": "2026-12-03"},
            {"id": "F2", "assigned": "Kitty Arnold", "open": True, "follow_up_on": None, "due_now": True},
            {"id": "F3", "assigned": "Kitty Arnold", "open": True, "follow_up_on": "2026-12-09"},
            {"id": "F4", "assigned": "Kitty Arnold", "open": False, "follow_up_on": "2026-12-01"}]}}
    monkeypatch.setattr(TB, "work", lambda db, prog, person=None: work.get(person, {}))
    g = G.glance(None, _prog({}), ["Kitty Arnold"], today=date(2026, 12, 5))
    assert [a["id"] for a in g["today"]] == ["a1"]
    assert [a["id"] for a in g["upcoming"]] == ["a2"]
    assert [a["id"] for a in g["missed"]["no_shows"]] == ["a3"]
    assert [a["id"] for a in g["missed"]["not_closed_out"]] == ["a4"]
    assert sorted(f["id"] for f in g["missed"]["overdue_follow_ups"]) == ["F1", "F2"]
    assert g["team"][0]["open_follow_ups"] == 3


def test_glance_never_includes_another_advisors_work(monkeypatch):
    monkeypatch.setattr(TB, "work", lambda db, prog, person=None: {"appointments": [
        {"id": "x", "assigned": "Neoso Walker", "date": "2026-12-05", "status": "Booked"}], "follow_ups": []})
    g = G.glance(None, _prog({}), ["Kitty Arnold"], today=date(2026, 12, 5))
    assert g["today"] == []
