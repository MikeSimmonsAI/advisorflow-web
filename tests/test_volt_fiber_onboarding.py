# -*- coding: utf-8 -*-
"""DEV-9: Fiber D2D Sales onboarding hand-off, click tracking, manual verification."""
from app.models.volt_models import VoltApplication, VoltRep
from app.services.volt import fiber_onboarding as F
from tests.test_volt_recruiting import H, SLUG, _complete, volt  # noqa: F401

URL = "https://www.fibersales.co/apply?m=cmqaavele000104kvocj9aksw"


def _fiber(volt):
    b, tok, out = volt["register"]()
    app = volt["c"].post("/volt/rep/%s/applications" % SLUG, headers=tok, json={"project_key": "fiber"})
    assert app.status_code == 200, app.text
    return b, tok, app.json()["id"]


def _click(volt, tok, app_id):
    return volt["c"].post("/volt/rep/%s/applications/%s/fiber-onboarding/click" % (SLUG, app_id), headers=tok)


def _tracker(volt, who=None):
    r = volt["c"].get("/volt/ops/%s/fiber-onboarding" % volt["org"].id, headers=H(volt["db"], who or volt["staff"]), params={"include_test": "true"})
    assert r.status_code == 200, r.text
    return r.json()


def test_url_is_exact():
    assert F.ONBOARDING_URL == URL


def test_draft_fiber_registration_can_click_without_long_application(volt):
    b, tok, app_id = _fiber(volt)
    me = volt["c"].get("/volt/rep/%s/me" % SLUG, headers=tok).json()
    assert all(x["id"] != app_id for x in me["applications"])        # hidden from the applicant
    assert me["fiber_onboarding"]["available"]
    r = _click(volt, tok, app_id)
    assert r.status_code == 200 and r.json()["url"] == URL
    row = [x for x in _tracker(volt)["rows"] if x["application_id"] == app_id][0]
    assert row["click_count"] == 1 and row["status"] == "not_confirmed" and row["application_status"] == "draft"
    _, tok2, out2 = volt["register"]()                            # ACA draft unaffected
    me2 = volt["c"].get("/volt/rep/%s/me" % SLUG, headers=tok2).json()
    assert "fiber_onboarding" not in me2["applications"][0]
    assert _click(volt, tok2, out2["application_id"]).status_code == 404


def test_click_after_submission_records(volt):
    b, tok, app_id = _fiber(volt)
    _complete(volt["c"], tok, app_id)
    me = volt["c"].get("/volt/rep/%s/me" % SLUG, headers=tok).json()
    fo = me["fiber_onboarding"]
    assert fo["available"] and not fo["link_clicked"] and fo["status"] == "not_confirmed"
    for _ in range(3):                                            # reading /me never counts
        volt["c"].get("/volt/rep/%s/me" % SLUG, headers=tok)
    r = _click(volt, tok, app_id)
    assert r.status_code == 200 and r.json()["url"] == URL
    _click(volt, tok, app_id)
    row = [x for x in _tracker(volt)["rows"] if x["application_id"] == app_id][0]
    assert row["click_count"] == 2 and row["first_click_at"] and row["last_click_at"]
    assert row["email"] == b["email"] and row["status"] == "not_confirmed" and row["destination"]
    me = volt["c"].get("/volt/rep/%s/me" % SLUG, headers=tok).json()
    assert me["fiber_onboarding"]["link_clicked"] is True


def test_other_applicant_and_aca_cannot_click(volt):
    _, tok, app_id = _fiber(volt)
    _complete(volt["c"], tok, app_id)
    _, tok2, out2 = volt["register"]()
    assert _click(volt, tok2, app_id).status_code == 404
    assert _click(volt, tok2, out2["application_id"]).status_code == 404   # ACA application
    assert volt["c"].post("/volt/rep/%s/applications/%s/fiber-onboarding/click" % (SLUG, app_id)).status_code in (401, 403)


def test_manual_verification_is_staff_only_and_audited(volt):
    _, tok, app_id = _fiber(volt)
    _complete(volt["c"], tok, app_id)
    url = "/volt/ops/%s/fiber-onboarding/%s/verification" % (volt["org"].id, app_id)
    assert volt["c"].post(url, headers=tok, json={"verified": True}).status_code == 403          # applicant
    assert volt["c"].post(url, headers=H(volt["db"], volt["viewer"]), json={"verified": True}).status_code == 403
    assert volt["c"].post(url, headers=H(volt["db"], volt["other_staff"]), json={"verified": True}).status_code in (403, 404)
    assert volt["c"].post(url, headers=H(volt["db"], volt["staff"]), json={"verified": "yes"}).status_code == 422
    r = volt["c"].post(url, headers=H(volt["db"], volt["staff"]), json={"verified": True, "note": "Seen in dashboard"})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["status"] == "confirmed" and j["last_changed_by"] == volt["staff"].full_name and j["note"] == "Seen in dashboard"
    assert j["click_count"] == 0                                   # confirming never fakes a click
    me = volt["c"].get("/volt/rep/%s/me" % SLUG, headers=tok).json()
    fo = me["fiber_onboarding"]
    assert fo["status"] == "confirmed" and "note" not in fo and "verified_by" not in fo
    r = volt["c"].post(url, headers=H(volt["db"], volt["staff"]), json={"verified": False, "note": "Mistake"})
    assert r.json()["status"] == "not_confirmed"


def test_click_does_not_confirm_and_other_tenant_isolated(volt):
    _, tok, app_id = _fiber(volt)
    _complete(volt["c"], tok, app_id)
    _click(volt, tok, app_id)
    assert [x for x in _tracker(volt)["rows"] if x["application_id"] == app_id][0]["status"] == "not_confirmed"
    r = volt["c"].get("/volt/ops/%s/fiber-onboarding" % volt["org"].id, headers=H(volt["db"], volt["other_staff"]))
    assert r.status_code in (403, 404)


# ── DEV-12: no applicant-facing Fiber application; Apply hands off directly ──
def _fiber_register(volt):
    b, tok, out = volt["register"]()                       # registers with the default (ACA) project
    return b, tok, out


def _me(volt, tok):
    return volt["c"].get("/volt/rep/%s/me" % SLUG, headers=tok).json()


def _handoff(volt, tok):
    return volt["c"].post("/volt/rep/%s/fiber-onboarding/click" % SLUG, headers=tok)


def test_signed_in_user_without_fiber_record_can_hand_off_and_is_idempotent(volt):
    b, tok, out = _fiber_register(volt)
    me = _me(volt, tok)
    assert me["fiber_onboarding"]["available"] and me["fiber_onboarding"]["click_count"] == 0
    r = _handoff(volt, tok)
    assert r.status_code == 200 and r.json()["url"] == URL
    _handoff(volt, tok)
    me = _me(volt, tok)
    assert me["fiber_onboarding"]["click_count"] == 2 and me["fiber_onboarding"]["status"] == "not_confirmed"
    rows = [x for x in _tracker(volt)["rows"] if x["email"] == b["email"]]
    assert len(rows) == 1 and rows[0]["click_count"] == 2 and rows[0]["first_click_at"] and rows[0]["status"] == "not_confirmed"


def test_fresh_fiber_signup_has_no_application_ui_data(volt):
    b, tok, app_id = _fiber(volt)                          # legacy draft created by Fiber signup
    me = _me(volt, tok)
    assert all(a["project"]["key"] != "fiber" for a in me["applications"])
    assert all(d.get("application_id") != app_id for d in me["document_requests"])
    assert me["fiber_onboarding"]["available"]
    assert _handoff(volt, tok).json()["url"] == URL
    assert _me(volt, tok)["fiber_onboarding"]["link_clicked"] is True
    # the record is reused, not duplicated
    rows = [x for x in _tracker(volt)["rows"] if x["email"] == b["email"]]
    assert len(rows) == 1 and rows[0]["application_id"] == app_id and rows[0]["click_count"] == 1


def test_legacy_submitted_fiber_hidden_but_history_kept_and_aca_unaffected(volt):
    b, tok, app_id = _fiber(volt)
    _complete(volt["c"], tok, app_id)
    me = _me(volt, tok)
    assert [a["project"]["key"] for a in me["applications"]] == ["aca"]
    assert me["applications"][0]["status"] == "draft" and me["applications"][0]["next_action"]
    assert volt["c"].get("/volt/rep/%s/applications/%s" % (SLUG, app_id), headers=tok).status_code == 200  # data kept
    assert _handoff(volt, tok).status_code == 200


def test_handoff_requires_auth_and_profile(volt):
    assert volt["c"].post("/volt/rep/%s/fiber-onboarding/click" % SLUG).status_code in (401, 403)
