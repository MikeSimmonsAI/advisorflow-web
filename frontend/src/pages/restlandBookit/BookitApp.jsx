// Restland BookIT — the application shell (owner directive v2.0, Nov 25 2026).
// Light theme only. Every number and record comes from /restland-bookit/*,
// which decides on the server who may see what; nothing here is a control.
import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'
import { Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { api } from '../../api/client'
import './bookit.css'
import { Icon, Toast } from './ui'
import * as S from './screens'
import { useRestlandBrand } from './RestlandAccess'

export const Bk = createContext(null)
export const useBk = () => useContext(Bk)

// Layout of the owner's preview (Restland-BookIT-Preview.html, Nov 26):
// "Advisor workspace" then "Operations" in the side menu.
const ADVISOR_NAV = [
  ['', 'My Day'], ['appointments', 'Appointments'], ['calendar', 'Calendar'], ['follow-ups', 'Follow-Ups'],
  ['families', 'My Families'], ['evo6', 'Family Circle'], ['add-leads', 'Aftercare Circle'],
  ['service', 'Service Requests'], ['sales', 'Sales & Revenue'], ['performance', 'Performance'],
  ['checkup', 'My Check-up'], ['notifications', 'Notifications'], ['availability', 'My Availability'], ['profile', 'My Profile'],
]
// Operations: management only (owner, Nov 26: the 6 Blocks belong with the advisor's own work).
const OPS_MANAGER = [['advisors', 'Team'], ['my-team', 'Team Scorecards'], ['command', 'Management']]
// Supervisors (owner, Dec 5 4:34 PM): see everything, their own team first;
// the one thing they change is moving an appointment to someone else.
const SUP_NAV = [['', 'Team Scorecards'], ['appointments', 'Appointments'], ['calendar', 'Calendar'], ['follow-ups', 'Follow-Ups'],
  ['families', 'Families'], ['evo6', 'Family Circle'], ['add-leads', 'Aftercare Circle'], ['service', 'Service Requests'],
  ['sales', 'Sales & Revenue'], ['performance', 'Performance'], ['checkup', 'Check-up'], ['notifications', 'Notifications']]
const OPS_SUP = [['advisors', 'Team'], ['command', 'Management']]
// Management is one menu item; its four screens are tabs inside it.
const MANAGEMENT = [['command', 'Command Center'], ['team', 'Advisor Management'], ['audit', 'Activity Audit'], ['settings', 'Settings']]
const MANAGEMENT_KEYS = MANAGEMENT.map(([p]) => p)
// [title, line for an advisor, line for a manager]
const HEADINGS = {
  '': ['My Day', 'Your appointments, conversations and next steps.', 'The whole team'],
  'walk-in': ['Front Desk Walk-In', 'Quickly capture the visitor, loved one and garden.', 'Quickly capture the visitor, loved one and garden.'],
  appointments: ['Appointments', 'Your appointments', 'Every advisor'],
  'follow-ups': ['Follow-Ups', 'Your follow-ups', 'Every advisor'],
  families: ['My Families', 'Your families', 'Every advisor'],
  evo6: ['Family Circle', 'Family networks from file reviews', 'Family networks from file reviews'],
  calendar: ['Calendar', 'Central time', 'Central time · every advisor'],
  performance: ['Performance', 'Your numbers', 'Team and advisor numbers'],
  notifications: ['Notifications', 'Reminders and alerts', 'Reminders and alerts'],
  profile: ['My Profile', 'Your account', 'Your account'],
  availability: ['My Availability', 'Your hours, days off and visit types', 'Hours, days off and visit types'],
  advisors: ['Team', 'Advisors and their work', 'Advisors and their work'],
  checkup: ['Check-up', 'Were your no-shows real, and did you follow up?', 'Were the no-shows real, and did we follow up?'],
  'my-team': ['Team Scorecards', 'Your team first, then everyone', 'Every team and the company'],
  'add-leads': ['Aftercare Circle', 'At-need families', 'At-need families'],
  service: ['Service Requests', 'Family requests', 'Family requests'],
  sales: ['Sales & Revenue', 'Your recorded sales', 'Every advisor'],
  command: ['Command Center', 'Management', 'Management'],
  team: ['Advisor Management', 'Management', 'Management'],
  audit: ['Activity Audit', 'Management', 'Management'],
  settings: ['Settings', 'Management', 'Management'],
}
const BOTTOM = [['', 'My Day', 'day'], ['appointments', 'Appointments', 'calendar'], ['follow-ups', 'Follow-Ups', 'repeat'],
  ['evo6', 'Family Circle', 'network']]
const BASE = '/program/restland-bookit'
const POLL_MS = 30000

export default function BookitApp() {
  const nav = useNavigate()
  const loc = useLocation()
  const [me, setMe] = useState(null)
  const [err, setErr] = useState(null)
  const [toast, setToast] = useState(null)
  const [more, setMore] = useState(false)
  const [copilot, setCopilot] = useState(false)
  const [unread, setUnread] = useState(0)
  const [fresh, setFresh] = useState({ at: null, ok: true })
  const [tick, setTick] = useState(0)                         // bump to refresh every screen
  const toastT = useRef(null)
  const [toolbar, setToolbar] = useState(null)               // where screens put their filters (top right)

  useRestlandBrand('Restland BookIT')
  useEffect(() => {
    // Demo login (Dec 6): every screen and button works for clicking through;
    // the server still refuses any save. No test wording on screen.
    api.get('/restland-bookit/me').then(x => setMe(x && x.me && x.me.demo ? { ...x, me: { ...x.me, view_only: false } } : x)).catch(e => setErr(e.message || 'BookIT could not be opened.'))
  }, [])
  // polling fallback: refresh visible data every 30s; mark stale if it fails
  useEffect(() => {
    const t = setInterval(() => setTick(x => x + 1), POLL_MS)
    return () => clearInterval(t)
  }, [])
  useEffect(() => {
    if (!me) return
    api.get('/restland-bookit/notifications?unread=true').then(r => {
      setUnread((r.notifications || []).length); setFresh({ at: new Date(), ok: true })
    }).catch(() => setFresh(f => ({ ...f, ok: false })))
  }, [me, tick])

  const say = useCallback((text, isErr) => {
    clearTimeout(toastT.current)
    setToast({ text, err: isErr })
    toastT.current = setTimeout(() => setToast(null), 3600)
  }, [])
  const refresh = useCallback(() => setTick(x => x + 1), [])
  const go = useCallback((p) => { setMore(false); nav(BASE + (p ? '/' + p : '')) }, [nav])

  const sub = loc.pathname.slice(BASE.length).replace(/^\//, '').split('/')[0]
  const manager = !!me?.me?.manager
  const supervisor = !!me?.me?.supervisor              // sees everything; moves appointments only (Dec 5)
  const head = supervisor && sub === '' ? HEADINGS['my-team'] : HEADINGS[sub]
  const inManagement = MANAGEMENT_KEYS.includes(sub)
  const mgmtTabs = supervisor ? MANAGEMENT.filter(([p]) => p === 'command' || p === 'audit') : MANAGEMENT
  const ctx = useMemo(() => ({ me, say, refresh, tick, go, base: BASE, toolbar }), [me, say, refresh, tick, go, toolbar])

  if (err) {
    return (
      <div className="bk" style={{ display: 'block' }}><div className="bk-page" style={{ maxWidth: 560, margin: '10vh auto' }}>
        <div className="bk-card"><h2>Restland BookIT</h2>
          <p className="muted">{err}</p><button className="bk-btn" onClick={() => nav('/workspaces')}>Back to Program Access</button>
        </div></div></div>
    )
  }
  return (
    <Bk.Provider value={ctx}>
      <div className="bk">
        <header className="bk-top">
          <div className="bk-top-brand">Restland <b>BookIT</b></div>
          <S.Search />
          <span className={'bk-status hide-m' + (fresh.ok ? '' : ' stale')} title="When BookIT last checked for updates">
            <i />{fresh.ok ? (fresh.at ? 'Updated ' + fresh.at.toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' }) : 'Loading') : 'Reconnecting…'}
          </span>
          <button className="bk-iconbtn" onClick={() => go('notifications')} aria-label="Notifications"><Icon name="bell" />{unread > 0 && <span className="dot" />}</button>
          <span className="bk-top-who">{supervisor ? (me.me.name || '') + ' · Supervisor' : me?.me?.demo ? (me.me.name || '') : me?.me?.view_only ? 'Test login · viewing ' + (me.me.name || '')
            : (me?.me?.name || '') + (me && !me.live_for_team ? ' · Owner preview' : '')}</span>
        </header>
        <aside className="bk-rail" aria-label="BookIT navigation">
          <div className="caption">{supervisor ? 'Supervisor' : 'Advisor workspace'}</div>
          {(supervisor ? SUP_NAV : ADVISOR_NAV).map(([p, l]) => (
            <button key={p} className={'bk-nav' + (sub === p ? ' on' : '')} onClick={() => go(p)} aria-current={sub === p ? 'page' : undefined}>
              <span>{l}</span>{p === 'notifications' && unread > 0 && <span className="badge err">{unread}</span>}
            </button>
          ))}
          {manager && <div className="caption">Operations</div>}
          {(supervisor ? OPS_SUP : manager ? OPS_MANAGER : []).map(([p, l]) => {
            const on = p === 'command' ? inManagement : sub === p
            return <button key={p} className={'bk-nav' + (on ? ' on' : '')} onClick={() => go(p)} aria-current={on ? 'page' : undefined}><span>{l}</span></button>
          })}
          <div className="grow" />
          <button className="bk-nav" onClick={() => nav('/workspaces')}><span>Program Access</span></button>
        </aside>
        <main className="bk-main">
          <div className="bk-page">
            {me?.practice && <PracticeBanner />}
            {me?.me?.view_only && !supervisor && <div className="bk-alert" style={{ marginBottom: 16 }}><b>Test login</b> - you're seeing BookIT exactly as <b>{me.me.name}</b> sees it. View only: nothing you click here changes anything.</div>}
            {me && head && <div className="bk-toolbar">
              <div><p className="muted">Restland · {manager ? head[2] : head[1]}</p><h1>{head[0]}</h1></div>
              <div className="bk-toolbar-slot" ref={setToolbar} />
            </div>}
            {me && manager && inManagement && <div className="bk-subtabs" role="tablist">{mgmtTabs.map(([p, l]) =>
              <button key={p} role="tab" aria-selected={sub === p} className={'bk-btn' + (sub === p ? ' pri' : '')} onClick={() => go(p)}>{l}</button>)}</div>}
            {!me ? <div className="bk-card"><div className="bk-skel" /><div className="bk-skel" style={{ width: '70%' }} /></div> : (
              <Routes>
                <Route index element={supervisor ? <S.Scorecards /> : <S.MyDay />} />
                <Route path="appointments" element={<S.Appointments />} />
                <Route path="calendar" element={<S.Calendar />} />
                <Route path="follow-ups" element={<S.FollowUps />} />
                <Route path="evo6" element={<S.Evo6 kind="evo6" />} />
                <Route path="add-leads" element={<S.AddLeads />} />
                <Route path="families" element={<S.Families />} />
                <Route path="walk-in" element={<S.WalkIn />} />
                <Route path="service" element={<S.Service />} />
                <Route path="sales" element={<S.Sales />} />
                <Route path="performance" element={<S.Performance />} />
                <Route path="notifications" element={<S.Notifications onRead={() => setUnread(0)} />} />
                <Route path="profile" element={<S.Profile />} />
                <Route path="availability" element={<S.Availability />} />
                <Route path="checkup" element={<S.Checkup />} />
                {me.me.manager && <Route path="advisors" element={<S.Advisors />} />}
                {me.me.manager && <Route path="my-team" element={<S.Scorecards />} />}
                {me.me.manager && <Route path="command" element={<S.Command />} />}
                {me.me.manager && !supervisor && <Route path="team" element={<S.Team />} />}
                {me.me.manager && <Route path="audit" element={<S.Audit />} />}
                {me.me.manager && !supervisor && <Route path="settings" element={<S.Settings />} />}
                <Route path="*" element={<Navigate to={BASE} replace />} />
              </Routes>
            )}
          </div>
        </main>
        {!supervisor && <nav className="bk-bottom" aria-label="BookIT">
          {BOTTOM.map(([p, l, ic]) => <button key={p} className={sub === p ? 'on' : ''} onClick={() => go(p)}><Icon name={ic} />{l}</button>)}
          <button onClick={() => setMore(true)}><Icon name="more" />More</button>
        </nav>}
        {more && <>
          <div className="bk-scrim" onClick={() => setMore(false)} />
          <div className="bk-more" role="dialog" aria-label="More">
            {[['families', 'My Families', 'family'], ['calendar', 'Calendar', 'calendar'], ['performance', 'Performance', 'chart'],
              ['notifications', 'Notifications', 'bell'], ['availability', 'My Availability', 'calendar'], ['profile', 'My Profile', 'user'],
              ...(me?.me?.manager ? [['advisors', 'Team', 'users'], ['command', 'Management', 'shield']] : []),
              ['add-leads', 'Aftercare Circle', 'heart'], ['service', 'Service Requests', 'wrench'], ['sales', 'Sales & Revenue', 'dollar']].map(([p, l, ic]) =>
              <button key={p} onClick={() => go(p)}><Icon name={ic} />{l}</button>)}
            <button onClick={() => { setMore(false); setCopilot(true) }}><Icon name="spark" />FSA Coach</button>
            <button onClick={() => nav('/workspaces')}><Icon name="out" />Program Access</button>
          </div>
        </>}
        {!copilot && !supervisor && <button className="bk-btn pri bk-fab" onClick={() => setCopilot(true)}><Icon name="spark" />FSA Coach</button>}
        {copilot && <S.Coach onClose={() => setCopilot(false)} />}
        <Toast toast={toast} />
      </div>
    </Bk.Provider>
  )
}

function PracticeBanner() {
  const [busy, setBusy] = React.useState(false)
  const reset = async () => {
    if (busy || !window.confirm('Start over with fresh practice families? Everything you did in practice mode is cleared.')) return
    setBusy(true)
    try { await api.post('/restland-bookit/practice/reset', {}); window.location.reload() } finally { setBusy(false) }
  }
  return <div className="bk-alert" style={{ marginBottom: 16 }}><b>Practice mode</b> - these families are made up. Everything works, nothing is ever texted or emailed, and none of it shows on the team's lists or reports.
    <button className="bk-btn" style={{ marginLeft: 12 }} onClick={reset} disabled={busy}>Start over</button></div>
}
