# -*- coding: utf-8 -*-
"""VOLT Instagram outreach (2026-11-29).

Light, manual outreach: import handles, work a batch, mark each one. Owner
preview until the owner turns on staff visibility. Synthetic handles only.
"""
from app.models.volt_models import VoltSocialProspect
from app.services.volt import ig_outreach as IG
from tests.test_volt_recruiting import H, volt  # noqa: F401  (fixture import)


def _b(volt):
    return "/volt/ops/%s/ig-outreach" % volt["org"].id


def test_parse_lines_handles_links_names_and_junk():
    good, bad = IG.parse_lines(
        "@Foo.Bar, Foo Bar\nhttps://www.instagram.com/kyle_fuchs_/?hl=en\n"
        "a, b c\njoe\tJoe Smith\n!!bad\ninstagram.com/p/xyz\n\n")
    assert ("foo.bar", "Foo Bar") in good
    assert ("kyle_fuchs_", None) in good
    assert ("joe", "Joe Smith") in good
    assert {"a", "b", "c"} <= {h for h, _ in good}
    assert "!!bad" in bad and "instagram.com/p/xyz" in bad


def test_owner_preview_hides_from_staff_until_turned_on(volt):
    c, db = volt["c"], volt["db"]
    home = c.get("/volt/ops/%s" % volt["org"].id, headers=H(db, volt["staff"])).json()
    assert home["ig_outreach"] is False
    assert c.get(_b(volt), headers=H(db, volt["staff"])).status_code == 404
    assert c.get(_b(volt), headers=H(db, volt["god"])).status_code == 200
    # Staff can't flip visibility; the owner can.
    r = c.put(_b(volt) + "/settings", headers=H(db, volt["god"]), json={"staff_visible": True})
    assert r.status_code == 200 and r.json()["settings"]["staff_visible"] is True
    assert c.get(_b(volt), headers=H(db, volt["staff"])).status_code == 200
    r = c.put(_b(volt) + "/settings", headers=H(db, volt["staff"]), json={"staff_visible": False})
    assert r.status_code == 403
    # Viewers read but can't write; outsiders and other tenants get nothing.
    assert c.get(_b(volt), headers=H(db, volt["viewer"])).status_code == 200
    assert c.post(_b(volt) + "/import", headers=H(db, volt["viewer"]), json={"text": "x1"}).status_code == 403
    assert c.get(_b(volt), headers=H(db, volt["outsider"])).status_code == 403
    assert c.get(_b(volt), headers=H(db, volt["other_staff"])).status_code == 403


def test_import_dedupes_and_batch_and_status_flow(volt):
    c, db, god = volt["c"], volt["db"], volt["god"]
    r = c.post(_b(volt) + "/import", headers=H(db, god),
               json={"text": "one_a\n@One_A\ntwo.b, Two Bee\nthree_c\nfour_d\n%%%", "source": "test list"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["added"] == 4 and out["already"] == 0 and out["rejected_count"] == 1
    # Re-import: nothing new, and a missing name gets filled.
    out = c.post(_b(volt) + "/import", headers=H(db, god), json={"text": "one_a, Juan Alvarez"}).json()
    assert out["added"] == 0 and out["already"] == 1 and out["names_filled"] == 1

    c.put(_b(volt) + "/settings", headers=H(db, god),
          json={"template": "Hi {first_name} ({handle}), want to hear about VOLT?", "batch_size": 5})
    b = c.get(_b(volt) + "/batch", headers=H(db, god), params={"size": 5}).json()
    assert [x["handle"] for x in b["items"]][:1] == ["one_a"] and len(b["items"]) == 4
    first = b["items"][0]
    assert first["message"] == "Hi Juan (@one_a), want to hear about VOLT?"
    assert first["dm_url"] == "https://ig.me/m/one_a"

    r = c.post(_b(volt) + "/prospects/%s/status" % first["id"], headers=H(db, god), json={"status": "sent"})
    assert r.status_code == 200 and r.json()["status"] == "sent" and r.json()["sent_at"]
    s = c.get(_b(volt), headers=H(db, god)).json()
    assert s["counts"]["sent"] == 1 and s["counts"]["new"] == 3 and s["sent_last_24h"] == 1
    # The worked person leaves the batch.
    b = c.get(_b(volt) + "/batch", headers=H(db, god), params={"size": 5}).json()
    assert "one_a" not in [x["handle"] for x in b["items"]]
    # Bad status, wrong tenant id.
    assert c.post(_b(volt) + "/prospects/%s/status" % first["id"], headers=H(db, god),
                  json={"status": "bogus"}).status_code == 400
    other = "/volt/ops/%s/ig-outreach/prospects/%s/status" % (volt["other"].id, first["id"])
    assert c.post(other, headers=H(db, volt["other_staff"]), json={"status": "new"}).status_code in (403, 404)

    lst = c.get(_b(volt) + "/prospects", headers=H(db, god), params={"status": "sent"}).json()
    assert lst["count"] == 1 and lst["items"][0]["handle"] == "one_a"
    lst = c.get(_b(volt) + "/prospects", headers=H(db, god), params={"q": "bee"}).json()
    assert [x["handle"] for x in lst["items"]] == ["two.b"]
    assert db.query(VoltSocialProspect).filter(VoltSocialProspect.organization_id == volt["other"].id).count() == 0


def test_settings_validation(volt):
    c, db, god = volt["c"], volt["db"], volt["god"]
    assert c.put(_b(volt) + "/settings", headers=H(db, god), json={"template": "  "}).status_code == 400
    assert c.put(_b(volt) + "/settings", headers=H(db, god), json={"batch_size": 7}).status_code == 400
    r = c.put(_b(volt) + "/settings", headers=H(db, god), json={"batch_size": 15})
    assert r.status_code == 200 and r.json()["settings"]["batch_size"] == 15


def test_platform_login_always_sees_it_and_can_switch_it(volt):
    """God Mode and platform@evosyspro.live are always on top."""
    c, db = volt["c"], volt["db"]
    plat = volt["staff"]
    plat.email = "platform@evosyspro.live"
    db.commit()
    home = c.get("/volt/ops/%s" % volt["org"].id, headers=H(db, plat)).json()
    assert home["ig_outreach"] is True
    s = c.get(_b(volt), headers=H(db, plat)).json()
    assert s["can_change_visibility"] is True
    assert c.put(_b(volt) + "/settings", headers=H(db, plat), json={"staff_visible": True}).status_code == 200
    # A login with no VOLT access at all still gets nothing, platform email or not.
    out = volt["outsider"]
    out.email = "someone@example.test"
    db.commit()
    assert c.get(_b(volt), headers=H(db, out)).status_code == 403
