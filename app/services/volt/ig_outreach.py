"""VOLT Instagram outreach (2026-11-29).

Light and manual on purpose: handles are imported, staff work the list a
small batch at a time, and every message is sent by a person from VOLT's own
Instagram account (the app copies the message and opens the chat). Instagram
does not allow automated DMs, so nothing here contacts anyone by itself.

Every query filters on the organization id; a second tenant never sees the
first one's list.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.volt_models import VoltOutreachSettings, VoltSocialProspect

STATUSES = ("new", "sent", "replied", "not_interested", "skipped")
STATUS_LABELS = {"new": "Not messaged", "sent": "Sent", "replied": "Replied",
                 "not_interested": "Not interested", "skipped": "Skipped"}
BATCH_SIZES = (5, 10, 15, 20, 25)
MAX_IMPORT = 5000
DEFAULT_TEMPLATE = (
    "Hey {first_name}! I came across your page and love the door-to-door work. "
    "VOLT Marketing is putting together a traveling fiber sales crew and we're looking for "
    "people who can knock. Open to hearing more?"
)

# Instagram usernames: letters, digits, "." and "_", 1-30 characters.
_HANDLE = re.compile(r"^[a-z0-9._]{1,30}$")
_URL = re.compile(r"(?:https?://)?(?:www\.)?(?:instagram\.com|instagr\.am|ig\.me/m)/([A-Za-z0-9._]+)", re.I)
_RESERVED = {"p", "reel", "reels", "explore", "stories", "accounts", "direct", "tv", "about", "legal"}


def parse_handle(token: str) -> Optional[str]:
    t = (token or "").strip().strip(",;\"'")
    if not t:
        return None
    m = _URL.search(t)
    if m:
        t = m.group(1)
    t = t.lstrip("@").strip().rstrip("/").lower()
    if t in _RESERVED or not _HANDLE.match(t) or t.strip("._") == "":
        return None
    return t


def parse_lines(text: str) -> Tuple[List[Tuple[str, Optional[str]]], List[str]]:
    """Each line: a handle (or profile link), optionally followed by a name after
    a comma, tab or " - ". A line that is just handles separated by spaces or
    commas gives several handles. Returns ([(handle, name)], [rejected])."""
    good: List[Tuple[str, Optional[str]]] = []
    bad: List[str] = []
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        m = re.match(r"^(\S+)\s*(?:\t| - |,)\s*(.+)$", line)
        if m and parse_handle(m.group(1)):
            rest = m.group(2).strip()
            # "handle, Real Name": the rest reads like a name (a space or a
            # capital letter), not like more handles.
            if "\t" in line or " - " in line or (" " in rest and not all(parse_handle(t) for t in re.split(r"[\s,;]+", rest) if t)) \
                    or any(ch.isupper() for ch in rest):
                good.append((parse_handle(m.group(1)), rest[:120]))
                continue
        tokens = [t for t in re.split(r"[\s,;]+", line) if t]
        for tok in tokens:
            hh = parse_handle(tok)
            if hh:
                good.append((hh, None))
            else:
                bad.append(tok[:60])
    return good, bad


def settings(db: Session, org_id: str) -> VoltOutreachSettings:
    s = db.get(VoltOutreachSettings, org_id)
    if s is None:
        s = VoltOutreachSettings(organization_id=org_id, template=DEFAULT_TEMPLATE, batch_size=10, staff_visible=False)
        db.add(s)
        db.flush()
    return s


# God Mode and the platform owner login always come first: they see this tab
# (and can switch it on for staff) whether or not staff can.
TOP_LOGINS = ("platform@evosyspro.live",)


def is_top(user, access: Optional[str]) -> bool:
    if access == "owner" or getattr(user, "role", None) == "god_admin":
        return True
    return (getattr(user, "email", "") or "").strip().lower() in TOP_LOGINS and access in ("staff", "viewer", "owner")


def visible(db: Session, org_id: str, access: Optional[str], user=None) -> bool:
    if is_top(user, access):
        return True
    if access not in ("staff", "viewer"):
        return False
    s = db.get(VoltOutreachSettings, org_id)
    return bool(s and s.staff_visible)


def require(db: Session, org_id: str, access: Optional[str], user=None) -> None:
    if not visible(db, org_id, access, user):
        raise HTTPException(status_code=404, detail="Not found.")


def first_name(p: VoltSocialProspect) -> str:
    if p.name:
        return p.name.split()[0]
    return "there"


def render(template: str, p: VoltSocialProspect) -> str:
    out = template or DEFAULT_TEMPLATE
    for k, v in {"{first_name}": first_name(p), "{name}": p.name or p.handle, "{handle}": "@" + p.handle}.items():
        out = out.replace(k, v)
    return out


def row(p: VoltSocialProspect, template: str) -> Dict:
    return {"id": p.id, "handle": p.handle, "name": p.name, "note": p.note, "source": p.source,
            "status": p.status, "status_label": STATUS_LABELS.get(p.status, p.status),
            "sent_at": p.sent_at.isoformat() + "Z" if p.sent_at else None,
            "created_at": p.created_at.isoformat() + "Z" if p.created_at else None,
            "profile_url": "https://www.instagram.com/%s/" % p.handle,
            "dm_url": "https://ig.me/m/%s" % p.handle,
            "message": render(template, p)}


def counts(db: Session, org_id: str) -> Dict[str, int]:
    q = (db.query(VoltSocialProspect.status, func.count(VoltSocialProspect.id))
         .filter(VoltSocialProspect.organization_id == org_id, VoltSocialProspect.platform == "instagram")
         .group_by(VoltSocialProspect.status).all())
    c = {k: 0 for k in STATUSES}
    for st, n in q:
        c[st] = n
    c["total"] = sum(c[k] for k in STATUSES)
    return c


def sent_since(db: Session, org_id: str, since: datetime) -> int:
    return (db.query(func.count(VoltSocialProspect.id))
            .filter(VoltSocialProspect.organization_id == org_id, VoltSocialProspect.sent_at.isnot(None),
                    VoltSocialProspect.sent_at >= since).scalar() or 0)


def import_handles(db: Session, org_id: str, user_id: Optional[str], text: str, source: Optional[str]) -> Dict:
    good, bad = parse_lines(text)
    if len(good) > MAX_IMPORT:
        raise HTTPException(status_code=400, detail="Up to %d handles per import." % MAX_IMPORT)
    seen: Dict[str, Optional[str]] = {}
    for h, n in good:
        if h not in seen or (n and not seen[h]):
            seen[h] = n
    existing = {p.handle: p for p in db.query(VoltSocialProspect).filter(
        VoltSocialProspect.organization_id == org_id, VoltSocialProspect.platform == "instagram",
        VoltSocialProspect.handle.in_(list(seen.keys()) or [""])).all()}
    added, already, named = [], [], 0
    for h, n in seen.items():
        p = existing.get(h)
        if p is not None:
            already.append(h)
            if n and not p.name:
                p.name = n
                named += 1
            continue
        db.add(VoltSocialProspect(organization_id=org_id, platform="instagram", handle=h, name=n,
                                  source=(source or "").strip()[:80] or None, status="new", created_by=user_id))
        added.append(h)
    db.flush()
    return {"added": len(added), "already": len(already), "names_filled": named,
            "rejected": bad[:50], "rejected_count": len(bad)}


def listing(db: Session, org_id: str, params: Dict) -> Dict:
    s = settings(db, org_id)
    q = db.query(VoltSocialProspect).filter(VoltSocialProspect.organization_id == org_id,
                                            VoltSocialProspect.platform == "instagram")
    st = params.get("status") or ""
    if st in STATUSES:
        q = q.filter(VoltSocialProspect.status == st)
    term = (params.get("q") or "").strip().lower().lstrip("@")
    if term:
        like = "%" + term.replace("%", "") + "%"
        q = q.filter((VoltSocialProspect.handle.like(like)) | (func.lower(VoltSocialProspect.name).like(like)))
    total = q.count()
    try:
        page = max(1, int(params.get("page") or 1))
    except ValueError:
        page = 1
    size = 50
    items = (q.order_by(VoltSocialProspect.updated_at.desc(), VoltSocialProspect.handle)
             .offset((page - 1) * size).limit(size).all())
    return {"items": [row(p, s.template) for p in items], "count": total, "page": page, "page_size": size}


def batch(db: Session, org_id: str, size: int) -> Dict:
    s = settings(db, org_id)
    size = size if size in BATCH_SIZES else (s.batch_size or 10)
    items = (db.query(VoltSocialProspect)
             .filter(VoltSocialProspect.organization_id == org_id, VoltSocialProspect.platform == "instagram",
                     VoltSocialProspect.status == "new")
             .order_by(VoltSocialProspect.created_at, VoltSocialProspect.handle).limit(size).all())
    return {"items": [row(p, s.template) for p in items], "size": size}


def set_status(db: Session, org_id: str, pid: str, status: str, user_id: Optional[str], note: Optional[str] = None) -> Dict:
    if status not in STATUSES:
        raise HTTPException(status_code=400, detail="Unknown status.")
    p = db.get(VoltSocialProspect, pid)
    if p is None or p.organization_id != org_id:
        raise HTTPException(status_code=404, detail="Not found.")
    now = datetime.utcnow()
    p.status = status
    p.status_at = now
    if status == "sent" and p.sent_at is None:
        p.sent_at = now
        p.sent_by = user_id
    if status == "new":
        p.sent_at = None
        p.sent_by = None
    if note is not None:
        p.note = note.strip()[:1000] or None
    db.flush()
    return row(p, settings(db, org_id).template)


def summary(db: Session, org_id: str, access: str, user=None) -> Dict:
    s = settings(db, org_id)
    day = datetime.utcnow() - timedelta(hours=24)
    return {"counts": counts(db, org_id), "sent_last_24h": sent_since(db, org_id, day),
            "settings": {"template": s.template or DEFAULT_TEMPLATE, "batch_size": s.batch_size or 10,
                         "staff_visible": bool(s.staff_visible)},
            "batch_sizes": list(BATCH_SIZES), "status_labels": STATUS_LABELS,
            "placeholders": ["{first_name}", "{name}", "{handle}"],
            "can_change_visibility": is_top(user, access)}


def update_settings(db: Session, org_id: str, access: str, body: Dict, user=None) -> Dict:
    s = settings(db, org_id)
    if "template" in body:
        t = (body.get("template") or "").strip()
        if not t:
            raise HTTPException(status_code=400, detail="The message can't be empty.")
        if len(t) > 1000:
            raise HTTPException(status_code=400, detail="Keep the message under 1,000 characters.")
        s.template = t
    if "batch_size" in body:
        try:
            b = int(body.get("batch_size"))
        except (TypeError, ValueError):
            b = 0
        if b not in BATCH_SIZES:
            raise HTTPException(status_code=400, detail="Batch size must be one of %s." % ", ".join(map(str, BATCH_SIZES)))
        s.batch_size = b
    if "staff_visible" in body:
        if not is_top(user, access):
            raise HTTPException(status_code=403, detail="Only the owner can change who sees this.")
        s.staff_visible = bool(body.get("staff_visible"))
    db.flush()
    return summary(db, org_id, access, user)
