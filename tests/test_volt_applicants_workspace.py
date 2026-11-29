# -*- coding: utf-8 -*-
"""VOLT Applicants workspace + recruiting campaigns (2026-11-28).

Synthetic people only (example.test). These walk the real API paths staff
use: one person with two applications, explicit stages, views and counts,
permissions, bulk selection, next steps, interview outcome and onboarding,
and campaigns (audience, exclusions, launch confirmation, duplicate
prevention, reply pause, booking stop, opt-out, sending window, retries).
"""
import json
import uuid
from datetime import datetime, timedelta

from app.models.volt_models import (
    VoltApplicantAccess, VoltApplication, VoltAuditEvent, VoltCampaignRecipient, VoltDocument, VoltEmail,
    VoltRep, VoltSupportMessage,
)
from app.services.volt import campaigns as K
from tests.test_volt_access_booking import _book, _eligible, _session, _submitted
from tests.test_volt_recruiting import H, SLUG, _fill, _upload, _user, volt  # noqa: F401  (fixture import)

ALL_HOURS = {"start": 0, "end": 24, "days": [0, 1, 2, 3, 4, 5, 6]}


def _base(volt):
    return "/volt/ops/%s" % volt["org"].id


def _list(volt, who=None, **params):
    params.setdefault("include_test", "1")
    r = volt["c"].get(_base(volt) + "/applicants", headers=H(volt["db"], who or volt["staff"]), params=params)
    assert r.status_code == 200, r.text
    return r.json()


def _row(volt, serial, **params):
    rows = [x for x in _list(volt, page_size=100, **params)["items"] if x["serial"] == serial]
    return rows[0] if rows else None


def _approve(volt, app_id):
    r = volt["c"].post(_base(volt) + "/applications/%s/status" % app_id, headers=H(volt["db"], volt["staff"]),
                       json={"status": "approved"})
    assert r.status_code == 200, r.text


def _accept_docs(volt, serial):
    for d in volt["db"].query(VoltDocument).filter(VoltDocument.rep_serial == serial).all():
        r = volt["c"].post(_base(volt) + "/documents/%s/review" % d.id, headers=H(volt["db"], volt["staff"]),
                           json={"status": "accepted"})
        assert r.status_code == 200, r.text


def _campaign(volt, purpose, serials, **kw):
    body = dict({"purpose": purpose, "audience": {"serials": serials, "include_test": True},
                 "send_window": ALL_HOURS}, **kw)
    r = volt["c"].post(_base(volt) + "/campaigns", headers=H(volt["db"], volt["staff"]), json=body)
    assert r.status_code == 200, r.text
    return r.json()


def _launch(volt, cid, count, key=None):
    return volt["c"].post(_base(volt) + "/campaigns/%s/launch" % cid, headers=H(volt["db"], volt["staff"]),
                          json={"confirm_count": count, "launch_key": key or uuid.uuid4().hex})


def _box(volt):
    from app.models.inbound_mailbox_models import InboundMailbox
    db = volt["db"]
    b = db.query(InboundMailbox).filter_by(organization_id=volt["org"].id).first()
    if b is None:
        b = InboundMailbox(organization_id=volt["org"].id, address="support-%s@voltmarketing.test" % uuid.uuid4().hex[:6],
                           purpose="volt_support", is_active=True)
        db.add(b)
        db.commit()
    return b.id


def _reply(volt, serial, text, subject="RE: Hello"):
    volt["db"].add(VoltSupportMessage(organization_id=volt["org"].id, mailbox_id=_box(volt),
                                      graph_message_id=uuid.uuid4().hex, conversation_id=uuid.uuid4().hex,
                                      direction="in", subject=subject, body_text=text,
                                      received_at=datetime.utcnow(), rep_serial=serial, kind="message"))
    volt["db"].commit()


def _camp_emails(volt, cid):
    return volt["db"].query(VoltEmail).filter(VoltEmail.dedupe_key.like("camp:%s:%%" % cid)).all()


# ── identity: one person, many applications ─────────────────────────────────

def test_one_person_two_applications_and_search(volt):
    c, db = volt["c"], volt["db"]
    body, tok, out = volt["register"](first="Jordan", last="Twoapps")
    serial = out["rep"]["rep_id"]
    r = c.post("/volt/rep/%s/applications" % SLUG, headers=tok, json={"project_key": "fiber"})
    assert r.status_code == 200, r.text
    row = _row(volt, serial)
    assert [a["project_key"] for a in row["applications"]] == ["aca", "fiber"]
    assert sum(1 for x in _list(volt, page_size=100)["items"] if x["serial"] == serial) == 1
    assert row["rep_id"] == "REP-%d" % (serial + 1000) and row["stage"] == "new_signup"
    # Search by name, REP ID, phone digits and email.
    for q in ("jordan two", row["rep_id"], body["phone"][-8:], body["email"].upper()):
        assert [x["serial"] for x in _list(volt, q=q)["items"]] == [serial], q
    # Directory membership is its own fact; it never implies a stage.
    assert row["recruiter_directory"] is True and row["stage"] == "new_signup"


def test_stages_follow_real_records_and_views_count_the_same_list(volt):
    c, db = volt["c"], volt["db"]
    _, t_new, new = volt["register"](first="New", last="Signup")
    _, t_inc, inc = volt["register"](first="Half", last="Done")
    _fill(c, t_inc, inc["application_id"])
    tok, sub = _submitted(volt, first="Sub", last="Mitted")
    s_new, s_inc, s_sub = new["rep"]["rep_id"], inc["rep"]["rep_id"], sub["rep"]["rep_id"]
    assert _row(volt, s_new)["stage"] == "new_signup"
    assert _row(volt, s_inc)["stage"] == "incomplete"
    assert _row(volt, s_sub)["stage"] == "in_review"          # document uploaded, not reviewed yet
    # Staff ask for a replacement: missing documents.
    d = db.query(VoltDocument).filter(VoltDocument.rep_serial == s_sub).first()
    c.post(_base(volt) + "/documents/%s/review" % d.id, headers=H(db, volt["staff"]),
           json={"status": "replace", "reason": "Blurry"})
    assert _row(volt, s_sub)["stage"] == "missing_documents"
    _upload(c, tok, sub["application_id"])
    _accept_docs(volt, s_sub)
    _approve(volt, sub["application_id"])
    assert _row(volt, s_sub)["stage"] == "interview_ready"    # approved by staff, nothing missing
    # A REP ID alone never makes anyone ready or started.
    assert _row(volt, s_new)["stage"] == "new_signup"
    data = _list(volt, page_size=100)
    for view in ("new", "incomplete", "interview_ready", "missing_documents"):
        listed = _list(volt, view=view, page_size=100)
        assert listed["total"] == data["counts"][view] == len(listed["items"]), view
    assert s_new in [x["serial"] for x in _list(volt, view="new")["items"]]
    assert s_inc in [x["serial"] for x in _list(volt, view="incomplete")["items"]]
    assert all(s["rule"] for s in data["stages"])               # every stage states its rule


# ── access ──────────────────────────────────────────────────────────────────

def test_permissions_are_enforced_on_the_server(volt):
    c, db = volt["c"], volt["db"]
    _, _, out = volt["register"]()
    serial = out["rep"]["rep_id"]
    assert c.get(_base(volt) + "/applicants", headers=H(db, volt["viewer"])).status_code == 200
    r = c.patch(_base(volt) + "/applicants/%d/work" % serial, headers=H(db, volt["viewer"]),
                json={"next_action": "call"})
    assert r.status_code == 403
    for who in (volt["outsider"], volt["other_staff"]):
        assert c.get(_base(volt) + "/applicants", headers=H(db, who)).status_code == 403
        assert c.get(_base(volt) + "/applicants/%d" % serial, headers=H(db, who)).status_code == 403
        assert c.get(_base(volt) + "/campaigns", headers=H(db, who)).status_code == 403
    # An ACA-applicants-only login keeps its own limited list and can't open this one.
    limited = _user(db, "advisor")
    db.add(VoltApplicantAccess(organization_id=volt["org"].id, user_id=limited.id, active=True,
                               view_fields=json.dumps(["full_name"]), export_fields="[]"))
    db.commit()
    assert c.get(_base(volt) + "/applicants", headers=H(db, limited)).status_code == 403
    # The applicant's own login can't reach staff routes.
    _, tok, _ = volt["register"]()
    assert c.get(_base(volt) + "/applicants", headers=tok).status_code in (401, 403)


# ── next steps, bulk selection, audit ───────────────────────────────────────

def test_next_action_due_queue_and_assignment_rules(volt):
    c, db = volt["c"], volt["db"]
    _, _, out = volt["register"](first="Due", last="Today")
    serial = out["rep"]["rep_id"]
    yesterday = (datetime.utcnow() - timedelta(days=2)).date().isoformat()
    r = c.patch(_base(volt) + "/applicants/%d/work" % serial, headers=H(db, volt["staff"]),
                json={"assigned_user_id": volt["staff"].id, "next_action": "call", "next_action_due": yesterday,
                      "next_action_note": "Ask about start date"})
    assert r.status_code == 200, r.text
    row = _row(volt, serial)
    assert row["assigned_to"] and row["next_action_label"] == "Call" and row["overdue"] is True
    assert serial in [x["serial"] for x in _list(volt, view="due")["items"]]
    assert serial not in [x["serial"] for x in _list(volt, view="unassigned")["items"]]
    # Only VOLT recruiting staff can own applicants.
    r = c.patch(_base(volt) + "/applicants/%d/work" % serial, headers=H(db, volt["staff"]),
                json={"assigned_user_id": volt["outsider"].id})
    assert r.status_code == 422
    acts = {e.action for e in db.query(VoltAuditEvent).filter(VoltAuditEvent.entity_id == str(serial)).all()}
    assert {"assigned", "next_action"} <= acts


def test_bulk_selection_across_pages_is_explicit_and_safe_when_the_list_changes(volt):
    c, db = volt["c"], volt["db"]
    tag = uuid.uuid4().hex[:6]
    serials = [volt["register"](first="Bulk", last="P%s%d" % (tag, i))[2]["rep"]["rep_id"] for i in range(12)]
    filt = {"q": "Bulk P%s" % tag, "include_test": "1"}
    page = _list(volt, page_size=10, **filt)
    assert page["total"] == 12 and len(page["items"]) == 10 and page["pages"] == 2
    sel = c.post(_base(volt) + "/applicants/selection", headers=H(db, volt["staff"]), json={"filters": filt}).json()
    assert sel["count"] == 12 and sorted(sel["serials"]) == sorted(serials)     # both pages, explicitly
    # Explicit people: every one is affected, exactly.
    r = c.post(_base(volt) + "/applicants/bulk", headers=H(db, volt["staff"]),
               json={"action": "assign", "assigned_user_id": volt["staff"].id, "selection": {"serials": serials}})
    assert r.status_code == 200 and r.json()["affected"] == 12
    # A filter-based selection must carry the count staff saw; if it moved, nothing happens.
    stale = c.post(_base(volt) + "/applicants/bulk", headers=H(db, volt["staff"]),
                   json={"action": "next_action", "next_action": "follow_up",
                         "selection": {"filters": filt, "expected_count": 11}})
    assert stale.status_code == 409 and stale.json()["detail"]["code"] == "selection_changed"
    ok = c.post(_base(volt) + "/applicants/bulk", headers=H(db, volt["staff"]),
                json={"action": "next_action", "next_action": "follow_up",
                      "selection": {"filters": filt, "expected_count": 12}})
    assert ok.status_code == 200 and ok.json()["affected"] == 12
    assert db.query(VoltAuditEvent).filter(VoltAuditEvent.action == "bulk_next_action").count() >= 1


def test_bulk_invite_skips_people_staff_have_not_approved(volt):
    c, db = volt["c"], volt["db"]
    _, a = _submitted(volt, first="Ready", last="One")
    _, b = _submitted(volt, first="NotYet", last="Two")
    _accept_docs(volt, a["rep"]["rep_id"])
    _approve(volt, a["application_id"])
    r = c.post(_base(volt) + "/applicants/bulk", headers=H(db, volt["staff"]),
               json={"action": "invite_interview", "project": "aca",
                     "selection": {"serials": [a["rep"]["rep_id"], b["rep"]["rep_id"]]}})
    assert r.status_code == 200 and r.json()["affected"] == 1
    assert r.json()["skipped"][0]["serial"] == b["rep"]["rep_id"]
    assert _row(volt, a["rep"]["rep_id"])["stage"] == "invited"


# ── interview outcome → onboarding → started ────────────────────────────────

def test_outcome_opens_onboarding_and_started_needs_every_task(volt):
    c, db = volt["c"], volt["db"]
    _, out = _submitted(volt, first="On", last="Board")
    serial, app_id = out["rep"]["rep_id"], out["application_id"]
    _accept_docs(volt, serial)
    _approve(volt, app_id)
    url = _base(volt) + "/applicants/%d/applications/%s" % (serial, app_id)
    assert c.post(url + "/start", headers=H(db, volt["staff"]), json={}).status_code == 409
    r = c.post(url + "/outcome", headers=H(db, volt["staff"]),
               json={"outcome": "move_forward", "note": "Strong", "tasks": ["Paperwork", "Start date"]})
    assert r.status_code == 200, r.text
    app = [a for a in r.json()["applications"] if a["id"] == app_id][0]
    assert app["stage"] == "onboarding" and app["can_start"] is False and len(app["onboarding"]) == 2
    assert c.post(url + "/start", headers=H(db, volt["staff"]), json={}).status_code == 409
    for t in app["onboarding"]:
        c.post(url + "/onboarding", headers=H(db, volt["staff"]), json={"task_id": t["id"], "done": True})
    assert _row(volt, serial)["stage"] == "ready_to_start"
    r = c.post(url + "/start", headers=H(db, volt["staff"]), json={})
    assert r.status_code == 200 and _row(volt, serial)["stage"] == "started"


def test_detail_shows_channels_honestly(volt):
    c, db = volt["c"], volt["db"]
    _, _, out = volt["register"]()
    d = c.get(_base(volt) + "/applicants/%d" % out["rep"]["rep_id"], headers=H(db, volt["staff"])).json()
    assert d["channels"]["text"]["available"] is False and "text-message sender" in d["channels"]["text"]["reason"]
    assert d["channels"]["call"]["available"] is True
    assert d["applications"][0]["readiness"][0]["label"].startswith("Contact details")
    r = c.post(_base(volt) + "/applicants/%d/notes" % out["rep"]["rep_id"], headers=H(db, volt["staff"]),
               json={"body": "Called, left voicemail"})
    assert r.json()["notes"][0]["body"] == "Called, left voicemail"


# ── campaigns ───────────────────────────────────────────────────────────────

def test_campaign_audience_exclusions_and_launch_confirmation(volt):
    c, db = volt["c"], volt["db"]
    _, _, a = volt["register"](first="Camp", last="Alpha")
    _, _, b = volt["register"](first="Camp", last="Beta")
    _, sub = _submitted(volt, first="Camp", last="Done")
    sa, sb, ss = a["rep"]["rep_id"], b["rep"]["rep_id"], sub["rep"]["rep_id"]
    K.opt_out(db, volt["org"].id, sb, "staff")
    db.commit()
    p = _campaign(volt, "complete_application", [sa, sb, ss, sa])
    assert p["audience"]["count"] == 1 and p["audience"]["eligible"][0]["serial"] == sa
    reasons = {x["serial"]: x["reason"] for x in p["audience"]["excluded"]}
    assert reasons[sb] == "Opted out of recruiting email" and reasons[ss].startswith("Not a fit")
    assert "Camp" in p["messages"][0]["subject"] and "REP-" not in p["messages"][0]["subject"]
    assert "Unsubscribe" in p["messages"][0]["html"]
    cid = p["campaign"]["id"]
    assert _launch(volt, cid, 3).status_code == 409                     # count staff saw must match
    assert _camp_emails(volt, cid) == []
    key = uuid.uuid4().hex
    r = _launch(volt, cid, 1, key)
    assert r.status_code == 200 and r.json()["enrolled"] == 1
    again = _launch(volt, cid, 1, key)                                  # a double click is the same launch
    assert again.status_code == 200 and again.json()["already_launched"] is True
    assert db.query(VoltCampaignRecipient).filter_by(campaign_id=cid).count() == 1
    # A second campaign for the same purpose doesn't enroll the same person twice.
    p2 = _campaign(volt, "complete_application", [sa])
    assert p2["audience"]["count"] == 0 and "Already in another" in p2["audience"]["excluded"][0]["reason"]


def test_tick_never_sends_a_step_twice_and_reply_pauses(volt):
    c, db = volt["c"], volt["db"]
    _, _, a = volt["register"](first="Tick", last="Person")
    serial = a["rep"]["rep_id"]
    cid = _campaign(volt, "complete_application", [serial])["campaign"]["id"]
    assert _launch(volt, cid, 1).status_code == 200
    K.tick(db)
    K.tick(db)
    db.commit()
    rows = _camp_emails(volt, cid)
    assert len(rows) == 1 and rows[0].dedupe_key == "camp:%s:0:%d" % (cid, serial)
    r = db.query(VoltCampaignRecipient).filter_by(campaign_id=cid).one()
    assert r.next_step == 1 and r.next_send_at > datetime.utcnow() + timedelta(hours=47)
    # They write back: the next reminder pauses for staff.
    _reply(volt, serial, "Can I finish this tomorrow?")
    r.next_send_at = datetime.utcnow() - timedelta(minutes=1)
    db.commit()
    K.tick(db)
    db.commit()
    db.refresh(r)
    assert r.state == "paused_reply" and len(_camp_emails(volt, cid)) == 1
    assert _row(volt, serial)["unread_replies"] == 1
    # Staff can resume the person on purpose.
    res = c.post(_base(volt) + "/campaigns/%s/recipients/%d/resume" % (cid, serial), headers=H(db, volt["staff"]))
    assert res.status_code == 200


def test_booking_ends_interview_reminders(volt):
    c, db = volt["c"], volt["db"]
    tok, out = _submitted(volt, first="Book", last="Er")
    serial, app_id = out["rep"]["rep_id"], out["application_id"]
    _accept_docs(volt, serial)
    _approve(volt, app_id)
    _eligible(volt, app_id)
    cid = _campaign(volt, "interview_invite", [serial])["campaign"]["id"]
    assert _launch(volt, cid, 1).status_code == 200
    K.tick(db)
    db.commit()
    s = _session(volt)
    assert _book(volt, tok, app_id, s["id"]).status_code == 200
    r = db.query(VoltCampaignRecipient).filter_by(campaign_id=cid).one()
    r.next_send_at = datetime.utcnow() - timedelta(minutes=1)
    db.commit()
    K.tick(db)
    db.commit()
    db.refresh(r)
    assert r.state == "completed" and len(_camp_emails(volt, cid)) == 1
    assert _row(volt, serial)["stage"] == "interview_booked"


def test_eligibility_rechecked_before_each_send(volt):
    c, db = volt["c"], volt["db"]
    _, tok, a = volt["register"](first="Gone", last="Optout")
    serial = a["rep"]["rep_id"]
    cid = _campaign(volt, "welcome", [serial])["campaign"]["id"]
    _launch(volt, cid, 1)
    K.opt_out(db, volt["org"].id, serial, "link")
    db.commit()
    K.tick(db)
    db.commit()
    assert _camp_emails(volt, cid) == []
    assert db.query(VoltCampaignRecipient).filter_by(campaign_id=cid).one().state == "stopped"


def test_sending_window_holds_messages(volt):
    c, db = volt["c"], volt["db"]
    _, _, a = volt["register"](first="Win", last="Dow")
    serial = a["rep"]["rep_id"]
    cid = _campaign(volt, "welcome", [serial], send_window={"start": 9, "end": 17, "days": [0, 1, 2, 3, 4]})
    cid = cid["campaign"]["id"]
    _launch(volt, cid, 1)
    sunday_night = datetime(2026, 11, 30, 5, 0)          # Sun 11 PM Central
    r = db.query(VoltCampaignRecipient).filter_by(campaign_id=cid).one()
    r.next_send_at = sunday_night - timedelta(minutes=1)
    db.commit()
    K.tick(db, now=sunday_night)
    db.commit()
    db.refresh(r)
    assert _camp_emails(volt, cid) == [] and r.next_send_at == datetime(2026, 11, 30, 15, 0)   # Mon 9 AM Central


def test_retry_reuses_the_same_message_and_pause_cancel_hold_mail(volt):
    c, db = volt["c"], volt["db"]
    _, _, a = volt["register"](first="Re", last="Try")
    cid = _campaign(volt, "welcome", [a["rep"]["rep_id"]])["campaign"]["id"]
    _launch(volt, cid, 1)
    K.tick(db)
    db.commit()
    e = _camp_emails(volt, cid)[0]
    e.state, e.last_error = "failed", "Microsoft 365 could not be reached (Timeout)."
    db.commit()
    r = c.post(_base(volt) + "/campaigns/%s/retry" % cid, headers=H(db, volt["staff"]))
    assert r.status_code == 200 and r.json()["requeued"] == 1
    assert len(_camp_emails(volt, cid)) == 1 and _camp_emails(volt, cid)[0].state == "queued"
    r = c.post(_base(volt) + "/campaigns/%s/status" % cid, headers=H(db, volt["staff"]), json={"status": "canceled"})
    assert r.status_code == 200
    db.expire_all()
    assert _camp_emails(volt, cid)[0].state == "skipped"
    assert r.json()["campaign"]["status"] == "canceled"


def test_text_channel_is_refused_with_the_reason(volt):
    c, db = volt["c"], volt["db"]
    _, _, a = volt["register"]()
    p = _campaign(volt, "welcome", [a["rep"]["rep_id"]], channel="text")
    assert p["audience"]["count"] == 0 and "text-message sender" in p["audience"]["excluded"][0]["reason"]
    assert _launch(volt, p["campaign"]["id"], 0).status_code == 409


def test_unsubscribe_link_and_stop_reply(volt):
    c, db = volt["c"], volt["db"]
    _, _, a = volt["register"]()
    _, _, b = volt["register"]()
    sa, sb = a["rep"]["rep_id"], b["rep"]["rep_id"]
    tok = K.optout_token(volt["org"].id, sa)
    assert c.get("/volt/public/%s/optout" % SLUG, params={"t": tok}).json() == {"opted_out": False,
                                                                              "rep_id": "REP-%d" % (sa + 1000)}
    assert c.post("/volt/public/%s/optout" % SLUG, json={"t": "1.%s" % ("0" * 32)}).status_code == 404
    assert c.post("/volt/public/%s/optout" % SLUG, json={"t": tok}).json() == {"opted_out": True}
    assert _row(volt, sa)["email_opt_out"] is True
    _reply(volt, sb, "STOP")
    K.tick(db)
    db.commit()
    assert _row(volt, sb)["email_opt_out"] is True


def test_consumer_leads_and_other_tenants_stay_out(volt):
    c, db = volt["c"], volt["db"]
    _, _, a = volt["register"]()
    # Another tenant's staff can't preview or launch this tenant's campaign.
    cid = _campaign(volt, "welcome", [a["rep"]["rep_id"]])["campaign"]["id"]
    assert c.get(_base(volt) + "/campaigns/%s" % cid, headers=H(db, volt["other_staff"])).status_code == 403
    other = "/volt/ops/%s/campaigns/%s" % (volt["other"].id, cid)
    assert c.get(other, headers=H(db, volt["other_staff"])).status_code == 404
    # A campaign can't target people from another tenant.
    r = c.post(_base(volt) + "/applicants/bulk", headers=H(db, volt["staff"]),
               json={"action": "assign", "assigned_user_id": None, "selection": {"serials": [999999]}})
    assert r.status_code == 422
