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
    a = [x for x in me["applications"] if x["id"] == app_id][0]
    assert a["status"] == "draft" and a["fiber_onboarding"]["available"]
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
    fo = [a for a in me["applications"] if a["id"] == app_id][0]["fiber_onboarding"]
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
    assert [a for a in me["applications"] if a["id"] == app_id][0]["fiber_onboarding"]["link_clicked"] is True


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
    fo = [a for a in me["applications"] if a["id"] == app_id][0]["fiber_onboarding"]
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


# ── DEV-12: Apply goes straight to Fiber Sales; no applicant-facing application ──
def _handoff(volt, tok):
    return volt["c"].post("/volt/rep/%s/fiber-sales/click" % SLUG, headers=tok)


def _fiber_rows(volt, email):
    return [x for x in _tracker(volt)["rows"] if x["email"] == email]


def test_fresh_signup_hands_off_without_any_application(volt):
    b, tok, out = volt["register"]()                       # account registration (ACA draft is the registration seed)
    r = _handoff(volt, tok)
    assert r.status_code == 200 and r.json()["url"] == URL
    r = _handoff(volt, tok)                                # revisit
    assert r.status_code == 200 and r.json()["url"] == URL
    row = _fiber_rows(volt, b["email"])[0]
    assert row["click_count"] == 2 and row["first_click_at"] and row["last_click_at"]
    assert row["status"] == "not_confirmed"                # a click is never completion
    me = volt["c"].get("/volt/rep/%s/me" % SLUG, headers=tok).json()
    fa = [a for a in me["applications"] if a["project"]["key"] == "fiber"]
    assert len(fa) == 1                                    # idempotent internal record


def test_signed_in_user_with_no_fiber_record_can_click_and_is_unauthenticated_blocked(volt):
    _, tok, _ = volt["register"]()
    me = volt["c"].get("/volt/rep/%s/me" % SLUG, headers=tok).json()
    assert not [a for a in me["applications"] if a["project"]["key"] == "fiber"]
    assert _handoff(volt, tok).status_code == 200
    assert volt["c"].post("/volt/rep/%s/fiber-sales/click" % SLUG).status_code in (401, 403)


def test_legacy_fiber_draft_is_not_solicited_and_history_kept(volt):
    b, tok, app_id = _fiber(volt)
    me = volt["c"].get("/volt/rep/%s/me" % SLUG, headers=tok).json()
    a = [x for x in me["applications"] if x["id"] == app_id][0]
    assert a["status"] == "draft"                          # historical record untouched
    assert a["next_action"]["kind"] == "fiber_sales" and a["next_action"]["remaining"] == []
    assert a["zoom"]["state"] == "waiting" and a["documents"] == []
    assert not [d for d in me["document_requests"] if d.get("application_id") == app_id]
    assert _handoff(volt, tok).status_code == 200
    assert _fiber_rows(volt, b["email"])[0]["click_count"] == 1


def test_aca_application_workflow_unaffected(volt):
    _, tok, out = volt["register"]()
    me = volt["c"].get("/volt/rep/%s/me" % SLUG, headers=tok).json()
    a = [x for x in me["applications"] if x["id"] == out["application_id"]][0]
    assert a["project"]["key"] == "aca" and a["status"] == "draft"
    assert a["next_action"]["kind"] != "fiber_sales" and "fiber_onboarding" not in a
