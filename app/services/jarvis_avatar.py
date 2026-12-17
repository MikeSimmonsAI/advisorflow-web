"""The LiveAvatar face for Miles (formerly J.A.R.V.I.S.; optional, owner-only).

HOW IT FITS. Miles's brain stays ours: the browser hears the owner
(device speech recognition), /jarvis/ask answers from live EvoSys data, and the
answer is spoken. When an avatar session is up, the browser hands that answer
to the avatar with the LiveAvatar Web SDK's `repeat()` (the `avatar.speak_text`
command: the avatar says the text verbatim). The avatar's own microphone and
LLM are never used - the SDK is started with voice chat off, and the session
is created in PUSH_TO_TALK mode as a second lock (LiveAvatar only listens while
a push-to-talk command is held, and the page never sends one) - so LiveAvatar
never hears the owner and never answers on its own.

WHAT THE BROWSER GETS. Only the short-lived session token from
POST https://api.liveavatar.com/v1/sessions/token. The SDK starts and stops the
session with that token. LIVEAVATAR_API_KEY never leaves this server.

SETTINGS (Render environment, main server):
    LIVEAVATAR_ENABLED      "1" to turn the avatar on. Anything else = off (rollback).
    LIVEAVATAR_API_KEY      LiveAvatar API key (secret).
    LIVEAVATAR_AVATAR_ID    The configured avatar id (uuid) from the LiveAvatar dashboard.
    LIVEAVATAR_VOICE_ID     optional voice id; the avatar's default voice otherwise.
    LIVEAVATAR_SANDBOX      "1" = free 1-minute test sessions (LiveAvatar only
                            allows its sample avatar "Wayne" in sandbox).
    LIVEAVATAR_MAX_SECONDS  optional cap per session (default 600 = 10 minutes).

COST. FULL-mode sessions bill LiveAvatar credits per minute while connected;
sandbox sessions are free. The page ends the session when the owner leaves it
or ends the avatar session, and this server refuses a new session more often than
once every MIN_GAP_SECONDS per owner.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from typing import Any, Dict, Optional

import requests

log = logging.getLogger(__name__)

API_URL = "https://api.liveavatar.com/v1/sessions/token"
SANDBOX_AVATAR_ID = "dd73ea75-1218-4ef3-92ce-606d5f7fbc0a"   # LiveAvatar's sandbox avatar (Wayne)
DEFAULT_MAX_SECONDS = 600
MIN_GAP_SECONDS = 10
TIMEOUT_SECONDS = 15

_last_mint: Dict[str, float] = {}
_lock = threading.Lock()


class AvatarUnavailable(Exception):
    """The avatar can't start; the page keeps using the device voice."""

    def __init__(self, message: str, status: int = 503):
        super().__init__(message)
        self.status = status


def _on(name: str) -> bool:
    return (os.environ.get(name) or "").strip().lower() in ("1", "true", "yes", "on")


def _max_seconds() -> int:
    try:
        v = int((os.environ.get("LIVEAVATAR_MAX_SECONDS") or "").strip() or DEFAULT_MAX_SECONDS)
    except ValueError:
        v = DEFAULT_MAX_SECONDS
    return max(60, min(v, 3600))


def status() -> Dict[str, Any]:
    """What the page may show. Never includes the key or the avatar id."""
    enabled = _on("LIVEAVATAR_ENABLED")
    has_key = bool((os.environ.get("LIVEAVATAR_API_KEY") or "").strip())
    sandbox = _on("LIVEAVATAR_SANDBOX")
    has_avatar = sandbox or bool((os.environ.get("LIVEAVATAR_AVATAR_ID") or "").strip())
    missing = [n for n, ok in (("LIVEAVATAR_ENABLED", enabled), ("LIVEAVATAR_API_KEY", has_key),
                                ("LIVEAVATAR_AVATAR_ID", has_avatar)) if not ok]
    if not enabled:
        why = "Miles video is off for now. Miles is using your device's voice."
    elif missing:
        why = "Miles video isn't fully set up yet. Miles is using your device's voice."
    else:
        why = None
    # `missing` names settings only - never a value.
    return {"available": why is None, "reason": why, "missing": missing, "sandbox": sandbox,
            "max_seconds": _max_seconds()}


def _throttle(user_id: str) -> None:
    now = time.monotonic()
    with _lock:
        last = _last_mint.get(user_id)
        if last is not None and now - last < MIN_GAP_SECONDS:
            raise AvatarUnavailable("The video session was just started. Try again in a few seconds.", status=429)
        _last_mint[user_id] = now


def mint_session(user_id: str, *, http: Any = None) -> Dict[str, Any]:
    """Create one LiveAvatar FULL-mode session token for the owner's browser."""
    st = status()
    if not st["available"]:
        raise AvatarUnavailable(st["reason"])
    _throttle(user_id)
    sandbox = st["sandbox"]
    avatar_id = SANDBOX_AVATAR_ID if sandbox else os.environ["LIVEAVATAR_AVATAR_ID"].strip()
    persona: Dict[str, Any] = {"language": "en"}
    voice = (os.environ.get("LIVEAVATAR_VOICE_ID") or "").strip()
    if voice:
        persona["voice_id"] = voice
    body: Dict[str, Any] = {
        "mode": "FULL",
        "avatar_id": avatar_id,
        "is_sandbox": sandbox,
        "avatar_persona": persona,
        "max_session_duration": st["max_seconds"],
        "video_settings": {"quality": "high", "encoding": "H264"},
        # Second lock on LiveAvatar's own conversation: it only listens while a
        # push-to-talk command is held, and the page never sends one.
        "interactivity_type": "PUSH_TO_TALK",
    }
    poster = http or requests
    try:
        resp = poster.post(API_URL, json=body, timeout=TIMEOUT_SECONDS, headers={
            "X-API-KEY": os.environ["LIVEAVATAR_API_KEY"].strip(),
            "accept": "application/json", "content-type": "application/json"})
    except Exception as exc:                                  # noqa: BLE001
        log.warning("liveavatar token request failed: %s", type(exc).__name__)
        raise AvatarUnavailable("Couldn't reach LiveAvatar.", status=502)
    if resp.status_code >= 400:
        # The body can echo our request; log the status and a short snippet only.
        log.warning("liveavatar token refused: %s %s", resp.status_code, (resp.text or "")[:200])
        raise AvatarUnavailable(f"LiveAvatar refused the session ({resp.status_code}).", status=502)
    try:
        data = (resp.json() or {}).get("data") or {}
    except ValueError:
        data = {}
    token: Optional[str] = data.get("session_token")
    if not token:
        raise AvatarUnavailable("LiveAvatar didn't return a session token.", status=502)
    # Only what the browser needs: the short-lived token. No key, no avatar id.
    return {"session_token": token, "sandbox": sandbox, "max_seconds": st["max_seconds"]}
