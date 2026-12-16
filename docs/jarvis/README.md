# Miles — Mike's Intelligent Life and Executive Support

The owner's voice assistant. It was called J.A.R.V.I.S. first. The page address `/jarvis`, the `/jarvis/*` API routes, the file names and the `jarvis` key in `/auth/my-contexts` stay the same so bookmarks and the phone app keep working.

Page: `/jarvis` (frontend `frontend/src/pages/Jarvis.jsx`).
Server: `app/routers/jarvis_router.py`, `app/services/jarvis_service.py`, `app/services/jarvis_avatar.py`.

## Who can open it

God Mode, or the owner's platform login (`platform@evosyspro.live`, an org admin).
This is the same rule as the owner's Project Command Center (`jarvis_service.can_use`).

- **Server:** every `/jarvis/*` endpoint refuses anyone else with 403 (401 without a login).
- **Menu:** the Program Access sidebar (desktop and the phone menu) shows **Miles** only when `/auth/my-contexts` returns `jarvis: true`. That value comes from the same rule.
- **Page:** `/jarvis` asks `/jarvis/access` first. Anyone else sees the normal "That page doesn't exist" page.

It only reads data: every lookup is a SELECT. Nothing sends, books or changes a record.

## How a turn works

1. The owner taps **Talk to Miles**, types, or taps **Brief me**. The microphone is off until the owner taps Talk or turns on **Listen for “Miles”** (desktop browsers that support it).
   - The wake word is **"Miles"** ("Hey Miles", "Okay Miles"), counted only at the start of what was heard, so "ten miles out" doesn't trigger it.
   - "Myles" and "Mile's" are accepted for speech-engine spellings, and "Jarvis" still works. See `frontend/src/pages/milesWake.js`.
2. Speech recognition is the browser's own: Chrome or Edge on a PC, Safari on an iPhone.
3. `/jarvis/ask` answers from live EvoSys data through the shared AI gateway (capability `jarvis_assistant`).
4. Anthony speaks the answer when he's live. Otherwise the device's built-in voice does.

## Personality

Miles is warm, familiar and direct, with a little humor when it fits, and calls the owner Mike. He's easy to talk to about everyday life as well as work, but stays grounded:
- he knows only the current conversation and what his read-only tools return,
- he never claims to remember earlier chats or invents facts,
- he says plainly what he can't do yet.

The instructions are in `jarvis_service.system_prompt`.

## Anthony (LiveAvatar) — optional face

Miles stays the brain. Anthony says Miles's answers word for word, using the Web SDK's `repeat()` (`avatar.speak_text`). LiveAvatar's own conversation is locked off twice:
- the SDK starts with `voiceChat.autoStart: false`, so the mic is never opened for LiveAvatar;
- the session is created with `interactivity_type: PUSH_TO_TALK`, so LiveAvatar only listens while a push-to-talk command is held, and the page never sends one.

When the owner taps **Start Anthony**:
1. The browser calls `POST /jarvis/avatar/session` (owner only).
2. The server calls `POST https://api.liveavatar.com/v1/sessions/token` (FULL mode) with the API key.
3. The server returns only the short-lived `session_token` to the browser. The key and the avatar ID never leave the server.
4. The browser loads `@heygen/liveavatar-web-sdk` (only at this moment, as a separate file) and starts the session with that token.

If the token, the SDK or the connection fails, or Anthony disconnects, the page says so and keeps using the device voice.

### Setup (Render → main server `advisorflow-backend` → Environment)

| Variable | Value |
|---|---|
| `LIVEAVATAR_API_KEY` | API key from the LiveAvatar settings page (secret) |
| `LIVEAVATAR_AVATAR_ID` | Anthony's **avatar** ID (uuid) from the LiveAvatar dashboard or `GET /v1/avatars/public`. Not an embed ID: LiveAvatar's docs don't say embed IDs work as avatar IDs |
| `LIVEAVATAR_ENABLED` | `1` |
| `LIVEAVATAR_VOICE_ID` | optional; leave unset to use the avatar's default voice |
| `LIVEAVATAR_SANDBOX` | optional `1` for free test sessions (see below) |
| `LIVEAVATAR_MAX_SECONDS` | optional cap per session, default `600` (10 min), allowed 60–3600 |

**Sandbox** is free, but LiveAvatar allows only its sample avatar "Wayne" there and ends each session after about a minute. It's good for proving the connection. It won't show Anthony.

**Cost:** a live (non-sandbox) FULL session uses LiveAvatar credits for every minute it's connected. The session ends when:
- the owner taps **End Anthony**,
- the owner leaves or closes the page,
- the time cap is reached.

The server also refuses a new session if the last one started less than 10 seconds ago.

### Rollback

- **Turn Anthony off:** remove `LIVEAVATAR_ENABLED` or set it to anything except `1`, then save. Render restarts the server. The page goes back to the device voice and the Start button disappears. No code change is needed.
- **Turn the whole release back:** revert this PR. The previous `/jarvis` (PR #931) comes back as it was. Note that #931 was God Mode only, so the platform@ login loses access again.
- No database tables or migrations are involved.

## What needs a live test (can't be checked here)

- The microphone and wake word, on the PC (Chrome/Edge) and the iPhone (Safari).
- Anthony on camera with the real key and avatar ID:
  - he connects,
  - his lips match the words,
  - "End Anthony" and leaving the page end the session (check the LiveAvatar dashboard),
  - credits are used as expected.
- iPhone audio: Anthony's sound after tapping Start, and whether recognition and his voice clash on the phone.
