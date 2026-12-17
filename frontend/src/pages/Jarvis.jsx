/*
 * Miles — Mike's Intelligent Life and Executive Support. The owner's personal
 * voice assistant, read-only. (Formerly J.A.R.V.I.S.; the /jarvis address and
 * API routes are kept so bookmarks and the phone app keep working.)
 *
 * WHO: God Mode, or the owner's platform login (server-decided: /jarvis/access).
 * Anyone else gets the ordinary not-found page, and every endpoint refuses them.
 *
 * VOICE-FIRST. One big Talk control. The owner speaks (device speech recognition:
 * Chrome/Edge on PC, Safari on iPhone), /jarvis/ask answers from live EvoSys data,
 * and the answer is spoken. The microphone is off until the owner taps Talk or
 * turns on "Listen for Miles" (desktop browsers that support it), which waits
 * for "Miles, …" (milesWake.js). The typing box and Brief me always work.
 *
 * ANTHONY (optional LiveAvatar face). When the server has him switched on, the
 * owner taps "Start Miles video"; the server hands back a short-lived session token
 * (the API key never reaches the browser) and the LiveAvatar Web SDK shows his
 * video. Answers then go to Anthony with repeat() — he says Miles's words
 * verbatim. His own microphone and AI are never turned on (voiceChat.autoStart
 * false). If he can't start, drops, or LiveAvatar is down, the page falls back
 * to the device voice without the owner doing anything.
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../api/client'
import { NotFound } from './AccessState'
import { parseWake, WAKE_WORD } from './milesWake'

const SR = typeof window !== 'undefined' ? (window.SpeechRecognition || window.webkitSpeechRecognition) : null
const MUTE_KEY = 'jarvis.muted'
const FULL_NAME = 'Mike’s Intelligent Life and Executive Support'
const SUGGESTIONS = ['Brief me', 'Any hot replies at Restland?', "What's booked tomorrow?", 'Look up the Smith family']

function pickVoice() {
  const vs = window.speechSynthesis ? window.speechSynthesis.getVoices() : []
  const gb = vs.filter(v => /en-GB/i.test(v.lang))
  return gb.find(v => /male|daniel|george|arthur|ryan|thomas/i.test(v.name)) || gb[0]
    || vs.find(v => /en-US/i.test(v.lang)) || null
}

function readMuted() {
  try { return localStorage.getItem(MUTE_KEY) === '1' } catch { return false }
}

// Rough time for Anthony to say a reply, used only as a safety net if his
// "finished speaking" event never arrives (~2.6 words a second, plus slack).
function speakBudgetMs(text) {
  return Math.min(90000, 4000 + (String(text).split(/\s+/).length / 2.6) * 1000)
}

export default function Jarvis() {
  const [gate, setGate] = useState('checking')  // checking | ok | denied | error
  const [avatarInfo, setAvatarInfo] = useState(null)
  useEffect(() => {
    let live = true
    api.get('/jarvis/access', { noOrgContext: true, skipRedirect: true })
      .then(r => { if (live) { setAvatarInfo(r?.avatar || null); setGate('ok') } })
      .catch(e => { if (live) setGate(e?.status === 403 || e?.status === 404 ? 'denied' : 'error') })
    return () => { live = false }
  }, [])
  if (gate === 'checking') return <div className="jv" style={{ minHeight: '100vh', background: '#040812' }} />
  if (gate === 'denied') return <NotFound path={typeof window !== 'undefined' ? window.location.pathname : ''} />
  return <JarvisScreen avatarInfo={avatarInfo} offline={gate === 'error'} />
}

export function JarvisScreen({ avatarInfo, offline = false }) {
  const nav = useNavigate()
  const [log, setLog] = useState([])            // {role, content}
  const [state, setState] = useState('idle')    // idle | listening | thinking | speaking
  const [interim, setInterim] = useState('')
  const [typed, setTyped] = useState('')
  const [always, setAlways] = useState(false)
  const [muted, setMuted] = useState(readMuted)
  const [error, setError] = useState(offline ? "I can't reach the EvoSys server right now. Check your connection and reload." : '')
  // Anthony: off | starting | live | failed | unavailable
  const [anthony, setAnthony] = useState(avatarInfo?.available ? 'off' : 'unavailable')
  const [anthonyNote, setAnthonyNote] = useState(avatarInfo?.available ? '' : (avatarInfo?.reason || 'Miles video is not set up yet.'))
  const recRef = useRef(null)
  const alwaysRef = useRef(false)
  const mountedRef = useRef(false)
  const restartRef = useRef(null)
  const busyRef = useRef(false)
  const awaitingRef = useRef(false)              // said just "Miles" - next phrase is the command
  const logRef = useRef([])
  const endRef = useRef(null)
  const handleRef = useRef(null)                 // latest handleHeard, so the recognizer never calls a stale one
  const mutedRef = useRef(muted)
  const sessionRef = useRef(null)                // LiveAvatar session while Anthony is live
  const videoRef = useRef(null)
  const speakDoneRef = useRef(null)              // resolves the current Anthony utterance

  useEffect(() => { logRef.current = log; endRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' }) }, [log, interim])
  useEffect(() => { mutedRef.current = muted }, [muted])

  // ── Anthony (LiveAvatar) ──────────────────────────────────────────────────
  const finishAnthonyUtterance = () => { const d = speakDoneRef.current; speakDoneRef.current = null; d?.() }

  const stopAnthony = useCallback((silent) => {
    const s = sessionRef.current
    sessionRef.current = null
    finishAnthonyUtterance()
    if (s) { try { s.stop() } catch { /* already ended */ } }
    if (!silent) { setAnthony('off'); setAnthonyNote('') }
  }, [])

  useEffect(() => {
    mountedRef.current = true
    if (window.speechSynthesis) window.speechSynthesis.onvoiceschanged = () => {}
    const end = () => stopAnthony(true)          // never leave a billed avatar session running
    window.addEventListener('pagehide', end)
    return () => {
      window.removeEventListener('pagehide', end)
      mountedRef.current = false
      clearTimeout(restartRef.current)
      const recognizer = recRef.current
      recRef.current = null
      try { recognizer?.abort() } catch { /* already stopped */ }
      window.speechSynthesis?.cancel()
      end()
    }
  }, [stopAnthony])

  const startAnthony = async () => {
    if (anthony === 'starting' || anthony === 'live') return
    setAnthony('starting'); setAnthonyNote('')
    try {
      const { session_token: token, sandbox } = await api.post('/jarvis/avatar/session', {}, { skipRedirect: true })
      const sdk = await import('@heygen/liveavatar-web-sdk')
      const session = new sdk.LiveAvatarSession(token, { voiceChat: { autoStart: false }, autoKeepAlive: true })
      sessionRef.current = session
      session.on(sdk.SessionEvent.SESSION_STREAM_READY, () => {
        if (videoRef.current) session.attach(videoRef.current)
        setAnthony('live')
        setAnthonyNote(sandbox ? 'Test session: LiveAvatar ends it after about a minute.' : '')
      })
      session.on(sdk.SessionEvent.SESSION_DISCONNECTED, () => {
        if (sessionRef.current !== session) return
        sessionRef.current = null
        finishAnthonyUtterance()
        setAnthony('failed'); setAnthonyNote('Miles video disconnected. Using the device voice.')
      })
      session.on(sdk.AgentEventsEnum.AVATAR_SPEAK_ENDED, finishAnthonyUtterance)
      await session.start()
    } catch (e) {
      stopAnthony(true)
      setAnthony('failed')
      setAnthonyNote((e && e.message ? e.message + ' ' : '') + 'Using the device voice.')
    }
  }

  // ── speaking: Anthony when he's live, the device voice otherwise ──────────
  const speak = useCallback((text) => new Promise(resolve => {
    if (!text || mutedRef.current) return resolve()
    const s = sessionRef.current
    if (s) {
      setState('speaking')
      let done = false
      let t = null
      const finish = () => { if (!done) { done = true; clearTimeout(t); resolve() } }
      t = setTimeout(() => { if (speakDoneRef.current === finish) speakDoneRef.current = null; finish() }, speakBudgetMs(text))
      speakDoneRef.current = finish
      try { s.repeat(text); return } catch { speakDoneRef.current = null; clearTimeout(t); done = true }
    }
    if (!window.speechSynthesis) return resolve()
    window.speechSynthesis.cancel()
    const u = new SpeechSynthesisUtterance(text)
    const v = pickVoice()
    if (v) { u.voice = v; u.lang = v.lang }
    u.rate = 1.03
    u.onend = resolve
    u.onerror = resolve
    setState('speaking')
    // A browser that refuses to speak must never leave Miles stuck "speaking".
    try { window.speechSynthesis.speak(u) } catch { resolve() }
  }), [])

  const hush = () => {
    window.speechSynthesis?.cancel()
    try { sessionRef.current?.interrupt() } catch { /* not live */ }
    finishAnthonyUtterance()
  }

  // ── listening ─────────────────────────────────────────────────────────────
  const startListening = useCallback(() => {
    if (!mountedRef.current || busyRef.current || recRef.current) return
    clearTimeout(restartRef.current)
    if (!SR) { setError('Voice input is not available in this browser. Type below instead.'); return }
    const r = new SR()
    r.lang = 'en-US'
    r.interimResults = true
    r.continuous = alwaysRef.current
    r.onstart = () => {
      if (recRef.current === r) setState('listening')
    }
    r.onresult = (e) => {
      if (recRef.current !== r) return
      let fin = '', mid = ''
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const t = e.results[i][0].transcript
        if (e.results[i].isFinal) fin += t; else mid += t
      }
      setInterim(mid)
      if (fin.trim()) handleRef.current?.(fin.trim())
    }
    const fail = (message) => {
      recRef.current = null
      alwaysRef.current = false
      awaitingRef.current = false
      setAlways(false)
      setState('idle')
      setError(message)
    }
    r.onerror = (e) => {
      if (recRef.current !== r || e.error === 'no-speech' || e.error === 'aborted') return
      const permission = e.error === 'not-allowed' || e.error === 'service-not-allowed'
      fail(permission
        ? 'Microphone permission is blocked. Allow the mic for this site, then try again.'
        : 'Voice recognition stopped (' + e.error + '). Try again or type your question.')
    }
    r.onend = () => {
      if (recRef.current !== r) return
      recRef.current = null
      setInterim('')
      if (busyRef.current) return
      setState('idle')
      if (alwaysRef.current) {
        restartRef.current = setTimeout(() => {
          if (alwaysRef.current) startListening()
        }, 250)
      }
    }
    recRef.current = r
    setError('')
    try {
      r.start()
    } catch {
      fail('Voice recognition could not start. Try again or type your question.')
    }
  }, [])

  const stopListening = () => {
    clearTimeout(restartRef.current)
    const recognizer = recRef.current
    recRef.current = null
    setInterim('')
    try { recognizer?.abort() } catch { /* already stopped */ }
  }


  const send = useCallback(async (message) => {
    const msg = (message || '').trim()
    if (!msg || busyRef.current) return
    busyRef.current = true
    stopListening()
    const history = logRef.current.slice(-12)
    setLog(l => [...l, { role: 'user', content: msg }])
    setState('thinking')
    let reply
    try {
      const res = await api.post('/jarvis/ask', { message: msg, history })
      reply = res.reply
    } catch (e) {
      reply = (e && e.message) ? `I couldn't reach the server just now. ${e.message}` : "I couldn't reach the server just now."
    }
    setLog(l => [...l, { role: 'assistant', content: reply }])
    await speak(reply)
    busyRef.current = false
    setState('idle')
    if (alwaysRef.current) startListening()
  }, [speak, startListening])

  const handleHeard = (text) => {
    if (!alwaysRef.current) { send(text); return }
    if (awaitingRef.current) { awaitingRef.current = false; send(text); return }
    const w = parseWake(text)
    if (!w) return                                   // not talking to Miles
    if (w.command) { send(w.command); return }
    awaitingRef.current = true
    busyRef.current = true
    stopListening()
    speak("Yeah, I'm here.").then(() => {
      busyRef.current = false
      setState('idle')
      if (alwaysRef.current) startListening()
    })
  }
  handleRef.current = handleHeard

  const brief = async () => {
    if (busyRef.current) return
    busyRef.current = true
    stopListening()
    setState('thinking')
    let text
    try { text = (await api.get('/jarvis/brief')).text } catch { text = "I couldn't pull the brief just now. Try again in a minute." }
    setLog(l => [...l, { role: 'user', content: 'Brief me.' }, { role: 'assistant', content: text }])
    await speak(text)
    busyRef.current = false
    setState('idle')
    if (alwaysRef.current) startListening()
  }

  const ask = (q) => (q === 'Brief me' ? brief() : send(q))

  const toggleAlways = () => {
    const next = !always
    setAlways(next); alwaysRef.current = next
    awaitingRef.current = false
    if (next) startListening(); else { stopListening(); setState('idle') }
  }

  const toggleMute = () => {
    const next = !muted
    setMuted(next); mutedRef.current = next
    try { localStorage.setItem(MUTE_KEY, next ? '1' : '0') } catch { /* private mode */ }
    if (next) hush()
  }

  const talk = () => {
    if (state === 'speaking') { hush(); return }
    if (state === 'listening' && !always) { stopListening(); setState('idle'); return }
    if (state === 'idle') startListening()
  }

  const talkLabel = {
    idle: always ? `Say “${WAKE_WORD}…”` : `Talk to ${WAKE_WORD}`,
    listening: always ? `Listening for “${WAKE_WORD}”` : 'Listening… tap to stop',
    thinking: 'Working on it…',
    speaking: 'Tap to stop',
  }[state]
  const statusText = { idle: 'Ready', listening: 'Listening', thinking: 'Thinking', speaking: 'Speaking' }[state]
  const voiceText = muted ? 'Voice off' : anthony === 'live' ? 'Miles video voice' : 'Device voice'
  const anthonyText = { live: 'Live', starting: 'Connecting…', unavailable: 'Not set up', failed: 'Offline', off: 'Standing by' }[anthony]

  return (
    <div className={`jv jv-${state}`}>
      <style>{CSS}</style>
      <header className="jv-top">
        <button className="jv-link" onClick={() => nav(-1)} aria-label="Back">‹ Back</button>
        <div className="jv-brand">
          <h1 className="jv-title">Miles</h1>
          <span className="jv-sub">{FULL_NAME}</span>
        </div>
        <button className="jv-link" onClick={toggleMute} aria-pressed={muted}>{muted ? 'Unmute' : 'Mute'}</button>
      </header>

      <div className="jv-status" role="status" aria-live="polite">
        <span className={`jv-pill jv-pill-${state}`}><i />{statusText}</span>
        <span className="jv-pill">{voiceText}</span>
        <span className={`jv-pill ${always ? 'jv-pill-on' : ''}`}>{always ? (state === 'listening' ? `Listening for “${WAKE_WORD}”` : 'Wake mode on · mic paused') : 'Mic off until you tap'}</span>
        <span className="jv-pill jv-pill-quiet">Live data · read-only</span>
      </div>

      <main className="jv-main">
        <section className="jv-stage" aria-label="Miles video avatar">
          <div className={`jv-screen jv-anthony-${anthony}`}>
            <video ref={videoRef} className="jv-video" autoPlay playsInline aria-label="Miles video avatar" />
            {anthony !== 'live' && (
              <div className="jv-face" aria-hidden="true">
                <span className="jv-ring r1" /><span className="jv-ring r2" /><span className="jv-ring r3" />
                <span className="jv-core" />
              </div>
            )}
            <div className="jv-nameplate"><b>Miles</b><span>{anthonyText}</span></div>
            <div className="jv-anthony-ctl">
              {(anthony === 'off' || anthony === 'failed') && avatarInfo?.available && (
                <button className="jv-chip" onClick={startAnthony}>Start Miles video</button>
              )}
              {anthony === 'live' && <button className="jv-chip" onClick={() => stopAnthony(false)}>End Miles video</button>}
            </div>
          </div>
          {anthonyNote && <p className="jv-note">{anthonyNote}</p>}

          <button className="jv-talk" onClick={talk} disabled={state === 'thinking'} aria-label={talkLabel}>
            <svg viewBox="0 0 24 24" width="30" height="30" aria-hidden="true">
              {state === 'speaking' || (state === 'listening' && !always)
                ? <rect x="7" y="7" width="10" height="10" rx="2" fill="currentColor" />
                : <path fill="currentColor" d="M12 15a3 3 0 0 0 3-3V6a3 3 0 1 0-6 0v6a3 3 0 0 0 3 3Zm5-3a1 1 0 1 1 2 0 7 7 0 0 1-6 6.92V21h3a1 1 0 1 1 0 2H8a1 1 0 1 1 0-2h3v-2.08A7 7 0 0 1 5 12a1 1 0 1 1 2 0 5 5 0 0 0 10 0Z" />}
            </svg>
            <span>{talkLabel}</span>
          </button>
          <div className="jv-row">
            <button className="jv-chip" onClick={brief} disabled={state === 'thinking'}>Brief me</button>
            <button className={`jv-chip ${always ? 'on' : ''}`} onClick={toggleAlways} disabled={!SR}
                    title={SR ? '' : 'This browser has no voice input'} aria-pressed={always}>
              {always ? 'Listen for “Miles”: on' : 'Listen for “Miles”: off'}
            </button>
          </div>
          {error && <div className="jv-err" role="alert">{error}</div>}
        </section>

        <section className="jv-panel" aria-label="Conversation with Miles">
          <div className="jv-log">
            {log.length === 0 && (
              <div className="jv-hint">
                <p>Hey Mike. Ask about recent replies, booked appointments, or a family in EvoSys. I can talk through other topics, too.</p>
                <div className="jv-sugg">
                  {SUGGESTIONS.map(q => (
                    <button key={q} className="jv-chip" onClick={() => ask(q)} disabled={state === 'thinking'}>{q}</button>
                  ))}
                </div>
                <small>I only look things up for now. Sending, booking, PC and home control come in later steps.</small>
              </div>
            )}
            {log.map((m, i) => (
              <div key={i} className={`jv-msg ${m.role === 'user' ? 'me' : 'him'}`}>{m.content}</div>
            ))}
            {interim && <div className="jv-msg me jv-interim">{interim}</div>}
            <div ref={endRef} />
          </div>
          <form className="jv-type" onSubmit={e => { e.preventDefault(); send(typed); setTyped('') }}>
            <input value={typed} onChange={e => setTyped(e.target.value)} placeholder="Type to Miles…" aria-label="Type to Miles" />
            <button className="jv-send" type="submit" disabled={!typed.trim() || state === 'thinking'}>Send</button>
          </form>
        </section>
      </main>
    </div>
  )
}

const CSS = `
.jv{--bg:#040812;--panel:#081224;--line:#1c3157;--text:#e6eefc;--dim:#93a7cb;--blue:#2f8cff;--cyan:#7fc4ff;--green:#19d67c;--red:#ff3d71;
  min-height:100vh;min-height:100dvh;color:var(--text);display:flex;flex-direction:column;
  background:radial-gradient(1200px 700px at 30% 30%,#0b2346 0%,#060d1e 55%,var(--bg) 100%);
  font-family:system-ui,-apple-system,"Segoe UI",sans-serif}
.jv *{box-sizing:border-box}
.jv-top{display:flex;align-items:center;justify-content:space-between;padding:14px 20px 6px;padding-top:max(14px,env(safe-area-inset-top))}
.jv-brand{display:flex;flex-direction:column;align-items:center;gap:2px;text-align:center;min-width:0}
.jv-title{margin:0;font-weight:700;letter-spacing:.18em;text-transform:uppercase;color:var(--cyan);font-size:17px}
.jv-sub{font-size:11px;color:var(--dim);letter-spacing:.02em;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:62vw}
.jv-link{background:none;border:0;color:var(--dim);font-size:14px;cursor:pointer;padding:8px;border-radius:8px}
.jv-link:hover{color:var(--text)}
.jv-status{display:flex;gap:8px;justify-content:center;flex-wrap:wrap;padding:4px 16px 10px}
.jv-pill{display:inline-flex;align-items:center;gap:6px;font-size:12px;color:var(--dim);border:1px solid var(--line);
  background:rgba(8,18,36,.7);border-radius:999px;padding:4px 10px;white-space:nowrap}
.jv-pill i{width:7px;height:7px;border-radius:50%;background:var(--green);display:inline-block}
.jv-pill-listening i{background:var(--red);animation:jvBlink 1s infinite}
.jv-pill-thinking i{background:#f5a623}
.jv-pill-speaking i{background:var(--cyan)}
.jv-pill-on{color:#b9f5d6;border-color:#19d67c55}
.jv-pill-quiet{opacity:.75}
.jv-main{flex:1;display:grid;grid-template-columns:minmax(0,1.15fr) minmax(0,1fr);gap:20px;padding:8px 20px 20px;
  max-width:1280px;width:100%;margin:0 auto;min-height:0}
.jv-stage{display:flex;flex-direction:column;align-items:center;gap:14px;min-width:0}
.jv-screen{position:relative;width:100%;aspect-ratio:16/10;border-radius:22px;overflow:hidden;border:1px solid var(--line);
  background:radial-gradient(circle at 50% 45%,#0f2a52 0%,#071228 60%,#050b19 100%);box-shadow:0 20px 60px rgba(0,0,0,.45)}
.jv-video{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;opacity:0;transition:opacity .4s}
.jv-anthony-live .jv-video{opacity:1}
.jv-face{position:absolute;inset:0;display:grid;place-items:center}
.jv-face>*{grid-area:1/1}
.jv-ring{border-radius:50%;border:2px solid rgba(127,196,255,.25)}
.jv-ring.r1{width:62%;aspect-ratio:1;max-width:300px}
.jv-ring.r2{width:46%;aspect-ratio:1;max-width:222px;border-color:rgba(127,196,255,.4)}
.jv-ring.r3{width:32%;aspect-ratio:1;max-width:156px;border-color:rgba(127,196,255,.6)}
.jv-core{width:20%;aspect-ratio:1;max-width:98px;border-radius:50%;
  background:radial-gradient(circle at 40% 35%,#d4efff,#3aa0ff 45%,#0a4fb3 100%);box-shadow:0 0 30px #2f8cff,0 0 80px rgba(47,140,255,.45)}
.jv-listening .jv-ring{animation:jvPulse 1.6s ease-out infinite}
.jv-listening .r2{animation-delay:.3s}.jv-listening .r3{animation-delay:.6s}
.jv-thinking .jv-ring{border-style:dashed;animation:jvSpin 3s linear infinite}
.jv-thinking .r2{animation-direction:reverse}
.jv-speaking .jv-core{animation:jvTalk .45s ease-in-out infinite alternate}
.jv-nameplate{position:absolute;left:16px;bottom:14px;display:flex;flex-direction:column;gap:2px;
  background:rgba(4,8,18,.6);backdrop-filter:blur(6px);border:1px solid var(--line);border-radius:12px;padding:8px 12px}
.jv-nameplate b{font-size:15px;letter-spacing:.04em}
.jv-nameplate span{font-size:12px;color:var(--dim)}
.jv-anthony-ctl{position:absolute;right:14px;bottom:14px}
.jv-note{margin:-4px 0 0;color:var(--dim);font-size:13px;text-align:center}
.jv-talk{display:flex;align-items:center;justify-content:center;gap:12px;width:min(100%,420px);min-height:68px;
  border:0;border-radius:999px;cursor:pointer;color:#fff;font-size:19px;font-weight:600;letter-spacing:.02em;
  background:linear-gradient(180deg,#3d9bff,#0a63d8);box-shadow:0 10px 30px rgba(47,140,255,.45),inset 0 1px 0 rgba(255,255,255,.25);
  transition:transform .12s,box-shadow .2s}
.jv-talk:hover{transform:translateY(-1px)}
.jv-talk:active{transform:scale(.98)}
.jv-talk:focus-visible,.jv-chip:focus-visible,.jv-send:focus-visible,.jv-link:focus-visible{outline:3px solid var(--cyan);outline-offset:3px}
.jv-listening .jv-talk{background:linear-gradient(180deg,#ff5c86,#d61c52);box-shadow:0 10px 30px rgba(255,61,113,.45)}
.jv-speaking .jv-talk{background:linear-gradient(180deg,#1f3a66,#12264a);box-shadow:none}
.jv-talk:disabled{opacity:.6;cursor:default;transform:none}
.jv-row{display:flex;gap:8px;flex-wrap:wrap;justify-content:center}
.jv-chip{background:rgba(13,26,51,.9);color:var(--text);border:1px solid #23406e;border-radius:999px;padding:9px 16px;font-size:14px;cursor:pointer}
.jv-chip:hover{border-color:var(--blue)}
.jv-chip.on{background:#0f3d2a;border-color:var(--green);color:#b9f5d6}
.jv-chip:disabled{opacity:.45;cursor:default}
.jv-err{color:var(--red);font-size:13px;text-align:center;max-width:460px}
.jv-panel{display:flex;flex-direction:column;min-width:0;min-height:0;border:1px solid var(--line);border-radius:22px;
  background:rgba(6,13,30,.75);overflow:hidden;max-height:calc(100dvh - 150px)}
.jv-log{flex:1;overflow-y:auto;padding:18px;display:flex;flex-direction:column;gap:10px;min-height:220px}
.jv-hint{margin:auto 0;text-align:center;color:var(--dim)}
.jv-hint p{margin:0 0 14px;font-size:16px;color:var(--text)}
.jv-hint small{display:block;margin-top:16px;font-size:12px;opacity:.8}
.jv-sugg{display:flex;flex-wrap:wrap;gap:8px;justify-content:center}
.jv-msg{max-width:88%;padding:10px 14px;border-radius:16px;line-height:1.45;font-size:15px;white-space:pre-wrap}
.jv-msg.me{align-self:flex-end;background:#087cff;color:#fff;border-bottom-right-radius:4px}
.jv-msg.him{align-self:flex-start;background:#0d1a33;border:1px solid var(--line);border-bottom-left-radius:4px}
.jv-interim{opacity:.6}
.jv-type{display:flex;gap:8px;padding:12px;border-top:1px solid var(--line);background:rgba(4,8,18,.6)}
.jv-type input{flex:1;min-width:0;background:var(--panel);border:1px solid #23406e;border-radius:999px;color:var(--text);padding:12px 16px;font-size:16px;outline:none}
.jv-type input:focus{border-color:var(--blue)}
.jv-send{background:var(--blue);color:#fff;border:0;border-radius:999px;padding:0 20px;font-size:15px;font-weight:600;cursor:pointer}
.jv-send:disabled{opacity:.45;cursor:default}
@media (max-width:860px){
  .jv-main{grid-template-columns:1fr;padding:4px 14px 0;gap:14px}
  .jv-screen{aspect-ratio:4/3;max-height:42vh}
  .jv-talk{min-height:62px;font-size:18px}
  .jv-panel{max-height:none;border-radius:18px 18px 0 0;border-bottom:0}
  .jv-log{min-height:160px}
  .jv-type{position:sticky;bottom:0;padding-bottom:max(12px,env(safe-area-inset-bottom))}
}
@media (prefers-reduced-motion:reduce){.jv *{animation:none!important;transition:none!important}}
@keyframes jvPulse{0%{transform:scale(.92);opacity:1}100%{transform:scale(1.18);opacity:0}}
@keyframes jvSpin{to{transform:rotate(360deg)}}
@keyframes jvTalk{from{transform:scale(.9)}to{transform:scale(1.1)}}
@keyframes jvBlink{50%{opacity:.3}}
`
