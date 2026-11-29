// VOLT Marketing applicant API client (#535).
//
// Separate from api/client.js on purpose: an applicant login (role volt_rep) is
// fenced on the server to /volt/rep/* and must never share a token slot, a
// workspace header or a redirect with a staff session in the same browser.
import { useEffect } from 'react'
import { API_BASE } from '../../api/client'

export const VOLT_TITLE = 'VOLT Marketing'

/**
 * The browser tab reads "VOLT Marketing" on every VOLT screen (portal, sign-in,
 * dashboard, applications, operations). The app shell applies brand/theme
 * titles after its own requests return, sometimes after this screen mounted,
 * so the title is watched and put back while VOLT is showing, and the previous
 * title is restored when the person leaves VOLT for another program.
 */
// title: the tab title to keep; null leaves the title to the page around it.
export function useVoltTitle(title = VOLT_TITLE) {
  useEffect(() => {
    if (typeof document === 'undefined' || !title) return undefined
    const previous = document.title === title ? '' : document.title
    const apply = () => { if (document.title !== title) document.title = title }
    apply()
    let el = document.querySelector('title')
    if (!el) { el = document.createElement('title'); document.head.appendChild(el); apply() }
    const obs = typeof MutationObserver !== 'undefined' ? new MutationObserver(apply) : null
    if (obs) obs.observe(el, { childList: true, characterData: true, subtree: true })
    return () => { if (obs) obs.disconnect(); if (previous) document.title = previous }
  }, [title])
}

export const SLUG = 'volt-marketing'
const KEY = 'af_volt_token'

export function voltToken() {
  try { return localStorage.getItem(KEY) } catch { return null }
}
export function setVoltToken(t) {
  try { if (t) localStorage.setItem(KEY, t); else localStorage.removeItem(KEY) } catch { /* private window */ }
}

export class VoltError extends Error {
  constructor(message, status, detail) { super(message); this.status = status; this.detail = detail }
}

async function call(path, { method = 'GET', body, form, auth = true, blob = false } = {}) {
  const headers = {}
  const t = voltToken()
  if (auth && t) headers.Authorization = `Bearer ${t}`
  let payload
  if (form) payload = form
  else if (body !== undefined) { headers['Content-Type'] = 'application/json'; payload = JSON.stringify(body) }
  let res
  for (let attempt = 0; attempt < 3; attempt += 1) {
    try {
      res = await fetch(`${API_BASE}${path}`, { method, headers, body: payload })
      break
    } catch {
      if (attempt === 2) throw new VoltError('We could not reach VOLT. Check your connection and try again.', 0)
      await new Promise((r) => setTimeout(r, 2500))
    }
  }
  if (res.status === 401 && auth) { setVoltToken(null) }
  if (!res.ok) {
    const data = await res.json().catch(() => ({}))
    const d = data.detail
    const msg = typeof d === 'string' ? d : (d && d.message) || (Array.isArray(d) ? 'Please check the form.' : 'Something went wrong. Please try again.')
    throw new VoltError(msg, res.status, typeof d === 'object' ? d : null)
  }
  if (blob) return res.blob()
  return res.status === 204 ? null : res.json()
}

const pub = (p) => `/volt/public/${SLUG}${p}`
const rep = (p) => `/volt/rep/${SLUG}${p}`

export const volt = {
  portal: () => call(pub(''), { auth: false }),
  register: (body) => call(pub('/register'), { method: 'POST', body, auth: false }),
  login: (body) => call(pub('/login'), { method: 'POST', body, auth: false }),
  talentSignup: (body) => call(pub('/talent-pool'), { method: 'POST', body, auth: false }),
  leadConfig: () => call(pub('/leads/config'), { auth: false }),
  submitLead: (body) => call(pub('/leads'), { method: 'POST', body, auth: false }),
  saveHiring: (body) => call(rep('/hiring-profile'), { method: 'PUT', body }),
  me: () => call(rep('/me')),
  createProfile: (body) => call(rep('/profile'), { method: 'POST', body }),
  updateProfile: (body) => call(rep('/profile'), { method: 'PATCH', body }),
  startApplication: (body) => call(rep('/applications'), { method: 'POST', body }),
  application: (id) => call(rep(`/applications/${id}`)),
  saveAnswers: (id, answers) => call(rep(`/applications/${id}/answers`), { method: 'PUT', body: { answers } }),
  submit: (id) => call(rep(`/applications/${id}/submit`), { method: 'POST', body: {} }),
  upload: (form) => call(rep('/documents'), { method: 'POST', form }),
  file: (id) => call(rep(`/documents/${id}/file`), { blob: true }),
  zoomTimes: (id) => call(rep(`/applications/${id}/zoom-times`)),
  bookZoom: (id, sessionId) => call(rep(`/applications/${id}/zoom-booking`), { method: 'POST', body: { session_id: sessionId } }),
  cancelZoom: (id) => call(rep(`/applications/${id}/zoom-booking/cancel`), { method: 'POST', body: {} }),
  continueOnboarding: (id) => call(rep(`/applications/${id}/onboarding/continue`), { method: 'POST', body: {} }),
  logout: () => call('/auth/logout', { method: 'POST', body: {} }).catch(() => null),
}

export function uploadKey() {
  const a = new Uint8Array(12)
  ;(window.crypto || window.msCrypto).getRandomValues(a)
  return Array.from(a, (b) => b.toString(16).padStart(2, '0')).join('')
}

export const fmtDateTime = (iso) => (iso ? new Date(iso).toLocaleString('en-US', { dateStyle: 'medium', timeStyle: 'short' }) : '')
export const fmtDate = (iso) => (iso ? new Date(iso).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' }) : '')

/** "Tue, Dec 1, 6:30 PM CST" in the viewer's own zone, plus the session's zone if different. */
export function sessionTime(iso, tz) {
  if (!iso) return ''
  const d = new Date(iso)
  const mine = d.toLocaleString('en-US', { weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit', timeZoneName: 'short' })
  let theirs = ''
  try {
    const local = Intl.DateTimeFormat().resolvedOptions().timeZone
    if (tz && tz !== local) {
      theirs = d.toLocaleString('en-US', { hour: 'numeric', minute: '2-digit', timeZone: tz, timeZoneName: 'short' })
    }
  } catch { /* old browser */ }
  return theirs ? `${mine} (${theirs})` : mine
}
