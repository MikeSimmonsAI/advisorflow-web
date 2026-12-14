// DEV-16: V10 public site (Home, T-Fiber, 5G Home Internet, Team Shocks).
// Active public opportunities: T-Fiber Sales, 5G Home Internet, Join a Team.
// The retired healthcare project is not shown here (its records and backend are untouched).
// T-Fiber Apply Now -> /volt/apply/fiber (account signup + Fiber Sales handoff).
// 5G has NO application link until one is approved: Apply Now opens a notice.
// Team Shocks Apply Now uses the same T-Fiber signup; recruiter accounts,
// permissions and team attribution need separate approval and are not built.
import { useEffect } from 'react'
import { Link, useLocation } from 'react-router-dom'
import './volt-v10.css'

const IMG = '/brands/volt/uploads/dev-16'
export const FIBER_APPLY = '/volt/apply/fiber'

export function Crown({ className = 'crown', w = 79, h = 61, dots }) {
  return (
    <svg className={className} width={w} height={h} viewBox="0 0 102 75" aria-hidden="true">
      <path d="M8 50 6 16 31 35 52 4 69 34 96 12 90 54 12 55 M15 64 Q50 60 89 64" fill="none" stroke="#ff1741" strokeWidth="5" strokeLinejoin="round" strokeLinecap="round" />
      {dots && <><circle cx="6" cy="13" r="4" fill="#fff" /><circle cx="52" cy="4" r="4" fill="#fff" /><circle cx="96" cy="10" r="4" fill="#fff" /></>}
    </svg>
  )
}

export function V10Header({ signedIn, onSignOut, open, setOpen }) {
  const { pathname } = useLocation()
  const on = (p) => (p === '/volt' ? pathname.replace(/\/+$/, '') === '/volt' : pathname.startsWith(p))
  const go = () => setOpen(false)
  return (
    <div className="t10 t10-head">
      <header className="site-header">
        <div className="shell head-inner">
          <Link to="/volt" aria-label="VOLT Marketing home" onClick={go}><img className="logo" alt="VOLT Marketing" src={`${IMG}/volt-logo.webp`} width="217" height="75" /></Link>
          <button type="button" className="mobile-btn" aria-expanded={open} aria-controls="t10-nav" onClick={() => setOpen(!open)}>☰ Menu</button>
          <nav id="t10-nav" className={`nav${open ? ' open' : ''}`} aria-label="Main navigation">
            <Link to="/volt" className={on('/volt') ? 'active' : ''} onClick={go}>Home</Link>
            <Link to="/volt/projects/fiber" className={on('/volt/projects/fiber') ? 'active' : ''} onClick={go}>T-Fiber</Link>
            <Link to="/volt/projects/5g" className={on('/volt/projects/5g') ? 'active' : ''} onClick={go}>5G Home Internet</Link>
            <Link to="/volt/teams/shocks" className={on('/volt/teams') ? 'active' : ''} onClick={go}>Our Teams</Link>
            {signedIn
              ? <><Link to="/volt/me" className="nav-signin" onClick={go}>My Application</Link><button type="button" className="ghost small cta" style={{ background: 'transparent' }} onClick={() => { go(); onSignOut() }}>Sign out</button></>
              : <><Link to="/volt/sign-in" className="nav-signin" onClick={go}>Sign In</Link>
                <Link className="cta small" to={FIBER_APPLY} data-apply="header" onClick={go}>Apply Now <span aria-hidden="true">→</span></Link></>}
          </nav>
        </div>
      </header>
    </div>
  )
}

export function V10Footer({ onTalent, email }) {
  return (
    <div className="t10 t10-head">
      <footer className="site-footer">
        <div className="shell foot-inner">
          <span>© VOLT Marketing · Vision · Ownership · Leadership · Tenacity</span>
          <span>{onTalent && <button type="button" className="ghost cta small" style={{ minHeight: 0, padding: '6px 14px', marginRight: 10 }} onClick={() => onTalent('footer')}>Get Future Opportunities</button>}
            Need help? <a href={`mailto:${email}`}>{email}</a></span>
        </div>
      </footer>
    </div>
  )
}

function Hash() {
  const { hash } = useLocation()
  useEffect(() => {
    const id = (hash || '').slice(1)
    if (id) setTimeout(() => document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 30)
  }, [hash])
  return null
}

const OPS = [
  ['fiber', 'ϟ', 'T-Fiber', 'Sell fiber internet door to door. Get in the field and earn commissions.', '/volt/projects/fiber'],
  ['5g', '▥', '5G Home Internet', 'Help households explore wireless home internet services.', '/volt/projects/5g'],
  ['teams', '♛', 'Join a Team', 'Work with a team manager and start building your sales experience.', '/volt/teams/shocks'],
]

export function V10Home() {
  return (
    <div className="t10" data-v10="home">
      <Hash />
      <section className="hero">
        <div className="shell hero-grid">
          <div className="hero-copy">
            <div className="eyebrow">VOLT MARKETING</div>
            <Crown className="crown top" w={102} h={75} dots />
            <h1 className="display"><span>MAKE</span><span>YOUR NEXT</span></h1>
            <div className="script">MOVE</div>
            <p className="lead">Two ways to get in the game. Sell T-Fiber or 5G Home Internet. Explore the opportunities, find your lane, and make your next move with VOLT.</p>
            <div className="actions">
              <a className="cta" href="#opportunities" data-explore-all>Explore Opportunities <span aria-hidden="true">→</span></a>
              <a className="ghost" href="#how-it-works">How It Works <span aria-hidden="true">↗</span></a>
            </div>
          </div>
          <div className="art-wrap"><img src={`${IMG}/volt-emblem.webp`} alt="VOLT metallic lightning emblem with cinematic red glow" /></div>
        </div>
      </section>
      <div className="shell strip" id="opportunities">
        <div className="op-grid">
          {OPS.map(([k, sym, h, p, to]) => (
            <Link className="op-card" key={k} to={to} data-project={k}>
              <div className="card-symbol" aria-hidden="true">{sym}</div><h3>{h}</h3><p>{p}</p><span className="card-arrow" aria-hidden="true">→</span>
            </Link>
          ))}
        </div>
      </div>
      <section className="section alt" id="how-it-works">
        <div className="shell">
          <div className="eyebrow">HOW IT WORKS</div>
          <h2>YOUR NEXT STEP.<br /><span className="title-red">MADE SIMPLE.</span></h2>
          <p className="section-desc">Find the opportunity that fits, explore the details, and apply when you're ready.</p>
          <div className="steps">
            <div className="step"><div className="number">01</div><h3>Pick your lane</h3><p>Choose between T-Fiber and 5G Home Internet sales opportunities.</p></div>
            <div className="step"><div className="number">02</div><h3>Explore the role</h3><p>See what the work involves and where you could fit.</p></div>
            <div className="step"><div className="number">03</div><h3>Apply</h3><p>Follow the application steps for your chosen opportunity.</p></div>
          </div>
        </div>
      </section>
      <div className="final">
        <Crown />
        <h2>THE MOVE IS YOURS.</h2>
        <a className="cta" href="#opportunities">Explore Opportunities →</a>
      </div>
    </div>
  )
}

function Info({ items }) {
  return <div className="block-list">{items.map(([h, p]) => <div className="info" key={h}><h3>{h}</h3><p>{p}</p></div>)}</div>
}

export function V10Fiber({ open = true }) {
  return (
    <div className="t10" data-v10="tfiber" data-opportunity="fiber">
      <Hash />
      <section className="page-hero">
        <div className="shell">
          <div className="eyebrow">SALES OPPORTUNITY 01</div>
          <h1 className="display"><span>GET IN THE FIELD.</span><span>SELL</span></h1>
          <div className="script">T-FIBER.</div>
          <p>Talk to homeowners, explain fiber internet options, and close sales. Explore the role before you apply.</p>
          <div className="actions">
            {open ? <Link className="cta" to={FIBER_APPLY} data-apply="hero">Apply Now →</Link> : <p>This project is no longer accepting applications.</p>}
            <a className="ghost" href="#tfiber-details">Explore the opportunity ↓</a>
          </div>
        </div>
      </section>
      <section className="section" id="tfiber-details">
        <div className="shell">
          <div className="eyebrow">THE OPPORTUNITY</div>
          <h2>DO THE WORK.<br /><span className="title-red">LEARN THE GAME.</span></h2>
          <Info items={[
            ['What you’ll do', 'Visit neighborhoods and speak with residents about available fiber internet services.'],
            ['Commission-based sales', 'Earnings depend on eligible sales and applicable program terms. Results vary.'],
            ['Team training', 'Learn sales techniques and field processes through the partnered sales program.'],
            ['Application', 'A VOLT account is required before the existing Fiber Sales onboarding handoff.'],
          ]} />
        </div>
      </section>
    </div>
  )
}

export function V10FiveG({ onNotice }) {
  return (
    <div className="t10" data-v10="5g" data-opportunity="5g">
      <Hash />
      <section className="page-hero">
        <div className="shell">
          <div className="eyebrow">SALES OPPORTUNITY 02</div>
          <h1 className="display"><span>HOME INTERNET.</span><span>NEW</span></h1>
          <div className="script">POSSIBILITIES.</div>
          <p>Explore the 5G Home Internet sales opportunity. Connect with people looking for a home internet option that fits their needs.</p>
          <div className="actions">
            <button type="button" className="cta" onClick={onNotice} data-apply="5g">Apply Now →</button>
            <a className="ghost" href="#5g-details">See the opportunity ↓</a>
          </div>
        </div>
      </section>
      <section className="section" id="5g-details">
        <div className="shell">
          <div className="eyebrow">WHAT TO EXPECT</div>
          <h2>SELL A SERVICE<br /><span className="title-red">PEOPLE USE DAILY.</span></h2>
          <Info items={[
            ['5G Home Internet', 'Help customers understand wireless home internet offerings, subject to availability.'],
            ['Sales opportunity', 'Learn the product, communicate clearly, and work toward eligible sales.'],
            ['Join the team', 'Find out more about the role and team expectations before applying.'],
            ['Application route', 'The 5G application isn’t open yet. Use Get Future Opportunities and we’ll reach out when it is.'],
          ]} />
        </div>
      </section>
    </div>
  )
}

export function V10Team({ onTalent }) {
  return (
    <div className="t10" data-v10="teams" data-opportunity="team-shocks">
      <Hash />
      <section className="page-hero">
        <div className="shell team-grid">
          <div>
            <div className="eyebrow">VOLT TEAM MANAGERS</div>
            <h1 className="display"><span>JOIN TEAM</span></h1>
            <div className="script">SHOCKS.</div>
            <p>Sell T-Fiber. Learn the process from a working team manager. Get in the field and build your skills.</p>
            <div className="actions">
              <Link className="cta" to={FIBER_APPLY} data-apply="team-shocks">Apply Now →</Link>
              <a className="ghost" href="#team-about">About Team Shocks ↗</a>
            </div>
          </div>
          <div className="team-image">
            <Crown w={96} h={69} className="crown" />
            <img className="team-photo" src={`${IMG}/team-shocks.webp`} alt="Shocks, T-Fiber team manager" />
          </div>
        </div>
      </section>
      <section className="section" id="team-about">
        <div className="shell">
          <div className="eyebrow">YOUR TEAM</div>
          <h2>WORK WITH<br /><span className="title-red">TEAM SHOCKS.</span></h2>
          <p className="section-desc">Shocks is a T-Fiber team manager. Apply Now starts the same VOLT account signup and Fiber Sales application as T-Fiber. Team attribution and recruiter dashboards are not active yet.</p>
          {onTalent && <div className="actions" style={{ marginTop: 22 }}><button type="button" className="ghost" onClick={() => onTalent('team')}>Get Future Opportunities</button></div>}
        </div>
      </section>
    </div>
  )
}

export function FiveGNotice({ onClose, onTalent }) {
  useEffect(() => {
    const k = (e) => { if (e.key === 'Escape') onClose() }
    document.addEventListener('keydown', k)
    return () => document.removeEventListener('keydown', k)
  }, [onClose])
  return (
    <div className="t10">
      <div className="t10-notice" role="presentation" onClick={(e) => { if (e.target === e.currentTarget) onClose() }}>
        <div className="modal" role="dialog" aria-modal="true" aria-labelledby="t10-5g-title">
          <button type="button" className="close" aria-label="Close dialog" onClick={onClose}>×</button>
          <div className="eyebrow">5G HOME INTERNET</div>
          <h2 id="t10-5g-title">NOT OPEN YET.</h2>
          <p>The 5G Home Internet application isn’t open yet. Leave your details and we’ll reach out when it is.</p>
          <div className="modal-actions">
            <button type="button" className="cta" data-autofocus onClick={onTalent}>Get Future Opportunities →</button>
            <Link className="ghost" to={FIBER_APPLY} onClick={onClose}>Apply for T-Fiber instead</Link>
          </div>
        </div>
      </div>
    </div>
  )
}
