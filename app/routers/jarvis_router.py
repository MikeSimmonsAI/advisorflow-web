"""J.A.R.V.I.S. - owner-only voice assistant endpoints (step 1: read-only).

Only god_admin accounts reach these. Everything here reads; nothing sends,
books or changes a record. See app/services/jarvis_service.py.
"""

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.deps import get_db, require_god
from app.models.models import User
from app.services import jarvis_service as J

router = APIRouter(prefix="/jarvis", tags=["jarvis"])


class Turn(BaseModel):
    role: str
    content: str = Field(default="", max_length=4000)


class AskBody(BaseModel):
    message: str = Field(..., max_length=4000)
    history: Optional[List[Turn]] = None


def _first_name(user: User) -> str:
    full = (getattr(user, "full_name", None) or "").strip()
    return full.split()[0] if full else "the owner"


def _client():
    """Test seam: production returns None so the gateway's own client is used."""
    return None


@router.get("/brief")
def brief(db: Session = Depends(get_db), user: User = Depends(require_god)):
    return J.spoken_brief(db)


@router.post("/ask")
def ask(body: AskBody, db: Session = Depends(get_db), user: User = Depends(require_god)):
    from app.services.ai_gateway import AIRefused
    try:
        return J.ask(db, actor_id=user.id, owner_name=_first_name(user), message=body.message,
                     history=[t.model_dump() if hasattr(t, "model_dump") else t.dict()
                              for t in (body.history or [])],
                     client=_client())
    except AIRefused as exc:
        raise HTTPException(status_code=503, detail=f"AI is switched off: {exc}")
