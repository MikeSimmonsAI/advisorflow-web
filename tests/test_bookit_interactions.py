"""Dec 6 case file: appointment reviews and follow-up updates. Advisors record
facts; the system composes and sends. Synthetic records; nothing is sent."""
import json
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from app.models.bookit_models import BookitInteraction
from app.models.program_models import HandoffSheetRow as R, ProgramConversation
from app.services.bookit import core, interactions as I, workflow
from app.services.bookit.core import BookitError
from tests.test_outreach_program import _lead_for, program  # noqa: F401
from tests.test_restland_bookit import _team
from tests.test_sci_appointment_setter import setter  # noqa: F401

LATER = (datetime.now() + timedelta(days=4)).strftime("%Y-%m-%d")


def _who(name, manager=False):
    return core.Who(SimpleNamespace(id="u-" + (name or "m").lower(), full_name=name or "Manager"), manager, name, None)


def _fu(setter, sample_advisor, who="Ann"):
    from app.services.programs import ai_setter as S
    from tests.test_restland_handoff_2026_11_22 import _prog
    db, org = setter["db"], setter["org"]
    prog = _prog(setter)
    lead = _lead_for(db, org, sample_advisor, "L001", first="Ida")
    conv = S.conversation_for(db, lead)
    conv.state = "human"
    rid = "FU-" + conv.id
    db.add(R(organization_id=org.id, row_id=rid, tab="Follow-Ups", lead_id=lead.id,
             staff_json=json.dumps({"assigned": who}), assigned_to=who))
    db.commit()
    return db, org, prog, lead, conv, rid


def _on(db, prog):
    pol = json.loads(prog.booking_policy_json)
    pol.setdefault("bookit", {})["system_contacts"] = {"on": True}
    prog.booking_policy_json = json.dumps(pol)
    db.commit()


FULL = {"contact_result": "Inbound response received", "topics": ["File review", "Permission to access"],
        "decision": "Needs clarification", "next_action": "System answers/clarifies question",
        "contact_person": "Mirela", "contact_relationship": "Daughter", "channel": "Text",
        "what_said": "Asked why we contacted her about her mother's file.",
        "internal_notes": "PRIVATE: sounded upset about billing years ago"}


def test_draft_saves_never_message_and_keep_partial_input(setter, sample_advisor, monkeypatch):
    db, org, prog, lead, conv, rid = _fu(setter, sample_advisor)
    _on(db, prog)
    called = []
    from app.services.bookit import system_contact as SC
    monkeypatch.setattr(SC, "hand_over", lambda *a, **k: called.append(a) or None)
    out = I.save(db, prog, _who("Ann"), "u-ann", "follow_up", rid, {"data": {"contact_result": "No answer"}})
    assert out["saved"] == "draft" and not called
    out = I.save(db, prog, _who("Ann"), "u-ann", "follow_up", rid,
                 {"data": {"what_said": "Line busy"}, "version": out["record"]["version"]})
    assert out["record"]["data"] == {"contact_result": "No answer", "what_said": "Line busy"}
    # a stale version is refused, not overwritten
    with pytest.raises(BookitError) as e:
        I.save(db, prog, _who("Ann"), "u-ann", "follow_up", rid, {"data": {"what_said": "x"}, "version": 1})
    assert e.value.status == 409
    # submitting without the required parts keeps the draft and says what's missing
    with pytest.raises(BookitError) as e:
        I.save(db, prog, _who("Ann"), "u-ann", "follow_up", rid, {"data": {}, "submit": True})
    assert e.value.status == 422 and "family's response" in str(e.value)
    assert db.query(BookitInteraction).filter_by(follow_up_id=rid, status="draft").count() == 1
    assert not called


def test_submit_hands_facts_not_internal_notes_and_history_is_kept(setter, sample_advisor, monkeypatch):
    db, org, prog, lead, conv, rid = _fu(setter, sample_advisor)
    _on(db, prog)
    got = {}
    from app.services.bookit import system_contact as SC
    monkeypatch.setattr(SC, "hand_over", lambda db_, prog_, lead_, reason, when, actor: got.update(reason=reason, when=when))
    out = I.save(db, prog, _who("Ann"), "u-ann", "follow_up", rid, {"data": FULL, "submit": True})
    rec = out["record"]
    assert rec["status"] == "submitted" and rec["system_state"] == "submitted"
    assert rec["official_state"] == "pending"                                   # never claimed confirmed
    assert "Mirela" in got["reason"] and "mother's file" in got["reason"] and "PRIVATE" not in got["reason"]
    # a second update is a new record; the first stays as it was
    I.save(db, prog, _who("Ann"), "u-ann", "follow_up", rid,
           {"data": dict(FULL, what_said="Second call", agreed_on=LATER, next_action="Follow up on agreed date",
                         decision="Requested later contact"), "submit": True})
    recs = I.records(db, prog, _who("Ann"), "follow_up", rid)
    assert [h["data"]["what_said"] for h in recs["history"]] == ["Second call", FULL["what_said"]]
    assert recs["history"][0]["system_state"] == "scheduled"
    # only management confirms the official record
    with pytest.raises(BookitError):
        I.official_confirm(db, prog, _who("Ann"), rec["id"])
    assert I.official_confirm(db, prog, _who(None, manager=True), rec["id"])["official_state"] == "confirmed"


def test_rules_that_stop_or_route_a_message(setter, sample_advisor, monkeypatch):
    db, org, prog, lead, conv, rid = _fu(setter, sample_advisor)
    _on(db, prog)
    called = []
    from app.services.bookit import system_contact as SC
    monkeypatch.setattr(SC, "hand_over", lambda *a, **k: called.append(1) or None)
    w = _who("Ann")
    # missing facts -> clarification, no message
    r = I.save(db, prog, w, "u", "follow_up", rid, {"data": dict(FULL, more_info_needed=True,
                                                                  clarification="Which plot is hers?"), "submit": True})
    assert r["record"]["system_state"] == "needs_clarification" and not called
    # later contact needs a date or "not agreed"
    with pytest.raises(BookitError):
        I.save(db, prog, w, "u", "follow_up", rid, {"data": dict(FULL, decision="Requested later contact"),
                                                     "submit": True})
    db.query(BookitInteraction).filter_by(status="draft").delete()
    db.commit()
    # closing needs a reason
    with pytest.raises(BookitError):
        I.save(db, prog, w, "u", "follow_up", rid, {"data": dict(FULL, next_action="Close task with reason"),
                                                     "submit": True})
    db.query(BookitInteraction).filter_by(status="draft").delete()
    db.commit()
    # "No further contact": Do Not Contact applies immediately, before any further outreach
    r = I.save(db, prog, w, "u", "follow_up", rid, {"data": dict(FULL, decision="No further contact requested",
                                                                  next_action="Close task with reason",
                                                                  close_reason="Asked us not to contact her"),
                                                     "submit": True})
    assert r["record"]["system_state"] == "no_message" and not called
    db.refresh(lead)
    assert lead.status == "dnc" and db.query(ProgramConversation).get(conv.id).state == "stopped"
    assert any("Do Not Contact applied" in x for x in r["results"])
    # not Ann's: refused for Bob
    with pytest.raises(BookitError) as e:
        I.save(db, prog, _who("Bob"), "u", "follow_up", rid, {"data": FULL})
    assert e.value.status == 404


def test_appointment_review_is_linked_and_needs_a_family(setter, sample_advisor):
    db, org, prog, sheet, appts, mine, other = _team(setter, sample_advisor)
    mgr = _who(None, manager=True)
    r = I.save(db, prog, mgr, "u", "appointment_review", mine.id,
               {"data": {"about_person": "Belinda (mother)", "arrangements_reviewed": "Two spaces on file",
                         "coverage_confirmed": "Spaces confirmed on file", "unresolved_questions": "O/C not on file",
                         "internal_notes": "private"}, "submit": True})
    assert r["record"]["lead_id"] == mine.lead_id and r["record"]["appointment_id"] == mine.id
    hist = I.records(db, prog, mgr, "appointment_review", mine.id)["family_history"]
    assert hist[0]["data"]["about_person"] == "Belinda (mother)"
    # a follow-up with no family record linked can't be written to
    db.add(R(organization_id=org.id, row_id="FU-nolink", tab="Follow-Ups", lead_id=None, staff_json="{}"))
    db.commit()
    with pytest.raises(BookitError) as e:
        I.save(db, prog, mgr, "u", "follow_up", "FU-nolink", {"data": {"questions": "x"}})
    assert e.value.status == 409


def test_mailing_is_only_mailed_when_confirmed(setter, sample_advisor):
    db, org, prog, sheet, appts, mine, other = _team(setter, sample_advisor)
    adv, mgr = _who("Ann"), _who(None, manager=True)
    with pytest.raises(BookitError):
        workflow.mail_request(db, org.id, adv, mine.lead_id, {"address": "Dallas", "recipient": "Ida"})
    p = workflow.mail_request(db, org.id, adv, mine.lead_id, {"address": "1 Main St, Dallas, TX 75243",
                                                               "recipient": "Ida Test"})
    assert p["mail_status"] == "requested" and p["ppg_status"] != "provided"
    with pytest.raises(BookitError):                                            # no duplicate request
        workflow.mail_request(db, org.id, adv, mine.lead_id, {"address": "1 Main St, Dallas, TX 75243", "recipient": "Ida"})
    with pytest.raises(BookitError):                                            # advisors don't mark mailed
        workflow.mail_request(db, org.id, adv, mine.lead_id, {"action": "mailed"})
    assert workflow.mail_request(db, org.id, mgr, mine.lead_id, {"action": "queue"})["mail_status"] == "queued"
    done = workflow.mail_request(db, org.id, mgr, mine.lead_id, {"action": "mailed"})
    assert done["mail_status"] == "mailed" and done["ppg_status"] == "provided" and done["ppg_channel"] == "mailed"
    # an intentional resend is allowed
    assert workflow.mail_request(db, org.id, adv, mine.lead_id, {"address": "1 Main St, Dallas, TX 75243",
                                                                  "recipient": "Ida Test", "resend": True})["mail_status"] == "requested"
    # Permission to Access isn't "verified" without a document
    with pytest.raises(BookitError):
        workflow.set_paperwork(db, org.id, adv, mine.lead_id, {"pta_verify": True})


def test_coverage_keeps_unknown_apart_from_needed():
    from app.services.bookit import assessment as A
    out = A._products({"opening_closing": {"status": "needed", "decision": "Not ready", "reason_waiting": "Wants pricing",
                                           "next_on": LATER, "evidence": "Not on file; family confirmed"},
                       "space": {"status": "already_has", "evidence": "Deed on file", "verified_on": "2026-12-04"},
                       "memorial": {"status": "unknown"}}, {})
    assert out["opening_closing"]["reason_waiting"] == "Wants pricing" and out["memorial"]["status"] == "unknown"
    assert out["space"]["status"] == "already_has"
    with pytest.raises(BookitError):                                            # resolving needs a reason
        A._products({"opening_closing": {"open": False}}, {})



def test_central_time_labels_follow_daylight_saving():
    from app.services.bookit.core import ct_label, iso_utc
    assert ct_label(datetime(2026, 3, 8, 7, 59)) == "Mar 8, 2026 at 1:59 AM CST"     # before the spring change
    assert ct_label(datetime(2026, 3, 8, 8, 0)) == "Mar 8, 2026 at 3:00 AM CDT"      # 2 AM never happens
    assert ct_label(datetime(2026, 11, 1, 6, 30)) == "Nov 1, 2026 at 1:30 AM CDT"    # the first 1:30
    assert ct_label(datetime(2026, 11, 1, 7, 30)) == "Nov 1, 2026 at 1:30 AM CST"    # the second 1:30
    assert ct_label(datetime(2026, 12, 6, 16, 42, 5), seconds=True) == "Dec 6, 2026 at 10:42:05 AM CST"
    assert ct_label(None) == "time not recorded"
    assert iso_utc(datetime(2026, 12, 6, 16, 42, 5)) == "2026-12-06T16:42:05Z"


def test_audit_names_who_or_what_did_it(setter):
    from app.models.bookit_models import BookitAudit
    db, org = setter["db"], setter["org"]
    core.audit(db, org.id, _who("Ann"), "sale", "s1", "create", lead_id="L1")
    core.audit(db, org.id, _who("Kim", manager=True), "sale", "s1", "void")
    core.audit(db, org.id, None, "interaction", "i1", "update", actor="Follow-up sweep", outcome="failed")
    db.commit()
    rows = {r.action: r for r in db.query(BookitAudit).filter_by(organization_id=org.id)}
    assert (rows["create"].source, rows["create"].user_name, rows["create"].lead_id) == ("advisor", "Ann", "L1")
    assert rows["void"].source == "manager"
    assert (rows["update"].source, rows["update"].user_name, rows["update"].outcome) == ("automation", "Follow-up sweep", "failed")
    assert all(r.at is not None and r.at <= datetime.utcnow() for r in rows.values())


def test_retry_does_not_submit_twice_and_corrections_keep_the_original(setter, sample_advisor, monkeypatch):
    db, org, prog, lead, conv, rid = _fu(setter, sample_advisor)
    _on(db, prog)
    calls = []
    from app.services.bookit import system_contact as SC
    monkeypatch.setattr(SC, "hand_over", lambda *a, **k: calls.append(1) or None)
    w = _who("Ann")
    first = I.save(db, prog, w, "u", "follow_up", rid, {"data": FULL, "submit": True, "submit_key": "k-1",
                                                        "occurred_at": "2026-12-06T09:05"})
    again = I.save(db, prog, w, "u", "follow_up", rid, {"data": FULL, "submit": True, "submit_key": "k-1"})
    assert again["already"] and again["record"]["id"] == first["record"]["id"] and len(calls) == 1
    assert first["record"]["occurred_at"] == "2026-12-06T15:05:00Z"                       # 9:05 AM CST
    assert first["record"]["submitted_at"] > first["record"]["occurred_at"]
    # the official record is confirmed for THIS version only; a correction is pending on its own
    mgr = _who(None, manager=True)
    with pytest.raises(BookitError) as e:
        I.official_confirm(db, prog, mgr, first["record"]["id"], version=99)
    assert e.value.status == 409
    ok = I.official_confirm(db, prog, mgr, first["record"]["id"], version=first["record"]["version"], ref="Entered #123")
    assert ok["official_version"] == first["record"]["version"] and ok["official_ref"] == "Entered #123"
    fix = I.save(db, prog, w, "u", "follow_up", rid, {"data": dict(FULL, what_said="Corrected: it was her son"),
                                                      "supersedes_id": first["record"]["id"], "submit": True})
    assert fix["record"]["supersedes_id"] == first["record"]["id"] and fix["record"]["official_state"] == "pending"
    hist = I.records(db, prog, w, "follow_up", rid)["history"]
    assert [h["id"] for h in hist] == [fix["record"]["id"], first["record"]["id"]]
    assert hist[1]["data"]["what_said"] == FULL["what_said"] and hist[1]["official_state"] == "confirmed"
    # the family timeline shows both, who did it, when, and the correction link
    from app.services.bookit import activity
    feed = activity.family(db, prog, mgr, lead.id)["items"]
    reviews = [e for e in feed if e["record"].get("type") == "follow_up" and e["what"].startswith("Follow-up update")]
    fixed = [e for e in reviews if e["what"] == "Follow-up update corrected"]
    assert fixed and fixed[0]["record"]["corrects"] == first["record"]["id"] and fixed[0]["details"]["corrects"] == first["record"]["id"]
    assert all(e["at_label"].endswith(("CST", "CDT")) for e in reviews) and all(e["actor"] == "Ann" for e in reviews)
    orig = [e for e in reviews if e["what"] == "Follow-up update saved"][0]
    assert orig["occurred_label"] == "Dec 6, 2026 at 9:05 AM CST" and orig["details"]["conversation_occurred"] == "Dec 6, 2026 at 9:05 AM CST"
    assert not any("PRIVATE" in str(e) for e in feed)                                    # staff-only notes never in the feed
    assert any(e["what"] == "Restland record update confirmed" for e in feed)
    assert feed == activity.family(db, prog, mgr, lead.id)["items"]                      # same order every time


def test_wrong_number_needs_no_replacement_and_stops_texts_to_it(setter, sample_advisor, monkeypatch):
    db, org, prog, lead, conv, rid = _fu(setter, sample_advisor)
    lead.phone = "+12145550123"
    db.commit()
    from app.services import compliance_service as C
    marked = []
    monkeypatch.setattr(C, "usable_us_phone", lambda p: True)
    monkeypatch.setattr(C, "add_suppression_entry", lambda db_, org_, phone, reason, **k: marked.append((phone, reason)))
    r = I.save(db, prog, _who("Ann"), "u", "follow_up", rid,
               {"data": dict(FULL, contact_result="Wrong number", next_action="Verify customer information"), "submit": True})
    assert r["record"]["status"] == "submitted" and marked and marked[0][0] == "+12145550123"
    assert any("Number marked as wrong" in x for x in r["results"])


def test_messaging_states_come_from_what_actually_happened(setter, sample_advisor, monkeypatch):
    from app.models.program_models import ProgramConversationTurn as T
    db, org, prog, lead, conv, rid = _fu(setter, sample_advisor)
    _on(db, prog)
    from app.services.bookit import system_contact as SC
    monkeypatch.setattr(SC, "hand_over", lambda *a, **k: None)
    r = I.save(db, prog, _who("Ann"), "u", "follow_up", rid, {"data": FULL, "submit": True})
    assert r["record"]["system_state"] == "submitted" and any("Nothing has been sent yet" in x for x in r["results"])
    assert r["results"][0].startswith("Update saved ")                                    # the save is reported first, on its own
    db.add(T(conversation_id=conv.id, organization_id=org.id, lead_id=lead.id, role="ai", text="Hi", delivery="sent",
             created_at=datetime.utcnow() + timedelta(seconds=2)))
    db.commit()
    h = I.records(db, prog, _who("Ann"), "follow_up", rid)["history"][0]
    assert h["system_state"] == "sent" and "delivery to the phone/inbox not confirmed" in h["system_detail"]
    assert h["system_label"] == "Handed to the provider (delivery not confirmed)"
    h2 = I.records(db, prog, _who("Ann"), "follow_up", rid)["history"][0]
    assert [e["state"] for e in h2["events"]] == ["submitted", "sent"]                      # recorded once


def test_planning_guide_by_email_needs_an_address(setter, sample_advisor, monkeypatch):
    db, org, prog, lead, conv, rid = _fu(setter, sample_advisor)
    _on(db, prog)
    lead.email = None
    db.commit()
    from app.services.bookit import system_contact as SC
    calls = []
    monkeypatch.setattr(SC, "hand_over", lambda *a, **k: calls.append(a[3]) or None)
    r = I.save(db, prog, _who("Ann"), "u", "follow_up", rid, {"data": dict(FULL, next_action="Queue planning guide/document delivery",
                                                                           guide_method="email"), "submit": True})
    assert r["record"]["system_state"] == "failed" and not calls
    assert any("Planning guide not emailed: this family has no email address" in x for x in r["results"])
    assert any(x.startswith("Next step: Add an email address") for x in r["results"])
    assert not any("email still works" in x.lower() or "email can still" in x.lower() for x in r["results"])
    assert r["results"][0].startswith("Update saved ")



def test_texting_outage_never_promises_email_to_a_family_without_one():
    reason = "HTTP 401 error: authentication failed, account AC123 with status 4 is not active"
    none = I.plain_block(reason, {"email": False, "text": True})
    some = I.plain_block(reason, {"email": True, "text": True})
    assert "company texting service is down" in none and "no usable email address" in none and "add an email" in none
    assert "email can still reach them" in some
    assert "AC123" not in none and "401" not in none                                       # no provider codes
    assert "Email still works" not in none and "email can still" not in none.lower()
    lead = SimpleNamespace(email=None, allow_email=True, phone="+12145550100", status="new")
    assert I.family_channels(lead) == {"email": False, "text": True}
    assert I.family_channels(SimpleNamespace(email="a@b.co", allow_email=True, phone=None, status="dnc")) == {"email": False, "text": False}


def test_an_older_failed_message_does_not_describe_a_new_update(setter, sample_advisor, monkeypatch):
    from app.models.program_models import ProgramConversationTurn as T
    db, org, prog, lead, conv, rid = _fu(setter, sample_advisor)
    _on(db, prog)
    db.add(T(conversation_id=conv.id, organization_id=org.id, lead_id=lead.id, role="ai", text="old",
             delivery="blocked", reason="authentication failed, not active", created_at=datetime.utcnow() - timedelta(days=1)))
    db.commit()
    from app.services.bookit import system_contact as SC
    monkeypatch.setattr(SC, "hand_over", lambda *a, **k: None)
    r = I.save(db, prog, _who("Ann"), "u", "follow_up", rid, {"data": FULL, "submit": True})
    assert r["record"]["system_state"] == "submitted" and not any("not sent" in x.lower() for x in r["results"][1:2])
    h = I.records(db, prog, _who("Ann"), "follow_up", rid)["history"][0]
    assert h["system_state"] == "submitted"                                               # the old failure stays old
    cards = I.follow_up_cards(db, prog, _who("Ann"))
    assert cards[rid]["delivery_issue_at"] < h["submitted_at"]                             # shown with its own (earlier) time


def test_urgency_is_set_by_a_person_persists_and_is_audited(setter, sample_advisor):
    from app.models.bookit_models import BookitAudit
    db, org, prog, lead, conv, rid = _fu(setter, sample_advisor)
    assert I.follow_up_cards(db, prog, _who("Ann"))[rid]["urgency"] is None               # "Not set" - nothing inferred
    out = I.set_urgency(db, prog, _who("Ann"), rid, "high")
    assert out["urgency"] == "high" and out["urgency_by"] == "Ann" and out["urgency_at"].endswith("Z")
    c = I.follow_up_cards(db, prog, _who("Ann"))[rid]
    assert (c["urgency"], c["urgency_by"]) == ("high", "Ann")
    a = db.query(BookitAudit).filter_by(entity="follow_up", entity_id=rid, field="urgency").one()
    assert (a.old_value, a.new_value, a.source, a.lead_id) == ("not set", "high", "advisor", lead.id)
    with pytest.raises(BookitError):
        I.set_urgency(db, prog, _who("Ann"), rid, "critical")
    with pytest.raises(BookitError):
        I.set_urgency(db, prog, _who("Bob"), rid, "low")                                  # not Bob's
    assert I.set_urgency(db, prog, _who("Ann"), rid, "")["urgency"] is None               # back to not set


def test_missing_next_action_is_flagged_not_invented(setter, sample_advisor, monkeypatch):
    db, org, prog, lead, conv, rid = _fu(setter, sample_advisor)
    assert I.follow_up_cards(db, prog, _who("Ann"))[rid]["next_action_needed"] is True
    from app.services.bookit import system_contact as SC
    monkeypatch.setattr(SC, "hand_over", lambda *a, **k: None)
    I.save(db, prog, _who("Ann"), "u", "follow_up", rid, {"data": FULL, "submit": True})
    c = I.follow_up_cards(db, prog, _who("Ann"))[rid]
    assert c["next_action_needed"] is False and c["latest"]["next_action"] == FULL["next_action"]
    assert c["latest"]["contact_person"] == "Mirela" and c["latest"]["relationship"] == "Daughter"   # same identity as the workspace
