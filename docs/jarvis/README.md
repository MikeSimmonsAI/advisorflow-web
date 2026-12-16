# J.A.R.V.I.S. — owner voice assistant

Page: `/jarvis` (frontend `frontend/src/pages/Jarvis.jsx`).
Server: `app/routers/jarvis_router.py`, `app/services/jarvis_service.py`, `app/services/jarvis_avatar.py`.

## Who can open it

God Mode, or the owner's platform login (`platform@evosyspro.live`, an org admin).
This is the same rule as the owner's Project Command Center (`jarvis_service.can_use`).

- **Server:** every `/jarvis/*` endpoint refuses anyone else with 403 (401 without a login).
- **Menu:** the Program Access sidebar shows **J.A.R.V.I.S.** only when `/auth/my-contexts` returns `jarvis: true`. That value comes from the same rule.
- **Page:** `/jarvis` asks `/jarvis/access` first. Anyone else sees the normal "That page doesn't exist" page.

It only reads data: every lookup is a SELECT. Nothing sends, books or changes a record.

## How a turn works

1. The owner taps **Talk**, says "Jarvis, …" with *Always listening* on, types, or taps **Brief me**.
2. Speech recognition is the browser's own: Chrome or Edge on a PC, Safari on an iPhone.
3. `/jarvis/ask` answers from live EvoSys data through the shared AI gateway (capability `jarvis_assistant`).
4. Anthony speaks the answer when he's live. Otherwise the device's built-in voice does.

## Anthony (LiveAvatar) — optional face

J.A.R.V.I.S. stays the brain. Anthony says J.A.R.V.I.S.'s answers word for word, using the Web SDK's `repeat()` (`avatar.speak_text`). The SDK starts with `voiceChat.autoStart: false`, so LiveAvatar never hears the owner and its own AI never answers.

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
| `LIVEAVATAR_AVATAR_ID` | Anthony's avatar ID (uuid) from the LiveAvatar dashboard |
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
