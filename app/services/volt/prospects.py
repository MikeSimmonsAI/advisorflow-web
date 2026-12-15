"""VOLT recruiting prospects (2026-12-15).

People who may want to join a VOLT project but have not applied: names and
phone numbers from a list (a group chat, an event sign-in sheet). Each import
goes into its own campaign list, so one source never mixes with another.

OWNER PREVIEW: every endpoint here is owner-only (God Mode / the platform
owner login) until the owner switches it on for staff. Staff and viewers get
the same 403 whether or not a list exists.

Nothing in this module sends a message. Staff record what happened (status,
interest, notes); a person marked "do_not_contact" stays marked.
"""
from __future__ import annotations

import csv
import io
import re
from typing import Any, Dict, Iterable, List, Optional

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.models import User
from app.models.volt_models import VoltProspect
from app.services.volt import common as C

STATUSES = {"new": "Not contacted", "contacted": "Contacted", "replied": "Replied", "interested": "Interested",
            "applied": "Applied", "not_interested": "Not interested", "do_not_contact": "Do not contact"}
INTERESTS = {"fiber": "Fiber", "pest": "Pest control", "both": "Both", "neither": "Neither"}
D2D = {"yes": "Has door-to-door experience", "no": "No door-to-door experience", "unknown": "Unknown"}
MAX_IMPORT = 5000


def visible(db: Session, user: User, org_id: str) -> bool:
    """Owner preview: God Mode and the owner's own logins (bookit OWNER_LOGINS,
    e.g. platform@evosyspro.live) with write access to this VOLT tenant.
    VOLT_PROSPECTS_FOR_ALL=1 opens it to all VOLT staff once approved."""
    import os
    access = C.staff_access(db, user, org_id)
    if access == "owner":
        return True
    if access != "staff":
        return False
    if os.environ.get("VOLT_PROSPECTS_FOR_ALL", "").strip().lower() in ("1", "true", "yes", "on"):
        return True
    from app.services.bookit.core import OWNER_LOGINS
    return (getattr(user, "email", "") or "").strip().lower() in OWNER_LOGINS


def require_owner(db: Session, user: User, org_id: str) -> None:
    C.require_staff(db, user, org_id)
    if not visible(db, user, org_id):
        raise HTTPException(status_code=403, detail="Prospects are in owner preview.")


def norm_phone(raw: Any) -> Optional[str]:
    d = re.sub(r"\D", "", str(raw or ""))
    if len(d) == 10:
        d = "1" + d
    return d if 11 <= len(d) <= 15 else None


def show_phone(d: str) -> str:
    if len(d) == 11 and d.startswith("1"):
        return "+1 (%s) %s-%s" % (d[1:4], d[4:7], d[7:])
    return "+" + d


def _clean(v: Any, n: int = 200) -> Optional[str]:
    s = re.sub(r"\s+", " ", str(v or "")).strip()
    return s[:n] or None


def _list_name(raw: Any) -> str:
    s = _clean(raw, 120)
    if not s:
        raise HTTPException(status_code=400, detail="Give the campaign a name.")
    return s


def row(p: VoltProspect) -> Dict[str, Any]:
    return {"id": p.id, "list_name": p.list_name, "source": p.source, "name": p.name, "profile_name": p.profile_name,
            "phone": show_phone(p.phone), "phone_digits": p.phone, "status": p.status,
            "status_label": STATUSES.get(p.status, p.status), "interest": p.interest,
            "d2d_experience": p.d2d_experience, "notes": p.notes, "contacted_at": C.iso(p.contacted_at),
            "created_at": C.iso(p.created_at), "updated_at": C.iso(p.updated_at)}


def lists(db: Session, user: User, org_id: str) -> Dict[str, Any]:
    require_owner(db, user, org_id)
    q = (db.query(VoltProspect.list_name, VoltProspect.status, func.count(VoltProspect.id),
                  func.min(VoltProspect.created_at), func.max(VoltProspect.source))
         .filter(VoltProspect.organization_id == org_id)
         .group_by(VoltProspect.list_name, VoltProspect.status).all())
    out: Dict[str, Dict[str, Any]] = {}
    for name, status, n, created, source in q:
        x = out.setdefault(name, {"list_name": name, "total": 0, "by_status": {}, "created_at": created, "source": source})
        x["total"] += n
        x["by_status"][status] = n
        if created and (x["created_at"] is None or created < x["created_at"]):
            x["created_at"] = created
    items = sorted(out.values(), key=lambda x: x["created_at"] or 0, reverse=True)
    for x in items:
        x["created_at"] = C.iso(x["created_at"])
    return {"items": items, "statuses": STATUSES, "interests": INTERESTS, "d2d": D2D}


def listing(db: Session, user: User, org_id: str, params: Dict[str, Any]) -> Dict[str, Any]:
    require_owner(db, user, org_id)
    q = db.query(VoltProspect).filter(VoltProspect.organization_id == org_id)
    if params.get("list"):
        q = q.filter(VoltProspect.list_name == params["list"])
    if params.get("status") in STATUSES:
        q = q.filter(VoltProspect.status == params["status"])
    if params.get("interest") in INTERESTS:
        q = q.filter(VoltProspect.interest == params["interest"])
    term = _clean(params.get("q"), 80)
    if term:
        digits = re.sub(r"\D", "", term)
        like = "%" + term.lower() + "%"
        cond = func.lower(func.coalesce(VoltProspect.name, "")).like(like) | \
            func.lower(func.coalesce(VoltProspect.profile_name, "")).like(like)
        if len(digits) >= 3:
            cond = cond | VoltProspect.phone.like("%" + digits + "%")
        q = q.filter(cond)
    rows = q.order_by(VoltProspect.created_at.asc(), VoltProspect.id.asc()).limit(MAX_IMPORT).all()
    return {"items": [row(p) for p in rows], "count": len(rows)}


def _rows_from_csv(text: str) -> List[Dict[str, Any]]:
    reader = csv.DictReader(io.StringIO(text))
    out = []
    for r in reader:
        k = {re.sub(r"[^a-z]", "", (key or "").lower()): v for key, v in r.items()}
        out.append({"name": k.get("name") or k.get("groupname") or k.get("fullname"),
                    "profile_name": k.get("profilename"), "phone": k.get("phone") or k.get("phonenumber") or k.get("number"),
                    "notes": k.get("notes")})
    return out


def import_rows(db: Session, org_id: str, list_name: str, rows: Iterable[Dict[str, Any]], *,
                source: Optional[str] = None, actor: Optional[User] = None) -> Dict[str, Any]:
    """Idempotent: a phone already in this campaign is skipped, never changed."""
    list_name = _list_name(list_name)
    existing = {p for (p,) in db.query(VoltProspect.phone).filter(VoltProspect.organization_id == org_id,
                                                                   VoltProspect.list_name == list_name)}
    added = skipped_dup = skipped_bad = 0
    rows = list(rows)
    if len(rows) > MAX_IMPORT:
        raise HTTPException(status_code=400, detail="Import at most %d people at a time." % MAX_IMPORT)
    for r in rows:
        phone = norm_phone((r or {}).get("phone"))
        if not phone:
            skipped_bad += 1
            continue
        if phone in existing:
            skipped_dup += 1
            continue
        existing.add(phone)
        name = _clean(r.get("name"), 120)
        if name and name.lower() in ("(no name)", "no name"):
            name = None
        db.add(VoltProspect(organization_id=org_id, list_name=list_name, source=_clean(source, 120),
                            name=name, profile_name=_clean(r.get("profile_name"), 120), phone=phone,
                            notes=_clean(r.get("notes"), 2000), created_by=getattr(actor, "id", None)))
        added += 1
    C.audit(db, org_id, actor, "prospect_list", list_name, "import", new=added,
            reason="%d added, %d already in the campaign, %d without a usable phone" % (added, skipped_dup, skipped_bad))
    return {"list_name": list_name, "added": added, "already_in_campaign": skipped_dup, "no_phone": skipped_bad}


def import_body(db: Session, user: User, org_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
    require_owner(db, user, org_id)
    rows = body.get("rows")
    if rows is None and body.get("csv"):
        rows = _rows_from_csv(str(body["csv"]))
    if not isinstance(rows, list) or not rows:
        raise HTTPException(status_code=400, detail="Nothing to import.")
    return import_rows(db, org_id, body.get("list_name"), rows, source=body.get("source"), actor=user)


def update(db: Session, user: User, org_id: str, prospect_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
    require_owner(db, user, org_id)
    p = db.get(VoltProspect, prospect_id)
    if p is None or p.organization_id != org_id:
        raise HTTPException(status_code=404, detail="Not found.")
    if "status" in body:
        if body["status"] not in STATUSES:
            raise HTTPException(status_code=400, detail="Unknown status.")
        if body["status"] != p.status:
            C.audit(db, org_id, user, "prospect", p.id, "status", field="status", old=p.status, new=body["status"])
            if body["status"] != "new" and p.contacted_at is None:
                p.contacted_at = C.now()
            p.status = body["status"]
    if "interest" in body:
        if body["interest"] not in INTERESTS and body["interest"] not in (None, ""):
            raise HTTPException(status_code=400, detail="Unknown interest.")
        p.interest = body["interest"] or None
    if "d2d_experience" in body:
        if body["d2d_experience"] not in D2D and body["d2d_experience"] not in (None, ""):
            raise HTTPException(status_code=400, detail="Unknown answer.")
        p.d2d_experience = body["d2d_experience"] or None
    if "notes" in body:
        p.notes = _clean(body["notes"], 2000)
    if "name" in body:
        p.name = _clean(body["name"], 120)
    p.updated_at = C.now()
    return row(p)


ENV_IMPORT = "VOLT_PROSPECT_IMPORT"


def import_from_env(db: Session) -> Optional[Dict[str, Any]]:
    """One-time owner import at start-up, for a list that must not be stored in
    the (public) repository. VOLT_PROSPECT_IMPORT holds base64(gzip(JSON)):
    {"organization_id", "list_name", "source", "rows": [{"name", "profile_name", "phone"}]}.
    Idempotent (phones already in the campaign are skipped), so a restart with
    the variable still set changes nothing. Remove the variable afterwards.
    Logs counts only, never a name or number."""
    import base64
    import gzip
    import json
    import logging
    import os

    raw = os.environ.get(ENV_IMPORT)
    if not raw:
        return None
    log = logging.getLogger(__name__)
    try:
        data = json.loads(gzip.decompress(base64.b64decode(raw)).decode("utf-8"))
        org_id = data["organization_id"]
        C.program_for_org(db, org_id)
        out = import_rows(db, org_id, data["list_name"], data.get("rows") or [], source=data.get("source"))
        db.commit()
        log.warning("VOLT prospect import: %s added, %s already in campaign, %s without phone",
                    out["added"], out["already_in_campaign"], out["no_phone"])
        return out
    except Exception as exc:  # noqa: BLE001  (start-up must never fail on this)
        db.rollback()
        log.error("VOLT prospect import skipped: %s", type(exc).__name__)
        return None
