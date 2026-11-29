"""VOLT Applicants workspace (2026-11-28): one row per PERSON (volt_reps),
their project applications underneath, and the work around them.

Identity: a person is one volt_reps row (one login, one permanent REP ID).
Each project application keeps its own status, documents and Zoom step, so a
person in both ACA and Fiber is one row with two applications.

Stages are computed from stored records only, by the explicit rules in
`app_stage` below. Nothing here infers hired, licensed or ready from a REP ID
or a recruiter-directory listing; "started" exists only when staff set the
application to Started, and "ready to start" only when every onboarding task
staff created for that application is done.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Any, Dict, Iterable, List, Optional, Tuple

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.models import User
from app.models.volt_models import (
    VoltApplicantNote, VoltApplicantWork, VoltApplication, VoltCampaign, VoltCampaignRecipient,
    VoltContactPreference, VoltDocument, VoltEmail, VoltInterviewOutcome, VoltOnboardingTask, VoltProgram,
    VoltProject, VoltRep, VoltSession, VoltSessionAttendee, VoltSupportMessage, VoltTalentSignup,
)
from app.services.volt import common as C

CENTRAL = "America/Chicago"

# ── stages: explicit rules ──────────────────────────────────────────────────
# (key, label, rule shown to staff). Ordered from most advanced to least; a
# person's headline stage is their most advanced open application.
STAGES = [
    ("started", "Started", "Staff set the application to Started."),
    ("ready_to_start", "Ready to start", "Approved, and every onboarding task staff created is done."),
    ("onboarding", "Onboarding", "Approved, with onboarding tasks still open, or at the orientation Zoom step."),
    ("interviewed", "Interviewed", "Marked attended at an interview session; no outcome recorded yet."),
    ("interview_booked", "Interview booked", "Has a live booking at a scheduled interview session."),
    ("invited", "Invited to interview", "Staff opened the interview Zoom step; no time booked yet."),
    ("interview_ready", "Interview ready", "Staff approved the application and no required document is missing."),
    ("in_review", "In review", "Submitted; waiting for staff review (documents may be under review)."),
    ("missing_documents", "Missing documents", "Submitted, but a required document was never uploaded or must be replaced."),
    ("update_requested", "Update requested", "Staff sent the application back for a change."),
    ("incomplete", "Incomplete application", "Started an application but has not submitted it."),
    ("new_signup", "New signup", "Created an account and application; nothing filled in yet."),
    ("closed", "Closed", "Withdrawn or closed by staff."),
]
STAGE_LABEL = {k: l for k, l, _ in STAGES}
STAGE_RANK = {k: i for i, (k, _, _) in enumerate(STAGES)}
APPLICANT_ACTION_STAGES = ("new_signup", "incomplete", "missing_documents", "update_requested", "invited")

VIEWS = [
    ("all", "All applicants"),
    ("new", "New signups"),
    ("incomplete", "Incomplete"),
    ("missing_documents", "Missing documents"),
    ("awaiting_response", "No response"),
    ("interview_ready", "Interview ready"),
    ("interview_booked", "Interview booked"),
    ("onboarding", "Onboarding"),
    ("closed", "Closed"),
    ("due", "Due today / overdue"),
    ("unread", "Unread replies"),
    ("unassigned", "Unassigned"),
]
VIEW_LABEL = dict(VIEWS)
AWAITING_DAYS = 2

NEXT_ACTIONS = [
    ("complete_application", "Ask them to finish the application"),
    ("request_documents", "Request missing documents"),
    ("review_application", "Review the application"),
    ("review_documents", "Review uploaded documents"),
    ("invite_interview", "Invite to interview"),
    ("conduct_interview", "Conduct interview"),
    ("record_outcome", "Record interview outcome"),
    ("onboarding", "Complete onboarding"),
    ("call", "Call"),
    ("follow_up", "Follow up"),
    ("other", "Other (see note)"),
]
NEXT_ACTION_LABEL = dict(NEXT_ACTIONS)

OUTCOMES = {"move_forward": "Move forward to onboarding", "not_moving_forward": "Not moving forward",
            "no_show": "Did not attend"}
DEFAULT_ONBOARDING = ["Review onboarding instructions with the applicant",
                      "Confirm start date and location",
                      "Confirm required documents are accepted"]


def _err(status: int, msg: str, code: str):
    raise HTTPException(status_code=status, detail={"message": msg, "code": code})


def today_central() -> date:
    from zoneinfo import ZoneInfo
    from datetime import timezone
    return datetime.now(timezone.utc).astimezone(ZoneInfo(CENTRAL)).date()


def _digits(v: Any) -> str:
    return re.sub(r"\D", "", str(v or ""))


# ── loading everything for one organization, in a few queries ───────────────

class Snapshot:
    """Every record the list needs, loaded once. The list, its counts and
    bulk selections all come from the same snapshot, so they always agree."""

    def __init__(self, db: Session, org_id: str, *, include_test: bool = False, include_archived: bool = False):
        self.db, self.org_id = db, org_id
        self.prog = C.program_for_org(db, org_id)
        q = db.query(VoltRep).filter(VoltRep.organization_id == org_id)
        if not include_test:
            q = q.filter(VoltRep.is_test.is_(False))
        if not include_archived:
            q = q.filter(VoltRep.archived_at.is_(None))
        self.reps: List[VoltRep] = q.all()
        serials = [r.serial for r in self.reps]
        self.users = {u.id: u for u in db.query(User).filter(User.id.in_([r.user_id for r in self.reps] or [""])).all()}
        self.projects = {p.id: p for p in db.query(VoltProject).filter(VoltProject.organization_id == org_id).all()}
        self.apps: Dict[int, List[VoltApplication]] = {}
        for a in (db.query(VoltApplication).filter(VoltApplication.organization_id == org_id,
                                                   VoltApplication.rep_serial.in_(serials or [-1]))
                  .order_by(VoltApplication.created_at.asc()).all()):
            self.apps.setdefault(a.rep_serial, []).append(a)
        self.docs: Dict[Tuple[int, Optional[str], str], VoltDocument] = {}
        for d in (db.query(VoltDocument).filter(VoltDocument.organization_id == org_id,
                                                VoltDocument.rep_serial.in_(serials or [-1]))
                  .order_by(VoltDocument.version.desc()).all()):
            self.docs.setdefault((d.rep_serial, d.application_id, d.doc_key), d)
        self.attend: Dict[str, List[Tuple[VoltSessionAttendee, VoltSession]]] = {}
        for att, sess in (db.query(VoltSessionAttendee, VoltSession)
                          .join(VoltSession, VoltSession.id == VoltSessionAttendee.session_id)
                          .filter(VoltSession.organization_id == org_id,
                                  VoltSessionAttendee.rep_serial.in_(serials or [-1])).all()):
            if att.application_id:
                self.attend.setdefault(att.application_id, []).append((att, sess))
        self.tasks: Dict[str, List[VoltOnboardingTask]] = {}
        for t in db.query(VoltOnboardingTask).filter(VoltOnboardingTask.organization_id == org_id).all():
            self.tasks.setdefault(t.application_id, []).append(t)
        self.outcomes: Dict[str, VoltInterviewOutcome] = {}
        for o in (db.query(VoltInterviewOutcome).filter(VoltInterviewOutcome.organization_id == org_id)
                  .order_by(VoltInterviewOutcome.recorded_at.asc()).all()):
            self.outcomes[o.application_id] = o
        self.work = {w.rep_serial: w for w in db.query(VoltApplicantWork)
                     .filter(VoltApplicantWork.organization_id == org_id).all()}
        self.prefs = {p.rep_serial: p for p in db.query(VoltContactPreference)
                      .filter(VoltContactPreference.organization_id == org_id).all()}
        # Contact evidence: emails actually sent, messages in/out of the support inbox.
        self.last_out: Dict[int, Tuple[datetime, str]] = {}
        for e in (db.query(VoltEmail.rep_serial, VoltEmail.sent_at, VoltEmail.subject)
                  .filter(VoltEmail.organization_id == org_id, VoltEmail.state == "sent",
                          VoltEmail.rep_serial.isnot(None), ~VoltEmail.kind.like("dev_%")).all()):
            if e.sent_at and (e.rep_serial not in self.last_out or e.sent_at > self.last_out[e.rep_serial][0]):
                self.last_out[e.rep_serial] = (e.sent_at, "Email sent: %s" % (e.subject or ""))
        self.last_in: Dict[int, datetime] = {}
        self.unread: Dict[int, int] = {}
        for m in (db.query(VoltSupportMessage).filter(VoltSupportMessage.organization_id == org_id,
                                                      VoltSupportMessage.rep_serial.isnot(None)).all()):
            at = m.received_at or m.created_at
            if m.direction == "out":
                if at and (m.rep_serial not in self.last_out or at > self.last_out[m.rep_serial][0]):
                    self.last_out[m.rep_serial] = (at, "Email reply sent")
                continue
            if m.kind != "message":
                continue
            if at and (m.rep_serial not in self.last_in or at > self.last_in[m.rep_serial]):
                self.last_in[m.rep_serial] = at
            w = self.work.get(m.rep_serial)
            if m.handled_at is None and (w is None or w.seen_inbound_at is None or (at and at > w.seen_inbound_at)):
                self.unread[m.rep_serial] = self.unread.get(m.rep_serial, 0) + 1
        self.reps_by_serial = {r.serial: r for r in self.reps}
        self.names = {}
        self.campaigns: Dict[int, List[str]] = {}
        for rid, name, st in (db.query(VoltCampaignRecipient.rep_serial, VoltCampaign.name, VoltCampaignRecipient.state)
                              .join(VoltCampaign, VoltCampaign.id == VoltCampaignRecipient.campaign_id)
                              .filter(VoltCampaign.organization_id == org_id,
                                      VoltCampaign.status.in_(("active", "paused"))).all()):
            if st in ("active", "paused_reply"):
                self.campaigns.setdefault(rid, []).append(name)

    # names of staff and referrers, cached
    def user_name(self, uid: Optional[str]) -> Optional[str]:
        if not uid:
            return None
        if uid not in self.names:
            u = self.users.get(uid) or self.db.get(User, uid)
            self.names[uid] = (u.full_name or u.email) if u else None
        return self.names[uid]

    def rep_name(self, serial: Optional[int]) -> Optional[str]:
        if not serial:
            return None
        r = self.reps_by_serial.get(serial) or self.db.query(VoltRep).filter(
            VoltRep.organization_id == self.org_id, VoltRep.serial == serial).first()
        return ("%s (%s)" % (C.display_name(r), C.rep_code(r.serial))) if r else C.rep_code(serial)

    # ── documents, per the same rules as core.requirements ─────────────────
    def requirements(self, rep: VoltRep, app: Optional[VoltApplication]) -> List[Dict[str, Any]]:
        if app is None:
            reqs = C.loads(self.prog.profile_required_docs, [])
        else:
            p = self.projects.get(app.project_id)
            reqs = C.loads(p.required_docs if p else None, [])
        out = []
        for r in reqs:
            key = str(r.get("key") or "")
            d = self.docs.get((rep.serial, app.id if app else None, key))
            out.append({"key": key, "label": r.get("label") or key, "state": d.status if d else "requested",
                        "reason": d.reason if d is not None and d.status == "replace" else None,
                        "document_id": d.id if d else None, "scope": "profile" if app is None else "application"})
        return out

    def missing_docs(self, rep: VoltRep, app: VoltApplication) -> List[Dict[str, Any]]:
        return [r for r in self.requirements(rep, app) + self.requirements(rep, None)
                if r["state"] in ("requested", "replace")]

    def docs_under_review(self, rep: VoltRep, app: VoltApplication) -> int:
        return sum(1 for r in self.requirements(rep, app) + self.requirements(rep, None) if r["state"] == "under_review")

    # ── the stage of one application ───────────────────────────────────────
    def app_stage(self, rep: VoltRep, app: VoltApplication) -> str:
        if app.status == "withdrawn":
            return "closed"
        if app.status == "started":
            return "started"
        tasks = self.tasks.get(app.id, [])
        if app.status == "approved" and tasks:
            return "ready_to_start" if all(t.done_at for t in tasks) else "onboarding"
        live = [(a, s) for a, s in self.attend.get(app.id, [])
                if a.booking_status == "active" and s.status == "scheduled"]
        if app.status in ("submitted", "approved") and app.schedule_stage == "orientation":
            return "onboarding"
        outcome = self.outcomes.get(app.id)
        attended = any(a.attendance == "attended" and s.kind == "interview" for a, s in self.attend.get(app.id, []))
        if attended and outcome is None and app.status in ("submitted", "approved"):
            return "interviewed"
        if app.status in ("submitted", "approved") and any(s.kind == "interview" for _, s in live) and outcome is None:
            return "interview_booked"
        if app.status in ("submitted", "approved") and app.schedule_stage == "interview" and outcome is None:
            return "invited"
        if app.status == "needs_update":
            return "update_requested"
        if app.status == "draft":
            has_answers = bool(C.loads(app.answers, {}))
            has_docs = any(k[0] == rep.serial and k[1] in (app.id, None) for k in self.docs)
            return "incomplete" if (has_answers or has_docs) else "new_signup"
        if self.missing_docs(rep, app):
            return "missing_documents"
        if app.status == "approved":
            return "interview_ready"
        return "in_review"

    # ── one person, as a list row ──────────────────────────────────────────
    def person_row(self, rep: VoltRep) -> Dict[str, Any]:
        user = self.users.get(rep.user_id)
        apps = self.apps.get(rep.serial, [])
        app_rows = []
        for a in apps:
            st = self.app_stage(rep, a)
            p = self.projects.get(a.project_id)
            app_rows.append({"id": a.id, "ref": C.app_ref(a), "project_key": p.key if p else None,
                             "project": p.name if p else "Unknown project", "status": a.status,
                             "status_label": C.STATUS_LABELS.get(a.status, a.status), "stage": st,
                             "stage_label": STAGE_LABEL[st], "submitted_at": C.iso(a.submitted_at),
                             "referrer": self.rep_name(a.referrer_serial)})
        open_apps = [r for r in app_rows if r["stage"] != "closed"]
        if not app_rows:
            stage = "new_signup"
        elif open_apps:
            stage = min(open_apps, key=lambda r: STAGE_RANK[r["stage"]])["stage"]
        else:
            stage = "closed"
        w = self.work.get(rep.serial)
        out_at, out_what = self.last_out.get(rep.serial, (None, None))
        if w and w.last_contact_at and (out_at is None or w.last_contact_at > out_at):
            out_at, out_what = w.last_contact_at, w.last_contact_note or "Contact logged by staff"
        in_at = self.last_in.get(rep.serial)
        last_at, last_what = out_at, out_what
        if in_at and (last_at is None or in_at > last_at):
            last_at, last_what = in_at, "Reply received"
        due = w.next_action_due if w else None
        pref = self.prefs.get(rep.serial)
        referral = None
        if rep.original_recruiter_serial:
            referral = "Referred by %s" % self.rep_name(rep.original_recruiter_serial)
        elif any(a.referrer_serial for a in apps):
            referral = "Referred by %s" % self.rep_name(next(a.referrer_serial for a in apps if a.referrer_serial))
        talent = None
        if user is not None:
            talent = (self.db.query(VoltTalentSignup).filter(VoltTalentSignup.organization_id == self.org_id,
                                                              VoltTalentSignup.email == (user.email or "").lower())
                      .first())
        return {
            "serial": rep.serial, "rep_id": C.rep_code(rep.serial), "name": C.display_name(rep),
            "email": user.email if user else None, "phone": rep.phone or None,
            "is_test": rep.is_test, "archived": rep.archived_at is not None,
            "recruiter_directory": bool(rep.recruiter_active),
            "signed_up_at": C.iso(rep.created_at),
            "applications": app_rows, "projects": sorted({r["project"] for r in app_rows}),
            "stage": stage, "stage_label": STAGE_LABEL[stage],
            "referral": referral or ("Talent pool signup" if talent is not None else None),
            "assigned_user_id": w.assigned_user_id if w else None,
            "assigned_to": self.user_name(w.assigned_user_id) if w else None,
            "next_action": w.next_action if w else None,
            "next_action_label": NEXT_ACTION_LABEL.get(w.next_action) if w and w.next_action else None,
            "next_action_note": w.next_action_note if w else None,
            "next_action_due": w.next_action_due.isoformat() if due else None,
            "overdue": bool(due and due < today_central()), "due_today": bool(due and due == today_central()),
            "last_contact_at": C.iso(last_at), "last_contact": last_what,
            "last_outbound_at": C.iso(out_at), "last_inbound_at": C.iso(in_at),
            "unread_replies": self.unread.get(rep.serial, 0),
            "email_opt_out": bool(pref and pref.email_opt_out_at),
            "active_campaigns": self.campaigns.get(rep.serial, []),
        }

    def rows(self) -> List[Dict[str, Any]]:
        return [self.person_row(r) for r in self.reps]


# ── filtering, views, counts, search ────────────────────────────────────────

def _awaiting(row: Dict[str, Any], now: datetime) -> bool:
    """Waiting on the applicant: we contacted them at least AWAITING_DAYS ago,
    they have not written back since, and their stage needs them to act."""
    if row["stage"] not in APPLICANT_ACTION_STAGES or not row["last_outbound_at"]:
        return False
    out = datetime.fromisoformat(row["last_outbound_at"].replace("Z", ""))
    inn = datetime.fromisoformat(row["last_inbound_at"].replace("Z", "")) if row["last_inbound_at"] else None
    return (inn is None or inn < out) and now - out >= timedelta(days=AWAITING_DAYS)


def in_view(row: Dict[str, Any], view: str, now: datetime) -> bool:
    st = row["stage"]
    if view == "all":
        return True
    if view == "new":
        return st == "new_signup"
    if view == "incomplete":
        return st == "incomplete"
    if view == "missing_documents":
        return any(a["stage"] == "missing_documents" for a in row["applications"])
    if view == "awaiting_response":
        return _awaiting(row, now)
    if view == "interview_ready":
        return any(a["stage"] == "interview_ready" for a in row["applications"])
    if view == "interview_booked":
        return any(a["stage"] == "interview_booked" for a in row["applications"])
    if view == "onboarding":
        return any(a["stage"] in ("onboarding", "ready_to_start") for a in row["applications"])
    if view == "closed":
        return st == "closed"
    if view == "due":
        return bool(row["overdue"] or row["due_today"])
    if view == "unread":
        return row["unread_replies"] > 0
    if view == "unassigned":
        return st not in ("closed", "started") and not row["assigned_user_id"]
    _err(422, "Unknown view.", "bad_view")


def matches(row: Dict[str, Any], f: Dict[str, Any], now: datetime) -> bool:
    if not in_view(row, f.get("view") or "all", now):
        return False
    if f.get("project") and f["project"] not in {a["project_key"] for a in row["applications"]}:
        return False
    if f.get("stage") and f["stage"] != row["stage"] and f["stage"] not in {a["stage"] for a in row["applications"]}:
        return False
    if f.get("assigned"):
        if f["assigned"] == "none" and row["assigned_user_id"]:
            return False
        if f["assigned"] not in ("none", "") and row["assigned_user_id"] != f["assigned"]:
            return False
    if f.get("recruiter") and not (row["referral"] or "").lower().count(str(f["recruiter"]).lower()):
        return False
    q = (f.get("q") or "").strip()
    if q:
        nq = C.normalize_name(q)
        sid = C.serial_from_code(q)
        digits = _digits(q)
        hit = (nq and nq in C.normalize_name(row["name"])) or (sid is not None and sid == row["serial"]) \
            or (row["email"] and q.lower() in row["email"].lower()) \
            or (len(digits) >= 4 and digits in _digits(row["phone"]))
        if not hit:
            return False
    return True


def clean_filters(params: Dict[str, Any]) -> Dict[str, Any]:
    f = {k: (str(params.get(k) or "").strip()[:120] or None) for k in ("view", "project", "stage", "assigned", "recruiter", "q")}
    f["view"] = f["view"] or "all"
    # Synthetic test records are left out unless asked for (QA and tests).
    f["include_test"] = "1" if str(params.get("include_test") or "") in ("1", "true") else None
    if f["view"] not in VIEW_LABEL:
        _err(422, "Unknown view.", "bad_view")
    if f["stage"] and f["stage"] not in STAGE_LABEL:
        _err(422, "Unknown stage.", "bad_stage")
    return f


SORTS = {
    "signed_up": lambda r: r["signed_up_at"] or "",
    "name": lambda r: r["name"].lower(),
    "last_contact": lambda r: r["last_contact_at"] or "",
    "due": lambda r: r["next_action_due"] or "9999",
    "stage": lambda r: STAGE_RANK[r["stage"]],
}


def listing(db: Session, org_id: str, params: Dict[str, Any]) -> Dict[str, Any]:
    f = clean_filters(params)
    snap = Snapshot(db, org_id, include_test=bool(f["include_test"]))
    now = C.now()
    rows = snap.rows()
    base = {k: v for k, v in f.items() if k != "view"}
    counts = {key: sum(1 for r in rows if matches(r, dict(base, view=key), now)) for key, _ in VIEWS}
    hit = [r for r in rows if matches(r, f, now)]
    sort = str(params.get("sort") or "signed_up")
    key = SORTS.get(sort, SORTS["signed_up"])
    desc = str(params.get("dir") or ("asc" if sort in ("name", "due", "stage") else "desc")) == "desc"
    hit.sort(key=key, reverse=desc)
    try:
        page = max(1, int(params.get("page") or 1))
        size = max(10, min(100, int(params.get("page_size") or 25)))
    except ValueError:
        _err(422, "Bad page.", "bad_page")
    total = len(hit)
    return {"items": hit[(page - 1) * size: page * size], "total": total, "page": page, "page_size": size,
            "pages": max(1, (total + size - 1) // size), "counts": counts, "filters": f,
            "summary": {"new": counts["new"], "needs_follow_up": counts["due"] + counts["awaiting_response"],
                        "interview_booked": counts["interview_booked"],
                        "onboarding": counts["onboarding"]},
            "views": [{"key": k, "label": l, "count": counts[k]} for k, l in VIEWS],
            "stages": [{"key": k, "label": l, "rule": r} for k, l, r in STAGES],
            "projects": [{"key": p.key, "name": p.name, "status": p.status} for p in snap.projects.values()],
            "next_actions": [{"key": k, "label": l} for k, l in NEXT_ACTIONS],
            "staff": staff_options(db, org_id)}


def resolve_selection(db: Session, org_id: str, sel: Dict[str, Any]) -> List[int]:
    """Who a bulk action or campaign affects. Either explicit people
    ({"serials": [...]}) or everyone matching filters ({"filters": {...},
    "expected_count": N}); the server recomputes the match and refuses if the
    count moved, so nobody is affected by surprise."""
    if not isinstance(sel, dict):
        _err(422, "Choose who this applies to.", "bad_selection")
    if sel.get("serials") is not None:
        snap = Snapshot(db, org_id, include_test=True)
        wanted = {int(s) for s in sel["serials"] if str(s).lstrip("-").isdigit()}
        known = {r.serial for r in snap.reps}
        bad = wanted - known
        if bad or not wanted:
            _err(422, "Some selected people are not in this VOLT workspace." if bad else "Nobody is selected.",
                 "bad_selection")
        return sorted(wanted)
    f = clean_filters(sel.get("filters") or {})
    snap = Snapshot(db, org_id, include_test=bool(f["include_test"]))
    now = C.now()
    hit = [r["serial"] for r in snap.rows() if matches(r, f, now)]
    if sel.get("expected_count") is None or int(sel["expected_count"]) != len(hit):
        _err(409, "The matching list changed (%d people match now). Review it again before continuing." % len(hit),
             "selection_changed")
    if not hit:
        _err(422, "Nobody matches.", "bad_selection")
    return hit


def staff_options(db: Session, org_id: str) -> List[Dict[str, Any]]:
    """People who can own applicants: active VOLT recruiting staff."""
    from app.models.sales_models import Membership
    rows = (db.query(User).join(Membership, Membership.user_id == User.id)
            .filter(Membership.scope_type == "customer_org", Membership.scope_id == org_id,
                    Membership.is_active.is_(True), Membership.role.in_(C.STAFF_ROLES), User.is_active.is_(True))
            .all())
    from app.services.volt import access as A
    return sorted([{"id": u.id, "name": u.full_name or u.email} for u in rows if not A.blocked(db, org_id, u)],
                  key=lambda x: x["name"].lower())


def _staff_user(db: Session, org_id: str, user_id: Optional[str]) -> Optional[str]:
    if not user_id:
        return None
    if user_id not in {s["id"] for s in staff_options(db, org_id)}:
        _err(422, "Assign applicants to active VOLT recruiting staff only.", "bad_assignee")
    return user_id


def _rep(db: Session, org_id: str, serial: int) -> VoltRep:
    r = db.query(VoltRep).filter(VoltRep.organization_id == org_id, VoltRep.serial == int(serial)).first()
    if r is None:
        _err(404, "No such applicant.", "no_applicant")
    return r


def _work(db: Session, org_id: str, serial: int) -> VoltApplicantWork:
    w = db.get(VoltApplicantWork, (org_id, serial))
    if w is None:
        w = VoltApplicantWork(organization_id=org_id, rep_serial=serial)
        db.add(w)
        db.flush()
    return w


# ── changes (every one audited) ─────────────────────────────────────────────

def set_work(db: Session, org_id: str, actor: User, serial: int, body: Dict[str, Any]) -> None:
    rep = _rep(db, org_id, serial)
    w = _work(db, org_id, rep.serial)
    if "assigned_user_id" in body:
        new = _staff_user(db, org_id, body.get("assigned_user_id") or None)
        if new != w.assigned_user_id:
            C.audit(db, org_id, actor, "rep", rep.serial, "assigned", field="assigned_user_id",
                    old=w.assigned_user_id, new=new)
            w.assigned_user_id = new
    if "next_action" in body:
        na = body.get("next_action") or None
        if na is not None and na not in NEXT_ACTION_LABEL:
            _err(422, "Choose a next action from the list.", "bad_next_action")
        note = (str(body.get("next_action_note") or "").strip()[:1000]) or None
        due = body.get("next_action_due") or None
        if due:
            try:
                due = date.fromisoformat(str(due)[:10])
            except ValueError:
                _err(422, "Due date must be a date.", "bad_due")
        if na is None:
            note, due = None, None
        if (na, note, due) != (w.next_action, w.next_action_note, w.next_action_due):
            C.audit(db, org_id, actor, "rep", rep.serial, "next_action", field="next_action",
                    old="%s|%s" % (w.next_action, w.next_action_due), new="%s|%s" % (na, due), reason=note)
            w.next_action, w.next_action_note, w.next_action_due = na, note, due
    if body.get("log_contact"):
        how = str(body.get("log_contact") or "")[:40]
        what = str(body.get("contact_note") or "").strip()[:200]
        w.last_contact_at, w.last_contact_note = C.now(), ("%s%s" % (how.capitalize(), (": " + what) if what else ""))
        C.audit(db, org_id, actor, "rep", rep.serial, "contact_logged", field=how, new=what or None)
    if body.get("mark_read"):
        w.seen_inbound_at = C.now()
    w.updated_by = actor.id


def bulk(db: Session, org_id: str, actor: User, body: Dict[str, Any]) -> Dict[str, Any]:
    serials = resolve_selection(db, org_id, body.get("selection") or {})
    action = body.get("action")
    done, skipped = [], []
    if action == "assign":
        target = _staff_user(db, org_id, body.get("assigned_user_id") or None)
        for s in serials:
            set_work(db, org_id, actor, s, {"assigned_user_id": target})
            done.append(s)
    elif action == "next_action":
        for s in serials:
            set_work(db, org_id, actor, s, {k: body.get(k) for k in ("next_action", "next_action_note", "next_action_due")})
            done.append(s)
    elif action == "invite_interview":
        from app.services.volt import sessions as S
        project = C.project_by_key(db, org_id, str(body.get("project") or ""))
        for s in serials:
            app = (db.query(VoltApplication).filter(VoltApplication.organization_id == org_id,
                                                    VoltApplication.rep_serial == s,
                                                    VoltApplication.project_id == project.id).first())
            if app is None:
                skipped.append({"serial": s, "rep_id": C.rep_code(s), "reason": "No %s application" % project.name})
            elif app.status != "approved":
                skipped.append({"serial": s, "rep_id": C.rep_code(s),
                                "reason": "Application is %s; staff approve it before an interview"
                                % C.STATUS_LABELS.get(app.status, app.status).lower()})
            else:
                S.set_schedule_stage(db, org_id, app, "interview", actor)
                done.append(s)
    else:
        _err(422, "Unknown bulk action.", "bad_action")
    C.audit(db, org_id, actor, "applicants", "bulk", "bulk_" + str(action), new="%d done, %d skipped" % (
        len(done), len(skipped)), reason=",".join(C.rep_code(s) for s in done)[:2000])
    return {"action": action, "affected": len(done), "skipped": skipped}


# ── notes, interview outcome, onboarding ────────────────────────────────────

def add_note(db: Session, org_id: str, actor: User, serial: int, body: str) -> VoltApplicantNote:
    rep = _rep(db, org_id, serial)
    text = (body or "").strip()
    if not (1 <= len(text) <= 4000):
        _err(422, "Write a note (up to 4000 characters).", "bad_note")
    n = VoltApplicantNote(organization_id=org_id, rep_serial=rep.serial, author_user_id=actor.id, body=text)
    db.add(n)
    C.audit(db, org_id, actor, "rep", rep.serial, "note_added")
    return n


def _app(db: Session, org_id: str, serial: int, app_id: str) -> VoltApplication:
    a = db.query(VoltApplication).filter(VoltApplication.organization_id == org_id, VoltApplication.id == app_id,
                                         VoltApplication.rep_serial == int(serial)).first()
    if a is None:
        _err(404, "No such application for this person.", "no_application")
    return a


def record_outcome(db: Session, org_id: str, actor: User, serial: int, app_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
    """After an interview: staff record what happened. Moving forward keeps the
    application approved and opens onboarding tasks; it never marks anyone as
    hired - only staff setting Started does that, after onboarding."""
    from app.services.volt import core, sessions as S
    prog = C.program_for_org(db, org_id)
    app = _app(db, org_id, serial, app_id)
    outcome = str(body.get("outcome") or "")
    if outcome not in OUTCOMES:
        _err(422, "Choose an outcome.", "bad_outcome")
    if app.status not in ("submitted", "approved"):
        _err(409, "Only an active (submitted or approved) application can get an interview outcome.", "bad_state")
    note = (str(body.get("note") or "").strip()[:2000]) or None
    db.add(VoltInterviewOutcome(organization_id=org_id, application_id=app.id, rep_serial=app.rep_serial,
                                outcome=outcome, note=note, recorded_by=actor.id))
    C.audit(db, org_id, actor, "application", app.id, "interview_outcome", new=outcome, reason=note)
    if outcome == "move_forward":
        if app.status == "submitted":
            core.set_status(db, prog, app, "approved", note, actor)
        S.set_schedule_stage(db, org_id, app, None, actor)
        tasks = [t for t in (body.get("tasks") or DEFAULT_ONBOARDING) if str(t).strip()][:20]
        for label in tasks:
            db.add(VoltOnboardingTask(organization_id=org_id, application_id=app.id, rep_serial=app.rep_serial,
                                      label=str(label).strip()[:200], created_by=actor.id))
        C.audit(db, org_id, actor, "application", app.id, "onboarding_opened", new=str(len(tasks)))
    elif outcome == "not_moving_forward" and bool(body.get("close_application")):
        core.set_status(db, prog, app, "withdrawn", note or "Not moving forward after interview", actor)
    return {"outcome": outcome}


def onboarding_task(db: Session, org_id: str, actor: User, serial: int, app_id: str, body: Dict[str, Any]) -> None:
    app = _app(db, org_id, serial, app_id)
    if body.get("add"):
        if app.status != "approved":
            _err(409, "Onboarding tasks are for approved applications.", "bad_state")
        label = str(body["add"]).strip()[:200]
        if not label:
            _err(422, "Name the task.", "bad_task")
        db.add(VoltOnboardingTask(organization_id=org_id, application_id=app.id, rep_serial=app.rep_serial,
                                  label=label, created_by=actor.id))
        C.audit(db, org_id, actor, "application", app.id, "onboarding_task_added", new=label)
        return
    t = db.query(VoltOnboardingTask).filter(VoltOnboardingTask.id == str(body.get("task_id") or ""),
                                            VoltOnboardingTask.application_id == app.id).first()
    if t is None:
        _err(404, "No such task.", "no_task")
    done = bool(body.get("done"))
    if bool(t.done_at) != done:
        t.done_at, t.done_by = (C.now(), actor.id) if done else (None, None)
        C.audit(db, org_id, actor, "application", app.id, "onboarding_task_" + ("done" if done else "reopened"),
                new=t.label)


def mark_started(db: Session, org_id: str, actor: User, serial: int, app_id: str, reason: Optional[str]) -> None:
    """Started = hired/active. Allowed only from approved with every
    onboarding task done (and at least one task on record)."""
    from app.services.volt import core
    app = _app(db, org_id, serial, app_id)
    tasks = db.query(VoltOnboardingTask).filter(VoltOnboardingTask.application_id == app.id).all()
    if app.status != "approved" or not tasks or not all(t.done_at for t in tasks):
        _err(409, "Mark someone Started only after the application is approved and every onboarding task is done.",
             "not_ready")
    core.set_status(db, C.program_for_org(db, org_id), app, "started", reason, actor)


# ── the person drawer ───────────────────────────────────────────────────────

def channels(row: Dict[str, Any]) -> Dict[str, Any]:
    """What staff can actually use to reach this person, and why not."""
    from app.services.volt import mail
    email_ok = bool(row["email"]) and not row["email_opt_out"]
    return {
        "email": {"available": email_ok,
                  "reason": None if email_ok else ("Opted out of recruiting email" if row["email"] else "No email on file"),
                  "via": "support@voltmarketing.live (Microsoft 365)"},
        "text": {"available": False,
                 "reason": "VOLT has no text-message sender set up, so texts can't be sent from here."},
        "call": {"available": bool(row["phone"]), "reason": None if row["phone"] else "No phone number on file",
                 "via": "Your phone's dialer"},
    }


def detail(db: Session, org_id: str, serial: int) -> Dict[str, Any]:
    from app.services.volt import core
    rep = _rep(db, org_id, serial)
    snap = Snapshot(db, org_id, include_test=True, include_archived=True)
    row = snap.person_row(rep)
    prog = snap.prog
    apps = []
    for a in snap.apps.get(rep.serial, []):
        p = snap.projects.get(a.project_id)
        st = snap.app_stage(rep, a)
        sessions = [{"session_id": s.id, "kind": s.kind, "starts_at": C.iso(s.starts_at), "status": s.status,
                     "booking": att.booking_status, "attendance": att.attendance}
                    for att, s in snap.attend.get(a.id, [])]
        o = snap.outcomes.get(a.id)
        tasks = snap.tasks.get(a.id, [])
        reqs = snap.requirements(rep, a)
        missing = core.missing_items(db, prog, rep, a) if a.status == "draft" else []
        readiness = [
            {"label": "Contact details (email and phone)", "done": bool(row["email"] and row["phone"])},
            {"label": "Application submitted", "done": a.status in ("submitted", "approved", "started")},
            {"label": "Required documents accepted",
             "done": all(r["state"] == "accepted" for r in reqs + snap.requirements(rep, None)) if reqs or snap.requirements(rep, None) else True},
            {"label": "Approved by staff", "done": a.status in ("approved", "started")},
            {"label": "Interview held", "done": any(x["attendance"] == "attended" and x["kind"] == "interview" for x in sessions)},
            {"label": "Interview outcome recorded", "done": o is not None},
            {"label": "Onboarding tasks done", "done": bool(tasks) and all(t.done_at for t in tasks)},
            {"label": "Started (set by staff)", "done": a.status == "started"},
        ]
        apps.append({"id": a.id, "ref": C.app_ref(a), "project_key": p.key if p else None,
                     "project": p.name if p else "Unknown project", "status": a.status,
                     "status_label": C.STATUS_LABELS.get(a.status, a.status), "stage": st, "stage_label": STAGE_LABEL[st],
                     "created_at": C.iso(a.created_at), "submitted_at": C.iso(a.submitted_at),
                     "approved_at": C.iso(a.approved_at), "started_at": C.iso(a.started_at),
                     "schedule_stage": a.schedule_stage, "return_reason": a.return_reason,
                     "referrer": snap.rep_name(a.referrer_serial), "documents": reqs, "unfinished": missing,
                     "sessions": sessions,
                     "outcome": {"outcome": o.outcome, "label": OUTCOMES[o.outcome], "note": o.note,
                                 "by": snap.user_name(o.recorded_by), "at": C.iso(o.recorded_at)} if o else None,
                     "onboarding": [{"id": t.id, "label": t.label, "done_at": C.iso(t.done_at),
                                     "done_by": snap.user_name(t.done_by)} for t in tasks],
                     "readiness": readiness,
                     "can_start": a.status == "approved" and bool(tasks) and all(t.done_at for t in tasks),
                     "staff_link": "/volt-ops/%s/applications/%s" % (org_id, a.id)})
    notes = [{"id": n.id, "body": n.body, "by": snap.user_name(n.author_user_id), "at": C.iso(n.created_at)}
             for n in db.query(VoltApplicantNote).filter(VoltApplicantNote.organization_id == org_id,
                                                         VoltApplicantNote.rep_serial == rep.serial)
             .order_by(VoltApplicantNote.created_at.desc()).limit(100).all()]
    convo = []
    for e in (db.query(VoltEmail).filter(VoltEmail.organization_id == org_id, VoltEmail.rep_serial == rep.serial,
                                         ~VoltEmail.kind.like("dev_%")).order_by(VoltEmail.created_at.desc()).limit(50).all()):
        convo.append({"kind": "email_out", "at": C.iso(e.sent_at or e.created_at), "subject": e.subject,
                      "state": e.state, "error": e.last_error})
    for m in (db.query(VoltSupportMessage).filter(VoltSupportMessage.organization_id == org_id,
                                                  VoltSupportMessage.rep_serial == rep.serial)
              .order_by(VoltSupportMessage.received_at.desc()).limit(50).all()):
        convo.append({"kind": "reply_in" if m.direction == "in" else "reply_out", "at": C.iso(m.received_at or m.created_at),
                      "subject": m.subject, "preview": (m.body_text or "")[:280], "message_kind": m.kind,
                      "handled": m.handled_at is not None})
    convo.sort(key=lambda x: x["at"] or "", reverse=True)
    camps = [{"campaign_id": c.id, "name": c.name, "purpose": c.purpose, "campaign_status": c.status,
              "state": r.state, "state_reason": r.state_reason}
             for r, c in (db.query(VoltCampaignRecipient, VoltCampaign)
                          .join(VoltCampaign, VoltCampaign.id == VoltCampaignRecipient.campaign_id)
                          .filter(VoltCampaign.organization_id == org_id, VoltCampaignRecipient.rep_serial == rep.serial)
                          .order_by(VoltCampaignRecipient.enrolled_at.desc()).all())]
    history = C_history(db, org_id, rep, [a["id"] for a in apps])
    return dict(row, applications=apps, notes=notes, conversation=convo[:80], campaigns=camps,
                channels=channels(row), history=history, city=rep.city, state=rep.state,
                profile_documents=snap.requirements(rep, None),
                next_actions=[{"key": k, "label": l} for k, l in NEXT_ACTIONS],
                staff=staff_options(db, org_id), outcomes=[{"key": k, "label": l} for k, l in OUTCOMES.items()])


def C_history(db: Session, org_id: str, rep: VoltRep, app_ids: Iterable[str]) -> List[Dict[str, Any]]:
    from app.models.volt_models import VoltAuditEvent
    ids = [str(rep.serial)] + list(app_ids)
    rows = (db.query(VoltAuditEvent).filter(VoltAuditEvent.organization_id == org_id, VoltAuditEvent.entity_id.in_(ids))
            .order_by(VoltAuditEvent.at.desc()).limit(60).all())
    names: Dict[str, Optional[str]] = {}
    out = []
    for e in rows:
        if e.actor_user_id and e.actor_user_id not in names:
            u = db.get(User, e.actor_user_id)
            names[e.actor_user_id] = (u.full_name or u.email) if u else None
        out.append({"at": C.iso(e.at), "action": e.action, "field": e.field, "old": e.old_value, "new": e.new_value,
                    "reason": e.reason, "by": names.get(e.actor_user_id) if e.actor_user_id else "System"})
    return out
