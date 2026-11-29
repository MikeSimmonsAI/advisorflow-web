// DEV-13: Fiber D2D Sales opportunity overview (V4 Vibrant Glass).
// VOLT Marketing is an authorized recruiting partner of Fiber Sales. Figures are
// Fiber Sales' own public, partner-wide snapshots (Nov 29, 2026), never VOLT
// results or guarantees. Every Apply Now goes to /volt/apply/fiber, which
// registers (or signs in) and hands off to Fiber Sales; there is no VOLT job
// application for Fiber.
import { Link } from 'react-router-dom'

const APPLY = '/volt/apply/fiber'

function ApplyNow({ where, white }) {
  return <Link className={`v-btn v-btn--red v-btn--lg${white ? ' v-btn--white-solid' : ''}`} to={APPLY} data-apply={where}>Apply Now ↗</Link>
}

function Head({ n, label, kicker, title }) {
  return (
    <div className="vf-head">
      <div><span className="v-eyebrow">{n} / {label}</span><p className="vf-sub">{kicker}</p></div>
      <h2>{title}</h2>
    </div>
  )
}

function Next({ to, label }) {
  return <a className="vf-next" href={`#${to}`}>Next: {label} ↓</a>
}

function List({ items }) {
  return <ul className="vf-list">{items.map((t) => <li key={t}>{t}</li>)}</ul>
}

export default function FiberOverview({ p, onTalent }) {
  const open = p?.recruiting !== false
  return (
    <div className="v-opp vf" data-opportunity="fiber">
      <section className="vf-hero">
        <div className="v-wrap vf-hero-in">
          <span className="v-eyebrow">VOLT Marketing × Fiber Sales · D2D opportunity</span>
          <h1>There’s a market<br />at every <em>door.</em></h1>
          <p>Fiber networks are expanding. We help build face-to-face sales teams who help homeowners understand their options and make the switch. See the full opportunity, then apply when you’re ready.</p>
          <div className="vf-btns">
            {open ? <ApplyNow where="hero" /> : <p>This project is no longer accepting applications.</p>}
            <a className="v-btn vf-outline v-btn--lg" href="#fiber">Explore the opportunity ↓</a>
          </div>
          <div className="vf-stats">
            <div><strong>5,340+</strong><span>Fiber Sales reported sales</span></div>
            <div><strong>143</strong><span>Reps with a sale</span></div>
            <div><strong>130+</strong><span>Cities knocked</span></div>
          </div>
          <p className="vf-foot">Partner program statistics from Fiber Sales, reference snapshot Nov 29, 2026. Counts may change. Results vary.</p>
        </div>
      </section>

      <section className="vf-sec" id="fiber">
        <div className="v-wrap">
          <Head n="01" label="Fiber" kicker="First, understand what you’re selling." title="Better internet. A real reason to knock." />
          <div className="vf-compare">
            <div className="vf-glass vf-dark"><span className="v-eyebrow">Older cable services</span><strong>Shared capacity</strong>
              <p>Neighborhood cable networks can experience congestion at busy hours. Actual performance varies.</p>
              <div className="vf-bar"><i style={{ width: '25%' }} /></div><small>Example upload: 10–35 Mbps</small></div>
            <div className="vf-glass vf-dark"><span className="v-eyebrow">Fiber</span><strong>More upload headroom</strong>
              <p>Fiber plans can offer significantly stronger upload speeds for work, gaming and connected homes.</p>
              <div className="vf-bar"><i style={{ width: '95%' }} /></div><small>Example 1 Gig fiber upload: up to 1,000 Mbps</small></div>
          </div>
          <p className="vf-sub">The job is to help homeowners compare speed, reliability and price so they can make an informed choice. Speeds and availability depend on plan and address.</p>
          <div className="vf-grid2">
            <div className="vf-glass"><span className="vf-num">The market</span><div className="vf-big v-red">46%</div>
              <h3>Of homes passed have subscribed to fiber</h3>
              <p>Fiber Sales cites a U.S. fiber take rate around 46%, which leaves substantial room for adoption.</p></div>
            <div className="vf-glass"><span className="vf-num">The skill</span><h3>Conversations turn interest into action.</h3>
              <p>Listen, answer questions, explain options, handle rejection and build consistency in the field.</p>
              <List items={['Communicate with anyone', 'Build resilience and discipline', 'Learn to sell by doing']} /></div>
          </div>
          <div className="vf-inline">{open && <ApplyNow where="fiber" />}<small>You can apply at any point.</small></div>
          <Next to="markets" label="02 Markets" />
        </div>
      </section>

      <section className="vf-sec vf-alt" id="markets">
        <div className="v-wrap">
          <Head n="02" label="Markets" kicker="Where the work happens." title="New places. Real teams. Fresh opportunity." />
          <div className="vf-grid2">
            <div className="vf-market"><h3>19 states</h3><p>Reported by the Fiber Sales partner program</p></div>
            <div>
              <p className="vf-sub">Sales markets can change with provider demand. Teams work neighborhoods with fiber availability and focus on reaching eligible households.</p>
              <List items={['Team-based field work', 'Travel and housing support described by the program', 'New markets as opportunities open']} />
              <p className="vf-foot">Availability, travel, housing and support depend on program terms and assignment. Confirm them with Fiber Sales before committing.</p>
              {open && <ApplyNow where="markets" />}
            </div>
          </div>
          <Next to="training" label="03 Training" />
        </div>
      </section>

      <section className="vf-sec" id="training">
        <div className="v-wrap">
          <Head n="03" label="Training" kicker="How new reps improve." title="Get coached. Get reps. Get better." />
          <div className="vf-grid2">
            <div className="vf-image" role="img" aria-label="Abstract office-and-field workspace, no people shown" />
            <div className="vf-glass"><span className="vf-num">Field development</span><h3>You’re not expected to figure it all out alone.</h3>
              <p>The Fiber Sales program describes field coaching, regular training and a repeatable sales playbook.</p>
              <List items={['Practical sales playbook', 'Weekly training sessions', 'Field support from team leaders']} />
              {open && <ApplyNow where="training" />}</div>
          </div>
          <div className="vf-ribbon"><span>Practice, coaching and consistent field activity are central to the program.</span><a href="#pay">See pay details ↓</a></div>
          <Next to="pay" label="04 Pay" />
        </div>
      </section>

      <section className="vf-sec vf-pay" id="pay">
        <div className="v-wrap">
          <Head n="04" label="Pay" kicker="Understand how compensation works." title="Commission per install. No stated earnings cap." />
          <div className="vf-grid2">
            <div className="vf-glass"><span className="vf-num">Compensation</span><h3 className="vf-stat">100%</h3>
              <p>Commission-based, with weekly payments and a statement per installation, as described by Fiber Sales.</p></div>
            <div className="vf-glass"><span className="vf-num">Historical example</span><h3 className="vf-stat">$8K+</h3>
              <p>Top weeks shown on the Fiber Sales website. This is a past high result, not typical, guaranteed or expected income.</p></div>
          </div>
          <div className="vf-glass" style={{ marginTop: 20 }}><span className="vf-num">Program reported payroll</span><div className="vf-big">$828,837</div>
            <p>Paid to 166 people, according to a Fiber Sales website snapshot from Nov 29, 2026. These are partner-wide historical figures, not VOLT-specific results.</p></div>
          <p className="vf-foot">All earnings depend on individual production, installations, market conditions and applicable program terms. Review housing and travel support before joining.</p>
          <div className="vf-inline">{open && <ApplyNow where="pay" />}<small>Review complete terms with Fiber Sales.</small></div>
          <Next to="receipts" label="05 Receipts" />
        </div>
      </section>

      <section className="vf-sec vf-receipts" id="receipts">
        <div className="v-wrap">
          <Head n="05" label="Receipts" kicker="Proof, not promises." title="Understand the numbers behind the opportunity." />
          <p className="vf-sub">Fiber Sales publishes sales, payroll and installation results. We summarize publicly described partner results without presenting them as guaranteed applicant outcomes.</p>
          <div className="vf-grid3">
            <div className="vf-glass"><b>Installed sales</b><strong>87%</strong><span>Partner-reported rate for October sales</span></div>
            <div className="vf-glass"><b>Time to install</b><strong>3 days</strong><span>Partner-reported historical figure</span></div>
            <div className="vf-glass"><b>Team history</b><strong>4+ yrs</strong><span>Experience building D2D teams</span></div>
          </div>
          <p className="vf-foot">Historical examples are not guarantees of future performance.</p>
          <div className="vf-inline">{open && <ApplyNow where="receipts" />}</div>
          <Next to="partners" label="06 Partners" />
        </div>
      </section>

      <section className="vf-sec" id="partners">
        <div className="v-wrap">
          <Head n="06" label="Partners" kicker="How the provider-side model works." title="Field teams built for real production." />
          <div className="vf-steps">
            {[['Find the gaps', 'Focus on locations where internet providers need more customer connections.'],
              ['Recruit and train', 'Build and support reps with structured training and in-person coaching.'],
              ['Talk to homeowners', 'Help customers understand the available fiber offers and choose whether to switch.'],
              ['Track outcomes', 'Coach teams using installations, cancellations and field performance.']].map(([t, d], i) => (
              <div className="vf-step" key={t}><span className="vf-num">0{i + 1}</span><strong>{t}</strong><p>{d}</p></div>
            ))}
          </div>
          <p className="vf-foot">VOLT Marketing is an authorized recruiting partner of Fiber Sales and recruits for the same sales program.</p>
          <div className="vf-inline">{open && <ApplyNow where="partners" />}</div>
          <Next to="join" label="07 Join" />
        </div>
      </section>

      <section className="vf-sec vf-join" id="join">
        <div className="v-wrap">
          <span className="v-eyebrow">07 / Join</span>
          <h2>Ready to get started?</h2>
          <p className="vf-sub">You don’t need a separate VOLT job application. Create or sign into your VOLT account, then complete the application on Fiber Sales.</p>
          {open && <ApplyNow where="close" white />}
          <p className="vf-foot">The full application is completed on Fiber Sales.</p>
          {onTalent && <button type="button" className="v-btn v-btn--ghost" onClick={onTalent} data-talent="opportunity">Get Future Opportunities</button>}
        </div>
      </section>
      <div className="v-page"><Link to="/volt" className="v-btn v-btn--line v-btn--sm">← All opportunities</Link></div>
    </div>
  )
}
