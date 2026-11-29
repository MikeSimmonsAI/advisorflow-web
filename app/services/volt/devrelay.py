"""VOLT development relay (Issue #571, 2026-11-09).

Two authorized people - Mike and his designated collaborator - can ask for a
VOLT Marketing change, watch it, approve it and ship it, with equal authority
and without a GitHub or Claude account.

HOW A REQUEST TRAVELS
---------------------
  1. A principal submits it: the VOLT Operations "Development" screen (signed
     in with their own EvoSys login), or a ChatGPT custom action holding that
     person's personal access key. Both land here as a VoltDevJob (DEV-n),
     with an idempotency key so a double submit is one job.
  2. The runner - .github/workflows/volt-dev.yml on GitHub Actions - asks
     /volt/dev/runner/next for work. It proves who it is with GitHub's own
     signed OIDC identity token (no shared secret anywhere): this repository,
     that exact workflow file on main. Each token is used once (jti).
  3. The runner leases the job, runs Claude on a fresh branch volt-dev/DEV-n,
     refuses anything that touches files outside VOLT, runs the VOLT tests and
     the frontend build, opens a PR, and reports every step back here. Only
     the run that holds the lease can move the job.
  4. Either principal approves the merge for the EXACT tested commit. The
     runner merges it only if the PR head is still that commit and the scope
     check still passes. Render deploys main.
  5. The runner confirms the deploy against what is actually running (the
     backend's /version, the frontend's build-info.json) - not a timer.
  6. Rollback is a revert job: same path, same checks.

WHO
---
A principal is an active login that is either the platform owner (god_admin)
or named in the deployment's VOLT_DEV_PRINCIPALS AND an active VOLT org admin
of this tenant. Nothing here grants access to any other workspace; the runner
cannot merge a change outside the VOLT file scope.
"""
from __future__ import annotations

import hashlib
import json
import base64
import os
import re
import secrets
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.models import User
from app.models.volt_models import VoltDevAttachment, VoltDevEvent, VoltDevJob, VoltDevNonce, VoltDevToken, VoltProgram
from app.services.volt import common as C

REPO = os.environ.get("VOLT_DEV_REPO", "MikeSimmonsAI/advisorflow-web")
WORKFLOW = ".github/workflows/volt-dev.yml"
AUDIENCE = "volt-dev-relay"
ISSUER = "https://token.actions.githubusercontent.com"
JWKS_URL = ISSUER + "/.well-known/jwks"
LEASE = timedelta(minutes=60)

# Files a relay change may touch. Anything else makes the job fail closed.
SCOPE = (
    re.compile(r"^app/services/volt/(?!dev(?:relay|dispatch|oauth)\.py\Z)"),
    re.compile(r"^app/routers/volt_(?:router|leads_router)\.py\Z"),
    # DEV-4 consumer leads: NEW volt_lead* tables only. Registered in app/models/registry.py so
    # deploy creates them; no Alembic (production does not run it - see app/migrate.py).
    re.compile(r"^app/models/volt_leads_models\.py\Z"),
    re.compile(r"^frontend/src/pages/volt/"),
    re.compile(r"^frontend/public/brands/volt/"),
    re.compile(r"^tests/test_volt[^/]*\.py\Z"),
    re.compile(r"^docs/volt/"),
)

STATUS_LABELS = {
    "queued": "Submitted", "claude_working": "Running - Claude working", "coding_completed": "Running - testing",
    "tests_failed": "Tests failed", "ready_to_test": "PR ready - tests passed", "merge_requested": "Approved - merging",
    "merged": "Merged - deploying", "deployed": "Deployed - verified running", "failed": "Failed",
    "canceled": "Canceled",
}


def display_status(job) -> str:
    """The truthful one-line state, including whether the runner was asked."""
    if job.status in ("queued", "merge_requested") and job.lease_run_id is None:
        base = STATUS_LABELS[job.status]
        if job.dispatch_state == "dispatched":
            return base + " - dispatched, waiting for the runner to start"
        if job.dispatch_state == "failed":
            return base + " - start request failed; it will be re-sent"
        if job.dispatch_state == "not_configured":
            return base + " - waiting for the scheduled check (instant start not set up)"
        return base
    return STATUS_LABELS.get(job.status, job.status)
def progress(job, events=None) -> Dict[str, Any]:
    """ONE plain-language reading of a job, computed here and shown by both the
    Development dashboard and ChatGPT, so they cannot disagree. Every claim is
    tied to recorded evidence (a 204 from GitHub, the runner's own report, a
    production check) - never to elapsed time."""
    st, ref = job.status, "DEV-%d" % job.number
    sha = (job.head_sha or "")[:12]
    waiting = st in ("queued", "merge_requested") and job.lease_run_id is None
    blocker, nxt = None, None
    if job.blocked_reason and waiting:
        stage = "Blocked"
        blocker = job.blocked_reason
        nxt = "Fix the cause, then use 'Send start request again'."
        summary = "%s is blocked: %s" % (ref, job.blocked_reason)
    elif st == "queued":
        if job.dispatch_state == "dispatched":
            stage, summary = "Dispatched", "%s is saved and GitHub accepted the start request; the runner has not picked it up yet." % ref
            nxt = "Wait for the runner (usually 1-2 minutes). It is re-sent automatically if nothing happens."
        elif job.dispatch_state == "failed":
            stage, summary = "Dispatched", "%s is saved, but the last start request failed (%s). It is re-sent automatically with backoff." % (ref, job.dispatch_error or "no detail")
            blocker = job.dispatch_error
            nxt = "Nothing to do unless it turns Blocked."
        elif job.dispatch_state == "not_configured":
            stage, summary = "Blocked", "%s is saved, but instant start is not configured on the backend." % ref
            blocker, nxt = "VOLT_DEV_GITHUB_TOKEN is not set.", "Set the backend token."
        else:
            stage, summary = "Submitted", "%s is saved; the start request is being sent." % ref
    elif st == "claude_working":
        stage, summary = "Running", "The runner claimed %s and Claude is writing the change." % ref
        nxt = "Wait for tests."
    elif st == "coding_completed":
        stage, summary = "Testing", "Claude finished %s; the VOLT tests and the frontend build are running." % ref
    elif st == "ready_to_test":
        stage = "Ready to review"
        summary = "%s is written, its tests and build passed, and PR #%s is open at tested commit %s." % (ref, job.pr_number, sha)
        nxt = "Review the change and tests, then approve release of commit %s - or retry/cancel." % sha
    elif st == "tests_failed":
        stage, summary = "Failed", "%s's tests or build failed at commit %s. Nothing was released." % (ref, sha)
        blocker, nxt = job.tests_summary or job.status_detail, "Retry (optionally with a clearer request) or cancel."
    elif st == "failed":
        stage, summary = "Failed", "%s failed: %s" % (ref, job.status_detail or "no detail")
        blocker, nxt = job.status_detail, "Retry or cancel."
    elif st == "merge_requested":
        if job.lease_run_id:
            stage, summary = "Approved", "Commit %s was approved; the runner is merging it." % (job.merge_approved_sha or "")[:12]
        else:
            stage = "Approved"
            summary = "Commit %s was approved for production; waiting for the runner to merge it (%s)." % (
                (job.merge_approved_sha or "")[:12], job.dispatch_state or "start request pending")
    elif st == "merged":
        stage = "Deploying"
        summary = "Merged as %s. Waiting until production is seen running it (%s)." % ((job.merge_sha or "")[:12], job.deploy_targets or "no service")
        nxt = "Nothing to do; checked automatically."
    elif st == "deployed":
        if not (job.deploy_targets or ""):
            stage = "No runtime deployment needed"
            summary = "%s is merged (%s). It changed only tests or documentation, so no running service had to change." % (ref, (job.merge_sha or "")[:12])
        else:
            stage = "Deployed and verified"
            summary = "%s is running in production: %s" % (ref, job.deploy_detail or "verified")
        nxt = "Roll back if something is wrong (a tested revert, same approval path)."
    elif st == "canceled":
        stage, summary = "Canceled", "%s was canceled. Nothing was released." % ref
    else:
        stage, summary = st, ref
    latest = job.updated_at or job.created_at
    if events:
        latest = max([latest] + [e.at for e in events if e.at])
    return {"stage": stage, "summary": summary, "blocker": blocker, "next_action": nxt,
            "latest_at": C.iso(latest), "release_ready": st == "ready_to_test" and bool(job.tests_passed),
            "tested_commit": job.head_sha, "runtime_deploy": (job.deploy_targets or "") if job.deploy_targets is not None else None}


TERMINAL = ("deployed", "failed", "canceled", "tests_failed")
# What the runner may report, from which states.
RUNNER_MOVES = {
    "claude_working": ("queued",),
    "coding_completed": ("claude_working",),
    "tests_failed": ("claude_working", "coding_completed"),
    "ready_to_test": ("coding_completed", "claude_working"),
    "failed": ("queued", "claude_working", "coding_completed", "merge_requested"),
    "merged": ("merge_requested",),
    "deployed": ("merged",),
}


def _err(status: int, msg: str, code: str):
    raise HTTPException(status_code=status, detail={"message": msg, "code": code})


# ── principals ──────────────────────────────────────────────────────────────

def named_principals() -> List[str]:
    return [e.strip().lower() for e in (os.environ.get("VOLT_DEV_PRINCIPALS") or "").split(",") if e.strip()]


def is_principal(db: Session, user: Optional[User], org_id: str) -> bool:
    if user is None or not getattr(user, "is_active", False):
        return False
    if user.role == "god_admin":
        return True
    if (user.email or "").lower() not in named_principals():
        return False
    from app.services.volt import access
    return access.actor_level(db, user, org_id) in ("owner", "admin")


def require_principal(db: Session, user: User, org_id: str) -> VoltProgram:
    prog = C.program_for_org(db, org_id)
    if not is_principal(db, user, org_id):
        _err(403, "VOLT development is limited to its two authorized people.", "not_principal")
    return prog


# ── personal access keys (ChatGPT action) ───────────────────────────────────

def _hash(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def create_token(db: Session, org_id: str, user: User, name: str) -> Dict[str, Any]:
    raw = "vdt_" + secrets.token_urlsafe(32)
    t = VoltDevToken(organization_id=org_id, user_id=user.id, name=(name or "ChatGPT").strip()[:80] or "ChatGPT",
                     prefix=raw[:10], token_hash=_hash(raw))
    db.add(t)
    db.flush()
    _audit_user(db, None, user, "token_created", detail="%s (%s…)" % (t.name, t.prefix))
    return {"id": t.id, "name": t.name, "prefix": t.prefix, "token": raw}


def token_user(db: Session, raw: str) -> tuple:
    """(user, org_id) for a valid, unrevoked key whose owner is still a principal."""
    if not raw or not (raw.startswith("vdt_") or raw.startswith("vdo_")):
        _err(401, "Sign in to VOLT development first (Connect ChatGPT), or use a personal access key.", "bad_token")
    t = db.query(VoltDevToken).filter(VoltDevToken.token_hash == _hash(raw)).first()
    if t is None or t.revoked_at is not None:
        _err(401, "This connection or key is not valid (it may have been revoked). Connect again.", "bad_token")
    if (t.kind or "key") == "oauth" and (t.expires_at is None or t.expires_at < C.now()):
        _err(401, "This sign-in expired. ChatGPT renews it automatically; if not, connect again.", "token_expired")
    user = db.get(User, t.user_id)
    if not is_principal(db, user, t.organization_id):
        _err(403, "This key's owner is no longer authorized for VOLT development.", "not_principal")
    t.last_used_at = C.now()
    return user, t.organization_id


def list_tokens(db: Session, org_id: str, user: User) -> List[Dict[str, Any]]:
    rows = (db.query(VoltDevToken).filter(VoltDevToken.organization_id == org_id, VoltDevToken.user_id == user.id)
            .order_by(VoltDevToken.created_at.desc()).all())
    return [{"id": t.id, "name": t.name, "prefix": t.prefix, "kind": t.kind or "key",
             "created_at": C.iso(t.created_at), "last_used_at": C.iso(t.last_used_at),
             "revoked": t.revoked_at is not None} for t in rows]


def revoke_token(db: Session, org_id: str, user: User, token_id: str) -> None:
    t = db.get(VoltDevToken, token_id)
    if t is None or t.organization_id != org_id or t.user_id != user.id:
        _err(404, "Key not found.", "not_found")
    if t.revoked_at is None:
        t.revoked_at = C.now()
        _audit_user(db, None, user, "token_revoked", detail=t.prefix)


# ── jobs ────────────────────────────────────────────────────────────────────

def _audit_user(db, job: Optional[VoltDevJob], user: Optional[User], action: str, status: Optional[str] = None,
                detail: Optional[str] = None, kind: str = "user") -> None:
    if job is None:
        return                                 # key events are recorded on the person's next job view
    db.add(VoltDevEvent(job_id=job.id, actor_user_id=user.id if user else None, actor_kind=kind,
                        action=action, status=status, detail=(detail or None) and str(detail)[:4000]))


def _set(db, job: VoltDevJob, status: str, detail: Optional[str], *, user=None, kind="user", action=None):
    job.status, job.status_detail = status, (detail or None) and str(detail)[:4000]
    _audit_user(db, job, user, action or ("status:" + status), status=status, detail=detail, kind=kind)


def _next_number(db, org_id: str) -> int:
    return (db.query(func.max(VoltDevJob.number)).filter(VoltDevJob.organization_id == org_id).scalar() or 0) + 1


CAMPAIGNS = {
    "consumer_leads": {"name": "Consumer Leads", "files": [
        "app/services/volt/leads.py", "app/routers/volt_leads_router.py", "app/models/volt_leads_models.py",
        "app/services/volt/lead_sources.py", "frontend/src/pages/volt/ConsumerLeadsWorkspace.jsx",
        "frontend/src/pages/volt/VoltLeads.jsx", "tests/test_volt_leads.py",
        "tests/test_volt_consumer_leads_workspace.py", "docs/volt/leads-rollout.md",
        "docs/volt/design/volt_leads_v3.html", "docs/volt/design/volt_leads_backend_demo.html"]},
}


def submit(db: Session, org_id: str, user: User, body: Dict[str, Any], via: str = "console") -> tuple:
    title = str(body.get("title") or "").strip()
    request = str(body.get("request") or "").strip()
    if not title or len(title) > 140:
        _err(422, "Give the change a short title (up to 140 characters).", "bad_title")
    if len(request) < 10 or len(request) > 8000:
        _err(422, "Describe the change in 10 to 8000 characters.", "bad_request")
    key = str(body.get("idempotency_key") or "").strip()[:80] or None
    campaign = CAMPAIGNS.get(str(body.get("campaign") or ""))
    if campaign:
        # Requests from a campaign's own Development button carry its identity
        # and the code to start from, so Claude never has to guess the context.
        from zoneinfo import ZoneInfo
        from datetime import timezone as _tz
        now = C.now().replace(tzinfo=_tz.utc)
        request = ("[Campaign: %s - part of VOLT Marketing, separate from recruiting and from HIP]\n"
                   "[Requested by %s <%s> at %s (%s)]\n[Request id: %s]\n"
                   "[Start from: %s]\n\n%s" % (
                       campaign["name"], user.full_name or user.email, user.email,
                       now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                       now.astimezone(ZoneInfo("America/Chicago")).strftime("%b %-d, %Y %-I:%M %p %Z"),
                       key or "-", ", ".join(campaign["files"]), request))[:8000]
        if not title.lower().startswith(campaign["name"].lower()):
            title = ("%s: %s" % (campaign["name"], title))[:140]
    if key:
        found = (db.query(VoltDevJob).filter(VoltDevJob.organization_id == org_id, VoltDevJob.requested_by == user.id,
                                             VoltDevJob.idempotency_key == key).first())
        if found is not None:
            return found, False                 # the same submission again: one job
    job = VoltDevJob(organization_id=org_id, number=_next_number(db, org_id), kind="change", title=title,
                     request=request, requested_by=user.id, via=via, idempotency_key=key, status="queued")
    db.add(job)
    db.flush()
    _audit_user(db, job, user, "submitted", status="queued", detail="via %s" % via)
    return job, True


# ── files attached to a request ─────────────────────────────────────────────
# Photos, logos, screenshots and documents the requester wants Claude to use.
# Checked by content (not just the name): an "image" must really be one.
ATTACH_MAX_FILE = 8 * 1024 * 1024
ATTACH_MAX_FILES = 10
ATTACH_MAX_TOTAL = 40 * 1024 * 1024
_SNIFF = (
    (b"\x89PNG\r\n\x1a\n", "image/png", ".png"),
    (b"\xff\xd8\xff", "image/jpeg", ".jpg"),
    (b"GIF87a", "image/gif", ".gif"), (b"GIF89a", "image/gif", ".gif"),
    (b"%PDF-", "application/pdf", ".pdf"),
)
_TEXT_EXT = {".txt": "text/plain", ".md": "text/markdown", ".csv": "text/csv"}


def _kind_of(filename: str, data: bytes) -> tuple:
    for magic, ctype, ext in _SNIFF:
        if data.startswith(magic):
            return ctype, ext
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp", ".webp"
    ext = os.path.splitext(filename or "")[1].lower()
    if ext in _TEXT_EXT:
        try:
            data.decode("utf-8")
            return _TEXT_EXT[ext], ext
        except UnicodeDecodeError:
            pass
    _err(415, "%s isn't a supported file. Attach PNG, JPG, GIF or WebP images, PDFs, or .txt/.md/.csv text."
         % (filename or "That file"), "bad_file_type")


def _safe_name(filename: str, ext: str) -> str:
    base = os.path.splitext(os.path.basename((filename or "").replace("\\", "/")))[0]
    base = re.sub(r"[^A-Za-z0-9._-]+", "-", base).strip("-._").lower()[:60] or "file"
    return base + ext


def attachments(db: Session, job: VoltDevJob) -> List[VoltDevAttachment]:
    return (db.query(VoltDevAttachment).filter(VoltDevAttachment.job_id == job.id)
            .order_by(VoltDevAttachment.created_at.asc()).all())


def attachment_dict(a: VoltDevAttachment) -> Dict[str, Any]:
    return {"id": a.id, "filename": a.filename, "content_type": a.content_type, "size": a.size,
            "sha256": a.sha256, "created_at": C.iso(a.created_at)}


def add_attachment(db: Session, job: VoltDevJob, user: Optional[User], filename: str, data: bytes) -> VoltDevAttachment:
    if job.kind != "change" or job.lease_run_id or job.status not in ("queued", "failed", "tests_failed", "canceled"):
        _err(409, "Files can be added while a request is waiting, failed or canceled - not while Claude is "
                  "working on it or after it is ready for review.", "attach_closed")
    if not data:
        _err(422, "%s is empty." % (filename or "That file"), "empty_file")
    if len(data) > ATTACH_MAX_FILE:
        _err(413, "%s is larger than 8 MB." % (filename or "That file"), "file_too_large")
    ctype, ext = _kind_of(filename, data)
    have = attachments(db, job)
    if len(have) >= ATTACH_MAX_FILES:
        _err(413, "A request can have up to %d files." % ATTACH_MAX_FILES, "too_many_files")
    if sum(a.size for a in have) + len(data) > ATTACH_MAX_TOTAL:
        _err(413, "A request's files can total up to 40 MB.", "files_too_large")
    name, n = _safe_name(filename, ext), 2
    taken = {a.filename for a in have}
    stem = name[: -len(ext)]
    while name in taken:
        name, n = "%s-%d%s" % (stem, n, ext), n + 1
    a = VoltDevAttachment(job_id=job.id, organization_id=job.organization_id, filename=name, content_type=ctype,
                          size=len(data), sha256=hashlib.sha256(data).hexdigest(), data=data,
                          uploaded_by=getattr(user, "id", None))
    db.add(a)
    db.flush()
    _audit_user(db, job, user, "file_attached", status=job.status, detail="%s (%s, %d KB)" % (name, ctype, (len(data) + 1023) // 1024))
    return a


def check_batch(db: Session, job: VoltDevJob, blobs: List[tuple]) -> None:
    """Refuse a whole upload up front if it would break a limit, so a batch
    is never half-saved."""
    have = attachments(db, job)
    if len(have) + len(blobs) > ATTACH_MAX_FILES:
        _err(413, "A request can have up to %d files (it has %d)." % (ATTACH_MAX_FILES, len(have)), "too_many_files")
    if sum(a.size for a in have) + sum(len(d) for _, d in blobs) > ATTACH_MAX_TOTAL:
        _err(413, "A request's files can total up to 40 MB.", "files_too_large")
    for name, data in blobs:
        if len(data) > ATTACH_MAX_FILE:
            _err(413, "%s is larger than 8 MB." % (name or "That file"), "file_too_large")
        _kind_of(name, data)


def remove_attachment(db: Session, job: VoltDevJob, user: User, attachment_id: str) -> None:
    if job.lease_run_id or job.status not in ("queued", "failed", "tests_failed", "canceled"):
        _err(409, "Files can't be removed while Claude is working on the request.", "attach_closed")
    a = db.query(VoltDevAttachment).filter(VoltDevAttachment.id == attachment_id,
                                           VoltDevAttachment.job_id == job.id).first()
    if a is None:
        _err(404, "No such file on this request.", "no_file")
    _audit_user(db, job, user, "file_removed", status=job.status, detail=a.filename)
    db.delete(a)


def by_ref(db: Session, org_id: str, ref: str) -> VoltDevJob:
    ref = str(ref or "").strip().upper().replace("DEV-", "")
    q = db.query(VoltDevJob).filter(VoltDevJob.organization_id == org_id)
    job = q.filter(VoltDevJob.number == int(ref)).first() if ref.isdigit() else q.filter(VoltDevJob.id == ref.lower()).first()
    if job is None:
        _err(404, "Development job not found.", "not_found")
    return job


def retry(db: Session, job: VoltDevJob, user: User) -> VoltDevJob:
    if job.status not in ("failed", "tests_failed", "canceled"):
        _err(409, "Only a failed or canceled job can be retried.", "not_retryable")
    job.attempt += 1
    job.lease_run_id = job.lease_expires_at = None
    job.tests_passed = job.tests_summary = None
    job.pr_number = job.pr_url = job.head_sha = job.branch = job.preview_url = None
    job.merge_requested_by = job.merge_requested_at = job.merge_approved_sha = None
    job.blocked_reason, job.dispatch_count = None, 0
    _set(db, job, "queued", "Retry #%d" % job.attempt, user=user, action="retry")
    return job


# ── automatic retry of failed attempts (2026-11-29) ─────────────────────────
# A failed attempt is queued again by itself - no one has to press Retry - up
# to VOLT_DEV_AUTO_RETRY_MAX attempts in all (default 3). The next attempt is
# told why the last one failed. Failures a new attempt can't fix stop and wait
# for a person: Claude asked questions, the Claude login is refused, Claude
# changed nothing, a merge was refused after approval, or a rollback failed.
NO_AUTO_RETRY = (
    ("Implementation blocked", "Claude needs answers to its questions"),
    ("Anthropic refused", "the Claude login for the pipeline was refused"),
    ("Claude finished without changing any files", "Claude changed nothing; the request needs more detail"),
)


def auto_retry_max() -> int:
    try:
        return max(1, int(os.environ.get("VOLT_DEV_AUTO_RETRY_MAX") or 3))
    except ValueError:
        return 3


def auto_retry_skip(job: VoltDevJob) -> Optional[str]:
    """Why this failed job is NOT retried automatically (None = retry it)."""
    if job.status not in ("failed", "tests_failed"):
        return "not failed"
    if job.kind == "revert":
        return "a rollback that fails needs a person"
    if job.merge_approved_sha:
        return "the merge of an approved commit failed"
    if job.blocked_reason:
        return "blocked"
    if job.attempt >= auto_retry_max():
        return "already tried %d times" % job.attempt
    detail = job.status_detail or ""
    for prefix, why in NO_AUTO_RETRY:
        if prefix in detail:
            return why
    return None


MERGE_RETRY_MAX = 3
_MERGE_FINAL = ("changed after approval", "outside VOLT scope", " is closed", " is merged", "Split the pull request")


def merge_retry(db: Session, job: VoltDevJob) -> bool:
    """An approved, tested commit whose merge failed for a passing reason (a
    required check still finishing, a GitHub error) goes back to waiting for
    the merge - the SAME commit, same approval; nothing is re-coded. The
    runner re-checks that the PR still points at exactly that commit."""
    detail = job.status_detail or ""
    if (job.status != "failed" or job.kind == "revert" or not job.merge_approved_sha or not job.pr_number
            or job.head_sha != job.merge_approved_sha or not detail.startswith("Merge refused")
            or any(x in detail for x in _MERGE_FINAL)):
        return False
    tries = (db.query(VoltDevEvent).filter(VoltDevEvent.job_id == job.id, VoltDevEvent.action == "merge_retry",
                                           VoltDevEvent.detail.like("%%%s%%" % job.merge_approved_sha[:7])).count())
    if tries >= MERGE_RETRY_MAX:
        return False
    job.lease_run_id = job.lease_expires_at = None
    job.blocked_reason, job.dispatch_count = None, 0
    _set(db, job, "merge_requested", "Merging the approved commit %s again automatically (try %d of %d) after: %s"
         % (job.merge_approved_sha[:7], tries + 2, MERGE_RETRY_MAX + 1, detail[:300]), kind="system",
         action="merge_retry")
    return True


def auto_retry(db: Session, job: VoltDevJob) -> bool:
    """Queue the next attempt of a failed job by itself. Returns True if queued."""
    if job.merge_approved_sha and merge_retry(db, job):
        return True
    why_not = auto_retry_skip(job)
    if why_not is not None:
        if job.status in ("failed", "tests_failed"):
            _audit_user(db, job, None, "auto_retry_skipped", status=job.status,
                        detail="Not retried automatically: %s. Press Retry after a change." % why_not, kind="system")
        return False
    failure = job.status_detail or STATUS_LABELS.get(job.status, job.status)
    if job.status == "tests_failed" and job.tests_summary:
        failure = "%s Tests: %s" % (failure, job.tests_summary)
    _audit_user(db, job, None, "attempt_failed", status=job.status,
                detail="Attempt %d failed: %s" % (job.attempt, failure[:3500]), kind="system")
    job.attempt += 1
    job.lease_run_id = job.lease_expires_at = None
    job.tests_passed = job.tests_summary = None
    job.pr_number = job.pr_url = job.head_sha = job.branch = job.preview_url = None
    job.merge_requested_by = job.merge_requested_at = job.merge_approved_sha = None
    job.blocked_reason, job.dispatch_count = None, 0
    _set(db, job, "queued", "Retrying automatically (attempt %d of %d) after: %s"
         % (job.attempt, auto_retry_max(), failure[:300]), kind="system", action="auto_retry")
    return True


def previous_failure(db: Session, job: VoltDevJob) -> Optional[str]:
    if job.attempt <= 1:
        return None
    e = (db.query(VoltDevEvent).filter(VoltDevEvent.job_id == job.id, VoltDevEvent.action == "attempt_failed")
         .order_by(VoltDevEvent.at.desc()).first())
    return e.detail if e else None


def cancel(db: Session, job: VoltDevJob, user: User) -> VoltDevJob:
    if job.status not in ("queued", "ready_to_test", "tests_failed"):
        _err(409, "Only a queued or not-yet-merged job can be canceled.", "not_cancelable")
    job.lease_run_id = job.lease_expires_at = None
    _set(db, job, "canceled", "Canceled", user=user, action="cancel")
    return job


def _sha_matches(full: Optional[str], given: str) -> bool:
    g = (given or "").strip().lower()
    return bool(full) and len(g) >= 7 and re.fullmatch(r"[0-9a-f]{7,40}", g) is not None and full.lower().startswith(g)


def approve_merge(db: Session, job: VoltDevJob, user: User, expected_sha: Optional[str] = None) -> VoltDevJob:
    """Approve shipping THIS tested commit. The runner merges it only if the PR
    still points at exactly this commit. `expected_sha` (required from ChatGPT)
    is the commit the person reviewed; anything else is refused."""
    if expected_sha is not None and not _sha_matches(job.merge_approved_sha if job.status == "merge_requested"
                                                     else job.head_sha, expected_sha):
        _err(409, "DEV-%d's tested commit is %s, not %s. Review the current result before approving."
             % (job.number, (job.head_sha or "none")[:12], str(expected_sha)[:12]), "commit_mismatch")
    if job.status == "merge_requested":
        return job
    if job.status != "ready_to_test" or not job.tests_passed or not job.head_sha or not job.pr_number:
        _err(409, "Only a job whose tests passed and whose PR is open can be merged.", "not_ready")
    job.merge_requested_by, job.merge_requested_at, job.merge_approved_sha = user.id, C.now(), job.head_sha
    _set(db, job, "merge_requested", "Approved for production at %s" % job.head_sha[:7], user=user,
         action="approve_merge")
    return job


def approve_by_policy(db: Session, job: VoltDevJob, checks: List[str]) -> VoltDevJob:
    """The automatic release policy (devdispatch.auto_release_check) approved
    THIS tested commit. Same pinned-commit merge as a person's approval; the
    event names the policy and every check it passed."""
    if job.status != "ready_to_test" or not job.tests_passed or not job.head_sha or not job.pr_number:
        return job
    # merge_requested_by is a users.id foreign key: the policy is not a person,
    # so it stays empty and the auto_release event names the policy.
    job.merge_requested_by, job.merge_requested_at, job.merge_approved_sha = None, C.now(), job.head_sha
    _set(db, job, "merge_requested", "Released automatically under the low-risk policy at %s. Checks: %s"
         % (job.head_sha[:7], "; ".join(checks)), kind="system", action="auto_release")
    return job


def request_revert(db: Session, org_id: str, job: VoltDevJob, user: User) -> VoltDevJob:
    if job.status not in ("merged", "deployed") or not job.merge_sha:
        _err(409, "Only a merged change can be rolled back.", "not_revertable")
    existing = (db.query(VoltDevJob).filter(VoltDevJob.revert_of == job.id,
                                            VoltDevJob.status.notin_(("failed", "canceled"))).first())
    if existing is not None:
        return existing
    rj = VoltDevJob(organization_id=org_id, number=_next_number(db, org_id), kind="revert",
                    title="Roll back DEV-%d: %s" % (job.number, job.title)[:140],
                    request="Revert merge commit %s (DEV-%d)." % (job.merge_sha, job.number),
                    requested_by=user.id, via="console", status="queued", revert_of=job.id)
    db.add(rj)
    db.flush()
    _audit_user(db, rj, user, "rollback_requested", status="queued", detail="of DEV-%d" % job.number)
    return rj


def job_dict(db: Session, job: VoltDevJob, events: bool = False) -> Dict[str, Any]:
    who = db.get(User, job.requested_by) if job.requested_by else None
    appr = db.get(User, job.merge_requested_by) if job.merge_requested_by else None
    by_policy = (appr is None and job.merge_approved_sha is not None and db.query(VoltDevEvent.id).filter(
        VoltDevEvent.job_id == job.id, VoltDevEvent.action == "auto_release").first() is not None)
    out = {"id": job.id, "ref": "DEV-%d" % job.number, "number": job.number, "kind": job.kind, "title": job.title,
           "request": job.request, "status": job.status, "status_label": display_status(job),
           "dispatch": {"state": job.dispatch_state, "purpose": job.dispatch_purpose,
                        "at": C.iso(job.dispatched_at), "error": job.dispatch_error, "count": job.dispatch_count or 0},
           "status_detail": job.status_detail, "attempt": job.attempt, "via": job.via,
           "requested_by": (who.full_name or who.email) if who else None,
           "created_at": C.iso(job.created_at), "updated_at": C.iso(job.updated_at),
           "branch": job.branch, "pr_number": job.pr_number, "pr_url": job.pr_url, "head_sha": job.head_sha,
           "tests_passed": job.tests_passed, "tests_summary": job.tests_summary,
           "changed_files": json.loads(job.changed_files) if job.changed_files else [],
           "preview_url": job.preview_url, "run_url": job.run_url,
           "merge_approved_by": (appr.full_name or appr.email) if appr else ("Automatic release policy" if by_policy else None),
           "merge_requested_at": C.iso(job.merge_requested_at), "merge_sha": job.merge_sha,
           "merged_at": C.iso(job.merged_at), "deploy_targets": job.deploy_targets,
           "deployed_at": C.iso(job.deployed_at), "deploy_detail": job.deploy_detail,
           "revert_of": job.revert_of,
           "can": {"approve_merge": job.status == "ready_to_test" and bool(job.tests_passed),
                   "retry": job.status in ("failed", "tests_failed", "canceled"),
                   "cancel": job.status in ("queued", "ready_to_test", "tests_failed"),
                   "rollback": job.status in ("merged", "deployed") and bool(job.merge_sha),
                   "resend": job.status in ("queued", "merge_requested") and job.lease_run_id is None}}
    rows = None
    if events:
        names = {}
        rows = db.query(VoltDevEvent).filter(VoltDevEvent.job_id == job.id).order_by(VoltDevEvent.at.asc()).all()
        for e in rows:
            if e.actor_user_id and e.actor_user_id not in names:
                u = db.get(User, e.actor_user_id)
                names[e.actor_user_id] = (u.full_name or u.email) if u else "Someone"
        out["events"] = [{"at": C.iso(e.at), "action": e.action, "status": e.status, "detail": e.detail,
                          "actor": names.get(e.actor_user_id) if e.actor_kind == "user" else
                          ("GitHub runner" if e.actor_kind == "runner" else "System")} for e in rows]
    out["progress"] = progress(job, rows)
    out["blocked_reason"] = job.blocked_reason
    out["attachments"] = [attachment_dict(a) for a in attachments(db, job)]
    out["can"]["attach"] = (job.kind == "change" and not job.lease_run_id
                            and job.status in ("queued", "failed", "tests_failed", "canceled"))
    return out


def list_jobs(db: Session, org_id: str, limit: int = 50) -> List[Dict[str, Any]]:
    rows = (db.query(VoltDevJob).filter(VoltDevJob.organization_id == org_id)
            .order_by(VoltDevJob.number.desc()).limit(max(1, min(limit, 200))).all())
    return [job_dict(db, j) for j in rows]


# ── the runner (GitHub Actions) ─────────────────────────────────────────────

_JWKS = None


def verify_runner(db: Session, bearer: str) -> Dict[str, Any]:
    """Verify a GitHub Actions OIDC token: signed by GitHub, for this audience,
    from this repository's volt-dev workflow on main, never seen before."""
    import jwt
    global _JWKS
    if not bearer:
        _err(401, "Runner identity token required.", "runner_auth")
    try:
        if _JWKS is None:
            _JWKS = jwt.PyJWKClient(JWKS_URL, cache_keys=True, lifespan=3600)
        key = _JWKS.get_signing_key_from_jwt(bearer).key
        claims = jwt.decode(bearer, key, algorithms=["RS256"], audience=AUDIENCE, issuer=ISSUER,
                            options={"require": ["exp", "iat", "jti", "repository", "job_workflow_ref"]})
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001 - any verification failure is a refusal
        _err(401, "Runner identity could not be verified (%s)." % type(e).__name__, "runner_auth")
    return check_claims(db, claims)


def check_claims(db: Session, claims: Dict[str, Any]) -> Dict[str, Any]:
    want_wf = "%s/%s@refs/heads/main" % (REPO, WORKFLOW)
    if claims.get("repository") != REPO or claims.get("job_workflow_ref") != want_wf \
            or claims.get("ref") != "refs/heads/main" \
            or claims.get("event_name") not in ("schedule", "workflow_dispatch"):
        _err(403, "This runner is not the VOLT development workflow on main.", "runner_scope")
    jti = str(claims.get("jti") or "")
    if not jti or db.get(VoltDevNonce, jti) is not None:
        _err(409, "This runner token was already used.", "runner_replay")
    db.add(VoltDevNonce(jti=jti))
    db.query(VoltDevNonce).filter(VoltDevNonce.used_at < datetime.utcnow() - timedelta(days=2)).delete(
        synchronize_session=False)
    db.flush()
    return claims


def _expire_leases(db: Session) -> list:
    """A run that stopped reporting (crashed, timed out, cancelled) loses its
    job: claimed work fails with the reason; an approved merge goes back to
    waiting so it is merged by the next run."""
    now = C.now()
    out = []
    for j in (db.query(VoltDevJob).filter(VoltDevJob.status.in_(("claude_working", "coding_completed", "merge_requested")),
                                          VoltDevJob.lease_run_id.isnot(None),
                                          VoltDevJob.lease_expires_at < now).all()):
        j.lease_run_id = j.lease_expires_at = None
        if j.status == "merge_requested":
            _audit_user(db, j, None, "lease_expired", status=j.status,
                        detail="The merging run stopped; the approved commit waits for the next run.", kind="system")
            continue
        _set(db, j, "failed", "The runner stopped before finishing (lease expired: no report for 60 minutes). Retry to run it again.",
             kind="system", action="lease_expired")
        if not auto_retry(db, j):
            out.append(j)
    return out


CLAUDE_MISSING = ("Claude cannot run: the repository has no Claude credential in its GitHub Actions secrets "
                  "(CLAUDE_CODE_OAUTH_TOKEN or ANTHROPIC_API_KEY). Add one, then 'Send start request again'.")


def record_runner(db: Session, claims: Dict[str, Any], body: Optional[Dict[str, Any]]) -> Optional[bool]:
    """Remember what the runner told us. Returns claude_credentials (None = not reported)."""
    from app.models.volt_models import VoltDevRunnerSeen
    row = db.get(VoltDevRunnerSeen, "runner")
    if row is None:
        row = VoltDevRunnerSeen(id="runner")
        db.add(row)
    body = body or {}
    creds = body.get("claude_credentials")
    creds = None if creds is None else (str(creds).lower() in ("1", "true", "yes"))
    row.last_seen_at, row.run_id = C.now(), str(claims.get("run_id") or "")[:40]
    row.event = str(claims.get("event_name") or "")[:40]
    row.reason = str(body.get("reason") or "")[:200] or None
    row.claude_credentials = creds
    return creds


def runner_next(db: Session, claims: Dict[str, Any], body: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Hand the runner ONE thing to do: merges first, then the oldest queued
    job (VOLT tenants only). Plus the merged jobs awaiting deploy proof."""
    _expire_leases(db)
    db.flush()                       # an automatically retried job is visible to the pick below
    creds = record_runner(db, claims, body)
    run_id = str(claims.get("run_id") or "")
    run_url = "https://github.com/%s/actions/runs/%s" % (REPO, run_id) if run_id else None
    deploy_watch = [{"id": j.id, "ref": "DEV-%d" % j.number, "merge_sha": j.merge_sha,
                     "targets": j.deploy_targets or ""}
                    for j in db.query(VoltDevJob).filter(VoltDevJob.status == "merged").all()]
    def _more(exclude):
        return (db.query(VoltDevJob).filter(VoltDevJob.status.in_(("queued", "merge_requested")),
                                            VoltDevJob.blocked_reason.is_(None),
                                            VoltDevJob.lease_run_id.is_(None), VoltDevJob.id != exclude).count())
    m = (db.query(VoltDevJob).filter(VoltDevJob.status == "merge_requested", VoltDevJob.lease_run_id.is_(None),
                                     VoltDevJob.blocked_reason.is_(None))
         .order_by(VoltDevJob.merge_requested_at.asc()).first())
    if m is not None:
        m.lease_run_id, m.lease_expires_at = run_id, C.now() + LEASE
        _audit_user(db, m, None, "runner_merging", status=m.status, detail=run_url, kind="runner")
        return {"action": "merge", "job": _runner_job(m), "deploy_watch": deploy_watch, "more": _more(m.id)}
    q = (db.query(VoltDevJob).filter(VoltDevJob.status == "queued", VoltDevJob.blocked_reason.is_(None))
         .order_by(VoltDevJob.created_at.asc()).with_for_update(skip_locked=True).first())
    if q is not None and q.kind != "revert" and creds is False:
        # Never pretend: a run without a Claude credential cannot write code.
        q.blocked_reason = CLAUDE_MISSING
        _audit_user(db, q, None, "blocked", status=q.status, detail=CLAUDE_MISSING, kind="runner")
        return {"action": "none", "deploy_watch": deploy_watch, "more": 0, "blocked": q.id}
    if q is not None:
        q.lease_run_id, q.lease_expires_at, q.run_url = run_id, C.now() + LEASE, run_url
        q.branch = "volt-dev/dev-%d-a%d" % (q.number, q.attempt)
        if q.kind == "revert":
            orig = db.get(VoltDevJob, q.revert_of)
            payload = dict(_runner_job(q), revert_sha=orig.merge_sha if orig else None)
            _set(db, q, "claude_working", "Preparing the rollback", kind="runner", action="runner_claimed")
            return {"action": "revert", "job": payload, "deploy_watch": deploy_watch, "more": _more(q.id)}
        _set(db, q, "claude_working", "The runner started; Claude is working on it", kind="runner",
             action="runner_claimed")
        payload = dict(_runner_job(q), previous_failure=previous_failure(db, q), attachments=[
            dict(attachment_dict(a), data_b64=base64.b64encode(a.data).decode("ascii")) for a in attachments(db, q)])
        return {"action": "code", "job": payload, "deploy_watch": deploy_watch, "more": _more(q.id)}
    return {"action": "none", "deploy_watch": deploy_watch, "more": 0}


def _runner_job(j: VoltDevJob) -> Dict[str, Any]:
    return {"id": j.id, "ref": "DEV-%d" % j.number, "kind": j.kind, "title": j.title, "request": j.request,
            "branch": j.branch, "pr_number": j.pr_number, "approved_sha": j.merge_approved_sha,
            "attempt": j.attempt}


def in_scope(paths: List[str]) -> List[str]:
    """The paths that are NOT allowed (empty list = in scope)."""
    return [p for p in paths if not any(rx.match(p) for rx in SCOPE)]


def deploy_targets(paths: List[str]) -> str:
    t = []
    if any(p.startswith(("app/", "requirements")) for p in paths):
        t.append("backend")
    if any(p.startswith("frontend/") and not p.startswith("frontend/dist/") for p in paths):
        t.append("frontend")
    return ",".join(t)


def runner_report(db: Session, claims: Dict[str, Any], job_id: str, body: Dict[str, Any]) -> tuple:
    """Apply one progress report. Returns (job, new_status_or_None)."""
    job = db.get(VoltDevJob, job_id)
    if job is None:
        _err(404, "Job not found.", "not_found")
    run_id = str(claims.get("run_id") or "")
    status = str(body.get("status") or "")
    if job.status == status:
        return job, None                           # a repeated report is a no-op
    if status == "deployed":
        if job.status != "merged":
            return job, None                       # already recorded: a repeat is a no-op
    elif job.lease_run_id != run_id:
        _err(409, "This run does not hold the job.", "not_leaseholder")
    if status not in RUNNER_MOVES:
        _err(422, "Unknown status.", "bad_status")
    if job.status == status:
        return job, None                           # duplicate report
    if job.status not in RUNNER_MOVES[status]:
        _err(409, "Can't move %s from %s to %s." % ("DEV-%d" % job.number, job.status, status), "bad_transition")
    files = body.get("changed_files")
    if isinstance(files, list):
        files = [str(f) for f in files][:500]
        job.changed_files = json.dumps(files)
        bad = in_scope(files)
        if bad and status not in ("failed", "tests_failed"):
            _err(409, "Changes outside VOLT scope: %s" % ", ".join(bad[:5]), "out_of_scope")
        job.deploy_targets = deploy_targets(files)
    for k in ("branch", "pr_url", "head_sha", "preview_url", "tests_summary", "merge_sha"):
        if body.get(k):
            setattr(job, k, str(body[k])[:4000])
    if body.get("pr_number"):
        job.pr_number = int(body["pr_number"])
    if "tests_passed" in body:
        job.tests_passed = bool(body["tests_passed"])
    if status == "ready_to_test" and not (job.tests_passed and job.pr_number and job.head_sha):
        _err(409, "Ready to test needs passing tests, a PR and its commit.", "not_ready")
    if status == "merged":
        if not job.merge_sha or body.get("merged_head_sha") != job.merge_approved_sha:
            _err(409, "Merged commit does not match the approved commit.", "sha_mismatch")
        job.merged_at = C.now()
        if not job.deploy_targets:
            pass
    if status == "deployed":
        job.deployed_at = C.now()
        job.deploy_detail = str(body.get("deploy_detail") or "")[:1000] or None
    if status in ("ready_to_test", "tests_failed", "failed", "merged", "deployed"):
        job.lease_run_id = job.lease_expires_at = None
    _set(db, job, status, body.get("detail") or STATUS_LABELS.get(status), kind="runner",
         action="runner:" + status)
    if status == "merged" and not job.deploy_targets:
        job.deployed_at = C.now()
        job.deploy_detail = "No running service changed (tests/docs only)."
        _set(db, job, "deployed", job.deploy_detail, kind="system", action="no_deploy_needed")
        status = "deployed"
    return job, status


# ── notifications ───────────────────────────────────────────────────────────

NOTIFY = {"ready_to_test": "is ready to review", "tests_failed": "failed its tests", "failed": "failed",
          "blocked": "is blocked and needs attention",
          "merged": "was merged and is deploying", "deployed": "is finished"}


def notify_list() -> List[str]:
    raw = os.environ.get("VOLT_DEV_NOTIFY") or ""
    return [e.strip() for e in raw.split(",") if e.strip()]


def _central(dt) -> str:
    if dt is None:
        return "—"
    from datetime import timezone
    from zoneinfo import ZoneInfo
    d = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return d.astimezone(ZoneInfo("America/Chicago")).strftime("%b %-d, %Y, %-I:%M %p %Z")


def consumer_leads_details(db: Session, job: VoltDevJob, status: str) -> List[str]:
    """The facts a Consumer Leads operator needs in the email itself: where
    to look, what exactly shipped, how it was tested, and what is still off."""
    from app.services.volt import mail
    from app.models.volt_leads_models import VoltLeadSettings
    cfg = db.get(VoltLeadSettings, job.organization_id)
    app_base = "https://app.evosyspro.live/consumer-leads/%s" % job.organization_id
    rows = [("Project", "Consumer Leads (VOLT Marketing)"),
            ("What changed", job.title or ""),
            ("Public website", "https://voltmarketing.live/volt/check-coverage"),
            ("Preview (signed in, test data only)", app_base + "/preview"),
            ("Back office", app_base),
            ("Pull request", job.pr_url or "—"),
            ("Tested commit", (job.head_sha or "—")[:12]),
            ("Tests", job.tests_summary or ("passed" if job.tests_passed else "—"))]
    if status == "deployed":
        rows += [("Deployed commit", (job.merge_sha or "—")[:12]),
                 ("Verified running", job.deploy_detail or "—"),
                 ("Completed", _central(job.deployed_at))]
    rows.append(("Still restricted", "Public intake is %s. Customer texts, emails and calls are off. Facebook, Instagram "
                 "and TikTok lead ads wait for their account connections." % ("ON" if cfg and cfg.intake_enabled else "OFF")))
    return ["<b>%s:</b> %s" % (mail._e(k), mail._e(v)) for k, v in rows]


def notify(db: Session, job: VoltDevJob, status: str) -> List[Any]:
    """Email both principals at the moments that need them. One email per
    job, status and attempt (the mail queue dedupes on that key)."""
    if status not in NOTIFY:
        return []
    from app.services.volt import mail
    prog = C.program_for_org(db, job.organization_id)
    link = "%s/volt-ops/%s/dev?job=%s" % ("https://app.evosyspro.live", job.organization_id, job.number)
    pr = progress(job)
    paras = ["<b>DEV-%d: %s</b> %s." % (job.number, mail._e(job.title), NOTIFY[status]),
             "<b>%s.</b> %s" % (mail._e(pr["stage"]), mail._e(pr["summary"]))]
    if pr.get("next_action"):
        paras.append("Next: " + mail._e(pr["next_action"]))
    if status in ("deployed", "ready_to_test", "merged") and (job.title or "").startswith("Consumer Leads"):
        paras += consumer_leads_details(db, job, status)
    paras.append("Open the Development page (or ask ChatGPT \"Check DEV-%d\") for the timeline, tests and the change."
                 % job.number)
    rows = []
    for to in notify_list():
        rows.append(mail.queue(db, prog, kind="dev_" + status, key="dev:%s:%s:%d:%s" % (job.id, status, job.attempt, to),
                               to=to, subject="VOLT DEV-%d %s" % (job.number, NOTIFY[status] if status != "deployed"
                                                                   else "is finished: " + pr["stage"].lower()),
                               html=mail._page(prog, "VOLT development update", paras, ("Open Development", link))))
    return [r for r in rows if r is not None]
