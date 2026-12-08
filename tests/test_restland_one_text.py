"""Restland File Review texts fit in ONE text each (owner, Dec 7 2026).

Every Restland text, rendered the way delivery renders it (short sender line,
no long sign-off on top, first name, the family's link or the short time
offer), stays at or under 160 plain characters for an 11-letter first name
and the longest offer wording. Synthetic data; nothing is sent."""
import json
from datetime import datetime
from types import SimpleNamespace

from app.services.programs import booking_policy as bp
from app.services.programs import identity
from app.services.programs import restland_one_text as one

GSM = set("@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ !\"#¤%&'()*+,-./0123456789:;<=>?¡ABCDEFGHIJKLMNOPQRSTUVWXYZ"
          "ÄÖÑÜ§¿abcdefghijklmnopqrstuvwxyzäöñüà")
LINK = "https://restland.evosyspro.live/yee8q"
LONG_OFFER = "Wednesday at 10:30am or 2:30pm?"


def _prog(**kw):
    base = dict(primary_contact_name="Mike Simmons", customer_identity_locked=True,
                booking_policy_json=json.dumps({"sms_short_identity": one.SHORT_IDENTITY}))
    base.update(kw)
    return SimpleNamespace(**base)


def _prof():
    return SimpleNamespace(official_name="Restland Cemetery and Funeral Home", sms_identity_name=None,
                           email_display_name=None)


def _rendered(n, first="Christopher", offer=LONG_OFFER):
    body = identity.render(one.NEW[n], {"first_name": first, "booking_link": LINK, "short_offer": offer})
    return identity.with_signoff(_prog(), _prof(), body)


def test_every_text_is_one_text_with_a_long_name_and_the_longest_offer():
    for n in one.NEW:
        msg = _rendered(n)
        assert len(msg) <= 160, (n, len(msg), msg)
        assert set(msg) <= GSM, n                       # plain characters only
        assert msg.endswith("Reply STOP to opt out.")
        assert "Mike Simmons with Restland" in msg
        assert "Restland Cemetery and Funeral Home" not in msg   # no long sign-off added on top


def test_texts_1_3_5_carry_the_link_and_2_4_offer_two_times():
    for n in (1, 3, 5):
        assert LINK in _rendered(n) and LONG_OFFER not in _rendered(n)
    for n in (2, 4):
        assert LONG_OFFER in _rendered(n) and LINK not in _rendered(n)


def test_without_the_short_identity_the_long_signoff_still_applies():
    body = identity.render(one.NEW[2], {"first_name": "Pat", "short_offer": "Friday at 10am or 1pm?"})
    out = identity.with_signoff(_prog(booking_policy_json=None), _prof(), body)
    assert "- Mike Simmons, Restland Cemetery and Funeral Home Reply STOP to opt out." in out


def test_a_short_identity_must_start_with_the_programs_own_person():
    assert identity.short_identity(_prog()) == "Mike Simmons with Restland"
    other = _prog(booking_policy_json=json.dumps({"sms_short_identity": "Somebody Else with Restland"}))
    assert identity.short_identity(other) is None


def test_short_clock_and_offer_words():
    assert bp._short_clock(datetime(2026, 12, 11, 10, 0)) == "10am"
    assert bp._short_clock(datetime(2026, 12, 11, 13, 0)) == "1pm"
    assert bp._short_clock(datetime(2026, 12, 11, 14, 30)) == "2:30pm"
    assert bp.tomorrow_offer(None, None, {}, short=True) == bp.SHORT_ASK


def _family(db, org_id, sms1, sms_rest):
    from app.models.program_models import CampaignFamily
    fam = CampaignFamily(organization_id=org_id, key=one.FAMILY_KEY, name="Family File Review",
                         sms_template=sms1, is_active=True,
                         touch_copy_json=json.dumps({"sms": sms_rest, "meta": {}}))
    db.add(fam)
    db.commit()
    return fam


def test_apply_swaps_the_exact_old_wording_and_keeps_edited_texts(db_session, sample_org):
    edited = "Hi {full_name}, a text Mike changed by hand. Reply STOP to opt out."
    fam = _family(db_session, sample_org.id, one.OLD[1],
                  {"2": one.OLD[2], "3": edited, "4": one.OLD[4], "5": one.OLD[5]})
    out = one.apply(db_session)
    assert out["changed"] == 4 and out["kept_edited"] == ["text 3"]
    db_session.refresh(fam)
    copy = json.loads(fam.touch_copy_json)
    assert fam.sms_template == one.NEW[1]
    assert copy["sms"]["2"] == one.NEW[2] and copy["sms"]["3"] == edited and copy["sms"]["5"] == one.NEW[5]
    assert copy["meta"]["sms:2"]["updated_by"] == one.EDITOR
    again = one.apply(db_session)                       # idempotent
    assert again["changed"] == 0


def test_campaign_editor_accepts_the_new_placeholders():
    from app.services.programs import campaigns
    fam = SimpleNamespace(key=one.FAMILY_KEY, sms_template=one.NEW[1], email_subject_template="",
                          email_body_template="", touch_copy_json=json.dumps({"sms": {str(k): v for k, v in
                                                                                       one.NEW.items() if k > 1}}))
    probs = [p for p in campaigns.copy_problems(fam) if "isn't available" in p]
    assert probs == []
