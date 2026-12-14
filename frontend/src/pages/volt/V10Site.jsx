/* VOLT MARKETING - V10 public design (DEV-16).
 *
 * Home, T-Fiber, 5G Home Internet and Team Shocks. Opportunities: T-Fiber
 * Sales, 5G Home Internet, Join a Team. ACA is no longer shown in public
 * recruiting (its records and backend are untouched).
 *
 * T-Fiber and Team Shocks "Apply Now" go to /volt/apply/fiber: VOLT account,
 * then the recorded click and the Fiber Sales redirect (VoltPortal.goFiber).
 * 5G has NO application link: it is not configured, so none is invented.
 * Team Shocks is a personalized page only; no recruiter accounts, permissions
 * or new referral links are created here.
 */
import { useEffect, useState } from 'react'
import { Link, NavLink, useLocation } from 'react-router-dom'
import './v10.css'

const IMG = '/brands/volt/uploads/dev-16'
export const FIBER_APPLY = '/volt/apply/fiber'

function Crown({ w = 79, h = 61, className = 'crown' }) {
  return (
    <svg className={className} width={w} height={h} viewBox="0 0 102 75" aria-hidden="true">
      <path d="M8 50 6 16 31 35 52 4 69 34 96 12 90 54 12 55 M15 64 Q50 60 89 64" fill="none" stroke="#ff1741" strokeWidth="5" strokeLinejoin="round" strokeLinecap="round" />
    </svg>
  )
}

export function V10Frame({ children, signedIn, onSignOut, onTalent }) {
  const [open, setOpen] = useState(false)
  const { pathname } = useLocation()
  useEffect(() => { setOpen(false) }, [pathname])
  return (
    <div className="v10" data-v10>
      <header className="site-header">
        <div className="shell head-inner">
          <Link to="/volt" aria-label="VOLT Marketing home"><img className="logo" alt="VOLT Marketing" src={`${IMG}/logo.webp`} /></Link>
          <button type="button" className="mobile-btn" aria-expanded={open} aria-controls="v10-nav" onClick={() => setOpen((o) => !o)}>☰ Menu</button>
          <nav id="v10-nav" className={`nav${open ? ' open' : ''}`} aria-label="Main navigation">
            <NavLink to="/volt" end>Home</NavLink>
            <NavLink to="/volt/projects/fiber">T-Fiber</NavLink>
            <NavLink to="/volt/projects/5g">5G Home Internet</NavLink>
            <NavLink to="/volt/projects/team-shocks">Our Teams</NavLink>
            {signedIn ? (
              <>
                <NavLink to="/volt/me">My Application</NavLink>
                <button type="button" className="ghost" onClick={onSignOut}>Sign out</button>
              </>
            ) : <NavLink to="/volt/sign-in">Sign In</NavLink>}
            <Link className="cta small" to={FIBER_APPLY} data-apply="header">Apply Now <span aria-hidden="true">→</span></Link>
          </nav>
        </div>
      </header>
      <main>{children}</main>
      <footer className="site-footer">
        <div className="shell foot-inner">
          <span>© VOLT Marketing · Vision · Ownership · Leadership · Tenacity</span>
          <span>{onTalent && <button type="button" className="ghost small-link" onClick={onTalent} data-talent="footer">Get Future Opportunities</button>}</span>
        </div>
      </footer>
    </div>
  )
}

const OPPS = [
  ['/volt/projects/fiber', 'ϟ', 'T-Fiber', 'Sell fiber internet door to door. Get in the field and earn commissions.', 'fiber'],
  ['/volt/projects/5g', '▥', '5G Home Internet', 'Help households explore wireless home internet services.', '5g'],
  ['/volt/projects/team-shocks', '♛', 'Join a Team', 'Work with a team manager and start building your sales experience.', 'team-shocks'],
]
const STEPS = [
  ['01', 'Pick your lane', 'Choose between T-Fiber and 5G Home Internet sales opportunities.'],
  ['02', 'Explore the role', 'See what the work involves and where you could fit.'],
  ['03', 'Apply', 'Follow the application steps for your chosen opportunity.'],
]

export function V10Home({ signedIn }) {
  const hash = useLocation().hash
  useEffect(() => {
    const id = (hash || '').slice(1)
    if (id) setTimeout(() => document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 30)
  }, [hash])
  return (
    <div data-v10-page="home">
      <section className="hero">
        <div className="shell hero-grid">
          <div className="hero-copy">
            <div className="eyebrow">VOLT MARKETING</div>
            <Crown w={102} h={75} className="crown top" />
            <h1 className="display"><span>MAKE</span><span>YOUR NEXT</span></h1>
            <div className="script">MOVE</div>
            <p className="lead">Two ways to get in the game. Sell T-Fiber or 5G Home Internet. Explore the opportunities, find your lane, and make your next move with VOLT.</p>
            <div className="actions">
              <Link className="cta" to="/volt#opportunities" data-explore-all>Explore Opportunities <span aria-hidden="true">→</span></Link>
              <Link className="ghost" to="/volt#how-it-works">How It Works <span aria-hidden="true">↗</span></Link>
            </div>
            <p className="soon-note">{signedIn ? <Link to="/volt/me">Go to My Application →</Link> : <>Already applied? <Link to="/volt/sign-in"><u>Sign In</u></Link> to resume.</>}</p>
          </div>
          <div className="art-wrap"><img src={`${IMG}/emblem.webp`} alt="VOLT metallic lightning emblem with cinematic red glow" /></div>
        </div>
      </section>
      <div className="shell strip" id="opportunities">
        <div className="op-grid">
          {OPPS.map(([to, sym, h, t, key]) => (
            <Link key={key} to={to} className="op-card" data-project={key}>
              <div className="card-symbol" aria-hidden="true">{sym}</div><h3>{h}</h3><p>{t}</p><span className="card-arrow" aria-hidden="true">→</span>
            </Link>
          ))}
        </div>
      </div>
      <section className="section alt" id="how-it-works">
        <div className="shell">
          <div className="eyebrow">HOW IT WORKS</div>
          <h2>YOUR NEXT STEP.<br /><span className="title-red">MADE SIMPLE.</span></h2>
          <p className="section-desc">Find the opportunity that fits, explore the details, and apply when you're ready.</p>
          <div className="steps">{STEPS.map(([n, h, t]) => <div className="step" key={n}><div className="number">{n}</div><h3>{h}</h3><p>{t}</p></div>)}</div>
        </div>
      </section>
      <div className="final">
        <Crown />
        <h2>THE MOVE IS YOURS.</h2>
        <Link className="cta" to="/volt#opportunities">Explore Opportunities →</Link>
      </div>
    </div>
  )
}

function Info({ items }) {
  return <div className="block-list">{items.map(([h, t]) => <div className="info" key={h}><h3>{h}</h3><p>{t}</p></div>)}</div>
}

export function V10Fiber({ open = true }) {
  return (
    <div data-v10-page="tfiber" data-opportunity="fiber">
      <section className="page-hero">
        <div className="shell">
          <div className="eyebrow">SALES OPPORTUNITY 01</div>
          <h1 className="display"><span>GET IN THE FIELD.</span><span>SELL</span></h1>
          <div className="script">T-FIBER.</div>
          <p>Talk to homeowners, explain fiber internet options, and close sales. Explore the role before you apply.</p>
          <div className="actions">
            {open && <Link className="cta" to={FIBER_APPLY} data-apply="fiber">Apply Now →</Link>}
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
            ['Application', 'A VOLT account is required before the Fiber Sales onboarding handoff.'],
          ]} />
          {open && <div className="actions" style={{ marginTop: 30 }}><Link className="cta" to={FIBER_APPLY} data-apply="fiber-bottom">Apply Now →</Link></div>}
        </div>
      </section>
    </div>
  )
}

// No application link: the 5G destination is not configured. Visitors can
// leave their details through Get Future Opportunities instead.
export function V10FiveG({ onTalent }) {
  return (
    <div data-v10-page="5g" data-opportunity="5g">
      <section className="page-hero">
        <div className="shell">
          <div className="eyebrow">SALES OPPORTUNITY 02</div>
          <h1 className="display"><span>HOME INTERNET.</span><span>NEW</span></h1>
          <div className="script">POSSIBILITIES.</div>
          <p>Explore the 5G Home Internet sales opportunity. Connect with people looking for a home internet option that fits their needs.</p>
          <div className="actions">
            <button type="button" className="cta" aria-disabled="true" data-apply-5g-unavailable>Application opening soon</button>
            {onTalent && <button type="button" className="ghost" onClick={onTalent} data-talent="5g">Get Future Opportunities ↗</button>}
            <a className="ghost" href="#5g-details">See the opportunity ↓</a>
          </div>
          <p className="soon-note">The 5G Home Internet application is not open yet. Leave your details and we will reach out when it is.</p>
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
            ['Application route', 'The 5G application is not open yet. Check back soon.'],
          ]} />
        </div>
      </section>
    </div>
  )
}

export function V10Team({ open = true }) {
  return (
    <div data-v10-page="teams" data-opportunity="team-shocks">
      <section className="page-hero">
        <div className="shell team-grid">
          <div>
            <div className="eyebrow">VOLT TEAM MANAGERS</div>
            <h1 className="display"><span>JOIN TEAM</span></h1>
            <div className="script">SHOCKS.</div>
            <p>Sell T-Fiber. Learn the process from a working team manager. Get in the field and build your skills.</p>
            <div className="actions">
              {open && <Link className="cta" to={FIBER_APPLY} data-apply="team-shocks">Apply Now →</Link>}
              <a className="ghost" href="#your-team">About Team Shocks ↓</a>
            </div>
          </div>
          <div className="team-image">
            <Crown w={96} h={69} />
            <img className="team-photo" src={`${IMG}/shocks.webp`} alt="Shocks, T-Fiber team manager" />
          </div>
        </div>
      </section>
      <section className="section" id="your-team">
        <div className="shell">
          <div className="eyebrow">YOUR TEAM</div>
          <h2>WORK WITH<br /><span className="title-red">TEAM SHOCKS.</span></h2>
          <p className="section-desc">Shocks is a T-Fiber team manager. Apply through VOLT to sell T-Fiber and learn the process from a working team.</p>
        </div>
      </section>
    </div>
  )
}
