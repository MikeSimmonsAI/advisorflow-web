"""Front Desk Walk-In (Dec 6). Synthetic data only; nothing is sent."""
import contextvars
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from app.models.bookit_models import BookitLovedOne, BookitWalkIn
from app.models.models import Lead, User
from app.models.program_models import HandoffSheetRow, ProgramConversation
from app.services.bookit import core, logins, practice, walkins
from app.services.bookit.core import BookitError
from app.services.programs import team_board as TB
from tests.test_outreach_program import program  # noqa: F401
from tests.test_restland_bookit import _U, _live, _team
from tests.test_sci_appointment_setter import setter  # noqa: F401

LATER = (date.today() + timedelta(days=7)).isoformat()


def _mgr():
    return core.Who(SimpleNamespace(id="u-m", full_name="Kim"), True, "Kim", None)


def _body(key, **k):
    b = {"idempotency_key": key, "first_name": "Angela", "last_name": "Testvisitor", "mobile": "(214) 555-0148",
         "email": "", "loved_ones": [{"deceased_name": "Robert Testvisitor", "relationship": "Daughter",
                                      "garden": "Garden of Faith", "section": "12", "lot": "84", "space": "2"}],
         "other_spaces": "unsure", "nearby_interest": "maybe_later", "permission_status": "not_asked"}
    b.update(k)
    return b


def _adv(db, prog, org):
    _live(db, prog)
    return core.who(db, prog, _U("u-ann"), manager=False)


def test_new_visitor_saves_and_is_visible_to_the_fsa_and_in_history(setter, sample_advisor):
    from app.services.bookit import activity
    db, org, prog, sheet, appts, mine, other = _team(setter, sample_advisor)
    ann = _adv(db, prog, org)
    r = walkins.save(db, prog, ann, _body("k1"))
    wi = r["walk_in"]
    assert wi["assisted_by"] == "Ann" and wi["assigned_advisor"] == "Ann" and wi["source"] == "front_desk_walk_in"
    assert wi["match_status"] == "new" and wi["loved_ones"][0]["garden"] == "Garden of Faith"
    lead = db.query(Lead).filter_by(id=wi["lead_id"]).one()
    assert lead.phone == "+12145550148" and lead.allow_sms is None and lead.allow_email is None   # never opted in
    # survives a fresh read, Ann can open the family, it's on her recent list and in history
    db.expire_all()
    assert walkins.for_family(db, prog, ann, lead.id)["items"][0]["id"] == wi["id"]
    assert walkins.recent(db, prog, ann)["items"][0]["id"] == wi["id"]
    hist = activity.family(db, prog, ann, lead.id)
    assert any(x["what"] == "Front desk walk-in visit" for x in hist["items"])
    # a normal save makes no follow-up, sale or appointment
    assert db.query(ProgramConversation).filter_by(lead_id=lead.id).count() == 0


def test_repeat_visit_links_and_double_submit_does_not_duplicate(setter, sample_advisor):
    db, org, prog, sheet, appts, mine, other = _team(setter, sample_advisor)
    ann = _adv(db, prog, org)
    first = walkins.save(db, prog, ann, _body("a1"))["walk_in"]
    again = walkins.save(db, prog, ann, _body("a1"))                    # retry / double click
    assert again["duplicate"] and again["walk_in"]["id"] == first["id"]
    second = walkins.save(db, prog, ann, _body("a2", first_name="", last_name="") if False else
                          _body("a2", email="angela@example.com", loved_ones=[{"deceased_name": "Mary Testvisitor",
                                                                               "relationship": "Granddaughter"}]))
    assert second["walk_in"]["lead_id"] == first["lead_id"] and second["walk_in"]["match_status"] == "linked"
    lead = db.query(Lead).filter_by(id=first["lead_id"]).one()
    assert lead.email == "angela@example.com"                          # a blank was filled
    assert db.query(BookitWalkIn).filter_by(lead_id=lead.id).count() == 2
    # established values are never overwritten
    walkins.save(db, prog, ann, _body("a3", first_name="Angie", email="angela@example.com"))
    assert db.query(Lead).filter_by(id=lead.id).one().first_name == "Angela"


def test_multiple_loved_ones_optional_fields_and_declined_contact(setter, sample_advisor):
    db, org, prog, sheet, appts, mine, other = _team(setter, sample_advisor)
    ann = _adv(db, prog, org)
    r = walkins.save(db, prog, ann, {"idempotency_key": "m1", "first_name": "Lee", "last_name": "Testfamily",
                                     "mobile": "", "contact_declined": True,
                                     "loved_ones": [{"deceased_name": "Pat Testfamily", "relationship": "Spouse"},
                                                    {"garden": "Garden of Peace"}, {}]})
    wi = r["walk_in"]
    assert len(wi["loved_ones"]) == 2 and wi["loved_ones"][0]["garden"] is None and wi["loved_ones"][1]["deceased_name"] is None
    assert wi["contact_declined"] and wi["other_spaces"] is None and wi["nearby_interest"] is None
    assert db.query(Lead).filter_by(id=wi["lead_id"]).one().phone is None          # no placeholder number


def test_validation_messages_point_at_the_field(setter, sample_advisor):
    db, org, prog, sheet, appts, mine, other = _team(setter, sample_advisor)
    ann = _adv(db, prog, org)
    for body, field in ((_body("v1", mobile="214-55"), "mobile"),
                        (_body("v2", mobile="", email=""), "mobile"),
                        (_body("v3", loved_ones=[{"relationship": "Son"}]), "loved_0"),
                        (_body("v4", first_name=""), "first_name"),
                        (_body("v5", permission_status="granted"), "permitted_channels")):
        with pytest.raises(BookitError) as e:
            walkins.save(db, prog, ann, body)
        assert e.value.field == field
    assert db.query(BookitWalkIn).count() == 0


def test_ambiguous_match_is_flagged_never_merged(setter, sample_advisor):
    db, org, prog, sheet, appts, mine, other = _team(setter, sample_advisor)
    ann = _adv(db, prog, org)
    a = Lead(organization_id=org.id, first_name="X", last_name="One", phone="+12145550199")
    b = Lead(organization_id=org.id, first_name="Y", last_name="Two", email="shared@example.com")
    db.add_all([a, b])
    db.commit()
    r = walkins.save(db, prog, ann, _body("amb", mobile="2145550199", email="shared@example.com"))
    wi = r["walk_in"]
    assert wi["match_status"] == "review" and wi["lead_id"] not in (a.id, b.id)
    assert db.query(Lead).filter_by(id=a.id).one().first_name == "X" and db.query(Lead).filter_by(id=b.id).one().last_name == "Two"
    # a name alone never links
    r2 = walkins.save(db, prog, ann, _body("name", first_name="X", last_name="One", mobile="", contact_declined=True))
    assert r2["walk_in"]["lead_id"] != a.id and r2["walk_in"]["match_status"] == "new"


def test_save_and_follow_up_reaches_the_chosen_advisor_once(setter, sample_advisor):
    db, org, prog, sheet, appts, mine, other = _team(setter, sample_advisor)
    w = _mgr()
    r = walkins.save(db, prog, w, _body("f1", follow_up=True, follow_up_on=LATER, assigned_advisor="Bob"))
    fu = r["walk_in"]["follow_up_id"]
    assert fu and db.query(HandoffSheetRow).filter_by(row_id=fu).one().assigned_to == "Bob"
    assert fu in [f["id"] for f in TB.work(db, prog, person="Bob")["follow_ups"]]
    assert fu not in [f["id"] for f in TB.work(db, prog, person="Ann")["follow_ups"]]
    walkins.save(db, prog, w, _body("f1", follow_up=True, follow_up_on=LATER, assigned_advisor="Bob"))   # retry
    lead = r["walk_in"]["lead_id"]
    assert db.query(ProgramConversation).filter_by(lead_id=lead).count() == 1
    assert db.query(HandoffSheetRow).filter(HandoffSheetRow.row_id.like("FU-%"), HandoffSheetRow.lead_id == lead).count() == 1
    # a follow-up needs a date
    with pytest.raises(BookitError) as e:
        walkins.save(db, prog, w, _body("f2", follow_up=True, follow_up_on=""))
    assert e.value.field == "follow_up_on"


def test_permissions_and_cross_advisor_access(setter, sample_advisor):
    db, org, prog, sheet, appts, mine, other = _team(setter, sample_advisor)
    ann = _adv(db, prog, org)
    bob = core.who(db, prog, _U("u-bob"), manager=False)
    with pytest.raises(BookitError) as e:                                     # an FSA can't assign someone else
        walkins.save(db, prog, ann, _body("p1", assigned_advisor="Bob"))
    assert e.value.status == 403
    r = walkins.save(db, prog, ann, _body("p2", permission_status="declined"))
    lead_id = r["walk_in"]["lead_id"]
    lead = db.query(Lead).filter_by(id=lead_id).one()
    assert lead.allow_sms is False and lead.allow_email is False and lead.allow_voice is False
    # a later "granted" never weakens that refusal
    walkins.save(db, prog, ann, _body("p3", permission_status="granted", permitted_channels=["text"]))
    assert db.query(Lead).filter_by(id=lead_id).one().allow_sms is False
    # Bob can't read Ann's walk-in family, and doesn't see it in his list
    with pytest.raises(BookitError) as e:
        walkins.for_family(db, prog, bob, lead_id)
    assert e.value.status == 404
    assert walkins.recent(db, prog, bob)["items"] == []


def test_garden_and_interest_filters_use_saved_fields(setter, sample_advisor):
    db, org, prog, sheet, appts, mine, other = _team(setter, sample_advisor)
    w = _mgr()
    walkins.save(db, prog, w, _body("g1", mobile="2145550101"))
    walkins.save(db, prog, w, _body("g2", mobile="2145550102", nearby_interest="yes",
                                    loved_ones=[{"deceased_name": "Z", "garden": "Garden of Peace"}]))
    assert len(walkins.search(db, prog, w, garden="garden of faith")["items"]) == 1
    assert len(walkins.search(db, prog, w, interest="yes")["items"]) == 1
    assert len(walkins.search(db, prog, w, source="front_desk_walk_in")["items"]) == 2
    assert walkins.options(db, prog)["gardens"] == ["Garden of Faith", "Garden of Peace"]


def test_practice_walk_ins_stay_in_practice_and_reset_clears_them(setter, sample_advisor):
    db, org, prog, sheet, appts, mine, other = _team(setter, sample_advisor)
    _live(db, prog)
    boss_user = db.query(User).filter(User.id == sample_advisor.id).first()
    boss = core.who(db, prog, _U("owner"), manager=True)
    logins.set_test_login(db, prog, boss, boss_user, "practice+wi@example.com", "Test Advisor")
    db.commit()
    u = db.query(User).filter(User.email == "practice+wi@example.com").one()
    real = Lead(organization_id=org.id, first_name="Real", last_name="Family", phone="+12145550148")
    db.add(real)
    db.commit()

    def run():
        w = core.who(db, prog, u, manager=False)
        r = walkins.save(db, prog, w, _body("pr1", follow_up=True, follow_up_on=LATER))
        return r["walk_in"]
    wi = contextvars.copy_context().run(run)
    lead = db.query(Lead).filter_by(id=wi["lead_id"]).one()
    assert lead.id != real.id and lead.is_test and lead.source == practice.MARK      # never linked to a real family
    assert walkins.recent(db, prog, _mgr())["items"] == []                         # not in real lists
    assert walkins.search(db, prog, _mgr(), garden="Garden of Faith")["items"] == []
    practice.reset(db, prog, sample_advisor.id)
    db.commit()
    assert db.query(BookitWalkIn).filter_by(id=wi["id"]).count() == 0
    assert db.query(BookitLovedOne).filter_by(walk_in_id=wi["id"]).count() == 0
