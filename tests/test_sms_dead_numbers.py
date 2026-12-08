"""Dec 7 2026 owner decision: when the carrier says a number does not exist
(Twilio 30005), stop texting it and put it on the do-not-contact list "for
now". Other carrier codes keep their own rules. Synthetic data; nothing is
sent."""
from datetime import datetime, timedelta
from unittest.mock import AsyncMock, patch

from app.models.models import Message, SuppressionEntry, SuppressionSource
from app.models.sms_recovery_models import SmsRecoveryEvent
from app.services import sms_recovery as R
from app.services import sms_recovery_policy as P
from app.services.compliance_service import is_phone_suppressed
from tests.test_cadence_engine import _lead


def _msg(db, lead, adv, *, status="undelivered", code="30005", sid="SMdead0001", hours_ago=2):
    m = Message(lead_id=lead.id, sender_id=adv.id, body="Hello", twilio_sid=sid, send_source="cadence",
                sent_at=datetime.utcnow() - timedelta(hours=hours_ago), delivery_status=status, error_code=code)
    db.add(m)
    db.commit()
    return m


def _callback(client, sid, status, code=None):
    data = {"MessageSid": sid, "MessageStatus": status}
    if code:
        data["ErrorCode"] = code
    with patch("app.routers.sms_router.guard_status_callback", new=AsyncMock(return_value=None)):
        return client.post("/sms/webhook/status-callback", data=data)


def _entries(db, org):
    return db.query(SuppressionEntry).filter(SuppressionEntry.organization_id == org.id).all()


def test_the_default_rule_for_30005_is_suppress():
    assert P.DEFAULT_RULES["30005"]["action"] == P.SUPPRESS_NUMBER
    assert P.validate({"30005": {"action": "suppress_number"}})["30005"]["action"] == P.SUPPRESS_NUMBER


def test_a_30005_receipt_puts_the_number_on_the_do_not_contact_list(client, db_session, sample_org,
                                                                     sample_advisor):
    lead = _lead(db_session, sample_org, sample_advisor, phone="12145556001")
    _msg(db_session, lead, sample_advisor, status="sent", code=None, sid="SMdeadA")
    assert _callback(client, "SMdeadA", "undelivered", "30005").status_code == 200
    [entry] = _entries(db_session, sample_org)
    assert entry.phone == "12145556001" and entry.source == SuppressionSource.NUMBER_NOT_FOUND
    assert "does not exist" in entry.reason
    assert is_phone_suppressed(db_session, sample_org.id, lead.phone)
    assert db_session.query(SmsRecoveryEvent).filter_by(lead_id=lead.id, kind="suppressed").count() == 1
    db_session.refresh(lead)
    assert lead.status == "new"                          # the family record itself is untouched


def test_the_same_receipt_twice_writes_one_entry(client, db_session, sample_org, sample_advisor):
    lead = _lead(db_session, sample_org, sample_advisor, phone="12145556002")
    _msg(db_session, lead, sample_advisor, status="sent", code=None, sid="SMdeadB")
    for _ in range(3):
        assert _callback(client, "SMdeadB", "undelivered", "30005").status_code == 200
    assert len(_entries(db_session, sample_org)) == 1


def test_an_existing_stop_keeps_its_own_reason(client, db_session, sample_org, sample_advisor):
    from app.services.compliance_service import add_suppression_entry_from_reply
    lead = _lead(db_session, sample_org, sample_advisor, phone="12145556003")
    add_suppression_entry_from_reply(db_session, sample_org.id, lead.phone, "replied STOP")
    _msg(db_session, lead, sample_advisor, status="sent", code=None, sid="SMdeadC")
    _callback(client, "SMdeadC", "undelivered", "30005")
    [entry] = _entries(db_session, sample_org)
    assert entry.source == SuppressionSource.REPLY_STOP and entry.reason == "replied STOP"


def test_phone_off_and_landline_are_not_put_on_the_list(client, db_session, sample_org, sample_advisor):
    for i, code in enumerate(("30003", "30006", "30007")):
        lead = _lead(db_session, sample_org, sample_advisor, phone="1214555610%d" % i)
        _msg(db_session, lead, sample_advisor, status="sent", code=None, sid="SMkeep%d" % i)
        _callback(client, "SMkeep%d" % i, "undelivered", code)
    assert _entries(db_session, sample_org) == []


def test_the_backfill_picks_up_failures_from_before_the_rule(db_session, sample_org, sample_advisor):
    dead = _lead(db_session, sample_org, sample_advisor, phone="12145556201")
    off = _lead(db_session, sample_org, sample_advisor, phone="12145556202")
    ok = _lead(db_session, sample_org, sample_advisor, phone="12145556203")
    _msg(db_session, dead, sample_advisor, code="30005", sid="SMold1", hours_ago=200)
    _msg(db_session, dead, sample_advisor, code="30005", sid="SMold2", hours_ago=100)
    _msg(db_session, off, sample_advisor, code="30003", sid="SMold3")
    _msg(db_session, ok, sample_advisor, status="delivered", code=None, sid="SMold4")
    assert R.backfill_dead_numbers(db_session) == {"suppressed": 1}
    assert [e.phone for e in _entries(db_session, sample_org)] == ["12145556201"]
    assert R.backfill_dead_numbers(db_session) == {"suppressed": 0}      # idempotent


def test_a_suppressed_number_is_refused_by_the_send_path(client, db_session, sample_org, sample_advisor):
    import pytest
    from app.services import sms_service
    lead = _lead(db_session, sample_org, sample_advisor, phone="12145556301")
    _msg(db_session, lead, sample_advisor, status="sent", code=None, sid="SMdeadD")
    _callback(client, "SMdeadD", "undelivered", "30005")
    before = db_session.query(Message).count()
    with pytest.raises(ValueError):
        sms_service.send_sms(db_session, sample_advisor, lead, "Hello again", include_booking_link=False)
    assert db_session.query(Message).count() == before                 # nothing sent
