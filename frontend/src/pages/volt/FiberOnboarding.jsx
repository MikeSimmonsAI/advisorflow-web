/* VOLT - Fiber D2D Sales onboarding handoff (DEV-9).
 *
 * VOLT recruits; Fiber Sales runs the real onboarding on its own website.
 * Nothing here recreates that application. The applicant card sends the person
 * through an authenticated server call that records the click first, and the
 * operations tracker lets authorized staff confirm completion BY HAND after
 * checking the Fiber Sales dashboard. A click never means "completed".
 */
import { useCallback, useEffect, useState } from 'react'
import { api } from '../../api/client'
import { fmtDateTime, volt } from './voltApi'

const msg = (e) => e?.message || 'Something went wrong.'

export function OnboardingCard({ app, me, reload }) {
  const ob = app.onboarding
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  async function go() {
    if (busy) return
    setBusy(true); setErr('')
    try {
      const r = await volt.continueOnboarding(app.id)   // click recorded server-side first
      window.location.assign(r.url)
    } catch (e) { setErr(msg(e)); setBusy(false) }
  }
  const confirmed = ob.verification === 'confirmed'
  return (
    <section className="v-panel" aria-labelledby="v-onb-h" data-onboarding>
      <h3 id="v-onb-h">{ob.eligible ? 'Your VOLT application is saved.' : 'Fiber Sales onboarding'}</h3>
      {ob.eligible ? (
        <>
          <p><b>Next step: Complete your Fiber Sales onboarding.</b></p>
          <p className="v-small v-muted">You will leave VOLT and go to Fiber Sales' own website. Fiber Sales, not VOLT, runs that onboarding. You can come back here any time to open it again.</p>
          <button type="button" className="v-btn v-btn--red" onClick={go} disabled={busy} aria-busy={busy} data-onboarding-continue>
            {busy ? 'Opening Fiber Sales…' : 'Continue to Fiber Sales Onboarding'}
          </button>
        </>
      ) : (
        <p className="v-muted">Finish and submit your VOLT application. Then you can continue to Fiber Sales onboarding from here.</p>
      )}
      {err && <div className="v-alert v-alert--err" role="alert">{err}</div>}
      <dl className="v-small" style={{ marginTop: 12 }}>
        <dt><b>Account</b></dt>
        <dd>{me?.profile?.first_name} {me?.profile?.last_name} · {me?.profile?.email}{me?.profile?.phone ? ` · ${me.profile.phone}` : ''}</dd>
        <dt><b>Onboarding link</b></dt>
        <dd data-onboarding-clicked>{ob.link_clicked ? `Opened (last on ${fmtDateTime(ob.last_click_at)})` : 'Not opened yet'}</dd>
        <dt><b>Onboarding status</b></dt>
        <dd data-onboarding-status>{confirmed ? 'Confirmed by VOLT' : 'Not yet verified by VOLT'}</dd>
      </dl>
      <p className="v-small v-muted">Opening the link does not complete onboarding. VOLT confirms completion by hand after checking with Fiber Sales.</p>
    </section>
  )
}

export function FiberOnboardingTracker({ orgId, ops }) {
  const canWrite = ops?.home?.access === 'owner' || ops?.home?.access === 'staff'
  const [data, setData] = useState(null)
  const [err, setErr] = useState('')
  const [notes, setNotes] = useState({})
  const [busy, setBusy] = useState('')
  const load = useCallback(() => api.get(`/volt/ops/${orgId}/onboarding/fiber`).then(setData).catch((e) => setErr(msg(e))), [orgId])
  useEffect(() => { load() }, [load])
  async function set(row, status) {
    setBusy(row.application_id); setErr('')
    try {
      await api.post(`/volt/ops/${orgId}/applications/${row.application_id}/onboarding`, { status, note: notes[row.application_id] || undefined })
      setNotes((n) => ({ ...n, [row.application_id]: '' }))
      await load()
    } catch (e) { setErr(msg(e)) } finally { setBusy('') }
  }
  const m = data?.metrics || {}
  return (
    <>
      <h2 style={{ fontSize: 30, letterSpacing: '-.04em' }}>Fiber D2D Sales Onboarding Tracker</h2>
      <p className="v-small v-muted">A click only means the applicant opened the Fiber Sales link. Confirm completion only after checking the Fiber Sales dashboard.</p>
      {err && <div className="v-alert v-alert--err" role="alert">{err}</div>}
      <div className="v-panel" style={{ display: 'flex', gap: 24, flexWrap: 'wrap' }}>
        <div><b style={{ fontSize: 28 }}>{m.registered ?? 0}</b><div className="v-small v-muted">VOLT registrations</div></div>
        <div><b style={{ fontSize: 28 }}>{m.clicked ?? 0}</b><div className="v-small v-muted">Applicants clicked link</div></div>
        <div><b style={{ fontSize: 28 }}>{m.clicks ?? 0}</b><div className="v-small v-muted">Total link clicks</div></div>
        <div><b style={{ fontSize: 28 }}>{m.confirmed ?? 0}</b><div className="v-small v-muted">Manually confirmed</div></div>
      </div>
      <div className="v-scroll">
        <table className="v-table" data-table="fiber-onboarding">
          <thead><tr><th>Applicant</th><th>Location</th><th>VOLT application</th><th>Clicks</th><th>First / last click</th><th>Verification</th>{canWrite && <th>Confirm</th>}</tr></thead>
          <tbody>
            {data === null ? <tr><td colSpan={7}>Loading…</td></tr> : data.rows.length === 0 ? <tr><td colSpan={7}>No Fiber D2D Sales applicants yet.</td></tr> : data.rows.map((r) => (
              <tr key={r.application_id} data-row={r.application_id}>
                <td><b>{r.name}</b><div className="v-small">{r.email}</div><div className="v-small">{r.phone}</div></td>
                <td>{[r.city, r.state].filter(Boolean).join(', ')}</td>
                <td>{fmtDateTime(r.applied_at)}<div className="v-small v-muted">{r.reference}</div></td>
                <td>{r.click_count}</td>
                <td className="v-small">{r.link_clicked ? <>{fmtDateTime(r.first_click_at)}<br />{fmtDateTime(r.last_click_at)}</> : 'Not yet clicked'}</td>
                <td>
                  <span className={`v-tag ${r.verification === 'confirmed' ? 'v-tag--ok' : 'v-tag--line'}`}>{r.verification_label}</span>
                  {r.verification === 'confirmed' && <div className="v-small v-muted">{r.verified_by || 'Staff'} · {fmtDateTime(r.verified_at)}</div>}
                  {r.verification_note && <div className="v-small v-muted">{r.verification_note}</div>}
                </td>
                {canWrite && (
                  <td>
                    <input aria-label={`Note for ${r.name}`} placeholder="Note (optional)" maxLength={1000}
                           value={notes[r.application_id] || ''} onChange={(e) => setNotes({ ...notes, [r.application_id]: e.target.value })} />
                    {r.verification === 'confirmed'
                      ? <button type="button" className="v-btn v-btn--line v-btn--sm" disabled={busy === r.application_id} onClick={() => set(r, 'not_confirmed')}>Remove confirmation</button>
                      : <button type="button" className="v-btn v-btn--red v-btn--sm" disabled={busy === r.application_id} onClick={() => set(r, 'confirmed')}>Confirm completed</button>}
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  )
}
