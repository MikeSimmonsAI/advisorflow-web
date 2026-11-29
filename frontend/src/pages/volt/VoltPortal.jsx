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
import FiberOverview from './FiberOverview'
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

function Home({ portal, signedIn, onApply, onTalent }) {
  const loc = useLocation()
  const navigate = useNavigate()
  useEffect(() => {
    // Header "Opportunities" / "Why VOLT" and hero "Explore Opportunities".
    const id = (loc.hash || '').slice(1)
    if (id) setTimeout(() => document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 30)
  }, [loc.hash])
  useEffect(() => {
    // An old project link lands on that project's ordinary application.
    const q = new URLSearchParams(loc.search)
    const p = q.get('project')
    if (p && portal.open_projects.some((x) => x.key === p)) navigate(`/volt/apply/${p}`, { replace: true })
  }, []) // eslint-disable-line react-hooks/exhaustive-deps
  const projects = orderedProjects(portal.open_projects)
  return (
    <div className="v5" data-v5="home">
      <section className="v5-hero" aria-labelledby="v-home-title">
        <div className="v5-wrap v5-hero-grid">
          <div>
            <span className="v5-announce">Real opportunities. Real growth.</span>
            <h1 id="v-home-title" className="v5-title">Your next move <em>starts here.</em></h1>
            <p className="v5-lede">Explore people-first opportunities with VOLT Marketing. Find the right fit, understand what the work involves, and take your next step with confidence.</p>
            <div className="v5-actions">
              <Link className="v5-btn v5-btn--primary" to="/volt#projects" data-explore-all>Explore Opportunities ↗</Link>
              <Link className="v5-btn v5-btn--outline" to="/volt#why">Why VOLT ↓</Link>
            </div>
            <ul className="v5-trust"><li>Clear next steps</li><li>People-focused work</li><li>Room to grow</li></ul>
            <p className="v5-signin">
              {signedIn ? <Link to="/volt/me">Go to My Application →</Link> : <>Already applied? <Link to="/volt/sign-in">Sign In</Link> to resume.</>}
            </p>
          </div>
          <div className="v5-stage" role="img" aria-label="Layered translucent VOLT design: Explore your path. Discover. Connect. Grow.">
            <span className="v5-stage-lines" aria-hidden="true" />
            <div className="v5-stage-a" aria-hidden="true"><b>EXPLORE YOUR PATH</b><h3>Work that moves<br />you forward.</h3><p>Two different opportunities.<br />One place to start.</p></div>
            <div className="v5-stage-b" aria-hidden="true"><strong>Discover. Connect. Grow.</strong><p>See what fits you. We’ll show you how to take the next step.</p></div>
          </div>
        </div>
      </section>

      <section className="v5-section v5-soft" id="projects" aria-labelledby="v5-opps-title">
        <div className="v5-wrap">
          <div className="v5-top">
            <div><span className="v5-eyebrow">Choose your opportunity</span><h2 id="v5-opps-title" className="v5-h2">Find work that <span className="v5-red">fits you.</span></h2></div>
            <p className="v5-desc">Two different paths, each with a clear overview so you can decide before applying.</p>
          </div>
          <div className="v5-tiles">
            {projects.map((p) => (
              <article className={`v5-tile v5-tile--${p.key}`} key={p.key} data-project={p.key}>
                <span className="v5-tag">{p.key === 'fiber' ? 'Fiber D2D Sales' : p.key === 'aca' ? 'ACA Healthcare Outreach' : p.name}</span>
                <h3>{TILE[p.key]?.h || p.name}</h3>
                <p>{TILE[p.key]?.t || p.summary}</p>
                <div className="v5-tile-actions">
                  <Link className={`v5-btn ${p.key === 'aca' ? 'v5-btn--black' : 'v5-btn--primary'}`} to={`/volt/projects/${p.key}`} data-explore={p.key}>{TILE[p.key]?.cta || 'Explore'} ↗</Link>
                  <Link className="v5-link" to={`/volt/apply/${p.key}`} data-apply-card={p.key}>{signedIn ? 'Apply / resume' : 'Apply Now'}</Link>
                </div>
              </article>
            ))}
          </div>
        </div>
      </section>

      <section className="v5-section" id="why" data-why-volt aria-labelledby="v5-why-title">
        <div className="v5-wrap">
          <div className="v5-top">
            <div><span className="v5-eyebrow">The VOLT difference</span><h2 id="v5-why-title" className="v5-h2">The right opportunity.<br /><span className="v5-red">A clearer path.</span></h2></div>
            <p className="v5-desc">Straightforward information and a simple path forward, without making you guess what comes next.</p>
          </div>
          <ol className="v5-features">
            {WHY_VOLT.map(([n, label, t, d]) => (
              <li className="v5-feature" key={n}><span className="v5-num">{n} / {label}</span><h3>{t}</h3><p>{d}</p></li>
            ))}
          </ol>
          <p className="v5-values-line" aria-label="VOLT values: Vision, Ownership, Leadership, Tenacity"><span>Vision</span> / <span>Ownership</span> / <span>Leadership</span> / <span>Tenacity</span></p>
        </div>
      </section>

      <section className="v5-band" data-closing aria-labelledby="v5-close-title">
        <div className="v5-wrap v5-band-grid">
          <div>
            <span className="v5-announce">Start with VOLT</span>
            <h2 id="v5-close-title">Ready to see what’s possible?</h2>
            <p>Choose an opportunity and learn what comes next.</p>
          </div>
          <div className="v5-band-actions">
            <Link className="v5-btn v5-btn--light" to="/volt#projects">Explore Opportunities ↗</Link>
            <button type="button" className="v5-btn v5-btn--outline" onClick={onTalent} data-talent="section">Get Future Opportunities</button>
          </div>
        </div>
      </section>
      {portal.past_projects.map((p) => (
        <section className="v-card v-past" key={p.key} data-project={p.key}>
          <div><span className="v-mono">Past project</span><h3>{p.name}</h3></div>
          <span className="v-tag v-tag--black">Recruiting closed</span>
        </section>
      ))}
    </div>
  )
}

const TILE = {
  fiber: { h: 'There’s a market at every door.', t: 'Talk to homeowners, explain fiber options, and build your skills in face-to-face sales.', cta: 'Explore Fiber Sales' },
  aca: { h: 'Connect people with coverage.', t: 'Help people learn about healthcare coverage options and take their next steps. No insurance license required for this outreach role.', cta: 'Explore ACA Outreach' },
}

// The approved mockup leads with Fiber D2D Sales, then ACA.
const CARD_ORDER = ['fiber', 'aca']
function orderedProjects(list) {
  return [...list].sort((a, b) => {
    const ia = CARD_ORDER.indexOf(a.key), ib = CARD_ORDER.indexOf(b.key)
    return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib)
  })
}

// ── Why VOLT (homepage, V5): Discover / Connect / Grow ─────────────────────
// Company-wide only; nothing implies every opportunity involves travel or
// door-to-door sales.
const WHY_VOLT = [
  ['01', 'DISCOVER', 'Understand the work', 'Explore the role and what a typical opportunity involves before making a decision.'],
  ['02', 'CONNECT', 'Take the next step', 'Follow a clear application or outreach process suited to the opportunity you choose.'],
  ['03', 'GROW', 'Build useful skills', 'Develop communication, follow-through, and confidence as you gain experience.'],
]

// ── ACA Explore (V5 design) ──────────────────────────────────────────────────
// Outreach, not sales. No promise of free care or guaranteed eligibility;
// outreach workers are not described as licensed or certified assisters and
// never recommend plans or enroll people. Every Apply Now goes to the real
// ACA recruitment application at /volt/apply/aca.
const VOLT_VALUES = [
  ['V', 'Vision', 'Know why the work matters.'],
  ['O', 'Ownership', 'Follow through with care.'],
  ['L', 'Leadership', 'Set a positive example.'],
  ['T', 'Tenacity', 'Keep learning and improving.'],
]
const ACA_STEPS = [
  ['01', 'Start a conversation', 'Meet people, listen to their questions, and explain the purpose of ACA outreach.'],
  ['02', 'Share clear information', 'Explain general healthcare coverage options and direct people to appropriate enrollment assistance.'],
  ['03', 'Support the next step', 'Help interested people connect with qualified assistance and follow the approved outreach process.'],
]
const ACA_FIT = [
  'Comfortable starting and guiding conversations',
  'Patient when explaining unfamiliar information',
  'Organized and accurate with follow-up details',
  'Willing to learn scripts, boundaries, and best practices',
]
const ACA_FAQ = [
  ['Do I need an insurance license?', 'No insurance license is required for this outreach role. Licensed insurance activities must be handled by appropriately authorized professionals.'],
  ['Will I sell insurance?', 'No. VOLT does not sell insurance through this role. The outreach role focuses on general information, collecting interest where permitted, and connecting people to enrollment assistance.'],
  ['Are free plans guaranteed?', 'No. Eligibility, available plans, premiums, and assistance depend on location and each person’s circumstances.'],
  ['How do I get started?', 'Select Apply Now to begin the VOLT recruitment process for this outreach opportunity.'],
]

function AcaOpportunity({ p, onTalent }) {
  const open = p?.recruiting !== false
  const apply = (where, cls = 'v5-btn--primary') => (open
    ? <Link className={`v5-btn ${cls}`} to={`/volt/apply/${p.key}`} data-apply={where}>Apply Now ↗</Link>
    : null)
  return (
    <div className="v-opp v5" data-opportunity="aca">
      <section className="v5-hero v5-hero--aca" aria-labelledby="v5-aca-title">
        <div className="v5-wrap v5-aca-grid">
          <div>
            <span className="v5-announce">ACA Healthcare Outreach</span>
            <h1 id="v5-aca-title" className="v5-title v5-title--aca">Connect people <em>with coverage.</em></h1>
            <p className="v5-lede">Help eligible people explore healthcare coverage options and understand how to take the next step. This is a community outreach role, not an insurance sales role.</p>
            <div className="v5-actions">
              {apply('project')}
              <a className="v5-btn v5-btn--outline" href="#aca-how">Explore the Role ↓</a>
            </div>
            {!open && <p className="v5-lede">This project is no longer accepting applications.</p>}
            <ul className="v5-trust"><li>People-first communication</li><li>No insurance license required</li></ul>
          </div>
          <aside className="v5-side" aria-label="About this outreach role">
            <div className="v5-side-icon" aria-hidden="true">✦</div>
            <span className="v5-pill">OUTREACH • NOT INSURANCE SALES</span>
            <h3>Make the information easier to understand.</h3>
            <p>Start conversations. Explain available next steps. Help people connect with appropriate resources and enrollment assistance.</p>
            <p className="v5-fine">Eligibility, plan availability and costs depend on each person’s circumstances. VOLT does not sell insurance.</p>
          </aside>
        </div>
      </section>

      <section className="v5-section v5-soft" id="aca-how" data-pillar="work" aria-labelledby="v5-how-title">
        <div className="v5-wrap">
          <div className="v5-top">
            <div><span className="v5-eyebrow">01 / How the work happens</span><h2 id="v5-how-title" className="v5-h2">A simple process.<br /><span className="v5-red">A meaningful conversation.</span></h2></div>
            <p className="v5-desc">The role is about connecting people to information and next-step support, not recommending insurance plans.</p>
          </div>
          <ol className="v5-steps">
            {ACA_STEPS.map(([n, t, d]) => <li className="v5-step" key={n}><span aria-hidden="true">{n}</span><h3>{t}</h3><p>{d}</p></li>)}
          </ol>
          {open && <div className="v5-center">{apply('steps')}</div>}
        </div>
      </section>

      <section className="v5-section" data-pillar="who" aria-labelledby="v5-who-title">
        <div className="v5-wrap v5-split">
          <div className="v5-abstract" aria-hidden="true"><span className="v5-orb" /><div className="v5-glass-note">Clear conversations.<br />Confident next steps.</div></div>
          <div className="v5-panel">
            <span className="v5-eyebrow">02 / Who this is for</span>
            <h2 id="v5-who-title" className="v5-h2 v5-h2--sm">Bring your people skills.</h2>
            <p className="v5-desc">You don’t need to be an insurance agent to perform approved community outreach activities.</p>
            <ul className="v5-bullets">{ACA_FIT.map((t) => <li key={t}>{t}</li>)}</ul>
            {apply('who', 'v5-btn--black')}
          </div>
        </div>
      </section>

      <section className="v5-section v5-soft" data-volt-meaning aria-labelledby="v5-values-title">
        <div className="v5-wrap">
          <div className="v5-top">
            <div><span className="v5-eyebrow">03 / Our values</span><h2 id="v5-values-title" className="v5-h2">What VOLT stands for.</h2></div>
            <p className="v5-desc">These principles guide the way we work with communities and each other.</p>
          </div>
          <div className="v5-values">
            {VOLT_VALUES.map(([l, w, d]) => <article className="v5-value" key={l} data-letter={l}><b aria-hidden="true">{l}</b><h3>{w}</h3><p>{d}</p></article>)}
          </div>
        </div>
      </section>

      <section className="v5-section" aria-labelledby="v5-faq-title">
        <div className="v5-wrap">
          <div className="v5-top"><div><span className="v5-eyebrow">04 / Common questions</span><h2 id="v5-faq-title" className="v5-h2">Know before you apply.</h2></div></div>
          <div className="v5-qa">
            {ACA_FAQ.map(([q, a]) => <details key={q}><summary>{q}</summary><p>{a}</p></details>)}
          </div>
        </div>
      </section>

      <section className="v5-section v5-soft" aria-labelledby="v5-join-title">
        <div className="v5-wrap">
          <div className="v5-cta">
            <span className="v5-announce">05 / Join the team</span>
            <h2 id="v5-join-title" className="v5-h2">Ready to make your next move?</h2>
            <p>Bring your communication skills to a role focused on helping people understand their options.</p>
            <div className="v5-actions v5-actions--center">
              {apply('close')}
              {onTalent && <button type="button" className="v5-btn v5-btn--outline" onClick={onTalent} data-talent="opportunity">Get Future Opportunities</button>}
            </div>
          </div>
          <p className="v5-back"><Link to="/volt">← All opportunities</Link></p>
        </div>
      </section>
    </div>
  )
}

function ProjectPage({ portal, onTalent }) {
  const { projectKey } = useParams()
  const p = [...portal.open_projects, ...portal.past_projects].find((x) => x.key === projectKey)
  if (!p) return <Navigate to="/volt" replace />
  if (p.key === 'fiber') return <FiberOverview p={p} onTalent={onTalent} />
  if (p.key === 'aca') return <AcaOpportunity p={p} onTalent={onTalent} />
  return (
    <div className="v-page" style={{ maxWidth: 720 }}>
      <Link to="/volt" className="v-btn v-btn--line v-btn--sm">← All opportunities</Link>
      <div className="v-row" style={{ marginTop: 16 }}><span className="v-icon" aria-hidden="true">{p.icon}</span>
        <span className={`v-tag ${p.recruiting ? '' : 'v-tag--black'}`}>{p.recruiting ? '● Recruiting' : 'Recruiting closed'}</span></div>
      <h1 style={{ fontSize: 'clamp(32px,5vw,48px)', letterSpacing: '-.05em', margin: '10px 0' }}>{p.name}</h1>
      <p style={{ fontSize: 18 }}>{p.summary}.</p>
      {PROJECT_DETAIL[p.key] && <p className="v-muted" style={{ marginTop: 10 }}>{PROJECT_DETAIL[p.key]}</p>}
      {p.recruiting
        ? <Link className="v-btn v-btn--red v-btn--lg" to={`/volt/apply/${p.key}`} style={{ marginTop: 18 }} data-apply="project">Apply Now</Link>
        : <p style={{ marginTop: 18 }}>This project is no longer accepting applications.</p>}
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
    Promise.all([volt.portal().then(setPortal), reload()]).catch((x) => setErr(x.message)).finally(() => setReady(true))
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
  const showApply = path === '/volt' || !!projectMatch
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
  const needAuth = (el) => (voltToken() ? el : <Navigate to={`/volt/sign-in?next=${encodeURIComponent(loc.pathname)}`} replace />)
  return (
    <Shell signedIn={signedIn} onSignOut={signOut} showApply={showApply} onApply={openApply} onTalent={openTalent}>
      <Routes>
        <Route index element={<Home portal={portal} signedIn={signedIn} onApply={openApply} onTalent={openTalent} />} />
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
    </Shell>
  )
}
