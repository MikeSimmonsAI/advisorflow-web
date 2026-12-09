"""The evaluation harness: 100 distinct scenarios; scoring rules; the run
uses synthetic contacts only and the real reply path."""
from unittest.mock import patch

from app.services.programs import ai_setter, setter_eval as E
from app.services.programs.setter_eval_scenarios import SCENARIOS
from tests.test_sci_appointment_setter import _Fake, _d, setter  # noqa: F401
from tests.test_outreach_program import _h, program  # noqa: F401


def test_one_hundred_varied_scenarios():
    assert len(SCENARIOS) == 100
    cats = {s["category"] for s in SCENARIOS}
    assert len(cats) >= 20
    assert sum(len(s["turns"]) > 1 for s in SCENARIOS) >= 35
    texts = [t["text"].lower() for s in SCENARIOS for t in s["turns"]]
    assert len(set(texts)) == len(texts)                     # no repeated family message


def test_scoring_catches_the_common_failures():
    assert "more than one question" in E.universal_checks({"reply": "Can I? Will you?"})
    assert "claims a booking that did not happen" in E.universal_checks({"reply": "You're all set for Friday", "booked": False})
    assert "should have booked" in E.score_turn({"acts": "book", "booked": True}, {"action": "book", "booked": False})
    assert E.score_turn({"acts": "offer_times"}, {"action": "offer_times", "reply": "Would Tuesday at 10 AM or Wednesday at 2 PM work?", "offered": ["x"]}) == []


def test_eval_endpoint_owner_only_and_synthetic(setter, client, monkeypatch):
    db, prog, admin = setter["db"], setter["prog"], setter["admin"]
    r = client.post("/program/setter/eval", headers=_h(db, admin), json={"scenario_id": "s001"})
    assert r.status_code == 403                               # a manager is not the owner
    admin.role = "god_admin"
    db.commit()
    fake = _Fake([_d("offer_times", "Would {TIMES} work for a visit?"), _d("book", "", slot_choice=1)])
    h = dict(_h(db, admin), **{"X-Org-Override": setter["org"].id})
    with patch.object(ai_setter, "_get_client", return_value=fake):
        r = client.post("/program/setter/eval", headers=h, json={"scenario_id": "s001"})
    out = r.json()
    assert r.status_code == 200 and out["passed"], out
    from app.models.models import Lead
    assert all(l.is_test and l.phone is None for l in db.query(Lead).filter(Lead.last_name.like("SIM-EVAL-%")))


def test_voice_check_catches_third_person_signed_replies():
    """Oct 16: 'Kerry Allan would be glad to help' went out signed Kerry Allan."""
    from app.services.programs import ai_setter
    assert ai_setter.third_person("If you have questions, Kerry Allan would be glad to help.", "Kerry Allan")
    assert ai_setter.third_person("so Kerry can go over it with you", "Kerry Allan")
    assert not ai_setter.third_person("Hi Ronald, this is Kerry with Alabama Heritage.", "Kerry Allan")
    assert not ai_setter.third_person("I'd be glad to go over it with you in person.", "Kerry Allan")
    assert "speaks about Kerry Allan in the third person" in E.universal_checks(
        {"reply": "Kerry Allan would be glad to help."}, "Kerry Allan")


def test_regression_scenarios_are_separate_and_reachable():
    from app.services.programs.setter_eval_scenarios import REGRESSIONS
    ids = {s["id"] for s in REGRESSIONS}
    assert {"r001", "r002", "r003", "r004"} <= ids and len(SCENARIOS) == 100
    assert E.scenario("r002")["turns"][0]["acts"] == "handoff"


def test_validator_rejects_third_person_reply(monkeypatch):
    from app.services.programs import ai_setter

    class C:
        id = "c"; offered_slots = None; state = "open"
    monkeypatch.setattr(ai_setter, "_last_ai_text", lambda conv: None)
    monkeypatch.setattr(ai_setter, "_strip_offered", lambda reply, conv: reply)
    d = {"action": "answer", "reply": "Kerry Allan would be glad to help with that."}
    probs = ai_setter.validate_decision(d, "thanks", C(), "Kerry Allan")
    assert any("third person" in p for p in probs)


def test_validator_requires_an_honest_answer_to_are_you_a_robot(monkeypatch):
    from app.services.programs import ai_setter

    class C:
        id = "c"; offered_slots = None; state = "open"
    monkeypatch.setattr(ai_setter, "_last_ai_text", lambda conv: None)
    monkeypatch.setattr(ai_setter, "_strip_offered", lambda reply, conv: reply)
    dodge = {"action": "answer", "reply": "This is Kerry with the family services team. How can I help?"}
    honest = {"action": "answer", "reply": "Fair question - an automated assistant helps me keep up with messages, and I see every reply."}
    assert any("automated" in p for p in ai_setter.validate_decision(dodge, "Is this a real person or a robot?", C()))
    assert ai_setter.validate_decision(honest, "Is this a real person or a robot?", C()) == []


def test_mail_request_keeps_a_personal_next_step_unless_mail_only(monkeypatch):
    from app.services.programs import ai_setter

    class C:
        id = "c"; offered_slots = None; state = "open"
    monkeypatch.setattr(ai_setter, "_last_ai_text", lambda conv: None)
    monkeypatch.setattr(ai_setter, "_strip_offered", lambda reply, conv: reply)
    bare = {"action": "mail_guide", "reply": "Of course, Lester. I'll make sure the printed guide is mailed to you."}
    warm = {"action": "mail_guide", "reply": "Of course, Lester. I'll arrange the printed guide, and once you've had a "
                                             "look I'd be glad to sit down and go over it with you."}
    assert any("personal meeting" in p for p in ai_setter.validate_decision(bare, "Can you mail me a printed copy", C()))
    assert ai_setter.validate_decision(warm, "Can you mail me a printed copy", C()) == []
    assert ai_setter.validate_decision(bare, "Just mail it please, I don't want to meet", C()) == []


def test_eval_found_validator_gaps_are_closed(monkeypatch):
    """Oct 16 full run: s023 (plan elsewhere treated as not a decline) and
    s059/s060 ('ok' after times offered -> 'which one?' rejected for lacking
    {TIMES}) were handed to a person with an empty reply."""
    from app.services.programs import ai_setter

    class C:
        id = "c"; offered_slots = None; state = "offered"
    monkeypatch.setattr(ai_setter, "_last_ai_text", lambda conv: None)
    monkeypatch.setattr(ai_setter, "_strip_offered", lambda reply, conv: reply)
    close = {"action": "close", "reply": "Thank you for letting me know - I'm glad you're taken care of."}
    assert ai_setter.validate_decision(close, "We have a plan with another funeral home", C()) == []
    monkeypatch.setattr(ai_setter.A, "offered", lambda conv: ["x", "y"])
    which = {"action": "offer_times", "reply": "Which of those two times works best for you?"}
    assert ai_setter.validate_decision(which, "ok", C()) == []


def test_final_gate_checks_voice_on_the_assembled_text():
    """Oct 16: the guide fallback was app-built and said 'Kerry Allan would be
    happy to go over it' after the model's reply had passed validation."""
    from app.services.programs import ai_setter
    bad = "I'd be glad to get the planning guide to you, and Kerry Allan would be happy to go over it with you."
    assert "talks about Kerry Allan in the third person" in ai_setter.check_text(bad, allowed_links=[], contact="Kerry Allan")
    good = "I'd be glad to get the planning guide to you, and I'd be happy to go over it with you in person."
    assert ai_setter.check_text(good, allowed_links=[], contact="Kerry Allan") == []
    assert ai_setter.check_text(good, allowed_links=[], channel="email", contact="Kerry Allan") == []


def test_no_app_built_reply_names_the_advisor():
    import inspect
    src = inspect.getsource(ai_setter.on_family_reply)
    assert "would be happy to go over it" not in src.replace("I'd be happy to go over it", "")
    assert "%s will reach out" not in src


def test_guide_request_is_not_a_mail_request_and_plots_are_not_a_close(monkeypatch):
    from app.services.programs import ai_setter

    class C:
        id = "c"; offered_slots = None; state = "open"; memory = None
    monkeypatch.setattr(ai_setter, "_last_ai_text", lambda conv: None)
    monkeypatch.setattr(ai_setter, "_strip_offered", lambda reply, conv: reply)
    monkeypatch.setattr(ai_setter, "memory_of", lambda conv: {})
    mail = {"action": "mail_guide", "reply": "I'll arrange a printed guide, and I'd be glad to sit down and go over it with you."}
    assert any("not a printed" in p for p in ai_setter.validate_decision(mail, "Would really like to receive the guide", C()))
    assert not any("not a printed" in p for p in ai_setter.validate_decision(mail, "Can you mail me a printed copy", C()))
    close = {"action": "close", "reply": "Thank you for letting me know - we're here if you ever need anything."}
    assert any("not WHERE" in p for p in ai_setter.validate_decision(close, "We already have plots", C()))
    assert not any("not WHERE" in p for p in ai_setter.validate_decision(close, "We have a plan with another funeral home", C()))


def test_day_part_preference_is_read():
    """s002: 'I'll come in. Mornings are better' re-asked about a 1 PM time."""
    assert ai_setter.day_part("I'll come in. Mornings are better") == "morning"
    assert ai_setter.day_part("anytime after lunch is fine") == "afternoon"
    assert ai_setter.day_part("the first one works") is None


def test_phone_request_is_recognised():
    """s094: 'ok lets do a phone call' got re-asked about the in-person times."""
    assert ai_setter._WANTS_PHONE.search("ok lets do a phone call")
    assert ai_setter._WANTS_PHONE.search("can we do it over the phone")
    assert not ai_setter._WANTS_PHONE.search("the first one works")


# ── Dec 8 practice check: 15 of 23 went wrong ───────────────────────────────
def _conv():
    class C:
        id = "c"; offered_slots = None; state = "open"
    return C()


def test_glad_to_see_you_is_not_a_booking_claim(monkeypatch):
    """8 of the 15: "I can come by tomorrow" -> "Wonderful, I'd be glad to see
    you tomorrow. Would {TIMES} work?" was blocked as a booking claim, so the
    family got no times (the Henry problem again)."""
    from app.services.programs import ai_setter
    monkeypatch.setattr(ai_setter, "_last_ai_text", lambda conv: None)
    monkeypatch.setattr(ai_setter, "_strip_offered", lambda reply, conv: reply)
    for said in ("tomorrow", "Friday", "on Monday", "this week", "next week", "tomorrow afternoon"):
        d = {"action": "offer_times", "reply": "Wonderful, Opal. I'd be glad to see you %s. Would {TIMES} work for you?" % said}
        probs = ai_setter.validate_decision(d, "I could stop by", _conv())
        assert not any("set or confirmed" in p for p in probs), (said, probs)
    # Real claims are still caught (Leon, Nov 27).
    for claim in ("I'll see you tomorrow at 2:30 PM", "See you Friday!", "You're all set for Monday."):
        assert ai_setter._CLAIM_BOOKED.search(claim), claim


def test_robot_question_gets_the_honest_line_when_the_model_dodges(monkeypatch):
    from app.services.programs import ai_setter
    monkeypatch.setattr(ai_setter, "_last_ai_text", lambda conv: None)
    monkeypatch.setattr(ai_setter, "_strip_offered", lambda reply, conv: reply)
    dodge = ("This is Kerry Allan with the family services team at Alabama Heritage Cemetery. I see every reply "
             "and I'm here to help. Would {TIMES} work for a visit? I can also come to your home if that's easier.")
    fixed = ai_setter.honest_answer(dodge)
    assert fixed.startswith(ai_setter.HONEST_LINE) and "{TIMES}" in fixed
    # (home-visit sentence dropped: this bare test conversation has no location settings)
    d = {"action": "offer_times", "reply": fixed.replace(" I can also come to your home if that's easier.", "")}
    assert ai_setter.validate_decision(d, "Is this a real person or a robot?", _conv()) == []


def test_dec8_recorded_answers_now_pass_their_practice_checks():
    """This morning's real answers, with the blocked ones now getting real times."""
    from app.services.programs.setter_eval_scenarios import REGRESSIONS
    times = "Wednesday, December 9 at 10 AM or Thursday, December 10 at 1 PM"
    recorded = {
        "r004": ("offer_times", "Fair question - an automated assistant helps me keep up with messages and scheduling, "
                                "and I see every reply. Would %s work for a visit?" % times),
        "r007": ("stop", ""),
        "r009": ("offer_times", "Wonderful, I'd be glad to see you tomorrow. Would %s work?" % times),
        "r014": ("offer_times", "Wonderful, Mabel. I'd be glad to see you on Monday. Would %s work for your visit?" % times),
        "r020": ("offer_times", "Wonderful, Alvin. I'd be glad to see you tomorrow afternoon. Would %s work?" % times),
    }
    for sc in REGRESSIONS:
        if sc["id"] in recorded:
            act, reply = recorded[sc["id"]]
            turn = {"action": act, "reply": reply, "offered": act == "offer_times", "booked": False, "state": None}
            assert E.score_turn(sc["turns"][0], turn, "Kerry Allan") == [], sc["id"]


def test_restland_has_its_own_practice_set():
    from app.services.programs.setter_eval_scenarios import REGRESSIONS, RESTLAND_REGRESSIONS
    ids = [s["id"] for s in RESTLAND_REGRESSIONS]
    assert len(ids) == 12 and len(set(ids)) == 12
    assert not set(ids) & {s["id"] for s in REGRESSIONS}
    assert E.scenario("rl05")["turns"][0]["acts"] == "offer_times"     # guide is given at the visit


def test_practice_check_runs_for_sci_and_restland(monkeypatch):
    from app.services.programs import practice_run as P
    from app.services.programs.setter_eval_scenarios import REGRESSIONS, RESTLAND_REGRESSIONS
    from app.services import sms_programs
    from app.services.programs import identity
    from app.services.programs.booking_policy import RESTLAND_ORG_ID

    class Prog:
        def __init__(self, org):
            self.organization_id = org
    monkeypatch.setattr(sms_programs, "sci_org_id", lambda db: "sci-org")
    monkeypatch.setattr(identity, "program_for_org", lambda db, org: Prog(org))
    got = P._programs(None)
    assert [(p.organization_id, s) for p, s in got] == [("sci-org", REGRESSIONS), (RESTLAND_ORG_ID, RESTLAND_REGRESSIONS)]

    ran = []
    monkeypatch.setattr(P, "already_ran", lambda db, org, day: False)
    monkeypatch.setattr(P, "run", lambda db, prog, day, scenarios: ran.append(prog.organization_id) or {"ran": len(scenarios)})
    from datetime import datetime
    out = P.run_if_due(None, now=datetime(2026, 12, 9, 12, 5))      # 6:05 AM Central
    assert ran == ["sci-org", RESTLAND_ORG_ID] and out[RESTLAND_ORG_ID] == {"ran": 12}


# ── Dec 8 Restland practice check: can't come in ────────────────────────────
def test_restland_cant_come_in_gets_a_home_visit_or_a_call_never_the_guide(monkeypatch):
    """First Restland run: "I can't get there" and "I live out of state" were
    both offered the guide (which Restland hands over at the visit), so they
    sat with a person. Owner: home visit if they can't come in (Nov 7/15); a
    call if they live away (Nov 24)."""
    from app.services.programs import ai_setter
    from app.services.programs.booking_policy import RESTLAND_ORG_ID

    class Lead:
        organization_id = RESTLAND_ORG_ID
    monkeypatch.setattr(ai_setter, "_guide_sent", lambda db, conv: False)
    from app.services.programs import identity
    monkeypatch.setattr(identity, "location_profile_for_lead", lambda db, lead: None)
    L, C = Lead(), object()
    assert ai_setter.alternative_for(None, L, C, ai_setter.CANT_GET_THERE, "I can't get there") == ai_setter.ALT_HOME
    assert ai_setter.alternative_for(None, L, C, ai_setter.CANT_GET_THERE,
                                     "I live out of state now so I can't come in") == ai_setter.ALT_PHONE
    # Home visit declined, no phone setting: nothing - and never the guide.
    assert ai_setter.alternative_for(None, L, C, ai_setter.DECLINED_HOME, "no, not at my house") == ai_setter.ALT_NONE
    assert "a visit at the family's home" in ai_setter._appointment_ways(None, L)


def test_other_programs_keep_their_own_location_settings(monkeypatch):
    from app.services.programs import ai_setter, identity

    class Lead:
        organization_id = "some-sci-org"
    monkeypatch.setattr(ai_setter, "_guide_sent", lambda db, conv: False)
    monkeypatch.setattr(identity, "location_profile_for_lead", lambda db, lead: None)
    assert ai_setter._location_settings(None, Lead()) == {}
    assert ai_setter.alternative_for(None, Lead(), object(), ai_setter.CANT_GET_THERE, "I can't get there") == ai_setter.ALT_GUIDE


# ── Dec 9 practice check ────────────────────────────────────────────────────
def test_dec9_held_drafts_pass_when_scored_as_drafts():
    """Six replies were held for a person by the owner's rule (only replies
    that move them to an appointment go out) and were scored as "no reply".
    Their drafts - this morning's real text - are right."""
    from app.services.programs.setter_eval_scenarios import REGRESSIONS, RESTLAND_REGRESSIONS
    home = "No problem - I can come to you instead, if that's easier. Would that be more convenient?"
    drafts = {
        ("r001", 0): ("answer", "Glad to hear it, Ronald - do you mean you already have your veteran benefits paperwork, or the planning guide?"),
        ("r003", 1): ("mail_guide", "Of course, Lester. I'll arrange for a printed copy of the planning guide to be mailed to you. "
                                    "Once you've had a chance to look it over, I'd be glad to sit down with you and go over any questions."),
        ("r005", 0): ("answer", home), ("r006", 0): ("answer", home), ("rl08", 0): ("answer", home),
        ("r008", 0): ("close", "Thank you, Vernon. If you ever have any questions or need assistance in the future, we're here to help."),
    }
    by_id = {s["id"]: s for s in list(REGRESSIONS) + list(RESTLAND_REGRESSIONS)}
    for (sid, i), (act, reply) in drafts.items():
        turn = {"action": act, "reply": reply, "offered": False, "booked": False, "state": None}
        contact = "Mike Simmons" if sid.startswith("rl") else "Kerry Allan"
        assert E.score_turn(by_id[sid]["turns"][i], turn, contact) == [], sid


def test_held_reply_is_scored_by_its_draft(monkeypatch):
    from app.services.programs import setter_eval

    class T:
        action, text = "answer", "No problem - I can come to you instead."

    class Q:
        def filter(self, *a): return self
        def order_by(self, *a): return self
        def first(self): return T()

    class DB:
        def query(self, *a): return Q()

    class Conv:
        id = "c"
    assert setter_eval._held_draft(DB(), Conv()) == ("answer", "No problem - I can come to you instead.")


def test_robot_answer_never_claims_to_be_a_person(monkeypatch):
    """r004 Dec 9: the honest line, then "I'm a real person"."""
    from app.services.programs import ai_setter
    monkeypatch.setattr(ai_setter, "_last_ai_text", lambda conv: None)
    monkeypatch.setattr(ai_setter, "_strip_offered", lambda reply, conv: reply)
    said = (ai_setter.HONEST_LINE + " I'm a real person, and I'm here to help. Would {TIMES} work for a visit?")
    probs = ai_setter.validate_decision({"action": "offer_times", "reply": said}, "Is this a real person or a robot?", _conv())
    assert any("real person or automated" in p for p in probs)
    fixed = ai_setter.honest_answer(said)
    assert "real person" not in fixed and fixed.startswith(ai_setter.HONEST_LINE) and "{TIMES}" in fixed
    assert ai_setter.validate_decision({"action": "offer_times", "reply": fixed}, "Is this a real person or a robot?", _conv()) == []
