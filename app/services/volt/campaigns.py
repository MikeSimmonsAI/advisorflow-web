"""VOLT recruiting campaigns (2026-11-28).

A campaign is a short email sequence to a chosen group of applicants for one
purpose (welcome, finish the application, missing documents, interview
invite, missed session, onboarding). It is built in draft, previewed with its
exact recipients and exclusions, and goes out only when staff press Launch
with the count they reviewed.

Each send goes through the existing VOLT mail queue (support@voltmarketing.live
via Microsoft 365) with a dedupe key per campaign, step and person, so a
retry or a second tick can never send the same step twice. Before every send
the person is checked again: opted out, replied, finished what the campaign
asks, or no longer eligible all stop or pause their sequence.

Runs from the existing support-mailbox pass (mail.run_all), right after new
replies are read, so a reply pauses the sequence before the next step.
"""
from __future__ import annotations

import hashlib
import hmac
import html as _html
import json
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.models import User
from app.models.volt_models import (
    VoltApplication, VoltCampaign, VoltCampaignRecipient, VoltContactPreference, VoltEmail, VoltProgram,
    VoltRep, VoltSupportMessage,
)
from app.services.volt import applicants as A
from app.services.volt import common as C

CHANNELS = {"email": "Email", "text": "Text message"}

# purpose → label, who qualifies (application stages), when the goal is met
# (stages that end the sequence as "completed"), and the default steps.
PURPOSES: Dict[str, Dict[str, Any]] = {
    "welcome": {
        "label": "Welcome new signups",
        "eligible": ("new_signup", "incomplete"),
        "done": ("in_review", "missing_documents", "interview_ready", "invited", "interview_booked", "interviewed",
                 "onboarding", "ready_to_start", "started"),
        "steps": [
            {"delay_hours": 0, "subject": "Welcome to VOLT Marketing, {first_name}",
             "body": "Hi {first_name},\n\nThanks for signing up with VOLT Marketing. Your REP ID is {rep_id}.\n\n"
                     "Your next step is to finish your {project} application. It only takes a few minutes.\n\n"
                     "{link}\n\nReply to this email with any questions."},
        ]},
    "complete_application": {
        "label": "Finish the application",
        "eligible": ("new_signup", "incomplete", "update_requested"),
        "done": ("in_review", "missing_documents", "interview_ready", "invited", "interview_booked", "interviewed",
                 "onboarding", "ready_to_start", "started"),
        "steps": [
            {"delay_hours": 0, "subject": "Finish your VOLT application, {first_name}",
             "body": "Hi {first_name},\n\nYour {project} application is started but not submitted yet.\n\n"
                     "{link}\n\nReply here if anything is in the way."},
            {"delay_hours": 48, "subject": "Reminder: your VOLT application is waiting",
             "body": "Hi {first_name},\n\nA quick reminder that your {project} application still needs to be "
                     "submitted.\n\n{link}"},
            {"delay_hours": 96, "subject": "Last reminder about your VOLT application",
             "body": "Hi {first_name},\n\nThis is our last reminder about your {project} application. "
                     "If you are still interested, you can finish it here:\n\n{link}"},
        ]},
    "missing_documents": {
        "label": "Missing documents",
        "eligible": ("missing_documents",),
        "done": ("in_review", "interview_ready", "invited", "interview_booked", "interviewed", "onboarding",
                 "ready_to_start", "started"),
        "steps": [
            {"delay_hours": 0, "subject": "Documents needed for your VOLT application",
             "body": "Hi {first_name},\n\nTo keep your {project} application moving, we still need:\n\n"
                     "{missing_documents}\n\nYou can upload them here:\n\n{link}"},
            {"delay_hours": 72, "subject": "Reminder: documents still needed",
             "body": "Hi {first_name},\n\nWe still need these documents for your {project} application:\n\n"
                     "{missing_documents}\n\n{link}"},
        ]},
    "interview_invite": {
        "label": "Interview invite and reminder",
        "eligible": ("invited",),
        "done": ("interview_booked", "interviewed", "onboarding", "ready_to_start", "started"),
        "steps": [
            {"delay_hours": 0, "subject": "Pick your VOLT interview time, {first_name}",
             "body": "Hi {first_name},\n\nYou're invited to interview for {project}. Choose a time that works "
                     "for you here:\n\n{link}"},
            {"delay_hours": 48, "subject": "Reminder: choose your VOLT interview time",
             "body": "Hi {first_name},\n\nYou haven't picked an interview time yet. Open times are here:\n\n{link}"},
        ]},
    "missed_session": {
        "label": "Missed interview follow-up",
        "eligible": ("missed",),
        "done": ("interview_booked", "interviewed", "onboarding", "ready_to_start", "started"),
        "steps": [
            {"delay_hours": 0, "subject": "We missed you, {first_name}",
             "body": "Hi {first_name},\n\nWe missed you at your {project} interview. If you're still interested, "
                     "pick a new time here:\n\n{link}\n\nOr reply and tell us what works."},
        ]},
    "onboarding": {
        "label": "Onboarding instructions",
        "eligible": ("onboarding",),
        "done": ("ready_to_start", "started"),
        "steps": [
            {"delay_hours": 0, "subject": "Your VOLT onboarding steps, {first_name}",
             "body": "Hi {first_name},\n\nWelcome aboard the {project} team. Here is what's left before you start:\n\n"
                     "{onboarding_tasks}\n\nDetails are in your portal:\n\n{link}\n\nReply with any questions."},
        ]},
}
TEMPLATE_FIELDS = ("first_name", "rep_id", "project", "link", "missing_documents", "onboarding_tasks", "sender")
DEFAULT_WINDOW = {"start": 9, "end": 18, "days": [0, 1, 2, 3, 4, 5], "tz": A.CENTRAL}
MAX_STEPS = 5
_STOP_WORDS = re.compile(r"^\s*(stop|unsubscribe|remove me|opt out|optout)\b", re.I)


def _err(status: int, msg: str, code: str):
    raise HTTPException(status_code=status, detail={"message": msg, "code": code})


# ── opt-out links ───────────────────────────────────────────────────────────

def _secret() -> bytes:
    s = os.environ.get("JWT_SECRET") or ""
    if not s:
        raise RuntimeError("JWT_SECRET is not set")
    return ("volt-optout:" + s).encode()


def optout_token(org_id: str, serial: int) -> str:
    msg = "%s.%d" % (org_id, int(serial))
    return "%d.%s" % (int(serial), hmac.new(_secret(), msg.encode(), hashlib.sha256).hexdigest()[:32])


def read_optout_token(org_id: str, token: str) -> Optional[int]:
    m = re.fullmatch(r"(\d{1,9})\.([0-9a-f]{32})", token or "")
    if not m:
        return None
    serial = int(m.group(1))
    return serial if hmac.compare_digest(optout_token(org_id, serial), token) else None


def opt_out(db: Session, org_id: str, serial: int, source: str, actor: Optional[User] = None) -> None:
    p = db.get(VoltContactPreference, (org_id, serial))
    if p is None:
        p = VoltContactPreference(organization_id=org_id, rep_serial=serial)
        db.add(p)
    if p.email_opt_out_at is None:
        p.email_opt_out_at, p.email_opt_out_source = C.now(), source
        C.audit(db, org_id, actor, "rep", serial, "email_opt_out", new=source)
    for r in (db.query(VoltCampaignRecipient).filter(VoltCampaignRecipient.organization_id == org_id,
                                                     VoltCampaignRecipient.rep_serial == serial,
                                                     VoltCampaignRecipient.state.in_(("active", "paused_reply"))).all()):
        r.state, r.state_reason, r.next_send_at = "stopped", "Opted out", None


def opt_in(db: Session, org_id: str, serial: int, actor: User) -> None:
    p = db.get(VoltContactPreference, (org_id, serial))
    if p is not None and p.email_opt_out_at is not None:
        C.audit(db, org_id, actor, "rep", serial, "email_opt_in", old=p.email_opt_out_source)
        p.email_opt_out_at, p.email_opt_out_source = None, None


# ── validating a draft ──────────────────────────────────────────────────────

def _clean_steps(raw: Any, purpose: str) -> List[Dict[str, Any]]:
    steps = raw if raw else PURPOSES[purpose]["steps"]
    if not isinstance(steps, list) or not (1 <= len(steps) <= MAX_STEPS):
        _err(422, "A campaign has 1 to %d messages." % MAX_STEPS, "bad_steps")
    out = []
    for i, s in enumerate(steps):
        if not isinstance(s, dict):
            _err(422, "Bad message.", "bad_steps")
        subject = str(s.get("subject") or "").strip()[:200]
        body = str(s.get("body") or "").strip()[:5000]
        try:
            delay = int(s.get("delay_hours") or 0)
        except (TypeError, ValueError):
            _err(422, "Wait time must be a number of hours.", "bad_steps")
        if not subject or not body:
            _err(422, "Message %d needs a subject and text." % (i + 1), "bad_steps")
        if not (0 <= delay <= 24 * 30) or (i == 0 and delay != 0):
            _err(422, "The first message goes at launch; later waits are 1 hour to 30 days.", "bad_steps")
        if i > 0 and delay < 1:
            _err(422, "Wait at least 1 hour between messages.", "bad_steps")
        for f in re.findall(r"\{(\w+)\}", subject + body):
            if f not in TEMPLATE_FIELDS:
                _err(422, "Unknown fill-in {%s}. Use: %s." % (f, ", ".join("{%s}" % x for x in TEMPLATE_FIELDS)),
                     "bad_field")
        out.append({"delay_hours": delay, "subject": subject, "body": body})
    return out


def _clean_window(raw: Any) -> Dict[str, Any]:
    w = dict(DEFAULT_WINDOW, **(raw or {}))
    try:
        start, end = int(w["start"]), int(w["end"])
        days = sorted({int(d) for d in w["days"]})
    except (TypeError, ValueError, KeyError):
        _err(422, "Bad sending window.", "bad_window")
    if not (0 <= start < end <= 24) or not days or any(d < 0 or d > 6 for d in days):
        _err(422, "Sending window: start before end, at least one day.", "bad_window")
    return {"start": start, "end": end, "days": days, "tz": A.CENTRAL}


def _clean_audience(raw: Any) -> Dict[str, Any]:
    if not isinstance(raw, dict):
        _err(422, "Choose an audience.", "bad_audience")
    if raw.get("serials") is not None:
        s = sorted({int(x) for x in raw["serials"] if str(x).isdigit()})
        if not s:
            _err(422, "Nobody is selected.", "bad_audience")
        if len(s) > 2000:
            _err(422, "Up to 2000 people per campaign.", "bad_audience")
        return {"mode": "people", "serials": s, "include_test": bool(raw.get("include_test"))}
    return {"mode": "view", "filters": A.clean_filters(raw.get("filters") or {}),
            "include_test": bool(raw.get("include_test"))}


def save_draft(db: Session, org_id: str, actor: User, body: Dict[str, Any],
               camp: Optional[VoltCampaign] = None) -> VoltCampaign:
    if camp is not None and camp.status != "draft":
        _err(409, "Only a draft can be edited.", "not_draft")
    purpose = str(body.get("purpose") or (camp.purpose if camp else ""))
    if purpose not in PURPOSES:
        _err(422, "Choose what the campaign is for.", "bad_purpose")
    channel = str(body.get("channel") or (camp.channel if camp else "email"))
    if channel not in CHANNELS:
        _err(422, "Unknown channel.", "bad_channel")
    project = str(body.get("project_key") or (camp.project_key if camp else "") or "") or None
    if project:
        C.project_by_key(db, org_id, project)
    name = str(body.get("name") or (camp.name if camp else "") or PURPOSES[purpose]["label"]).strip()[:120]
    steps = _clean_steps(body.get("steps") if "steps" in body else (C.loads(camp.steps, []) if camp else None),
                         purpose)
    window = _clean_window(body.get("send_window") if "send_window" in body
                           else (C.loads(camp.send_window, None) if camp else None))
    audience = _clean_audience(body.get("audience") if "audience" in body
                               else (C.loads(camp.audience, None) if camp else None))
    if camp is None:
        camp = VoltCampaign(organization_id=org_id, created_by=actor.id, status="draft")
        db.add(camp)
    camp.name, camp.purpose, camp.channel, camp.project_key = name, purpose, channel, project
    camp.steps, camp.send_window, camp.audience = json.dumps(steps), json.dumps(window), json.dumps(audience)
    db.flush()
    C.audit(db, org_id, actor, "campaign", camp.id, "campaign_draft_saved", new=purpose)
    return camp


# ── who it reaches ──────────────────────────────────────────────────────────

def _target_app(snap: A.Snapshot, rep: VoltRep, project_key: Optional[str]) -> Optional[VoltApplication]:
    apps = snap.apps.get(rep.serial, [])
    if project_key:
        apps = [a for a in apps if (snap.projects.get(a.project_id) and snap.projects[a.project_id].key == project_key)]
    open_apps = [a for a in apps if a.status != "withdrawn"]
    if not open_apps:
        return None
    return min(open_apps, key=lambda a: A.STAGE_RANK[snap.app_stage(rep, a)])


def _missed(snap: A.Snapshot, app: VoltApplication) -> bool:
    rows = snap.attend.get(app.id, [])
    live = [1 for a, s in rows if a.booking_status == "active" and s.status == "scheduled" and s.starts_at > C.now()]
    return (not live) and any(a.attendance == "no_show" for a, _ in rows) and app.status in ("submitted", "approved")


def stage_for(snap: A.Snapshot, rep: VoltRep, app: VoltApplication) -> str:
    if _missed(snap, app):
        return "missed"
    return snap.app_stage(rep, app)


def audience(db: Session, camp: VoltCampaign, snap: Optional[A.Snapshot] = None) -> Dict[str, Any]:
    """Exactly who would get message 1 now, and who is left out and why."""
    aud = C.loads(camp.audience, {})
    snap = snap or A.Snapshot(db, camp.organization_id,
                              include_test=bool(aud.get("include_test") or (aud.get("filters") or {}).get("include_test")))
    rows = {r["serial"]: r for r in snap.rows()}
    if aud.get("mode") == "people":
        serials = list(dict.fromkeys(aud.get("serials") or []))
        missing = [s for s in serials if s not in rows]
        serials = [s for s in serials if s in rows]
    else:
        now = C.now()
        serials = [s for s, r in rows.items() if A.matches(r, aud.get("filters") or {"view": "all"}, now)]
        missing = []
    already = {r.rep_serial for r in (db.query(VoltCampaignRecipient)
                                      .join(VoltCampaign, VoltCampaign.id == VoltCampaignRecipient.campaign_id)
                                      .filter(VoltCampaign.organization_id == camp.organization_id,
                                              VoltCampaign.id != camp.id, VoltCampaign.purpose == camp.purpose,
                                              VoltCampaign.status.in_(("active", "paused")),
                                              VoltCampaignRecipient.state.in_(("active", "paused_reply"))).all())}
    eligible, excluded = [], []
    spec = PURPOSES[camp.purpose]
    for s in serials:
        rep, row = snap.reps_by_serial[s], rows[s]
        app = _target_app(snap, rep, camp.project_key)
        why = None
        if camp.channel != "email":
            why = "Text messages can't be sent: VOLT has no text-message sender set up"
        elif not row["email"]:
            why = "No email on file"
        elif row["email_opt_out"]:
            why = "Opted out of recruiting email"
        elif app is None:
            why = "No open %s application" % (camp.project_key.upper() if camp.project_key else "")
        elif stage_for(snap, rep, app) not in spec["eligible"]:
            why = "Not a fit for this campaign: %s" % A.STAGE_LABEL.get(stage_for(snap, rep, app), "missed interview")
        elif s in already:
            why = "Already in another active %s campaign" % spec["label"].lower()
        item = {"serial": s, "rep_id": row["rep_id"], "name": row["name"], "email": row["email"],
                "stage_label": row["stage_label"], "application_id": app.id if app else None}
        (excluded if why else eligible).append(dict(item, reason=why) if why else item)
    excluded += [{"serial": s, "rep_id": C.rep_code(s), "name": None, "reason": "Not in this workspace"} for s in missing]
    return {"eligible": eligible, "excluded": excluded, "count": len(eligible),
            "requested": len(serials) + len(missing)}


# ── rendering one message for one person ────────────────────────────────────

def _first(name: str) -> str:
    return (name or "").split(" ")[0] or "there"


def fields_for(db: Session, snap: A.Snapshot, camp: VoltCampaign, rep: VoltRep, app: Optional[VoltApplication]) -> Dict[str, str]:
    from app.services.volt import mail
    prog = snap.prog
    p = snap.projects.get(app.project_id) if app else None
    if app is not None and camp.purpose in ("interview_invite", "missed_session"):
        link = "%s/volt/me/applications/%s#schedule" % (mail.origin(prog), app.id)
    elif app is not None:
        link = "%s/volt/me/applications/%s" % (mail.origin(prog), app.id)
    else:
        link = "%s/volt/me" % mail.origin(prog)
    missing = snap.missing_docs(rep, app) if app else []
    tasks = [t for t in snap.tasks.get(app.id, [])] if app else []
    return {
        "first_name": _first(C.display_name(rep)), "rep_id": C.rep_code(rep.serial),
        "project": p.name if p else "VOLT Marketing", "link": link,
        "missing_documents": "\n".join("- %s%s" % (m["label"], " (please replace: %s)" % m["reason"] if m["reason"] else "")
                                       for m in missing) or "- (nothing listed)",
        "onboarding_tasks": "\n".join("- %s%s" % (t.label, " (done)" if t.done_at else "") for t in tasks)
                            or "- Your recruiter will walk you through the next steps.",
        "sender": mail.sender_name(prog),
    }


def render(text: str, fields: Dict[str, str]) -> str:
    return re.sub(r"\{(\w+)\}", lambda m: fields.get(m.group(1), m.group(0)), text)


def to_html(db: Session, prog: VoltProgram, org_id: str, serial: int, subject: str, body: str) -> str:
    from app.services.volt import mail
    paras = []
    for block in re.split(r"\n\s*\n", body.strip()):
        esc = _html.escape(block).replace("\n", "<br>")
        esc = re.sub(r"(https?://[^\s<]+)", r'<a href="\1">\1</a>', esc)
        paras.append(esc)
    unsub = "%s/volt/optout/%s?t=%s" % (mail.origin(prog), prog.slug, optout_token(org_id, serial))
    page = mail._page(prog, subject, paras)
    foot = ('<p style="font-family:Arial,Helvetica,sans-serif;color:#777;font-size:12px;max-width:560px;'
            'padding:0 18px">Don\'t want recruiting emails from VOLT? <a href="%s">Unsubscribe</a> or reply STOP.</p>'
            % _html.escape(unsub, quote=True))
    return page + foot


def preview(db: Session, camp: VoltCampaign, serial: Optional[int] = None) -> Dict[str, Any]:
    snap = A.Snapshot(db, camp.organization_id, include_test=True)
    aud = audience(db, camp)
    pick = serial or (aud["eligible"][0]["serial"] if aud["eligible"] else None)
    msgs = []
    rep = snap.reps_by_serial.get(pick) if pick else None
    steps = C.loads(camp.steps, [])
    if rep is not None:
        app = _target_app(snap, rep, camp.project_key)
        f = fields_for(db, snap, camp, rep, app)
        at = 0
        for i, s in enumerate(steps):
            at += s["delay_hours"]
            msgs.append({"step": i + 1, "after_hours": at, "subject": render(s["subject"], f),
                         "body": render(s["body"], f),
                         "html": to_html(db, snap.prog, camp.organization_id, rep.serial, render(s["subject"], f),
                                         render(s["body"], f))})
    from app.services.volt import mail
    return {"campaign": campaign_dict(db, camp), "audience": aud,
            "preview_for": {"serial": rep.serial, "name": C.display_name(rep), "rep_id": C.rep_code(rep.serial)} if rep else None,
            "messages": msgs, "sender": "%s <%s>" % (mail.sender_name(snap.prog), mail.support_address(snap.prog)),
            "channel_ready": camp.channel == "email" and mail.mailbox(db, camp.organization_id) is not None,
            "channel_problem": None if camp.channel != "email" or mail.mailbox(db, camp.organization_id) is not None
            else "The VOLT support mailbox is not connected, so emails can't be sent yet."}


# ── launch, pause, cancel ───────────────────────────────────────────────────

def _in_window(win: Dict[str, Any], at: datetime) -> bool:
    from zoneinfo import ZoneInfo
    local = at.replace(tzinfo=timezone.utc).astimezone(ZoneInfo(win.get("tz") or A.CENTRAL))
    return local.weekday() in win["days"] and win["start"] <= local.hour < win["end"]


def next_open(win: Dict[str, Any], at: datetime) -> datetime:
    """The first moment at or after `at` (naive UTC) inside the window."""
    from zoneinfo import ZoneInfo
    tz = ZoneInfo(win.get("tz") or A.CENTRAL)
    if _in_window(win, at):
        return at
    local = at.replace(tzinfo=timezone.utc).astimezone(tz)
    for day in range(0, 9):
        d = (local + timedelta(days=day)).date()
        if d.weekday() not in win["days"]:
            continue
        start = datetime(d.year, d.month, d.day, win["start"], tzinfo=tz)
        if start.astimezone(timezone.utc).replace(tzinfo=None) >= at:
            return start.astimezone(timezone.utc).replace(tzinfo=None)
        if local.date() == d and local.hour < win["end"]:
            return at
    return at + timedelta(days=1)


def launch(db: Session, org_id: str, actor: User, camp: VoltCampaign, body: Dict[str, Any]) -> Dict[str, Any]:
    if camp.status != "draft":
        if camp.launch_key and camp.launch_key == body.get("launch_key"):
            return {"campaign": campaign_dict(db, camp), "already_launched": True}
        _err(409, "This campaign was already launched.", "not_draft")
    if camp.channel != "email":
        _err(409, "Text messages can't be sent: VOLT has no text-message sender set up.", "channel_unavailable")
    aud = audience(db, camp)
    try:
        confirm = int(body.get("confirm_count"))
    except (TypeError, ValueError):
        _err(422, "Confirm how many people this goes to.", "confirm_needed")
    if confirm != aud["count"]:
        _err(409, "The audience changed: %d people qualify now, not %d. Review it again." % (aud["count"], confirm),
             "audience_changed")
    if not aud["count"]:
        _err(422, "Nobody qualifies for this campaign.", "empty")
    now = C.now()
    win = C.loads(camp.send_window, DEFAULT_WINDOW)
    first = next_open(win, now)
    for item in aud["eligible"]:
        db.add(VoltCampaignRecipient(organization_id=org_id, campaign_id=camp.id, rep_serial=item["serial"],
                                     application_id=item["application_id"], state="active", next_step=0,
                                     next_send_at=first))
    camp.status, camp.launched_at, camp.launched_by = "active", now, actor.id
    camp.launch_key = str(body.get("launch_key") or "")[:80] or None
    C.audit(db, org_id, actor, "campaign", camp.id, "campaign_launched", new=str(aud["count"]),
            reason="excluded %d" % len(aud["excluded"]))
    db.flush()
    return {"campaign": campaign_dict(db, camp), "enrolled": aud["count"], "first_send_at": C.iso(first)}


def set_status(db: Session, org_id: str, actor: User, camp: VoltCampaign, status: str) -> None:
    allowed = {"paused": ("active",), "active": ("paused",), "canceled": ("draft", "active", "paused")}
    if status not in allowed or camp.status not in allowed[status]:
        _err(409, "Can't change a %s campaign to %s." % (camp.status, status), "bad_transition")
    old = camp.status
    camp.status = status
    if status == "canceled":
        for r in db.query(VoltCampaignRecipient).filter(VoltCampaignRecipient.campaign_id == camp.id,
                                                        VoltCampaignRecipient.state.in_(("active", "paused_reply"))).all():
            r.state, r.state_reason, r.next_send_at = "stopped", "Campaign canceled", None
        _unqueue(db, camp)
    if status == "paused":
        _unqueue(db, camp)
    C.audit(db, org_id, actor, "campaign", camp.id, "campaign_" + status, old=old, new=status)


def _unqueue(db: Session, camp: VoltCampaign) -> None:
    """A paused or canceled campaign never sends what is still waiting to go."""
    for e in (db.query(VoltEmail).filter(VoltEmail.organization_id == camp.organization_id,
                                         VoltEmail.dedupe_key.like("camp:%s:%%" % camp.id),
                                         VoltEmail.state.in_(("queued", "failed"))).all()):
        e.state, e.last_error, e.next_attempt_at = "skipped", "Not sent: campaign %s." % camp.status, None


def resume_recipient(db: Session, org_id: str, actor: User, camp: VoltCampaign, serial: int) -> None:
    r = (db.query(VoltCampaignRecipient).filter(VoltCampaignRecipient.campaign_id == camp.id,
                                                VoltCampaignRecipient.rep_serial == int(serial)).first())
    if r is None or r.state != "paused_reply":
        _err(409, "Only a person paused by their reply can be resumed.", "bad_state")
    r.state, r.state_reason, r.next_send_at = "active", None, C.now()
    C.audit(db, org_id, actor, "campaign", camp.id, "recipient_resumed", field=C.rep_code(serial))


# ── the send loop ───────────────────────────────────────────────────────────

def _replied_since(db: Session, org_id: str, serial: int, since: datetime) -> Optional[VoltSupportMessage]:
    return (db.query(VoltSupportMessage).filter(VoltSupportMessage.organization_id == org_id,
                                                VoltSupportMessage.rep_serial == serial,
                                                VoltSupportMessage.direction == "in",
                                                VoltSupportMessage.kind == "message",
                                                VoltSupportMessage.received_at >= since)
            .order_by(VoltSupportMessage.received_at.desc()).first())


def _stop_replies(db: Session) -> int:
    """A reply that starts with STOP / unsubscribe opts the person out."""
    n = 0
    since = C.now() - timedelta(days=7)
    for m in (db.query(VoltSupportMessage).filter(VoltSupportMessage.direction == "in",
                                                  VoltSupportMessage.kind == "message",
                                                  VoltSupportMessage.rep_serial.isnot(None),
                                                  VoltSupportMessage.received_at >= since).all()):
        text = (m.body_text or "")
        text = re.sub(r"<[^>]+>", " ", text)
        if _STOP_WORDS.match(text) or _STOP_WORDS.match(m.subject or "") or \
                re.match(r"^\s*(re:\s*)?(stop|unsubscribe)\s*$", m.subject or "", re.I):
            p = db.get(VoltContactPreference, (m.organization_id, m.rep_serial))
            if p is None or p.email_opt_out_at is None:
                opt_out(db, m.organization_id, m.rep_serial, "reply")
                n += 1
    return n


def tick(db: Session, now: Optional[datetime] = None, limit: int = 200) -> Dict[str, int]:
    """Move every active campaign forward one pass. Safe to run any number of
    times: each step for each person is queued under one dedupe key."""
    from app.services.volt import mail
    now = now or C.now()
    out = {"queued": 0, "paused_reply": 0, "completed": 0, "stopped": 0, "waiting_window": 0, "opted_out": 0}
    out["opted_out"] = _stop_replies(db)
    camps = db.query(VoltCampaign).filter(VoltCampaign.status == "active").all()
    for org in {c.organization_id for c in camps}:
        sweep_goals(db, org)
    snaps: Dict[str, A.Snapshot] = {}
    for camp in camps:
        due = (db.query(VoltCampaignRecipient).filter(VoltCampaignRecipient.campaign_id == camp.id,
                                                      VoltCampaignRecipient.state == "active",
                                                      VoltCampaignRecipient.next_send_at <= now)
               .order_by(VoltCampaignRecipient.next_send_at).limit(limit).all())
        steps = C.loads(camp.steps, [])
        win = C.loads(camp.send_window, DEFAULT_WINDOW)
        spec = PURPOSES[camp.purpose]
        if due:
            snap = snaps.get(camp.organization_id) or A.Snapshot(db, camp.organization_id, include_test=True)
            snaps[camp.organization_id] = snap
        for r in due:
            rep = snap.reps_by_serial.get(r.rep_serial)
            app = db.get(VoltApplication, r.application_id) if r.application_id else None
            row = snap.person_row(rep) if rep else None
            reply = _replied_since(db, camp.organization_id, r.rep_serial, r.enrolled_at) if rep else None
            st = stage_for(snap, rep, app) if (rep and app) else None
            if rep is None or row is None:
                r.state, r.state_reason = "stopped", "Person removed"
            elif row["email_opt_out"]:
                r.state, r.state_reason = "stopped", "Opted out"
            elif app is None or app.status == "withdrawn":
                r.state, r.state_reason = "stopped", "Application closed"
            elif st in spec["done"]:
                r.state, r.state_reason, r.completed_at = "completed", "Did it: %s" % A.STAGE_LABEL.get(st, st), now
                out["completed"] += 1
            elif reply is not None:
                r.state, r.state_reason, r.replied_at = "paused_reply", "Replied; staff follow up", reply.received_at
                out["paused_reply"] += 1
            elif st not in spec["eligible"]:
                r.state, r.state_reason = "stopped", "No longer a fit: %s" % A.STAGE_LABEL.get(st, st)
            elif not row["email"]:
                r.state, r.state_reason = "stopped", "No email on file"
            elif not _in_window(win, now):
                r.next_send_at = next_open(win, now)
                out["waiting_window"] += 1
                continue
            else:
                step = steps[r.next_step]
                f = fields_for(db, snap, camp, rep, app)
                subject, body = render(step["subject"], f), render(step["body"], f)
                mail.queue(db, snap.prog, kind="campaign", key="camp:%s:%d:%d" % (camp.id, r.next_step, r.rep_serial),
                           to=row["email"], subject=subject,
                           html=to_html(db, snap.prog, camp.organization_id, r.rep_serial, subject, body),
                           rep_serial=r.rep_serial, application_id=app.id, is_test=rep.is_test)
                out["queued"] += 1
                r.next_step += 1
                if r.next_step >= len(steps):
                    r.state, r.state_reason, r.next_send_at = "finished", "All messages sent", None
                else:
                    r.next_send_at = now + timedelta(hours=steps[r.next_step]["delay_hours"])
                continue
            if r.state != "active":
                r.next_send_at = None
                if r.state == "stopped":
                    out["stopped"] += 1
        # recipients whose goal was met while they were waiting for a later step
        left = (db.query(VoltCampaignRecipient).filter(VoltCampaignRecipient.campaign_id == camp.id,
                                                       VoltCampaignRecipient.state.in_(("active", "paused_reply")))
                .count())
        if not left:
            camp.status = "completed"
    db.flush()
    return out


def sweep_goals(db: Session, org_id: str) -> None:
    """Booking or finishing ends reminders right away, not at the next step."""
    snap = A.Snapshot(db, org_id, include_test=True)
    rows = (db.query(VoltCampaignRecipient, VoltCampaign)
            .join(VoltCampaign, VoltCampaign.id == VoltCampaignRecipient.campaign_id)
            .filter(VoltCampaign.organization_id == org_id,
                    VoltCampaignRecipient.state.in_(("active", "paused_reply"))).all())
    for r, camp in rows:
        rep = snap.reps_by_serial.get(r.rep_serial)
        app = db.get(VoltApplication, r.application_id) if r.application_id else None
        if rep and app and stage_for(snap, rep, app) in PURPOSES[camp.purpose]["done"]:
            r.state, r.completed_at, r.next_send_at = "completed", C.now(), None
            r.state_reason = "Did it: %s" % A.STAGE_LABEL.get(stage_for(snap, rep, app), "")


# ── reporting ───────────────────────────────────────────────────────────────

def campaign_dict(db: Session, camp: VoltCampaign) -> Dict[str, Any]:
    states: Dict[str, int] = {}
    for (s,) in db.query(VoltCampaignRecipient.state).filter(VoltCampaignRecipient.campaign_id == camp.id).all():
        states[s] = states.get(s, 0) + 1
    sends: Dict[str, int] = {}
    for (s,) in (db.query(VoltEmail.state).filter(VoltEmail.organization_id == camp.organization_id,
                                                  VoltEmail.dedupe_key.like("camp:%s:%%" % camp.id)).all()):
        sends[s] = sends.get(s, 0) + 1
    by = db.get(User, camp.launched_by) if camp.launched_by else None
    return {"id": camp.id, "name": camp.name, "purpose": camp.purpose, "purpose_label": PURPOSES[camp.purpose]["label"],
            "channel": camp.channel, "project_key": camp.project_key, "status": camp.status,
            "audience": C.loads(camp.audience, {}), "steps": C.loads(camp.steps, []),
            "send_window": C.loads(camp.send_window, DEFAULT_WINDOW),
            "launched_at": C.iso(camp.launched_at), "launched_by": (by.full_name or by.email) if by else None,
            "created_at": C.iso(camp.created_at),
            "people": {"enrolled": sum(states.values()), "active": states.get("active", 0),
                       "replied": states.get("paused_reply", 0), "completed": states.get("completed", 0),
                       "finished": states.get("finished", 0), "stopped": states.get("stopped", 0)},
            "messages": {"queued": sends.get("queued", 0), "sent": sends.get("sent", 0),
                         "failed": sends.get("failed", 0), "skipped": sends.get("skipped", 0)},
            "delivery_note": "Microsoft 365 confirms each email was accepted for sending. It doesn't report "
                             "delivery; bounces show up as failed when they come back."}


def recipients(db: Session, camp: VoltCampaign) -> List[Dict[str, Any]]:
    emails: Dict[int, List[VoltEmail]] = {}
    for e in (db.query(VoltEmail).filter(VoltEmail.organization_id == camp.organization_id,
                                         VoltEmail.dedupe_key.like("camp:%s:%%" % camp.id))
              .order_by(VoltEmail.created_at).all()):
        emails.setdefault(e.rep_serial, []).append(e)
    out = []
    for r in (db.query(VoltCampaignRecipient).filter(VoltCampaignRecipient.campaign_id == camp.id)
              .order_by(VoltCampaignRecipient.rep_serial).all()):
        rep = db.query(VoltRep).filter(VoltRep.organization_id == camp.organization_id,
                                       VoltRep.serial == r.rep_serial).first()
        sent = emails.get(r.rep_serial, [])
        out.append({"serial": r.rep_serial, "rep_id": C.rep_code(r.rep_serial),
                    "name": C.display_name(rep) if rep else None, "state": r.state, "reason": r.state_reason,
                    "next_step": r.next_step + 1, "next_send_at": C.iso(r.next_send_at),
                    "replied_at": C.iso(r.replied_at), "completed_at": C.iso(r.completed_at),
                    "messages": [{"step": int(e.dedupe_key.split(":")[2]) + 1, "state": e.state,
                                  "sent_at": C.iso(e.sent_at), "error": e.last_error} for e in sent]})
    return out


def retry_failed(db: Session, org_id: str, actor: User, camp: VoltCampaign) -> int:
    """Send failed messages again (same row, same dedupe key: never a duplicate)."""
    n = 0
    for e in (db.query(VoltEmail).filter(VoltEmail.organization_id == org_id,
                                         VoltEmail.dedupe_key.like("camp:%s:%%" % camp.id),
                                         VoltEmail.state == "failed").all()):
        if (e.last_error or "").startswith("Bounced"):
            continue
        e.state, e.next_attempt_at, e.attempts = "queued", None, 0
        n += 1
    C.audit(db, org_id, actor, "campaign", camp.id, "campaign_retry", new=str(n))
    return n
