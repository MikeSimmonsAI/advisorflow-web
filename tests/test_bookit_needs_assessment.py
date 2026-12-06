"""Dec 5 enhancement directive: Family Needs Assessment, opportunities,
production approval and goals. Synthetic records only."""
import pytest

from app.models.bookit_models import BookitAssessment, BookitAudit, BookitNotification, BookitOpportunity
from app.services.bookit import assessment as A, core, sales
from tests.test_outreach_program import _lead_for, program  # noqa: F401
from tests.test_restland_bookit import _U, _live, _team
from tests.test_sci_appointment_setter import setter  # noqa: F401


def _full(**over):
    body = {"spaces_owned": 4, "spaces_occupied": 1, "spaces_needed": 2, "pta_status": "completed",
            "pta_completed_on": "2026-12-05", "next_action": "Call back with memorial options",
            "follow_up_on": "2026-12-12",
            "products": {"vault": {"status": "needed", "quantity": 1, "value": "1,250.00"},
                         "memorial": {"status": "partial", "notes": "Has a flat marker"},
                         "memorial_additions": {"status": "not_applicable"},
                         "opening_closing": {"status": "already_has"},
                         "paf": {"status": "declined"}, "travel": {"status": "unknown"}}}
    body.update(over)
    return body


def test_every_product_and_status_is_a_choice():
    o = A.options()
    # Dec 6 case file: cemetery space, funeral, cremation and other added (optional)
    assert [p["key"] for p in o["products"]] == ["space", "vault", "memorial", "memorial_additions", "opening_closing",
                                                 "paf", "travel", "funeral", "cremation", "other"]
    assert [p["key"] for p in o["products"] if not p["optional"]] == ["vault", "memorial", "memorial_additions",
                                                                       "opening_closing", "paf", "travel"]
    # confirmed on file, customer-reported, needed, unknown and needs verification are all different answers
    assert [s["label"] for s in o["statuses"]] == ["Confirmed on file", "Customer says they have it", "Confirmed needed",
                                                   "Partly covered", "Needs verification", "Unknown",
                                                   "Not applicable", "Declined"]


def test_assessment_draft_then_complete_makes_structured_record_and_opportunities_once(setter, sample_advisor):
    db, org, prog, sheet, appts, mine, other = _team(setter, sample_advisor)
    _live(db, prog)
    ann = core.who(db, prog, _U("u-ann"), manager=False)
    # draft: spaces calculated on the server, nothing else created
    out = A.save(db, prog, ann, mine.id, mine.lead_id, "Ann", {"spaces_owned": 4, "spaces_occupied": 1,
                                                                "spaces_available": 99})
    db.commit()
    assert out["assessment"]["status"] == "draft" and out["assessment"]["spaces_available"] == 3
    assert db.query(BookitOpportunity).count() == 0
    v = out["assessment"]["version"]
    # validation
    for bad in ({"spaces_owned": -1}, {"spaces_owned": 1, "spaces_occupied": 2}, {"spaces_owned": "two"},
                {"products": {"vault": {"status": "maybe"}}}, {"products": {"boat": {"status": "needed"}}},
                {"pta_status": "sorta"}, {"products": {"vault": {"value": "-5"}}}):
        with pytest.raises(core.BookitError):
            A.save(db, prog, ann, mine.id, mine.lead_id, "Ann", dict(bad))
        db.rollback()
    with pytest.raises(core.BookitError) as e:                    # complete needs every answer
        A.save(db, prog, ann, mine.id, mine.lead_id, "Ann", {"complete": True, "version": v})
    assert "Vault" in str(e.value) and "Permission to Access" in str(e.value)
    db.rollback()
    v = A.get(db, org.id, mine.id).version
    done = A.save(db, prog, ann, mine.id, mine.lead_id, "Ann", _full(complete=True, version=v))
    db.commit()
    a = done["assessment"]
    assert a["status"] == "completed" and a["products"]["vault"]["value_cents"] == 125000
    assert sorted(o["category"] for o in done["opportunities_created"]) == ["memorial", "spaces", "vault"]
    # stored as columns + JSON, not notes
    row = db.query(BookitAssessment).one()
    assert row.spaces_needed == 2 and row.pta_status == "completed" and row.notes is None
    # PTA flows to the family's paperwork record
    from app.services.bookit import workflow
    assert workflow.paperwork(db, org.id, mine.lead_id).pta_status == "completed"
    # saving again never duplicates opportunities
    again = A.save(db, prog, ann, mine.id, mine.lead_id, "Ann", _full(complete=True, version=a["version"]))
    assert again["opportunities_created"] == [] and db.query(BookitOpportunity).count() == 3
    # stale version is a conflict
    with pytest.raises(core.BookitError) as e:
        A.save(db, prog, ann, mine.id, mine.lead_id, "Ann", {"notes": "x", "version": 1})
    assert e.value.status == 409
    db.rollback()
    assert db.query(BookitAudit).filter_by(entity="assessment").count() >= 2


def test_opportunities_are_private_and_estimates_are_never_production(setter, sample_advisor):
    db, org, prog, sheet, appts, mine, other = _team(setter, sample_advisor)
    _live(db, prog)
    ann = core.who(db, prog, _U("u-ann"), manager=False)
    bob = core.who(db, prog, _U("u-bob"), manager=False)
    A.save(db, prog, ann, mine.id, mine.lead_id, "Ann", _full(complete=True))
    assert len(A.opportunities(db, org.id, ann)) == 3 and A.opportunities(db, org.id, bob) == []
    opp = A.opportunities(db, org.id, ann)[0]
    with pytest.raises(core.BookitError):
        A.save_opportunity(db, org.id, bob, {"status": "sold"}, opp.id)
    A.save_opportunity(db, org.id, ann, {"status": "pending_decision"}, opp.id)
    with pytest.raises(core.BookitError):
        A.save_opportunity(db, org.id, ann, {"advisor": "Bob"}, opp.id)     # only management reassigns
    p = A.production(db, prog, ann)
    assert p["all"]["count"] == 0 and p["all"]["gross_cents"] == 0
    assert p["open_opportunities"] == 3 and p["open_opportunity_value_cents"] == 125000


def test_production_counts_every_recorded_sale_and_goals_are_never_invented(setter, sample_advisor):
    db, org, prog, sheet, appts, mine, other = _team(setter, sample_advisor)
    _live(db, prog)
    ann = core.who(db, prog, _U("u-ann"), manager=False)
    s = sales.record(db, org.id, ann, {"idempotency_key": "k1", "lines": [
        {"category": "Memorial / marker", "quantity": 1, "unit_price": "2,000"}]},
        {"lead_id": mine.lead_id, "appointment_id": mine.id, "assigned_advisor": "Ann"})["sale"]
    assert "approval_status" not in s                                           # no approval step (owner, Dec 5)
    p = A.production(db, prog, ann)
    assert p["month"]["gross_cents"] == 200000 and p["all"]["count"] == 1
    assert p["monthly_goal_cents"] is None and p["goal_pct"] is None              # no invented goal
    boss = core.who(db, prog, _U("owner"), manager=True)
    A.set_goals(db, prog, boss, {"advisors": {"Ann": "4,000"}})
    with pytest.raises(core.BookitError):
        A.set_goals(db, prog, boss, {"advisors": {"Nobody": "1"}})
    with pytest.raises(core.BookitError):
        A.set_goals(db, prog, ann, {"advisors": {"Ann": "9"}})
    assert A.production(db, prog, ann)["goal_pct"] == 50.0


def test_update_fields_follow_the_outcome(setter, sample_advisor):
    from app.services.bookit import workflow
    db, org, prog, sheet, appts, mine, other = _team(setter, sample_advisor)
    _live(db, prog)
    ann = core.who(db, prog, _U("u-ann"), manager=False)
    with pytest.raises(core.BookitError):
        workflow.close_ticket(db, prog, ann, mine.id, {"outcome": "No-Show", "noshow_reason": "made up"})
    db.rollback()
    with pytest.raises(core.BookitError) as e:                 # owner, Dec 6: say what was tried
        workflow.close_ticket(db, prog, ann, mine.id, {"outcome": "No-Show", "noshow_reason": "Forgot"})
    assert "what you tried" in str(e.value)
    db.rollback()
    r = workflow.close_ticket(db, prog, ann, mine.id, {"outcome": "No-Show", "noshow_reason": "Forgot",
                                                       "contact_attempt": "Called - voicemail"})
    db.commit()
    assert r["disposition"]["noshow_reason"] == "Forgot"
    with pytest.raises(core.BookitError) as e:
        workflow.close_ticket(db, prog, ann, mine.id, {"close": True, "final_notes": "x"})
    assert "next follow-up date" in str(e.value)
    db.rollback()
    done = workflow.close_ticket(db, prog, ann, mine.id, {"close": True, "final_notes": "Left a voicemail",
                                                          "follow_up_on": "2026-12-08", "next_action": "Call Monday"})
    assert not done["disposition"]["is_draft"] and done["disposition"]["next_action"] == "Call Monday"
    with pytest.raises(core.BookitError) as e:
        workflow.close_ticket(db, prog, ann, other.id, {})
    db.rollback()
