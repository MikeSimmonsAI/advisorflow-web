"""VOLT Instagram outreach routes (2026-11-29).

Mounted under ops_router (/volt/ops), so every route also passes the VOLT
guard. Owner preview: until the owner turns on "Show to VOLT staff", only the
owner login sees these routes; everyone else gets 404.
"""
from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, Body, Depends, Request
from sqlalchemy.orm import Session

from app.deps import get_current_user, get_db
from app.models.models import User
from app.services.volt import common as C
from app.services.volt import ig_outreach as IG

ops_router = APIRouter()


def _access(db, user, org_id, write=False) -> str:
    access = C.require_staff(db, user, org_id, write=write)
    IG.require(db, org_id, access, user)
    return access


@ops_router.get("/{org_id}/ig-outreach")
def ig_summary(org_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    access = _access(db, user, org_id)
    out = IG.summary(db, org_id, access, user)
    db.commit()
    return out


@ops_router.get("/{org_id}/ig-outreach/prospects")
def ig_list(org_id: str, request: Request, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _access(db, user, org_id)
    out = IG.listing(db, org_id, dict(request.query_params))
    db.commit()
    return out


@ops_router.post("/{org_id}/ig-outreach/import")
def ig_import(org_id: str, body: Dict[str, Any] = Body(...), db: Session = Depends(get_db),
              user: User = Depends(get_current_user)):
    _access(db, user, org_id, write=True)
    out = IG.import_handles(db, org_id, user.id, str(body.get("text") or ""), body.get("source"))
    db.commit()
    return out


@ops_router.get("/{org_id}/ig-outreach/batch")
def ig_batch(org_id: str, size: int = 0, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    _access(db, user, org_id)
    out = IG.batch(db, org_id, size)
    db.commit()
    return out


@ops_router.post("/{org_id}/ig-outreach/prospects/{pid}/status")
def ig_status(org_id: str, pid: str, body: Dict[str, Any] = Body(...), db: Session = Depends(get_db),
              user: User = Depends(get_current_user)):
    _access(db, user, org_id, write=True)
    out = IG.set_status(db, org_id, pid, str(body.get("status") or ""), user.id, body.get("note"))
    db.commit()
    return out


@ops_router.put("/{org_id}/ig-outreach/settings")
def ig_settings(org_id: str, body: Dict[str, Any] = Body(...), db: Session = Depends(get_db),
                user: User = Depends(get_current_user)):
    access = _access(db, user, org_id, write=True)
    out = IG.update_settings(db, org_id, access, body, user)
    db.commit()
    return out
