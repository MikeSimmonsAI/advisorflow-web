# -*- coding: utf-8 -*-
"""DEV-11: Fiber D2D Sales is account-only (no VOLT application). DEV-9 click
tracking, manual verification and legacy Fiber applications keep working."""
from app.models.volt_models import VoltApplication, VoltAuditEvent, VoltProject, VoltRep
from app.services.volt import fiber_onboarding as F
from tests.test_volt_recruiting import H, SLUG, _complete, person, volt  # noqa: F401

URL = "https://www.fibersales.co/apply?m=cmqaavele000104kvocj9aksw"


def _me(volt, tok):
    r = volt["c"].get("/volt/rep/%s/me" % SLUG, headers=tok)
    assert r.status_code == 200, r.text
    return r.json()


def _fiber_account(volt, **kw):
    """New VOLT account through the normal registration, from the Fiber Apply button."""
    volt["account_only"](True)
    b, tok, out = volt["register"](project_key="fiber", **kw)
    return b, tok, out


def _click(volt, tok):
    return volt["c"].post("/volt/rep/%s/fiber-onboarding/click" % SLUG, headers=tok)


def _tracker(volt, who=None):
    r = volt["c"].get("/volt/ops/%s/fiber-onboarding" % volt["org"].id, headers=H(volt["db"], who or volt["staff"]),
                      params={"include_test": "true"})
    assert r.status_code == 200, r.text
    return r.json()


def _rows(volt, serial):
    return [x for x in _tracker(volt)["rows"] if x["rep_serial"] == serial]


def _legacy(volt):
    """A DEV-9 account that has a submitted Fiber application."""
    volt["account_only"](False)
    b, tok, out = volt["register"](project_key="fiber")
    _complete(volt["c"], tok, out["application_id"])
    volt["account_only"](True)
    return b, tok, out["application_id"]


def test_url_is_exact():
    assert F.ONBOARDING_URL == URL


def test_new_account_gets_link_and_no_application(volt):
    b, tok, out = _fiber_account(volt)
    assert out["application_id"] is None
    me = _me(volt, tok)
    assert me["applications"] == []
    fo = me["fiber_onboarding"]
    assert fo["available"] and fo["url"] == URL and not fo["link_clicked"] and fo["status"] == "not_confirmed"
    rep = volt["db"].query(VoltRep).filter(VoltRep.serial == out["rep"]["rep_id"]).one()
    assert volt["db"].query(VoltApplication).filter(VoltApplication.rep_serial == rep.serial).count() == 0
    r = _click(volt, tok)
    assert r.status_code == 200 and r.json()["url"] == URL
    assert volt["db"].query(VoltApplication).filter(VoltApplication.rep_serial == rep.serial).count() == 0


def test_existing_volt_user_without_fiber_application_sees_link(volt):
    volt["account_only"](True)
    b, tok, out = volt["register"]()                       # ACA applicant, never touched Fiber
    assert [a["project"]["key"] for a in _me(volt, tok)["applications"]] == ["aca"]
    assert _me(volt, tok)["fiber_onboarding"]["available"] is True
    assert _click(volt, tok).json()["url"] == URL
    # Signed-in user with no VOLT profile can create one from the Fiber button (no application).
    r = volt["c"].post("/volt/rep/%s/applications" % SLUG, headers=tok, json={"project_key": "fiber"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "no_application_needed"
    assert volt["db"].query(VoltApplication).filter(VoltApplication.rep_serial == out["rep"]["rep_id"]).count() == 1


def test_click_tracking_is_server_side_idempotent_per_account(volt):
    _, tok, out = _fiber_account(volt)
    serial = out["rep"]["rep_id"]
    for _ in range(3):                                      # reading /me never counts
        _me(volt, tok)
    assert _rows(volt, serial) == []
    _click(volt, tok)
    _click(volt, tok)
    rows = _rows(volt, serial)
    assert len(rows) == 1                                   # one row per account, never per click
    row = rows[0]
    assert row["click_count"] == 2 and row["first_click_at"] and row["last_click_at"]
    assert row["status"] == "not_confirmed" and row["application_id"] is None and row["destination"]
    fo = _me(volt, tok)["fiber_onboarding"]
    assert fo["link_clicked"] is True and fo["click_count"] == 2 and fo["status"] == "not_confirmed"


def test_returning_user_sees_link_again(volt):
    b, tok, out = _fiber_account(volt)
    _click(volt, tok)
    r = volt["c"].post("/volt/public/%s/login" % SLUG, json={"email": b["email"], "password": b["password"]})
    tok2 = {"Authorization": "Bearer " + r.json()["access_token"]}
    fo = _me(volt, tok2)["fiber_onboarding"]
    assert fo["available"] and fo["link_clicked"] and fo["click_count"] == 1


def test_restricted_access(volt):
    _, tok, out = _fiber_account(volt)
    assert volt["c"].post("/volt/rep/%s/fiber-onboarding/click" % SLUG).status_code in (401, 403)
    assert volt["c"].get("/volt/rep/%s/me" % SLUG).status_code in (401, 403)
    # A staff/platform user with no VOLT account cannot register a click.
    r = volt["c"].post("/volt/rep/%s/fiber-onboarding/click" % SLUG, headers=H(volt["db"], volt["outsider"]))
    assert r.status_code == 404
    # Applicants cannot read or change the tracker.
    assert volt["c"].get("/volt/ops/%s/fiber-onboarding" % volt["org"].id, headers=tok).status_code == 403
    url = "/volt/ops/%s/fiber-onboarding/rep/%s/verification" % (volt["org"].id, out["rep"]["rep_id"])
    assert volt["c"].post(url, headers=tok, json={"verified": True}).status_code == 403


def test_manual_verification_is_staff_only_and_audited(volt):
    _, tok, out = _fiber_account(volt)
    serial = out["rep"]["rep_id"]
    url = "/volt/ops/%s/fiber-onboarding/rep/%s/verification" % (volt["org"].id, serial)
    assert volt["c"].post(url, headers=H(volt["db"], volt["viewer"]), json={"verified": True}).status_code == 403
    assert volt["c"].post(url, headers=H(volt["db"], volt["other_staff"]), json={"verified": True}).status_code in (403, 404)
    assert volt["c"].post(url, headers=H(volt["db"], volt["staff"]), json={"verified": "yes"}).status_code == 422
    r = volt["c"].post(url, headers=H(volt["db"], volt["staff"]), json={"verified": True, "note": "Seen in dashboard"})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["status"] == "confirmed" and j["last_changed_by"] == volt["staff"].full_name and j["note"] == "Seen in dashboard"
    assert j["click_count"] == 0                            # confirming never fakes a click
    fo = _me(volt, tok)["fiber_onboarding"]
    assert fo["status"] == "confirmed" and "note" not in fo and "verified_by" not in fo
    assert volt["c"].post(url, headers=H(volt["db"], volt["staff"]), json={"verified": False, "note": "Mistake"}).json()["status"] == "not_confirmed"


def test_click_does_not_confirm_and_other_tenant_isolated(volt):
    _, tok, out = _fiber_account(volt)
    _click(volt, tok)
    assert _rows(volt, out["rep"]["rep_id"])[0]["status"] == "not_confirmed"
    r = volt["c"].get("/volt/ops/%s/fiber-onboarding" % volt["org"].id, headers=H(volt["db"], volt["other_staff"]))
    assert r.status_code in (403, 404)


def test_legacy_fiber_application_history_is_preserved_without_duplicates(volt):
    _, tok, app_id = _legacy(volt)
    me = _me(volt, tok)
    serial = volt["db"].get(VoltApplication, app_id).rep_serial
    # DEV-9 click recorded against the application id, before this change.
    from app.services.volt import common as C
    C.audit(volt["db"], volt["org"].id, None, F.ENTITY, app_id, "link_click", field="destination", new=F.DESTINATION_ID)
    volt["db"].commit()
    assert _me(volt, tok)["fiber_onboarding"]["click_count"] == 1
    _click(volt, tok)                                       # new click, same account
    rows = _rows(volt, serial)
    assert len(rows) == 1 and rows[0]["click_count"] == 2 and rows[0]["application_id"] == app_id
    # Legacy application endpoint still confirms, and lands on the same single record.
    url = "/volt/ops/%s/fiber-onboarding/%s/verification" % (volt["org"].id, app_id)
    assert volt["c"].post(url, headers=H(volt["db"], volt["staff"]), json={"verified": True}).json()["status"] == "confirmed"
    assert _me(volt, tok)["fiber_onboarding"]["status"] == "confirmed"
    assert len(_rows(volt, serial)) == 1
    # The application itself is untouched.
    assert [a["id"] for a in me["applications"]] == [app_id]


def test_negative_cases(volt):
    _, tok, out = _fiber_account(volt)
    bad = "/volt/ops/%s/fiber-onboarding/rep/999999/verification" % volt["org"].id
    assert volt["c"].post(bad, headers=H(volt["db"], volt["staff"]), json={"verified": True}).status_code == 404
    aca = volt["c"].post("/volt/ops/%s/fiber-onboarding/%s/verification" % (volt["org"].id, "nope"),
                         headers=H(volt["db"], volt["staff"]), json={"verified": True})
    assert aca.status_code == 404
    # Duplicate registration is still refused; no extra application or rep appears.
    r = volt["c"].post("/volt/public/%s/register" % SLUG, json=person(email=_me(volt, tok)["profile"]["email"], project_key="fiber"))
    assert r.status_code == 409
    # ACA registration still creates its draft application.
    _, _, aca_out = volt["register"]()
    assert aca_out["application_id"]
    # Never-clicked accounts are not listed as onboarding rows until they click or are confirmed.
    assert not _rows(volt, out["rep"]["rep_id"])


def test_frontend_is_account_only_and_mobile_safe():
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[1] / "frontend/src/pages/volt"
    portal = (root / "VoltPortal.jsx").read_text()
    mine = (root / "VoltMyApplication.jsx").read_text()
    api = (root / "voltApi.js").read_text()
    assert "accountOnly" in portal and "Continue to Fiber Sales Onboarding" in mine
    assert "fiber-onboarding/click" in api and "applications/${id}/fiber-onboarding" not in api
    # Full-width, tap-sized button that never overflows a phone screen.
    assert "maxWidth: 420" in mine and "width: '100%'" in mine and "v-btn--lg" in mine
