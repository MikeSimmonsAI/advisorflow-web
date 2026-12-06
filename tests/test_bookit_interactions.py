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
    # wrong number needs the correction; closing needs a reason
    with pytest.raises(BookitError):
        I.save(db, prog, w, "u", "follow_up", rid, {"data": dict(FULL, contact_result="Wrong number"), "submit": True})
    db.query(BookitInteraction).filter_by(status="draft").delete()
    db.commit()
    with pytest.raises(BookitError):
        I.save(db, prog, w, "u", "follow_up", rid, {"data": dict(FULL, next_action="Close task with reason"),
                                                     "submit": True})
    db.query(BookitInteraction).filter_by(status="draft").delete()
    db.commit()
    # declining one item is not "no further contact"
    r = I.save(db, prog, w, "u", "follow_up", rid, {"data": dict(FULL, decision="No further contact requested",
                                                                  next_action="Close task with reason",
                                                                  close_reason="Asked us not to contact her"),
                                                     "submit": True})
    assert r["record"]["system_state"] == "no_message" and not called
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
