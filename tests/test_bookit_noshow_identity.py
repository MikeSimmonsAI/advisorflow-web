"""Dec 5 add-on: no-show follow-up (only after a RECORDED no-show, off until
switched on, re-checked before sending) and the family's advisor as the
sender name (off until switched on). Synthetic data; senders are recorders."""
import json
from datetime import datetime, timedelta

from app.models.models import BookingLink
from app.models.program_models import HandoffSheetRow, ProgramConversationTurn
from app.services.programs import appointment_notifications as AN
from app.services.programs import appointment_ops as OPS
from app.services.programs import identity
from tests.test_restland_booking_cadence import configured, prog_of, rl  # noqa: F401 (fixture)
from tests.test_restland_notifications_rounds import Sent, _activate_since, _booking, _enable, _rows


def _bookit(rl, **kw):
    prog = prog_of(rl)
    raw = json.loads(prog.booking_policy_json)
    raw.setdefault("bookit", {}).update(kw)
    prog.booking_policy_json = json.dumps(raw)
    rl["db"].commit()


def _noshow(rl, idx, hours_ago=3):
    start = AN._local(datetime.utcnow() - timedelta(hours=hours_ago)).replace(second=0, microsecond=0)
    b = _booking(rl, rl["leads"][idx], start, created=AN._utc(start) - timedelta(days=1))
    OPS.attendance(rl["db"], prog_of(rl), b, "no_show", rl["staff"], now=datetime.utcnow())
    return b, start


def test_no_follow_up_unless_switched_on_and_never_from_a_missing_outcome(rl):
    configured(rl)
    _activate_since(rl)
    b, _ = _noshow(rl, 20)
    assert not _rows(rl, b, purpose="no_show")                    # switch off: nothing scheduled
    start = AN._local(datetime.utcnow() - timedelta(hours=3)).replace(second=0, microsecond=0)
    _bookit(rl, noshow_recovery=True)
    quiet = _booking(rl, rl["leads"][21], start, created=AN._utc(start) - timedelta(days=1))
    assert not _rows(rl, quiet, purpose="no_show")                # outcome never recorded: nothing


def test_recorded_no_show_gets_one_message_after_the_delay_and_checks_before_sending(rl):
    db = rl["db"]
    configured(rl)
    _activate_since(rl)
    _enable(rl)
    _bookit(rl, noshow_recovery=True, noshow_delay_minutes=30)
    b, start = _noshow(rl, 22)
    # Dec 6 7:45 AM: no fixed wording - the system writes it from what the
    # advisor recorded, through the setter's follow-up sweep, after the delay.
    from app.models.program_models import ProgramConversation as C
    from app.services.bookit import system_contact as SC
    assert not _rows(rl, b, purpose="no_show")
    c = db.query(C).filter_by(lead_id=b.lead_id).one()
    assert c.state == "waiting_future" and c.followup_reason.startswith(SC.NOSHOW_TAG % b.id)
    assert c.next_followup_at >= AN._utc(start) + timedelta(minutes=45 + 30)
    # Right before sending, anything that makes "we missed you" wrong stops it.
    # (Checked directly so the test passes at any hour; the send loop only
    # runs these checks inside message hours.)
    Lead = type(rl["leads"][0])
    since = datetime.utcnow() - timedelta(hours=1)
    b2, _ = _noshow(rl, 23)
    assert AN._no_show_blocker(db, b2, db.query(Lead).get(b2.lead_id), since) is None
    db.add(ProgramConversationTurn(conversation_id="c", organization_id=rl["org"].id, lead_id=b2.lead_id,
                                   role="family", text="sorry, can we do Tuesday?"))
    db.commit()
    assert "replied" in AN._no_show_blocker(db, b2, db.query(Lead).get(b2.lead_id), since)
    b3, s3 = _noshow(rl, 24)
    db.add(BookingLink(lead_id=b3.lead_id, user_id=rl["mike"].id, status="booked",
                       booked_time=s3 + timedelta(days=3), appt_duration=45, meeting_type="office"))
    db.commit()
    assert "rebooked" in AN._no_show_blocker(db, b3, db.query(Lead).get(b3.lead_id), since)
    # marked held after all: the follow-up is withdrawn
    b4, s4 = _noshow(rl, 25)
    OPS.attendance(db, prog_of(rl), b4, "completed", rl["staff"], now=datetime.utcnow())
    db.commit()
    assert db.query(C).filter_by(lead_id=b4.lead_id).one().next_followup_at is None


def test_sender_name_is_the_familys_advisor_only_when_switched_on(rl):
    db = rl["db"]
    configured(rl)
    prog = prog_of(rl)
    lead = rl["leads"][26]
    db.add(HandoffSheetRow(organization_id=rl["org"].id, row_id="FU-x", tab="Follow-Ups", lead_id=lead.id,
                           assigned_to="Jeremy Vize", staff_json=json.dumps({"assigned": "Jeremy Vize"})))
    db.add(HandoffSheetRow(organization_id=rl["org"].id, row_id="A-x", tab="Appointments", lead_id=lead.id,
                           assigned_to="Laura Allen", assigned_at=datetime.utcnow(),
                           staff_json=json.dumps({"assigned": "Laura Allen", "case_owner": "Jeremy Vize"})))
    db.commit()
    base = (prog.primary_contact_name or "").strip()
    assert identity.person_for(db, prog, lead) == base                      # off: unchanged
    _bookit(rl, advisor_identity=True)
    prog = prog_of(rl)
    assert identity.person_for(db, prog, lead) == "Jeremy Vize"             # the family's advisor
    assert identity.person_for(db, prog, lead, purpose="appointment") == "Laura Allen"   # covering host
    other = rl["leads"][27]
    assert identity.person_for(db, prog, other) == base                     # nobody assigned: no invention
