"""Quote & outcome per reviewed item (Dec 6 drawer). Synthetic data only."""
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from app.models.bookit_models import BookitAudit, BookitQuote, BookitSale
from app.services.bookit import core, quotes
from app.services.bookit.core import BookitError
from tests.test_outreach_program import program  # noqa: F401
from tests.test_restland_bookit import _team
from tests.test_sci_appointment_setter import setter  # noqa: F401

TODAY = date.today().isoformat()
LATER = (date.today() + timedelta(days=30)).isoformat()


def _mgr():
    return core.Who(SimpleNamespace(id="u-m", full_name="Kim"), True, "Kim", None)


def _unsold(base=None, amount="2,495.00"):
    return {"base_id": base, "offered": "yes", "offer_name": "Standard burial vault", "offer_details": "Single vault",
            "quoted_amount": amount, "quote_date": TODAY, "outcome": "no", "reason": "Price / budget",
            "target_amount": "2,100", "follow_up_on": LATER, "pricing_notes": "Revisit pricing."}


def test_ownership_and_outcome_stay_separate_and_unanswered_stays_unanswered(setter, sample_advisor):
    db, org, prog, sheet, appts, mine, other = _team(setter, sample_advisor)
    w = _mgr()
    v = quotes.for_appointment(db, prog, w, mine.id)
    assert [i["item"] for i in v["items"]] == list(quotes.ITEMS)
    assert all(i["has"] is None and i["status"] == "not_quoted" for i in v["items"])      # nothing defaulted to No
    quotes.ownership(db, prog, w, mine.id, "vault", "no", None)
    v = quotes.for_appointment(db, prog, w, mine.id)
    vault = next(i for i in v["items"] if i["item"] == "vault")
    assert vault["has"] == "no" and vault["status"] == "not_quoted"                    # "No" is not a lost sale
    assert db.query(BookitQuote).count() == 0
    # an item never offered is recorded as not offered, never as a lost sale, and needs no amount
    r = quotes.save(db, prog, w, mine.id, "memorial", {"offered": "no", "no_offer_notes": "Already has one"})
    assert r["saved"] == "saved" and r["item"]["status"] == "not_offered"
    assert r["item"]["quote"]["outcome"] is None and r["item"]["quote"]["quoted_cents"] is None


def test_unsold_quote_saves_and_reloads_and_a_reprice_keeps_the_original(setter, sample_advisor):
    db, org, prog, sheet, appts, mine, other = _team(setter, sample_advisor)
    w = _mgr()
    r = quotes.save(db, prog, w, mine.id, "vault", _unsold())
    assert r["saved"] == "saved" and r["item"]["status"] == "not_sold"
    q = r["item"]["quote"]
    assert q["quoted_cents"] == 249500 and q["target_cents"] == 210000 and q["reason"] == "Price / budget"
    again = quotes.for_appointment(db, prog, w, mine.id)
    assert next(i for i in again["items"] if i["item"] == "vault")["quote"]["quoted_cents"] == 249500
    # stale base: refused, nothing changed
    with pytest.raises(BookitError) as e:
        quotes.save(db, prog, w, mine.id, "vault", _unsold(base=None, amount="1,999"))
    assert e.value.status == 409
    r2 = quotes.save(db, prog, w, mine.id, "vault", _unsold(base=q["id"], amount="2,295"))
    assert r2["action"] == "revised"
    hist = r2["item"]["history"]
    assert [h["quoted_cents"] for h in hist] == [229500, 249500]                          # original kept
    assert db.query(BookitQuote).filter_by(item="vault", current=True).count() == 1
    assert db.query(BookitAudit).filter_by(entity="quote").count() == 2


def test_draft_is_corrected_in_place_and_errors_name_the_field(setter, sample_advisor):
    db, org, prog, sheet, appts, mine, other = _team(setter, sample_advisor)
    w = _mgr()
    r = quotes.save(db, prog, w, mine.id, "paf", {"offered": "yes", "offer_name": "PAF"})
    assert r["saved"] == "draft" and "quoted_amount" in r["fields"] and r["item"]["status"] == "draft"
    r2 = quotes.save(db, prog, w, mine.id, "paf", {"base_id": r["item"]["quote"]["id"], "offered": "yes",
                                                    "offer_name": "PAF", "quoted_amount": "0", "quote_date": TODAY,
                                                    "outcome": "pending", "next_step": "Call back"})
    assert r2["action"] == "corrected" and r2["saved"] == "saved"
    assert r2["item"]["quote"]["quoted_cents"] == 0                                       # $0 is not "empty"
    assert db.query(BookitQuote).filter_by(item="paf").count() == 1
    with pytest.raises(BookitError) as e:
        quotes.save(db, prog, w, mine.id, "travel", {"offered": "yes", "quoted_amount": "abc"})
    assert e.value.field == "quoted_amount"


def test_sold_item_records_one_sale_with_the_final_amount_and_mixed_outcomes(setter, sample_advisor):
    db, org, prog, sheet, appts, mine, other = _team(setter, sample_advisor)
    w = _mgr()
    sold = {"offered": "yes", "offer_name": "Bronze marker", "quoted_amount": "3,000", "quote_date": TODAY,
            "outcome": "yes", "final_amount": "2,850.00", "sale_date": TODAY, "contract_ref": "C-TEST-1"}
    r = quotes.save(db, prog, w, mine.id, "memorial", dict(sold))
    assert r["sale"] and not r["sale"]["duplicate"]
    s = db.query(BookitSale).filter_by(id=r["sale"]["id"]).one()
    assert s.net_cents == 285000 and s.appointment_id == mine.id and s.contract_ref == "C-TEST-1"
    q = r["item"]["quote"]
    assert q["quoted_cents"] == 300000 and q["final_cents"] == 285000 and q["sale_id"] == s.id
    # saved again (retry / reopen): no second sale
    r2 = quotes.save(db, prog, w, mine.id, "memorial", dict(sold, base_id=q["id"]))
    assert r2.get("unchanged") or r2["sale"]["duplicate"]
    assert db.query(BookitSale).filter_by(appointment_id=mine.id).count() == 1
    # another item at the same appointment stays unsold
    quotes.save(db, prog, w, mine.id, "vault", _unsold())
    v = {i["item"]: i["status"] for i in quotes.for_appointment(db, prog, w, mine.id)["items"]}
    assert v["memorial"] == "sold" and v["vault"] == "not_sold" and v["space"] == "not_quoted"


def test_unsold_quote_follow_up_is_never_duplicated(setter, sample_advisor):
    from app.models.program_models import ProgramConversation
    db, org, prog, sheet, appts, mine, other = _team(setter, sample_advisor)
    w = _mgr()
    r = quotes.save(db, prog, w, other.id, "vault", _unsold())
    q = r["item"]["quote"]
    quotes.save(db, prog, w, other.id, "travel", dict(_unsold(), offer_name="Travel package"))
    convs = db.query(ProgramConversation).filter_by(lead_id=other.lead_id).all()
    assert len(convs) <= 1
    assert any("follow-up" in x.lower() for x in r["results"])
    # open quotes show for the family (the follow-up screen)
    opn = quotes.open_for_family(db, prog, other.lead_id)
    assert {o["item"] for o in opn} >= {"vault"} and opn[0]["quote"]["reason"] == "Price / budget"
    assert q["follow_up_on"] == LATER


def test_review_submits_on_item_details_alone_and_old_review_text_is_kept(setter, sample_advisor):
    from app.services.bookit import interactions as I
    db, org, prog, sheet, appts, mine, other = _team(setter, sample_advisor)
    w = _mgr()
    with pytest.raises(BookitError) as e:                                   # nothing at all: not submitted
        I.save(db, prog, w, "u-m", "appointment_review", mine.id, {"data": {}, "submit": True, "submit_key": "k0"})
    assert "What they have and need" in str(e.value)
    quotes.ownership(db, prog, w, mine.id, "space", "yes", None)
    r = I.save(db, prog, w, "u-m", "appointment_review", mine.id, {"data": {}, "submit": True, "submit_key": "k1"})
    assert r["record"]["status"] == "submitted"
    # earlier review fields (what was discussed, decision, next action) are still accepted and kept
    r2 = I.save(db, prog, w, "u-m", "appointment_review", other.id,
                {"data": {"arrangements_reviewed": "Old style", "decision": "Not ready", "general_notes": "Visit note"},
                 "submit": True, "submit_key": "k2"})
    assert r2["record"]["data"]["arrangements_reviewed"] == "Old style" and r2["record"]["data"]["general_notes"] == "Visit note"


def test_assigned_advisor_gets_the_quote_follow_up_and_advisors_cannot_assign_others(setter, sample_advisor):
    from app.models.program_models import HandoffSheetRow
    from tests.test_restland_bookit import _U, _live
    db, org, prog, sheet, appts, mine, other = _team(setter, sample_advisor)
    w = _mgr()
    owner = db.query(HandoffSheetRow).filter_by(organization_id=org.id, row_id=other.id).one().assigned_to
    pick = "Ann" if owner != "Ann" else "Bob"
    r = quotes.save(db, prog, w, other.id, "vault", dict(_unsold(), assigned_advisor=pick))
    fu = r["item"]["quote"]["follow_up_id"]
    if fu:                                                   # scheduled (no visit booked ahead)
        rec = db.query(HandoffSheetRow).filter_by(organization_id=org.id, row_id=fu).one()
        assert rec.assigned_to == pick
        # a second quote for the same family reuses that follow-up (no duplicate)
        r2 = quotes.save(db, prog, w, other.id, "travel", dict(_unsold(), offer_name="Travel", assigned_advisor=pick))
        assert r2["item"]["quote"]["follow_up_id"] == fu
        assert db.query(HandoffSheetRow).filter(HandoffSheetRow.organization_id == org.id,
                                                HandoffSheetRow.row_id.like("FU-%"),
                                                HandoffSheetRow.lead_id == other.lead_id).count() == 1
    else:
        assert any("not scheduled" in x for x in r["results"])
    # an advisor can't hand a quote follow-up to someone else
    _live(db, prog)
    adv_name = db.query(HandoffSheetRow).filter_by(organization_id=org.id, row_id=mine.id).one().assigned_to
    adv = core.who(db, prog, _U("u-ann" if adv_name == "Ann" else "u-bob"), manager=False)
    stranger = "Bob" if adv_name == "Ann" else "Ann"
    with pytest.raises(BookitError) as e:
        quotes.save(db, prog, adv, mine.id, "paf", dict(_unsold(), offer_name="PAF", assigned_advisor=stranger))
    assert e.value.status == 403


def test_ownership_changed_in_the_drawer_saves_only_with_save_details(setter, sample_advisor):
    db, org, prog, sheet, appts, mine, other = _team(setter, sample_advisor)
    w = _mgr()
    quotes.ownership(db, prog, w, mine.id, "vault", "yes", None)
    ver = quotes.for_appointment(db, prog, w, mine.id)["assessment_version"]
    # Save details with a staged ownership change and no offer answer: only ownership changes, no empty quote
    r = quotes.save(db, prog, w, mine.id, "vault", {"has": "no", "assessment_version": ver})
    assert r["item"]["has"] == "no" and db.query(BookitQuote).count() == 0
    # a drawer that never sends `has` (cancelled / unchanged) leaves it alone
    r2 = quotes.save(db, prog, w, mine.id, "vault", dict(_unsold()))
    assert r2["item"]["has"] == "no"
    # a stale assessment version is refused and nothing is saved
    with pytest.raises(BookitError) as e:
        quotes.save(db, prog, w, mine.id, "space", {"has": "yes", "assessment_version": ver})
    assert e.value.status == 409
