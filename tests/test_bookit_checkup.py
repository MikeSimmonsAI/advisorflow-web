"""Check-up (owner, Dec 6): sorting matches the hand review of Dec 6 1 AM."""
from datetime import datetime

from app.services.bookit import checkup as CU


def _a(outcome="", notes="", date="2026-12-02", time="10:00"):
    return {"outcome": outcome, "notes": notes, "date": date, "time": time}


def _m(body, at="2026-12-02 10:45"):
    return {"at": datetime.strptime(at, "%Y-%m-%d %H:%M"), "body": body}


def test_visits_are_sorted_by_what_is_recorded():
    k = lambda a, msgs=(): (CU.visit(a, list(msgs)) or {}).get("kind")
    assert k(_a("Showed")) is None
    assert k(_a()) == "never"
    assert k(_a(), [_m("Our call was supposed to be at 10:00 this morning! It is now 10:45")]) == "missed"
    assert k(_a(), [_m("I was waiting, No one showed up at 10 am today at my house.")]) == "missed"
    assert k(_a("No-Show", "tried call and no answer")) == "real"
    assert k(_a("No-Show", "Called to confirm home visit appt no answer, left vm. NO response.")) == "real"
    assert k(_a("No-Show", "No show")) == "no_proof"
    assert k(_a("No-Show")) == "no_proof"
    assert k(_a("No-Show", "Not interested to talk")) == "not_real"
    assert k(_a("No-Show", "don't want to be contacted anymore")) == "not_real"
    assert k(_a("No-Show", "Residents at New York and will meet us when he is free to visit us at next year")) == "not_real"
    assert k(_a("No-Show", "She called back. She stated no we don't have anybody here")) == "not_real"
    ed = [_m("I sent an email on 12/01 saying I needed to reschedule the call today for 4:30", "2026-12-01 09:00")]
    assert k(_a("No-Show", date="2026-12-02", time="16:00"), ed) == "not_real"
    # a message from weeks away doesn't count
    assert k(_a(), [_m("I was waiting", "2026-11-01 10:00")]) == "never"


def test_follow_ups_say_why_they_are_open():
    k = lambda **f: (CU.follow_up(dict({"open": True, "done": False}, **f), "2026-12-06") or {}).get("kind")
    assert k(done=True) is None and k(open=False) is None
    assert k(said="My father has passed away. This is rude.") == "care"
    assert k(said="Not sure if this is automated but y'all got the wrong number") == "care"
    assert k(said="Stop. I have everything completed.") == "care"
    assert k(said="We just met with Kitty Arnold. You need to update your records.") == "handled"
    assert k(said="Thanks", new_reply=True) == "unanswered"
    assert k(said="Ok", follow_up_on="2026-12-20") is None                      # not due yet
    assert k(said="This wouldn't be a good week", fu_result="Replied by text (11:04 AM)") == "unfinished"
    assert k(said="What is the permission to access form?") == "no_attempt"


def test_endpoint_scopes_to_the_advisor(setter, sample_advisor):
    from tests.test_restland_bookit import _U, _live, _team
    from app.services.bookit import core
    db, org, prog, sheet, appts, mine, other = _team(setter, sample_advisor)
    _live(db, prog)
    ann = core.who(db, prog, _U("u-ann"), manager=False)
    boss = core.who(db, prog, _U("owner"), manager=True)
    now = datetime(2026, 12, 10, 12, 0)
    everyone = CU.build(db, prog, boss, now=now)
    assert {v["advisor"] for v in everyone["visits"]} == {"Ann", "Bob"}          # both past, never updated
    assert all(v["kind"] == "never" for v in everyone["visits"])
    only_ann = CU.build(db, prog, ann, person="Ann", now=now)
    assert {v["advisor"] for v in only_ann["visits"]} == {"Ann"}
    assert [r["advisor"] for r in only_ann["by_advisor"]] == ["Ann"]


from tests.test_outreach_program import _lead_for, program  # noqa: E402,F401
from tests.test_sci_appointment_setter import setter  # noqa: E402,F401
