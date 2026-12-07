// Restland BookIT — screens. Data comes only from /restland-bookit/*, which is
// already scoped on the server to what this login may see.
import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { api } from '../../api/client'
import { useBk } from './BookitApp'
import { saveReviewFlow } from './saveFlow'
import { AreaChart, Bars, Empty, Icon, Kpi, Network, Skeleton, fmtDate, fmtStamp, fmtTime, label, newKey, num, pct, usd } from './ui'

const R = '/restland-bookit'

function useData(path, deps = []) {
  const { tick, say } = useBk()
  const [data, setData] = useState(null)
  const [error, setError] = useState(null)
  useEffect(() => {
    if (!path) return undefined
    let live = true
    const ctl = typeof AbortController !== 'undefined' ? new AbortController() : null
    api.get(path, ctl ? { signal: ctl.signal } : {}).then(d => { if (live) { setData(d); setError(null) } })
      .catch(e => { if (live) { setError(e.message || 'Could not load'); if (!data) say(e.message || 'Could not load', true) } })
    return () => { live = false; if (ctl) ctl.abort() }
  }, [path, tick, ...deps])                                    // eslint-disable-line react-hooks/exhaustive-deps
  return [data, error, setData]
}

async function send(fn, say, ok) {
  try { const r = await fn(); if (ok) say(ok); return r } catch (e) { say(e.message || 'That did not save', true); return null }
}

const today = () => new Date().toLocaleDateString('en-CA', { timeZone: 'America/Chicago' })

// ── search (only the caller's own records come back from the server) ────────

export function Search() {
  const { go } = useBk()
  const [q, setQ] = useState('')
  const [work, setWork] = useState(null)
  const [open, setOpen] = useState(false)
  useEffect(() => {
    if (!q) return undefined
    const t = setTimeout(() => { if (!work) api.get(R + '/work').then(setWork).catch(() => {}) }, 300)
    return () => clearTimeout(t)
  }, [q])                                                     // eslint-disable-line react-hooks/exhaustive-deps
  const hits = useMemo(() => {
    if (!work || q.length < 2) return []
    const s = q.toLowerCase()
    const m = x => [x.family, x.phone, x.email].some(v => (v || '').toLowerCase().includes(s))
    return [...work.appointments.filter(m).map(a => ({ ...a, kind: 'appointment' })),
            ...work.follow_ups.filter(m).map(f => ({ ...f, kind: 'follow-up' }))].slice(0, 12)
  }, [work, q])
  return (
    <div className="bk-search">
      <Icon name="search" />
      <input value={q} placeholder="Search your families" aria-label="Search your families"
             onChange={e => { setQ(e.target.value); setOpen(true) }} onBlur={() => setTimeout(() => setOpen(false), 200)} />
      {open && hits.length > 0 && <div className="bk-results">{hits.map(h => (
        <button key={h.kind + h.id} onMouseDown={() => { setQ(''); go((h.kind === 'appointment' ? 'appointments' : 'follow-ups') + '?open=' + encodeURIComponent(h.id)) }}>
          <b>{h.family}</b> <span className="faint">· {h.kind}{h.date ? ' · ' + fmtDate(h.date) : ''}</span>
        </button>))}</div>}
    </div>
  )
}

function openParam() { try { return new URLSearchParams(window.location.search).get('open') } catch { return null } }

// ── My Day ──────────────────────────────────────────────────────────────────


// Filters and buttons go top right, beside the page title (owner's preview).
export function Toolbar({ children }) {
  const { toolbar } = useBk()
  return toolbar ? createPortal(<div className="bk-actions">{children}</div>, toolbar) : <div className="bk-bar">{children}</div>
}

const isDue = s => /^(Due|Needs|Overdue)/.test(s || '')
export function Pill({ children }) { return <span className={'bk-pill' + (isDue(children) ? ' due' : /^No-?Show|Cancel/.test(children || '') ? ' err' : '')}>{children}</span> }

// One appointment line: "Wed, Nov 25 · 10:00 AM" / family / how · advisor, then status + Open.
export function ApptRow({ a, onOpen, showWho }) {
  return (
    <div className="bk-line">
      <div style={{ minWidth: 0 }}><div className="time">{fmtDate(a.date, { weekday: 'short', month: 'short', day: 'numeric' })} · {fmtTime(a.time)}</div>
        <strong>{a.family}</strong><p className="muted">{a.how}{showWho && a.assigned ? ' · ' + a.assigned : ''}{a.saving ? ' · Saving…' : ''}</p></div>
      <div className="bk-actions"><Pill>{a.outcome || a.status}</Pill><ApptButtons a={a} onOpen={onOpen} /></div>
    </div>
  )
}

// One follow-up: family + status, why · advisor, what they said, Review follow-up.
export function FuRow({ f, onOpen, showWho, t }) {
  const late = f.open && f.follow_up_on && f.follow_up_on < t
  const st = !f.open ? (f.status || 'Done') : late ? 'Overdue' : f.due_now ? 'Due now'
    : (f.why || '').startsWith('Needs a person') ? 'Needs a person' : f.follow_up_on ? 'Follow up ' + fmtDate(f.follow_up_on, { month: 'short', day: 'numeric' }) : 'Waiting'
  return (
    <div className="bk-line col">
      <div className="bk-line flat"><strong>{f.family}</strong><Pill>{st}</Pill></div>
      <p className="muted">{(f.why || 'Follow-up').split('\n')[0]}{showWho && f.assigned ? ' · ' + f.assigned : ''}</p>
      {f.said && <p className="said">{f.said.length > 220 ? f.said.slice(0, 220) + '…' : f.said}</p>}
      <div className="bk-actions"><button className="bk-btn" onClick={() => onOpen(f.id)}>Review follow-up</button></div>
    </div>
  )
}

// ── visit types (owner, Nov 26): one label and color everywhere ─────────────
export const VISIT = {
  onsite: ['Onsite Visit', 'onsite'], call: ['Call In', 'call'],
  offsite: ['Offsite Visit', 'offsite'], unknown: ['Type Unspecified', 'unknown'],
}
export function VisitTag({ v }) { const [l, c] = VISIT[v] || VISIT.unknown; return <span className={'bk-kind ' + c}>{l}</span> }

// Follow-up urgency for the advisor (owner, Nov 26 SS1/SS4) - not sales
// interest. Hot: overdue or an urgent unresolved issue. Warm: due now/today
// or a new reply that needs a person. Cool: upcoming or waiting on the family.
// Closed follow-ups show their real status instead. Same rules everywhere;
// "Overdue" here and the "N overdue" counts use the same Central-time date.
const URGENT = /urgent|upset|complain|angry|emergency|asap|frustrat/i
export function urgency(f, t) {
  if (!f.open) return null
  if (f.follow_up_on && f.follow_up_on < t) return { c: 'hot', l: 'Hot', why: 'Overdue', r: 0, k: f.follow_up_on }
  if (URGENT.test(f.why || '')) return { c: 'hot', l: 'Hot', why: 'Urgent', r: 1, k: f.added || '' }
  if (f.new_reply) return { c: 'warm', l: 'Warm', why: 'New reply', r: 2, k: f.family_at || '' }
  if (f.due_now || f.follow_up_on === t) return { c: 'warm', l: 'Warm', why: f.follow_up_on === t ? 'Due today' : 'Due now', r: 3, k: f.follow_up_on || f.added || '' }
  return { c: 'cool', l: 'Cool', why: f.follow_up_on ? 'Follow up ' + fmtDate(f.follow_up_on, { month: 'short', day: 'numeric' }) : 'Waiting on family', r: 4, k: f.follow_up_on || '9999' }
}
export const isOverdue = (f, t) => !!(f.open && f.follow_up_on && f.follow_up_on < t)
export function byUrgency(list, t) {
  return [...list].sort((x, y) => {
    const a = urgency(x, t) || { r: 9, k: '' }, b = urgency(y, t) || { r: 9, k: '' }
    return a.r - b.r || (a.r === 2 ? b.k.localeCompare(a.k) : a.k.localeCompare(b.k)) || String(x.family).localeCompare(String(y.family))
  })
}
export function Urgency({ f, t }) {
  const u = urgency(f, t)
  if (!u) return <Pill>{f.status === 'Open' ? 'Done' : (f.status || 'Done')}</Pill>
  return <span className={'bk-urg ' + u.c} title={u.why}><span className="bars"><i /><i /><i /></span>{u.l}<small>{u.why}</small></span>
}
// "Nov 26 · 4:18 PM" from a Central "YYYY-MM-DDTHH:MM".
export function ctStamp(s) {
  if (!s) return ''
  const [d, tm] = String(s).split('T')
  return fmtDate(d, { month: 'short', day: 'numeric' }) + (tm ? ' · ' + fmtTime(tm.slice(0, 5)) : '')
}
function nextAction(f) {
  if (f.open && f.new_reply) return 'New reply · Reply'
  if (!f.open && f.fu_result) return f.fu_result
  return (f.why || 'Follow-up').split('\n')[0]
}
// Compact follow-up rows: family / next action, urgency, last activity (CT).
export function FuTable({ rows, t, onOpen, showWho }) {
  return (
    <div className="bk-scroll"><table className="bk-compact bk-futable"><thead><tr><th>Family / next action</th><th>Urgency</th><th>Last activity (CT)</th>
      {showWho && <th>Advisor</th>}<th /></tr></thead>
      <tbody>{rows.map(f => <tr key={f.id} className={f.new_reply ? 'unread' : ''}>
        <td data-l="Family"><b>{f.family}</b>{f.new_reply && <span className="bk-newdot" title="New reply">New reply</span>}
          <div className="sub">{nextAction(f)}</div></td>
        <td data-l="Urgency"><Urgency f={f} t={t} /></td>
        <td data-l="Last activity">{f.activity ? <>{ctStamp(f.activity.at)}<div className="sub">{f.activity.kind}</div></> : <span className="muted">No activity recorded</span>}</td>
        {showWho && <td data-l="Advisor">{f.assigned || '—'}</td>}
        <td className="act"><button className="bk-btn sm" onClick={() => onOpen(f.id)}>Review</button></td></tr>)}</tbody></table></div>
  )
}

function Pager({ page, size, total, set }) {
  if (total <= size) return total ? <div className="bk-pager"><span className="muted">Showing {num(total)} of {num(total)}</span></div> : null
  const pages = Math.ceil(total / size)
  return (
    <div className="bk-pager"><span className="muted">Showing {num(page * size + 1)}–{num(Math.min(total, page * size + size))} of {num(total)}</span>
      <div className="bk-actions"><button className="bk-btn" disabled={page === 0} onClick={() => set(page - 1)}>‹ Previous</button>
        <span className="muted">Page {page + 1} of {pages}</span>
        <button className="bk-btn" disabled={page >= pages - 1} onClick={() => set(page + 1)}>Next ›</button></div></div>
  )
}
function useStored(key, init) {
  const [st, setSt] = useState(() => { try { return { ...init, ...JSON.parse(sessionStorage.getItem(key) || '{}') } } catch { return init } })
  const set = patch => setSt(cur => { const n = { ...cur, ...patch }; try { sessionStorage.setItem(key, JSON.stringify(n)) } catch { /* ignore */ } return n })
  return [st, set]
}

// Open, plus Reschedule / Cancel right on the line for a live booking (owner, Nov 27).
export function ApptButtons({ a, onOpen, sm }) {
  const c = 'bk-btn' + (sm ? ' sm' : '')
  const live = /^(Booked|Confirmed)/.test(a.status || '') && !a.outcome
  return <span className="bk-appt-btns">
    <button className={c} onClick={() => onOpen(a.id)}>Open</button>
    {live && <button className={c} onClick={() => onOpen(a.id, 'move')}>Reschedule</button>}
    {live && <button className={c + ' warn'} onClick={() => onOpen(a.id, 'cancel')}>Cancel</button>}
  </span>
}

// Compact appointment table: time (CT), family, visit type, advisor, status, Open.
export function ApptTable({ rows, onOpen, showWho, showDate = true }) {
  return (
    <div className="bk-scroll"><table className="bk-compact"><thead><tr><th>{showDate ? 'Date · time (CT)' : 'Time (CT)'}</th><th>Family</th><th>Visit type</th>
      {showWho && <th>Advisor</th>}<th>Status</th><th /></tr></thead>
      <tbody>{rows.map(a => <tr key={a.id}>
        <td className="time" data-l="When (CT)">{showDate ? fmtDate(a.date, { weekday: 'short', month: 'short', day: 'numeric' }) + ' · ' : ''}{fmtTime(a.time)}</td>
        <td data-l="Family"><b>{a.family}</b></td><td data-l="Visit"><VisitTag v={a.visit} /></td>{showWho && <td data-l="Advisor">{a.assigned || '—'}</td>}
        <td data-l="Status"><Pill>{a.outcome || a.status}</Pill></td>
        <td className="act"><ApptButtons a={a} onOpen={onOpen} sm /></td></tr>)}</tbody></table></div>
  )
}

// My Day — the owner's compact mockup: four numbers, then today's (or the next)
// appointments beside the most urgent follow-ups, five rows each, with links
// to the full views. Every number is real.
export function MyDay() {
  const { me, go } = useBk()
  const [person, setPerson] = useState('')
  const pq = person ? 'person=' + encodeURIComponent(person) : ''
  const [d] = useData(R + '/my-day' + (pq ? '?' + pq : ''), [person])
  const [w] = useData(R + '/work')
  const [perf] = useData(R + '/performance?range=this_month' + (pq ? '&' + pq : ''), [person])
  const [walks] = useData(R + '/walk-ins/recent?limit=5' + (pq ? '&' + pq : ''), [person])
  const [panel, setPanel] = useState(null)
  const [booking, setBooking] = useState(false)
  const [family, setFamily] = useState(null)
  const saved = (() => { try { const x = JSON.parse(sessionStorage.getItem('bk_walkin_saved') || 'null'); return x } catch { return null } })()
  const [flash, setFlash] = useState(saved)
  useEffect(() => { if (saved) try { sessionStorage.removeItem('bk_walkin_saved') } catch { /* private mode */ } }, [])  // eslint-disable-line react-hooks/exhaustive-deps
  const ro = me.me.view_only
  const actionsBar = <Toolbar>
    {me.me.manager && <select value={person} onChange={e => setPerson(e.target.value)} aria-label="Advisor">
      <option value="">All advisors</option>{(me.team || []).map(n => <option key={n}>{n}</option>)}</select>}
    {!ro && <div className="bk-walkcta"><button className="bk-btn pri big" onClick={() => go('walk-in')}><Icon name="plus" />Front Desk Walk-In</button>
      <small>Capture a visitor, loved one &amp; garden</small></div>}
    {!ro && <button className="bk-btn big" onClick={() => setBooking(true)}><Icon name="calendar" />Book Appointment</button>}</Toolbar>
  if (!d || !w) return <>{actionsBar}<div className="bk-card"><Skeleton rows={6} /></div></>
  const t = today()
  const k = d.kpis, m = perf?.metrics || {}
  const mine = x => !person || x.assigned === person
  const live = a => /^(Booked|Confirmed)/.test(a.status) && !a.outcome
  const upcoming = w.appointments.filter(a => mine(a) && a.date >= t && live(a))
    .sort((x, y) => (x.date + String(x.time)).localeCompare(y.date + String(y.time)))
  const next = upcoming[0]
  const openFu = w.follow_ups.filter(f => mine(f) && f.open)
  const replies = openFu.filter(f => f.new_reply)
  const queue = byUrgency(openFu, t)
  const overdue = openFu.filter(f => isOverdue(f, t)).length
  const pick = a => {
    if (a.ref_type === 'appointment') setPanel({ type: 'appt', id: a.ref_id, close: a.kind === 'missing_outcome' })
    else if (a.ref_type === 'follow_up') setPanel({ type: 'fu', id: a.ref_id })
    else if (a.ref_type === 'referral_batch') go('evo6?open=' + a.ref_id)
    else if (a.ref_type === 'add_case') go('add-leads?open=' + a.ref_id)
    else if (a.ref_type === 'service_request') go('service?open=' + a.ref_id)
    else if (a.ref_type === 'sale') go('sales?open=' + a.ref_id)
  }
  const attention = d.actions.filter(a => a.kind !== 'follow_up')
  const who = me.me.manager && !person
  const wl = walks?.items || []
  return (
    <div className="bk-myday">
      {actionsBar}
      {flash && <div className="bk-note ok bk-flashbar" role="status"><span><b>Walk-in saved.</b> {flash.text}</span>
        <span className="bk-actions"><button className="bk-btn sm pri" onClick={() => go('walk-in')}>Add Another Visitor</button>
          <button className="bk-btn sm" onClick={() => setFlash(null)} aria-label="Dismiss">Dismiss</button></span></div>}
      <div className="bk-metrics compact bk-md-kpis">
        <Kpi l="Upcoming appointments" v={num(k.upcoming_appointments)} s="From today on" onClick={() => go('appointments')} />
        <Kpi l="Showed this month" v={perf ? num(m.attended) : '…'} s="This calendar month" onClick={() => go('performance')} />
        <Kpi l="Open follow-ups" v={num(openFu.length)} s={num(replies.length) + (replies.length === 1 ? ' new reply' : ' new replies') + (overdue ? ' · ' + num(overdue) + ' overdue' : '')} onClick={() => go('follow-ups')} />
        <Kpi l="Contracts closed this month" v={perf ? num(m.closed_contracts) : '…'} s="This calendar month" onClick={() => go('sales')} />
      </div>
      <div className="bk-md-grid">
        <section className="bk-card bk-md-next"><h2><Icon name="calendar" />Next Appointment<small>{num(upcoming.length)} booked ahead</small></h2>
          {!next ? <p className="bk-line muted">Nothing on the schedule.</p> : <div className="bk-md-appt">
            <div><b>{next.family}</b>{who && <span className="faint"> · {next.assigned}</span>}
              <div className="sub">{fmtDate(next.date, { weekday: 'short', month: 'short', day: 'numeric' })} · {fmtTime(next.time)} CT</div></div>
            <div className="bk-md-tags"><VisitTag v={next.visit} /><Pill>{next.status}</Pill></div>
            <div className="bk-actions"><button className="bk-btn sm pri" onClick={() => setPanel({ type: 'appt', id: next.id })}><Icon name="open" />Open appointment</button>
              {!ro && <button className="bk-btn sm" onClick={() => setPanel({ type: 'appt', id: next.id, mode: 'move' })}>Reschedule</button>}
              {!ro && <button className="bk-btn sm" onClick={() => setPanel({ type: 'appt', id: next.id, mode: 'cancel' })}>Cancel</button>}</div></div>}
          <div className="bk-actions bk-panelfoot"><button className="bk-btn sm" onClick={() => go('appointments')}>All appointments ({num(upcoming.length)})</button></div></section>
        <section className="bk-card bk-md-fu"><h2><Icon name="chat" />Follow-Ups &amp; New Replies<small>{num(openFu.length)} open · {num(replies.length)} new {replies.length === 1 ? 'reply' : 'replies'}</small></h2>
          {queue.length === 0 ? <p className="bk-line muted">No open follow-ups.</p>
            : <FuTable rows={queue.slice(0, 5)} t={t} showWho={who} onOpen={id => setPanel({ type: 'fu', id })} />}
          <div className="bk-actions bk-panelfoot"><button className="bk-btn sm" onClick={() => go('follow-ups')}>Open full queue{openFu.length > 5 ? ' (' + num(openFu.length) + ')' : ''}</button></div></section>
        <section className="bk-card bk-md-walk"><h2><Icon name="family" />Recent Walk-Ins
          {!ro && <button className="bk-btn sm ghost" onClick={() => go('walk-in')}><Icon name="plus" />Add walk-in</button>}</h2>
          {!walks ? <Skeleton rows={2} /> : wl.length === 0 ? <div className="bk-empty-sm"><b>No walk-ins recorded today</b><span className="faint">Saved visits appear here and in My Families.</span></div>
            : <ul className="bk-walklist">{wl.map(x => <li key={x.id}>
              <div><b>{x.visitor}</b>{x.match_status === 'review' && <span className="bk-pill gold">Match review</span>}
                <div className="sub">{x.loved_ones.map(l => [l.deceased_name, l.garden].filter(Boolean).join(' · ')).join('; ') || 'Loved one not recorded'}</div>
                <div className="sub faint">{x.visited_label}{who && x.assigned_advisor ? ' · ' + x.assigned_advisor : ''}</div></div>
              <button className="bk-btn sm" onClick={() => setFamily(x.lead_id)} aria-label={'Open ' + x.visitor}>Open</button></li>)}</ul>}</section>
        <section className="bk-card bk-md-attn"><h2><Icon name="alert" />Needs Your Attention<small>{num(attention.length)}</small></h2>
          {attention.length === 0 ? <p className="bk-line muted">Nothing waiting.</p> : attention.slice(0, 6).map((a, i) =>
            <div key={i} className="bk-attn"><div><b>{a.name}</b><div className="sub">{a.reason}{a.next ? ' · ' + a.next : ''}</div></div>
              <button className="bk-btn sm" onClick={() => pick(a)}>{a.kind === 'missing_outcome' ? 'Record outcome' : 'Open'}</button></div>)}</section>
      </div>
      {booking && <NewAppointment onClose={() => setBooking(false)} />}
      {family && <FamilyPanel id={family} onClose={() => setFamily(null)} />}
      {panel?.type === 'appt' && <AppointmentPanel id={panel.id} startClose={panel.close} startMode={panel.mode} onClose={() => setPanel(null)} />}
      {panel?.type === 'fu' && <FollowUpWorkspace id={panel.id} onClose={() => setPanel(null)} />}
    </div>
  )
}

// ── Front Desk Walk-In (owner's approved mockup, Dec 6) ─────────────────────
// No new/existing tabs and no search step: type and save; the server matches
// by mobile/email and never merges on a name.
const WI_BLANK_LOVED = { deceased_name: '', relationship: '', garden: '', section: '', lot: '', space: '' }
const WI_START = () => ({ first_name: '', last_name: '', mobile: '', email: '', contact_declined: false, loved_ones: [{ ...WI_BLANK_LOVED }],
  other_spaces: '', nearby_interest: '', permission_status: 'not_asked', permitted_channels: [], preferred_contact: '', notes: '',
  follow_up_on: '', assigned_advisor: '' })
const WI_LABEL = { yes: 'Yes', no: 'No', unsure: 'Unsure', maybe_later: 'Maybe later', not_asked: 'Not asked', granted: 'Gave permission',
  declined: 'Declined', phone: 'Phone call', text: 'Text', email: 'Email' }

export function WalkIn() {
  const { me, go, say } = useBk()
  const [opts] = useData(R + '/walk-ins/options')
  const [v, setV] = useState(WI_START)
  const [errs, setErrs] = useState({})
  const [busy, setBusy] = useState('')
  const [err, setErr] = useState('')
  const key = useRef(null)
  if (key.current === null) key.current = newKey()
  const first = useRef(null)
  useEffect(() => { first.current?.focus() }, [opts])
  const s = (k, x) => { setV(o => ({ ...o, [k]: x })); setErrs(o => ({ ...o, [k]: undefined })); setErr('') }
  const sl = (i, k, x) => { setV(o => ({ ...o, loved_ones: o.loved_ones.map((l, j) => j === i ? { ...l, [k]: x } : l) })); setErrs(o => ({ ...o, ['loved_' + i]: undefined })); setErr('') }
  const dirty = JSON.stringify(v) !== JSON.stringify(WI_START())
  const cancel = () => { if (!dirty || window.confirm('Leave without saving this visit? What you typed will be lost.')) go('') }
  const ro = me.me.view_only
  const assignees = opts ? (opts.team && opts.team.length ? opts.team : [opts.me].filter(Boolean)) : []
  const inflight = useRef(false)
  const submit = async followUp => {
    if (busy || inflight.current) return
    inflight.current = true
    if (followUp && !v.follow_up_on) { setErrs(o => ({ ...o, follow_up_on: 'Pick the follow-up date.' })); inflight.current = false; return }
    setBusy(followUp ? 'fu' : 'save'); setErr('')
    try {
      const r = await api.post(R + '/walk-ins', { data: { ...v, follow_up: followUp, assigned_advisor: v.assigned_advisor || opts?.me || '', idempotency_key: key.current } })
      const x = r.walk_in
      try { sessionStorage.setItem('bk_walkin_saved', JSON.stringify({ text: x.visitor + ' · ' + (x.loved_ones.map(l => l.deceased_name || l.garden).join(', ')) + ' — ' + (r.results || []).slice(1).join(' ') })) } catch { /* ignore */ }
      go('')
    } catch (e) {
      const f = e.detail && e.detail.field
      if (f) setErrs(o => ({ ...o, [f]: e.message }))
      setErr((e.message || 'Not saved.') + ' Nothing was lost - fix it and save again.')
      setBusy(''); inflight.current = false
    }
  }
  if (!opts) return <div className="bk-card"><Skeleton rows={8} /></div>
  if (ro) return <div className="bk-card"><p>This login can't record visits.</p></div>
  const E = k => errs[k] ? <div className="bk-err" role="alert" id={'wi-e-' + k}>{errs[k]}</div> : null
  const inp = (k, label, props = {}) => <div className={'bk-field gold' + (errs[k] ? ' bad' : '')}><label htmlFor={'wi-' + k}>{label}</label>
    <input id={'wi-' + k} value={v[k]} onChange={e => s(k, e.target.value)} aria-invalid={!!errs[k]} aria-describedby={errs[k] ? 'wi-e-' + k : undefined} {...props} />{E(k)}</div>
  const sel = (k, label, choices, blank = 'Choose…', names = {}) => <div className={'bk-field gold' + (errs[k] ? ' bad' : '')}><label htmlFor={'wi-' + k}>{label}</label>
    <select id={'wi-' + k} value={v[k]} onChange={e => s(k, e.target.value)}>{blank !== null && <option value="">{blank}</option>}{choices.map(c => <option key={c} value={c}>{names[c] || WI_LABEL[c] || c}</option>)}</select>{E(k)}</div>
  return (
    <div className="bk-walkin">
      <form className="bk-wi-main" onSubmit={e => { e.preventDefault(); submit(false) }} noValidate>
        {err && <div className="bk-saveres bad" role="alert">{err}</div>}
        <section className="bk-card"><h2><Icon name="family" />Visitor Information</h2>
          <div className="bk-grid g2">
            <div className={'bk-field gold' + (errs.first_name ? ' bad' : '')}><label htmlFor="wi-first_name">First name</label>
              <input id="wi-first_name" ref={first} value={v.first_name} onChange={e => s('first_name', e.target.value)} autoComplete="off" />{E('first_name')}</div>
            {inp('last_name', 'Last name', { autoComplete: 'off' })}
            {inp('mobile', 'Mobile', { inputMode: 'tel', placeholder: '(214) 555-0148', autoComplete: 'off' })}
            {inp('email', 'Email (optional)', { inputMode: 'email', autoComplete: 'off' })}</div>
          <label className="bk-check"><input type="checkbox" checked={v.contact_declined} onChange={e => s('contact_declined', e.target.checked)} /> Visitor declined to share a mobile or email</label></section>
        <section className="bk-card"><h2><Icon name="heart" />Loved One &amp; Location</h2>
          {v.loved_ones.map((l, i) => <div key={i} className={'bk-wi-loved' + (errs['loved_' + i] ? ' bad' : '')}>
            {v.loved_ones.length > 1 && <div className="bk-wi-lhead"><b>Loved one {i + 1}</b>
              <button type="button" className="bk-btn sm ghost" onClick={() => setV(o => ({ ...o, loved_ones: o.loved_ones.filter((_, j) => j !== i) }))}>Remove</button></div>}
            <div className="bk-grid g2">
              <div className="bk-field gold"><label htmlFor={'wi-dn-' + i}>Loved one's name</label><input id={'wi-dn-' + i} value={l.deceased_name} onChange={e => sl(i, 'deceased_name', e.target.value)} /></div>
              <div className="bk-field gold"><label htmlFor={'wi-rel-' + i}>Relationship (the visitor is their…)</label>
                <select id={'wi-rel-' + i} value={l.relationship} onChange={e => sl(i, 'relationship', e.target.value)}><option value="">Choose…</option>
                  {opts.relationships.map(c => <option key={c}>{c}</option>)}</select></div></div>
            <div className="bk-wi-loc">
              <div className="bk-field gold"><label htmlFor={'wi-g-' + i}>Garden</label><input id={'wi-g-' + i} list="wi-gardens" value={l.garden} onChange={e => sl(i, 'garden', e.target.value)} placeholder="If known" /></div>
              {['section', 'lot', 'space'].map(f => <div key={f} className="bk-field gold"><label htmlFor={'wi-' + f + '-' + i}>{f[0].toUpperCase() + f.slice(1)}</label>
                <input id={'wi-' + f + '-' + i} value={l[f]} onChange={e => sl(i, f, e.target.value)} /></div>)}</div>
            {E('loved_' + i)}</div>)}
          <datalist id="wi-gardens">{opts.gardens.map(g => <option key={g} value={g} />)}</datalist>
          <div className="bk-wi-add"><button type="button" className="bk-btn" onClick={() => setV(o => ({ ...o, loved_ones: [...o.loved_ones, { ...WI_BLANK_LOVED }] }))}><Icon name="plus" />Add another loved one</button>
            <span className="faint">More relatives and gardens (spouse, parent, sibling). Name or garden is enough; unknown parts stay blank.</span></div></section>
        <section className="bk-card"><h2><Icon name="layers" />Family Interest &amp; Contact</h2>
          <div className="bk-grid g2">
            {sel('other_spaces', 'Other family spaces here?', opts.other_spaces, 'Not asked')}
            {sel('nearby_interest', 'Interested in nearby family spaces?', opts.nearby_interest, 'Not answered')}
            {sel('permission_status', 'Contact permission', opts.permission_status, null, { not_asked: 'Not yet asked' })}
            {sel('preferred_contact', 'Preferred contact', opts.channels, 'No preference')}</div>
          {v.permission_status === 'granted' && <fieldset className={'bk-chips' + (errs.permitted_channels ? ' bad' : '')}><legend>They said we may contact them by</legend>
            {opts.channels.map(c => { const on = v.permitted_channels.includes(c)
              return <label key={c} className={on ? 'on' : ''}><input type="checkbox" checked={on} onChange={e => s('permitted_channels', e.target.checked ? [...v.permitted_channels, c] : v.permitted_channels.filter(x => x !== c))} />{WI_LABEL[c]}</label> })}
            {E('permitted_channels')}</fieldset>}
          <div className="bk-field gold"><label htmlFor="wi-notes">Notes (optional)</label><textarea id="wi-notes" rows={2} value={v.notes} onChange={e => s('notes', e.target.value)} /></div></section>
      </form>
      <aside className="bk-wi-side">
        <section className="bk-card bk-wi-summary"><h2>Record Summary</h2>
          <dl className="bk-kv"><dt>Source</dt><dd>Front Desk Walk-In</dd><dt>Assisted by</dt><dd>{opts.me || me.me.name || '—'}</dd>
            <dt>Visit</dt><dd>Now (saved with the time)</dd></dl>
          <div className={'bk-field gold' + (errs.assigned_advisor ? ' bad' : '')}><label htmlFor="wi-assigned_advisor">Assigned advisor</label>
            <select id="wi-assigned_advisor" value={v.assigned_advisor || opts.me || ''} onChange={e => s('assigned_advisor', e.target.value)} disabled={!me.me.manager}>
              {!opts.me && <option value="">Choose…</option>}{[...new Set([opts.me, ...assignees].filter(Boolean))].map(n => <option key={n}>{n}</option>)}</select>{E('assigned_advisor')}</div>
          <div className={'bk-field gold' + (errs.follow_up_on ? ' bad' : '')}><label htmlFor="wi-follow_up_on">Follow-up date (only for Save &amp; Create Follow-Up)</label>
            <input id="wi-follow_up_on" type="date" min={today()} value={v.follow_up_on} onChange={e => s('follow_up_on', e.target.value)} />{E('follow_up_on')}</div></section>
        <section className="bk-card bk-wi-when"><h2>When you save</h2>
          <ul><li>Added to My Families</li><li>Visit saved to the family's history</li><li>Garden linked for later filtering</li></ul>
          <p className="faint">Matching records are checked automatically by mobile and email. Nothing is sent to the family.</p></section>
      </aside>
      <div className="bk-wi-foot">
        <button type="button" className="bk-btn" onClick={cancel} disabled={!!busy}>Cancel</button>
        <button type="button" className="bk-btn pri" onClick={() => submit(false)} disabled={!!busy}>{busy === 'save' ? 'Saving…' : 'Save Customer & Visit'}</button>
        <button type="button" className="bk-btn gold" onClick={() => submit(true)} disabled={!!busy}>{busy === 'fu' ? 'Saving…' : 'Save & Create Follow-Up'}</button></div>
    </div>
  )
}

// ── Appointments (worklist) + Calendar (week grid) - different jobs over the
// same records and the same detail drawer (owner, Nov 26 SS2/SS3) ─────────

function weekDays(offset) {
  const d = new Date(today() + 'T12:00:00'); d.setDate(d.getDate() - d.getDay() + offset * 7)
  return Array.from({ length: 7 }).map((_, i) => { const x = new Date(d); x.setDate(d.getDate() + i); return x.toLocaleDateString('en-CA') })
}
const isLive = a => /^(Booked|Confirmed)/.test(a.status || '') && !a.outcome
const APPT_VIEWS = [['all', 'All'], ['upcoming', 'Upcoming'], ['today', 'Today'], ['tomorrow', 'Tomorrow'], ['week', 'This week'],
  ['next_week', 'Next week'], ['month', 'This month'], ['needs', 'Needs outcome'], ['past', 'Past'], ['custom', 'Custom']]
// Monday-start week boundaries in Central time, as YYYY-MM-DD strings.
function addDays(ymd, n) { const d = new Date(ymd + 'T12:00:00'); d.setDate(d.getDate() + n); return d.toLocaleDateString('en-CA') }
function weekStart(ymd) { const d = new Date(ymd + 'T12:00:00'); return addDays(ymd, -((d.getDay() + 6) % 7)) }
const APPT_STATUS = [['', 'Any status'], ['booked', 'Booked'], ['Showed', 'Showed'], ['No-Show', 'No-show'], ['Cancel', 'Cancelled']]
const APPT_PAGE = 15

function apptFilters(me, st, set) {
  return <>
    <select value={st.kind} onChange={e => set({ kind: e.target.value, page: 0 })} aria-label="Visit type"><option value="">All visit types</option>
      {Object.entries(VISIT).map(([k, [l]]) => <option key={k} value={k}>{l}</option>)}</select>
    {me.me.manager && <select value={st.who} onChange={e => set({ who: e.target.value, page: 0 })} aria-label="Advisor"><option value="">Every advisor</option>
      {(me.team || []).map(n => <option key={n}>{n}</option>)}</select>}
    <input placeholder="Family" value={st.q} onChange={e => set({ q: e.target.value, page: 0 })} aria-label="Find a family" /></>
}
const apptMatch = st => a => (!st.kind || (a.visit || 'unknown') === st.kind) && (!st.who || a.assigned === st.who)
  && (!st.q || [a.family, a.phone, a.email].some(x => (x || '').toLowerCase().includes(st.q.toLowerCase())))

// ── Appointment worklist quick actions (owner-approved mockup, Dec 6) ──────
// Record sale, Family Circle (live saved progress) and Add need right on the row,
// plus More. Every action opens on the same appointment and family by their
// IDs (the server re-checks both) and comes back to the same place.
let closeOtherMenu = null
const startedAt = a => { const t = today(); const now = new Date().toLocaleTimeString('en-GB', { timeZone: 'America/Chicago', hour: '2-digit', minute: '2-digit' })
  return a.date < t || (a.date === t && String(a.time || '') <= now) }

function moreItems(a, me) {
  const live = isLive(a)
  const done = a.outcome ? 'Already recorded as ' + a.outcome + '. Change it from Open appointment.' : ''
  const notYet = !startedAt(a) ? "The visit hasn't happened yet." : ''
  const inactive = !live ? "This appointment isn't booked any more." : ''
  const ro = me.me.view_only ? "This login can't change records." : ''
  const noFam = !a.lead_id ? "Not linked to a family record. Ask management to link it." : ''
  return [
    { k: 'view', l: 'Open appointment', i: 'open' },
    { k: 'note', l: 'Add note', i: 'note', why: ro || noFam },
    { k: 'followup', l: 'Schedule follow-up', i: 'calendar', why: ro || noFam },
    { k: 'showed', l: 'Mark completed', i: 'check', why: ro || done || inactive || notYet },
    { k: 'noshow', l: 'Mark no-show', i: 'ban', why: ro || done || inactive || notYet },
    { k: 'move', l: 'Reschedule', i: 'repeat', why: ro || inactive },
    { k: 'cancel', l: 'Cancel appointment', i: 'trash', why: ro || inactive, danger: true },
  ]
}

function MoreMenu({ a, onPick }) {
  const { me } = useBk()
  const [open, setOpen] = useState(false)
  const [pos, setPos] = useState(null)
  const btn = useRef(null)
  const menu = useRef(null)
  const items = moreItems(a, me)
  const close = (focus = true) => { setOpen(false); if (focus && btn.current) btn.current.focus() }
  const show = () => {
    if (closeOtherMenu) closeOtherMenu(false)
    const r = btn.current.getBoundingClientRect()
    const w = 280, top = r.bottom + 6
    const left = Math.max(8, Math.min(r.right - w, window.innerWidth - w - 8))
    setPos({ top, left, w })
    setOpen(true)
    closeOtherMenu = close
  }
  // place it from its real size: below the button, or above when there's no
  // room below, always inside the window
  useLayoutEffect(() => {
    if (!open || !menu.current || !btn.current) return
    const r = btn.current.getBoundingClientRect(), h = menu.current.offsetHeight, H = window.innerHeight
    let top = r.bottom + 6
    if (top + h > H - 8) top = r.top - 6 - h >= 8 ? r.top - 6 - h : Math.max(8, H - 8 - h)
    if (top !== pos.top) setPos(p => ({ ...p, top, maxH: H - 16 }))
  }, [open, pos])                                               // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!open) return undefined
    const first = menu.current && menu.current.querySelector('button:not([disabled])')
    if (first) first.focus()
    const down = e => { if (menu.current && !menu.current.contains(e.target) && !btn.current.contains(e.target)) close(false) }
    const away = () => close(false)
    document.addEventListener('mousedown', down)
    window.addEventListener('resize', away)
    window.addEventListener('scroll', away, true)
    return () => { document.removeEventListener('mousedown', down); window.removeEventListener('resize', away); window.removeEventListener('scroll', away, true)
      if (closeOtherMenu === close) closeOtherMenu = null }
  }, [open])                                                  // eslint-disable-line react-hooks/exhaustive-deps
  const key = e => {
    const all = [...menu.current.querySelectorAll('button:not([disabled])')]
    const at = all.indexOf(document.activeElement)
    if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close() }
    else if (e.key === 'ArrowDown') { e.preventDefault(); all[(at + 1) % all.length]?.focus() }
    else if (e.key === 'ArrowUp') { e.preventDefault(); all[(at - 1 + all.length) % all.length]?.focus() }
    else if (e.key === 'Home') { e.preventDefault(); all[0]?.focus() }
    else if (e.key === 'End') { e.preventDefault(); all[all.length - 1]?.focus() }
    else if (e.key === 'Tab') close(false)
  }
  return <>
    <button ref={btn} className="bk-btn bk-qa more" aria-haspopup="menu" aria-expanded={open} aria-label={'More actions for ' + a.family}
      onClick={() => (open ? close() : show())}><Icon name="more" />More<Icon name="down" /></button>
    {open && pos && createPortal(
      <div ref={menu} className="bk-menu" role="menu" aria-label={'Actions for ' + a.family} style={{ top: pos.top, left: pos.left, width: pos.w, maxHeight: pos.maxH, overflowY: 'auto' }} onKeyDown={key}>
        {items.map(it => <React.Fragment key={it.k}>{it.danger && <hr />}
          <button role="menuitem" className={it.danger ? 'danger' : ''} disabled={!!it.why} title={it.why || ''}
            onClick={() => { setOpen(false); onPick(it.k, btn.current) }}><Icon name={it.i} /><span>{it.l}{it.why && <small>{it.why}</small>}</span></button>
        </React.Fragment>)}
      </div>, document.body)}
  </>
}

export function QuickTable({ rows, onAct, onFamily, showWho }) {
  const { me } = useBk()
  const ids = rows.map(a => a.id).join(',')
  const [ind] = useData(ids ? R + '/appointments/quick?ids=' + encodeURIComponent(ids) : null, [ids])   // one call per page
  const ro = me.me.view_only
  return (
    <div className="bk-scroll bk-qwrap"><table className="bk-compact bk-qtable"><thead><tr><th>Date · time (CT)</th><th>Family</th><th>Visit type</th>
      {showWho && <th>Advisor</th>}<th>Status</th><th className="qa">Quick actions</th></tr></thead>
      <tbody>{rows.map(a => {
        const x = ind?.[a.id]
        const noFam = !a.lead_id
        const why = noFam ? 'Not linked to a family record. Ask management to link it.' : ro ? "This login can't change records." : ''
        const e6 = x?.evo6
        return <tr key={a.id}>
          <td className="time" data-l="When (CT)">{fmtDate(a.date, { weekday: 'short', month: 'short', day: 'numeric' })} · {fmtTime(a.time)}</td>
          <td data-l="Family">{noFam ? <><b>{a.family}</b><div className="sub bk-err">No family record linked</div></>
            : <button className="bk-famlink" onClick={e => onFamily(a.lead_id, e.currentTarget)}><b>{a.family}</b><span>Open family <Icon name="chev" /></span></button>}</td>
          <td data-l="Visit"><VisitTag v={a.visit} /></td>{showWho && <td data-l="Advisor">{a.assigned || '—'}</td>}
          <td data-l="Status"><Pill>{a.outcome || a.status}</Pill></td>
          <td className="act qa" data-l="Quick actions"><span className="bk-qabar">
            <button className="bk-btn bk-qa sale" disabled={!!why} title={why} onClick={e => onAct(a, 'sale', e.currentTarget)}
              aria-label={'Record sale for ' + a.family}><Icon name="tag" />Record sale{x?.sales ? <em>{x.sales}</em> : null}</button>
            <button className="bk-btn bk-qa six" disabled={!!why && !e6} title={why} onClick={e => onAct(a, 'evo6', e.currentTarget)}
              aria-label={'Family Circle for ' + a.family + ', ' + (e6 ? e6.collected : 0) + ' of 6 contacts added'} title={(e6 ? e6.collected : 0) + ' of 6 contacts added'}><Icon name="layers" />Family Circle<em>{x ? (e6 ? e6.collected : 0) : '…'}/6</em></button>
            <button className="bk-btn bk-qa" disabled={!!why} title={why} onClick={e => onAct(a, 'need', e.currentTarget)}
              aria-label={'Add need for ' + a.family}><Icon name="addcircle" />Add need</button>
            <MoreMenu a={a} onPick={(k, el) => onAct(a, k, el)} />
          </span></td></tr>
      })}</tbody></table></div>
  )
}

export function Appointments() {
  const { me } = useBk()
  const [w] = useData(R + '/work')
  const [st, set] = useStored('bk_appts_v2', { view: 'all', status: '', kind: '', who: '', q: '', page: 0, from: '', to: '' })
  const [panel, setPanel] = useState(() => openParam())
  const [panelMode, setPanelMode] = useState(null)
  const [family, setFamily] = useState(null)
  const [booking, setBooking] = useState(false)
  const back = useRef(null)
  const returnFocus = () => { const el = back.current; back.current = null; if (el && document.contains(el)) setTimeout(() => el.focus(), 0) }
  const act = (a, mode, el) => { back.current = el; setPanelMode(mode === 'view' ? null : mode); setPanel(a.id) }
  const bar = <Toolbar><div className="bk-seg">{APPT_VIEWS.map(([k, l]) => <button key={k} className={st.view === k ? 'on' : ''} onClick={() => set({ view: k, page: 0 })}>{l}</button>)}</div>
    {!me.me.view_only && <button className="bk-btn pri" onClick={() => setBooking(true)}>+ Book appointment</button>}</Toolbar>
  if (!w) return <>{bar}<div className="bk-card"><Skeleton rows={8} /></div></>
  const t = today()
  const inView = {
    upcoming: a => a.date >= t && !String(a.outcome || a.status).startsWith('Cancel') && !(a.date === t && a.outcome),
    today: a => a.date === t, needs: a => a.date && a.date < t && isLive(a), past: a => a.date && a.date < t,
    tomorrow: a => a.date === addDays(t, 1),
    week: a => a.date >= weekStart(t) && a.date <= addDays(weekStart(t), 6),
    next_week: a => a.date >= addDays(weekStart(t), 7) && a.date <= addDays(weekStart(t), 13),
    month: a => a.date && a.date.slice(0, 7) === t.slice(0, 7),
    custom: a => (!st.from || a.date >= st.from) && (!st.to || a.date <= st.to),
  }[st.view] || (() => true)
  const byStatus = a => !st.status || (st.status === 'booked' ? isLive(a) : String(a.outcome || a.status).startsWith(st.status))
  const rows = w.appointments.filter(a => a.date && inView(a) && byStatus(a) && apptMatch(st)(a))
    .sort((x, y) => (['past', 'needs', 'all'].includes(st.view) ? -1 : 1) * (x.date + x.time).localeCompare(y.date + y.time))
  const pages = Math.max(1, Math.ceil(rows.length / APPT_PAGE))
  const page = Math.min(st.page, pages - 1)
  const shown = rows.slice(page * APPT_PAGE, page * APPT_PAGE + APPT_PAGE)
  return (
    <div>
      {bar}
      <div className="bk-actions bk-filters">
        <select value={st.status} onChange={e => set({ status: e.target.value, page: 0 })} aria-label="Status">{APPT_STATUS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
        {apptFilters(me, st, set)}
        {st.view === 'custom' && <><input type="date" value={st.from} onChange={e => set({ from: e.target.value, page: 0 })} aria-label="From" />
          <input type="date" value={st.to} onChange={e => set({ to: e.target.value, page: 0 })} aria-label="To" /></>}
      </div>
      <section className="bk-card"><h2>Appointment worklist<small>{num(rows.length)} appointment{rows.length === 1 ? '' : 's'} · Central time</small></h2>
        {rows.length === 0 ? <p className="bk-line muted">No appointments match these filters.</p>
          : <QuickTable rows={shown} showWho={me.me.manager} onAct={act} onFamily={(id, el) => { back.current = el; setFamily(id) }} />}
        <Pager page={page} size={APPT_PAGE} total={rows.length} set={n => set({ page: n })} /></section>
      {panel && <AppointmentPanel id={panel} startMode={panelMode} onClose={() => { setPanel(null); setPanelMode(null); returnFocus() }} />}
      {family && <FamilyPanel id={family} onClose={() => { setFamily(null); returnFocus() }} />}
      {booking && <NewAppointment onClose={() => setBooking(false)} />}
    </div>
  )
}

export function Calendar() {
  const { me } = useBk()
  const [w] = useData(R + '/work')
  const [st, set] = useStored('bk_calendar', { week: 0, kind: '', who: '', q: '', cancelled: false })
  const [panel, setPanel] = useState(() => openParam())
  const [booking, setBooking] = useState(false)
  const days = weekDays(st.week)
  const t = today()
  const bar = (
    <Toolbar>
      <div className="bk-seg"><button onClick={() => set({ week: st.week - 1 })}>‹ Previous</button>
        <button className={st.week === 0 ? 'on' : ''} onClick={() => set({ week: 0 })}>This week</button>
        <button onClick={() => set({ week: st.week + 1 })}>Next ›</button></div>
      {!me.me.view_only && <button className="bk-btn pri" onClick={() => setBooking(true)}>+ Book appointment</button>}
    </Toolbar>)
  if (!w) return <>{bar}<div className="bk-card"><Skeleton rows={8} /></div></>
  const rows = w.appointments.filter(a => days.includes(a.date) && (st.cancelled || !String(a.outcome || a.status).startsWith('Cancel')) && apptMatch(st)(a))
    .sort((x, y) => (x.date + x.time).localeCompare(y.date + y.time))
  return (
    <div>
      {bar}
      <div className="bk-actions bk-filters">
        {apptFilters(me, st, set)}
        <label className="bk-check"><input type="checkbox" checked={!!st.cancelled} onChange={e => set({ cancelled: e.target.checked })} /> Show cancelled</label>
        <span className="bk-legend">{Object.keys(VISIT).map(k => <VisitTag key={k} v={k} />)}</span>
      </div>
      <h2 className="bk-weekhead">{fmtDate(days[0], { weekday: 'short', month: 'short', day: 'numeric' })} – {fmtDate(days[6], { weekday: 'short', month: 'short', day: 'numeric' })} · Central time<small>{num(rows.length)} appointment{rows.length === 1 ? '' : 's'}</small></h2>
      <div className="bk-week">{days.map(d => {
        const list = rows.filter(a => a.date === d)
        return (
          <section key={d} className={'bk-card bk-day' + (d === t ? ' today' : '')}>
            <h3>{fmtDate(d, { weekday: 'short', month: 'short', day: 'numeric' })}</h3>
            {list.length === 0 ? <p className="faint">No appointments</p> : list.map(a => (
              <button key={a.id} className={'bk-event ' + (VISIT[a.visit] || VISIT.unknown)[1]} onClick={() => setPanel(a.id)}>
                <b>{fmtTime(a.time)}</b><span className="fam">{a.family}</span><VisitTag v={a.visit} />
                <small>{a.outcome || a.status}{me.me.manager && a.assigned ? ' · ' + a.assigned : ''}</small></button>))}
          </section>)
      })}</div>
      {panel && <AppointmentPanel id={panel} onClose={() => setPanel(null)} />}
      {booking && <NewAppointment onClose={() => setBooking(false)} />}
    </div>
  )
}
export const Schedule = Calendar

export function AppointmentPanel({ id, onClose, startClose, startMode }) {
  const { say, refresh, me } = useBk()
  const [d, , setD] = useData(R + '/appointments/' + encodeURIComponent(id), [id])
  const outcomeStart = { showed: 'Showed', noshow: 'No-Show' }[startMode]
  const [mode, setMode] = useState(startClose ? 'close' : (outcomeStart ? 'view' : (startMode || 'view')))
  const dirty = useRef(false)
  const setDirty = v => { dirty.current = v }
  const [reviewFoot, setReviewFoot] = useState(null)
  const tryClose = () => { if (dirty.current && !window.confirm('You have unsaved changes. Close anyway?')) return; onClose() }
  if (!d) return <Panel title="Appointment" onClose={onClose}><Skeleton rows={6} /></Panel>
  const a = d.appointment || {}
  const reload = () => api.get(R + '/appointments/' + encodeURIComponent(id)).then(setD).catch(() => {})
  const toView = () => { setDirty(false); setMode('view') }
  const saved = () => { setDirty(false); reload(); refresh() }
  const ctx = <p className="bk-ctx"><b>{a.family}</b> · {fmtDate(a.date)} · {fmtTime(a.time)} CT · {(VISIT[a.visit] || VISIT.unknown)[0]}{d.assigned ? ' · ' + d.assigned : ''}</p>
  const noFam = !d.lead_id && <div className="bk-note">This appointment isn't linked to a family record, so nothing can be saved to a family from here. Ask management to link it.</div>
  const viewFoot = mode === 'view' && (me.me.view_only ? (/^(Booked|Confirmed)/.test(a.status || '') && !a.outcome && me.me.supervisor
        ? <button className="bk-btn pri" onClick={() => setMode('handoff')}>Hand off</button> : null) : <>
        {me.me.manager && <>
          {a.phone && <a className="bk-btn" href={'tel:' + a.phone}><Icon name="phone" />Call</a>}
          {a.phone && <a className="bk-btn" href={'sms:' + a.phone}><Icon name="text" />Text</a>}
          {a.email && <a className="bk-btn" href={'mailto:' + a.email}><Icon name="mail" />Email</a>}</>}
        {/^(Booked|Confirmed)/.test(a.status || '') && !a.outcome && <>
          <button className="bk-btn" onClick={() => setMode('handoff')}>Hand off</button>
          <button className="bk-btn" onClick={() => setMode('move')}>Reschedule</button>
          <button className="bk-btn" onClick={() => setMode('cancel')}>Cancel</button></>}
        <button className="bk-btn" onClick={() => setMode('close')}><Icon name="check" />{d.disposition?.closed_at ? 'View ticket' : 'Close ticket'}</button></>)
  return (
    <Panel wide title={a.family || 'Appointment'} sub={mode === 'view' ? 'Family file · Appointment review' : `${fmtDate(a.date)} · ${fmtTime(a.time)} CT · ${(VISIT[a.visit] || VISIT.unknown)[0]}`} onClose={tryClose}
      foot={mode === 'view' ? reviewFoot : null}>
      {mode === 'handoff' && <Handoff id={id} onDone={() => { reload(); refresh(); setMode('view') }} onCancel={() => setMode('view')} />}
      {mode === 'move' && <MoveAppointment id={id} a={a} onDone={() => { reload(); refresh(); setMode('view') }} onCancel={() => setMode('view')} />}
      {mode === 'cancel' && <CancelAppointment id={id} a={a} onDone={() => { reload(); refresh(); setMode('view') }} onCancel={() => setMode('view')} />}
      {mode === 'need' && <>{ctx}{noFam || <NeedsAssessment apptId={id} locked={false} />}
        <div className="bk-actions"><button className="bk-btn" onClick={toView}>Back to the appointment</button></div></>}
      {mode === 'evo6' && <>{ctx}{noFam || <SixBlockHere d={d} id={id} onBack={() => { saved(); setMode('view') }} />}</>}
      {mode === 'note' && <>{ctx}{noFam || <NoteForm d={d} id={id} setDirty={setDirty} onDone={() => { saved(); onClose() }} onCancel={toView} />}</>}
      {mode === 'followup' && <>{ctx}{noFam || <FollowUpForm d={d} id={id} setDirty={setDirty} onDone={() => { saved(); onClose() }} onCancel={toView} />}</>}
      {mode === 'close' && <CloseTicket d={d} onDone={() => { reload(); refresh(); setMode('view') }} onSale={() => setMode('sale')} />}
      {mode === 'sale' && <>{ctx}{noFam || <>
        {d.sales?.length > 0 && <div className="bk-card" style={{ marginBottom: 12 }}><h2>Already recorded for this visit<small>{d.sales.length}</small></h2>
          {d.sales.map(x => <div key={x.id} className="bk-line flat"><span>{usd(x.net_cents)} · {label(x.status)}{x.contract_ref ? ' · #' + x.contract_ref : ''}{x.sale_date ? ' · ' + fmtDate(x.sale_date) : ''}</span></div>)}
          <p className="faint">Add another only if it's a separate contract.</p></div>}
        <SaleEditor appointmentId={id} leadId={d.lead_id} onDone={() => { reload(); refresh(); setMode('view') }} onCancel={() => setMode('view')} /></>}</>}
      {mode === 'view' && <ReviewWorkspace d={d} id={id} startOutcome={outcomeStart} actions={viewFoot} setDirtyRef={r => { dirty.current = !!r.current }} setFoot={setReviewFoot}
        onShortcut={m => setMode(m)} />}
    </Panel>
  )
}

// Reschedule / cancel - the same server path as the command center (open-time
// check, calendar move, the family's confirmation). Success is shown only after
// the server confirms it.
// Book a new appointment (owner, Nov 27): a family the caller may work, a time
// that is open on the real calendar, how it happens. "Booked" is shown only
// after the server confirms the calendar booked it; a repeat of the same
// family and time returns the same booking, never a second one.
export function NewAppointment({ leadId, onClose }) {
  const { me, say, refresh } = useBk()
  const [w] = useData(R + '/work')
  const [q, setQ] = useState('')
  const [v, setV] = useState({ lead_id: leadId || '', date: '', time: '', how: 'At Restland', address: '', notify: true })
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState(null)
  const fams = useMemo(() => {
    const m = new Map()
    for (const x of [...(w?.follow_ups || []), ...(w?.appointments || [])]) if (x.lead_id && !m.has(x.lead_id)) m.set(x.lead_id, x)
    return [...m.values()].sort((x, y) => String(x.family).localeCompare(String(y.family)))
  }, [w])
  const picked = fams.find(f => f.lead_id === v.lead_id)
  const s = q.trim().toLowerCase()
  const hits = s.length < 2 ? [] : fams.filter(f => [f.family, f.phone, f.email].some(x => (x || '').toLowerCase().includes(s))).slice(0, 8)
  if (me.me.view_only) return <Panel title="Book an appointment" onClose={onClose}><Empty>Read-only preview: booking is turned off here.</Empty></Panel>
  const book = async () => {
    if (!v.lead_id) { say('Pick the family.', true); return }
    if (!v.date || !v.time) { say('Pick the date and the time.', true); return }
    if (v.how === 'At Their Home' && !v.address.trim()) { say('A visit at their home needs the full home address.', true); return }
    setBusy(true)
    const r = await send(() => api.post(R + '/appointments/new', { data: { lead_id: v.lead_id, slot: v.date + 'T' + v.time, how: v.how, address: v.address, notify: v.notify } }), say)
    setBusy(false)
    if (r && r.booked) { setDone(r); refresh() }
  }
  if (done) {
    const when = fmtDate(done.slot.slice(0, 10)) + ' at ' + fmtTime(done.slot.slice(11, 16)) + ' CT'
    return (
      <Panel title="Booked" sub={picked ? picked.family : ''} onClose={onClose} foot={<button className="bk-btn pri" onClick={onClose}>Done</button>}>
        <div className="bk-card"><p className="bk-line"><strong>{done.already ? 'Already booked for ' + when + '.' : 'Booked for ' + when + '.'}</strong></p>
          <p className="muted">{done.simulated ? 'Test family: checked against the calendar, nothing was sent.'
            : done.already ? 'Nothing new was sent.' : done.family_notified ? 'The calendar confirmed it and the family gets the usual confirmation.' : 'The calendar confirmed it. No confirmation was sent to the family.'}</p>
          <p className="faint">It shows on Appointments and Calendar now; the advisor is set on the board's next pass (about 2 minutes).</p></div>
      </Panel>)
  }
  return (
    <Panel title="Book an appointment" sub="Central time · checked against the real calendar" onClose={onClose}
      foot={<><button className="bk-btn" onClick={onClose}>Cancel</button>
        <button className="bk-btn pri" onClick={book} disabled={busy}>{busy ? 'Booking…' : 'Book appointment'}</button></>}>
      <div className="bk-card">
        <div className="bk-field gold"><label>Family</label>
          {picked ? <div className="bk-line flat"><strong>{picked.family}</strong>{!leadId && <button className="bk-btn sm" onClick={() => setV({ ...v, lead_id: '' })}>Change</button>}</div>
            : <><input placeholder="Search by name, phone or email" value={q} onChange={e => setQ(e.target.value)} autoFocus />
              {hits.length > 0 && <div className="bk-list">{hits.map(f => <button key={f.lead_id} className="bk-row" onClick={() => { setV({ ...v, lead_id: f.lead_id }); setQ('') }}>
                <div><div className="t">{f.family}</div><div className="d">{f.phone || f.email || ''}{me.me.manager && f.assigned ? ' · ' + f.assigned : ''}</div></div></button>)}</div>}
              {s.length >= 2 && hits.length === 0 && <p className="faint">No family of yours matches.</p>}</>}
        </div>
        <div className="bk-grid g2">
          <div className="bk-field gold"><label>Date</label><input type="date" min={tomorrow()} value={v.date} onChange={e => setV({ ...v, date: e.target.value })} /></div>
          <div className="bk-field gold"><label>Time (CT)</label><select value={v.time} onChange={e => setV({ ...v, time: e.target.value })}><option value="" />
            {me.choices.times.map(t => <option key={t} value={to24(t)}>{t}</option>)}</select></div>
        </div>
        <div className="bk-field gold"><label>How</label><select value={v.how} onChange={e => setV({ ...v, how: e.target.value })}>{me.choices.how.map(t => <option key={t}>{t}</option>)}</select></div>
        {v.how === 'At Their Home' && <div className="bk-field gold"><label>Home address</label><input value={v.address} placeholder="Street, city, state, ZIP" onChange={e => setV({ ...v, address: e.target.value })} /></div>}
        <label className="bk-check"><input type="checkbox" checked={v.notify} onChange={e => setV({ ...v, notify: e.target.checked })} /> Send the family the usual confirmation</label>
      </div>
    </Panel>
  )
}
// No same-day appointments (owner, Nov 27): the earliest date is tomorrow.
function tomorrow() {
  const d = new Date(today() + 'T12:00:00'); d.setDate(d.getDate() + 1)
  return d.toLocaleDateString('en-CA')
}
// "10:00 AM" -> "10:00"
function to24(t) {
  const m = /^(\d{1,2}):(\d{2})\s*(AM|PM)$/i.exec(String(t).trim())
  if (!m) return t
  let h = Number(m[1]) % 12
  if (m[3].toUpperCase() === 'PM') h += 12
  return String(h).padStart(2, '0') + ':' + m[2]
}

function MoveAppointment({ id, a, onDone, onCancel }) {
  const { say } = useBk()
  const [slot, setSlot] = useState((a.date || today()) + 'T' + (a.time || '10:00'))
  const [busy, setBusy] = useState(false)
  const go = async () => {
    setBusy(true)
    const r = await send(() => api.post(R + '/appointments/' + encodeURIComponent(id) + '/reschedule', { data: { slot } }), say)
    setBusy(false)
    if (r && r.ok) { say('Moved to ' + fmtDate(slot.slice(0, 10)) + ' at ' + fmtTime(slot.slice(11, 16)) + ' CT. The family gets the confirmation.'); onDone() }
  }
  return (
    <div className="bk-card"><h2>Reschedule</h2>
      <div className="bk-field"><label>New date and time (Central)</label>
        <input type="datetime-local" step="900" value={slot} onChange={e => setSlot(e.target.value)} /></div>
      <p className="faint">The time has to be open on the calendar. The family gets the usual "your appointment moved" text or email.</p>
      <div className="bk-actions"><button className="bk-btn" onClick={onCancel}>Back</button>
        <button className="bk-btn pri" onClick={go} disabled={busy || !slot}>{busy ? 'Moving…' : 'Move appointment'}</button></div>
    </div>
  )
}

function CancelAppointment({ id, a, onDone, onCancel }) {
  const { say, me } = useBk()
  const [notify, setNotify] = useState(true)
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  const go = async () => {
    if (!reason) { say('Pick the cancellation reason.', true); return }
    setBusy(true)
    const r = await send(() => api.post(R + '/appointments/' + encodeURIComponent(id) + '/cancel', { data: { notify } }), say)
    if (r && r.ok) {
      await send(() => api.post(R + '/appointments/' + encodeURIComponent(id) + '/ticket', { data: { cancel_reason: reason } }), say)
      say('Cancelled.' + (notify ? ' The family gets the cancellation note.' : ''))
      setBusy(false)
      onDone()
      return
    }
    setBusy(false)
  }
  return (
    <div className="bk-card bk-danger"><h2>Cancel this appointment?</h2>
      <p><b>{a.family}</b> · {fmtDate(a.date)} · {fmtTime(a.time)} CT</p>
      <div className="bk-field gold"><label>Cancellation reason</label><select value={reason} onChange={e => setReason(e.target.value)}><option value="" />
        {(me.choices.cancel_reasons || []).map(x => <option key={x}>{x}</option>)}</select></div>
      <p className="faint">The appointment is marked cancelled. The family and its history stay.</p>
      <label className="bk-line flat"><span><input type="checkbox" checked={notify} onChange={e => setNotify(e.target.checked)} /> Let the family know (text/email)</span></label>
      <p className="faint">The family goes back to a person to find a new time.</p>
      <div className="bk-actions"><button className="bk-btn" onClick={onCancel}>Keep it</button>
        <button className="bk-btn pri" onClick={go} disabled={busy}>{busy ? 'Cancelling…' : 'Cancel appointment'}</button></div>
    </div>
  )
}



// Family Circle from the worklist: the network for THIS visit, or one button to
// start it (the server returns the same one if it already exists).
function SixBlockHere({ d, id, onBack }) {
  const { me, say } = useBk()
  const [key] = useState(newKey)
  const [batch, setBatch] = useState(d.evo6?.batch_id || null)
  const [busy, setBusy] = useState(false)
  if (batch) return <NetworkView id={batch} onBack={onBack} />
  const start = async () => {
    setBusy(true)
    const r = await send(() => api.post(R + '/networks', { data: { idempotency_key: key, kind: 'evo6', origin_lead_id: d.lead_id, source_appointment_id: id } }), say)
    setBusy(false)
    if (r) setBatch(r.id)
  }
  return (<div className="bk-card"><h2>Family Circle<small>0 of 6 contacts added</small></h2>
    <p>No Family Circle has been started for this visit yet.</p>
    <p className="faint">Starting one adds the family's names here. Nobody is contacted because of it.</p>
    <div className="bk-actions"><button className="bk-btn" onClick={onBack}>Back</button>
      {!me.me.view_only && <button className="bk-btn pri" disabled={busy} onClick={start}>{busy ? 'Starting…' : 'Start Family Circle'}</button>}</div></div>)
}

function NoteForm({ d, id, setDirty, onDone, onCancel }) {
  const { say } = useBk()
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const save = async () => {
    if (busy) return
    setBusy(true)
    const r = await send(() => api.post(R + '/appointments/' + encodeURIComponent(id) + '/note', { data: { note: text } }), say, 'Note saved.')
    setBusy(false)
    if (r && r.ok) onDone()
  }
  return (<div className="bk-card"><h2>Add note</h2>
    <div className="bk-field gold"><label>Note</label><textarea value={text} autoFocus onChange={e => { setText(e.target.value); setDirty(!!e.target.value) }} /></div>
    <p className="faint">Saved on the family with your name and the time. Only people at Restland see it.</p>
    <div className="bk-actions"><button className="bk-btn" onClick={onCancel}>Back</button>
      <button className="bk-btn pri" disabled={busy || text.trim().length < 2} onClick={save}>{busy ? 'Saving…' : 'Save note'}</button></div>
    {d.notes?.length > 0 && <div className="faint" style={{ marginTop: 10 }}>{d.notes.slice(0, 5).map(n => <div key={n.id}>{fmtStamp(n.at)} · {n.body}</div>)}</div>}</div>)
}

function FollowUpForm({ d, id, setDirty, onDone, onCancel }) {
  const { say } = useBk()
  const [on, setOn] = useState('')
  const [action, setAction] = useState('')
  const [busy, setBusy] = useState(false)
  const save = async () => {
    if (busy) return
    if (!on) { say('Pick the follow-up date.', true); return }
    setBusy(true)
    const r = await send(() => api.post(R + '/appointments/' + encodeURIComponent(id) + '/follow-up', { data: { on, action } }), say)
    setBusy(false)
    if (r && r.ok) { say('Follow-up scheduled for ' + fmtDate(on) + (r.assigned ? ' · ' + r.assigned : '') + '.'); onDone() }
  }
  return (<div className="bk-card"><h2>Schedule follow-up</h2>
    <div className="bk-grid g2">
      <div className="bk-field gold"><label>Follow up on</label><input type="date" min={today()} value={on} onChange={e => { setOn(e.target.value); setDirty(true) }} /></div>
      <div className="bk-field gold"><label>What it's for</label><input value={action} onChange={e => { setAction(e.target.value); setDirty(true) }} placeholder="e.g. Bring memorial options" /></div></div>
    <p className="faint">It goes on the follow-up list for {d.assigned || "the family's advisor"} on that date. It doesn't message the family.</p>
    <div className="bk-actions"><button className="bk-btn" onClick={onCancel}>Back</button>
      <button className="bk-btn pri" disabled={busy || !on || action.trim().length < 3} onClick={save}>{busy ? 'Saving…' : 'Schedule follow-up'}</button></div></div>)
}

// "Your update" (Dec 5 directive s2): the fields follow the outcome.
// Showed -> needs assessment, Six Block, sale, next steps. No-Show -> reason,
// contact attempt, next follow-up. Rescheduled / Cancelled -> reason and the
// real move or cancel on the calendar. Sheet columns (Outcome, Sold?, What was
// sold, link, notes) still go to the sheet the same way as before.
function UpdateBlock({ d, onSaved, setMode, startOutcome, compact, registerSave }) {
  const { say, refresh, me, go } = useBk()
  const a = d.appointment || {}
  const dis = d.disposition || {}
  const box = useRef(null)
  useEffect(() => { if (startOutcome && box.current) box.current.scrollIntoView({ block: 'start' }) }, [])   // eslint-disable-line react-hooks/exhaustive-deps
  const [v, setV] = useState(() => ({
    outcome: a.outcome || dis.outcome || startOutcome || '', sold: a.sold || '', sold_what: a.sold_what || '', link: a.link || '', notes: a.notes || '',
    noshow_reason: dis.noshow_reason || '', contact_attempt: dis.contact_attempt || '', follow_up_on: dis.follow_up_on || '',
    cancel_reason: dis.cancel_reason || '', further_follow_up: dis.further_follow_up ?? null, change_reason: dis.change_reason || '',
    next_action: dis.next_action || '', evo6_status: dis.evo6_status || '', evo6_reason: dis.evo6_reason || '' }))
  const [busy, setBusy] = useState(false)
  const base = useRef(null)
  if (base.current === null) base.current = JSON.stringify(v)
  const set = (k, x) => setV(o => ({ ...o, [k]: x }))
  const o = v.outcome
  const live = /^(Booked|Confirmed)/.test(a.status || '')
  // Inside the family file the outcome is saved by the ONE "Save review"
  // button (owner, Dec 6): it hands over its own save; the result says what
  // was saved. Both writes are safe to repeat (same values, no new records).
  const saveOutcome = async () => {
    const sheetKeys = ['sold', 'sold_what', 'link', 'notes'].concat(['Showed', 'No-Show'].includes(o) ? ['outcome'] : [])
    const changes = Object.fromEntries(sheetKeys.filter(k => (a[k] || '') !== v[k]).map(k => [k, v[k]]))
    try {
      if (Object.keys(changes).length) await api.patch(R + '/appointments/' + encodeURIComponent(a.id), { data: changes })
      if (o) {
        const t = { follow_up_on: v.follow_up_on || null, next_action: v.next_action }
        if (['Showed', 'No-Show'].includes(o)) t.outcome = o
        if (o === 'Showed') Object.assign(t, { evo6_status: v.evo6_status || null, evo6_reason: v.evo6_reason })
        if (o === 'No-Show') Object.assign(t, { noshow_reason: v.noshow_reason || null, contact_attempt: v.contact_attempt || null })
        if (o === 'Cancelled') Object.assign(t, { cancel_reason: v.cancel_reason || null, further_follow_up: v.further_follow_up })
        if (o === 'Rescheduled') Object.assign(t, { change_reason: v.change_reason || null })
        await api.post(R + '/appointments/' + encodeURIComponent(a.id) + '/ticket', { data: t })
      }
      base.current = JSON.stringify(v)
      return { ok: true }
    } catch (e) { return { ok: false, error: e.message || 'did not save' } }
  }
  if (registerSave) registerSave({ get dirty() { return JSON.stringify(v) !== base.current }, save: saveOutcome, outcome: o })
  const save = async () => {
    if (busy) return
    setBusy(true)
    const sheetKeys = ['sold', 'sold_what', 'link', 'notes'].concat(['Showed', 'No-Show'].includes(o) ? ['outcome'] : [])
    const changes = Object.fromEntries(sheetKeys.filter(k => (a[k] || '') !== v[k]).map(k => [k, v[k]]))
    let ok = true
    if (Object.keys(changes).length) ok = !!(await send(() => api.patch(R + '/appointments/' + encodeURIComponent(a.id), { data: changes }), say))
    if (ok && o) {
      const t = { follow_up_on: v.follow_up_on || null, next_action: v.next_action }
      if (['Showed', 'No-Show'].includes(o)) t.outcome = o
      if (o === 'Showed') Object.assign(t, { evo6_status: v.evo6_status || null, evo6_reason: v.evo6_reason })
      if (o === 'No-Show') Object.assign(t, { noshow_reason: v.noshow_reason || null, contact_attempt: v.contact_attempt || null })
      if (o === 'Cancelled') Object.assign(t, { cancel_reason: v.cancel_reason || null, further_follow_up: v.further_follow_up })
      if (o === 'Rescheduled') Object.assign(t, { change_reason: v.change_reason || null })
      ok = !!(await send(() => api.post(R + '/appointments/' + encodeURIComponent(a.id) + '/ticket', { data: t }), say))
    }
    setBusy(false)
    if (ok) { say('Saved. It reaches the sheet and the app within a couple of minutes.'); onSaved && onSaved(); refresh() }
  }
  const sel = (k, opts, blank = true) => <select value={v[k] ?? ''} onChange={e => set(k, e.target.value)}>{blank && <option value="" />}{opts.map(x => <option key={x} value={x}>{label(x)}</option>)}</select>
  const sec = (title, children, open = true) => <details className="bk-card" open={open} style={{ padding: 10, marginBottom: 8 }}><summary style={{ cursor: 'pointer', fontWeight: 600 }}>{title}</summary><div style={{ marginTop: 8 }}>{children}</div></details>
  const e6 = d.evo6 || {}
  return (
    <div className={compact ? 'bk-upd' : 'bk-card'} style={{ marginBottom: 12 }} ref={box}>
      {!compact && <h2>Your update</h2>}
      {startOutcome && !a.outcome && <p className="bk-note">Recording <b>{startOutcome === 'Showed' ? 'completed (Showed)' : 'no-show'}</b> for this visit. Fill in what's asked below, then Save. Nothing changes until you save.</p>}
      <div className="bk-field gold"><label>Outcome</label>{sel('outcome', me.choices.outcomes)}</div>

      {o === 'Showed' && <>
        {!compact && sec('Family Needs Assessment', <NeedsAssessment apptId={a.id} locked={false} />, false)}
        {sec('Family Circle · ' + num(e6.collected || 0) + ' of 6 contacts added', <>
          <div className="bk-grid g2">
            <div className="bk-field gold"><label>Collection status</label>{sel('evo6_status', me.choices.evo6)}</div>
            {v.evo6_status && v.evo6_status !== 'complete' && <div className="bk-field gold"><label>Why not complete</label><input value={v.evo6_reason} onChange={e => set('evo6_reason', e.target.value)} placeholder="e.g. family will send names later" /></div>}
          </div>
          <p className="faint">Each name is its own record with its own contact permission. A referral is never treated as permission to market.</p>
          <button className="bk-btn" onClick={() => (compact ? setMode('evo6') : go('evo6?new=' + encodeURIComponent(d.lead_id) + '&appt=' + encodeURIComponent(a.id)))}><Icon name="network" />Add referral names</button></>, !compact)}
        {sec('Sale', <>
          <div className="bk-grid g2">
            <div className="bk-field gold"><label>Sold?</label>{sel('sold', me.choices.sold)}</div>
            <div className="bk-field gold"><label>What was sold</label><input value={v.sold_what} onChange={e => set('sold_what', e.target.value)} /></div>
          </div>
          {(d.sales || []).map(x => <div key={x.id} className="bk-line flat"><span>{usd(x.net_cents)} · {label(x.status)} · {(x.lines || []).map(l => l.category + (l.quantity > 1 ? ' × ' + l.quantity : '')).join(', ')}{x.sale_date ? ' · ' + fmtDate(x.sale_date) : ''}</span></div>)}
          {v.sold === 'Yes' && <p className="faint">Record each product with its amount so it counts in your production.</p>}
          <button className="bk-btn" onClick={() => setMode('sale')}><Icon name="dollar" />Record products and amounts</button></>, true)}
        {!compact && sec('Next steps', <div className="bk-grid g2">
          <div className="bk-field gold"><label>Next action</label><input value={v.next_action} onChange={e => set('next_action', e.target.value)} placeholder="e.g. Call back with memorial options" /></div>
          <div className="bk-field gold"><label>Follow-up date</label><input type="date" value={v.follow_up_on} onChange={e => set('follow_up_on', e.target.value)} /></div></div>, true)}
      </>}

      {o === 'No-Show' && <div className="bk-grid g2">
        <div className="bk-field gold"><label>Reason, if known</label>{sel('noshow_reason', me.choices.noshow_reasons || [])}</div>
        <div className="bk-field gold"><label>Contact attempt</label>{sel('contact_attempt', me.choices.contact_attempts || [])}</div>
        <div className="bk-field gold"><label>Next follow-up date</label><input type="date" value={v.follow_up_on} onChange={e => set('follow_up_on', e.target.value)} /></div>
        <div className="bk-field gold"><label>Next action</label><input value={v.next_action} onChange={e => set('next_action', e.target.value)} /></div></div>}

      {o === 'Rescheduled' && <>
        <div className="bk-field gold"><label>Reason</label>{sel('change_reason', me.choices.reschedule_reasons || [])}</div>
        {live ? <MoveAppointment id={a.id} a={a} onDone={() => { onSaved && onSaved(); refresh() }} onCancel={() => set('outcome', '')} />
          : <p className="faint">This appointment isn't booked any more, so it can't be moved. Book a new one from the family.</p>}</>}

      {o === 'Cancelled' && <>
        <div className="bk-grid g2">
          <div className="bk-field gold"><label>Cancellation reason</label>{sel('cancel_reason', me.choices.cancel_reasons || [])}</div>
          <div className="bk-field gold"><label>More follow-up needed?</label><select value={v.further_follow_up === null ? '' : v.further_follow_up ? 'yes' : 'no'} onChange={e => set('further_follow_up', e.target.value === '' ? null : e.target.value === 'yes')}><option value="" /><option value="yes">Yes</option><option value="no">No</option></select></div>
          {v.further_follow_up && <div className="bk-field gold"><label>Follow-up date</label><input type="date" value={v.follow_up_on} onChange={e => set('follow_up_on', e.target.value)} /></div>}
        </div>
        {live && <CancelAppointment id={a.id} a={a} onDone={() => { onSaved && onSaved(); refresh() }} onCancel={() => set('outcome', '')} />}</>}

      <div className="bk-grid g2" style={{ marginTop: 8 }}>
        <div className="bk-field gold"><label>Call link / details</label><input value={v.link} onChange={e => set('link', e.target.value)} /></div>
      </div>
      {!compact && <div className="bk-field gold"><label>Team notes</label><textarea value={v.notes} onChange={e => set('notes', e.target.value)} /></div>}
      {compact && v.notes && <p className="faint">Earlier team note (kept, not editable here): {v.notes}</p>}
      {!compact && <button className="bk-btn pri" disabled={busy} onClick={save}>{busy ? 'Saving…' : 'Save'}</button>}
    </div>
  )
}

// Close Appointment Ticket — a compact step editor (s16).
function CloseTicket({ d, onDone, onSale }) {
  const { me, say, go } = useBk()
  const dis = d.disposition || {}
  const [v, setV] = useState({ outcome: dis.outcome || '', sales_disposition: dis.sales_disposition || '',
    pta_status: dis.pta_status || d.paperwork?.pta_status || '', ppg_status: dis.ppg_status || d.paperwork?.ppg_status || '',
    evo6_status: dis.evo6_status || '', evo6_reason: dis.evo6_reason || '', follow_up_on: dis.follow_up_on || '', final_notes: dis.final_notes || '' })
  const [step, setStep] = useState(0)
  const attended = v.outcome === 'Showed'
  const steps = attended ? ['Outcome', 'Needs', 'Sale', 'Paperwork', 'Family Circle', 'Notes'] : ['Outcome', 'Notes']
  const set = (k, x) => setV(o => ({ ...o, [k]: x }))
  const save = async (close, then) => {
    const r = await send(() => api.post(R + '/appointments/' + encodeURIComponent(d.appointment.id) + '/ticket',
      { data: { ...v, follow_up_on: v.follow_up_on || null, close } }), say, close ? 'Ticket closed.' : 'Draft saved.')
    if (!r) return
    if (then === 'evo6') go('evo6?new=' + encodeURIComponent(d.lead_id) + '&appt=' + encodeURIComponent(d.appointment.id))
    else if (then === 'sale') onSale()
    else onDone()
  }
  const locked = dis.closed_at && !me.me.manager
  const sel = (k, opts) => <select value={v[k]} disabled={locked} onChange={e => set(k, e.target.value)}><option value="" />{opts.map(o => <option key={o} value={o}>{label(o)}</option>)}</select>
  const cur = steps[Math.min(step, steps.length - 1)]
  return (
    <div>
      {dis.closed_at && <div className="bk-chip" style={{ marginBottom: 10 }}>Closed {fmtStamp(dis.closed_at)} by {dis.closed_by}{locked ? ' · ask management to correct it' : ''}</div>}
      <div className="bk-steps">{steps.map((s, i) => <button key={s} className={(i === step ? 'on' : '') + (i < step ? ' done' : '')} onClick={() => setStep(i)}>{i + 1}. {s}</button>)}</div>
      <div className="bk-card">
        {cur === 'Outcome' && <div className="bk-field gold"><label>How did the appointment go?</label>{sel('outcome', me.choices.outcomes)}</div>}
        {cur === 'Needs' && <NeedsAssessment apptId={d.appointment.id} locked={locked} />}
        {cur === 'Sale' && <>
          <div className="bk-field gold"><label>Sales result</label>{sel('sales_disposition', me.choices.sales_dispositions)}</div>
          {v.sales_disposition === 'closed_sale' && <p className="muted">Record the products and amounts — the ticket can close once the sale is recorded. <button className="bk-btn ghost" onClick={() => save(false, 'sale')}>Open the sale editor</button></p>}
          {['pending_decision', 'follow_up_needed'].includes(v.sales_disposition) && <div className="bk-field gold"><label>Follow up on</label><input type="date" value={v.follow_up_on} onChange={e => set('follow_up_on', e.target.value)} /></div>}
          <p className="faint">A pending decision is never counted as a closed sale.</p></>}
        {cur === 'Paperwork' && <>
          <div className="bk-field gold"><label>Permission to Access form</label>{sel('pta_status', me.choices.pta)}</div>
          <div className="bk-field gold"><label>Personal Planning Guide</label>{sel('ppg_status', me.choices.ppg)}</div>
          <p className="faint">Record what actually happened — attending doesn't complete the paperwork by itself.</p></>}
        {cur === 'Family Circle' && <>
          <div className="bk-field gold"><label>Family contacts collected</label>{sel('evo6_status', me.choices.evo6)}</div>
          {v.evo6_status && v.evo6_status !== 'complete' && <div className="bk-field gold"><label>Why not complete</label><input value={v.evo6_reason} onChange={e => set('evo6_reason', e.target.value)} placeholder="e.g. family will send names later" /></div>}
          <p className="faint">Six contacts is the goal, never a reason to invent one.</p></>}
        {cur === 'Notes' && <div className="bk-field gold"><label>Final notes</label><textarea value={v.final_notes} onChange={e => set('final_notes', e.target.value)} /></div>}
      </div>
      {!locked && <div className="bk-actions" style={{ marginTop: 12 }}>
        {step > 0 && <button className="bk-btn" onClick={() => setStep(step - 1)}>Back</button>}
        {step < steps.length - 1 && <button className="bk-btn" onClick={() => setStep(step + 1)}>Next</button>}
        <button className="bk-btn" onClick={() => save(false)}>Save draft</button>
        {v.pta_status === 'completed' && <button className="bk-btn" onClick={() => save(false, 'evo6')}><Icon name="network" />Save &amp; open Family Circle</button>}
        <button className="bk-btn pri" onClick={() => save(true)}>Save &amp; close</button>
      </div>}
    </div>
  )
}


// Family Needs Assessment (Dec 5 directive s1). Structured record on the
// server; spaces available is worked out there, not here. Saved as a draft
// until "Complete assessment"; completing creates one opportunity per need.
function NeedsAssessment({ apptId, locked }) {
  const { say } = useBk()
  const [d, , setD] = useData(R + '/appointments/' + encodeURIComponent(apptId) + '/assessment', [apptId])
  const [v, setV] = useState(null)
  const [dirty, setDirty] = useState(false)
  const [state, setState] = useState('')
  useEffect(() => {
    if (!d || v) return
    const a = d.assessment || {}
    const p = {}
    d.options.products.forEach(x => { const r = (a.products || {})[x.key] || {}
      p[x.key] = { status: r.status || '', quantity: r.quantity ?? '', value: r.value_cents != null ? (r.value_cents / 100).toFixed(2) : '', details: r.details || '', notes: r.notes || '', follow_up: !!r.follow_up } })
    setV({ spaces_owned: a.spaces_owned ?? '', spaces_occupied: a.spaces_occupied ?? '', spaces_needed: a.spaces_needed ?? '',
      pta_status: a.pta_status || '', pta_completed_on: a.pta_completed_on || '', next_action: a.next_action || '',
      follow_up_on: a.follow_up_on || '', notes: a.notes || '', products: p })
  }, [d])                                                       // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!dirty) return undefined
    const warn = e => { e.preventDefault(); e.returnValue = '' }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [dirty])
  if (!d || !v) return <Skeleton rows={6} />
  const a = d.assessment
  const set = (k, x) => { setV(o => ({ ...o, [k]: x })); setDirty(true) }
  const setP = (k, f, x) => { setV(o => ({ ...o, products: { ...o.products, [k]: { ...o.products[k], [f]: x } } })); setDirty(true) }
  const owned = v.spaces_owned === '' ? null : Number(v.spaces_owned)
  const avail = owned === null ? '—' : Math.max(owned - Number(v.spaces_occupied || 0), 0)
  const save = async complete => {
    if (state === 'saving') return
    setState('saving')
    const body = { ...v, version: a ? a.version : undefined, complete }
    ;['spaces_owned', 'spaces_occupied', 'spaces_needed'].forEach(k => { if (body[k] === '') body[k] = null })
    if (!body.pta_completed_on) body.pta_completed_on = null
    if (!body.follow_up_on) body.follow_up_on = null
    const r = await send(() => api.put(R + '/appointments/' + encodeURIComponent(apptId) + '/assessment', { data: body }), say,
      complete ? 'Assessment completed.' : 'Assessment draft saved.')
    if (!r) { setState('failed'); return }
    setState('saved'); setDirty(false)
    setD({ ...d, assessment: r.assessment, opportunities: [...(r.opportunities_created || []), ...(d.opportunities || [])] })
    if (r.opportunities_created?.length) say(r.opportunities_created.length + ' opportunit' + (r.opportunities_created.length === 1 ? 'y' : 'ies') + ' created.')
  }
  const dis = locked
  const status = a ? (a.status === 'completed' ? 'Completed' : 'Draft') : 'Not started'
  return (
    <div>
      <div className="bk-chip" style={{ marginBottom: 10 }}>Assessment: <b>{status}</b>
        {a?.updated_at ? ' · saved ' + fmtStamp(a.updated_at) : ''}{dirty ? ' · unsaved changes' : state === 'saving' ? ' · saving…' : state === 'failed' ? ' · not saved' : ''}</div>
      <h3 className="muted" style={{ margin: '4px 0 8px' }}>Cemetery property</h3>
      <div className="bk-grid g2">
        <div className="bk-field gold"><label>Spaces owned</label><input type="number" min="0" step="1" disabled={dis} value={v.spaces_owned} onChange={e => set('spaces_owned', e.target.value)} /></div>
        <div className="bk-field gold"><label>Spaces occupied</label><input type="number" min="0" step="1" disabled={dis} value={v.spaces_occupied} onChange={e => set('spaces_occupied', e.target.value)} /></div>
        <div className="bk-field"><label>Spaces available (calculated)</label><input value={avail} disabled readOnly /></div>
        <div className="bk-field gold"><label>Additional spaces needed</label><input type="number" min="0" step="1" disabled={dis} value={v.spaces_needed} onChange={e => set('spaces_needed', e.target.value)} /></div>
      </div>
      <h3 className="muted" style={{ margin: '10px 0 8px' }}>Products</h3>
      <div className="bk-grid g2">{d.options.products.map(p => { const r = v.products[p.key]; const open = ['needed', 'partial'].includes(r.status)
        return (<div key={p.key} className="bk-card" style={{ padding: 10 }}>
          <div className="bk-field gold"><label>{p.label}</label><select disabled={dis} value={r.status} onChange={e => setP(p.key, 'status', e.target.value)}>
            <option value="" />{d.options.statuses.map(o => <option key={o.key} value={o.key}>{o.label}</option>)}</select></div>
          {open && <div className="bk-grid g2">
            <div className="bk-field"><label>Quantity needed</label><input type="number" min="0" step="1" disabled={dis} value={r.quantity} onChange={e => setP(p.key, 'quantity', e.target.value)} /></div>
            <div className="bk-field"><label>Estimated value ($)</label><input inputMode="decimal" disabled={dis} value={r.value} onChange={e => setP(p.key, 'value', e.target.value)} /></div></div>}
          {(open || r.status === 'already_has') && <div className="bk-field"><label>Details</label><input disabled={dis} value={r.details} onChange={e => setP(p.key, 'details', e.target.value)} /></div>}
          {r.status && r.status !== 'not_applicable' && <div className="bk-field"><label>Notes</label><input disabled={dis} value={r.notes} onChange={e => setP(p.key, 'notes', e.target.value)} /></div>}
          {open && <label className="faint"><input type="checkbox" disabled={dis} checked={r.follow_up} onChange={e => setP(p.key, 'follow_up', e.target.checked)} /> Needs a follow-up</label>}
        </div>) })}</div>
      <h3 className="muted" style={{ margin: '10px 0 8px' }}>Permission to Access and next steps</h3>
      <div className="bk-grid g2">
        <div className="bk-field gold"><label>Permission to Access</label><select disabled={dis} value={v.pta_status} onChange={e => set('pta_status', e.target.value)}>
          <option value="" />{d.options.pta.map(o => <option key={o.key} value={o.key}>{o.label}</option>)}</select></div>
        {v.pta_status === 'completed' && <div className="bk-field gold"><label>Completed on</label><input type="date" disabled={dis} value={v.pta_completed_on} onChange={e => set('pta_completed_on', e.target.value)} /></div>}
        <div className="bk-field gold"><label>Next action</label><input disabled={dis} value={v.next_action} onChange={e => set('next_action', e.target.value)} placeholder="e.g. Send memorial options" /></div>
        <div className="bk-field gold"><label>Follow-up date</label><input type="date" disabled={dis} value={v.follow_up_on} onChange={e => set('follow_up_on', e.target.value)} /></div>
      </div>
      <div className="bk-field"><label>Advisor notes</label><textarea disabled={dis} value={v.notes} onChange={e => set('notes', e.target.value)} /></div>
      {d.opportunities?.length > 0 && <div className="bk-card" style={{ marginTop: 8 }}><h2>Opportunities for this family<small>{d.opportunities.length}</small></h2>
        {d.opportunities.map(o => <div key={o.id} className="faint">{o.label}{o.quantity ? ' × ' + o.quantity : ''}{o.est_value_cents != null ? ' · est. ' + usd(o.est_value_cents) : ''} · {label(o.status)}</div>)}
        <p className="faint">Estimated values are opportunities, not sales.</p></div>}
      {!dis && <div className="bk-actions" style={{ marginTop: 10 }}>
        <button className="bk-btn" disabled={state === 'saving'} onClick={() => save(false)}>Save assessment draft</button>
        <button className="bk-btn pri" disabled={state === 'saving'} onClick={() => save(true)}>Complete assessment</button></div>}
    </div>
  )
}

// Structured sale editor — server computes every total (s17).
export function SaleEditor({ appointmentId, leadId, onDone, onCancel }) {
  const { me, say } = useBk()
  const [key] = useState(newKey)
  const [lines, setLines] = useState([{ category: me.choices.categories[0], description: '', quantity: 1, unit_price: '', discount: '' }])
  const [h, setH] = useState({ status: 'closed', contract_ref: '', sale_date: today(), contract_discount: '', notes: '' })
  const [busy, setBusy] = useState(false)
  const preview = lines.reduce((s, l) => s + (Number(l.quantity) || 0) * (Number(String(l.unit_price).replace(/[,$]/g, '')) || 0) - (Number(String(l.discount).replace(/[,$]/g, '')) || 0), 0)
    - (Number(String(h.contract_discount).replace(/[,$]/g, '')) || 0)
  const setL = (i, k, v) => setLines(ls => ls.map((l, j) => (j === i ? { ...l, [k]: v } : l)))
  const save = async () => {
    setBusy(true)
    const r = await send(() => api.post(R + '/sales', { data: { ...h, idempotency_key: key, appointment_id: appointmentId || null,
      lead_id: leadId || null, lines: h.status === 'pending' && !lines.some(l => l.unit_price) ? [] : lines } }), say,
    h.status === 'closed' ? 'Sale recorded.' : 'Pending decision recorded.')
    setBusy(false)
    if (r) onDone(r)
  }
  return (
    <div className="bk-card">
      <h2><Icon name="dollar" width="18" />Record a sale</h2>
      <div className="bk-grid g3">
        <div className="bk-field"><label>Status</label><select value={h.status} onChange={e => setH({ ...h, status: e.target.value })}>
          <option value="closed">Closed sale</option><option value="pending">Pending decision</option></select></div>
        <div className="bk-field"><label>Contract #</label><input value={h.contract_ref} onChange={e => setH({ ...h, contract_ref: e.target.value })} /></div>
        <div className="bk-field"><label>Sale date</label><input type="date" value={h.sale_date} onChange={e => setH({ ...h, sale_date: e.target.value })} /></div>
      </div>
      {lines.map((l, i) => (
        <div key={i} className="bk-grid" style={{ gridTemplateColumns: '1.3fr 1.4fr .5fr .8fr .7fr auto', alignItems: 'end', gap: 8 }}>
          <div className="bk-field"><label>Category</label><select value={l.category} onChange={e => setL(i, 'category', e.target.value)}>{me.choices.categories.map(c => <option key={c}>{c}</option>)}</select></div>
          <div className="bk-field"><label>Product / service</label><input value={l.description} onChange={e => setL(i, 'description', e.target.value)} /></div>
          <div className="bk-field"><label>Qty</label><input inputMode="numeric" value={l.quantity} onChange={e => setL(i, 'quantity', e.target.value)} /></div>
          <div className="bk-field"><label>Unit price</label><input inputMode="decimal" value={l.unit_price} onChange={e => setL(i, 'unit_price', e.target.value)} placeholder="$" /></div>
          <div className="bk-field"><label>Discount</label><input inputMode="decimal" value={l.discount} onChange={e => setL(i, 'discount', e.target.value)} placeholder="$" /></div>
          <button className="bk-btn ghost" aria-label="Remove line" onClick={() => setLines(ls => ls.filter((_, j) => j !== i))} disabled={lines.length === 1}><Icon name="x" /></button>
        </div>))}
      <button className="bk-btn ghost" onClick={() => setLines([...lines, { category: me.choices.categories[0], description: '', quantity: 1, unit_price: '', discount: '' }])}><Icon name="plus" />Add a product</button>
      <div className="bk-grid g2" style={{ marginTop: 8 }}>
        <div className="bk-field"><label>Contract discount</label><input inputMode="decimal" value={h.contract_discount} onChange={e => setH({ ...h, contract_discount: e.target.value })} placeholder="$" /></div>
        <div className="bk-field"><label>Notes</label><input value={h.notes} onChange={e => setH({ ...h, notes: e.target.value })} /></div>
      </div>
      <p className="muted">Estimated net: <b className="money">{isFinite(preview) ? usd(Math.round(preview * 100)) : '—'}</b> <span className="faint">(the server calculates the final amounts)</span></p>
      <div className="bk-actions"><button className="bk-btn" onClick={onCancel}>Cancel</button>
        <button className="bk-btn pri" disabled={busy} onClick={save}>Save sale</button></div>
    </div>
  )
}

function Panel({ title, sub, onClose, children, foot, wide }) {
  useEffect(() => {
    const k = e => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', k)
    return () => window.removeEventListener('keydown', k)
  }, [onClose])
  return (<>
    <div className="bk-scrim" onClick={onClose} />
    <aside className={'bk-panel' + (wide ? ' wide' : '')} role="dialog" aria-modal="true" aria-label={title}>
      <div className="ph"><div style={{ minWidth: 0 }}><h3>{title}</h3>{sub && <div className="faint">{sub}</div>}</div>
        <button className="bk-iconbtn" style={{ marginLeft: 'auto' }} onClick={onClose} aria-label="Close"><Icon name="x" /></button></div>
      <div className="pb">{children}</div>
      {foot && <div className="pf">{foot}</div>}
    </aside>
  </>)
}

// ── Follow-Ups ──────────────────────────────────────────────────────────────

const FU_VIEWS = [['priority', 'Priority'], ['unread', 'New replies'], ['due', 'Due now'], ['overdue', 'Overdue'], ['today', 'Today'],
  ['upcoming', 'Upcoming'], ['completed', 'Completed'], ['delivery', 'Delivery issues'], ['all', 'All']]
const FU_PAGE = 10

export function FollowUps() {
  const { me } = useBk()
  const [w] = useData(R + '/work')
  const [st, set] = useStored('bk_fu', { view: 'priority', who: '', q: '', page: 0, urg: '', sort: '' })
  const [panel, setPanel] = useState(() => openParam())
  const [cards] = useData(R + '/follow-ups/cards')
  const back = useRef(null)
  const bar = (
    <Toolbar>{me.me.manager && <select value={st.who} onChange={e => set({ who: e.target.value, page: 0 })} aria-label="Advisor"><option value="">Every advisor</option>{(me.team || []).map(n => <option key={n}>{n}</option>)}</select>}
      <select value={st.urg || ''} onChange={e => set({ urg: e.target.value, page: 0 })} aria-label="Filter by urgency">
        <option value="">Any urgency</option><option value="high">Urgency: high</option><option value="normal">Urgency: normal</option>
        <option value="low">Urgency: low</option><option value="none">Urgency: not set</option></select>
      <select value={st.sort || ''} onChange={e => set({ sort: e.target.value, page: 0 })} aria-label="Sort">
        <option value="">Sort: default order</option><option value="urgency">Sort: urgency, high first</option></select>
      <input className="bk-famsearch" placeholder="Search families" value={st.q} onChange={e => set({ q: e.target.value, page: 0 })} aria-label="Search follow-ups" /></Toolbar>)
  if (!w) return <>{bar}<div className="bk-card"><Skeleton rows={8} /></div></>
  const t = today()
  const q = st.q.trim().toLowerCase()
  const base = w.follow_ups.filter(f => (!st.who || f.assigned === st.who)
    && (!q || [f.family, f.phone, f.email].some(x => (x || '').toLowerCase().includes(q))))
  const test = {
    priority: f => f.open, unread: f => f.open && f.new_reply, due: f => f.open && !!f.due_now && !isOverdue(f, t),
    overdue: f => isOverdue(f, t), today: f => f.open && f.follow_up_on === t,
    upcoming: f => f.open && !!f.follow_up_on && f.follow_up_on > t, completed: f => !f.open, all: () => true,
    delivery: f => !!cards?.[f.id]?.delivery_issue,
  }
  const counts = Object.fromEntries(Object.entries(test).map(([k, fn]) => [k, base.filter(fn).length]))
  const urgOf = f => cards?.[f.id]?.urgency || null
  let rows = base.filter(test[st.view] || test.priority).filter(f => !st.urg || (st.urg === 'none' ? !urgOf(f) : urgOf(f) === st.urg))
  rows = st.sort === 'urgency' ? byUrgencyField(rows, urgOf) : st.view === 'completed' ? rows.sort((x, y) => String((y.activity || {}).at || '').localeCompare(String((x.activity || {}).at || '')))
    : st.view === 'upcoming' ? rows.sort((x, y) => String(x.follow_up_on).localeCompare(String(y.follow_up_on))) : byUrgency(rows, t)
  const pages = Math.max(1, Math.ceil(rows.length / FU_PAGE))
  const page = Math.min(st.page, pages - 1)
  return (
    <div>
      {bar}
      <div className="bk-sticky"><div className="bk-seg wrap">{FU_VIEWS.map(([k, l]) => <button key={k} className={st.view === k ? 'on' : ''} onClick={() => set({ view: k, page: 0 })}>{l}<span className="n">{num(counts[k])}</span></button>)}</div></div>
      <section className="bk-card bk-fuq"><h2>Follow-up queue<small>{num(rows.length)} {rows.length === 1 ? 'follow-up' : 'follow-ups'} · {st.sort === 'urgency' ? 'Sorted by urgency: High → Normal → Low → Not set, then earliest due' : 'Default order'}{st.urg ? ' · urgency ' + (st.urg === 'none' ? 'not set' : st.urg) : ''}</small></h2>
        {rows.length === 0 ? <p className="bk-line muted">No follow-ups match these filters.</p>
          : <FuList rows={rows.slice(page * FU_PAGE, page * FU_PAGE + FU_PAGE)} cards={cards} t={t} showWho={me.me.manager} active={panel}
            onOpen={(id, el) => { back.current = el; setPanel(id) }} />}
        <Pager page={page} size={FU_PAGE} total={rows.length} set={n => set({ page: n })} /></section>
      {st.view !== 'delivery' && counts.delivery > 0 && <div className="bk-note warn"><b>Delivery issues ({num(counts.delivery)})</b> — messages the system couldn't send. The follow-ups stay open. <button className="bk-btn sm" onClick={() => set({ view: 'delivery', page: 0 })}>Open delivery issues</button></div>}
      {panel && <FollowUpWorkspace id={panel} onClose={() => { setPanel(null); const el = back.current; back.current = null; if (el && document.contains(el)) setTimeout(() => el.focus(), 0) }} />}
    </div>
  )
}


// ── Family Circle ─────────────────────────────────────────────────────────────

// Family Circle (owner, Nov 26 SS6). "View network" only opens an
// existing network; "Start Family Circle" is the one action that creates one, shown
// only to a login that may write, for a completed review with no network yet.
// The read-only preview never creates anything. Repeated clicks reuse the same
// network (server: one per completed review, plus an idempotency key).
export function Evo6({ kind = 'evo6' }) {
  const { me, say, refresh } = useBk()
  const [d] = useData(R + '/networks/reviews')
  const [pick, setPick] = useState(() => openParam())
  const [busy, setBusy] = useState('')
  const [keys] = useState(() => ({}))
  const params = new URLSearchParams(window.location.search)
  const start = async (lead, appt) => {
    if (me.me.view_only || busy) return
    keys[appt] = keys[appt] || newKey()
    setBusy(appt)
    const r = await send(() => api.post(R + '/networks', { data: { idempotency_key: keys[appt], kind, origin_lead_id: lead, source_appointment_id: appt || null } }), say)
    setBusy('')
    if (r) { setPick(r.id); refresh() }
  }
  useEffect(() => { if (params.get('new') && !me.me.view_only) start(params.get('new'), params.get('appt')) }, [])   // eslint-disable-line react-hooks/exhaustive-deps
  if (pick) return <NetworkView id={pick} onBack={() => { setPick(null); refresh() }} />
  if (!d) return <div className="bk-card"><Skeleton rows={6} /></div>
  const T = d.totals
  return (
    <div>
      {d.view_only && !me.me.demo && <p className="bk-note">Read-only preview: you can open existing networks. Starting a Family Circle is turned off here.</p>}
      <div className="bk-metrics compact">
        <Kpi l="Completed reviews" v={num(T.reviews)} /><Kpi l="Family networks" v={num(T.networks)} />
        <Kpi l="Contacts collected" v={num(T.collected)} /><Kpi l="Eligible contacts" v={num(T.eligible)} s={num(T.booked) + ' booked'} />
      </div>
      <section className="bk-card"><h2>Completed file reviews<small>{num(d.reviews.length)}</small></h2>
        {d.reviews.length === 0 ? <Empty>Families appear here after their file review appointment is marked Showed.</Empty> :
          <div className="bk-scroll"><table className="bk-compact"><thead><tr><th>Family</th><th>Review (CT)</th>{me.me.manager && <th>Advisor</th>}
            <th>Permission to Access</th><th>Network</th><th /></tr></thead>
            <tbody>{d.reviews.map(r => <tr key={r.appointment_id}>
              <td data-l="Family"><b>{r.family}</b></td>
              <td data-l="Review">{fmtDate(r.date, { month: 'short', day: 'numeric' })} · {fmtTime(r.time)}</td>
              {me.me.manager && <td data-l="Advisor">{r.assigned || '—'}</td>}
              <td data-l="Permission">{label(r.pta)}</td>
              <td data-l="Network">{r.network ? <>{label(r.network.status)}<div className="sub">{num(r.network.collected)} contacts · {num(r.network.eligible)} eligible · {num(r.network.booked)} booked</div></> : <span className="muted">Not started</span>}</td>
              <td className="act">{r.network ? <button className="bk-btn sm" onClick={() => setPick(r.network.id)}>View network</button>
                : r.can_start ? <button className="bk-btn sm pri" disabled={busy === r.appointment_id} onClick={() => start(r.lead_id, r.appointment_id)}>{busy === r.appointment_id ? 'Starting…' : 'Start Family Circle'}</button>
                  : <span className="faint">{d.view_only && !me.me.demo ? 'Not started · preview' : 'Not started'}</span>}</td></tr>)}</tbody></table></div>}
      </section>
    </div>
  )
}

function NetworkView({ id, onBack }) {
  const { me, say, refresh } = useBk()
  const [b, , setB] = useData(R + '/networks/' + encodeURIComponent(id), [id])
  const [edit, setEdit] = useState(null)
  const [listMode, setListMode] = useState(false)
  if (!b) return <div className="bk-card"><Skeleton rows={6} /></div>
  const reload = () => api.get(R + '/networks/' + encodeURIComponent(id)).then(setB).catch(() => {})
  const p = b.progress
  return (
    <div className="bk-grid">
      <div className="bk-bar"><button className="bk-btn" onClick={onBack}>‹ All networks</button>
        <div className="bk-seg" style={{ marginLeft: 'auto' }}><button className={!listMode ? 'on' : ''} onClick={() => setListMode(false)}>Network</button><button className={listMode ? 'on' : ''} onClick={() => setListMode(true)}>List</button></div></div>
      <div className="bk-grid split">
        <div className="bk-card" style={{ background: 'linear-gradient(160deg,#FFFFFF,#F2FAF5)' }}>
          <h2>{b.origin_family || 'Family'}<small>{b.label} · {b.submitting_advisor}</small></h2>
          <p className="bk-progress-line"><b>{num(p.collected || 0)} of 6 contacts added</b>{(p.collected || 0) > 6 ? ' (more than six kept)' : ''}</p>
          {listMode ? (
            <table className="bk-table"><thead><tr><th>Name</th><th>Relationship</th><th>Contact</th><th>Status</th><th>Campaign</th></tr></thead>
              <tbody>{b.contacts.map(c => <tr key={c.id} className="click" onClick={() => setEdit(c)}><td>{c.first_name} {c.last_name}</td><td>{c.relationship}</td>
                <td>{c.phone || c.email}</td><td>{c.eligible ? 'Eligible' : c.eligibility_reason}</td><td>{label(c.enrollment_state)}</td></tr>)}</tbody></table>
          ) : <Network batch={b} onPick={setEdit} onAdd={me.me.view_only ? undefined : () => setEdit({})} />}
          {me.me.view_only ? <p className="faint">Read-only preview: contacts can be viewed, not added or changed.</p>
            : <button className="bk-btn" onClick={() => setEdit({})}><Icon name="plus" />Add a family contact</button>}
        </div>
        <div className="bk-grid">
          <div className="bk-card"><h2>Progress</h2>
            <div className="bk-progress">{[['Collected', p.collected], ['Validated', p.validated], ['Eligible', p.eligible], ['Pending check', p.pending_verification],
              ['Enrolled', p.enrolled], ['Contacted', p.contacted], ['Booked', p.appointments_booked], ['Sales', p.sales_attributed]].map(([l, n]) =>
              <div key={l}><b>{n}</b><span>{l}</span></div>)}</div>
            <p className="faint">Status: {label(b.collection_status)}. Six is the goal — fewer is fine with a reason.</p>
            {b.collection_status !== 'complete' && <ExplainBatch b={b} onSaved={reload} />}
          </div>
          <div className="bk-card"><h2>Legend</h2>
            <div className="bk-actions"><span className="badge ok">● Eligible / enrolled</span><span className="badge gold">● Pending review</span>
              <span className="badge">○ Empty</span><span className="badge err">● Suppressed / invalid</span></div></div>
        </div>
      </div>
      {edit && <ContactPanel batch={b} c={edit} onClose={() => setEdit(null)} onSaved={() => { reload(); refresh() }} manager={me.me.manager} />}
    </div>
  )
}

function ExplainBatch({ b, onSaved }) {
  const { say } = useBk()
  const [t, setT] = useState(b.explanation || '')
  return (<div className="bk-field"><label>Why fewer than six (optional)</label>
    <div className="bk-actions"><input style={{ flex: 1 }} value={t} onChange={e => setT(e.target.value)} />
      <button className="bk-btn" onClick={async () => { if (await send(() => api.patch(R + '/networks/' + b.id, { data: { explanation: t } }), say, 'Saved.')) onSaved() }}>Save</button></div></div>)
}

function ContactPanel({ batch, c, onClose, onSaved, manager }) {
  const { say } = useBk()
  const [v, setV] = useState({ first_name: c.first_name || '', last_name: c.last_name || '', relationship: c.relationship || '', phone: c.phone || '',
    email: c.email || '', street: c.street || '', city: c.city || '', state: c.state || 'TX', zip: c.zip_code || '', notes: c.notes || '', outreach_authorized: !!c.outreach_authorized })
  const save = async () => {
    const path = R + '/networks/' + batch.id + '/contacts' + (c.id ? '/' + c.id : '')
    const r = await send(() => (c.id ? api.patch(path, { data: v }) : api.post(path, { data: v })), say, c.id ? 'Contact saved.' : 'Contact added.')
    if (r) { onSaved(); onClose() }
  }
  const enroll = async action => { if (await send(() => api.post(R + '/contacts/' + c.id + '/enrollment', { data: { action } }), say, 'Updated.')) { onSaved(); onClose() } }
  const F = (k, l, extra = {}) => <div className="bk-field"><label>{l}</label><input value={v[k]} onChange={e => setV({ ...v, [k]: e.target.value })} {...extra} /></div>
  return (
    <Panel title={c.id ? `${c.first_name || ''} ${c.last_name || ''}` : 'New family contact'} sub={c.id ? (c.eligible ? 'Eligible' : c.eligibility_reason) : batch.origin_family} onClose={onClose}
      foot={<>{c.id && c.eligible && c.enrollment_state === 'not_enrolled' && <button className="bk-btn" onClick={() => enroll('request')}>Request campaign</button>}
        {c.id && manager && c.enrollment_state === 'pending_approval' && <button className="bk-btn" onClick={() => enroll('approve')}>Approve enrollment</button>}
        {c.id && ['pending_approval', 'enrolled'].includes(c.enrollment_state) && <button className="bk-btn" onClick={() => enroll('stop')}>Stop</button>}
        <button className="bk-btn pri" onClick={save}>Save</button></>}>
      <div className="bk-grid g2">{F('first_name', 'First name')}{F('last_name', 'Last name')}{F('relationship', 'Relationship')}
        {F('phone', 'Phone', { inputMode: 'tel' })}{F('email', 'Email', { inputMode: 'email' })}{F('street', 'Street address')}
        {F('city', 'City')}{F('state', 'State')}{F('zip', 'ZIP', { inputMode: 'numeric' })}</div>
      <div className="bk-field"><label>Notes</label><textarea value={v.notes} onChange={e => setV({ ...v, notes: e.target.value })} /></div>
      <label style={{ display: 'flex', gap: 8, alignItems: 'flex-start' }}><input type="checkbox" checked={v.outreach_authorized} onChange={e => setV({ ...v, outreach_authorized: e.target.checked })} />
        <span>This person agreed to be contacted about Restland (documented). The Permission to Access form alone isn't permission to text or call.</span></label>
      {c.id && <p className="faint">Campaign: {label(c.enrollment_state)}. Nothing is sent until management approves and the message template is approved.</p>}
    </Panel>
  )
}

// ── Aftercare Circles ───────────────────────────────────────────────────────────────

const ADD_FLOW = ['intake', 'review', 'contact', 'assist', 'resolved']

export function AddLeads() {
  const { me, say, refresh } = useBk()
  const [d] = useData(R + '/add-leads')
  const [open, setOpen] = useState(() => openParam())
  const [intake, setIntake] = useState(false)
  if (!d) return <div className="bk-card"><Skeleton rows={6} /></div>
  const cases = d.cases
  const count = s => cases.filter(c => c.status === s).length
  const sel = cases.find(c => c.id === open)
  return (
    <div className="bk-grid">
      <section className="bk-hero" style={{ background: 'linear-gradient(120deg,#FBF5E8,#FFFFFF)', borderColor: '#EFE3C6' }}>
        <h2>Aftercare Circle Center</h2><p>Compassionate, timely family assistance.</p>
        <div className="chips">{[['intake', 'New'], ['review', 'Awaiting review'], ['contact', 'Contact attempted'], ['assist', 'In progress'], ['waiting_family', 'Waiting on family'], ['resolved', 'Resolved']].map(([s, l]) =>
          <span key={s} className="bk-chip"><b>{count(s)}</b> {l}</span>)}</div>
        <div style={{ marginTop: 12 }}><button className="bk-btn pri" onClick={() => setIntake(true)}><Icon name="plus" />New Aftercare Circle</button></div>
      </section>
      <div className="bk-grid g2">{cases.filter(c => c.status !== 'resolved').map(c => (
        <div key={c.id} className="bk-card" style={{ cursor: 'pointer', borderColor: c.priority === 'urgent' ? '#E7D6AE' : undefined }} onClick={() => setOpen(c.id)}>
          <h2><Icon name="heart" width="16" />{c.deceased_name}<small>{fmtDate(c.reported_at)}</small></h2>
          <dl className="bk-kv"><dt>Family contact</dt><dd>{c.contact_name || '—'} {c.contact_relationship ? `(${c.contact_relationship})` : ''}</dd>
            <dt>Needs</dt><dd>{c.immediate_needs || '—'}</dd><dt>Best time</dt><dd>{c.preferred_time || '—'}</dd>
            {me.me.manager && <><dt>Advisor</dt><dd>{c.assigned_advisor || 'Not assigned'}</dd></>}</dl>
          <div className="bk-steps" style={{ marginTop: 10, marginBottom: 0 }}>{ADD_FLOW.map(s => <button key={s} className={c.status === s ? 'on' : ADD_FLOW.indexOf(s) < ADD_FLOW.indexOf(c.status) ? 'done' : ''} tabIndex="-1">{label(s)}</button>)}</div>
        </div>))}</div>
      {cases.length === 0 && <div className="bk-card"><Empty>No Aftercare Circles yet.</Empty></div>}
      {intake && <AddIntake onClose={() => setIntake(false)} onSaved={() => { setIntake(false); refresh() }} />}
      {sel && <AddCasePanel c={sel} onClose={() => setOpen(null)} onSaved={() => refresh()} />}
    </div>
  )
}

function AddIntake({ onClose, onSaved }) {
  const { say, me } = useBk()
  const [key] = useState(newKey)
  const [v, setV] = useState({ deceased_name: '', date_of_passing: '', report_source: '', contact_name: '', contact_relationship: '', contact_phone: '',
    contact_email: '', preferred_channel: 'phone', preferred_time: '', immediate_needs: '', arrangement_status: '', priority: 'high', notes: '', assigned_advisor: '' })
  const F = (k, l, t = 'text') => <div className="bk-field"><label>{l}</label><input type={t} value={v[k]} onChange={e => setV({ ...v, [k]: e.target.value })} /></div>
  const save = async () => { if (await send(() => api.post(R + '/add-leads', { data: { ...v, idempotency_key: key, date_of_passing: v.date_of_passing || null } }), say, 'Aftercare Circle created — the advisor is notified.')) onSaved() }
  return (
    <Panel title="New Aftercare Circle" sub="Human-led. Nothing is sent to the family automatically." onClose={onClose} foot={<button className="bk-btn pri" onClick={save}>Create case</button>}>
      <div className="bk-grid g2">{F('deceased_name', 'Name of the person who passed')}{F('date_of_passing', 'Date of passing (if known)', 'date')}
        {F('contact_name', 'Family contact')}{F('contact_relationship', 'Relationship')}{F('contact_phone', 'Phone', 'tel')}{F('contact_email', 'Email', 'email')}
        {F('preferred_time', 'Best time to reach them')}{F('report_source', 'How we learned')}</div>
      <div className="bk-field"><label>Immediate needs</label><textarea value={v.immediate_needs} onChange={e => setV({ ...v, immediate_needs: e.target.value })} /></div>
      <div className="bk-grid g2"><div className="bk-field"><label>Priority</label><select value={v.priority} onChange={e => setV({ ...v, priority: e.target.value })}>{['normal', 'high', 'urgent'].map(p => <option key={p}>{p}</option>)}</select></div>
        {me.me.manager && <div className="bk-field"><label>Advisor</label><select value={v.assigned_advisor} onChange={e => setV({ ...v, assigned_advisor: e.target.value })}><option value="">Assign automatically</option>{(me.team || []).map(n => <option key={n}>{n}</option>)}</select></div>}</div>
    </Panel>
  )
}

function AddCasePanel({ c, onClose, onSaved }) {
  const { me, say, go } = useBk()
  const [v, setV] = useState({ status: c.status, notes: c.notes || '', resolution: c.resolution || '', immediate_needs: c.immediate_needs || '', assigned_advisor: c.assigned_advisor || '' })
  const [key] = useState(newKey)
  const save = async () => {
    const data = { ...v }
    if (!me.me.manager) delete data.assigned_advisor
    if (await send(() => api.patch(R + '/add-leads/' + c.id, { data }), say, 'Saved.')) { onSaved(); onClose() }
  }
  const network = async () => { const r = await send(() => api.post(R + '/networks', { data: { idempotency_key: key, kind: 'add', add_case_id: c.id } }), say); if (r) go('evo6?open=' + r.id) }
  return (
    <Panel title={c.deceased_name} sub={`Reported ${fmtDate(c.reported_at)} · ${label(c.priority)} priority`} onClose={onClose}
      foot={<>{me.me.manager && c.contact_phone && <a className="bk-btn" href={'tel:' + c.contact_phone}><Icon name="phone" />Call {c.contact_name || ''}</a>}
        <button className="bk-btn" onClick={network}><Icon name="network" />Family network</button><button className="bk-btn pri" onClick={save}>Save</button></>}>
      <div className="bk-steps">{ADD_FLOW.map(s => <button key={s} className={v.status === s ? 'on' : ''} onClick={() => setV({ ...v, status: s })}>{label(s)}</button>)}</div>
      <div className="bk-card" style={{ marginBottom: 12 }}><dl className="bk-kv"><dt>Family contact</dt><dd>{c.contact_name} {c.contact_relationship ? `(${c.contact_relationship})` : ''}</dd>
        <dt>Phone</dt><dd>{c.contact_phone || '—'}</dd><dt>Email</dt><dd>{c.contact_email || '—'}</dd><dt>Best time</dt><dd>{c.preferred_time || '—'}</dd>
        <dt>Verification</dt><dd>{label(c.verification_status)}</dd></dl></div>
      <div className="bk-field"><label>Immediate needs</label><textarea value={v.immediate_needs} onChange={e => setV({ ...v, immediate_needs: e.target.value })} /></div>
      <div className="bk-field"><label>Notes</label><textarea value={v.notes} onChange={e => setV({ ...v, notes: e.target.value })} /></div>
      <div className="bk-field"><label>How the family was helped</label><textarea value={v.resolution} onChange={e => setV({ ...v, resolution: e.target.value })} /></div>
      {me.me.manager && <div className="bk-field"><label>Advisor</label><select value={v.assigned_advisor} onChange={e => setV({ ...v, assigned_advisor: e.target.value })}>{(me.team || []).map(n => <option key={n}>{n}</option>)}</select></div>}
      <p className="faint">Family care comes first — no sales appointment is required to help.</p>
    </Panel>
  )
}

// ── Families ────────────────────────────────────────────────────────────────

// My Families (owner's compact mockup): a searchable table, 25 a page, with a
// result count. Search and page are kept when you come back. Rows come from
// the caller's own work only (the server scopes /work); contact, advisor and
// follow-up columns show what this login is allowed to see.
const FAM_KEY = 'bk_families'
const FAM_PAGE = 10
export function Families() {
  const { me } = useBk()
  const [w] = useData(R + '/work')
  const [st, setSt] = useState(() => { try { return { q: '', page: 0, ...JSON.parse(sessionStorage.getItem(FAM_KEY) || '{}') } } catch { return { q: '', page: 0 } } })
  const set = patch => setSt(cur => { const n = { ...cur, ...patch }; try { sessionStorage.setItem(FAM_KEY, JSON.stringify(n)) } catch { /* ignore */ } return n })
  const [open, setOpen] = useState(() => openParam())
  const [wopts] = useData(R + '/walk-ins/options')
  const wq = new URLSearchParams(Object.entries({ garden: st.garden || '', interest: st.interest || '', source: st.walkin ? 'front_desk_walk_in' : '' }).filter(([, x]) => x)).toString()
  const [wl] = useData(R + '/walk-ins' + (wq ? '?' + wq : ''), [wq])
  const filtering = !!(st.garden || st.interest || st.walkin)
  const bar = <Toolbar>
    <select value={st.garden || ''} onChange={e => set({ garden: e.target.value, page: 0 })} aria-label="Garden"><option value="">Any garden</option>
      {(wopts?.gardens || []).map(g => <option key={g}>{g}</option>)}</select>
    <select value={st.interest || ''} onChange={e => set({ interest: e.target.value, page: 0 })} aria-label="Interest in nearby spaces"><option value="">Any interest</option>
      {(wopts?.nearby_interest || []).map(x => <option key={x} value={x}>{'Nearby spaces: ' + (WI_LABEL[x] || x)}</option>)}</select>
    <label className="bk-check"><input type="checkbox" checked={!!st.walkin} onChange={e => set({ walkin: e.target.checked, page: 0 })} /> Walk-ins only</label>
    <input className="bk-famsearch" placeholder="Search families" value={st.q} onChange={e => set({ q: e.target.value, page: 0 })} aria-label="Search families" /></Toolbar>
  if (!w) return <>{bar}<div className="bk-card"><Skeleton rows={6} /></div></>
  const t = today()
  const fam = new Map()
  for (const a of [...w.appointments, ...w.follow_ups]) {
    if (!a.lead_id) continue
    const f = fam.get(a.lead_id) || { lead_id: a.lead_id, family: a.family, phone: a.phone, email: a.email, assigned: a.assigned, open_fu: 0, next: null }
    if (a.open) f.open_fu += 1
    if (a.date && a.date >= t && /^(Booked|Confirmed)/.test(a.status || '') && (!f.next || a.date + a.time < f.next.date + f.next.time)) f.next = a
    if (!f.phone && a.phone) f.phone = a.phone
    if (!f.email && a.email) f.email = a.email
    fam.set(a.lead_id, f)
  }
  // families known from front-desk visits (Dec 6), with their gardens
  const visits = new Map()
  for (const x of (wl?.items || [])) {
    const g = visits.get(x.lead_id) || { gardens: new Set(), last: x.visited_at }
    x.loved_ones.forEach(l => l.garden && g.gardens.add(l.garden)); visits.set(x.lead_id, g)
    if (!fam.has(x.lead_id)) fam.set(x.lead_id, { lead_id: x.lead_id, family: x.visitor, phone: x.phone, email: x.email, assigned: x.assigned_advisor, open_fu: 0, next: null })
  }
  const q = st.q.trim().toLowerCase()
  const list = [...fam.values()].filter(f => !filtering || visits.has(f.lead_id)).filter(f => !q || [f.family, f.phone, f.email].some(x => (x || '').toLowerCase().includes(q)))
    .sort((x, y) => String(x.family).localeCompare(String(y.family)))
  const pages = Math.max(1, Math.ceil(list.length / FAM_PAGE))
  const page = Math.min(st.page, pages - 1)
  const shown = list.slice(page * FAM_PAGE, page * FAM_PAGE + FAM_PAGE)
  return (
    <div>
      {bar}
      <section className="bk-card"><h2>Family directory<small>{num(list.length)} {list.length === 1 ? 'family' : 'families'}{q ? ' match' : ''}</small></h2>
        {list.length === 0 ? <p className="bk-line muted">No matching families.</p> : <>
          <div className="bk-scroll"><table className="bk-compact bk-fam"><thead><tr><th>Family</th><th className="sec">Phone</th><th className="sec">Email</th>
            {me.me.manager && <th className="sec">Advisor</th>}<th>Open follow-ups</th><th>Next appointment</th><th className="sec">Walk-in gardens</th><th /></tr></thead>
            <tbody>{shown.map(f => <tr key={f.lead_id}>
              <td data-l="Family"><b>{f.family}</b></td><td className="sec" data-l="Phone">{f.phone || '—'}</td><td className="wrap sec" data-l="Email">{f.email || '—'}</td>
              {me.me.manager && <td className="sec" data-l="Advisor">{f.assigned || '—'}</td>}
              <td data-l="Follow-ups">{f.open_fu || '—'}</td>
              <td data-l="Next">{f.next ? <>{fmtDate(f.next.date, { month: 'short', day: 'numeric' })} · {fmtTime(f.next.time)} <VisitTag v={f.next.visit} /></> : '—'}</td>
              <td className="sec" data-l="Walk-in gardens">{visits.has(f.lead_id) ? [...visits.get(f.lead_id).gardens].join(', ') || 'Walk-in · garden not known' : '—'}</td>
              <td className="act"><button className="bk-btn sm" onClick={() => setOpen(f.lead_id)}>Open family</button></td></tr>)}</tbody></table></div>
          <Pager page={page} size={FAM_PAGE} total={list.length} set={n => set({ page: n })} /></>}
      </section>
      {open && <FamilyPanel id={open} onClose={() => setOpen(null)} />}
    </div>
  )
}

function FamilyPanel({ id, onClose }) {
  const { me, say } = useBk()
  const [d, , setD] = useData(R + '/families/' + encodeURIComponent(id), [id])
  const [tab, setTab] = useState('overview')
  const [booking, setBooking] = useState(false)
  if (!d) return <Panel title="Family" onClose={onClose}><Skeleton rows={6} /></Panel>
  const f = d.family
  const pw = async (k, val) => { if (await send(() => api.patch(R + '/families/' + id + '/paperwork', { data: { [k]: val } }), say, 'Saved.')) api.get(R + '/families/' + id).then(setD) }
  return (
    <Panel title={`${f.first_name || ''} ${f.last_name || ''}`} sub={[f.phone, f.email].filter(Boolean).join(' · ')} onClose={onClose}
      foot={!me.me.view_only && <button className="bk-btn pri" onClick={() => setBooking(true)}>Book appointment</button>}>
      {booking && <NewAppointment leadId={id} onClose={() => setBooking(false)} />}
      <div className="bk-seg" style={{ marginBottom: 12 }}>{['overview', 'appointments', 'follow-ups', 'paperwork', 'network', 'sales', 'activity'].map(t =>
        <button key={t} className={tab === t ? 'on' : ''} onClick={() => setTab(t)}>{label(t)}</button>)}</div>
      {tab === 'overview' && <FamilyVisits leadId={id} />}
      {tab === 'overview' && <div className="bk-card"><dl className="bk-kv"><dt>Address</dt><dd>{[f.street, f.city, f.state, f.zip].filter(Boolean).join(', ') || '—'}</dd>
        <dt>Came from</dt><dd>{label(f.source)}</dd><dt>Appointments</dt><dd>{d.appointments.length}</dd><dt>Follow-ups</dt><dd>{d.follow_ups.length}</dd>
        <dt>Permission to Access</dt><dd>{label(d.paperwork.pta_status)}</dd><dt>Planning Guide</dt><dd>{label(d.paperwork.ppg_status)}</dd>
        <dt>Texts / email</dt><dd>{f.allow_sms === false ? 'Texts off' : 'Texts on'} · {f.allow_email === false ? 'Email off' : 'Email on'}</dd></dl></div>}
      {tab === 'appointments' && <div className="bk-card">{d.appointments.length ? d.appointments.map(a => <div key={a.id} className="bk-row"><div className="ic"><Icon name="calendar" /></div><div><div className="t">{fmtDate(a.date)} · {fmtTime(a.time)}</div><div className="d">{a.how}</div></div><div className="r"><Pill>{a.outcome || a.status}</Pill></div></div>) : <Empty>None.</Empty>}</div>}
      {tab === 'follow-ups' && <div className="bk-card">{d.follow_ups.length ? d.follow_ups.map(x => <div key={x.id} className="bk-row"><div className="ic"><Icon name="repeat" /></div><div><div className="t">{(x.why || '').split('\n')[0]}</div><div className="d">{x.fu_result || x.said}</div></div><div className="r"><span className="badge">{x.status}</span></div></div>) : <Empty>None.</Empty>}</div>}
      {tab === 'paperwork' && <div className="bk-card">
        <div className="bk-field gold"><label>Permission to Access</label><select value={d.paperwork.pta_status} onChange={e => pw('pta_status', e.target.value)}>{me.choices.pta.map(o => <option key={o} value={o}>{label(o)}</option>)}</select></div>
        <div className="bk-field gold"><label>Personal Planning Guide</label><select value={d.paperwork.ppg_status} onChange={e => pw('ppg_status', e.target.value)}>{me.choices.ppg.map(o => <option key={o} value={o}>{label(o)}</option>)}</select></div>
        <p className="faint">Permission to Access is about who may see the family's file — not permission to send marketing.</p></div>}
      {tab === 'network' && <div className="bk-card">{d.evo6.length ? d.evo6.map(b => <div key={b.id}>{b.label}: {b.progress.collected} contacts · {label(b.collection_status)}</div>) : <Empty>No family network yet.</Empty>}
        {d.named_in.length > 0 && <p className="faint">Also named in {d.named_in.length} other family network(s).</p>}</div>}
      {tab === 'sales' && <div className="bk-card">{d.sales.length ? d.sales.map(s => <div key={s.id} className="bk-row"><div className="ic"><Icon name="dollar" /></div><div><div className="t">{usd(s.net_cents)}</div><div className="d">{label(s.acquisition_source)} · {s.contract_ref || ''}</div></div><div className="r"><span className="badge">{label(s.status)}</span></div></div>) : <Empty>No sales recorded.</Empty>}</div>}
      {tab === 'activity' && <div className="bk-card"><Timeline leadId={id} limit={30} /></div>}
    </Panel>
  )
}

// ── Service requests ────────────────────────────────────────────────────────

export function Service() {
  const { me, say, refresh } = useBk()
  const [d] = useData(R + '/service-requests')
  const [open, setOpen] = useState(() => openParam())
  const [add, setAdd] = useState(false)
  if (!d) return <div className="bk-card"><Skeleton rows={5} /></div>
  const sel = d.requests.find(r => r.id === open)
  return (
    <div className="bk-grid">
      <Toolbar><button className="bk-btn pri" onClick={() => setAdd(true)}><Icon name="plus" />New service request</button></Toolbar>
      <div className="bk-card">{d.requests.length === 0 ? <Empty>No service requests.</Empty> : <div className="bk-list">{d.requests.map(r => (
        <div key={r.id} className="bk-row" onClick={() => setOpen(r.id)} role="button" tabIndex="0"><div className={'ic' + (r.priority === 'urgent' ? ' err' : '')}><Icon name="wrench" /></div>
          <div><div className="t">{r.family || 'Family'}</div><div className="d">{r.description}</div></div>
          <div className="r"><span className={'badge' + (['resolved', 'closed'].includes(r.status) ? ' ok' : '')}>{label(r.status)}</span><span className="faint">{r.assigned_to}</span></div></div>))}</div>}</div>
      {(add || sel) && <ServicePanel r={sel} onClose={() => { setAdd(false); setOpen(null) }} onSaved={refresh} manager={me.me.manager} />}
    </div>
  )
}

function ServicePanel({ r, onClose, onSaved, manager }) {
  const { me, say } = useBk()
  const [v, setV] = useState({ family_name: r?.family || '', description: r?.description || '', priority: r?.priority || 'normal', status: r?.status || 'new',
    notes: r?.notes || '', resolution: r?.resolution || '', assigned_to: r?.assigned_to || '' })
  const save = async () => {
    const data = { ...v }
    if (!manager) delete data.assigned_to
    if (!r) delete data.status
    const out = await send(() => (r ? api.patch(R + '/service-requests/' + r.id, { data }) : api.post(R + '/service-requests', { data })), say, 'Saved.')
    if (out) { onSaved(); onClose() }
  }
  return (
    <Panel title={r ? 'Service request' : 'New service request'} onClose={onClose} foot={<button className="bk-btn pri" onClick={save}>Save</button>}>
      <div className="bk-field"><label>Family</label><input value={v.family_name} onChange={e => setV({ ...v, family_name: e.target.value })} /></div>
      <div className="bk-field"><label>What the family needs</label><textarea value={v.description} onChange={e => setV({ ...v, description: e.target.value })} /></div>
      <div className="bk-grid g2"><div className="bk-field"><label>Priority</label><select value={v.priority} onChange={e => setV({ ...v, priority: e.target.value })}>{['normal', 'high', 'urgent'].map(p => <option key={p}>{p}</option>)}</select></div>
        {r && <div className="bk-field"><label>Status</label><select value={v.status} onChange={e => setV({ ...v, status: e.target.value })}>{me.choices.service_status.map(s => <option key={s} value={s}>{label(s)}</option>)}</select></div>}
        {manager && <div className="bk-field"><label>Assigned to</label><select value={v.assigned_to} onChange={e => setV({ ...v, assigned_to: e.target.value })}><option value="">—</option>{(me.team || []).map(n => <option key={n}>{n}</option>)}</select></div>}</div>
      <div className="bk-field"><label>Notes</label><textarea value={v.notes} onChange={e => setV({ ...v, notes: e.target.value })} /></div>
      {r && <div className="bk-field"><label>Resolution</label><textarea value={v.resolution} onChange={e => setV({ ...v, resolution: e.target.value })} /></div>}
      <p className="faint">Family service never depends on a purchase.</p>
    </Panel>
  )
}

// ── Sales & Revenue ─────────────────────────────────────────────────────────

export function Sales() {
  const { me, say, refresh } = useBk()
  const [d] = useData(R + '/sales')
  const [perf] = useData(R + '/performance?range=this_month')
  const [open, setOpen] = useState(() => openParam())
  const [rec, setRec] = useState(false)
  if (!d || !perf) return <div className="bk-card"><Skeleton rows={6} /></div>
  const m = perf.metrics
  const sel = d.sales.find(s => s.id === open)
  return (
    <div className="bk-grid">
      <section className="bk-hero money"><div className="faint">{perf.range.label} · closed contract value (not cash collected)</div>
        <h2 className="money" style={{ fontSize: 34 }}>{usd(m.closed_value_cents)}</h2>
        <div className="chips"><span className="bk-chip"><b>{m.closed_contracts}</b> closed contracts</span><span className="bk-chip"><b>{usd(m.average_contract_cents)}</b> average</span>
          <span className="bk-chip"><b>{m.pending_opportunities}</b> pending decisions</span>
          {m.missing_sale_amounts > 0 && <span className="bk-chip warn"><b>{m.missing_sale_amounts}</b> sold without amounts</span>}</div>
        <div style={{ marginTop: 12 }}><button className="bk-btn pri" onClick={() => setRec(true)}><Icon name="plus" />Record a sale</button></div></section>
      <div className="bk-grid g2">
        <div className="bk-card"><h2>By source</h2><Bars data={perf.closed_value_by_source_cents} /></div>
        <div className="bk-card"><h2>By product category</h2><Bars data={perf.closed_value_by_category_cents} labels={{}} /></div>
      </div>
      <div className="bk-card"><h2>Sales<small>{d.sales.length}</small></h2>
        {d.sales.length === 0 ? <Empty>No sales recorded yet.</Empty> : <div className="bk-scroll"><table className="bk-table"><thead><tr><th>Date</th><th>Net</th><th>Status</th><th>Source</th><th>Closing advisor</th><th>Contract</th></tr></thead>
          <tbody>{d.sales.map(s => <tr key={s.id} className="click" onClick={() => setOpen(s.id)}><td>{fmtDate(s.sale_date)}</td><td className="money">{usd(s.net_cents)}</td>
            <td>{label(s.status)}{s.amount_missing ? ' · amount missing' : ''}</td><td>{label(s.acquisition_source)}</td><td>{s.closing_advisor}</td><td>{s.contract_ref}</td></tr>)}</tbody></table></div>}</div>
      <MyProduction />
      <Opportunities />
      {rec && <Panel title="Record a sale" onClose={() => setRec(false)}><PickAppointment onPick={id => setRec(id)} />{typeof rec === 'string' && <SaleEditor appointmentId={rec} onDone={() => { setRec(false); refresh() }} onCancel={() => setRec(false)} />}</Panel>}
      {sel && <SalePanel s={sel} onClose={() => setOpen(null)} onSaved={refresh} manager={me.me.manager} />}
    </div>
  )
}

function PickAppointment({ onPick }) {
  const [w] = useData(R + '/work')
  if (!w) return <Skeleton />
  const done = w.appointments.filter(a => (a.outcome || a.status) === 'Showed')
  return (<div className="bk-field"><label>Which appointment?</label><select defaultValue="" onChange={e => e.target.value && onPick(e.target.value)}>
    <option value="">Pick an attended appointment</option>{done.map(a => <option key={a.id} value={a.id}>{a.family} · {fmtDate(a.date)}</option>)}</select></div>)
}

function SalePanel({ s, onClose, onSaved, manager }) {
  const { say } = useBk()
  const [reason, setReason] = useState('')
  const [st, setSt] = useState(s.status)
  const save = async () => { if (await send(() => api.patch(R + '/sales/' + s.id, { data: { status: st, reason } }), say, 'Sale updated.')) { onSaved(); onClose() } }
  return (
    <Panel title={usd(s.net_cents, { cents: true })} sub={`${label(s.status)} · ${label(s.acquisition_source)}`} onClose={onClose}
      foot={manager && <button className="bk-btn pri" onClick={save}>Save correction</button>}>
      <div className="bk-card" style={{ marginBottom: 12 }}><dl className="bk-kv"><dt>Gross</dt><dd className="money">{usd(s.gross_cents, { cents: true })}</dd>
        <dt>Discounts</dt><dd className="money">{usd(s.discount_cents, { cents: true })}</dd><dt>Net</dt><dd className="money"><b>{usd(s.net_cents, { cents: true })}</b></dd>
        <dt>Contract</dt><dd>{s.contract_ref || '—'}</dd><dt>Closing advisor</dt><dd>{s.closing_advisor}</dd><dt>Referring advisor</dt><dd>{s.referring_advisor || '—'}</dd>
        <dt>Booking</dt><dd>{label(s.booking_source)}</dd><dt>Campaign</dt><dd>{s.campaign_key || '—'}</dd></dl></div>
      {manager ? <div className="bk-card"><h2>Correction (management)</h2>
        <div className="bk-field"><label>Status</label><select value={st} onChange={e => setSt(e.target.value)}>{['closed', 'pending', 'void'].map(x => <option key={x}>{x}</option>)}</select></div>
        <div className="bk-field"><label>Reason (required)</label><input value={reason} onChange={e => setReason(e.target.value)} /></div>
        <p className="faint">Every correction keeps the old value in the activity audit.</p></div>
        : <p className="faint">Closed sales are corrected by management.</p>}
    </Panel>
  )
}


// My Production + goal (Dec 5 s9): recorded contracts only; approved shown
// separately; open opportunity value never added to production.
function MyProduction({ person }) {
  const [p] = useData(R + '/production' + (person ? '?person=' + encodeURIComponent(person) : ''), [person])
  if (!p) return <div className="bk-card"><Skeleton rows={3} /></div>
  return (<div className="bk-card"><h2>Production<small>recorded contracts</small></h2>
    <div className="bk-metrics compact">
      <Kpi l="Today" v={usd(p.today.gross_cents)} s={num(p.today.count) + ' sales'} />
      <Kpi l="This week" v={usd(p.week.gross_cents)} s={num(p.week.count) + ' sales'} />
      <Kpi l="This month" v={usd(p.month.gross_cents)} s={num(p.month.count) + ' sales'} />
      <Kpi l="Monthly goal" v={p.monthly_goal_cents ? usd(p.monthly_goal_cents) : 'Not set'} s={p.goal_pct != null ? p.goal_pct + '% reached' : 'Set by management'} />
      <Kpi l="All time" v={usd(p.all.gross_cents)} s={num(p.all.count) + ' sales'} />
      <Kpi l="Open opportunities" v={num(p.open_opportunities)} s={'est. ' + usd(p.open_opportunity_value_cents) + ' (not sales)'} />
    </div></div>)
}

function Opportunities() {
  const { say, refresh } = useBk()
  const [d, , setD] = useData(R + '/opportunities?open_only=true')
  if (!d) return null
  const upd = async (o, k, x) => { const r = await send(() => api.patch(R + '/opportunities/' + o.id, { data: { [k]: x } }), say, 'Saved.')
    if (r) setD({ opportunities: d.opportunities.map(y => y.id === o.id ? r.opportunity : y).filter(y => !['sold', 'declined', 'closed'].includes(y.status)) }) }
  return (<div className="bk-card"><h2>Open opportunities<small>{d.opportunities.length}</small></h2>
    {d.opportunities.length === 0 ? <Empty>None open. Completing a needs assessment adds them.</Empty> :
      <div className="bk-scroll"><table className="bk-compact"><thead><tr><th>Need</th><th>Qty</th><th>Est. value</th><th>Advisor</th><th>Follow up</th><th>Status</th></tr></thead>
        <tbody>{d.opportunities.map(o => <tr key={o.id}><td data-l="Need"><b>{o.label}</b></td><td data-l="Qty">{o.quantity ?? '—'}</td>
          <td data-l="Est. value">{o.est_value_cents != null ? usd(o.est_value_cents) : '—'}</td><td data-l="Advisor">{o.advisor}</td>
          <td data-l="Follow up">{o.follow_up_on ? fmtDate(o.follow_up_on) : '—'}</td>
          <td data-l="Status"><select value={o.status} onChange={e => upd(o, 'status', e.target.value)}>{['identified', 'follow_up_required', 'appointment_scheduled', 'proposal_discussed', 'pending_decision', 'sold', 'declined', 'closed'].map(x => <option key={x} value={x}>{label(x)}</option>)}</select></td></tr>)}</tbody></table></div>}
  </div>)
}



// Hand off an appointment (Dec 5 add-on): to an available colleague, either
// this visit only (the family stays with its advisor) or the whole family.
function Handoff({ id, onDone, onCancel }) {
  const { say } = useBk()
  const [d] = useData(R + '/appointments/' + encodeURIComponent(id) + '/handoff', [id])
  const [v, setV] = useState({ to: '', scope: '', reason: '' })
  const [busy, setBusy] = useState(false)
  if (!d) return <Skeleton rows={4} />
  const a = d.appointment || {}
  const go = async () => {
    setBusy(true)
    const r = await send(() => api.post(R + '/appointments/' + encodeURIComponent(id) + '/reassign',
      { data: { ...v, expected_owner: d.host || '' } }), say)
    setBusy(false)
    if (r && r.ok) { say('Handed off to ' + r.host + (v.scope === 'case' ? ' with the whole family.' : ' for this visit.')); onDone() }
  }
  return (
    <div className="bk-card"><h2>Hand off this appointment</h2>
      <dl className="bk-kv"><dt>Now with</dt><dd>{d.host || 'Nobody'}</dd><dt>Family's advisor</dt><dd>{d.case_owner || '—'}</dd>
        <dt>When</dt><dd>{fmtDate(a.date)} · {fmtTime(a.time)} CT · {(VISIT[a.visit] || VISIT.unknown)[0]}</dd></dl>
      {!d.can_hand_off ? <p className="faint">Only the advisor on this appointment, a supervisor or management can hand it off.</p> : <>
        <div className="bk-field gold"><label>Hand it to</label><select value={v.to} onChange={e => setV({ ...v, to: e.target.value })}><option value="" />
          {(d.candidates || []).map(c => <option key={c.advisor} value={c.advisor} disabled={!c.eligible}>{c.advisor} · {c.why}</option>)}</select></div>
        <div className="bk-field gold"><label>What moves?</label>
          <label className="bk-line flat"><span><input type="radio" name="scope" checked={v.scope === 'appointment'} onChange={() => setV({ ...v, scope: 'appointment' })} /> This appointment only. The family stays with {d.case_owner || 'their advisor'}.</span></label>
          <label className="bk-line flat"><span><input type="radio" name="scope" checked={v.scope === 'case'} onChange={() => setV({ ...v, scope: 'case' })} /> The whole family: this visit, their open follow-ups, upcoming visits, Family Circle names and opportunities.</span></label></div>
        <div className="bk-field gold"><label>Reason (team only, never sent to the family)</label><input value={v.reason} onChange={e => setV({ ...v, reason: e.target.value })} /></div>
        {v.to && v.scope && <p className="faint">After this, {v.to} hosts the visit{v.scope === 'appointment' ? ' and ' + (d.case_owner || 'the current advisor') + ' keeps the family' : ' and owns the family'}. Both get a notice in BookIT. The family isn't messaged about the change yet.</p>}
      </>}
      {d.history?.length > 0 && <><h3 className="muted" style={{ margin: '10px 0 4px' }}>Handoff history</h3>
        {d.history.map((h, i) => <div key={i} className="faint">{fmtStamp(h.at)} · {h.from || 'unassigned'} → {h.to} · {h.scope === 'case' ? 'whole family' : 'visit only'} · {h.reason} · by {h.by}</div>)}</>}
      <div className="bk-actions" style={{ marginTop: 10 }}><button className="bk-btn" onClick={onCancel}>Back</button>
        {d.can_hand_off && <button className="bk-btn pri" disabled={busy || !v.to || !v.scope || !v.reason.trim()} onClick={go}>{busy ? 'Handing off…' : 'Hand off'}</button>}</div>
    </div>
  )
}

// My Availability (Dec 5 add-on). Management picks the advisor.
const DAY_LABEL = { mon: 'Monday', tue: 'Tuesday', wed: 'Wednesday', thu: 'Thursday', fri: 'Friday', sat: 'Saturday', sun: 'Sunday' }
export function Availability() {
  const { me, say } = useBk()
  const [who, setWho] = useState('')
  const name = who || (me.me.manager ? '' : me.me.name)
  const [ov] = useData(me.me.manager ? R + '/availability/overview' : null)
  const [d, , setD] = useData(name ? R + '/availability?advisor=' + encodeURIComponent(name) : null, [name])
  const [wk, setWk] = useState(null)
  const [off, setOff] = useState({ from: '', to: '', start: '', end: '', reason: '' })
  useEffect(() => {
    if (!d) return
    const a = d.availability || {}
    setWk({ accepting: a.accepting ?? true, types: a.types || Object.keys(d.types),
      weekly: Object.fromEntries(d.days.map(k => [k, ((a.weekly || {})[k] || [])[0] || null])) })
  }, [d])
  const put = async (data, ok) => { const r = await send(() => api.put(R + '/availability', { data: { advisor: name, ...data } }), say, ok)
    if (r) { setD({ ...d, availability: r.availability, affected: r.affected, not_configured: false }) }
    return r }
  const picker = me.me.manager && <Toolbar><select value={who} onChange={e => { setWho(e.target.value); setWk(null) }} aria-label="Advisor"><option value="">Pick an advisor</option>{(me.team || []).map(n => <option key={n}>{n}</option>)}</select></Toolbar>
  const overview = ov && <div className="bk-card"><h2>Team availability</h2><div className="bk-scroll"><table className="bk-compact"><thead><tr><th>Advisor</th><th>Status</th><th>Visit types</th><th>Bookings in time off</th></tr></thead>
    <tbody>{ov.advisors.map(r => <tr key={r.advisor} className="click" onClick={() => { setWho(r.advisor); setWk(null) }}><td><b>{r.advisor}</b></td><td>{r.configured ? r.status : <Pill>{r.status}</Pill>}</td>
      <td>{(r.types || []).join(', ') || '—'}</td><td>{r.conflicts.length ? <Pill>{r.conflicts.length + ' to resolve'}</Pill> : '—'}</td></tr>)}</tbody></table></div></div>
  if (!name) return <>{picker}{overview || <div className="bk-card"><Skeleton rows={4} /></div>}</>
  if (!d || !wk) return <>{picker}<div className="bk-card"><Skeleton rows={6} /></div></>
  const a = d.availability || {}
  const saveWeek = () => put({ accepting: wk.accepting, types: wk.types,
    weekly: Object.fromEntries(Object.entries(wk.weekly).map(([k, b]) => [k, b ? [b] : []])) }, 'Availability saved.')
  return (
    <div>
      {picker}
      {d.not_configured && <div className="bk-chip warn" style={{ marginBottom: 10 }}>Availability not configured. Until it's set, BookIT can't confirm {name} is free.</div>}
      <div className="bk-card"><h2>{name}<small>Central time</small></h2>
        <label className="bk-line flat"><span><input type="checkbox" checked={wk.accepting} onChange={e => setWk({ ...wk, accepting: e.target.checked })} /> Accepting new appointments</span></label>
        <div className="bk-field gold"><label>Visit types</label><div className="bk-actions">{Object.entries(d.types).map(([k, l]) =>
          <label key={k} className="bk-line flat"><span><input type="checkbox" checked={wk.types.includes(k)} onChange={e => setWk({ ...wk, types: e.target.checked ? [...wk.types, k] : wk.types.filter(x => x !== k) })} /> {l}</span></label>)}</div></div>
        <div className="bk-grid g2">{d.days.map(k => { const b = wk.weekly[k]
          return <div key={k} className="bk-field"><label><input type="checkbox" checked={!!b} onChange={e => setWk({ ...wk, weekly: { ...wk.weekly, [k]: e.target.checked ? ['09:00', '17:00'] : null } })} /> {DAY_LABEL[k]}</label>
            {b && <div className="bk-actions"><input type="time" value={b[0]} onChange={e => setWk({ ...wk, weekly: { ...wk.weekly, [k]: [e.target.value, b[1]] } })} />
              <span>to</span><input type="time" value={b[1]} onChange={e => setWk({ ...wk, weekly: { ...wk.weekly, [k]: [b[0], e.target.value] } })} /></div>}</div> })}</div>
        <button className="bk-btn pri" onClick={saveWeek}>Save hours</button></div>
      <div className="bk-card"><h2>Days off and blocks</h2>
        <div className="bk-grid g2">
          <div className="bk-field gold"><label>From</label><input type="date" value={off.from} onChange={e => setOff({ ...off, from: e.target.value })} /></div>
          <div className="bk-field gold"><label>To</label><input type="date" value={off.to} onChange={e => setOff({ ...off, to: e.target.value })} /></div>
          <div className="bk-field"><label>Start time (part of a day only)</label><input type="time" value={off.start} onChange={e => setOff({ ...off, start: e.target.value })} /></div>
          <div className="bk-field"><label>End time</label><input type="time" value={off.end} onChange={e => setOff({ ...off, end: e.target.value })} /></div>
          <div className="bk-field"><label>Reason (team only)</label><input value={off.reason} onChange={e => setOff({ ...off, reason: e.target.value })} placeholder="Vacation, appointment, training…" /></div></div>
        <button className="bk-btn pri" disabled={!off.from} onClick={async () => { if (await put({ add_off: { ...off, to: off.to || off.from, start: off.start || null, end: off.end || null } }, 'Time off saved.')) setOff({ from: '', to: '', start: '', end: '', reason: '' }) }}>Add time off</button>
        {(a.off || []).length > 0 && <div style={{ marginTop: 10 }}>{a.off.map(o => <div key={o.id} className="bk-line flat"><span>{fmtDate(o.from)}{o.to !== o.from ? ' – ' + fmtDate(o.to) : ''}{o.start ? ' · ' + fmtTime(o.start) + '–' + fmtTime(o.end) : ' · all day'}{o.reason ? ' · ' + o.reason : ''}</span>
          <button className="bk-btn ghost" onClick={() => put({ remove_off: o.id }, 'Removed.')}>Remove</button></div>)}</div>}
      </div>
      {d.affected?.length > 0 && <div className="bk-card"><h2>Booked during time off<small>{d.affected.length}</small></h2>
        <p className="faint">Nothing was moved. Open each one and hand it off or reschedule it.</p>
        {d.affected.map(x => <div key={x.id} className="bk-line flat"><span><b>{x.family}</b> · {fmtDate(x.date)} · {fmtTime(x.time)} CT · {x.why}</span></div>)}</div>}
      {overview}
    </div>
  )
}


// Team Scorecards (owner, Dec 5 4:34 PM): every supervisor sees everyone and
// the company; their own team's card is first and highlighted.
export function Scorecards() {
  const { me } = useBk()
  const [d] = useData(R + '/scorecards')
  const [who, setWho] = useState(null)
  if (!d) return <div className="bk-card"><Skeleton rows={8} /></div>
  const c = d.company
  const money = t => <><b className="money">{usd(t.sales_month_cents)}</b> this month · {num(t.sales_month)} sales<br /><span className="faint">{usd(t.sales_year_cents)} this year · open opportunities {num(t.open_opps)} (est. {usd(t.open_opp_value_cents)})</span></>
  const work = t => <span className="faint">Today {num(t.today)} · upcoming {num(t.upcoming)} · no-shows {num(t.no_shows)} · not closed out {num(t.not_closed_out)} · follow-ups overdue {num(t.overdue_follow_ups)} of {num(t.open_follow_ups)}</span>
  return (
    <div>
      <section className="bk-hero money"><div className="faint">Whole company · recorded sales (not estimates)</div>
        <h2 className="money" style={{ fontSize: 30 }}>{usd(c.sales_month_cents)} <small className="faint">this month</small></h2>
        <div className="chips"><span className="bk-chip"><b>{num(c.sales_month)}</b> sales this month</span><span className="bk-chip"><b>{usd(c.sales_year_cents)}</b> this year</span>
          <span className="bk-chip"><b>{num(c.today)}</b> visits today</span><span className="bk-chip"><b>{num(c.not_closed_out)}</b> not closed out</span>
          <span className="bk-chip"><b>{num(c.overdue_follow_ups)}</b> follow-ups overdue</span></div></section>
      <div className="bk-grid g3" style={{ marginTop: 14 }}>{d.teams.map(t =>
        <div key={t.code} className="bk-card" style={t.mine ? { border: '2px solid #b8962e', background: '#fffbef' } : {}}>
          <h2>{t.mine ? 'Your team' : t.supervisor + '’s team'}<small>{t.advisors.join(', ') || 'No advisors'}</small></h2>
          <p>{money(t.totals)}</p><p>{work(t.totals)}</p></div>)}</div>
      <div className="bk-grid g3" style={{ marginTop: 14 }}>{d.advisors.map(a =>
        <button key={a.advisor} className="bk-card click" style={{ textAlign: 'left', ...(a.on_my_team ? { border: '2px solid #b8962e', background: '#fffbef' } : {}) }} onClick={() => setWho(a.advisor)}>
          <h2>{a.advisor}<small>{a.on_my_team ? 'Your team' : a.team ? a.team + '’s team' : 'No team'}</small></h2>
          <p>{money(a)}</p><p>{work(a)}</p></button>)}</div>
      {who && <Panel title={who} sub="Performance" onClose={() => setWho(null)}><Performance person={who} /></Panel>}
    </div>
  )
}


// Check-up (owner, Dec 6): were the no-shows real, and did we follow up?
// Sorted on the server from the outcome, the advisor's notes and the
// family's own messages. Advisors see their own; supervisors see everyone.
const VISIT_COLS = [['v_missed', 'We may have missed them'], ['v_not_real', 'Not a real no-show'], ['v_no_proof', 'No-Show, nothing says what was tried'],
  ['v_never', 'Outcome never recorded'], ['v_real', 'Real no-show']]
const FU_COLS = [['f_unanswered', 'Family replied, nobody answered'], ['f_system_failed', "System couldn't, needs a person"], ['f_no_attempt', 'No attempt recorded'],
  ['f_unfinished', 'Tried, not finished'], ['f_handled', 'Says already handled'], ['f_care', 'Passed away / asked to stop'], ['f_system', 'System is following up']]
export function Checkup() {
  const { me, refresh } = useBk()
  const [who, setWho] = useState('')
  const [d] = useData(R + '/checkup' + (who ? '?person=' + encodeURIComponent(who) : ''), [who])
  const [open, setOpen] = useState(null)
  const [kind, setKind] = useState('')
  if (!d) return <div className="bk-card"><Skeleton rows={8} /></div>
  const visits = d.visits.filter(v => !kind || 'v_' + v.kind === kind)
  const fus = d.follow_ups.filter(f => !kind || 'f_' + f.kind === kind)
  const bad = k => ['v_missed', 'f_unanswered', 'f_care', 'f_system_failed'].includes(k)
  return (
    <div>
      {me.me.manager && <Toolbar><select value={who} onChange={e => { setWho(e.target.value); setKind('') }} aria-label="Advisor">
        <option value="">Everyone</option>{(me.team || []).map(n => <option key={n}>{n}</option>)}</select>
        {kind && <button className="bk-btn" onClick={() => setKind('')}>Show all</button>}</Toolbar>}
      <div className="bk-card"><h2>By advisor<small>checked {fmtStamp(d.checked_at)}</small></h2>
        <div className="bk-scroll"><table className="bk-compact"><thead><tr><th>Advisor</th>
          {VISIT_COLS.map(([k, l]) => <th key={k}>{l}</th>)}{FU_COLS.map(([k, l]) => <th key={k}>{l}</th>)}</tr></thead>
          <tbody>{d.by_advisor.map(r => <tr key={r.advisor}><td><b>{r.advisor}</b></td>
            {[...VISIT_COLS, ...FU_COLS].map(([k]) => <td key={k} className={r[k] ? 'click' : ''} onClick={() => r[k] && (setKind(k), me.me.manager && r.advisor !== 'Not assigned' && setWho(r.advisor))}>
              {r[k] ? <span className={'bk-pill' + (bad(k) ? ' err' : '')}>{r[k]}</span> : '—'}</td>)}</tr>)}</tbody></table></div>
        <p className="faint">Fine and not listed: {num(d.fine.showed)} visits marked Showed, {num(d.fine.followed_up)} follow-ups done or booked. Click a number to see those families.</p></div>
      <section className="bk-card"><h2>Visits<small>{num(visits.length)}</small></h2>
        {visits.length === 0 ? <Empty>Nothing to fix.</Empty> : <div className="bk-scroll"><table className="bk-compact"><thead><tr><th>What it is</th><th>Family</th><th>Visit</th><th>Advisor</th><th>Why</th><th>What to do</th></tr></thead>
          <tbody>{visits.map(v => <tr key={v.id} className="click" onClick={() => setOpen({ t: 'a', id: v.id })}>
            <td><span className={'bk-pill' + (v.kind === 'missed' ? ' err' : '')}>{v.label}</span></td><td><b>{v.family}</b></td>
            <td>{fmtDate(v.date)} · {fmtTime(v.time)}</td><td>{v.advisor || 'Not assigned'}</td><td className="faint">{v.why}</td><td>{v.todo}</td></tr>)}</tbody></table></div>}</section>
      <section className="bk-card"><h2>Follow-ups not finished<small>{num(fus.length)}</small></h2>
        {fus.length === 0 ? <Empty>Nothing to fix.</Empty> : <div className="bk-scroll"><table className="bk-compact"><thead><tr><th>What it is</th><th>Family</th><th>Added</th><th>Advisor</th><th>Why</th><th>What to do</th></tr></thead>
          <tbody>{fus.map(f => <tr key={f.id} className="click" onClick={() => setOpen({ t: 'f', id: f.id })}>
            <td><span className={'bk-pill' + (['unanswered', 'care', 'system_failed'].includes(f.kind) ? ' err' : '')}>{f.label}</span></td><td><b>{f.family}</b></td>
            <td>{fmtDate(f.added)}</td><td>{f.advisor || 'Not assigned'}</td><td className="faint">{f.why}</td><td>{f.todo}</td></tr>)}</tbody></table></div>}</section>
      {open?.t === 'a' && <AppointmentPanel id={open.id} onClose={() => { setOpen(null); refresh() }} />}
      {open?.t === 'f' && <FollowUpWorkspace id={open.id} onClose={() => { setOpen(null); refresh() }} />}
    </div>
  )
}

// ── Performance ─────────────────────────────────────────────────────────────

const RANGES = [['today', 'Today'], ['yesterday', 'Yesterday'], ['this_week', 'This week'], ['last_week', 'Last week'], ['this_month', 'This month'],
  ['last_month', 'Last month'], ['quarter', 'Quarter'], ['ytd', 'Year to date'], ['lifetime', 'Lifetime']]

export function Performance({ person: fixed }) {
  const { me } = useBk()
  const [range, setRange] = useState('this_month')
  const [person, setPerson] = useState(fixed || '')
  const [d] = useData(R + '/performance?range=' + range + (person ? '&person=' + encodeURIComponent(person) : ''), [range, person])
  if (!d) return <div className="bk-card"><Skeleton rows={6} /></div>
  const m = d.metrics
  return (
    <div className="bk-grid">
      <Toolbar><select value={range} onChange={e => setRange(e.target.value)} aria-label="Date range">{RANGES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
        {me.me.manager && !fixed && <select value={person} onChange={e => setPerson(e.target.value)} aria-label="Advisor"><option value="">All advisors</option>{(me.team || []).map(n => <option key={n}>{n}</option>)}</select>}</Toolbar>
      <p className="faint" style={{ margin: '0 0 12px' }}>{d.range.cohorts}</p>
      <section className="bk-hero money"><div className="faint">{d.name} · {d.range.label}</div><h2 className="money">{usd(m.closed_value_cents)} closed</h2>
        <p>{m.closed_contracts} contracts · {usd(m.average_contract_cents)} average · {usd(m.closed_value_per_generated_appointment_cents)} per appointment</p></section>
      <div className="bk-grid g8">
        <Kpi l="Appointments" v={num(m.assigned_appointments)} /><Kpi l="Attended" v={num(m.attended)} /><Kpi l="No-shows" v={num(m.no_shows)} />
        <Kpi l="Show rate" v={pct(m.show_rate)} s="Showed ÷ (Showed + No-Show)" /><Kpi l="Appointments with sales" v={num(m.appointments_with_sales)} />
        <Kpi l="Closing rate" v={pct(m.closing_rate)} /><Kpi l="Follow-ups worked" v={num(m.follow_ups_worked)} /><Kpi l="Follow-up conversion" v={pct(m.follow_up_conversion)} />
        <Kpi l="Permission to Access done" v={num(m.pta_completed)} /><Kpi l="Family Circles" v={num(m.evo6_submitted)} /><Kpi l="Contacts per review" v={m.average_contacts_per_review ?? 'N/A'} />
        <Kpi l="Aftercare Circles" v={num(m.add_leads_assigned)} /></div>
      <div className="bk-grid g2">
        <div className="bk-card"><h2>Daily activity</h2>{d.daily.length ? <Bars money={false} data={Object.fromEntries(d.daily.map(x => [fmtDate(x.date), x.follow_ups_worked + x.appointments]))} labels={{}} /> : <Empty>No activity in this range.</Empty>}</div>
        <div className="bk-card"><h2>Production by source</h2><Bars data={d.closed_value_by_source_cents} /></div>
      </div>
    </div>
  )
}

// ── Command Center (management) ─────────────────────────────────────────────

// Manager report (Dec 5 add-on): what needs a person's decision.
function NeedsDecision() {
  const [r] = useData(R + '/manager-report')
  const [open, setOpen] = useState(null)
  if (!r) return <div className="bk-card"><Skeleton rows={3} /></div>
  const rows = (list, extra) => list.length === 0 ? <Empty>None.</Empty> : <div className="bk-scroll"><table className="bk-compact"><tbody>
    {list.map((a, i) => <tr key={(a.id || '') + i} className={a.id ? 'click' : ''} onClick={() => a.id && setOpen(a.id)}><td><b>{a.family}</b></td><td>{fmtDate(a.date)} · {fmtTime(a.time)}</td><td>{a.assigned || a.advisor || '—'}</td><td>{extra ? extra(a) : ''}</td></tr>)}</tbody></table></div>
  const sec = (t, n, body) => <details className="bk-card" style={{ padding: 10 }} open={n > 0}><summary style={{ cursor: 'pointer', fontWeight: 600 }}>{t} · {num(n)}</summary><div style={{ marginTop: 8 }}>{body}</div></details>
  return (<div className="bk-card"><h2>Needs a decision</h2>
    {sec('Outcome not recorded (2+ hours after the visit)', r.outcomes_overdue.length, rows(r.outcomes_overdue))}
    {sec('Unassigned upcoming appointments', r.unassigned.appointments.length, <>{rows(r.unassigned.appointments)}{r.unassigned.follow_ups > 0 && <p className="faint">{r.unassigned.follow_ups} open follow-ups have nobody assigned.</p>}</>)}
    {sec('Booked during someone’s time off', r.time_off_conflicts.length, rows(r.time_off_conflicts, a => a.why))}
    {sec('Availability not configured', r.availability_not_configured.length, <p>{r.availability_not_configured.join(', ') || 'Everyone has set their hours.'}</p>)}
    {sec('No-shows, last 14 days', r.no_shows.length, rows(r.no_shows, a => 'Follow-up: ' + a.follow_up))}
    {sec('Handoffs, last 30 days', r.handoffs.length, r.handoffs.map((h, i) => <div key={i} className="faint">{fmtStamp(h.at)} · {h.from || 'unassigned'} → {h.to} · {h.why} · by {h.by}</div>))}
    {open && <AppointmentPanel id={open} onClose={() => setOpen(null)} />}
  </div>)
}

export function Command() {
  const { me, go } = useBk()
  const [range, setRange] = useState('this_month')
  const [person, setPerson] = useState('')
  const [source, setSource] = useState('')
  const [drill, setDrill] = useState(null)
  const q = '?range=' + range + (person ? '&person=' + encodeURIComponent(person) : '') + (source ? '&source=' + source : '')
  const [d] = useData(R + '/command-center' + q, [range, person, source])
  if (drill) return <div><button className="bk-btn" onClick={() => setDrill(null)}>‹ Command Center</button><div style={{ height: 12 }} /><Performance person={drill} /></div>
  if (!d) return <div className="bk-card"><Skeleton rows={8} /></div>
  const k = d.kpis, h = d.hero
  return (
    <div className="bk-grid">
      <Toolbar>
        <select value={range} onChange={e => setRange(e.target.value)} aria-label="Date range">{RANGES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
        <select value={person} onChange={e => setPerson(e.target.value)} aria-label="Advisor"><option value="">Every advisor</option>{(me.team || []).map(n => <option key={n}>{n}</option>)}</select>
        <select value={source} onChange={e => setSource(e.target.value)} aria-label="Source"><option value="">Every source</option>
          {['evosys_appointment', 'evosys_follow_up', 'evo6_block', 'add_lead', 'independent', 'unknown'].map(s => <option key={s} value={s}>{label(s)}</option>)}</select></Toolbar>
      <NeedsDecision />
      <section className="bk-hero money">
        <div className="faint">TOTAL EVOSYS-GENERATED CLOSED CONTRACT VALUE · {d.range.label}</div>
        <h2 className="money" style={{ fontSize: 40 }}>{usd(h.evosys_closed_value_cents)}</h2>
        <div className="chips"><span className="bk-chip"><b>{h.closed_contracts}</b> closed contracts</span><span className="bk-chip"><b>{usd(h.average_contract_cents)}</b> average contract</span>
          <span className="bk-chip"><b>{usd(h.closed_value_per_generated_appointment_cents)}</b> per generated appointment</span></div>
        <div style={{ marginTop: 10 }}><AreaChart points={h.trend} /></div>
        <div className="faint">Contract value as recorded by advisors — not cash collected. {d.range.cohorts}.</div>
      </section>
      <div className="bk-grid g8">
        <Kpi l="Appointments generated" v={num(k.appointments_generated)} onClick={() => go('appointments')} /><Kpi l="Attended" v={num(k.attended)} />
        <Kpi l="Show rate" v={pct(k.show_rate)} /><Kpi l="Appointments with sales" v={num(k.appointments_with_sales)} />
        <Kpi l="Closing rate" v={pct(k.closing_rate)} /><Kpi l="Open follow-ups" v={num(k.open_follow_ups)} onClick={() => go('follow-ups')} />
        <Kpi l="Overdue follow-ups" v={num(k.overdue_follow_ups)} tone={k.overdue_follow_ups ? '#B7791F' : null} onClick={() => go('follow-ups')} />
        <Kpi l="Family Circles" v={num(k.evo6_blocks)} onClick={() => go('evo6')} /><Kpi l="Family contacts" v={num(k.family_contacts)} />
        <Kpi l="Aftercare Circles open" v={num(k.add_leads)} onClick={() => go('add-leads')} /><Kpi l="Priority cases" v={num(k.priority_cases)} />
        <Kpi l="Unassigned work" v={num(k.unassigned_work)} tone={k.unassigned_work ? '#B94B4B' : null} />
      </div>
      {k.missing_sale_amounts > 0 && <div className="bk-chip warn"><b>{k.missing_sale_amounts}</b> sales marked “Sold” without amounts — kept out of the totals above until amounts are recorded.</div>}
      <div className="bk-grid g2">
        <div className="bk-card"><h2>Production by source</h2><Bars data={d.production_by_source_cents} /></div>
        <div className="bk-card"><h2>Family network funnel</h2><div className="bk-funnel">{[['Contacts collected', 'collected'], ['Eligible', 'eligible'], ['Campaigns enrolled', 'enrolled'], ['Reached', 'reached'], ['Appointments booked', 'booked'], ['Closed sales', 'closed_sales']].map(([l, kk]) => {
          const max = d.network_funnel.collected || 1
          return <div className="st" key={kk}><span>{l}</span><div className="fill" style={{ width: Math.max(2, (d.network_funnel[kk] / max) * 100) + '%' }} /><b>{d.network_funnel[kk]}</b></div>
        })}</div></div>
      </div>
      <div className="bk-card"><h2>Team performance<small>select an advisor to drill in</small></h2><div className="bk-scroll"><table className="bk-table">
        <thead><tr><th>Advisor</th><th>Upcoming</th><th>Today</th><th>Showed</th><th>Show rate</th><th>Open FU</th><th>Due now</th><th>Worked 7d</th><th>File Review 6</th><th>At-Need 6</th><th>Contracts</th><th>Closed value</th><th>Last update</th></tr></thead>
        <tbody>{d.team.map(p => <tr key={p.name} className="click" onClick={() => p.name !== 'Not assigned' && setDrill(p.name)}><td><b>{p.name}</b></td><td>{p.appointments_upcoming}</td><td>{p.appointments_today}</td>
          <td>{p.showed}</td><td>{pct(p.show_rate)}</td><td>{p.follow_ups_open}</td><td>{p.follow_ups_due_now}</td><td>{p.followed_up_7d}</td><td>{p.evo6_blocks}</td><td>{p.add_leads}</td>
          <td>{p.closed_contracts}</td><td className="money">{usd(p.closed_value_cents)}</td><td className="faint">{fmtStamp(p.last_update)}</td></tr>)}</tbody></table></div></div>
      <div className="bk-card"><h2>Recent closed sales</h2>{d.recent.length ? d.recent.map(r => <div key={r.id} className="bk-row" onClick={() => go('sales?open=' + r.id)}><div className="ic"><Icon name="dollar" /></div><div><div className="t money">{usd(r.net_cents)}</div><div className="d">{r.advisor}</div></div><div className="r faint">{fmtDate(r.date)}</div></div>) : <Empty>No closed sales in this range yet.</Empty>}</div>
    </div>
  )
}

// ── management pages ────────────────────────────────────────────────────────

// Team (owner's preview): a card per advisor with their booked appointments and
// open follow-ups; "View advisor" shows that person's work. Who is in the
// rotation still comes from the sheet's Team tab; access is paused here.
export function Advisors() {
  const { say, refresh } = useBk()
  const [d] = useData(R + '/team')
  const [w] = useData(R + '/work')
  const [pick, setPick] = useState(null)
  const [panel, setPanel] = useState(null)
  if (!d || !w) return <div className="bk-card"><Skeleton rows={5} /></div>
  const t = today()
  const work = name => ({
    appts: w.appointments.filter(a => a.assigned === name && a.date >= t && /^(Booked|Confirmed)/.test(a.status)),
    fus: w.follow_ups.filter(f => f.assigned === name && f.open),
  })
  const inRot = m => !m.held && /^In the rotation/i.test(m.status || '')
  const rotate = async (m) => {
    const out = inRot(m)
    if (out && !window.confirm('Take ' + m.name + ' out of the rotation? They keep everything already assigned; new families go to the others.')) return
    if (await send(() => api.patch(R + '/team/' + m.id + '/rotation', { data: { in_rotation: !out } }), say,
      out ? m.name + ' is out of the rotation.' : m.name + ' is back in the rotation.')) refresh()
  }
  const toggle = async (m) => { if (await send(() => api.patch(R + '/team/' + m.id, { data: { access_suspended: !m.access_suspended } }), say, 'Updated.')) refresh() }
  const panels = <>{panel?.type === 'appt' && <AppointmentPanel id={panel.id} startMode={panel.mode} onClose={() => setPanel(null)} />}
    {panel?.type === 'fu' && <FollowUpWorkspace id={panel.id} onClose={() => setPanel(null)} />}</>
  if (pick) {
    const m = d.team.find(x => x.id === pick), x = work(m.name)
    return (
      <div>
        <div className="bk-hero"><div className="bk-line flat"><div><h2>{m.name}</h2><p><Pill>{inRot(m) ? 'In rotation' : 'Not in rotation'}</Pill></p></div>
          <button className="bk-btn" onClick={() => setPick(null)}>Back to team</button></div></div>
        <div className="bk-metrics"><Kpi l="Booked" v={num(x.appts.length)} s="Upcoming" /><Kpi l="Open follow-ups" v={num(x.fus.length)} /></div>
        <div className="bk-split">
          <section className="bk-card"><h2>Assigned appointments</h2>{x.appts.length === 0 ? <p className="bk-line muted">None upcoming.</p>
            : <><ApptTable rows={x.appts.slice(0, 10)} onOpen={(id, mode) => setPanel({ type: 'appt', id, mode })} />
              {x.appts.length > 10 && <p className="faint">Showing the next 10 of {num(x.appts.length)}.</p>}</>}</section>
          <section className="bk-card"><h2>Assigned follow-ups</h2>{x.fus.length === 0 ? <p className="bk-line muted">No open follow-ups.</p>
            : <><FuTable rows={byUrgency(x.fus, t).slice(0, 10)} t={t} onOpen={id => setPanel({ type: 'fu', id })} />
              {x.fus.length > 10 && <p className="faint">Showing the 10 most urgent of {num(x.fus.length)}.</p>}</>}</section>
        </div>
        {panels}
      </div>
    )
  }
  const active = d.team.filter(inRot).length
  return (
    <div>
      <div className="bk-metrics"><Kpi l="Advisors" v={num(d.team.length)} /><Kpi l="In rotation" v={num(active)} /><Kpi l="Not in rotation" v={num(d.team.length - active)} /></div>
      <div className="bk-team">{d.team.map(m => {
        const x = work(m.name)
        return (
          <section key={m.id} className="bk-card">
            <div className="bk-line flat"><h2 style={{ margin: 0 }}>{m.name}</h2><Pill>{inRot(m) ? 'In rotation' : 'Not in rotation'}</Pill></div>
            <p className="bk-line"><span><strong>{num(x.appts.length)}</strong> booked · <strong>{num(x.fus.length)}</strong> open follow-ups</span></p>
            <div className="bk-actions"><button className="bk-btn pri" onClick={() => setPick(m.id)}>View advisor</button>
              <button className="bk-btn" onClick={() => rotate(m)}>{inRot(m) ? 'Take out of rotation' : 'Put in rotation'}</button>
              <button className="bk-btn" onClick={() => toggle(m)}>{m.access_suspended ? 'Restore access' : 'Pause access'}</button></div>
          </section>)
      })}</div>
      <p className="faint" style={{ marginTop: 12 }}>The rotation follows the sheet's Team tab (Active?) and these buttons; changes apply on the board's next pass, within about two minutes. Pausing access keeps all of a person's history.</p>
    </div>
  )
}

export function Team() {
  const { say, refresh } = useBk()
  const [d, , setD] = useData(R + '/team')
  const [link, setLink] = useState(null)
  if (!d) return <div className="bk-card"><Skeleton rows={5} /></div>
  const reload = () => api.get(R + '/team').then(setD)
  const toggle = async (m) => { if (await send(() => api.patch(R + '/team/' + m.id, { data: { access_suspended: !m.access_suspended } }), say, 'Updated.')) refresh() }
  const make = async (m) => {
    if (!m.email) { say('Add an email for ' + m.name + ' on the Team tab first.', true); return }
    if (!window.confirm('Create a BookIT login for ' + m.name + ' (' + m.email + ')? Nothing is emailed yet.')) return
    if (await send(() => api.post(R + '/team/' + m.id + '/login', { data: {} }), say, 'Login created for ' + m.name + '.')) reload()
  }
  const setup = async (m, email) => {
    if (email && !window.confirm('Email ' + m.name + ' a link to set their password (' + (m.login_email || m.email) + ')?')) return
    const r = await send(() => api.post(R + '/team/' + m.id + '/setup-link', { data: { email } }), say)
    if (r) { if (r.emailed) say('Emailed ' + r.to + '.'); else setLink({ name: m.name, url: r.setup_url, failed: email }) }
  }
  return (
    <div className="bk-grid">
      <div className="bk-card"><h2>Advisors<small>{d.live_for_team ? 'BookIT is open to the team' : 'Logins can be made now - nobody gets in until you open BookIT to the team'}</small></h2>
        <div className="bk-scroll"><table className="bk-table"><thead><tr><th>Name</th><th>Email</th><th>Rotation</th><th>Login</th><th>BookIT access</th><th /></tr></thead>
          <tbody>{d.team.map(m => <tr key={m.id}><td><b>{m.name}</b></td><td>{m.login_email || m.email || '—'}</td><td>{m.status}</td>
            <td>{!m.has_login ? <button className="bk-btn pri" onClick={() => make(m)}>Create login</button>
              : <div className="bk-actions"><span>{m.signed_in ? 'Signed in' : 'Made - not signed in yet'}</span>
                  {!m.signed_in && <><button className="bk-btn" onClick={() => setup(m, true)}>Email setup link</button>
                    <button className="bk-btn ghost" onClick={() => setup(m, false)}>Get link</button></>}</div>}</td>
            <td>{m.access_suspended ? <span className="badge err">Paused</span> : <span className="badge ok">Allowed</span>}</td>
            <td><button className="bk-btn" onClick={() => toggle(m)}>{m.access_suspended ? 'Restore access' : 'Pause access'}</button></td></tr>)}</tbody></table></div>
        {link && <div className="bk-alert" style={{ marginTop: 12 }}>{link.failed ? 'The email didn\u2019t go out. ' : ''}One-time link for <b>{link.name}</b> (works once, 3 days) - send it to them yourself:
          <div style={{ wordBreak: 'break-all', marginTop: 6 }}><code>{link.url}</code></div>
          <button className="bk-btn" style={{ marginTop: 8 }} onClick={() => { navigator.clipboard?.writeText(link.url); say('Copied.') }}>Copy link</button></div>}
        <p className="faint">Names, emails and who's in the rotation come from the sheet's Team tab. "Create login" uses the email shown; it sends nothing. "Email setup link" sends them a one-time link to set their own password. Pausing access keeps all of a person's history.</p></div>
    </div>
  )
}

export function Audit() {
  const [d] = useData(R + '/audit')
  if (!d) return <div className="bk-card"><Skeleton rows={6} /></div>
  return (<div className="bk-card"><h2>Activity audit<small>latest {d.audit.length}</small></h2>{d.audit.length === 0 ? <Empty>Nothing yet.</Empty> :
    <div className="bk-scroll"><table className="bk-table"><thead><tr><th>When</th><th>Who</th><th>What</th><th>Field</th><th>Before</th><th>After</th><th>Reason</th></tr></thead>
      <tbody>{d.audit.map((a, i) => <tr key={i}><td>{fmtStamp(a.at)}</td><td>{a.by}</td><td>{label(a.entity)} · {a.action}</td><td>{a.field}</td><td>{a.old}</td><td>{a.new}</td><td>{a.reason}</td></tr>)}</tbody></table></div>}</div>)
}

export function Settings() {
  const { me } = useBk()
  const [d] = useData(R + '/settings')
  if (!d) return <div className="bk-card"><Skeleton /></div>
  return (<div className="bk-grid"><div className="bk-card"><h2>BookIT status</h2>
    <p>{d.live_for_team ? 'Open to the team — each advisor sees only their own work.' : 'Owner preview — only your logins can open BookIT. Opening it to the team is your call.'}</p>
    <OpenToTeam live={d.live_for_team} /></div>
    <div className="bk-card"><h2>Campaign templates</h2>
      <p>Family Circle: <b>{d.campaigns?.evo6?.approved ? 'approved' : 'not approved yet'}</b> · Aftercare Circle: <b>{d.campaigns?.add?.approved ? 'approved' : 'not approved yet'}</b></p>
      <p className="faint">No contact is enrolled until the matching template is approved. Nothing has been sent from BookIT.</p></div>
    <FamilyMessages />{!me.me.demo && <PreviewAccess />}{!me.me.demo && <TestLogin />}<CoachSettings /></div>)
}

// Family messages (Dec 5 add-on): both switches start OFF. The preview shows
// the exact wording families would get before anyone turns them on.
function FamilyMessages() {
  const { say } = useBk()
  const [d, , setD] = useData(R + '/messaging')
  if (!d) return <div className="bk-card"><Skeleton rows={4} /></div>
  const put = async data => { const r = await send(() => api.put(R + '/messaging', { data }), say, 'Saved.'); if (r) setD({ ...d, ...r }) }
  const p = d.preview
  return (<div className="bk-card"><h2>Family messages<small>off until you approve</small></h2>
    <label className="bk-line flat"><span><input type="checkbox" checked={d.advisor_identity} onChange={e => put({ advisor_identity: e.target.checked })} /> Families hear from <b>their own advisor</b> instead of {d.program_contact || 'the program contact'}</span></label>
    <p className="faint">Texts still come from the shared Restland number; only the name changes. Replies go to the family's advisor in BookIT, as they do now.</p>
    <div className="bk-kv" style={{ marginBottom: 8 }}><div className="faint">Now: {p.text_signoff_now}</div><div className="faint">With advisor names: {p.text_signoff_with_advisor}</div><div className="faint">{p.reminder_with_advisor}</div></div>
    <label className="bk-line flat"><span><input type="checkbox" checked={d.noshow_recovery} onChange={e => put({ noshow_recovery: e.target.checked })} /> After a <b>recorded</b> no-show, send one "let's find another time" message</span></label>
    <div className="bk-field"><label>Minutes after the scheduled end</label><input type="number" min="15" max="240" value={d.noshow_delay_minutes} onChange={e => setD({ ...d, noshow_delay_minutes: e.target.value })} onBlur={() => put({ noshow_delay_minutes: Number(d.noshow_delay_minutes) })} /></div>
    <p className="faint">The message is written from what the advisor recorded about that no-show: the reason, what was tried, notes and next step.</p>
    <p className="faint">It goes only inside the normal message hours, only when an advisor recorded No-Show (never just because notes are empty), and it's cancelled if the family replies, books again, opts out, or the visit is marked as held.</p>
    <label className="bk-line flat"><span><input type="checkbox" checked={d.system_contacts} onChange={e => put({ system_contacts: e.target.checked })} /> <b>The system writes and sends</b> follow-up messages from what the advisor writes (advisors don't contact families directly)</span></label>
    <p className="faint">On each follow-up the advisor writes what the family should hear. The assistant that already answers family replies writes the message from that and the family's own words, and sends it by text and email inside message hours. Do Not Contact and opted-out families are never messaged.</p>
    <h3>Google Sheet</h3>
    <div className="bk-field"><label>Stop using the Sheet on</label><input type="date" value={d.sheet_off_from || ''} onChange={e => put({ sheet_off_from: e.target.value })} /></div>
    <p className="faint">{d.sheet_off ? 'The Sheet is off. BookIT is the only place; nothing is read from or written to the Sheet.' : d.sheet_off_from ? 'Until then the Sheet and BookIT stay in sync. From that day BookIT is the only place.' : 'The Sheet and BookIT stay in sync until you pick a day.'}</p>
  </div>)
}

function OpenToTeam({ live }) {
  const { say, refresh } = useBk()
  const [pa] = useData(R + '/preview-access')
  if (!pa) return null                                    // owner logins only
  const flip = async () => {
    if (!window.confirm(live ? 'Close BookIT to the team? Only your logins will get in.' : 'Open BookIT to the team? Each advisor with a login can sign in to their own side.')) return
    if (await send(() => api.put(R + '/open-to-team', { data: { live: !live } }), say, live ? 'Closed to the team.' : 'Open to the team.')) refresh()
  }
  return <div className="bk-actions"><button className={'bk-btn' + (live ? '' : ' pri')} onClick={flip}>{live ? 'Close to the team' : 'Open BookIT to the team'}</button></div>
}

// Who may open BookIT before it is opened to the team (owner, Nov 27: his
// co-CEO gets the owner/manager side). Only the owner's logins see this.
function PreviewAccess() {
  const { say } = useBk()
  const [d, , setD] = useData(R + '/preview-access')
  const [add, setAdd] = useState('')
  if (!d) return null
  const extra = d.emails.filter(e => !d.fixed.map(x => x.toLowerCase()).includes(e))
  const save = async list => { const r = await send(() => api.put(R + '/preview-access', { data: { emails: list } }), say, 'Saved.'); if (r) { setD({ ...d, emails: r.emails }); setAdd('') } }
  return (<div className="bk-card"><h2>Who can open BookIT now</h2>
    <p className="faint">{d.live ? 'BookIT is open to the team.' : 'Before BookIT is opened to the team, only these logins get in (with the management side, if they manage Restland).'}</p>
    <ul>{d.fixed.map(e => <li key={e}>{e} <span className="faint">· owner</span></li>)}
      {extra.map(e => <li key={e}>{e} <button className="bk-btn sm" onClick={() => save(extra.filter(x => x !== e))}>Remove</button></li>)}</ul>
    <div className="bk-actions"><input placeholder="Add a login email" value={add} onChange={e => setAdd(e.target.value)} />
      <button className="bk-btn" disabled={!add.trim()} onClick={() => save([...extra, add.trim()])}>Add</button></div></div>)
}

function TestLogin() {
  const { me, say } = useBk()
  const [d, , setD] = useData(R + '/test-login')
  const [email, setEmail] = useState('')
  const [who, setWho] = useState('')
  useEffect(() => { if (d) { setEmail(d.email || 'simmonsmj242+bookittest@gmail.com'); setWho(d.mirrors || (me.team || [])[0] || '') } }, [d])
  if (!d) return <div className="bk-card"><Skeleton rows={3} /></div>
  const save = async (sendLink) => {
    const r = await send(() => api.put(R + '/test-login', { data: { email, mirrors: who, send_link: sendLink } }), say,
      sendLink ? 'Saved. Check ' + email + ' for the set-password link.' : 'Saved.')
    if (r) { setD(r); if (r.link && !r.link.emailed) say('The email didn\u2019t go out - use this link: ' + r.link.setup_url, true) }
  }
  return (
    <div className="bk-card"><h2>Test login<small>{d.email ? (d.has_signed_in ? 'Signed in before' : 'Not signed in yet') : 'Not set up'}</small></h2>
      <p>A separate login that shows BookIT exactly as an advisor sees it, view only. It works now, before BookIT is opened to the team, and it's never in the rotation.</p>
      <div className="bk-line"><span>Login email</span><input value={email} onChange={e => setEmail(e.target.value)} style={{ width: 290 }} aria-label="Test login email" /></div>
      <div className="bk-line"><span>Show me the side of</span><select value={who} onChange={e => setWho(e.target.value)} aria-label="Advisor to show">
        <option value="Whole team">Whole team: every advisor's real data (view only)</option>
        <option value="Test Advisor">Practice mode: made-up families, saves work</option>
        {(me.team || []).map(n => <option key={n} value={n}>{n} (view only)</option>)}</select></div>
      {who === 'Test Advisor' && <div className="bk-line"><span className="muted">Practice families are made up. Nothing is ever texted or emailed, and they never show on the team's lists, reports or the Sheet.</span>
        <button className="bk-btn" onClick={async () => { const r = await send(() => api.post(R + '/practice/reset', {}), say, 'Fresh practice families are ready.'); if (r) setD({ ...d }) }}>Reset practice families</button></div>}
      <div className="bk-line"><span className="muted">Switch the advisor any time; the login stays the same.</span>
        <div className="bk-actions"><button className="bk-btn" onClick={() => save(false)}>Save</button>
          {!d.has_signed_in && <button className="bk-btn pri" onClick={() => save(true)}>Save and email me the link</button>}</div></div>
    </div>
  )
}

function CoachSettings() {
  const { say } = useBk()
  const [d, , setD] = useData(R + '/coach/usage')
  const [v, setV] = useState(null)
  useEffect(() => { if (d && !v) setV(d.settings) }, [d, v])
  if (!d || !v) return <div className="bk-card"><Skeleton rows={3} /></div>
  const save = async () => {
    if (await send(() => api.patch(R + '/coach/settings', { data: v }), say, 'FSA Coach limits saved.')) api.get(R + '/coach/usage').then(setD)
  }
  const money = n => '$' + Number(n || 0).toFixed(n < 1 ? 3 : 2)
  return (
    <div className="bk-card"><h2>FSA Coach<small>{v.enabled ? 'On' : 'Off'}</small></h2>
      <div className="bk-line"><label><input type="checkbox" checked={!!v.enabled} onChange={e => setV({ ...v, enabled: e.target.checked })} /> FSA Coach is on</label></div>
      <div className="bk-line"><span>Questions per person per day</span><input type="number" min="0" max="500" value={v.per_person_day} onChange={e => setV({ ...v, per_person_day: e.target.value })} style={{ width: 90 }} /></div>
      <div className="bk-line"><span>Questions for the whole team per day</span><input type="number" min="0" max="5000" value={v.team_day} onChange={e => setV({ ...v, team_day: e.target.value })} style={{ width: 90 }} /></div>
      <div className="bk-line"><span className="muted">Resets at midnight Central.</span><button className="bk-btn pri" onClick={save}>Save limits</button></div>
      <h2 style={{ marginTop: 14 }}>Usage this month<small>{d.total.today} today · {d.total.month} this month · about {money(d.total.cost_month)}</small></h2>
      {d.people.length === 0 ? <p className="bk-line muted">Nobody has asked FSA Coach anything yet.</p> : d.people.map(p => (
        <div key={p.name} className="bk-line"><strong>{p.name}</strong><span className="muted">{p.today} today · {p.month} this month · about {money(p.cost_month)}</span></div>))}
      <p className="faint" style={{ marginTop: 10 }}>Cost is an estimate from {d.price.model} list prices (${d.price.in_per_million} per million tokens read, ${d.price.out_per_million} per million tokens written; a token is about three-quarters of a word). The question and answer text are not stored — only the count.</p>
    </div>
  )
}

export function Notifications({ onRead }) {
  const { say, refresh, go } = useBk()
  const [d] = useData(R + '/notifications')
  if (!d) return <div className="bk-card"><Skeleton rows={5} /></div>
  const unread = d.notifications.filter(n => !n.read).map(n => n.id)
  const read = async () => { if (await send(() => api.post(R + '/notifications/read', { data: { ids: unread } }), say)) { onRead(); refresh() } }
  const where = { follow_up: 'follow-ups', appointment: 'appointments', add_case: 'add-leads', referral_contact: 'evo6', service_request: 'service', sale: 'sales' }
  return (<div className="bk-card"><h2>Notifications<small>{unread.length > 0 && <button className="bk-btn ghost" onClick={read}>Mark all read</button>}</small></h2>
    {d.notifications.length === 0 ? <Empty>No notifications.</Empty> : <div className="bk-list">{d.notifications.map(n => (
      <div key={n.id} className="bk-row" onClick={() => where[n.ref_type] && go(where[n.ref_type] + '?open=' + n.ref_id)}><div className={'ic' + (n.read ? '' : ' warn')}><Icon name="bell" /></div>
        <div><div className="t">{n.title}</div><div className="d">{n.body}</div></div><div className="r"><span className="faint">{fmtStamp(n.at)}</span>{!n.read && <span className="badge gold">New</span>}{n.for === 'management' && <span className="badge">Management</span>}</div></div>))}</div>}</div>)
}

export function Profile() {
  const { me } = useBk()
  return (<div className="bk-card" style={{ maxWidth: 560 }}><h2>My profile</h2><dl className="bk-kv"><dt>Name</dt><dd>{me.me.name}</dd><dt>Access</dt><dd>{me.me.manager ? 'Management' : 'Advisor — your own families only'}</dd></dl>
    <p className="faint">Your name, phone and email come from the Restland team list. Ask your manager to change them.</p></div>)
}

// ── FSA Coach — AI answers from this login's own BookIT records ──────────────
// The server decides what it may read (only this person's families) and how
// many questions are left today; it drafts, it never sends or books.

const QUESTIONS = ['Who should I call first today?', 'Which appointments still need an outcome?',
  'Who said yes and then went quiet?', 'Plan my day', 'Help me answer a family who said "my kids handle that"']

export function Coach({ onClose }) {
  const [log, setLog] = useState([{ who: 'bot', text: 'I\u2019m your FSA Coach. I read only your own BookIT families and help you plan, prep and find the words. I never send, book or change anything \u2014 you do. Ask about a family by name.' }])
  const [q, setQ] = useState('')
  const [busy, setBusy] = useState(false)
  const [left, setLeft] = useState(null)
  useEffect(() => { api.get(R + '/coach').then(r => setLeft(r.left_today)).catch(() => {}) }, [])
  const ask = async (text) => {
    if (!text.trim() || busy) return
    const history = log.slice(1).map(m => ({ role: m.who === 'me' ? 'user' : 'assistant', content: m.text }))
    setLog(l => [...l, { who: 'me', text }]); setQ(''); setBusy(true)
    try {
      const r = await api.post(R + '/coach', { data: { question: text, history } })
      setLog(l => [...l, { who: 'bot', text: r.answer }]); setLeft(r.left_today)
    } catch (e) {
      setLog(l => [...l, { who: 'bot', text: e.message || 'FSA Coach couldn\u2019t answer just now. Please try again.' }])
    } finally { setBusy(false) }
  }
  return (
    <div className="bk-copilot" role="dialog" aria-label="FSA Coach">
      <div className="ch"><Icon name="spark" width="18" /><b>FSA Coach</b>
        {left !== null && <span className="faint" style={{ fontSize: 12 }}>{left} question{left === 1 ? '' : 's'} left today</span>}
        <button className="bk-iconbtn" style={{ marginLeft: 'auto' }} onClick={onClose} aria-label="Close"><Icon name="x" /></button></div>
      <div className="cb">{log.map((m, i) => <div key={i} className={'bk-msg ' + (m.who === 'me' ? 'out' : 'in')}>{m.text}</div>)}
        {busy && <div className="bk-msg in faint">Thinking…</div>}
        {log.length === 1 && <div className="bk-actions">{QUESTIONS.map(x => <button key={x} className="bk-chip btn" onClick={() => ask(x)}>{x}</button>)}</div>}</div>
      <div className="cf"><input value={q} onChange={e => setQ(e.target.value)} onKeyDown={e => e.key === 'Enter' && ask(q)} placeholder="Ask about your families or your day" aria-label="Ask FSA Coach" disabled={busy} />
        <button className="bk-btn pri" onClick={() => ask(q)} disabled={busy || !q.trim()}>Ask</button></div>
    </div>
  )
}

// My Team — a supervisor's glance at their own advisors (owner, Dec 5):
// today, upcoming and missed. Read-only; the server sends only their team.
// A manager can look at any supervisor's team with the picker.
function GlanceTable({ rows, cols }) {
  if (!rows.length) return <p className="bk-line muted">Nothing here.</p>
  return (
    <div className="bk-scroll"><table className="bk-compact"><thead><tr>{cols.map(([k, l]) => <th key={k}>{l}</th>)}</tr></thead>
      <tbody>{rows.map(r => <tr key={r.id}>{cols.map(([k, l]) => <td key={k} data-l={l}>{
        k === 'when' ? <span className="time">{fmtDate(r.date || r.follow_up_on, { weekday: 'short', month: 'short', day: 'numeric' })}{r.time ? ' · ' + fmtTime(r.time) : ''}</span>
          : k === 'status' ? <Pill>{r.outcome || r.status}</Pill>
          : k === 'family' ? <b>{r.family}</b>
          : (r[k] || '—')}</td>)}</tr>)}</tbody></table></div>
  )
}

export function TeamGlance() {
  const { me } = useBk()
  const [sup, setSup] = useState('')
  const [sups] = useData(me.me.manager ? R + '/supervisors' : null)
  const code = me.me.supervisor ? '' : (sup || (sups?.supervisors?.[0]?.code || ''))
  const [g] = useData(me.me.supervisor ? R + '/team-glance' : (code ? R + '/team-glance?supervisor=' + encodeURIComponent(code) : null), [code])
  const picker = me.me.manager && <Toolbar><select value={code} onChange={e => setSup(e.target.value)} aria-label="Supervisor">
    {(sups?.supervisors || []).map(s => <option key={s.code} value={s.code}>{s.name} ({s.code})</option>)}</select></Toolbar>
  if (!g) return <>{picker}<div className="bk-card"><Skeleton rows={6} /></div></>
  const m = g.missed
  const missed = m.no_shows.length + m.not_closed_out.length + m.overdue_follow_ups.length
  const ap = [['when', 'Date · time (CT)'], ['family', 'Family'], ['advisor', 'Advisor'], ['how', 'How'], ['status', 'Status']]
  return (
    <div>
      {picker}
      <div className="bk-metrics compact">
        <Kpi l="Today" v={num(g.today.length)} s="Appointments today" />
        <Kpi l="Upcoming" v={num(g.upcoming.length)} s="Next 14 days" />
        <Kpi l="Missed" v={num(missed)} s={num(m.no_shows.length) + ' no-shows · ' + num(m.not_closed_out.length) + ' not closed out'} />
        <Kpi l="Follow-ups overdue" v={num(m.overdue_follow_ups.length)} s="Past their date or due now" />
      </div>
      <section className="bk-card"><h2>{g.name ? g.name + '’s team' : 'Team'}<small>{(g.team || []).map(t => t.advisor).join(', ') || 'No advisors yet'}</small></h2>
        <div className="bk-scroll"><table className="bk-compact"><thead><tr><th>Advisor</th><th>Today</th><th>Upcoming</th><th>No-shows</th><th>Not closed out</th><th>Follow-ups open</th><th>Overdue</th></tr></thead>
          <tbody>{(g.team || []).map(t => <tr key={t.advisor}><td data-l="Advisor"><b>{t.advisor}</b></td><td data-l="Today">{num(t.today)}</td>
            <td data-l="Upcoming">{num(t.upcoming)}</td><td data-l="No-shows">{num(t.no_shows)}</td><td data-l="Not closed out">{num(t.not_closed_out)}</td>
            <td data-l="Follow-ups open">{num(t.open_follow_ups)}</td><td data-l="Overdue">{num(t.overdue_follow_ups)}</td></tr>)}</tbody></table></div></section>
      <div className="bk-split" style={{ marginTop: 14 }}>
        <section className="bk-card"><h2>Today<small>{num(g.today.length)}</small></h2><GlanceTable rows={g.today} cols={ap} /></section>
        <section className="bk-card"><h2>Upcoming<small>next 14 days · {num(g.upcoming.length)}</small></h2><GlanceTable rows={g.upcoming} cols={ap} /></section>
      </div>
      <section className="bk-card" style={{ marginTop: 14 }}><h2>Missed<small>last 14 days</small></h2>
        <h3 className="muted" style={{ margin: '6px 0' }}>No-shows ({num(m.no_shows.length)})</h3><GlanceTable rows={m.no_shows} cols={ap} />
        <h3 className="muted" style={{ margin: '14px 0 6px' }}>Visits never closed out ({num(m.not_closed_out.length)})</h3><GlanceTable rows={m.not_closed_out} cols={ap} />
        <h3 className="muted" style={{ margin: '14px 0 6px' }}>Follow-ups overdue ({num(m.overdue_follow_ups.length)})</h3>
        <GlanceTable rows={m.overdue_follow_ups} cols={[['when', 'Follow up on'], ['family', 'Family'], ['advisor', 'Advisor'], ['why', 'Why']]} /></section>
    </div>
  )
}

// ════════════════════════════════════════════════════════════════════════
// Case file (owner, Dec 6): Family file & appointment review + follow-up
// documentation. ADVISORS RECORD DETAILS. THE SYSTEM COMPOSES AND SENDS
// CUSTOMER MESSAGES. Nothing in these screens writes or sends a message.
// ════════════════════════════════════════════════════════════════════════

function Pick({ label: l, value, onChange, opts, blank = true, req }) {
  const id = React.useId()
  return <div className="bk-field gold"><label htmlFor={id}>{l}{req && <span className="req" aria-hidden="true"> *</span>}</label>
    <select id={id} required={req} aria-required={req || undefined} value={value || ''} onChange={e => onChange(e.target.value)}>{blank && <option value="" />}{opts.map(o => <option key={o}>{o}</option>)}</select></div>
}
function Area({ label: l, value, onChange, ph, rows = 3, hint }) {
  const id = React.useId()
  return <div className="bk-field gold"><label htmlFor={id}>{l}</label><textarea id={id} rows={rows} value={value || ''} placeholder={ph || ''} onChange={e => onChange(e.target.value)} />
    {hint && <small className="faint">{hint}</small>}</div>
}
function Line({ label: l, value, onChange, ph, type = 'text', min }) {
  const id = React.useId()
  return <div className="bk-field gold"><label htmlFor={id}>{l}</label><input id={id} type={type} min={min} value={value || ''} placeholder={ph || ''} onChange={e => onChange(e.target.value)} /></div>
}
function Chips({ opts, value, onChange, label: l }) {
  const on = new Set(value || [])
  return <fieldset className="bk-chips"><legend>{l}</legend>{opts.map(o =>
    <label key={o} className={on.has(o) ? 'on' : ''}><input type="checkbox" checked={on.has(o)}
      onChange={e => { const n = new Set(on); e.target.checked ? n.add(o) : n.delete(o); onChange([...n]) }} />{on.has(o) && <Icon name="check" />}{o}</label>)}</fieldset>
}
// ── Family file & appointment review ───────────────────────────────────

function CoverageTable({ apptId, ro, onAddNeed }) {
  const { say } = useBk()
  const [d, , setD] = useData(R + '/appointments/' + encodeURIComponent(apptId) + '/assessment', [apptId])
  const [edit, setEdit] = useState(null)
  const [v, setV] = useState({})
  const [busy, setBusy] = useState(false)
  if (!d) return <section className="bk-card"><Skeleton rows={4} /></section>
  const prods = d.assessment?.products || {}
  const labelOf = k => (d.options.statuses.find(x => x.key === k) || {}).label || 'Not recorded'
  const tone = k => ({ already_has: 'ok', needed: 'gold', partial: 'gold', needs_verification: 'gold', customer_reported: 'info' }[k] || '')
  const open = k => { const r = prods[k] || {}; setEdit(k); setV({ status: r.status || '', evidence: r.evidence || '', verified_on: r.verified_on || '', about: r.about || '',
    decision: r.decision || '', reason_waiting: r.reason_waiting || '', quote_ref: r.quote_ref || '', next_action: r.next_action || '', next_on: r.next_on || '',
    open: r.open !== false, resolved_reason: r.resolved_reason || '' }) }
  const save = async () => {
    setBusy(true)
    const r = await send(() => api.put(R + '/appointments/' + encodeURIComponent(apptId) + '/assessment',
      { data: { products: { [edit]: { ...v, status: v.status || null } }, version: d.assessment ? d.assessment.version : undefined } }), say, 'Saved.')
    setBusy(false)
    if (r) { setD({ ...d, assessment: r.assessment }); setEdit(null) }
  }
  const visible = d.options.products.filter(p => !p.optional || p.key !== 'other' || prods.other?.status)
  return <section className="bk-card"><h2><Icon name="layers" />What they have &amp; what they need</h2>
    <table className="bk-compact bk-cov"><thead><tr><th>Item</th><th>Coverage</th><th>Where it's from</th><th>Decision / next</th><th /></tr></thead>
      <tbody>{visible.map(p => { const r = prods[p.key] || {}
        return <tr key={p.key}><td data-l="Item"><b>{p.label}</b>{r.about ? <div className="sub">{r.about}</div> : null}</td>
          <td data-l="Coverage"><span className={'bk-pill ' + tone(r.status)}>{labelOf(r.status)}</span>{r.open === false && <div className="sub">Resolved: {r.resolved_reason}</div>}</td>
          <td data-l="Source">{r.evidence || <span className="faint">—</span>}{r.verified_on ? <div className="sub">Checked {fmtDate(r.verified_on)}</div> : null}</td>
          <td data-l="Decision">{[r.decision, r.reason_waiting].filter(Boolean).join(' · ') || <span className="faint">—</span>}{r.next_on ? <div className="sub">{r.next_action || 'Next'} · {fmtDate(r.next_on)}</div> : null}</td>
          <td className="act">{!ro && <button className="bk-btn sm" onClick={() => open(p.key)}>Update</button>}</td></tr> })}</tbody></table>
    {!ro && <button className="bk-btn" onClick={onAddNeed}><Icon name="plus" />Full needs assessment</button>}
    {edit && <div className="bk-card bk-edit"><h3>{(d.options.products.find(x => x.key === edit) || {}).label}</h3>
      <div className="bk-grid g2">
        <div className="bk-field gold"><label>Coverage</label><select value={v.status} onChange={e => setV({ ...v, status: e.target.value })}><option value="">Not recorded</option>
          {d.options.statuses.map(o => <option key={o.key} value={o.key}>{o.label}</option>)}</select></div>
        <Line label="For whom" value={v.about} onChange={x => setV({ ...v, about: x })} ph="e.g. Belinda" />
        <Line label="Where it's from (evidence)" value={v.evidence} onChange={x => setV({ ...v, evidence: x })} ph="e.g. Deed on file / family said" />
        <Line label="Checked on" type="date" value={v.verified_on} onChange={x => setV({ ...v, verified_on: x })} />
        <Line label="Family's decision" value={v.decision} onChange={x => setV({ ...v, decision: x })} ph="e.g. Not ready to purchase" />
        <Line label="Reason for waiting" value={v.reason_waiting} onChange={x => setV({ ...v, reason_waiting: x })} />
        <Line label="Quote / price reference" value={v.quote_ref} onChange={x => setV({ ...v, quote_ref: x })} />
        <Line label="Next action" value={v.next_action} onChange={x => setV({ ...v, next_action: x })} />
        <Line label="Next action date" type="date" value={v.next_on} onChange={x => setV({ ...v, next_on: x })} />
        <div className="bk-field gold"><label>Open need?</label><select value={v.open ? 'yes' : 'no'} onChange={e => setV({ ...v, open: e.target.value === 'yes' })}><option value="yes">Open</option><option value="no">Resolved</option></select></div>
        {!v.open && <Line label="Why it's resolved" value={v.resolved_reason} onChange={x => setV({ ...v, resolved_reason: x })} />}</div>
      <div className="bk-actions"><button className="bk-btn" onClick={() => setEdit(null)}>Cancel</button><button className="bk-btn pri" disabled={busy} onClick={save}>{busy ? 'Saving…' : 'Save item'}</button></div></div>}
  </section>
}

function PaperworkCard({ leadId, apptId, ro }) {
  const { me, say } = useBk()
  const [f, , setF] = useData(leadId ? R + '/families/' + encodeURIComponent(leadId) : null, [leadId])
  const [mail, setMail] = useState(null)
  const [busy, setBusy] = useState(false)
  if (!leadId) return null
  if (!f) return <section className="bk-card"><Skeleton rows={4} /></section>
  const p = f.paperwork
  const reload = () => api.get(R + '/families/' + encodeURIComponent(leadId)).then(setF).catch(() => {})
  const pw = async data => { if (await send(() => api.patch(R + '/families/' + leadId + '/paperwork', { data }), say, 'Saved.')) reload() }
  const mailStep = async data => { setBusy(true); const r = await send(() => api.post(R + '/families/' + leadId + '/mail', { data }), say, 'Saved.'); setBusy(false); if (r) { setMail(null); reload() } }
  const MAIL = { requested: 'Requested', queued: 'Queued', mailed: 'Mailed', blocked: 'Blocked', cancelled: 'Cancelled' }
  return <section className="bk-card"><h2><Icon name="clip" />Paperwork &amp; delivery</h2>
    <div className="bk-grid g2">
      <div className="bk-field gold"><label>Permission to Access</label><select disabled={ro} value={p.pta_status} onChange={e => pw({ pta_status: e.target.value })}>{me.choices.pta.map(o => <option key={o} value={o}>{label(o)}</option>)}</select></div>
      <Line label="Document / where it's kept" value={p.pta_document_ref} onChange={x => setF({ ...f, paperwork: { ...p, pta_document_ref: x } })} /></div>
    {!ro && <div className="bk-actions"><button className="bk-btn sm" onClick={() => pw({ pta_document_ref: p.pta_document_ref || '' })}>Save document reference</button>
      <button className="bk-btn sm" onClick={() => pw({ pta_document_ref: p.pta_document_ref || '', pta_verify: true })}>Mark verified</button></div>}
    <p className="faint">{p.pta_status === 'completed' && !p.pta_evidence ? 'Marked completed, but no document is on file yet.' : p.pta_verified_by ? 'Verified by ' + p.pta_verified_by + (p.pta_verified_on ? ' on ' + fmtDate(p.pta_verified_on) : '') : 'Not verified.'}</p>
    <div className="bk-grid g2">
      <div className="bk-field gold"><label>Planning guide</label><select disabled={ro} value={p.ppg_channel || ''} onChange={e => pw({ ppg_channel: e.target.value || null })}>
        <option value="">Not provided</option><option value="requested">Requested</option><option value="in_person">Given in person</option><option value="emailed">Emailed (by the system)</option>
        {p.ppg_channel === 'mailed' && <option value="mailed" disabled>Mailed</option>}</select></div>
      <Line label="Given / sent to" value={p.ppg_recipient} onChange={x => setF({ ...f, paperwork: { ...p, ppg_recipient: x } })} /></div>
    <div className="bk-line flat"><span><Icon name="mail" /> Mailing: <b>{MAIL[p.mail_status] || 'Not requested'}</b>{p.mail_recipient ? ' · ' + p.mail_recipient : ''}{p.mail_address ? ' · ' + p.mail_address : ''}{p.mail_note ? ' · ' + p.mail_note : ''}</span>
      {!ro && (!p.mail_status || ['mailed', 'cancelled', 'blocked'].includes(p.mail_status)) && <button className="bk-btn sm" onClick={() => setMail({ address: [f.family.street, f.family.city, f.family.state, f.family.zip].filter(Boolean).join(', '), recipient: (f.family.first_name || '') + ' ' + (f.family.last_name || ''), resend: !!p.mail_status })}>{p.mail_status ? 'Request again' : 'Request mailing'}</button>}</div>
    {me.me.manager && !me.me.view_only && ['requested', 'queued', 'blocked'].includes(p.mail_status) && <div className="bk-actions">
      {p.mail_status !== 'queued' && <button className="bk-btn sm" disabled={busy} onClick={() => mailStep({ action: 'queue' })}>Queue</button>}
      <button className="bk-btn sm pri" disabled={busy} onClick={() => window.confirm('Confirm the guide was actually mailed?') && mailStep({ action: 'mailed' })}>Confirm mailed</button>
      <button className="bk-btn sm" disabled={busy} onClick={() => { const n = window.prompt('Why is it blocked?'); if (n) mailStep({ action: 'block', note: n }) }}>Blocked</button>
      <button className="bk-btn sm" disabled={busy} onClick={() => { const n = window.prompt('Why cancel it?'); if (n) mailStep({ action: 'cancel', note: n }) }}>Cancel</button></div>}
    {mail && <div className="bk-card bk-edit"><h3>Request mailing</h3>
      <Line label="Addressed to" value={mail.recipient} onChange={x => setMail({ ...mail, recipient: x })} />
      <Line label="Verified mailing address (street, city, state, ZIP)" value={mail.address} onChange={x => setMail({ ...mail, address: x })} />
      <p className="faint">Check the address with the family before requesting. It shows "Mailed" only when management confirms it went out.</p>
      <div className="bk-actions"><button className="bk-btn" onClick={() => setMail(null)}>Cancel</button><button className="bk-btn pri" disabled={busy} onClick={() => mailStep({ action: 'request', ...mail })}>Request mailing</button></div></div>}
  </section>
}

// ── Follow-up queue cards + documentation workspace ─────────────────────


// ── shared: times, save results, activity ───────────────────────────────
// Instants come from the server in UTC ("...Z"); shown in Central with the
// right CST/CDT. Date-only values (due dates) are shown as dates, never as a
// made-up midnight time.
const CT = 'America/Chicago'
export function ctFull(iso, seconds) {
  if (!iso) return 'time not recorded'
  const d = new Date(iso)
  const day = d.toLocaleDateString('en-US', { timeZone: CT, month: 'short', day: 'numeric', year: 'numeric' })
  const tm = d.toLocaleTimeString('en-US', { timeZone: CT, hour: 'numeric', minute: '2-digit', ...(seconds ? { second: '2-digit' } : {}), timeZoneName: 'short' })
  return day + ' at ' + tm
}
function ago(iso) {
  if (!iso) return ''
  const m = Math.round((Date.now() - new Date(iso).getTime()) / 60000)
  return m < 1 ? 'just now' : m < 60 ? m + ' min ago' : m < 1440 ? Math.round(m / 60) + ' h ago' : Math.round(m / 1440) + ' d ago'
}
function When({ iso, short }) {
  if (!iso) return <span className="faint">Not recorded</span>
  const d = new Date(iso)
  if (short) return <time dateTime={iso} title={ctFull(iso, true)} className="bk-when2"><span>{d.toLocaleDateString('en-US', { timeZone: CT, month: 'short', day: 'numeric', year: 'numeric' })}</span>
    <span>{d.toLocaleTimeString('en-US', { timeZone: CT, hour: 'numeric', minute: '2-digit', timeZoneName: 'short' })}</span></time>
  return <time dateTime={iso} title={ctFull(iso, true)}>{ctFull(iso)}</time>
}

function useInteraction(kind, target) {
  const { say } = useBk()
  const [rec, , setRec] = useData(R + '/interactions/' + kind + '/' + encodeURIComponent(target), [kind, target])
  const [v, setV] = useState(null)
  const [occurred, setOccurred] = useState('')
  const [state, setState] = useState('')
  const [results, setResults] = useState(null)
  const [, bump] = useState(0)
  const dirty = useRef(false)
  const skey = 'bk_submit_' + kind + '_' + target
  const key = useRef(null)
  if (key.current === null) { try { key.current = sessionStorage.getItem(skey) || newKey(); sessionStorage.setItem(skey, key.current) } catch { key.current = newKey() } }
  useEffect(() => { if (rec && v === null) setV({ ...(rec.draft?.data || {}) }) }, [rec])   // eslint-disable-line react-hooks/exhaustive-deps
  const set = (k, x) => { setV(o => ({ ...o, [k]: x })); if (!dirty.current) bump(n => n + 1); dirty.current = true; setState('') }
  const reload = () => api.get(R + '/interactions/' + kind + '/' + encodeURIComponent(target)).then(setRec).catch(() => {})
  const show = (lines, st) => { setResults(lines); setState(st) }
  const save = async (submit, extra = {}, prefix = []) => {
    if (state === 'saving') return null
    setState('saving'); setResults(null)
    try {
      const r = await api.post(R + '/interactions/' + kind + '/' + encodeURIComponent(target), { data: {
        data: v, submit, version: rec.draft ? rec.draft.version : undefined, occurred_at: occurred || undefined,
        submit_key: submit ? key.current : undefined, ...extra } })
      dirty.current = false
      setState(submit ? 'submitted' : 'saved')
      setResults([...prefix, ...(r.already ? ['This was already saved — nothing was done twice.'] : []), ...(r.results || []),
        ...(submit ? ['The form is now empty for the next entry. What you saved is listed under ' + (kind === 'follow_up' ? 'Earlier updates' : 'History') + '.']
          : ['Draft only: not submitted, nothing sent or scheduled.'])])
      if (submit) { setV({}); setOccurred(''); key.current = newKey(); try { sessionStorage.setItem(skey, key.current) } catch { /* private mode */ } }
      reload()
      say(submit ? 'Update saved.' : 'Draft saved.')
      return r
    } catch (e) {
      setState('failed')                                 // the form keeps what was typed; the same submit key is reused on retry
      const what = kind === 'appointment_review' ? 'Review' : 'Update'
      setResults([...prefix, what + ' not saved: ' + (e.message || 'it did not save.') + (/draft/i.test(e.message || '') ? ' Your entries are still here.' : ' The ' + what.toLowerCase() + ' was not submitted; your entries are still here. Trying again is safe' + (prefix.length ? ' and only sends the ' + what.toLowerCase() + '.' : '.'))])
      reload()
      return null
    }
  }
  return { rec, v, set, save, show, state, dirty, occurred, setOccurred, results }
}

function Results({ I }) {
  if (!I.results) return null
  const bad = I.state === 'failed'
  const partial = !bad && I.results.some(x => /^(Message not sent|Not done|Outcome not saved|Next step)/.test(x))
  return <div className={'bk-saveres' + (bad ? ' bad' : partial ? ' part' : '')} role="status" aria-live="polite">
    {partial && <div><b>Saved — but not everything went through:</b></div>}
    {I.results.map((x, i) => <div key={i}>{/^(Message not sent|Not done|Outcome not saved|Next step)/.test(x) ? <b>{x}</b> : x}</div>)}</div>
}

function Statuses({ rec }) {
  const last = rec?.history?.[0]
  return <dl className="bk-states">
    <dt>BookIT</dt><dd>{rec?.draft ? <>Draft saved <When iso={rec.draft.updated_at} /> by {rec.draft.updated_by || rec.draft.created_by}</> : last ? <>Saved <When iso={last.submitted_at} /> by {last.submitted_by || last.created_by}</> : 'Nothing saved yet'}</dd>
    <dt>Messaging</dt><dd>{last ? <>{last.system_label || '—'}{last.system_detail ? ' · ' + last.system_detail : ''}{last.events?.length ? <> · <When iso={last.events[last.events.length - 1].at} /></> : null}</> : 'Awaiting advisor update'}</dd>
    <dt>Official Restland record</dt><dd>{!last ? 'Not submitted' : last.official_state === 'confirmed' ? <>Confirmed entered <When iso={last.official_at} /> by {last.official_by} (version {last.official_version}){last.official_ref ? ' · ' + last.official_ref : ''}</>
      : <>Update pending since <When iso={last.official_pending_since} />. BookIT is not connected to it.</>}</dd></dl>
}

const TK = { customer: 'Customer', entry: 'Entered', system: 'System', provider: 'Provider' }
export function Timeline({ leadId, limit = 15, compact }) {
  const [d, , setD] = useData(leadId ? R + '/families/' + encodeURIComponent(leadId) + '/activity?limit=' + limit : null, [leadId, limit])
  const [busy, setBusy] = useState(false)
  if (!leadId) return <Empty>No family record linked.</Empty>
  if (!d) return <Skeleton rows={4} />
  const more = async () => {
    setBusy(true)
    try { const n = await api.get(R + '/families/' + encodeURIComponent(leadId) + '/activity?limit=' + limit + '&before=' + encodeURIComponent(d.next_before)); setD({ ...n, items: [...d.items, ...n.items] }) } catch { /* keep what's shown */ }
    setBusy(false)
  }
  if (!d.items.length) return <p className="faint">Nothing recorded yet.</p>
  return <ol className={'bk-tl' + (compact ? ' compact' : '')}>{d.items.map(e => <li key={e.id} className={'k-' + e.kind}>
    <div className="h"><b>{e.what}</b>{e.status && <span className={'bk-pill ' + (/fail|block|not sent/.test(e.status) ? 'err' : /pending|waiting|held/.test(e.status) ? 'gold' : '')}>{e.status}</span>}</div>
    <div className="m">{e.actor} · {e.occurred_label ? <>Recorded <time dateTime={e.at}>{e.at_label}</time> · <b>Conversation occurred {e.occurred_label}</b></> : <time dateTime={e.at}>{e.at_label}</time>}</div>
    {(e.before || e.after) && <div className="c">{e.before ? <><s>{String(e.before).slice(0, 160)}</s> → </> : null}{String(e.after || '').slice(0, 300)}</div>}
    {e.note && <div className="n">{e.note}</div>}
    <details className="d"><summary>Details</summary><dl>
      <dt>Time ({TK[e.time_kind] || 'record'})</dt><dd>{e.at_seconds}</dd>
      {Object.entries(e.details || {}).filter(([, x]) => x !== null && x !== undefined && x !== '').map(([k, x]) => <React.Fragment key={k}><dt>{k.replace(/_/g, ' ')}</dt><dd>{String(x)}</dd></React.Fragment>)}
    </dl></details></li>)}
    {d.more && <li className="more"><button className="bk-btn sm" disabled={busy} onClick={more}>{busy ? 'Loading…' : 'Show older'}</button></li>}</ol>
}

// ── Family file & appointment review ─────────────────────────────────────
// A context · B conversation & history (beside) · C outcome & short review
// · D next action · E supporting details, opened as needed.
function ReviewWorkspace({ d, id, setDirtyRef, onShortcut, setFoot, startOutcome, actions }) {
  const { me, refresh } = useBk()
  const [tab, setTab] = useState('review')
  const [opts] = useData(R + '/interaction-options')
  const I = useInteraction('appointment_review', id)
  const a = d.appointment || {}
  setDirtyRef(I.dirty)
  const v = I.v || {}
  const ro = me.me.view_only
  const outcomeRef = useRef(null)
  const [sec, setSec] = useState({ outcome: '', review: '' })   // '', 'saved', 'failed'
  const [busy, setBusy] = useState(false)
  const [itemsAnswered, setItemsAnswered] = useState(0)
  const reviewHas = vv => itemsAnswered > 0 || ['general_notes', 'arrangements_reviewed', 'needs_discussed', 'customer_facts', 'questions', 'decision', 'next_action', 'next_on',
    'attendees', 'about_person', 'reason_waiting', 'concerns', 'recommendations', 'promised', 'coverage_confirmed', 'unresolved_questions', 'internal_notes']
    .some(k => vv && (Array.isArray(vv[k]) ? vv[k].length : vv[k]))
  const saveAll = async () => {
    if (busy) return
    setBusy(true)
    const oc = outcomeRef.current
    const r = await saveReviewFlow({
      outcome: oc ? { dirty: oc.dirty, label: oc.outcome, save: oc.save } : null,
      review: { has: reviewHas(I.v), submit: prefix => I.save(true, {}, prefix) },
    })
    setSec(x => ({ outcome: r.state.outcome || x.outcome, review: r.state.review || x.review }))
    if (!r.reviewHandled) I.show(r.lines, r.ok ? 'saved' : 'failed')
    if (r.state.outcome === 'saved') refresh()
    setBusy(false)
  }
  const anyDirty = I.dirty.current || outcomeRef.current?.dirty
  useEffect(() => {
    setFoot(ro ? null : <>
      {anyDirty && <span className="bk-unsaved" aria-live="polite">● Unsaved changes</span>}
      <button className="bk-link" disabled={busy || I.state === 'saving'} onClick={() => I.save(false)} title="Keeps the review as a draft. Does not save the outcome or start anything.">Save draft</button>
      <button className="bk-btn pri" disabled={busy || I.state === 'saving'} onClick={saveAll}>{busy ? 'Saving…' : 'Save review'}</button></>)
  })                                                           // eslint-disable-line react-hooks/exhaustive-deps
  if (!opts || !I.rec || I.v === null) return <Skeleton rows={8} />
  const s = I.set
  const last = I.rec.history[0]
  const tabs = [['review', 'Review'], ['family', 'Family details'], ['documents', 'Documents'], ['history', 'History']]
  return <div className="bk-ws">
    <div className="bk-ws-head">
      <div className="bk-ws-ctx"><b>{fmtDate(a.date, { weekday: 'short', month: 'short', day: 'numeric' })} · {fmtTime(a.time)} CT</b>
        <span className="sep">|</span><VisitTag v={a.visit} /><span className="sep">|</span>{d.assigned || 'Unassigned'}
        <span className="sep">|</span><Pill>{a.outcome || a.status}</Pill>
        {last && <><span className="sep">|</span><span className="faint">Last review <When iso={last.submitted_at} /> · {last.submitted_by}</span></>}</div>
      {!ro && <div className="bk-qabar">
        <button className="bk-btn bk-qa sale" onClick={() => onShortcut('sale')}><Icon name="tag" />Record sale{d.sales?.length ? <em>{d.sales.length}</em> : null}</button>
        <button className="bk-btn bk-qa six" onClick={() => onShortcut('evo6')} title={(d.evo6?.collected || 0) + ' of 6 contacts added'}><Icon name="layers" />Family Circle<em>{d.evo6?.collected || 0}/6</em></button>
        <button className="bk-btn bk-qa" onClick={() => onShortcut('need')}><Icon name="addcircle" />Add need</button></div>}
    </div>
    {actions && <div className="bk-ws-actions">{actions}</div>}
    {!I.rec.linked && <div className="bk-note">This appointment isn't linked to a family record. Nothing can be saved to a family until management links it.</div>}
    <div className="bk-tabs" role="tablist">{tabs.map(([k, l]) => <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? 'on' : ''} onClick={() => setTab(k)}>{l}</button>)}</div>

    {tab === 'review' && <div className="bk-ws-2">
      <div className="bk-ws-main">
        <Results I={I} />
        {!ro && <section className="bk-card"><h2>Outcome <SecState s={sec.outcome} dirty={outcomeRef.current?.dirty} /></h2>
          <UpdateBlock d={d} onSaved={() => {}} setMode={onShortcut} startOutcome={startOutcome} compact registerSave={x => { outcomeRef.current = x }} /></section>}
        <HaveNeedTable apptId={id} ro={ro} owner={d.assigned} onCount={setItemsAnswered} />
        <section className="bk-card bk-gen">
          <Area label="General appointment notes (optional)" value={v.general_notes} onChange={x => s('general_notes', x)} rows={3}
            hint="Offers, prices, outcomes and follow-ups go in each item's Details." />
          <SecState s={sec.review} dirty={I.dirty.current} /><EarlierNotes v={v} /></section>
        <section className="bk-card"><h2>Status</h2><Statuses rec={I.rec} /></section>
      </div>
      <aside className="bk-ws-side">
        <section className="bk-card"><h2>Conversation &amp; history</h2><Timeline leadId={d.lead_id} limit={12} compact /></section>
      </aside>
    </div>}
    {tab === 'family' && <section className="bk-card"><dl className="bk-kv">
      <dt>Family</dt><dd>{a.family}</dd>{me.me.manager && <><dt>Phone</dt><dd>{a.phone || '—'}</dd><dt>Email</dt><dd>{a.email || '—'}</dd></>}
      {a.home_address && <><dt>Home address</dt><dd>{a.home_address}</dd></>}
      <dt>Came from</dt><dd>{label(d.attribution?.acquisition_source)}</dd><dt>Family's advisor</dt><dd>{d.case_owner || d.assigned || '—'}</dd></dl></section>}
    {tab === 'family' && <OpenQuotes leadId={d.lead_id} ro={ro} />}
    {tab === 'documents' && <PaperworkCard leadId={d.lead_id} apptId={id} ro={ro} />}
    {tab === 'history' && <section className="bk-card"><h2>History<small>newest first · Central time</small></h2><Timeline leadId={d.lead_id} limit={40} /></section>}
  </div>
}

// ── Follow-up queue: compact rows (cards on a phone) ─────────────────────
function fuBits(f, c, t) {
  const L = c?.latest || {}
  const reason = (f.why || '').split('\n')[0].replace(/^Needs a person:?\s*/i, '').trim()
  const next = L.next_action || null                  // only what someone chose - never guessed
  const contact = L.contact_person ? L.contact_person + (L.relationship ? ' · ' + L.relationship : '') : null
  const flags = []
  if (f.new_reply) flags.push(['New reply', 'err'])
  if (isOverdue(f, t)) flags.push(['Overdue', 'gold'])
  else if (f.follow_up_on === t) flags.push(['Due today', 'gold'])
  if (c?.delivery_issue) flags.push(['Delivery issue', 'err'])
  if (c?.draft) flags.push(['Draft', ''])
  const due = f.follow_up_on ? fmtDate(f.follow_up_on, { month: 'short', day: 'numeric' }) + ' · ' + (L.agreed_time || 'Time not specified') : 'No date'
  return { reason, next, contact, flags, due, urg: c?.urgency || null }
}

function FuList({ rows, cards, t, showWho, onOpen, active }) {
  return <>
    <table className="bk-fut"><thead><tr><th>Family / contact</th><th>Urgency</th><th>Reason</th><th>Latest message</th><th>Next action</th><th>Due (CT)</th>
      {showWho && <th>Advisor</th>}<th>Last interaction</th><th>Updated</th><th /></tr></thead>
      <tbody>{rows.map(f => { const c = cards?.[f.id]; const b = fuBits(f, c, t)
        return <tr key={f.id} className={active === f.id ? 'on' : ''}>
          <td><b>{f.family}</b><div className="sub">{b.contact || 'Contact not recorded'}</div>{b.flags.length > 0 && <div className="fl">{b.flags.map(([l, k]) => <span key={l} className={'bk-pill ' + k}>{l}</span>)}</div>}</td>
          <td><UrgTag u={b.urg} /></td>
          <td>{b.reason || '—'}</td>
          <td className="msg">{f.said ? '“' + f.said.slice(0, 80) + (f.said.length > 80 ? '…' : '') + '”' : <span className="faint">none</span>}</td>
          <td>{b.next || <span className="bk-pill gold">Next action needed</span>}</td><td className="nw">{b.due}</td>{showWho && <td>{f.assigned || 'Unassigned'}</td>}
          <td className="nw">{c?.last_at ? <><When iso={c.last_at} short /><div className="sub">{ago(c.last_at)}</div></> : <span className="faint">none</span>}</td>
          <td className="nw">{c?.updated_at ? <><When iso={c.updated_at} short /><div className="sub">by {c.updated_by || 'Not recorded'}</div></> : <span className="faint">not updated</span>}</td>
          <td><button className="bk-btn sm pri" onClick={e => onOpen(f.id, e.currentTarget)} aria-label={'Open follow-up for ' + f.family}>Open</button></td></tr> })}</tbody></table>
    <div className="bk-fucards">{rows.map(f => { const c = cards?.[f.id]; const b = fuBits(f, c, t)
      return <button key={f.id} className={'bk-fucard' + (active === f.id ? ' on' : '')} onClick={e => onOpen(f.id, e.currentTarget)}>
        <div className="top"><b>{f.family}</b><UrgTag u={b.urg} />{b.flags.map(([l, k]) => <span key={l} className={'bk-pill ' + k}>{l}</span>)}</div>
        <div className="sub">{b.contact || 'Contact not recorded'}{showWho ? ' · ' + (f.assigned || 'Unassigned') : ''}</div>
        <div><b>Why:</b> {b.reason || '—'}</div>
        {f.said && <div className="msg">“{f.said.slice(0, 90)}{f.said.length > 90 ? '…' : ''}”</div>}
        <div><b>Next:</b> {b.next || <span className="bk-pill gold">Next action needed</span>} · {b.due}</div>
        <div className="sub">{c?.updated_at ? <>Updated <When iso={c.updated_at} /> by {c.updated_by || 'not recorded'}</> : 'Not updated yet'}</div></button> })}</div></>
}

// ── Follow-up workspace: What happened? → What happens next? → Save update
const NEXT_NEEDS = {
  'Follow up on agreed date': 'date', 'Book/reschedule appointment': 'book', 'Close task with reason': 'close',
  'Queue planning guide/document delivery': 'guide', 'Escalate for staff action': 'escalate',
}
function FollowUpWorkspace({ id, onClose }) {
  const { me, refresh, say } = useBk()
  const [tried, setTried] = useState(false)
  const [w] = useData(R + '/work')
  const [opts] = useData(R + '/interaction-options')
  const [cards] = useData(R + '/follow-ups/cards')
  const I = useInteraction('follow_up', id)
  const [booking, setBooking] = useState(false)
  const [family, setFamily] = useState(false)
  const [side, setSide] = useState(false)
  const f = w?.follow_ups.find(x => x.id === id)
  useEffect(() => {                                              // opening it reads its new-reply alerts
    if (me.me.view_only) return
    api.get(R + '/notifications?unread=true').then(r => {
      const ids = (r.notifications || []).filter(n => n.ref_type === 'follow_up' && n.ref_id === id).map(n => n.id)
      if (ids.length) api.post(R + '/notifications/read', { data: { ids } }).then(() => refresh()).catch(() => {})
    }).catch(() => {})
  }, [id])                                                       // eslint-disable-line react-hooks/exhaustive-deps
  const close = () => { if (I.dirty.current && !window.confirm('You have unsaved changes. Close anyway?')) return; onClose() }
  if (!f || !opts || !I.rec || I.v === null) return <Panel wide title="Follow-up" onClose={onClose}>{w && !f ? <Empty>This follow-up isn't on your list.</Empty> : <Skeleton rows={8} />}</Panel>
  const v = I.v, s = I.set, ro = me.me.view_only
  const c = cards?.[id] || {}
  const last = I.rec.history[0]
  const b = fuBits(f, c, today())
  const contact = last?.data.contact_person                       // same saved identity the queue shows
  const rel = last?.data.contact_relationship
  const need = NEXT_NEEDS[v.next_action]
  const probs = fuProblems(v)
  const err = k => (tried && probs[k]) ? <small className="bk-ferr" role="alert">{probs[k]}</small> : null
  const save = async submit => {
    if (submit && Object.keys(probs).length) { setTried(true); I.show(['Not saved yet: fix the fields marked below. Your entries are still here.'], 'failed'); return null }
    const r = await I.save(submit); if (r) { refresh(); setTried(false) } return r
  }
  const setUrg = async level => { const r = await send(() => api.post(R + '/follow-ups/' + encodeURIComponent(id) + '/urgency', { data: { level } }), say, 'Urgency saved.'); if (r) refresh() }
  return <Panel wide title={f.family} sub={(contact ? 'Speaking with ' + contact + (rel ? ' · ' + rel : '') + ' · ' : '') + (f.assigned || 'Unassigned') + ' · ' + (f.open ? 'Open' : 'Completed') + ' · Due ' + b.due} onClose={close}
    foot={!ro && <>
      {I.dirty.current && <span className="bk-unsaved">● Unsaved</span>}
      <button className="bk-link" disabled={I.state === 'saving'} onClick={() => save(false)}>Save draft</button>
      <button className="bk-btn pri" disabled={I.state === 'saving'} onClick={() => save(true)}>{I.state === 'saving' ? 'Saving…' : 'Save update'}</button></>}>
    <div className="bk-ws-head">
      <p className="bk-why"><b>Why:</b> {b.reason || '—'}{f.said ? <> · <b>They said:</b> “{f.said}”</> : null}{last ? <> · <span className="faint">Last update <When iso={last.submitted_at} /> by {last.submitted_by}</span></> : null}</p>
      <div className="bk-qabar">{f.lead_id && <button className="bk-btn sm" onClick={() => setFamily(true)}><Icon name="open" />Open family</button>}
        {!ro && f.lead_id && <button className="bk-btn sm" onClick={() => setBooking(true)}><Icon name="calendar" />Book appointment</button>}
        <label className="bk-urgpick">Urgency <select aria-label="Urgency" value={c.urgency || ''} disabled={ro} onChange={e => setUrg(e.target.value)}>
          <option value="">Not set</option><option value="high">High</option><option value="normal">Normal</option><option value="low">Low</option></select></label>
        <button className="bk-btn sm bk-only-phone" onClick={() => setSide(x => !x)}>{side ? 'Hide' : 'Show'} conversation</button></div></div>
    {!I.rec.linked && <div className="bk-note">This follow-up isn't linked to a family record. Nothing can be saved until management links it.</div>}
    {c.delivery_issue && <div className="bk-note warn"><b>Earlier message not sent</b> (<When iso={c.delivery_issue_at} />): {c.delivery_issue} This describes that earlier message, not your update. The follow-up stays open.</div>}
    <div className="bk-ws-2">
      <div className="bk-ws-main">
        <Results I={I} />
        <OpenQuotes leadId={f.lead_id} ro={ro} />
        <section className="bk-card"><h2><span className="step">1</span>What happened?</h2>
          <div className="bk-grid g2">
            <div><Pick label="Contact result" req value={v.contact_result} onChange={x => s('contact_result', x)} opts={opts.contact_results} />{err('contact_result')}</div>
            <div><Pick label="Family's response" req value={v.decision} onChange={x => s('decision', x)} opts={opts.decisions} />{err('decision')}</div></div>
          <Area label="What did they say?" value={v.what_said} onChange={x => s('what_said', x)} rows={3} ph="Their words and questions, as close as you can." />{err('what_said')}
          {v.contact_result === 'Wrong number' && <div className="bk-note">The number is marked unusable for texts when you save. <Line label="Correct number or contact, if you know it (optional)" value={v.contact_correction} onChange={x => s('contact_correction', x)} /></div>}
          {v.decision === 'No further contact requested' && <div className="bk-note warn">Saving applies Do Not Contact right away: no more texts, emails or automated follow-ups to this family. To turn down just one item, choose “Declined this item” instead.
            <Line label="Anything about the request (optional)" value={v.nfc_reason} onChange={x => s('nfc_reason', x)} /></div>}
          <div className="bk-field"><label>When did this happen? (leave empty if just now)</label><input type="datetime-local" value={I.occurred} onChange={e => I.setOccurred(e.target.value)} /></div>
        </section>
        <section className="bk-card"><h2><span className="step">2</span>What happens next?</h2>
          <Pick label="Next action" req value={v.next_action} onChange={x => s('next_action', x)} opts={opts.next_actions} />{err('next_action')}
          {(need === 'date' || v.decision === 'Requested later contact') && <div className="bk-grid g3">
            <Line label="Agreed date" type="date" min={today()} value={v.agreed_on} onChange={x => s('agreed_on', x)} />
            <Line label="Agreed time (if any)" value={v.agreed_time} onChange={x => s('agreed_time', x)} ph="e.g. after 3 PM" />
            <label className="bk-check"><input type="checkbox" checked={!!v.later_not_agreed} onChange={e => s('later_not_agreed', e.target.checked)} /> No date agreed</label>{err('agreed_on')}</div>}
          {need === 'book' && <p className="bk-note">Use <button className="bk-btn sm" onClick={() => setBooking(true)}>Book appointment</button>. It checks the calendar before booking.</p>}
          {need === 'close' && <><Line label="Why it's closed (required)" value={v.close_reason} onChange={x => s('close_reason', x)} />{err('close_reason')}</>}
          {need === 'guide' && <div className="bk-grid g2">
            <Pick label="How" value={v.guide_method} onChange={x => s('guide_method', x)} opts={['mail', 'email', 'in_person']} />
            <Line label="Recipient" value={v.guide_recipient} onChange={x => s('guide_recipient', x)} />
            {v.guide_method === 'mail' && <Line label="Verified mailing address (street, city, state, ZIP)" value={v.guide_address} onChange={x => s('guide_address', x)} />}
            {v.guide_method === 'email' && <Line label="Email (if different from the one on file)" value={v.guide_email} onChange={x => s('guide_email', x)} />}
            {err('guide_method')}{err('guide_address')}</div>}
          {v.next_action && v.next_action.startsWith('System') && <Line label="What should the system clarify or provide?" value={v.info_to_clarify} onChange={x => s('info_to_clarify', x)} />}
          <label className="bk-check"><input type="checkbox" checked={!!v.more_info_needed} onChange={e => s('more_info_needed', e.target.checked)} /> Something's missing before anyone can answer</label>
          {v.more_info_needed && <><Area label="What's missing or uncertain" value={v.clarification} onChange={x => s('clarification', x)} rows={2} />{err('clarification')}</>}
          <div className="bk-effect" aria-live="polite">{effectOf(v) ? <><b>When you save:</b>{effectOf(v).map(([k, t], i) => <div key={i}><span className={'bk-pill ' + (k === 'now' ? 'err' : k === 'sched' || k === 'sys' ? 'info' : '')}>{EFFECT[k]}</span> {t}</div>)}
            <small className="faint">The system — not you — writes and sends any message.</small></> : <span>Choose a next action to see what saving will do.</span>}</div>
        </section>
        <details className="bk-card bk-sec"><summary>More details (optional)</summary>
          <Chips label="Topics" opts={opts.topics} value={v.topics} onChange={x => s('topics', x)} />
          <div className="bk-grid g2">
            <Line label="Who you spoke with" value={v.contact_person} onChange={x => s('contact_person', x)} />
            <Line label="Relationship" value={v.contact_relationship} onChange={x => s('contact_relationship', x)} ph="e.g. daughter" />
            <Pick label="Preferred channel" value={v.channel} onChange={x => s('channel', x)} opts={opts.channels} /></div>
          <Area label="Questions and concerns" value={v.questions} onChange={x => s('questions', x)} rows={2} />
          <div className="bk-grid g2">
            <Area label="Reason for waiting or declining" value={v.reason_waiting} onChange={x => s('reason_waiting', x)} rows={2} />
            <Area label="What you explained or promised" value={v.promised} onChange={x => s('promised', x)} rows={2} /></div>
          <Area label="Agreed next steps" value={v.agreed_steps} onChange={x => s('agreed_steps', x)} rows={2} />
          <Area label="Anything else" value={v.other} onChange={x => s('other', x)} rows={2} /></details>
        <details className="bk-card bk-sec bk-staff"><summary>Staff-only notes</summary>
          <Area label="Internal notes — never used for family messages" value={v.internal_notes} onChange={x => s('internal_notes', x)} rows={2} /></details>
        <section className="bk-card"><h2>Status</h2><Statuses rec={I.rec} />
          {I.rec.history.length > 0 && <details className="bk-earlier"><summary>Earlier updates ({I.rec.history.length})</summary>{I.rec.history.map(h => <div key={h.id} className="bk-act">
            <b><When iso={h.submitted_at} /> · {h.submitted_by || h.created_by}{h.supersedes_id ? ' · correction' : ''}</b>
            <div>{[h.data.contact_result, h.data.decision, h.data.next_action].filter(Boolean).join(' · ')}</div>
            {h.occurred_at && <small className="faint">Conversation happened <When iso={h.occurred_at} /></small>}
            <small className="faint">{h.system_label}{h.system_detail ? ' · ' + h.system_detail : ''}</small></div>)}</details>}</section>
      </div>
      <aside className={'bk-ws-side' + (side ? ' open' : '')}><section className="bk-card"><h2>Conversation &amp; activity</h2><Timeline leadId={f.lead_id} limit={12} compact /></section></aside>
    </div>
    {booking && <NewAppointment leadId={f.lead_id} onClose={() => { setBooking(false); refresh() }} />}
    {family && <FamilyPanel id={f.lead_id} onClose={() => setFamily(false)} />}
  </Panel>
}

function SecState({ s, dirty }) {
  const t = s === 'failed' ? ['Save failed', 'err'] : dirty ? ['Unsaved changes', 'gold'] : s === 'saved' ? ['Saved', 'ok'] : null
  return t ? <span className={'bk-pill ' + t[1]} style={{ marginLeft: 8, fontSize: 12, verticalAlign: 3 }}>{t[0]}</span> : null
}

// What the server will require (mirrors interactions.missing_for_submit) -> shown next to the field.
function fuProblems(v) {
  const p = {}
  if (!v.contact_result) p.contact_result = 'Pick the contact result.'
  if (!v.decision) p.decision = "Pick the family's response."
  if (!v.next_action) p.next_action = 'Pick what happens next.'
  if (v.decision === 'Requested later contact' && !(v.agreed_on || v.later_not_agreed)) p.agreed_on = 'Add the agreed date, or tick “No date agreed”.'
  if (v.next_action === 'Follow up on agreed date' && !v.agreed_on) p.agreed_on = 'Add the agreed date.'
  if (v.next_action === 'Close task with reason' && !v.close_reason) p.close_reason = 'Say why it is closed.'
  if (v.next_action === 'Queue planning guide/document delivery') {
    if (!v.guide_method) p.guide_method = 'Pick mail, email or in person.'
    else if (v.guide_method === 'mail' && !(v.guide_recipient && v.guide_address)) p.guide_address = 'Add the recipient and the verified address.'
  }
  if (v.more_info_needed && !v.clarification) p.clarification = 'Say what is missing.'
  if (!(v.what_said || v.questions || v.agreed_steps)) p.what_said = 'Write what happened or what they said.'
  if ([v.contact_result, v.decision, v.next_action].some(x => x && x.startsWith('Other')) && !(v.what_said || v.other)) p.what_said = 'Explain “Other”.'
  return p
}

// Before saving: what this choice will actually do.
function effectOf(v, assigned) {
  if (!v.next_action) return null                       // nothing chosen: no badge, no implied action
  const out = []
  if (v.decision === 'No further contact requested') out.push(['now', 'Applies Do Not Contact immediately: no more texts, emails or automated follow-ups to this family.'])
  if (v.contact_result === 'Wrong number') out.push(['now', 'Marks the number on file as wrong right away (no more texts to it).'])
  const na = v.next_action || ''
  if (v.more_info_needed) out.push(['task', 'Creates a clarification task for management. No message until it’s answered.'])
  else if (na === 'Follow up on agreed date') out.push(['sched', 'Schedules a system follow-up for ' + (v.agreed_on ? fmtDate(v.agreed_on) + ' (10 AM CT)' : 'the agreed date') + '. Nothing is sent before then.'])
  else if (na.startsWith('System')) out.push(['sys', 'Asks the system to ' + na.replace('System ', '').toLowerCase() + (v.agreed_on ? ' on ' + fmtDate(v.agreed_on) : ' now') + '. The system checks consent, message hours and Do Not Contact first; it may not send.'])
  else if (na === 'Close task with reason' || na === 'Resolve need') out.push(['doc', 'Closes this follow-up. No message.'])
  else if (na === 'Escalate for staff action') out.push(['task', 'Sends this to management. No message.'])
  else if (na === 'Queue planning guide/document delivery') out.push([v.guide_method === 'email' ? 'sys' : 'doc', v.guide_method === 'mail' ? 'Creates a mailing request (shows Mailed only when management confirms).' : v.guide_method === 'email' ? 'Asks the system to email the guide — only if this family has an email address.' : 'Records the guide as given in person.'])
  else if (na === 'Book/reschedule appointment') out.push(['doc', 'Saves documentation only. Book the visit with Book appointment.'])
  else if (na) out.push(['doc', 'Saves documentation only. No message.'])
  return out
}
const EFFECT = { now: 'Immediate', sched: 'Scheduled', sys: 'System action', task: 'Task', doc: 'Documentation' }

function UrgTag({ u }) {
  if (!u) return <span className="bk-urgtag none">Urgency: not set</span>
  return <span className={'bk-urgtag ' + u}>{{ high: '▲ High', normal: '● Normal', low: '▼ Low' }[u]}</span>
}

// "Urgency: high first": High -> Normal -> Low -> Not set, then the earliest due
// date (no date last), then the follow-up id so the order never shuffles.
const URG_RANK = { high: 0, normal: 1, low: 2 }
export function byUrgencyField(list, urgOf) {
  return [...list].sort((x, y) => {
    const a = URG_RANK[urgOf(x)] ?? 3, b = URG_RANK[urgOf(y)] ?? 3
    if (a !== b) return a - b
    const dx = x.follow_up_on || '9999-99-99', dy = y.follow_up_on || '9999-99-99'
    if (dx !== dy) return dx < dy ? -1 : 1
    return String(x.id) < String(y.id) ? -1 : String(x.id) > String(y.id) ? 1 : 0
  })
}

// ── "What they have and need" + Quote & outcome drawer (owner's approved mockup, Dec 6) ──
//
// Three separate answers per item: does the family have it, was an offer
// made, did it sell. Each item's answers and details save on their own;
// Save review still saves the outcome and the review.

const QSTAT = { not_quoted: ['Not quoted', ''], not_offered: ['No offer made', ''], draft: ['Draft quote', 'gold'],
  pending: ['Quoted · Pending', 'info'], not_sold: ['Quoted · Not sold', 'gold'], sold: ['Sold', 'ok'] }
const qusd = c => c == null ? '' : '$' + (c / 100).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
const amt = c => c == null ? '' : (c / 100).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })

function HaveNeedTable({ apptId, ro, owner, onCount }) {
  const { say } = useBk()
  const [d, , setD] = useData(R + '/appointments/' + encodeURIComponent(apptId) + '/quotes', [apptId])
  const answered = d ? d.items.filter(x => x.has || x.status !== 'not_quoted').length : 0
  useEffect(() => { if (onCount) onCount(answered) }, [answered])          // eslint-disable-line react-hooks/exhaustive-deps
  const [open, setOpen] = useState(null)
  const [busy, setBusy] = useState('')
  const [flash, setFlash] = useState({})                         // item -> 'saved' | 'failed'
  if (!d) return <section className="bk-card"><Skeleton rows={5} /></section>
  const reload = () => api.get(R + '/appointments/' + encodeURIComponent(apptId) + '/quotes').then(setD).catch(() => {})
  const setHas = async (item, has) => {
    setBusy(item)
    try {
      const r = await api.put(R + '/appointments/' + encodeURIComponent(apptId) + '/ownership/' + item, { data: { has, assessment_version: d.assessment_version } })
      setD({ ...d, assessment_version: r.assessment_version, items: d.items.map(x => x.item === item ? { ...x, has: r.has } : x) })
      setFlash(f => ({ ...f, [item]: 'saved' }))
    } catch (e) { say((e.message || 'Not saved') + ' Nothing changed.', true); setFlash(f => ({ ...f, [item]: 'failed' })); reload() }
    setBusy('')
  }
  const cur = open && d.items.find(x => x.item === open)
  return <section className="bk-card bk-havenee"><h2>What they have and need</h2>
    <table className="bk-hn"><thead><tr><th>Item</th><th>Does the family have this?</th><th>Quote</th><th>Details</th></tr></thead>
      <tbody>{d.items.map(it => { const [t, k] = QSTAT[it.status] || QSTAT.not_quoted
        return <tr key={it.item} className={open === it.item ? 'on' : ''}>
          <td className="it">{it.label}</td>
          <td><fieldset className="bk-yn" disabled={ro || busy === it.item}><legend className="sr">Does the family have {it.label}?</legend>
            {[['yes', 'Yes'], ['no', 'No'], ['na', 'N/A']].map(([v, l]) => <label key={v}><input type="radio" name={'has-' + apptId + '-' + it.item}
              checked={it.has === v} onChange={() => setHas(it.item, v)} />{l}</label>)}
            <span className="bk-flash" aria-live="polite">{busy === it.item ? 'Saving…' : flash[it.item] === 'saved' ? '✓ Saved' : flash[it.item] === 'failed' ? 'Not saved' : ''}</span></fieldset></td>
          <td className="qs">{it.status !== 'not_quoted' && <span className={'bk-pill ' + k}>{t}</span>}
            {it.quote?.offered && (it.quote.final_cents ?? it.quote.quoted_cents) != null && <span className="amt">{qusd(it.quote.final_cents ?? it.quote.quoted_cents)}</span>}</td>
          <td><button className={'bk-btn sm' + (open === it.item ? ' pri' : '')} onClick={() => setOpen(it.item)} aria-label={'Details for ' + it.label}>Details<Icon name="chev" /></button></td></tr> })}</tbody></table>
    <p className="faint">Unanswered items stay blank. An answer picked in this table saves right away; changes inside <b>Details</b> save only with <b>Save details</b>. <b>Save review</b> saves the outcome and notes.</p>
    {cur && <QuoteDrawer apptId={apptId} it={cur} ro={ro} owner={owner} version={d.assessment_version}
      onSaved={(x, ver) => setD(dd => ({ ...dd, assessment_version: ver ?? dd.assessment_version, items: dd.items.map(y => y.item === x.item ? { ...x, has: x.has !== undefined ? x.has : y.has } : y) }))}
      onClose={() => setOpen(null)} />}
  </section>
}

function qForm(q) {
  if (!q) return { offered: '', offer_name: '', offer_details: '', quoted_amount: '', quote_date: today(), outcome: '', reason: '', reason_detail: '',
    target_amount: '', follow_up_on: '', assigned_advisor: '', next_step: '', pricing_notes: '', final_amount: '', sale_date: '', contract_ref: '', no_offer_notes: '' }
  return { offered: q.offered === true ? 'yes' : q.offered === false ? 'no' : '', offer_name: q.offer_name || '', offer_details: q.offer_details || '',
    quoted_amount: amt(q.quoted_cents), quote_date: q.quote_date || '', outcome: q.outcome || '', reason: q.reason || '', reason_detail: q.reason_detail || '',
    target_amount: amt(q.target_cents), follow_up_on: q.follow_up_on || '', assigned_advisor: q.assigned_advisor || '', next_step: q.next_step || '',
    pricing_notes: q.pricing_notes || '', final_amount: amt(q.final_cents), sale_date: q.sale_date || '', contract_ref: q.contract_ref || '', no_offer_notes: q.no_offer_notes || '' }
}

function QuoteDrawer({ apptId, it, ro, owner, version, onSaved, onClose }) {
  const { me, go } = useBk()
  const q = it.quote
  const [v, setV] = useState(() => ({ ...qForm(q), has: it.has || '' }))
  const [base, setBase] = useState(q ? q.id : null)
  const [initial, setInitial] = useState(() => JSON.stringify({ ...qForm(q), has: it.has || '' }))
  const [ver, setVer] = useState(version)
  const [errs, setErrs] = useState({})
  const [res, setRes] = useState(null)
  const [busy, setBusy] = useState(false)
  const [peek, setPeek] = useState(null)
  const panel = useRef(null)
  const bodyRef = useRef(null)
  useEffect(() => { if (res && bodyRef.current) bodyRef.current.scrollTop = 0 }, [res])
  const dirty = JSON.stringify(v) !== initial
  useEffect(() => { panel.current?.focus() }, [it.item])
  const tryClose = () => { if (!dirty || window.confirm('Discard the changes in ' + it.label + ' details? Nothing in them is saved.')) onClose() }
  useEffect(() => { const k = e => { if (e.key === 'Escape') tryClose() }; window.addEventListener('keydown', k); return () => window.removeEventListener('keydown', k) })
  const s = (k, x) => { setV(o => ({ ...o, [k]: x })); setErrs(o => ({ ...o, [k]: undefined })) }
  const team = me.team && me.team.length ? me.team : [me.me.name || owner].filter(Boolean)
  const save = async () => {
    if (busy) return
    setBusy(true); setRes(null)
    try {
      const r = await api.put(R + '/appointments/' + encodeURIComponent(apptId) + '/quotes/' + it.item, { data: { ...(({ has, ...rest }) => rest)(v), ...(v.has !== (JSON.parse(initial).has) ? { has: v.has || null } : {}), base_id: base, assessment_version: ver } })
      const nq = r.item.quote
      setBase(nq ? nq.id : null)
      if (r.assessment_version != null) setVer(r.assessment_version)
      const f = { ...qForm(nq), has: r.item.has || '' }; setV(f); setInitial(JSON.stringify(f))
      setErrs(r.fields || {})
      setRes({ ok: r.saved === 'saved' || r.unchanged, lines: r.results || [], sale: r.sale })
      onSaved(r.item, r.assessment_version)
    } catch (e) {
      const fld = e.detail && e.detail.field
      if (fld) setErrs(o => ({ ...o, [fld]: e.message }))
      setRes({ ok: false, lines: [(e.message || 'Not saved.') + ' Your entries are still here.'] })
    }
    setBusy(false)
  }
  const [t, k] = QSTAT[it.status] || QSTAT.not_quoted
  const fld = (key, l, children, wide) => <div className={'bk-field gold' + (wide ? ' wide' : '') + (errs[key] ? ' bad' : '')}>{l && <label htmlFor={'q-' + key}>{l}</label>}{children}
    {errs[key] && <div className="bk-err" role="alert">{errs[key]}</div>}</div>
  const seg = (name, value, opts, l) => <div className="bk-seg2" role="radiogroup" aria-label={l}>{opts.map(([val, txt]) =>
    <button key={val} type="button" role="radio" aria-checked={value === val} className={value === val ? 'on' : ''} disabled={ro} onClick={() => s(name, value === val ? '' : val)}>{txt}</button>)}</div>
  const sold = it.status === 'sold' && q?.sale_id
  return <div className="bk-qd-wrap" onMouseDown={e => { if (e.target === e.currentTarget) tryClose() }}>
    <aside className="bk-qd" role="dialog" aria-modal="false" aria-labelledby="qd-title" tabIndex={-1} ref={panel}>
      <header><div><h2 id="qd-title">{it.label} · Details</h2><small>Quote &amp; outcome</small></div>
        <button className="bk-x" onClick={tryClose} aria-label="Close details"><Icon name="x" /></button></header>
      <div className="bk-qd-body" ref={bodyRef}>
        <div className="bk-qd-top">{q ? <span className="faint">Revision {q.revision}{q.state === 'draft' ? ' (draft)' : ''} · {q.advisor || 'Not recorded'}</span> : <span className="faint">Nothing saved for this item yet</span>}
          <span className={'bk-pill ' + k}>{t}</span></div>
        {res && <div className={'bk-saveres ' + (res.ok ? 'ok' : 'bad')} role="status">{res.lines.map((l, i) => <div key={i}>{l}</div>)}
          {res.sale?.id && <button className="bk-btn sm" onClick={() => go('sales?open=' + res.sale.id)}>Open sale</button>}</div>}
        <div className="bk-qd-q"><span>Does the family have this?</span>
          <fieldset className="bk-yn" disabled={ro}><legend className="sr">Does the family have {it.label}?</legend>{[['yes', 'Yes'], ['no', 'No'], ['na', 'N/A']].map(([val, l]) =>
            <label key={val}><input type="radio" name={'qd-has-' + it.item} checked={v.has === val} onChange={() => s('has', val)} />{l}</label>)}</fieldset></div>
        <p className="faint sm">Separate from whether anything was offered or sold.</p>
        <div className="bk-qd-q"><span>Was an offer made?</span>{seg('offered', v.offered, [['yes', 'Yes'], ['no', 'No']], "Was an offer made")}</div>
        {errs.offered && <div className="bk-err">{errs.offered}</div>}
        {v.offered === 'no' && fld('no_offer_notes', "Why not? (optional)", <textarea id="q-no_offer_notes" rows={2} value={v.no_offer_notes} onChange={e => s('no_offer_notes', e.target.value)} disabled={ro} />)}
        {v.offered === 'yes' && <>
          {fld('offer_name', "What did you offer?", <input id="q-offer_name" value={v.offer_name} onChange={e => s('offer_name', e.target.value)} disabled={ro} placeholder="Product or service" />)}
          {fld('offer_details', "Offer details", <textarea id="q-offer_details" rows={2} value={v.offer_details} onChange={e => s('offer_details', e.target.value)} disabled={ro} placeholder="Quantity, what's included, terms" />)}
          <div className="bk-grid g2">
            {fld('quoted_amount', "Quoted amount", <input id="q-quoted_amount" inputMode="decimal" value={v.quoted_amount} onChange={e => s('quoted_amount', e.target.value)} disabled={ro} placeholder="$0.00" />)}
            {fld('quote_date', "Quote date", <input id="q-quote_date" type="date" value={v.quote_date} onChange={e => s('quote_date', e.target.value)} disabled={ro} />)}</div>
          <div className="bk-qd-q"><span>Did it sell?</span>{seg('outcome', v.outcome, [['yes', 'Yes'], ['no', 'No'], ['pending', 'Pending']], "Did it sell")}</div>
          {errs.outcome && <div className="bk-err">{errs.outcome}</div>}
          {v.outcome === 'no' && <>
            <div className="bk-grid g2">
              {fld('reason', "Why didn't it sell?", <select id="q-reason" value={v.reason} onChange={e => s('reason', e.target.value)} disabled={ro}><option value="">Choose…</option>
                {['Price / budget', 'Timing', 'Talk to family', 'Not interested', 'Purchased elsewhere', 'Other'].map(o => <option key={o}>{o}</option>)}</select>)}
              {fld('target_amount', "Family's target price (optional)", <input id="q-target_amount" inputMode="decimal" value={v.target_amount} onChange={e => s('target_amount', e.target.value)} disabled={ro} placeholder="$0.00" />)}</div>
            {fld('reason_detail', "Additional explanation", <textarea id="q-reason_detail" rows={2} value={v.reason_detail} onChange={e => s('reason_detail', e.target.value)} disabled={ro} />)}</>}
          {v.outcome === 'pending' && fld('next_step', "Next step / notes", <textarea id="q-next_step" rows={2} value={v.next_step} onChange={e => s('next_step', e.target.value)} disabled={ro} />)}
          {(v.outcome === 'no' || v.outcome === 'pending') && <div className="bk-grid g2">
            {fld('follow_up_on', "Follow-up date", <input id="q-follow_up_on" type="date" value={v.follow_up_on} onChange={e => s('follow_up_on', e.target.value)} disabled={ro} />)}
            {fld('assigned_advisor', "Assigned advisor", <select id="q-assigned_advisor" value={v.assigned_advisor || owner || ''} onChange={e => s('assigned_advisor', e.target.value)} disabled={ro || !me.me.manager}>
              {[...new Set([owner, ...team].filter(Boolean))].map(n => <option key={n}>{n}</option>)}</select>)}</div>}
          {v.outcome === 'yes' && <div className="bk-grid g2">
            {fld('final_amount', "Final sale amount", <input id="q-final_amount" inputMode="decimal" value={v.final_amount} onChange={e => s('final_amount', e.target.value)} disabled={ro} placeholder="$0.00" />)}
            {fld('sale_date', "Sale date", <input id="q-sale_date" type="date" value={v.sale_date} onChange={e => s('sale_date', e.target.value)} disabled={ro} />)}
            {fld('contract_ref', "Contract / reference (optional)", <input id="q-contract_ref" value={v.contract_ref} onChange={e => s('contract_ref', e.target.value)} disabled={ro} />)}</div>}
          {fld('pricing_notes', "Pricing notes", <textarea id="q-pricing_notes" rows={2} value={v.pricing_notes} onChange={e => s('pricing_notes', e.target.value)} disabled={ro} />)}</>}
        <section className="bk-qh"><h3>Quote history</h3>
          {it.history.length ? it.history.map(h => <div key={h.id} className="bk-qh-row">
            <button className="bk-qh-btn" onClick={() => setPeek(peek === h.id ? null : h.id)} aria-expanded={peek === h.id}>
              <b>{h.quote_date ? fmtDate(h.quote_date) : 'No date'} · {h.offered ? (h.quoted_cents != null ? qusd(h.quoted_cents) : 'No amount') : 'No offer'} · {h.status_label}</b>
              <span className="faint">{h.offer_name || ''}{h.offer_name ? ' · ' : ''}{h.advisor || 'Not recorded'} · saved {h.created_label}</span></button>
            {peek === h.id && <dl className="bk-qh-d">{[['Offer details', h.offer_details], ['Reason', [h.reason, h.reason_detail].filter(Boolean).join(' — ')],
              ['Family target', qusd(h.target_cents)], ['Final sale', qusd(h.final_cents)], ['Sale date', h.sale_date && fmtDate(h.sale_date)],
              ['Follow-up', h.follow_up_on && fmtDate(h.follow_up_on)], ['Pricing notes', h.pricing_notes], ['Why no offer', h.no_offer_notes]].filter(x => x[1]).map(([a, b]) =>
              <React.Fragment key={a}><dt>{a}</dt><dd>{b}</dd></React.Fragment>)}</dl>}</div>)
            : <p className="faint">No saved quotes yet.</p>}
          <p className="faint sm">Saving a change to a saved quote adds a new entry; earlier offers and prices stay here. A draft is corrected in place.</p></section>
        {sold ? <div className="bk-qd-sale">Sold for {qusd(q.final_cents)} (quoted {qusd(q.quoted_cents)}). <button className="bk-btn sm" onClick={() => go('sales?open=' + q.sale_id)}>Open sale</button></div>
          : <div className="bk-qd-sale faint">Sold? Choose Yes under "Did it sell?" and add the final amount: saving records it in Sales &amp; Revenue.</div>}
      </div>
      <footer><span className="faint sm bk-qd-hint">{dirty ? 'Unsaved changes — saved only when you select Save details.' : 'Changes save when you select Save details.'}</span>
        <button className="bk-btn" onClick={tryClose}>Cancel</button>
        {!ro && <button className="bk-btn pri" onClick={save} disabled={busy}>{busy ? 'Saving…' : 'Save details'}</button>}</footer>
    </aside></div>
}

export function OpenQuotes({ leadId, ro }) {
  const [d, , setD] = useData(leadId ? R + '/families/' + encodeURIComponent(leadId) + '/open-quotes' : null, [leadId])
  const [open, setOpen] = useState(null)
  if (!leadId || !d || !d.items.length) return null
  const cur = open && d.items.find(x => x.appointment_id + x.item === open)
  return <section className="bk-card bk-sec"><h2>Open quotes<small>{d.items.length} not sold yet</small></h2>
    {d.items.map(it => <div key={it.appointment_id + it.item} className="bk-oq">
      <div><b>{it.label}: {it.quote.offer_name}</b> · {qusd(it.quote.quoted_cents)} on {it.quote.quote_date ? fmtDate(it.quote.quote_date) : '?'}
        <div className="sub">{it.status_label}{it.quote.reason ? ' · ' + it.quote.reason : ''}{it.quote.target_cents != null ? ' · family target ' + qusd(it.quote.target_cents) : ''}
          {it.quote.pricing_notes ? ' · ' + it.quote.pricing_notes : ''}{it.history.length > 1 ? ' · ' + it.history.length + ' quotes in history' : ''}</div></div>
      <button className="bk-btn sm" onClick={() => setOpen(it.appointment_id + it.item)}>Details</button></div>)}
    {cur && <QuoteDrawer apptId={cur.appointment_id} it={cur} ro={ro}
      onSaved={x => setD(dd => ({ ...dd, items: dd.items.map(y => y.appointment_id + y.item === open ? { ...x, appointment_id: y.appointment_id } : y) }))}
      onClose={() => setOpen(null)} />}
  </section>
}

// Notes saved before Dec 6 in fields that are no longer on the screen: shown, kept, not edited here.
const OLD_NOTE_FIELDS = [['arrangements_reviewed', 'What you discussed'], ['decision', "Family's decision"], ['reason_waiting', 'Reason for waiting'],
  ['next_action', 'Next action'], ['next_on', 'Follow-up date'], ['attendees', 'Who attended'], ['about_person', 'Whose arrangements'],
  ['coverage_confirmed', 'Coverage confirmed'], ['unresolved_questions', 'Still unknown'], ['needs_discussed', 'Needs discussed'],
  ['questions', 'Their questions'], ['concerns', 'Concerns'], ['recommendations', 'Options explained'], ['promised', 'Promised'],
  ['customer_facts', 'Facts confirmed'], ['internal_notes', 'Staff-only notes']]
function EarlierNotes({ v }) {
  const have = OLD_NOTE_FIELDS.filter(([k]) => v && (Array.isArray(v[k]) ? v[k].length : v[k]))
  if (!have.length) return null
  return <details className="bk-earlier"><summary>Earlier notes on this draft ({have.length}) — kept, not edited here</summary>
    <dl className="bk-kv">{have.map(([k, l]) => <React.Fragment key={k}><dt>{l}</dt><dd>{String(v[k])}</dd></React.Fragment>)}</dl></details>
}

// A family's front-desk visits and the loved ones / locations they asked about.
function FamilyVisits({ leadId }) {
  const [d] = useData(R + '/families/' + encodeURIComponent(leadId) + '/walk-ins', [leadId])
  if (!d || !d.items.length) return null
  return <section className="bk-card"><h2>Front desk visits<small>{d.items.length}</small></h2>
    {d.items.map(x => <div key={x.id} className="bk-visit"><div><b>{x.visited_label}</b> · assisted by {x.assisted_by || 'Not recorded'}
      {x.match_status === 'review' && <span className="bk-pill gold">Match review</span>}</div>
      <ul>{x.loved_ones.map(l => <li key={l.id}>{l.deceased_name || 'Name not given'}{l.relationship ? ' (' + l.relationship.toLowerCase() + ')' : ''}
        {' — '}{[l.garden || 'garden not known', l.section && 'section ' + l.section, l.lot && 'lot ' + l.lot, l.space && 'space ' + l.space].filter(Boolean).join(', ')}</li>)}</ul>
      <div className="sub">Other family spaces here: {WI_LABEL[x.other_spaces] || 'not asked'} · Nearby spaces: {WI_LABEL[x.nearby_interest] || 'not answered'} ·
        Contact: {WI_LABEL[x.permission_status] || 'Not yet asked'}{x.permitted_channels.length ? ' (' + x.permitted_channels.map(c => WI_LABEL[c]).join(', ') + ')' : ''}
        {x.preferred_contact ? ' · prefers ' + WI_LABEL[x.preferred_contact].toLowerCase() : ''}{x.contact_declined ? ' · declined to share contact info' : ''}</div>
      {x.notes && <p className="sub">{x.notes}</p>}</div>)}</section>
}
