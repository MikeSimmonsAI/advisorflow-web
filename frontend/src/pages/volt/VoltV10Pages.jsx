// DEV-16: VOLT V10 public pages (home, T-Fiber, 5G Home Internet, Team Shocks).
// Black / red / chrome design from the approved V10 demo. Real behavior:
//  - T-Fiber and Team Shocks "Apply Now" go to /volt/apply/fiber (account signup,
//    then the tracked hand-off to the Fiber Sales application).
//  - 5G Home Internet has NO application link yet; none is invented here.
//  - ACA is not offered publicly; its records and backend are untouched.
//  - Team Shocks has no recruiter account, referral link or dashboard: those
//    need separate approval.
import { Link } from 'react-router-dom'

export const UP = '/brands/volt/uploads/dev-16'
export const APPLY_FIBER = '/volt/apply/fiber'

export function Crown({ w = 79, h = 61, className = 'crown', dots }) {
  return (
    <svg className={className} width={w} height={h} viewBox="0 0 102 75" aria-hidden="true">
      <path d="M8 50 6 16 31 35 52 4 69 34 96 12 90 54 12 55 M15 64 Q50 60 89 64" fill="none" stroke="#ff1741" strokeWidth="5" strokeLinejoin="round" strokeLinecap="round" />
      {dots && <><circle cx="6" cy="13" r="4" fill="#fff" /><circle cx="52" cy="4" r="4" fill="#fff" /><circle cx="96" cy="10" r="4" fill="#fff" /></>}
    </svg>
  )
}

const CARDS = [
  { to: '/volt/projects/fiber', sym: 'ϟ', h: 'T-Fiber', t: 'Sell fiber internet door to door. Get in the field and earn commissions.', key: 'fiber' },
  { to: '/volt/projects/5g', sym: '▥', h: '5G Home Internet', t: 'Help households explore wireless home internet services.', key: '5g' },
  { to: '/volt/teams/shocks', sym: '♛', h: 'Join a Team', t: 'Work with a team manager and start building your sales experience.', key: 'teams' },
]
const STEPS = [
  ['01', 'Pick your lane', 'Choose between T-Fiber and 5G Home Internet sales opportunities.'],
  ['02', 'Explore the role', 'See what the work involves and where you could fit.'],
  ['03', 'Apply', 'Follow the application steps for your chosen opportunity.'],
]

export function V10Home({ signedIn }) {
  return (
    <div data-v10="home">
      <section className="hero" aria-labelledby="v10-home-title">
        <div className="shell hero-grid">
          <div className="hero-copy">
            <div className="eyebrow">VOLT MARKETING</div>
            <Crown className="crown top" w={102} h={75} dots />
            <h1 id="v10-home-title" className="display"><span>MAKE</span><span>YOUR NEXT</span></h1>
            <div className="script">MOVE</div>
            <p className="lead">Two ways to get in the game. Sell T-Fiber or 5G Home Internet. Explore the opportunities, find your lane, and make your next move with VOLT.</p>
            <div className="actions">
              <a className="cta" href="#opportunities" data-explore-all>Explore Opportunities <span aria-hidden="true">→</span></a>
              <a className="ghost" href="#how-it-works">How It Works <span aria-hidden="true">↗</span></a>
            </div>
            <p className="lead" style={{ marginTop: 18, fontSize: 14 }}>
              {signedIn ? <Link to="/volt/me">Go to My Application →</Link> : <>Already applied? <Link to="/volt/sign-in"><u>Sign In</u></Link> to resume.</>}
            </p>
          </div>
          <div className="art-wrap"><img src={`${UP}/volt-lightning-emblem.webp`} alt="VOLT metallic lightning emblem with cinematic red glow" /></div>
        </div>
      </section>

      <div className="shell strip" id="opportunities">
        <div className="op-grid">
          {CARDS.map((c) => (
            <Link className="op-card" to={c.to} key={c.key} data-project={c.key}>
              <div className="card-symbol" aria-hidden="true">{c.sym}</div>
              <h3>{c.h}</h3>
              <p>{c.t}</p>
              <span className="card-arrow" aria-hidden="true">→</span>
            </Link>
          ))}
        </div>
      </div>

      <section className="section alt" id="how-it-works" data-why-volt>
        <div className="shell">
          <div className="eyebrow">HOW IT WORKS</div>
          <h2>YOUR NEXT STEP.<br /><span className="title-red">MADE SIMPLE.</span></h2>
          <p className="section-desc">Find the opportunity that fits, explore the details, and apply when you’re ready.</p>
          <div className="steps">
            {STEPS.map(([n, h, t]) => <div className="step" key={n}><div className="number">{n}</div><h3>{h}</h3><p>{t}</p></div>)}
          </div>
        </div>
      </section>

      <div className="final" data-closing>
        <Crown />
        <h2>THE MOVE IS YOURS.</h2>
        <a className="cta" href="#opportunities">Explore Opportunities →</a>
      </div>
    </div>
  )
}

function Info({ items }) {
  return <div className="block-list">{items.map(([h, t]) => <div className="info" key={h}><h3>{h}</h3><p>{t}</p></div>)}</div>
}

export function V10Fiber({ open = true }) {
  return (
    <div data-opportunity="fiber">
      <section className="page-hero">
        <div className="shell">
          <div className="eyebrow">SALES OPPORTUNITY 01</div>
          <h1 className="display"><span>GET IN THE FIELD.</span><span>SELL</span></h1>
          <div className="script">T-FIBER.</div>
          <p>Talk to homeowners, explain fiber internet options, and close sales. Explore the role before you apply.</p>
          <div className="actions">
            {open
              ? <Link className="cta" to={APPLY_FIBER} data-apply="hero">Apply Now →</Link>
              : <p>This project is no longer accepting applications.</p>}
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
          {open && <div className="actions" style={{ marginTop: 30 }}><Link className="cta" to={APPLY_FIBER} data-apply="fiber">Apply Now →</Link></div>}
          <Link className="back-link" to="/volt">← All opportunities</Link>
        </div>
      </section>
    </div>
  )
}

export function V10FiveG() {
  return (
    <div data-opportunity="5g">
      <section className="page-hero">
        <div className="shell">
          <div className="eyebrow">SALES OPPORTUNITY 02</div>
          <h1 className="display"><span>HOME INTERNET.</span><span>NEW</span></h1>
          <div className="script">POSSIBILITIES.</div>
          <p>Explore the 5G Home Internet sales opportunity. Connect with people looking for a home internet option that fits their needs.</p>
          <div className="actions">
            <button type="button" className="cta is-pending" disabled aria-describedby="v10-5g-note" data-apply-5g>Application opening soon</button>
            <a className="ghost" href="#5g-details">See the opportunity ↓</a>
          </div>
          <p className="pending-note" id="v10-5g-note">The 5G Home Internet application isn’t open yet. Check back soon, or explore T-Fiber, which is accepting applications now.</p>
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
            ['Application route', 'The 5G application isn’t open yet. This page will show the application once it is approved.'],
          ]} />
          <div className="actions" style={{ marginTop: 30 }}><Link className="ghost" to="/volt/projects/fiber">See T-Fiber instead →</Link></div>
          <Link className="back-link" to="/volt">← All opportunities</Link>
        </div>
      </section>
    </div>
  )
}

export function V10Shocks({ open = true }) {
  return (
    <div data-opportunity="team-shocks">
      <section className="page-hero">
        <div className="shell team-grid">
          <div>
            <div className="eyebrow">VOLT TEAM MANAGERS</div>
            <h1 className="display"><span>JOIN TEAM</span></h1>
            <div className="script">SHOCKS.</div>
            <p>Sell T-Fiber. Learn the process from a working team manager. Get in the field and build your skills.</p>
            <div className="actions">
              {open && <Link className="cta" to={APPLY_FIBER} data-apply="team-shocks">Apply Now →</Link>}
              <a className="ghost" href="#team-details">About Team Shocks ↓</a>
            </div>
          </div>
          <div className="team-image">
            <Crown className="crown" w={96} h={69} />
            <img className="team-photo" src={`${UP}/team-shocks.webp`} alt="Shocks, T-Fiber team manager" />
          </div>
        </div>
      </section>
      <section className="section" id="team-details">
        <div className="shell">
          <div className="eyebrow">YOUR TEAM</div>
          <h2>WORK WITH<br /><span className="title-red">TEAM SHOCKS.</span></h2>
          <p className="section-desc">Shocks is a T-Fiber team manager. Apply through the T-Fiber application to get started; your VOLT account is created first, then you continue to the Fiber Sales application.</p>
          <Link className="back-link" to="/volt">← All opportunities</Link>
        </div>
      </section>
    </div>
  )
}
