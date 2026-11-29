# -*- coding: utf-8 -*-
"""DEV-9: Fiber D2D Sales external-onboarding handoff, click tracking, manual verification."""
from app.models.volt_models import VoltApplication, VoltAuditEvent
from app.services.volt import onboarding

from tests.test_volt_recruiting import SLUG, H, _complete, _no_required_docs, volt  # noqa: F401


def _fiber_ready(volt):
    _no_required_docs(volt)
    b, tok, out = volt["register"](project_key="fiber")
    return b, tok, out["application_id"]


def _submit_fiber(volt, tok, app_id):
    from tests.test_volt_recruiting import ANSWERS, HIRING
    c = volt["c"]
    assert c.put("/volt/rep/%s/hiring-profile" % SLUG, headers=tok, json=HIRING).status_code == 200
    assert c.put("/volt/rep/%s/applications/%s/answers" % (SLUG, app_id), headers=tok,
                 json={"answers": ANSWERS["fiber"]}).status_code == 200
    assert c.post("/volt/rep/%s/applications/%s/submit" % (SLUG, app_id), headers=tok).status_code == 200


def _click(c, tok, app_id):
    return c.post("/volt/rep/%s/applications/%s/onboarding/continue" % (SLUG, app_id), headers=tok)


def test_exact_url_and_click_tracking_without_refresh_inflation(volt):
    c = volt["c"]
    _, tok, app_id = _fiber_ready(volt)
    assert onboarding.ONBOARDING_URL == "https://www.fibersales.co/apply?m=cmqaavele000104kvocj9aksw"
    # Draft application: not ready yet, nothing recorded.
    r = _click(c, tok, app_id)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "application_not_ready"
    _submit_fiber(volt, tok, app_id)
    # Reloading the dashboard / application never records a click.
    for _ in range(3):
        me = c.get("/volt/rep/%s/me" % SLUG, headers=tok).json()
        c.get("/volt/rep/%s/applications/%s" % (SLUG, app_id), headers=tok)
    ob = me["applications"][0]["onboarding"]
    assert ob["click_count"] == 0 and ob["link_clicked"] is False and ob["verification"] == "not_confirmed"
    r1 = _click(c, tok, app_id)
    assert r1.status_code == 200 and r1.json()["url"] == onboarding.ONBOARDING_URL
    r2 = _click(c, tok, app_id)
    ob = r2.json()["onboarding"]
    assert ob["click_count"] == 2 and ob["first_click_at"] and ob["last_click_at"]
    me = c.get("/volt/rep/%s/me" % SLUG, headers=tok).json()
    assert me["applications"][0]["onboarding"]["click_count"] == 2
    # A click never verifies anything.
    assert me["applications"][0]["onboarding"]["verification"] == "not_confirmed"


def test_click_requires_sign_in_and_own_fiber_application(volt):
    c = volt["c"]
    _, tok, app_id = _fiber_ready(volt)
    _submit_fiber(volt, tok, app_id)
    assert c.post("/volt/rep/%s/applications/%s/onboarding/continue" % (SLUG, app_id)).status_code in (401, 403)
    _, other_tok, _ = volt["register"](project_key="fiber")
    assert _click(c, other_tok, app_id).status_code == 404
    _, aca_tok, aca_out = volt["register"](project_key="aca")
    assert _click(c, aca_tok, aca_out["application_id"]).status_code == 404


def test_applicant_cannot_confirm_and_staff_can_with_audit(volt):
    c, db, org = volt["c"], volt["db"], volt["org"]
    b, tok, app_id = _fiber_ready(volt)
    _submit_fiber(volt, tok, app_id)
    _click(c, tok, app_id)
    url = "/volt/ops/%s/applications/%s/onboarding" % (org.id, app_id)
    assert c.post(url, headers=tok, json={"status": "confirmed"}).status_code == 403
    assert c.get("/volt/ops/%s/onboarding/fiber" % org.id, headers=tok).status_code == 403
    assert c.post(url, headers=H(db, volt["viewer"]), json={"status": "confirmed"}).status_code == 403
    assert c.post(url, headers=H(db, volt["outsider"]), json={"status": "confirmed"}).status_code in (403, 404)
    assert c.post(url, headers=H(db, volt["staff"]), json={"status": "bogus"}).status_code == 400
    r = c.post(url, headers=H(db, volt["staff"]), json={"status": "confirmed", "note": "Seen in Fiber Sales dashboard"})
    assert r.status_code == 200 and r.json()["verification"] == "confirmed"
    t = c.get("/volt/ops/%s/onboarding/fiber" % org.id, headers=H(db, volt["staff"])).json()
    assert t["metrics"] == {"registered": 1, "clicked": 1, "clicks": 1, "confirmed": 1}
    row = t["rows"][0]
    assert row["email"] == b["email"] and row["phone"] == b["phone"] and row["name"] == "Pat Applicant"
    assert row["city"] == "Dallas" and row["state"] == "TX"
    assert row["verified_by"] == volt["staff"].full_name and row["verified_at"]
    assert row["verification_note"] == "Seen in Fiber Sales dashboard"
    assert row["click_count"] == 1 and row["first_click_at"] and row["last_click_at"]
    # Applicant sees the status but not the staff note or who confirmed.
    ob = c.get("/volt/rep/%s/me" % SLUG, headers=tok).json()["applications"][0]["onboarding"]
    assert ob["verification"] == "confirmed" and "verification_note" not in ob and "verified_by_user_id" not in ob
    # Reverting is possible and recorded.
    c.post(url, headers=H(db, volt["staff"]), json={"status": "not_confirmed", "note": "Mistake"})
    ev = db.query(VoltAuditEvent).filter(VoltAuditEvent.entity_id == app_id,
                                         VoltAuditEvent.entity_type == "fiber_onboarding").all()
    assert [e.action for e in ev].count("verification") == 2


def test_tracker_is_tenant_scoped_and_aca_untouched(volt):
    c, db, org = volt["c"], volt["db"], volt["org"]
    _, tok, app_id = _fiber_ready(volt)
    _submit_fiber(volt, tok, app_id)
    volt["register"](project_key="aca")
    assert c.get("/volt/ops/%s/onboarding/fiber" % volt["other"].id, headers=H(db, volt["staff"])).status_code == 403
    t = c.get("/volt/ops/%s/onboarding/fiber" % org.id, headers=H(db, volt["staff"])).json()
    assert len(t["rows"]) == 1 and t["rows"][0]["opportunity"] == "Fiber D2D Sales"
    aca = db.query(VoltApplication).filter(VoltApplication.id != app_id).first()
    assert c.post("/volt/ops/%s/applications/%s/onboarding" % (org.id, aca.id), headers=H(db, volt["staff"]),
                  json={"status": "confirmed"}).status_code == 404
