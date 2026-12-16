"""Miles (formerly J.A.R.V.I.S.) - owner-only voice assistant endpoints (read-only).
The /jarvis paths are kept for compatibility.

WHO GETS IN: God Mode, or the owner's own platform login
(platform@evosyspro.live as org admin) - the same rule as the owner's Project
Command Center (jarvis_service.can_use). Everyone else gets 403.
Everything here reads; nothing sends, books or changes a record.
See app/services/jarvis_service.py and app/services/jarvis_avatar.py.
"""

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.deps import get_current_user, get_db
from app.models.models import User
from app.services import jarvis_avatar as A
from app.services import jarvis_service as J

router = APIRouter(prefix="/jarvis", tags=["jarvis"])


class Turn(BaseModel):
    role: str
    content: str = Field(default="", max_length=4000)


class AskBody(BaseModel):
    message: str = Field(..., max_length=4000)
    history: Optional[List[Turn]] = None


def require_jarvis_owner(user: User = Depends(get_current_user)) -> User:
    if not J.can_use(user):
        raise HTTPException(status_code=403, detail="Not available.")
    return user


def _first_name(user: User) -> str:
    full = (getattr(user, "full_name", None) or "").strip()
    return full.split()[0] if full else "the owner"


def _client():
    """Test seam: production returns None so the gateway's own client is used."""
    return None


@router.get("/brief")
def brief(db: Session = Depends(get_db), user: User = Depends(require_jarvis_owner)):
    name = _first_name(user)
    return J.spoken_brief(db, "" if name == "the owner" else name)


@router.post("/ask")
def ask(body: AskBody, db: Session = Depends(get_db), user: User = Depends(require_jarvis_owner)):
    from app.services.ai_gateway import AIRefused
    try:
        return J.ask(db, actor_id=user.id, owner_name=_first_name(user), message=body.message,
                     history=[t.model_dump() if hasattr(t, "model_dump") else t.dict()
                              for t in (body.history or [])],
                     client=_client())
    except AIRefused as exc:
        raise HTTPException(status_code=503, detail=f"AI is switched off: {exc}")


@router.get("/access")
def access(user: User = Depends(require_jarvis_owner)):
    """The page asks first; a non-owner gets 403 and sees not-found."""
    return {"allowed": True, "avatar": A.status()}


@router.post("/avatar/session")
def avatar_session(user: User = Depends(require_jarvis_owner)):
    """One short-lived LiveAvatar session token for Anthony. Key stays here."""
    try:
        return A.mint_session(user.id)
    except A.AvatarUnavailable as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc))
