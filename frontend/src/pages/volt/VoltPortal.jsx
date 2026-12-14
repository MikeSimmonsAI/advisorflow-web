import { VOLT_SUPPORT_EMAIL } from '../../utils/voltDomain'
/* VOLT MARKETING - public applicant portal and rep dashboard (#535).
 *
 * /volt                      open opportunities, Register & Apply, Sign In
 * /volt?project=aca         goes to that project's application (an old ?ref= is ignored:
 *                            referrals are not launching, nothing is attributed)
 * /volt/apply/:projectKey    register (or start a profile / a second project)
 * /volt/sign-in              applicant sign-in
 * /volt/me                   My Application (?application=<id> selects one)
 * /volt/me/profile           My Information
 * /volt/me/support           Support
 * /volt/me/applications/:id  one project application: draft, documents, submit
 *
 * Public navigation carries applicant actions only. Staff reach VOLT
 * Operations through Program Access, never through a link here. Every rule
 * (closed projects, one application per project, access) is enforced
 * on the server; this screen only makes the right action the easy one.
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, Navigate, Route, Routes, useLocation, useNavigate, useParams } from 'react-router-dom'
import { setVoltToken, useVoltTitle, volt, voltToken } from './voltApi'
import ApplicationSteps, { DocRow } from './VoltApplication'
import { ApplyDialog, TalentDialog } from './VoltDialogs'
import { V10Fiber, V10FiveG, V10Frame, V10Home, V10Team } from './V10Site'
import MyApplication, { SupportPage } from './VoltMyApplication'
import './volt.css'

// Referrals are not launching (2026-11-06): any saved invite from an older
// visit is dropped, and an old ?ref= link is an ordinary visit.
try { sessionStorage.removeItem('af_volt_invite') } catch { /* private window */ }

export function Bolt() { return <span className="v-bolt" aria-hidden="true" /> }

export function Wordmark({ to = '/volt' }) {
  return (
    <Link className="v-brand" to={to} aria-label="VOLT Marketing home">
      <Bolt /><span className="v-word">VOLT</span> <span className="v-word-sub">Marketing</span>
    </Link>
  )
}

function Shell({ children, signedIn, onSignOut, onApply, showApply, onTalent }) {
  const { pathname } = useLocation()
  const fullWidth = /^\/volt(\/projects\/(fiber|aca))?\/?$/.test(pathname)
  return (
    <div className={`volt volt--glass${showApply ? ' volt--applybar' : ''}`}>
      <header className="v-head v-head--sticky">
        <div className="v-wrap">
          <Wordmark />
          <nav aria-label="Applicant">
            {showApply && <Link className="v-navlink" to="/volt#projects">Opportunities</Link>}
            {showApply && <Link className="v-navlink" to="/volt#why">Why VOLT</Link>}
            {signedIn ? (
              <>
                <Link className="v-btn v-btn--ghost v-btn--sm" to="/volt/me">My Application</Link>
                <button type="button" className="v-btn v-btn--ghost v-btn--sm" onClick={onSignOut}>Sign out</button>
              </>
            ) : (
              <Link className="v-btn v-btn--ghost v-btn--sm" to="/volt/sign-in">Sign In</Link>
            )}
            {showApply && <button type="button" className="v-btn v-btn--red v-btn--sm v-apply-head" onClick={onApply} data-apply="header">Apply Now</button>}
            <details className="v-menu">
              <summary aria-label="Menu">Menu</summary>
              <div className="v-menu-panel" onClick={(e) => e.currentTarget.parentElement.removeAttribute('open')}>
                <Link to="/volt#projects">Opportunities</Link>
                <Link to="/volt#why">Why VOLT</Link>
                {signedIn ? <Link to="/volt/me">My Application</Link> : <Link to="/volt/sign-in">Sign In</Link>}
              </div>
            </details>
          </nav>
        </div>
      </header>
      <main className={`v-wrap${fullWidth ? ' v-wrap--fiber' : ''}`} style={{ flex: 1 }}>{children}</main>
      <footer className="v-foot">
        <div className="v-wrap"><span>VOLT Marketing · Vision · Ownership · Leadership · Tenacity<br /><span className="v-foot-note">Photos on this site are illustrative.</span></span>
          <span>{onTalent && <button type="button" className="v-btn v-btn--link v-foot-link" onClick={onTalent}>Get Future Opportunities</button>} Need help? <a href={`mailto:${VOLT_SUPPORT_EMAIL}`}>{VOLT_SUPPORT_EMAIL}</a></span></div>
      </footer>
      {showApply && (
        <div className="v-applybar" role="region" aria-label="Apply">
          <button type="button" className="v-btn v-btn--red" onClick={onApply} data-apply="bar">Apply Now</button>
        </div>
      )}
    </div>
  )
}

function Loading({ label = 'Loading' }) {
  return <div className="v-center" role="status" aria-live="polite"><p className="v-mono">{label}…</p></div>
}

function Alert({ kind = 'err', children }) {
  if (!children) return null
  return <div className={`v-alert v-alert--${kind}`} role={kind === 'err' ? 'alert' : 'status'}>{children}</div>
}

function ProjectPage({ portal, onTalent }) {
  const { projectKey } = useParams()
  // V10 opportunity pages. ACA is not part of public recruiting any more
  // (records and backend remain); its old page link goes home.
  if (projectKey === '5g') return <V10FiveG onTalent={onTalent} />
  const fiberOpen = portal.open_projects.some((x) => x.key === 'fiber')
  if (projectKey === 'team-shocks') return <V10Team open={fiberOpen} />
  if (projectKey === 'fiber') return <V10Fiber open={fiberOpen} />
  const p = portal.open_projects.find((x) => x.key === projectKey)
  if (!p) return <Navigate to="/volt" replace />
  return (
    <div className="v-page" style={{ maxWidth: 720 }}>
      <Link to="/volt" className="v-btn v-btn--line v-btn--sm">← All opportunities</Link>
      <h1 style={{ fontSize: 'clamp(32px,5vw,48px)', letterSpacing: '-.05em', margin: '10px 0' }}>{p.name}</h1>
      <p style={{ fontSize: 18 }}>{p.summary}.</p>
      <Link className="v-btn v-btn--red v-btn--lg" to={`/volt/apply/${p.key}`} style={{ marginTop: 18 }} data-apply="project">Apply Now</Link>
    </div>
  )
}

// ── Apply (register / start profile / second project) ───────────────────────
function ProfileFields({ v, set, errs, withEmail, withPassword }) {
  const f = (name, label, props = {}) => (
    <label htmlFor={`v-${name}`}>{label}
      <input id={`v-${name}`} name={name} value={v[name] || ''} aria-invalid={errs[name] ? 'true' : undefined}
             aria-describedby={errs[name] ? `v-${name}-e` : undefined} onChange={(e) => set({ ...v, [name]: e.target.value })} {...props} />
      {errs[name] && <span className="v-ferr" id={`v-${name}-e`}>{errs[name]}</span>}
    </label>
  )
  return (
    <>
      <div className="v-split">
        {f('first_name', 'First Name', { autoComplete: 'given-name', maxLength: 70, required: true })}
        {f('last_name', 'Last Name', { autoComplete: 'family-name', maxLength: 70, required: true })}
      </div>
      {withEmail && f('email', 'Email', { type: 'email', autoComplete: 'email', inputMode: 'email', required: true })}
      <div className="v-split">
        {f('phone', 'Phone Number', { type: 'tel', autoComplete: 'tel', inputMode: 'tel', placeholder: '(555) 010-0100', maxLength: 24, required: true })}
        {f('date_of_birth', 'Date of Birth', { type: 'date', autoComplete: 'bday', max: new Date().toLocaleDateString('sv-SE'), required: true })}
      </div>
      {withPassword && f('password', 'Create a password', { type: 'password', autoComplete: 'new-password', minLength: 8, required: true })}
    </>
  )
}

function Apply({ portal, me, reload }) {
  const { projectKey } = useParams()
  const navigate = useNavigate()
  const project = [...portal.open_projects, ...portal.past_projects].find((p) => p.key === projectKey)
  const signedIn = !!voltToken()
  const existing = me?.applications?.find((a) => a.project?.key === projectKey)
  const [v, setV] = useState({})
  const [errs, setErrs] = useState({})
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const [exists, setExists] = useState(false)
  const isFiber = projectKey === 'fiber'
  const afterSignup = (id) => `/volt/me/applications/${id}`
  const handoff = useRef(false)
  const [handoffErr, setHandoffErr] = useState('')

  // Fiber D2D: VOLT is account registration only. Record the click on the
  // server, then leave for Fiber Sales. No VOLT application or draft wizard.
  const goFiber = useCallback(async () => {
    setHandoffErr('')
    try {
      const r = await volt.fiberSalesClick()
      window.location.assign(r.url)
    } catch (x) { handoff.current = false; setHandoffErr(x.message || 'Could not open Fiber Sales. Please try again.') }
  }, [])
  const fiberReady = isFiber && !!project?.recruiting && signedIn && !!me?.has_profile
  useEffect(() => {
    if (fiberReady && !handoff.current) { handoff.current = true; goFiber() }
  }, [fiberReady, goFiber])
  useEffect(() => { if (existing && !isFiber) navigate(afterSignup(existing.id), { replace: true }) }, [existing, isFiber, navigate]) // eslint-disable-line react-hooks/exhaustive-deps
  if (!project) return <div className="v-page"><Alert>That project was not found. <Link to="/volt">See open projects</Link></Alert></div>
  if (!project.recruiting) {
    return (
      <div className="v-page"><div className="v-panel"><span className="v-mono">Past project</span><h2>{project.name}</h2>
        <p style={{ margin: '10px 0' }}><span className="v-tag v-tag--black">Recruiting closed</span></p>
        <p>This project is no longer accepting applications.</p><Link className="v-btn v-btn--red" to="/volt" style={{ marginTop: 12 }}>See open projects</Link></div></div>
    )
  }
  if (existing && !isFiber) return <Loading />
  const hasProfile = !!me?.has_profile
  if (fiberReady) {
    if (!handoffErr) return <Loading label="Signing you in" />
    return (
      <div className="v-page" style={{ maxWidth: 640 }} data-fiber-handoff>
        <Alert>{handoffErr}</Alert>
        <button type="button" className="v-btn v-btn--red" onClick={() => { handoff.current = true; goFiber() }}>Try again</button>
      </div>
    )
  }

  async function submit(e) {
    e.preventDefault()
    setErr(''); setErrs({}); setExists(false)
    setBusy(true)
    try {
      let appId
      if (isFiber) {
        if (signedIn) await volt.createProfile({ ...v, project_key: projectKey })
        else { const r = await volt.register({ ...v, project_key: projectKey }); setVoltToken(r.access_token) }
        await reload()                            // profile now exists: the effect hands off to Fiber Sales
        return
      } else if (hasProfile) {
        const a = await volt.startApplication({ project_key: projectKey })
        appId = a.id
      } else if (signedIn) {
        const r = await volt.createProfile({ ...v, project_key: projectKey })
        appId = r.application_id
      } else {
        const r = await volt.register({ ...v, project_key: projectKey })
        setVoltToken(r.access_token)
        appId = r.application_id
      }
      await reload()
      navigate(afterSignup(appId))
    } catch (x) {
      if (x.detail?.code === 'account_exists') setExists(true)
      setErrs(x.detail?.fields || {})
      setErr(x.message)
    } finally { setBusy(false) }
  }
  return (
    <div className="v-page" style={{ maxWidth: 640 }}>
      <span className="v-mono">{project.short_name}</span>
      <h2 style={{ fontSize: 30, letterSpacing: '-.04em', margin: '4px 0 6px' }}>{isFiber ? 'Create your VOLT account' : hasProfile ? 'Apply to ' + project.name : 'Register & Apply'}</h2>
      {hasProfile
        ? <p className="v-muted">You will use your existing VOLT profile.</p>
        : <p className="v-muted">One profile for every VOLT opportunity. Each application gets its own reference.</p>}
      <form className="v-form v-panel" onSubmit={submit} noValidate style={{ marginTop: 14 }}>
        {!hasProfile && <ProfileFields v={v} set={setV} errs={errs} withEmail={!signedIn} withPassword={!signedIn} />}
        {exists ? (
          <Alert>This email already has an account. <Link to={`/volt/sign-in?next=/volt/apply/${projectKey}`}>Sign in to continue</Link> or <Link to="/forgot-password?next=/volt/sign-in">reset your password</Link>.</Alert>
        ) : <Alert>{err && !Object.keys(errs).length ? err : (Object.keys(errs).length ? 'Please fix the highlighted fields.' : '')}</Alert>}
        <button className="v-btn v-btn--red" type="submit" disabled={busy}>{busy ? 'Saving…' : isFiber ? (signedIn ? 'Create profile & continue to Fiber Sales →' : 'Create account & continue to Fiber Sales →') : hasProfile ? 'Start application →' : signedIn ? 'Create profile & start →' : 'Create account & start →'}</button>
        {!signedIn && <p className="v-small">Already registered? <Link to={`/volt/sign-in?next=/volt/apply/${projectKey}`}>Sign in</Link></p>}
      </form>
    </div>
  )
}

// ── Sign in ─────────────────────────────────────────────────────────────────
function SignIn({ reload }) {
  const navigate = useNavigate()
  const loc = useLocation()
  const next = new URLSearchParams(loc.search).get('next')
  const [v, setV] = useState({ email: '', password: '' })
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  async function go(e) {
    e.preventDefault(); setErr(''); setBusy(true)
    try {
      const r = await volt.login(v)
      setVoltToken(r.access_token)
      await reload()
      const safeNext = next && next.startsWith('/volt/') ? next : null
      if (safeNext) navigate(safeNext)
      else navigate(r.has_profile ? '/volt/me' : '/volt#projects')
    } catch (x) { setErr(x.message) } finally { setBusy(false) }
  }
  return (
    <div className="v-page" style={{ maxWidth: 460 }}>
      <h2 style={{ fontSize: 30, letterSpacing: '-.04em', marginBottom: 12 }}>Sign In</h2>
      <form className="v-form v-panel" onSubmit={go}>
        <label htmlFor="v-si-email">Email<input id="v-si-email" type="email" autoComplete="email" required value={v.email} onChange={(e) => setV({ ...v, email: e.target.value })} /></label>
        <label htmlFor="v-si-pass">Password<input id="v-si-pass" type="password" autoComplete="current-password" required value={v.password} onChange={(e) => setV({ ...v, password: e.target.value })} /></label>
        <Alert>{err}</Alert>
        <button className="v-btn v-btn--red" type="submit" disabled={busy}>{busy ? 'Signing in…' : 'Sign In →'}</button>
        <p className="v-small"><Link to="/forgot-password?next=/volt/sign-in">Forgot your password?</Link> · New here? <Link to="/volt#projects">Register & Apply</Link></p>
      </form>
    </div>
  )
}

function ProfilePage({ me, reload }) {
  const [v, setV] = useState(() => ({ first_name: me?.profile?.first_name, last_name: me?.profile?.last_name, phone: me?.profile?.phone, date_of_birth: me?.profile?.date_of_birth }))
  const [errs, setErrs] = useState({})
  const [msg, setMsg] = useState('')
  if (!me?.has_profile) return <Navigate to="/volt" replace />
  async function save(e) {
    e.preventDefault(); setErrs({}); setMsg('')
    try { await volt.updateProfile(v); await reload(); setMsg('Profile saved.') } catch (x) { setErrs(x.detail?.fields || {}); setMsg(x.message) }
  }
  return (
    <div className="v-page" style={{ maxWidth: 640 }}>
      <Link to="/volt/me" className="v-btn v-btn--line v-btn--sm">← My Application</Link>
      <h2 style={{ fontSize: 30, letterSpacing: '-.04em', margin: '14px 0 4px' }}>My information</h2>
      <p className="v-muted">{me.profile.email}</p>
      <form className="v-form v-panel" onSubmit={save} noValidate style={{ marginTop: 12 }}>
        <ProfileFields v={v} set={setV} errs={errs} />
        <Alert kind={Object.keys(errs).length ? 'err' : 'ok'}>{msg}</Alert>
        <button className="v-btn v-btn--red" type="submit">Save profile</button>
      </form>
      <section className="v-panel">
        <h3>Profile documents</h3>
        {me.profile_documents.length === 0 ? <p className="v-muted">No profile documents requested.</p>
          : me.profile_documents.map((d) => <DocRow key={d.key} d={d} applicationId={null} editable onDone={reload} />)}
      </section>
    </div>
  )
}

// ACA is removed from active public recruiting (DEV-16). Nothing is deleted:
// existing ACA applications and the server side stay as they are.
const HIDDEN_PUBLIC = ['aca']
function publicPortal(d) {
  if (!d) return d
  const keep = (list) => (list || []).filter((x) => !HIDDEN_PUBLIC.includes(x.key))
  return { ...d, open_projects: keep(d.open_projects), past_projects: keep(d.past_projects) }
}

// ── Root ────────────────────────────────────────────────────────────────────
const AUTO_TALENT_MS = 10000
let autoTalentDone = false   // module scope: once per page load
export default function VoltPortal() {
  const [portal, setPortal] = useState(null)
  const [me, setMe] = useState(null)
  const [err, setErr] = useState('')
  const [ready, setReady] = useState(false)
  const navigate = useNavigate()
  const loc = useLocation()

  const reload = useCallback(async () => {
    if (!voltToken()) { setMe(null); return null }
    try { const m = await volt.me(); setMe(m); return m } catch (x) { if (x.status === 401 || x.status === 403) { setVoltToken(null); setMe(null) } return null }
  }, [])
  useEffect(() => {
    Promise.all([volt.portal().then((d) => setPortal(publicPortal(d))), reload()]).catch((x) => setErr(x.message)).finally(() => setReady(true))
  }, [reload])
  useVoltTitle()
  // Returning reps land in their dashboard.
  useEffect(() => {
    if (ready && me?.has_profile && loc.pathname === '/volt' && !loc.search) navigate('/volt/me', { replace: true })
  }, [ready]) // eslint-disable-line react-hooks/exhaustive-deps

  async function signOut() {
    await volt.logout()
    setVoltToken(null); setMe(null); navigate('/volt')
  }
  // Apply Now / Get Future Opportunities. The persistent Apply action lives on
  // the public and dashboard screens only - never over an application's own
  // Back / Next / Submit controls, sign-in or registration.
  const [dialog, setDialog] = useState(null)
  const path = loc.pathname.replace(/\/+$/, '') || '/volt'
  const projectMatch = path.match(/^\/volt\/projects\/([^/]+)$/)
  function openApply() {
    const key = projectMatch && portal?.open_projects.some((x) => x.key === projectMatch[1]) ? projectMatch[1] : null
    if (key) { navigate(`/volt/apply/${key}`); return }        // on a project page: that application
    setDialog('apply')
  }
  const [talentSource, setTalentSource] = useState('portal')
  function openTalent(source = 'portal') {
    autoTalentDone = true                       // a manual open counts as shown
    setTalentSource(typeof source === 'string' ? source : 'portal')
    setDialog('talent')
  }
  // Get Future Opportunities opens on its own ~10 s after the homepage is
  // entered, once per page load. It waits while another dialog is open and is
  // never shown anywhere but the homepage (so never during an application).
  const [autoDue, setAutoDue] = useState(false)
  useEffect(() => {
    if (!ready || !portal || path !== '/volt' || autoTalentDone) return undefined
    const t = setTimeout(() => setAutoDue(true), AUTO_TALENT_MS)
    return () => clearTimeout(t)
  }, [ready, portal, path])
  useEffect(() => {
    if (!autoDue) return
    if (path !== '/volt' || autoTalentDone) { setAutoDue(false); return }
    if (dialog) return                          // deferred until that dialog closes
    setAutoDue(false)
    openTalent('auto_popup')
  }, [autoDue, dialog, path]) // eslint-disable-line react-hooks/exhaustive-deps
  const signedIn = !!me
  if (!ready) return <Shell><Loading /></Shell>
  if (!portal) return <Shell><div className="v-page"><Alert>{err || 'The recruiting portal is unavailable right now.'}</Alert></div></Shell>
  const isV10 = path === '/volt' || /^\/volt\/projects\/(fiber|5g|team-shocks)$/.test(path)
  const Wrapper = isV10 ? V10Frame : Shell
  const needAuth = (el) => (voltToken() ? el : <Navigate to={`/volt/sign-in?next=${encodeURIComponent(loc.pathname)}`} replace />)
  return (
    <Wrapper signedIn={signedIn} onSignOut={signOut} showApply={false} onApply={openApply} onTalent={openTalent}>
      <Routes>
        <Route index element={<V10Home signedIn={signedIn} />} />
        <Route path="projects/:projectKey" element={<ProjectPage portal={portal} onTalent={openTalent} />} />
        <Route path="apply/:projectKey" element={<Apply portal={portal} me={me} reload={reload} />} />
        <Route path="sign-in" element={<SignIn reload={reload} />} />
        <Route path="me" element={needAuth(<MyApplication me={me} reload={reload} portal={portal} />)} />
        <Route path="me/profile" element={needAuth(<ProfilePage me={me} reload={reload} />)} />
        <Route path="me/support" element={needAuth(<SupportPage me={me} />)} />
        <Route path="me/applications/:id" element={needAuth(<ApplicationSteps reload={reload} />)} />
        <Route path="*" element={<Navigate to="/volt" replace />} />
      </Routes>
      {dialog === 'apply' && (
        <ApplyDialog projects={portal.open_projects} onClose={() => setDialog(null)} onTalent={() => openTalent()}
                     onPick={(k) => { setDialog(null); navigate(`/volt/apply/${k}`) }} />
      )}
      {dialog === 'talent' && (
        <TalentDialog projects={portal.open_projects} source={talentSource}
                      onClose={() => setDialog(null)}
                      onBrowse={() => setDialog('apply')} />
      )}
    </Wrapper>
  )
}
