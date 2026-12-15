/*
 * J.A.R.V.I.S. — the owner's personal voice assistant (step 1: read-only).
 *
 * Owner-only (GodRoute). Talk with the mic button, or turn on "Always listening"
 * and say "Jarvis, ..." on a PC. Answers come back out loud using the device's
 * own built-in voice (no paid voice service, the owner's choice). It only looks
 * things up in this step; it sends and changes nothing.
 *
 * Speech recognition is the browser's own (Chrome/Edge on PC, Safari on iPhone).
 * Where it doesn't exist, the text box still works.
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../api/client'

const WAKE = /\b(jarvis|travis|jervis|jarvas)\b[\s,.!?]*/i
const SR = typeof window !== 'undefined' ? (window.SpeechRecognition || window.webkitSpeechRecognition) : null
const MUTE_KEY = 'jarvis.muted'

function pickVoice() {
  const vs = window.speechSynthesis ? window.speechSynthesis.getVoices() : []
  const gb = vs.filter(v => /en-GB/i.test(v.lang))
  return gb.find(v => /male|daniel|george|arthur|ryan|thomas/i.test(v.name)) || gb[0]
    || vs.find(v => /en-US/i.test(v.lang)) || null
}

function readMuted() {
  try { return localStorage.getItem(MUTE_KEY) === '1' } catch { return false }
}

export default function Jarvis() {
  const nav = useNavigate()
  const [log, setLog] = useState([])            // {role, content}
  const [state, setState] = useState('idle')    // idle | listening | thinking | speaking
  const [interim, setInterim] = useState('')
  const [typed, setTyped] = useState('')
  const [always, setAlways] = useState(false)
  const [muted, setMuted] = useState(readMuted)
  const [error, setError] = useState('')
  const recRef = useRef(null)
  const alwaysRef = useRef(false)
  const busyRef = useRef(false)
  const awaitingRef = useRef(false)              // said just "Jarvis" - next phrase is the command
  const logRef = useRef([])
  const endRef = useRef(null)
  const handleRef = useRef(null)                // latest handleHeard, so the recognizer never calls a stale one

  useEffect(() => { logRef.current = log; endRef.current?.scrollIntoView({ behavior: 'smooth' }) }, [log])
  useEffect(() => { alwaysRef.current = always }, [always])
  useEffect(() => {
    if (window.speechSynthesis) window.speechSynthesis.onvoiceschanged = () => {}
    return () => { try { recRef.current?.abort() } catch { /* already stopped */ } window.speechSynthesis?.cancel() }
  }, [])

  const speak = useCallback((text) => new Promise(resolve => {
    if (muted || !window.speechSynthesis || !text) return resolve()
    window.speechSynthesis.cancel()
    const u = new SpeechSynthesisUtterance(text)
    const v = pickVoice()
    if (v) { u.voice = v; u.lang = v.lang }
    u.rate = 1.03
    u.onend = resolve
    u.onerror = resolve
    setState('speaking')
    window.speechSynthesis.speak(u)
  }), [muted])

  const startListening = useCallback(() => {
    if (!SR) { setError('Voice input is not available in this browser. Type below instead.'); return }
    try { recRef.current?.abort() } catch { /* not running */ }
    const r = new SR()
    r.lang = 'en-US'
    r.interimResults = true
    r.continuous = alwaysRef.current
    r.onresult = (e) => {
      let fin = '', mid = ''
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const t = e.results[i][0].transcript
        if (e.results[i].isFinal) fin += t; else mid += t
      }
      setInterim(mid)
      if (fin.trim()) handleRef.current?.(fin.trim())
    }
    r.onerror = (e) => {
      if (e.error === 'not-allowed' || e.error === 'service-not-allowed') {
        setError('Microphone permission is blocked. Allow the mic for this site, then try again.')
        setAlways(false); alwaysRef.current = false
      }
    }
    r.onend = () => {
      setInterim('')
      // Always-listening restarts itself unless Jarvis is busy talking.
      if (alwaysRef.current && !busyRef.current) {
        setTimeout(() => { if (alwaysRef.current && !busyRef.current) startListening() }, 250)
      } else if (!busyRef.current) setState('idle')
    }
    recRef.current = r
    setError('')
    setState('listening')
    try { r.start() } catch { /* already started */ }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const stopListening = () => { try { recRef.current?.abort() } catch { /* not running */ } }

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
      reply = (e && e.message) ? `I hit a problem reaching the server, sir. ${e.message}` : 'I hit a problem reaching the server, sir.'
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
    const m = text.match(WAKE)
    if (!m) return                                   // not talking to Jarvis
    const rest = text.slice(m.index + m[0].length).trim()
    if (rest) { send(rest); return }
    awaitingRef.current = true
    busyRef.current = true
    stopListening()
    speak('Yes, sir?').then(() => { busyRef.current = false; startListening() })
  }

  handleRef.current = handleHeard

  const brief = async () => {
    if (busyRef.current) return
    busyRef.current = true
    stopListening()
    setState('thinking')
    let text
    try { text = (await api.get('/jarvis/brief')).text } catch { text = 'I could not pull the brief, sir.' }
    setLog(l => [...l, { role: 'user', content: 'Brief me.' }, { role: 'assistant', content: text }])
    await speak(text)
    busyRef.current = false
    setState('idle')
    if (alwaysRef.current) startListening()
  }

  const toggleAlways = () => {
    const next = !always
    setAlways(next); alwaysRef.current = next
    awaitingRef.current = false
    if (next) startListening(); else { stopListening(); setState('idle') }
  }

  const toggleMute = () => {
    const next = !muted
    setMuted(next)
    try { localStorage.setItem(MUTE_KEY, next ? '1' : '0') } catch { /* private mode */ }
    if (next) window.speechSynthesis?.cancel()
  }

  const micTap = () => {
    if (state === 'speaking') { window.speechSynthesis?.cancel(); return }
    if (state === 'listening' && !always) { stopListening(); return }
    if (state === 'idle') startListening()
  }

  const label = {
    idle: always ? 'Say "Jarvis…"' : 'Tap to talk',
    listening: always ? 'Listening for "Jarvis"' : 'Listening…',
    thinking: 'Working on it…',
    speaking: 'Tap to stop',
  }[state]

  return (
    <div className="jv">
      <style>{CSS}</style>
      <header className="jv-top">
        <button className="jv-link" onClick={() => nav(-1)} aria-label="Back">‹ Back</button>
        <div className="jv-title">J.A.R.V.I.S.</div>
        <button className="jv-link" onClick={toggleMute}>{muted ? 'Voice off' : 'Voice on'}</button>
      </header>

      <div className="jv-log">
        {log.length === 0 && (
          <div className="jv-hint">
            Try: “Brief me”, “Any hot replies at Restland?”, “What's booked tomorrow?”,
            “Look up the Smith family”.
            <div className="jv-small">I can look things up for now. Sending, booking, PC and home control come next.</div>
          </div>
        )}
        {log.map((m, i) => (
          <div key={i} className={`jv-msg ${m.role === 'user' ? 'me' : 'him'}`}>{m.content}</div>
        ))}
        {interim && <div className="jv-msg me jv-interim">{interim}</div>}
        <div ref={endRef} />
      </div>

      <div className="jv-controls">
        <button className={`jv-orb jv-${state}`} onClick={micTap} aria-label={label}>
          <span className="jv-ring r1" /><span className="jv-ring r2" /><span className="jv-core" />
        </button>
        <div className="jv-state">{label}</div>
        {error && <div className="jv-err">{error}</div>}
        <div className="jv-row">
          <button className="jv-btn" onClick={brief} disabled={state === 'thinking'}>Brief me</button>
          <button className={`jv-btn ${always ? 'on' : ''}`} onClick={toggleAlways} disabled={!SR}>
            {always ? 'Always listening: ON' : 'Always listening: OFF'}
          </button>
        </div>
        <form className="jv-type" onSubmit={e => { e.preventDefault(); send(typed); setTyped('') }}>
          <input value={typed} onChange={e => setTyped(e.target.value)} placeholder="Or type to Jarvis…" />
          <button className="jv-btn" type="submit" disabled={!typed.trim() || state === 'thinking'}>Send</button>
        </form>
      </div>
    </div>
  )
}

const CSS = `
.jv{min-height:100vh;min-height:100dvh;background:radial-gradient(ellipse at 50% 85%,#0b2346 0%,#060d1e 55%,#040812 100%);
  color:#e6eefc;display:flex;flex-direction:column;font-family:system-ui,-apple-system,Segoe UI,sans-serif}
.jv-top{display:flex;align-items:center;justify-content:space-between;padding:14px 16px;padding-top:max(14px,env(safe-area-inset-top))}
.jv-title{font-weight:700;letter-spacing:.32em;color:#7fc4ff;font-size:15px}
.jv-link{background:none;border:0;color:#9fb3d6;font-size:14px;cursor:pointer;padding:6px}
.jv-log{flex:1;overflow-y:auto;padding:8px 16px 16px;display:flex;flex-direction:column;gap:10px;max-width:760px;width:100%;margin:0 auto;box-sizing:border-box}
.jv-hint{color:#9fb3d6;text-align:center;margin-top:18vh;line-height:1.6;font-size:15px}
.jv-small{font-size:12px;opacity:.7;margin-top:10px}
.jv-msg{max-width:85%;padding:10px 14px;border-radius:16px;line-height:1.45;font-size:15px;white-space:pre-wrap}
.jv-msg.me{align-self:flex-end;background:#087cff;color:#fff;border-bottom-right-radius:4px}
.jv-msg.him{align-self:flex-start;background:#0d1a33;border:1px solid #1c3157;border-bottom-left-radius:4px}
.jv-interim{opacity:.6}
.jv-controls{display:flex;flex-direction:column;align-items:center;gap:10px;padding:12px 16px;padding-bottom:max(18px,env(safe-area-inset-bottom))}
.jv-orb{position:relative;width:108px;height:108px;border-radius:50%;border:0;background:transparent;cursor:pointer;padding:0}
.jv-core{position:absolute;inset:26px;border-radius:50%;background:radial-gradient(circle at 40% 35%,#bfe6ff,#3aa0ff 45%,#0a4fb3 100%);
  box-shadow:0 0 24px #2f8cff,0 0 60px rgba(47,140,255,.45);transition:transform .3s}
.jv-ring{position:absolute;inset:0;border-radius:50%;border:2px solid rgba(127,196,255,.35)}
.jv-ring.r2{inset:12px;border-color:rgba(127,196,255,.55)}
.jv-listening .jv-ring{animation:jvPulse 1.4s ease-out infinite}
.jv-listening .r2{animation-delay:.35s}
.jv-thinking .jv-ring{border-style:dashed;animation:jvSpin 2.2s linear infinite}
.jv-thinking .r2{animation-direction:reverse}
.jv-speaking .jv-core{animation:jvTalk .45s ease-in-out infinite alternate}
.jv-state{color:#9fb3d6;font-size:13px;min-height:16px}
.jv-err{color:#ff3d71;font-size:13px;text-align:center;max-width:420px}
.jv-row{display:flex;gap:8px;flex-wrap:wrap;justify-content:center}
.jv-btn{background:#0d1a33;color:#e6eefc;border:1px solid #23406e;border-radius:999px;padding:9px 16px;font-size:14px;cursor:pointer}
.jv-btn.on{background:#0f3d2a;border-color:#19d67c;color:#b9f5d6}
.jv-btn:disabled{opacity:.45;cursor:default}
.jv-type{display:flex;gap:8px;width:100%;max-width:560px}
.jv-type input{flex:1;background:#081224;border:1px solid #23406e;border-radius:999px;color:#e6eefc;padding:10px 14px;font-size:16px;outline:none}
@keyframes jvPulse{0%{transform:scale(.9);opacity:1}100%{transform:scale(1.25);opacity:0}}
@keyframes jvSpin{to{transform:rotate(360deg)}}
@keyframes jvTalk{from{transform:scale(.92)}to{transform:scale(1.08)}}
`
