"""RESTLAND BOOKING RULES, 14-DAY CAMPAIGN AND 30-DAY REST (Issue #507, Nov 7).
Synthetic data only; nothing reaches a provider or a family."""
import json
from datetime import date, datetime, timedelta

import pytest

from app.models.models import BookingLink, CadenceState, Lead, Reply, User
from app.models.program_models import CampaignFamily, OutreachProgram, ProgramEmailTouch, ProgramResponse, \
    ProgramSourceRecord
from app.models.reset_models import CampaignAudienceMember, CampaignCycleMember
from app.services.auth_service import hash_password
from app.services.programs import booking_policy as BP
from app.services.programs import campaigns
from app.services.programs import restland_ffr as F
from app.services.programs import rotation
from app.services.programs import single_location_cutover as C
from app.services.programs import workspace_configure as WC
from app.services.programs import workspace_reset as WR

NO_BUSY = lambda db, adv, day: ([], None)           # noqa: E731 - a connected calendar with nothing on it


def L(db, org, i, **kw):
    d = dict(organization_id=org.id, first_name="Fam%d" % i, last_name="Synth", phone="1214555%04d" % i,
             email="f%d@example.com" % i, status="new", tier="pre_need")
    d.update(kw)
    l = Lead(**d)
    db.add(l)
    db.flush()
    return l


@pytest.fixture()
def rl(db_session, sample_org, monkeypatch):
    db, org = db_session, sample_org
    # Every test runs with "nothing on the calendar" unless it says otherwise.
    import app.routers.calendar_router as CR
    monkeypatch.setattr(CR, "_booking_window_busy", NO_BUSY)
    mike = User(email="booking.account@example.com", full_name="Jerome Simmons", password_hash=hash_password("x" * 12),
                organization_id=org.id, role="org_admin", is_active=True)
    staff = User(email="staff@example.com", full_name="Pat Staff", password_hash=hash_password("x" * 12),
                 organization_id=org.id, role="advisor", is_active=True)
    db.add_all([mike, staff])
    db.flush()
    leads = [L(db, org, i) for i in range(40)]
    leads.append(L(db, org, 900, email=None))                       # texts only
    db.commit()
    C.apply(db, org, hero_title="Restland")
    WR.apply(db, org, "reset-1")
    return {"db": db, "org": org, "mike": mike, "staff": staff, "leads": leads}


def configured(rl):
    return WC.configure(rl["db"], rl["org"], "cfg-1", probe=False, booking_user_id=rl["mike"].id)


def prog_of(rl):
    return rl["db"].query(OutreachProgram).filter_by(organization_id=rl["org"].id).one()


# ── 1. booking account, rules, nothing switched on ──────────────────────────

def test_configure_sets_booking_account_and_rules_and_switches_nothing_on(rl):
    db = rl["db"]
    before_approval = prog_of(rl).require_send_approval
    r = configured(rl)
    assert r["status"] == "applied"
    prog = prog_of(rl)
    db.refresh(rl["mike"])
    assert prog.booking_user_id == rl["mike"].id
    assert rl["mike"].full_name == "Mike Simmons" and rl["mike"].email == "booking.account@example.com"   # email untouched
    pol = BP.for_program(prog)
    assert pol["days"] == "0123456" and pol["duration"] == 45 and pol["gap_after"] == 45
    assert pol["starts"] == [(10, 0), (11, 30), (13, 0), (14, 30), (16, 0)]
    # Nothing on: campaigns off, AI off, no approvals, approval mode as it was, no texts switch.
    assert db.query(CampaignFamily).filter_by(organization_id=rl["org"].id, is_active=True).count() == 0
    assert (prog.ai_setter_mode or "off") == "off" and prog.require_send_approval == before_approval
    assert db.query(ProgramSourceRecord).filter(ProgramSourceRecord.approved_to_send_at.isnot(None)).count() == 0
    from app.models.program_models import WorkspaceSwitch
    assert db.query(WorkspaceSwitch).filter_by(organization_id=rl["org"].id).count() == 0
    # Idempotent per key.
    assert configured(rl)["already"] is True


def test_configure_never_uses_an_account_from_another_workspace(rl, db_session):
    outsider = User(email="outsider@example.com", full_name="Outsider", password_hash="x", organization_id=None,
                    is_active=True)
    db_session.add(outsider)
    db_session.commit()
    r = WC.configure(rl["db"], rl["org"], "cfg-x", probe=False, booking_user_id=outsider.id)
    assert prog_of(rl).booking_user_id is None and r["summary"]["notes"]


def test_configure_refuses_sci(rl, monkeypatch):
    from app.services import sms_programs
    monkeypatch.setattr(sms_programs, "is_sci_org", lambda db, oid: True)
    with pytest.raises(WR.ResetRefused):
        configured(rl)


# ── 2. the slot engine ───────────────────────────────────────────────────────

def _slots(rl, day, now=None):
    pol = BP.for_program(prog_of(rl))
    now = now or datetime(day.year, day.month, day.day, 6, 0) - timedelta(days=1)
    return BP.day_slots(rl["db"], rl["mike"], day, pol, now_local=now, busy_reader=NO_BUSY)


def test_all_seven_days_exact_five_starts_and_four_pm_ends_at_four_forty_five(rl):
    configured(rl)
    base = date(2026, 11, 9)                      # a Monday
    for k in range(7):
        res = _slots(rl, base + timedelta(days=k), now=datetime(2026, 11, 8, 8, 0))
        times = [s[11:16] for s in res["slots"]]
        # Owner, Nov 24: Sat and Sun end at 3 PM - no 4 PM start on the weekend
        assert times == (["10:00", "11:30", "13:00", "14:30", "16:00"] if k < 5 else ["10:00", "11:30", "13:00", "14:30"]), (k, res)
    assert res["duration_minutes"] == 45 and res["gap_minutes"] == 45
    # Not 45-minute start intervals, not 30-minute appointments.
    assert "10:45" not in times and "10:30" not in times


def test_daylight_saving_days_keep_wall_clock_starts(rl):
    configured(rl)
    for d in (date(2027, 3, 14), date(2026, 11, 1)):       # spring forward / fall back Sundays
        res = _slots(rl, d, now=datetime(d.year, d.month, d.day, 0, 0) - timedelta(days=1))
        assert [s[11:16] for s in res["slots"]] == ["10:00", "11:30", "13:00", "14:30"]                  # Sundays end at 3 PM


def test_existing_booking_and_gap_block_overlapping_starts(rl):
    db = rl["db"]
    configured(rl)
    day = date(2026, 11, 14)                                          # a Saturday
    db.add(BookingLink(lead_id=rl["leads"][0].id, user_id=rl["mike"].id, status="booked",
                       booked_time=datetime(2026, 11, 14, 11, 30), appt_duration=45))
    db.add(BookingLink(lead_id=rl["leads"][1].id, user_id=rl["mike"].id, status="booked",   # an older 60-min visit
                       booked_time=datetime(2026, 11, 14, 15, 0), appt_duration=None))
    db.commit()
    # Restland books on top of other appointments (owner, Nov 24): nothing is taken away.
    times = [s[11:16] for s in _slots(rl, day, now=datetime(2026, 11, 13, 8))["slots"]]
    assert times == ["10:00", "11:30", "13:00", "14:30"]                                   # a Saturday ends at 3 PM
    # A program WITHOUT that rule: 11:30 taken; 10:00 holds 10:00-11:30 and still fits;
    # the 15:00 legacy visit (60 + 45 gap) blocks 14:30 and 16:00.
    pol = dict(BP.for_program(prog_of(rl)), allow_overlap=False)
    res = BP.day_slots(rl["db"], rl["mike"], day, pol, now_local=datetime(2026, 11, 13, 8), busy_reader=NO_BUSY)
    assert [s[11:16] for s in res["slots"]] == ["10:00", "13:00"]


def test_calendar_conflict_and_unreadable_calendar(rl):
    configured(rl)
    pol = dict(BP.for_program(prog_of(rl)), allow_overlap=False)     # a program without double booking
    day = date(2026, 11, 15)
    busy = lambda db, a, d: ([(datetime(2026, 11, 15, 12, 0), datetime(2026, 11, 15, 12, 30))], None)   # noqa
    res = BP.day_slots(rl["db"], rl["mike"], day, pol, now_local=datetime(2026, 11, 14, 8), busy_reader=busy)
    assert [s[11:16] for s in res["slots"]] == ["10:00", "13:00", "14:30"]       # 11:30 + gap hits 12:00; Sunday ends 3 PM
    down = lambda db, a, d: ([], "unreadable")                                           # noqa
    res = BP.day_slots(rl["db"], rl["mike"], day, pol, now_local=datetime(2026, 11, 14, 8), busy_reader=down)
    assert res["slots"] == [] and res["calendar_error"] == "unreadable"
    # Restland: the calendar never takes a time away, and isn't needed to offer one.
    rpol = BP.for_program(prog_of(rl))
    res = BP.day_slots(rl["db"], rl["mike"], day, rpol, now_local=datetime(2026, 11, 14, 8), busy_reader=down)
    assert [s[11:16] for s in res["slots"]] == ["10:00", "11:30", "13:00", "14:30"]


def test_same_day_notice_and_horizon(rl):
    configured(rl)
    day = date(2026, 11, 14)
    times = [s[11:16] for s in _slots(rl, day, now=datetime(2026, 11, 14, 11, 0))["slots"]]
    assert times == ["13:00", "14:30"]                                # 2-hour notice; Saturday ends 3 PM
    assert _slots(rl, date(2026, 12, 30), now=datetime(2026, 11, 14, 8))["slots"] == []


def test_slot_engine_routes_restland_and_leaves_others_alone(rl, db_session):
    from app.routers.calendar_router import compute_day_slots
    configured(rl)
    sat = date.today() + timedelta(days=(5 - date.today().weekday()) % 7 or 7)
    res = compute_day_slots(rl["db"], rl["mike"], sat, program_visit=True)
    assert res.get("duration_minutes") == 45 and "Weekend" not in (res.get("reason") or "")
    other = User(email="other@example.com", full_name="Other", password_hash="x", organization_id=None, is_active=True)
    db_session.add(other)
    db_session.commit()
    assert "Weekend" in (compute_day_slots(rl["db"], other, sat, program_visit=True).get("reason") or "")


# ── 3. office / home, address capture, shared availability, reassignment ────

def test_meeting_choice_requires_complete_home_address(rl):
    pol = BP.RESTLAND_POLICY
    assert BP.meeting_choice(pol, "office", None)["address"] == BP.RESTLAND_ADDRESS
    with pytest.raises(ValueError):
        BP.meeting_choice(pol, "home", "my house")
    c = BP.meeting_choice(pol, "home", "4521 Elm Street, Dallas, TX 75214")
    assert c["key"] == "home" and c["address"].startswith("4521 Elm")
    with pytest.raises(ValueError):
        BP.meeting_choice(pol, None, None)                                      # must choose


def _book(rl, lead, slot, **kw):
    from app.services.programs import appointments as A
    return A.book(rl["db"], prog_of(rl), lead, slot, A.VISIT, family_text=False, **kw)


def _next(dow):
    d = date.today() + timedelta(days=3)
    while d.weekday() != dow:
        d += timedelta(days=1)
    return d


def test_home_and_office_share_one_calendar_and_keep_the_place(rl):
    db = rl["db"]
    configured(rl)
    sun = _next(6)
    r = _book(rl, rl["leads"][2], datetime(sun.year, sun.month, sun.day, 10, 0), meeting_key="home",
              visit_address="4521 Elm Street, Dallas, TX 75214")
    assert r["ok"] is True, r
    b = db.query(BookingLink).filter_by(id=r["booking_id"]).one()
    assert (b.meeting_type, b.appt_duration) == ("home", 45) and b.visit_address.startswith("4521 Elm")
    assert b.booked_time == datetime(sun.year, sun.month, sun.day, 10, 0)
    # The same time is booked again for another family (owner, Nov 24: double and
    # triple booking are fine), and a time the family asked for (10:45) is booked too.
    r2 = _book(rl, rl["leads"][3], datetime(sun.year, sun.month, sun.day, 10, 0), meeting_key="office")
    assert r2["ok"] is True, r2
    r3 = _book(rl, rl["leads"][4], datetime(sun.year, sun.month, sun.day, 10, 45), meeting_key="office")
    assert r3["ok"] is True, r3
    r4 = _book(rl, rl["leads"][5], datetime(sun.year, sun.month, sun.day, 11, 30), meeting_key="office")
    assert r4["ok"] is True
    assert db.query(BookingLink).filter_by(id=r4["booking_id"]).one().visit_address == BP.RESTLAND_ADDRESS
    # A home visit with no address is refused before anything is booked.
    r5 = _book(rl, rl["leads"][6], datetime(sun.year, sun.month, sun.day, 13, 0), meeting_key="home")
    assert r5["status"] == "needs_place"


def test_reassignment_checks_the_new_person_and_is_audited(rl):
    db = rl["db"]
    configured(rl)
    sat = _next(5)
    r = _book(rl, rl["leads"][7], datetime(sat.year, sat.month, sat.day, 13, 0), meeting_key="office")
    b = db.query(BookingLink).filter_by(id=r["booking_id"]).one()
    # Pat already has a visit then - Restland double-books, so the move still goes through.
    db.add(BookingLink(lead_id=rl["leads"][8].id, user_id=rl["staff"].id, status="booked",
                       booked_time=datetime(sat.year, sat.month, sat.day, 13, 0), appt_duration=45))
    db.commit()
    out = BP.reassign(db, prog_of(rl), b, rl["staff"], rl["mike"], busy_reader=NO_BUSY)
    db.refresh(b)
    assert out["ok"] and b.user_id == rl["staff"].id and b.meeting_type == "office"
    from app.models.models import AuditLogEntry
    assert db.query(AuditLogEntry).filter_by(action="program.appointment_reassign", target_id=b.id).count() == 1


# ── 4. the nine-touch sequence ──────────────────────────────────────────────

def test_five_texts_four_emails_on_the_approved_days(rl):
    db = rl["db"]
    configured(rl)
    assert [(n, d) for n, d, _h in campaigns.sms_steps(db, rl["org"].id)] == [(1, 0), (2, 2), (3, 5), (4, 9), (5, 13)]
    assert all(9 <= h < 18 for _n, _d, h in campaigns.sms_steps(db, rl["org"].id))
    fam = db.query(CampaignFamily).filter_by(organization_id=rl["org"].id, key=F.CAMPAIGN_KEY).one()
    assert campaigns.email_steps(fam.key) == [(1, 0), (2, 3), (3, 7), (4, 11)]
    assert campaigns.activation_blocker(fam, db) is None and fam.is_active is False
    assert campaigns.copy_problems(fam) == []
    assert campaigns.email_for(fam, 5) is None                                   # the old 5th draft email is cleared
    # Owner, Dec 7: one text each - texts 1, 3, 5 carry the family's link,
    # 2 and 4 the short two-time offer; office first, home if needed.
    assert "{booking_link}" in campaigns.sms_for(fam, 1) and "{short_offer}" in campaigns.sms_for(fam, 2)
    assert "45 min" in campaigns.sms_for(fam, 3) and "come to you" in campaigns.sms_for(fam, 3)
    assert "access form" in campaigns.sms_for(fam, 4)
    # Other campaigns keep the runner's usual gap.
    assert campaigns.email_steps("central_alabama_ms")[1][1] == 4


def test_rendered_texts_fit_and_name_mike_and_restland(rl):
    fields = {"first_name": "Margaret", "full_name": "Margaret Whitfield-Henderson",
              "tomorrow_offer": "What time Wednesday works best for you, 10:00 AM or 2:30 PM?",
              "primary_contact_name": "Mike Simmons",
              "location_name": "Restland Cemetery and Funeral Home",
              "booking_line": "Pick a time that works for you: https://restland.evosyspro.live/k7q2x",
              "booking_link": "https://restland.evosyspro.live/k7q2x",
              "short_offer": "Wednesday at 10:30am or 2:30pm?",
              "time_offer": ("I have Tuesday, Nov 17 at 10:00 AM or Wednesday, Nov 18 at 11:30 AM open at our "
                             "office. Would either of those work?")}
    for copy, most in ((F.SMS, 1), (F.RETURN_SMS, 3)):
        for n, t in copy.items():
            out = t.format(**fields)
            # Owner, Dec 7: every first-round text is ONE text; the return
            # round keeps its Nov 15 limit of 3.
            assert F.segments(out)["segments"] <= most, (n, len(out))
            # Text 1 is the owner's "This is Mike with Restland..." (the sign-off
            # with his full name is added at send); the rest name him in full.
            # Owner, Nov 17: every text is from "Mike" at Restland (the sign-off
            # with his full name is added at send).
            assert "Mike" in out and "Restland" in out and "STOP" in out
    for n, (subj, body) in F.EMAIL.items():
        out = body.format(**dict(fields, booking_line=fields["booking_line"] + "\n\n"))
        assert "Restland Cemetery and Funeral Home" in out and "reply" in out.lower()
        assert len(out.split()) <= 170 and "{" not in out
    assert "I wrote" in F.RETURN_SMS[1] and "I wrote" in F.RETURN_EMAIL[1][1]     # never "first contact"


def test_email_schedule_due_days_and_gaps(rl):
    from app.services.programs.email_touches import _due_touch
    sched = campaigns.email_steps(F.CAMPAIGN_KEY)
    start = datetime(2026, 11, 20, 15, 0)

    class T:
        def __init__(self, at, status="sent"):
            self.attempted_at, self.status, self.next_attempt_at = at, status, None
    assert _due_touch({}, start, sched, start) == 1
    t = {1: T(start)}
    assert _due_touch(t, start + timedelta(days=2, hours=23), sched, start) is None
    assert _due_touch(t, start + timedelta(days=3), sched, start) == 2
    # Email 1 went late (day 3): email 2 still waits its own 3-day gap, never sooner.
    late = {1: T(start + timedelta(days=3))}
    assert _due_touch(late, start + timedelta(days=4), sched, start) is None
    assert _due_touch(late, start + timedelta(days=6), sched, start) == 2
    full = {n: T(start + timedelta(days=d)) for n, d in sched}
    assert _due_touch(full, start + timedelta(days=30), sched, start) is None     # never a 5th


def test_missing_email_never_becomes_a_text(rl):
    db = rl["db"]
    configured(rl)
    no_email = rl["leads"][-1]
    assert rotation._emails_done(db, rl["org"].id, no_email, F.CAMPAIGN_KEY) is True
    assert len(campaigns.sms_steps(db, rl["org"].id)) == 5                        # still five texts


# ── 5. replies, bookings and opt-outs come first ────────────────────────────

def _assign(db, lead, key=F.CAMPAIGN_KEY):
    for r in db.query(ProgramSourceRecord).filter_by(lead_id=lead.id).all():
        r.campaign_family = key
    db.commit()


def test_auto_reply_does_not_stop_restland_but_a_real_reply_does(rl):
    db = rl["db"]
    lead = rl["leads"][10]
    _assign(db, lead)
    rep = Reply(lead_id=lead.id, body="I'm driving with Do Not Disturb on", source="sms", received_at=datetime.utcnow())
    db.add(rep)
    db.flush()
    db.add(ProgramResponse(organization_id=rl["org"].id, lead_id=lead.id, reply_id=rep.id, channel="sms",
                           response_class="auto_reply"))
    db.commit()
    assert rotation.reply_counts_for_cadence(db, lead) is False
    assert rotation.genuine_repliers(db, rl["org"].id, [lead.id]) == set()
    rep2 = Reply(lead_id=lead.id, body="Saturday works", source="sms", received_at=datetime.utcnow())
    db.add(rep2)
    db.flush()
    db.add(ProgramResponse(organization_id=rl["org"].id, lead_id=lead.id, reply_id=rep2.id, channel="sms",
                           response_class="active"))
    db.commit()
    assert rotation.reply_counts_for_cadence(db, lead) is True
    assert rotation.genuine_repliers(db, rl["org"].id, [lead.id]) == {lead.id}
    # Any other campaign: any reply stops it (unchanged).
    other = rl["leads"][11]
    _assign(db, other, "existing_family_follow_up")
    db.add(Reply(lead_id=other.id, body="I'm driving", source="sms", received_at=datetime.utcnow()))
    db.commit()
    assert rotation.reply_counts_for_cadence(db, other) is True


def _started(rl, lead, cycle="ffr-batch-1", started=None):
    db = rl["db"]
    started = started or datetime.utcnow() - timedelta(days=20)
    m = db.query(CampaignCycleMember).filter_by(lead_id=lead.id).first()
    if m is None:
        m = rotation.stage(db, rl["org"].id, F.CAMPAIGN_KEY, cycle, [lead])[0]
    for r in db.query(ProgramSourceRecord).filter_by(lead_id=lead.id).all():
        r.journey_started_at = started
        r.approved_to_send_at = started
    db.commit()
    return m, started


def test_round_outcomes_reply_booking_optout_and_finished(rl):
    db = rl["db"]
    configured(rl)
    a, b, c, d = (rl["leads"][i] for i in (12, 13, 14, 15))
    for x in (a, b, c, d):
        _started(rl, x)
    db.add(ProgramResponse(organization_id=rl["org"].id, lead_id=a.id, channel="sms", response_class="active",
                           received_at=datetime.utcnow()))
    db.add(BookingLink(lead_id=b.id, user_id=rl["mike"].id, status="booked",
                       booked_time=datetime.utcnow() + timedelta(days=2)))
    c.status = "dnc"
    # d: every text and email went; the last delivered text was 6 days ago.
    from app.models.models import Message
    last = datetime.utcnow() - timedelta(days=6)
    db.add(Message(lead_id=d.id, sender_id=rl["mike"].id, body="t5", sent_at=last, delivery_status="delivered"))
    for n, _d in campaigns.email_steps(F.CAMPAIGN_KEY):
        db.add(ProgramEmailTouch(organization_id=rl["org"].id, lead_id=d.id, touch_number=n, status="sent",
                                 attempted_at=last - timedelta(days=1)))
    db.commit()
    rotation.refresh(db, rl["org"].id)
    got = {m.lead_id: (m.status, m.completion_reason) for m in db.query(CampaignCycleMember).all()}
    assert got[a.id] == ("stopped", "replied") and got[b.id] == ("stopped", "booked")
    assert got[c.id] == ("stopped", "opted_out") and got[d.id] == ("completed", "no_reply")
    md = db.query(CampaignCycleMember).filter_by(lead_id=d.id).one()
    assert md.last_outreach_at == last and md.next_eligible_at == last + timedelta(days=30)   # from the real last touch


def test_undeliverable_final_touch_still_ends_with_a_basis(rl):
    db = rl["db"]
    configured(rl)
    lead = rl["leads"][16]
    _, started = _started(rl, lead)
    from app.models.models import Message
    t = datetime.utcnow() - timedelta(days=5)
    db.add(Message(lead_id=lead.id, sender_id=rl["mike"].id, body="t", sent_at=t, delivery_status="undelivered"))
    for n, _d in campaigns.email_steps(F.CAMPAIGN_KEY):
        db.add(ProgramEmailTouch(organization_id=rl["org"].id, lead_id=lead.id, touch_number=n, status="failed",
                                 attempted_at=t))
    db.commit()
    rotation.refresh(db, rl["org"].id)
    m = db.query(CampaignCycleMember).filter_by(lead_id=lead.id).one()
    assert (m.status, m.completion_reason) == ("completed", "undeliverable")
    assert m.next_eligible_at == t + timedelta(days=30)


def test_rest_and_open_rounds_are_enforced_per_destination(rl):
    db = rl["db"]
    configured(rl)
    a = rl["leads"][17]
    twin = L(db, rl["org"], 777, phone=a.phone, first_name="Twin")          # another record, same number
    db.commit()
    m = rotation.stage(db, rl["org"].id, F.CAMPAIGN_KEY, "ffr-batch-1", [a])[0]
    assert rotation.conflicts(db, rl["org"].id, twin)                         # open round on that phone
    m.status, m.next_eligible_at = "completed", datetime.utcnow() + timedelta(days=12)
    db.commit()
    assert "resting until" in rotation.conflicts(db, rl["org"].id, twin)[0]
    m.next_eligible_at = datetime.utcnow() - timedelta(days=1)
    db.commit()
    assert rotation.conflicts(db, rl["org"].id, twin) == []                   # rest over: may be REVIEWED
    # ... but approval still needs staging; a returning family goes through the Return campaign.
    _assign(db, a)
    assert rotation.approval_refusal(db, rl["org"].id, twin, F.CAMPAIGN_KEY).startswith("Not staged")
    rotation.stage(db, rl["org"].id, F.RETURN_KEY, "ffr-return-1", [a])
    assert rotation.approval_refusal(db, rl["org"].id, a, F.RETURN_KEY) is None
    rotation.stage(db, rl["org"].id, F.CAMPAIGN_KEY, "ffr-batch-9", [twin])
    assert rotation.approval_refusal(db, rl["org"].id, twin, F.CAMPAIGN_KEY)        # its phone is in an open round


def test_approval_refuses_resting_destinations(rl):
    db = rl["db"]
    configured(rl)
    staged = db.query(CampaignCycleMember).filter_by(organization_id=rl["org"].id, status="staged").first()
    lead = db.query(Lead).filter_by(id=staged.lead_id).one()
    assert rotation.approval_refusal(db, rl["org"].id, lead, F.CAMPAIGN_KEY) is None   # staged, no conflicts
    other = L(db, rl["org"], 778, phone=lead.phone)
    db.add(CampaignCycleMember(organization_id=rl["org"].id, campaign_key=F.CAMPAIGN_KEY, cycle_key="old",
                               lead_id=other.id, phone_e164=WR.e164(lead.phone), status="completed",
                               next_eligible_at=datetime.utcnow() + timedelta(days=9)))
    db.commit()
    assert "resting" in rotation.approval_refusal(db, rl["org"].id, lead, F.CAMPAIGN_KEY)


# ── 6. Batch 1 revalidation, groups, rollback ───────────────────────────────

def test_batch_1_revalidated_without_dispatch(rl):
    db = rl["db"]
    staged = [m.lead_id for m in db.query(CampaignAudienceMember).filter_by(is_staged=True).all()]
    assert len(staged) == 25
    gone = staged[0]
    db.add(Reply(lead_id=gone, body="hello", source="sms", received_at=datetime.utcnow()))   # replied since
    db.commit()
    r = configured(rl)
    b1 = r["summary"]["batch_1"]
    assert gone in b1["unstaged"] and len(b1["kept"]) + len(b1["added"]) == 25
    now_staged = {m.lead_id for m in db.query(CampaignAudienceMember).filter_by(is_staged=True).all()}
    assert len(now_staged) == 25 and gone not in now_staged
    rounds = db.query(CampaignCycleMember).filter_by(cycle_key=WC.CYCLE_KEY, status="staged").count()
    assert rounds == 25
    assert {r.campaign_family for r in db.query(ProgramSourceRecord).filter(ProgramSourceRecord.lead_id.in_(now_staged))} \
        == {F.CAMPAIGN_KEY}
    assert db.query(CadenceState).filter(CadenceState.status == "active").count() == 0
    assert db.query(ProgramSourceRecord).filter(ProgramSourceRecord.approved_to_send_at.isnot(None)).count() == 0
    g = rotation.groups(db, rl["org"].id)
    assert g["staged"] == 25 and g["active"] == 0


def test_rollback_restores_everything_the_run_changed(rl):
    db = rl["db"]
    tpl_before = [(n, d) for n, d, _h in campaigns.sms_steps(db, rl["org"].id)]
    r = configured(rl)
    out = WC.rollback(db, rl["org"], r["run_id"])
    assert out["status"] == "rolled_back"
    prog = prog_of(rl)
    db.refresh(rl["mike"])
    assert prog.booking_user_id is None and prog.booking_policy_json is None
    assert rl["mike"].full_name == "Jerome Simmons"
    assert [(n, d) for n, d, _h in campaigns.sms_steps(db, rl["org"].id)] == tpl_before
    assert db.query(CampaignFamily).filter_by(key=F.RETURN_KEY).count() == 0
    assert db.query(CampaignCycleMember).count() == 0


def test_rollback_refused_while_a_campaign_is_on(rl):
    db = rl["db"]
    r = configured(rl)
    fam = db.query(CampaignFamily).filter_by(organization_id=rl["org"].id, key=F.CAMPAIGN_KEY).one()
    fam.is_active = True
    db.commit()
    with pytest.raises(WR.ResetRefused):
        WC.rollback(db, rl["org"], r["run_id"])


def test_booking_page_context_and_weekend_slots_route(rl, client):
    db = rl["db"]
    configured(rl)
    from app.services.sms_service import get_or_create_booking_link
    lead = rl["leads"][20]
    link = get_or_create_booking_link(db, lead, rl["mike"])
    db.commit()
    ctx = client.get("/calendar/booking/%s" % link.token).json()
    assert ctx.get("program_location") is not None, ctx                # location resolves for program leads
    if True:
        assert ctx["appt_duration"] == 45 and ctx["booking_days"] == [0, 1, 2, 3, 4, 5, 6]
        assert {o["key"] for o in ctx["meeting_options"]} == {"office", "home"}   # a call only on request: never on the page
        assert ctx["program_location"]["contact_name"] == "Mike Simmons"
    sat = _next(5)
    res = client.get("/calendar/slots", params={"advisor_id": rl["mike"].id, "date": sat.isoformat(),
                                                 "token": link.token})
    assert res.status_code == 200
    assert "Weekend" not in (res.json().get("reason") or "")



# ── Owner, Nov 24: book the customer's time, double or triple booked ────────

def test_customer_time_is_always_bookable_even_triple_booked(rl):
    db = rl["db"]
    configured(rl)
    assert BP.allows_overlap(BP.for_program(prog_of(rl)))
    d = _next(1)
    for i in (20, 21, 22):                                    # three families at 10:00 the same day
        r = _book(rl, rl["leads"][i], datetime(d.year, d.month, d.day, 10, 0), meeting_key="office")
        assert r["ok"] is True, r
    assert db.query(BookingLink).filter(BookingLink.booked_time == datetime(d.year, d.month, d.day, 10, 0),
                                        BookingLink.status == "booked").count() == 3


def test_manual_time_any_minute_inside_restlands_hours_and_far_out(rl):
    """Owner, Nov 24 6:36 PM: Mon-Fri 10 AM to 6 PM, Sat-Sun 10 AM to 3 PM
    (first and last start). Any minute in between, double booking allowed."""
    configured(rl)
    pol = BP.for_program(prog_of(rl))
    today = date.today()
    from app.services import no_contact_days as _ncd
    days = [today + timedelta(days=i) for i in range(7, 21) if not _ncd.quiet_on(today + timedelta(days=i))]
    wk = next(d for d in days if d.weekday() < 5)
    we = next(d for d in days if d.weekday() >= 5)
    down = lambda db, a, day: ([], "unreadable")                  # noqa: E731 - calendar not needed
    at = lambda d, h, m: datetime(d.year, d.month, d.day, h, m)   # noqa: E731
    ok = lambda d, h, m: BP.is_open(rl["db"], rl["mike"], at(d, h, m), pol, busy_reader=down)  # noqa: E731
    for hh, mm in ((10, 0), (13, 10), (17, 35), (18, 0)):
        assert ok(wk, hh, mm), (hh, mm)
    for hh, mm in ((7, 0), (9, 45), (18, 15), (19, 30)):
        assert not ok(wk, hh, mm), (hh, mm)
    for hh, mm in ((10, 0), (14, 45), (15, 0)):
        assert ok(we, hh, mm), (hh, mm)
    for hh, mm in ((9, 30), (15, 15), (16, 0), (18, 0)):
        assert not ok(we, hh, mm), (hh, mm)
    # the "custom time" list for a day runs first to last, every 15 minutes
    day = BP.day_slots(rl["db"], rl["mike"], wk, pol, busy_reader=down, any_time=15)
    assert day["slots"][0][11:16] == "10:00" and day["slots"][-1][11:16] == "18:00"
    day = BP.day_slots(rl["db"], rl["mike"], we, pol, busy_reader=down, any_time=15)
    assert day["slots"][0][11:16] == "10:00" and day["slots"][-1][11:16] == "15:00"
    far = today + timedelta(days=40)                           # well past the two-week page window
    while far.weekday() >= 5:
        far += timedelta(days=1)
    assert ok(far, 14, 0)
    # Offers (the booking page, the AI) keep the set starts inside the hours.
    res = BP.day_slots(rl["db"], rl["mike"], wk, pol, busy_reader=down)
    assert [s[11:16] for s in res["slots"]] == ["10:00", "11:30", "13:00", "14:30", "16:00"]
    res = BP.day_slots(rl["db"], rl["mike"], we, pol, busy_reader=down)
    assert [s[11:16] for s in res["slots"]] == ["10:00", "11:30", "13:00", "14:30"]


# ── Owner, Nov 24: phone call vs video call vs office vs home ───────────────

def test_phone_and_video_are_separate_choices_and_say_so(rl):
    db = rl["db"]
    configured(rl)
    pol = BP.for_program(prog_of(rl))
    staff = [o["key"] for o in BP.public_options(pol, staff=True)]
    assert {"phone", "video"} <= set(staff) and "remote" not in staff
    assert "phone" not in [o["key"] for o in BP.public_options(pol)]           # never on the family's page
    d = _next(2)
    r = _book(rl, rl["leads"][30], datetime(d.year, d.month, d.day, 10, 0), meeting_key="phone")
    assert r["ok"] is True, r
    b = db.query(BookingLink).filter_by(id=r["booking_id"]).one()
    assert b.meeting_type == "phone" and "phone call" in b.appt_label
    assert BP.place_text(b).startswith("by phone call")
    from app.services.programs import appointment_notifications as AN
    policy, lead = AN._policy_for_booking(db, b)
    assert "will call you" in AN._where(AN._fields(db, b, lead, policy))
    r2 = _book(rl, rl["leads"][31], datetime(d.year, d.month, d.day, 11, 30), meeting_key="video")
    b2 = db.query(BookingLink).filter_by(id=r2["booking_id"]).one()
    assert b2.meeting_type == "video" and "video call link" in BP.place_text(b2)
    from app.services.programs import restland_sheet as RS
    assert RS.HOW["phone"] == "Phone Call" and RS.HOW["video"] == "Video Call"
    assert RS.HOW_CHOICES["Phone Call"][0] == "phone"
    # a setter booking with kind phone and no place is a phone call
    from app.services.programs import appointments as A
    r3 = A.book(db, prog_of(rl), rl["leads"][32], datetime(d.year, d.month, d.day, 13, 0), A.PHONE, family_text=False)
    assert db.query(BookingLink).filter_by(id=r3["booking_id"]).one().meeting_type == "phone"


def test_call_kind_and_cant_come_in():
    from app.services.programs import ai_setter as S
    assert BP.call_kind("Can we do a Zoom?") == "video" and BP.call_kind("you can call me at 817") == "phone"
    for said in ("I'm out of town", "I live pretty far away as well", "I'm not in Texas", "I live in another state"):
        assert S._CANT_COME_IN.search(said), said
    assert not S._CANT_COME_IN.search("I'm busy this week")


def test_missing_calendar_events_are_added_once(rl):
    db = rl["db"]
    configured(rl)
    from app.services.programs import appointment_ops as OPS
    d = _next(3)
    rl["mike"].google_calendar_connected = True
    db.add(BookingLink(token="t-nocal", lead_id=rl["leads"][33].id, user_id=rl["mike"].id, status="booked",
                       booked_time=datetime(d.year, d.month, d.day, 10, 0), appt_duration=45))
    db.commit()
    calls = []

    def creator(db_, b, start, mins):
        calls.append((b.id, start, mins))
        b.calendar_event_id = "ev-%d" % len(calls)
        return {"success": True}
    res = OPS.add_missing_calendar_events(db, creator=creator)
    assert res["added"] >= 1 and calls
    n = len(calls)
    OPS.add_missing_calendar_events(db, creator=creator)
    assert len(calls) == n                                            # never twice


# ── Owner, Nov 24 (Gloria): offer the days the family can do ────────────────

def test_the_days_a_family_can_and_cannot_do():
    from app.services.programs import ai_setter as S
    gloria = ("Mr Simmons  is  a way we can meet on a  Saturday. I work Monday through Friday. "
              "I work from 9am to 2pm and from 3pm to 5:30.pm we can talk  or text  me 214 534 0357")
    assert S.day_wishes(gloria) == ({5}, {0, 1, 2, 3, 4})
    tue = date(2026, 11, 24)
    assert S.day_named(gloria, tue) == date(2026, 11, 28)            # Saturday - never "Monday"
    assert S.day_wishes("I'm busy Mon-Fri") == ({5, 6}, {0, 1, 2, 3, 4})
    assert S.day_named("I'm busy Mon-Fri", tue) is None              # no day asked; weekends offered later
    assert S.day_wishes("weekends are best")[0] == {5, 6}
    assert S.day_named("Can you do Friday?", tue) == date(2026, 11, 27)
    assert S.day_named("I can come by tomorrow", tue) == date(2026, 11, 25)
    assert S.day_wishes("Okay") == (set(), set())


def test_times_are_offered_only_on_the_days_they_can_do(rl):
    from app.services.programs import appointments as A
    configured(rl)
    slots, why = A.available_slots(rl["db"], prog_of(rl), weekdays={5}, days=28)
    assert slots and all(s.weekday() == 5 for s in slots), (slots, why)
    slots, _ = A.available_slots(rl["db"], prog_of(rl), weekdays={5, 6}, days=28)
    assert slots and all(s.weekday() in (5, 6) for s in slots)
