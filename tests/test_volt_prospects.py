# -*- coding: utf-8 -*-
"""VOLT recruiting prospects (2026-12-15): owner-preview campaign lists of
people known only by a name and phone. Synthetic numbers only (555-01xx)."""
import base64
import gzip
import json

from app.models.volt_models import VoltApplication, VoltProspect, VoltRep
from app.services.volt import prospects as P
from tests.test_volt_recruiting import H, volt  # noqa: F401  (fixture import)

LIST = "Test Group - Fiber and Pest"
ROWS = [
    {"name": "Alpha Tester", "profile_name": "Ready", "phone": "+1 (214) 555-0101"},
    {"name": "(no name)", "phone": "214-555-0102"},
    {"name": "", "phone": "12145550103"},
    {"name": "Dup Tester", "phone": "(214) 555-0101"},       # same phone as the first row
    {"name": "No Phone", "phone": "saved in your phone"},
]


def _base(volt):
    return "/volt/ops/%s/prospects" % volt["org"].id


def _import(volt, who, **kw):
    body = dict({"list_name": LIST, "source": "WhatsApp group", "rows": ROWS}, **kw)
    return volt["c"].post(_base(volt) + "/import", headers=H(volt["db"], who), json=body)


def test_owner_imports_into_its_own_campaign_and_dedupes(volt):
    r = _import(volt, volt["god"])
    assert r.status_code == 200, r.text
    assert r.json() == {"list_name": LIST, "added": 3, "already_in_campaign": 1, "no_phone": 1}
    again = _import(volt, volt["god"]).json()
    assert again["added"] == 0 and again["already_in_campaign"] == 4
    other = _import(volt, volt["god"], list_name="Another list").json()
    assert other["added"] == 3                                 # a different campaign keeps its own copy
    lists = volt["c"].get(_base(volt) + "/lists", headers=H(volt["db"], volt["god"])).json()["items"]
    assert {x["list_name"]: x["total"] for x in lists} == {LIST: 3, "Another list": 3}
    items = volt["c"].get(_base(volt), headers=H(volt["db"], volt["god"]), params={"list": LIST}).json()["items"]
    assert [x["phone"] for x in items] == ["+1 (214) 555-0101", "+1 (214) 555-0102", "+1 (214) 555-0103"]
    assert items[0]["name"] == "Alpha Tester" and items[1]["name"] is None and items[0]["status"] == "new"


def test_prospects_are_not_applicants(volt):
    db = volt["db"]
    reps, apps = db.query(VoltRep).count(), db.query(VoltApplication).count()
    _import(volt, volt["god"])
    assert db.query(VoltRep).count() == reps and db.query(VoltApplication).count() == apps


def test_owner_preview_only(volt):
    c, db = volt["c"], volt["db"]
    _import(volt, volt["god"])
    for who in (volt["staff"], volt["viewer"], volt["outsider"]):
        assert _import(volt, who).status_code == 403
        assert c.get(_base(volt) + "/lists", headers=H(db, who)).status_code == 403
        assert c.get(_base(volt), headers=H(db, who)).status_code == 403
    pid = db.query(VoltProspect).first().id
    assert c.patch(_base(volt) + "/" + pid, headers=H(db, volt["staff"]), json={"status": "contacted"}).status_code == 403


def test_update_status_interest_notes_and_search(volt):
    c, db = volt["c"], volt["db"]
    _import(volt, volt["god"])
    pid = db.query(VoltProspect).filter_by(name="Alpha Tester").one().id
    r = c.patch(_base(volt) + "/" + pid, headers=H(db, volt["god"]),
                json={"status": "interested", "interest": "pest", "d2d_experience": "yes", "notes": "Call after 5"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["status"] == "interested" and out["interest"] == "pest" and out["contacted_at"]
    assert c.patch(_base(volt) + "/" + pid, headers=H(db, volt["god"]), json={"status": "bogus"}).status_code == 400
    found = c.get(_base(volt), headers=H(db, volt["god"]), params={"q": "alpha"}).json()["items"]
    assert [x["id"] for x in found] == [pid]
    by_phone = c.get(_base(volt), headers=H(db, volt["god"]), params={"q": "555-0102"}).json()["items"]
    assert len(by_phone) == 1
    lists = c.get(_base(volt) + "/lists", headers=H(db, volt["god"])).json()["items"]
    assert lists[0]["by_status"] == {"interested": 1, "new": 2}


def test_each_tenant_sees_only_its_own_lists(volt):
    c, db = volt["c"], volt["db"]
    r = c.post("/volt/ops/%s/prospects/import" % volt["other"].id, headers=H(db, volt["god"]),
               json={"list_name": "Other tenant list", "rows": ROWS})
    assert r.status_code == 200, r.text
    _import(volt, volt["god"])
    mine = c.get(_base(volt) + "/lists", headers=H(db, volt["god"])).json()["items"]
    assert [x["list_name"] for x in mine] == [LIST]
    assert c.get(_base(volt), headers=H(db, volt["other_staff"])).status_code == 403
    pid = db.query(VoltProspect).filter_by(organization_id=volt["other"].id).first().id
    assert c.patch(_base(volt) + "/" + pid, headers=H(db, volt["god"]), json={"notes": "x"}).status_code == 404


def test_env_import_is_idempotent_and_never_raises(volt, monkeypatch):
    db = volt["db"]
    payload = {"organization_id": volt["org"].id, "list_name": LIST, "source": "WhatsApp group", "rows": ROWS}
    monkeypatch.setenv(P.ENV_IMPORT, base64.b64encode(gzip.compress(json.dumps(payload).encode())).decode())
    assert P.import_from_env(db)["added"] == 3
    assert P.import_from_env(db)["added"] == 0
    monkeypatch.setenv(P.ENV_IMPORT, "not-base64!!")
    assert P.import_from_env(db) is None
    monkeypatch.delenv(P.ENV_IMPORT)
    assert P.import_from_env(db) is None


def test_platform_login_sees_preview_but_other_staff_do_not(volt, monkeypatch):
    from tests.test_volt_recruiting import _user
    c, db = volt["c"], volt["db"]
    platform = _user(db, "org_admin", volt["org"], "org_admin")
    platform.email = "platform@evosyspro.live"
    db.commit()
    assert _import(volt, platform).status_code == 200
    home = lambda who: c.get("/volt/ops/%s" % volt["org"].id, headers=H(db, who)).json()["prospects"]
    assert home(platform) is True and home(volt["god"]) is True
    assert home(volt["staff"]) is False and home(volt["viewer"]) is False
    monkeypatch.setenv("VOLT_PROSPECTS_FOR_ALL", "1")
    assert home(volt["staff"]) is True and home(volt["viewer"]) is False
