/* CAMPAIGN PROGRESS (owner, Nov 7): one campaign's whole roster - every family
   in exactly one group - what went out each day, what is due in the next
   seven days, whether the senders are keeping up, and the sending days and
   hours. GET /program/command/campaign-progress, read-only, counts only.
   "Attempted" texts are provider accepts; "delivered" is carrier-confirmed. */
import { useCallback, useEffect, useState } from 'react'
import { api } from '../../../api/client'
import { Chip, Empty, ErrorLine, Kpi, Loading, Panel, ago, errText, num } from './ui'

const GROUPS = [
  ['source_records', 'Total roster', 'users', 'slate', 'Source rows'],
  ['families', 'Unique families', 'users', 'slate', 'One per person'],
  ['approved_families', 'Approved', 'check', 'blue', 'Families'],
  ['not_approved', 'Not approved', 'clock', 'slate', 'In the campaign, never approved'],
  ['excluded', 'Excluded', 'pause', 'slate', 'Duplicate of another campaign'],
  ['data_review', 'Needs review', 'alert', 'gold', 'Location / data check'],
  ['not_started', 'Not started', 'clock', 'gold', 'Approved, waiting'],
  ['active', 'Active', 'bolt', 'teal', 'Still moving'],
  ['stopped', 'Stopped', 'alert', 'red', 'STOP, reply, person, booked'],
  ['completed', 'Completed', 'check', 'green', 'All touches done'],
  ['held', 'Held', 'pause', 'gold', 'Texts on recovery hold'],
]
const DAY_COLS = [
  ['sms_attempted', 'Texts attempted'], ['sms_delivered', 'Delivered'], ['sms_failed', 'Failed'],
  ['email_sent', 'Emails sent'], ['email_bounced', 'Bounced'], ['email_blocked', 'Blocked'],
  ['replies', 'Replies'], ['handoffs', 'Handoffs'], ['appointments', 'Booked'],
]
const dayName = d => new Date(`${d}T12:00:00`).toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' })
const dateOnly = iso => (iso ? new Date(iso).toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric', timeZone: 'America/Chicago' }) : '—')

// THE OUTREACH PIPELINE (Nov 17): what is left to enroll and how long it lasts.
// An empty pool with healthy senders is a used-up audience, never shown as a failure.
function Pipeline({ p }) {
  const re = p.reengagement
  return (
    <section className="sci-hint" aria-label="Outreach pipeline" style={{ marginBottom: 10, padding: "10px 12px", borderRadius: 12 }}>
      <div className="sci-row-gap" style={{ flexWrap: 'wrap' }}>
        <Chip tone={p.ready > 0 ? 'ok' : 'warn'}>{p.ready == null ? 'Counting…' : `${num(p.ready)} ready to enroll`}</Chip>
        <span className="sci-micro">Today's target {num(p.daily_target)} · enrolled today {num(p.enrolled_today)}</span>
        {p.ready > 0 && <span className="sci-micro">Pool lasts about {num(p.days_of_pool_left)} day{p.days_of_pool_left === 1 ? '' : 's'} (empty around {dateOnly(`${p.pool_empty_on}T18:00:00Z`)})</span>}
      </div>
      {p.warning && <p className="sci-micro" style={{ margin: '6px 0 0' }}><b>Audience running out.</b> {p.warning}</p>}
      <p className="sci-micro sci-muted" style={{ margin: '6px 0 0' }}>
        Campaigns on: {(p.active_campaigns || []).map(c => `${c.name} (${num(c.families)})`).join(' · ') || 'none'}.
        {' '}{p.next_wave?.exists ? `${p.next_wave.name}: ${p.next_wave.on ? 'on' : 'off'}, ${num(p.next_wave.families)} families - wording from General Survey.` : ''}
      </p>
      {p.rerun && <p className="sci-micro" style={{ margin: '4px 0 0' }}>
        <b>Starting over (Re-engagement wording):</b> {num(p.rerun.started)} started · {num(p.rerun.queued)} waiting ({num(p.rerun.never_reached_queued)} never reached go first, then {num(p.rerun.no_reply_queued)} who didn't reply) · {num(p.rerun.skipped)} left out at start time · from Fri Nov 20, inside the daily 40.
      </p>}
      {re && <p className="sci-micro sci-muted" style={{ margin: '4px 0 0' }}>
        Re-engagement (separate, off): {num(re.families_finished)} finished families with no reply · {num(re.eligible_now)} past the {re.policy.rest_days}-day rest
        {re.first_eligible_on ? ` · first eligible ${dateOnly(`${re.first_eligible_on}T18:00:00Z`)}` : ''} · wording {re.campaign.ready ? 'ready' : 'not reviewed yet'}.
      </p>}
    </section>
  )
}

export default function CampaignProgress() {
  const [campaign, setCampaign] = useState('')
  const [d, setD] = useState(null)
  const [err, setErr] = useState('')
  const load = useCallback(() => {
    api.get(`/program/command/campaign-progress${campaign ? `?campaign=${encodeURIComponent(campaign)}` : ''}`)
      .then(x => { setD(x); setErr('') }).catch(e => setErr(errText(e)))
  }, [campaign])
  useEffect(() => { load(); const t = setInterval(load, 120000); return () => clearInterval(t) }, [load])
  const r = d?.report
  const ro = r?.roster || {}
  const sched = r ? Object.values(r.scheduler || {}) : []
  const healthy = sched.length && sched.every(s => s.healthy)
  return (
    <Panel title="Campaign progress" labelledBy="sci-campprog"
      aside={d?.campaigns?.length ? (
        <select className="sci-input sm" aria-label="Campaign" value={campaign || r?.campaign?.key || ''} onChange={e => setCampaign(e.target.value)}>
          {d.campaigns.map(c => <option key={c.key} value={c.key}>{c.name}{c.active ? '' : ' (off)'}</option>)}
        </select>) : null}>
      <ErrorLine text={err} />
      {!d && !err ? <Loading label="Counting the roster…" /> : !r ? (!err && <Empty>No campaign to show.</Empty>) : (
        <>
          <p className="sci-micro sci-muted" style={{ margin: '0 0 10px' }}>
            Sending: <b>{r.window.label}</b>. Daily batch: {r.daily_batch.on ? `${r.daily_batch.count} a day, ${r.daily_batch.days_label.toLowerCase()} from ${r.daily_batch.start}${r.daily_batch.next_day ? `, next ${dayName(r.daily_batch.next_day)}` : ''} · ${r.daily_batch.ready_now == null ? '—' : num(r.daily_batch.ready_now)} ready now${r.daily_batch.ready ? ` (${num(r.daily_batch.ready.text_email)} text + email, ${num(r.daily_batch.ready.email_only)} email only)` : ''}` : 'off'}.
            {r.daily_batch.last_run && <> Last batch {ago(r.daily_batch.last_run.at)}: {num(r.daily_batch.last_run.approved ?? 0)} enrolled{r.daily_batch.last_run.email_only ? ` (${num(r.daily_batch.last_run.email_only)} email only)` : ''}.</>}
            {' '}Texts: {r.schedule.sms_steps.length} (days {r.schedule.sms_steps.map(s => s.day).join(', ')}). Emails: {r.schedule.email_touches}, every {r.schedule.email_every_days} days.
          </p>
          {r.pipeline && <Pipeline p={r.pipeline} />}
          {r.program && <p className="sci-micro sci-muted" style={{ margin: '0 0 8px' }}>
            Whole workspace: {num(r.program.real_records)} real source rows ({num(r.program.real_families)} families) · {num(r.program.unassigned_records)} with no campaign · {num(r.program.test_records_left_out)} test / simulation rows left out of every count.
          </p>}
          <section className="sci-kpis four" aria-label="Roster">
            {GROUPS.map(([k, label, icon, tone, note]) => <Kpi key={k} icon={icon} tone={tone} value={ro[k] ?? 0} label={label} note={note} />)}
          </section>
          {r.daily_batch.ready?.skipped && Object.keys(r.daily_batch.ready.skipped).length > 0 && (
            <p className="sci-micro sci-muted" style={{ marginTop: 8 }}>Not picked by the daily batch (whole workspace): {Object.entries(r.daily_batch.ready.skipped).sort((x, y) => y[1] - x[1]).map(([k, v]) => `${v} ${k.toLowerCase()}`).join(' · ')}</p>
          )}
          {ro.not_started > 0 && r.not_started_why && (
            <p className="sci-micro" style={{ marginTop: 8 }}>Not started: {Object.entries(r.not_started_why).map(([k, v]) => `${v} ${k.toLowerCase()}`).join(' · ')}</p>
          )}
          {ro.stopped > 0 && (
            <p className="sci-micro sci-muted">Stopped: {num(r.stopped_why.stop_dnc)} DNC / STOP · {num(r.stopped_why.replied)} replied · {num(r.stopped_why.person_has_it)} with a person · {num(r.stopped_why.appointment)} booked</p>
          )}
          <div className="sci-row-gap" style={{ margin: '10px 0', flexWrap: 'wrap' }}>
            <Chip tone={healthy ? 'ok' : 'bad'}>{healthy ? 'Senders running' : 'Check the senders'}</Chip>
            {sched.length > 0 && <span className="sci-micro">Text sender last ran {ago(r.scheduler.cadence_loop?.last_run) || '—'}</span>}
            <Chip tone={r.overdue.count ? 'warn' : 'ok'} plain>{r.overdue.count ? `${r.overdue.count} touches overdue (oldest ${ago(r.overdue.oldest_due)})` : 'Nothing overdue'}</Chip>
            <span className="sci-micro">Still to go: {num(r.remaining.sms_touches)} texts, {num(r.remaining.email_touches)} emails · last one expected {dateOnly(r.remaining.expected_last_touch)}</span>
          </div>
          <div className="sci-tablewrap">
            <table className="sci-table compact">
              <caption className="sci-micro sci-muted" style={{ textAlign: 'left' }}>Last 7 days (Central)</caption>
              <thead><tr><th scope="col">Day</th>{DAY_COLS.map(([k, l]) => <th key={k} scope="col">{l}</th>)}</tr></thead>
              <tbody>
                {r.daily.map(row => <tr key={row.day}><th scope="row">{dayName(row.day)}</th>{DAY_COLS.map(([k]) => <td key={k}>{num(row[k])}</td>)}</tr>)}
                <tr><th scope="row">7 days</th>{DAY_COLS.map(([k]) => <td key={k}><b>{num(r.week[k])}</b></td>)}</tr>
              </tbody>
            </table>
          </div>
          <div className="sci-tablewrap" style={{ marginTop: 10 }}>
            <table className="sci-table compact">
              <caption className="sci-micro sci-muted" style={{ textAlign: 'left' }}>Next 7 days - scheduled, if nobody replies or stops</caption>
              <thead><tr><th scope="col">Day</th><th scope="col">Texts scheduled</th><th scope="col">Emails scheduled</th></tr></thead>
              <tbody>{r.next_7_days.map(x => <tr key={x.day}><th scope="row">{dayName(x.day)}</th><td>{num(x.sms)}</td><td>{num(x.email)}</td></tr>)}</tbody>
            </table>
          </div>
          <p className="sci-micro sci-muted" style={{ marginTop: 6 }}>Updated {ago(r.generated_at)}. Texts "attempted" were accepted by the provider; "delivered" means the carrier confirmed it.</p>
        </>
      )}
    </Panel>
  )
}
