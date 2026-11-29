// VOLT Applicants workspace + recruiting campaigns (2026-11-28).
// One row per person (REP ID) with their project applications; a person
// drawer for the next step; campaigns built from a selection or a saved view.
// Every number and stage comes from the server (/volt/ops/:org/applicants).
import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useLocation, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { api } from '../../api/client'
import { Modal } from './VoltDialogs'
import { fmtDate } from './voltApi'
import './volt-applicants.css'

const msg = (e) => e?.message || 'Something went wrong.'
const clean = (f) => Object.fromEntries(Object.entries(f).filter(([, v]) => v !== '' && v != null))
const when = (iso) => {
  if (!iso) return '—'
  const d = new Date(iso.endsWith('Z') ? iso : iso + 'Z')
  const today = new Date()
  const y = new Date(); y.setDate(today.getDate() - 1)
  const t = d.toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit', timeZone: 'America/Chicago' })
  const day = (x) => x.toLocaleDateString('en-US', { timeZone: 'America/Chicago' })
  if (day(d) === day(today)) return `Today, ${t}`
  if (day(d) === day(y)) return `Yesterday, ${t}`
  return `${d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', timeZone: 'America/Chicago' })}, ${t}`
}
const dueText = (iso) => (iso ? new Date(iso + 'T12:00:00').toLocaleDateString('en-US', { month: 'short', day: 'numeric' }) : '')
function Err({ children }) { return children ? <div className="v-alert v-alert--err" role="alert">{children}</div> : null }
export function StageChip({ stage, label }) { return <span className={`va-stage va-stage--${stage}`}>{label}</span> }

// ── Applicants list ─────────────────────────────────────────────────────────

export function Applicants({ orgId, ops }) {
  const base = `/volt-ops/${orgId}`
  const navigate = useNavigate()
  const [sp, setSp] = useSearchParams()
  const f = Object.fromEntries(sp.entries())
  const [data, setData] = useState(null)
  const [err, setErr] = useState('')
  const [open, setOpen] = useState(null)
  const [picked, setPicked] = useState(() => new Set())
  const [allMatching, setAllMatching] = useState(null)   // {count} when "every matching person" is chosen
  const [bulk, setBulk] = useState(null)
  const [note, setNote] = useState('')
  const canWrite = ops.home?.access === 'owner' || ops.home?.access === 'staff'
  const seq = useRef(0)
  const load = useCallback(() => {
    const n = ++seq.current
    return api.get(`/volt/ops/${orgId}/applicants`, { params: clean(f) })
      .then((x) => { if (n === seq.current) { setData(x); setErr('') } })
      .catch((e) => { if (n === seq.current) setErr(msg(e)) })
  }, [orgId, sp.toString()]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { load() }, [load])
  // Changing what the list shows clears the selection, so a bulk action never
  // reaches people staff can no longer see.
  const filterKey = JSON.stringify({ ...f, page: undefined, sort: undefined, dir: undefined })
  useEffect(() => { setPicked(new Set()); setAllMatching(null) }, [filterKey])
  const set = (patch) => setSp(clean({ ...f, page: '', ...patch }))
  const items = data?.items || []
  const pageAll = items.length > 0 && items.every((r) => picked.has(r.serial))
  const count = allMatching ? allMatching.count : picked.size
  const filters = clean({ ...f, page: undefined, sort: undefined, dir: undefined, page_size: undefined })
  const selection = allMatching ? { filters, expected_count: allMatching.count } : { serials: [...picked] }
  function toggle(s) { setAllMatching(null); setPicked((p) => { const n = new Set(p); n.has(s) ? n.delete(s) : n.add(s); return n }) }
  function togglePage() {
    setAllMatching(null)
    setPicked((p) => { const n = new Set(p); items.forEach((r) => (pageAll ? n.delete(r.serial) : n.add(r.serial))); return n })
  }
  async function selectAll() {
    try {
      const r = await api.post(`/volt/ops/${orgId}/applicants/selection`, { filters })
      setPicked(new Set(r.serials)); setAllMatching({ count: r.count })
    } catch (e) { setErr(msg(e)) }
  }
  function createCampaign() {
    navigate(`${base}/campaigns/new`, { state: { audience: allMatching ? { filters: { ...filters, view: f.view || 'all' } } : { serials: [...picked] }, count } })
  }
  async function runBulk(body) {
    try {
      const r = await api.post(`/volt/ops/${orgId}/applicants/bulk`, { ...body, selection })
      setNote(`${r.affected} ${r.affected === 1 ? 'person' : 'people'} updated` + (r.skipped?.length ? `; ${r.skipped.length} skipped (${r.skipped.slice(0, 3).map((s) => `${s.rep_id}: ${s.reason}`).join('; ')}${r.skipped.length > 3 ? '…' : ''})` : '') + '.')
      setBulk(null); setPicked(new Set()); setAllMatching(null); load()
    } catch (e) { setBulk(null); setErr(msg(e)); if (e.detail?.code === 'selection_changed') { setAllMatching(null); load() } }
  }
  const s = data?.summary
  const sort = (k) => set({ sort: k, dir: f.sort === k && f.dir !== 'asc' ? 'asc' : 'desc' })
  return (
    <div className="va" data-page="applicants">
      <div className="va-top">
        <div><h2 className="va-h1">Applicants</h2><p className="va-sub">Know who applied. Move each person forward.</p></div>
        {canWrite && <Link className="v-btn v-btn--red va-cta" to={`${base}/campaigns/new`} data-create-campaign>📣 Create campaign</Link>}
      </div>
      <div className="va-tiles" role="group" aria-label="Summary">
        {[['new', 'New', s?.new, '👤'], ['due', 'Needs follow-up', s?.needs_follow_up, '⏱'], ['interview_booked', 'Interview booked', s?.interview_booked, '📅'], ['onboarding', 'Onboarding', s?.onboarding, '✓']].map(([v, l, n, i]) => (
          <button type="button" key={v} className="va-tile" onClick={() => set({ view: v })} data-tile={v}>
            <span className="va-tile-i" aria-hidden="true">{i}</span><span><span className="va-tile-l">{l}</span><b>{n ?? '–'}</b></span></button>))}
      </div>
      <div className="va-views" role="tablist" aria-label="Saved views">
        {(data?.views || []).map((v) => (
          <button key={v.key} type="button" role="tab" aria-selected={(f.view || 'all') === v.key}
            className={`va-chip${(f.view || 'all') === v.key ? ' is-on' : ''}`} onClick={() => set({ view: v.key === 'all' ? '' : v.key })} data-view={v.key}>
            {v.label} ({v.count})</button>))}
      </div>
      <div className="va-filters">
        <input className="va-search" type="search" placeholder="Search name, email, phone or REP ID" defaultValue={f.q || ''} aria-label="Search applicants"
          onKeyDown={(e) => { if (e.key === 'Enter') set({ q: e.currentTarget.value.trim() }) }} onBlur={(e) => { if ((e.target.value.trim()) !== (f.q || '')) set({ q: e.target.value.trim() }) }} data-search />
        <select aria-label="Project" value={f.project || ''} onChange={(e) => set({ project: e.target.value })}>
          <option value="">Project: All</option>{(data?.projects || []).map((p) => <option key={p.key} value={p.key}>{p.name}</option>)}</select>
        <select aria-label="Stage" value={f.stage || ''} onChange={(e) => set({ stage: e.target.value })}>
          <option value="">Stage: All</option>{(data?.stages || []).map((p) => <option key={p.key} value={p.key} title={p.rule}>{p.label}</option>)}</select>
        <select aria-label="Owner" value={f.assigned || ''} onChange={(e) => set({ assigned: e.target.value })}>
          <option value="">Owner: All</option><option value="none">Unassigned</option>
          {(data?.staff || []).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select>
        <label className="v-check va-test"><input type="checkbox" checked={f.include_test === '1'} onChange={(e) => set({ include_test: e.target.checked ? '1' : '' })} /> Show test records</label>
      </div>
      <Err>{err}</Err>
      {note && <div className="v-alert v-alert--ok" role="status">{note} <button type="button" className="v-btn v-btn--link" onClick={() => setNote('')}>Dismiss</button></div>}
      {count > 0 && (
        <div className="va-bulk" data-bulk>
          <b data-selected-count={count}>{count} selected{allMatching ? ' (every matching person)' : ''}</b>
          {!allMatching && data && data.total > picked.size && pageAll && <button type="button" className="v-btn v-btn--link" onClick={selectAll} data-select-all>Select all {data.total} matching</button>}
          <button type="button" className="v-btn v-btn--link" onClick={() => { setPicked(new Set()); setAllMatching(null) }}>Clear</button>
          {canWrite && <span className="va-bulk-btns">
            <button type="button" className="v-btn v-btn--red v-btn--sm" onClick={createCampaign} data-bulk-campaign>✉ Send message</button>
            <button type="button" className="v-btn v-btn--red v-btn--sm" onClick={() => setBulk('invite')}>📅 Invite to interview</button>
            <button type="button" className="v-btn v-btn--red v-btn--sm" onClick={() => setBulk('assign')} data-bulk-assign>👤 Assign owner</button>
            <button type="button" className="v-btn v-btn--line v-btn--sm" onClick={() => setBulk('next')}>Set next step</button></span>}
        </div>)}
      <div className="va-table-wrap">
        <table className="va-table" data-table="applicants">
          <thead><tr>
            <th className="va-cb"><input type="checkbox" aria-label="Select this page" checked={pageAll} onChange={togglePage} data-select-page /></th>
            <th><button type="button" className="va-sort" onClick={() => sort('name')}>Applicant ↕</button></th>
            <th>Project</th>
            <th><button type="button" className="va-sort" onClick={() => sort('stage')}>Stage ↕</button></th>
            <th>Recruiter / owner</th>
            <th><button type="button" className="va-sort" onClick={() => sort('last_contact')}>Last contact ↕</button></th>
            <th><button type="button" className="va-sort" onClick={() => sort('due')}>Next step ↕</button></th>
          </tr></thead>
          <tbody>
            {data && items.length === 0 && <tr><td colSpan="7" className="v-muted">Nobody matches.</td></tr>}
            {!data && <tr><td colSpan="7" className="v-muted">Loading…</td></tr>}
            {items.map((r) => (
              <tr key={r.serial} className={picked.has(r.serial) ? 'is-picked' : ''} data-row={r.serial}>
                <td className="va-cb"><input type="checkbox" aria-label={`Select ${r.name}`} checked={picked.has(r.serial)} onChange={() => toggle(r.serial)} /></td>
                <td className="va-who"><button type="button" className="va-name" onClick={() => setOpen(r.serial)}>{r.name}</button>
                  <span className="va-meta">{r.phone || 'No phone'} · <span className="v-mono">{r.rep_id}</span></span>
                  <span className="va-meta">{r.email || 'No email'}</span>
                  {(r.is_test || r.email_opt_out || r.unread_replies > 0) && <span className="va-flags">
                    {r.is_test && <span className="v-tag v-tag--line">Test</span>}
                    {r.email_opt_out && <span className="v-tag v-tag--line">Email opt-out</span>}
                    {r.unread_replies > 0 && <span className="v-tag" data-unread>{r.unread_replies} new repl{r.unread_replies === 1 ? 'y' : 'ies'}</span>}</span>}</td>
                <td>{r.applications.length ? r.applications.map((a) => <div key={a.id} className="va-proj">{(a.project_key || '').toUpperCase()}</div>) : <span className="v-muted">None</span>}</td>
                <td>{r.applications.length > 1
                  ? r.applications.map((a) => <div key={a.id} className="va-proj-stage"><StageChip stage={a.stage} label={a.stage_label} /></div>)
                  : <StageChip stage={r.stage} label={r.stage_label} />}</td>
                <td className="va-small">{r.referral || <span className="v-muted">Direct signup</span>}<br />
                  {r.assigned_to ? <>Owner: <b>{r.assigned_to}</b></> : <span className="va-unassigned">Unassigned</span>}</td>
                <td className="va-small">{when(r.last_contact_at)}<br /><span className="v-muted">{r.last_contact || 'No contact yet'}</span></td>
                <td className="va-small">{r.next_action_label ? <>{r.next_action_label}{r.next_action_due && <><br /><span className={r.overdue ? 'va-overdue' : r.due_today ? 'va-today' : 'v-muted'}>
                  {r.overdue ? 'Overdue · ' : r.due_today ? 'Due today · ' : 'Due '}{dueText(r.next_action_due)}</span></>}</> : <span className="v-muted">No next step set</span>}</td>
              </tr>))}
          </tbody>
        </table>
      </div>
      {data && data.pages > 1 && (
        <div className="va-pager">
          <button type="button" className="v-btn v-btn--line v-btn--sm" disabled={data.page <= 1} onClick={() => setSp(clean({ ...f, page: String(data.page - 1) }))}>← Previous</button>
          <span className="v-small">Page {data.page} of {data.pages} · {data.total} people</span>
          <button type="button" className="v-btn v-btn--line v-btn--sm" disabled={data.page >= data.pages} onClick={() => setSp(clean({ ...f, page: String(data.page + 1) }))}>Next →</button>
        </div>)}
      {data && data.pages <= 1 && <p className="v-small v-muted" data-total={data.total}>{data.total} {data.total === 1 ? 'person' : 'people'}</p>}
      {bulk && <BulkDialog kind={bulk} count={count} data={data} onClose={() => setBulk(null)} onRun={runBulk} />}
      {open && <ApplicantDrawer orgId={orgId} serial={open} canWrite={canWrite} onClose={() => { setOpen(null); load() }} />}
    </div>
  )
}

function BulkDialog({ kind, count, data, onClose, onRun }) {
  const [v, setV] = useState({ assigned_user_id: '', next_action: 'follow_up', next_action_due: '', next_action_note: '', project: data?.projects?.[0]?.key || '' })
  const [busy, setBusy] = useState(false)
  const title = { assign: 'Assign owner', next: 'Set next step', invite: 'Invite to interview' }[kind]
  async function go() {
    setBusy(true)
    if (kind === 'assign') await onRun({ action: 'assign', assigned_user_id: v.assigned_user_id || null })
    else if (kind === 'next') await onRun({ action: 'next_action', next_action: v.next_action, next_action_due: v.next_action_due || null, next_action_note: v.next_action_note })
    else await onRun({ action: 'invite_interview', project: v.project })
    setBusy(false)
  }
  return (
    <Modal title={title} onClose={onClose} name="bulk">
      <p>This applies to <b data-affected>{count} {count === 1 ? 'person' : 'people'}</b>.</p>
      {kind === 'assign' && <label className="v-label">Owner<select value={v.assigned_user_id} onChange={(e) => setV({ ...v, assigned_user_id: e.target.value })} data-autofocus>
        <option value="">Unassigned</option>{(data?.staff || []).map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select></label>}
      {kind === 'next' && <>
        <label className="v-label">Next step<select value={v.next_action} onChange={(e) => setV({ ...v, next_action: e.target.value })}>
          {(data?.next_actions || []).map((s) => <option key={s.key} value={s.key}>{s.label}</option>)}</select></label>
        <label className="v-label">Due<input type="date" value={v.next_action_due} onChange={(e) => setV({ ...v, next_action_due: e.target.value })} /></label>
        <label className="v-label">Note<input value={v.next_action_note} onChange={(e) => setV({ ...v, next_action_note: e.target.value })} /></label></>}
      {kind === 'invite' && <>
        <label className="v-label">Project<select value={v.project} onChange={(e) => setV({ ...v, project: e.target.value })}>
          {(data?.projects || []).map((p) => <option key={p.key} value={p.key}>{p.name}</option>)}</select></label>
        <p className="v-small v-muted">This opens the interview Zoom step so they can pick a time. Only applications staff approved are invited; anyone else is listed as skipped. To email them, create an Interview invite campaign after.</p></>}
      <div className="v-row" style={{ marginTop: 14 }}><button type="button" className="v-btn v-btn--line" onClick={onClose}>Cancel</button>
        <button type="button" className="v-btn v-btn--red" disabled={busy} onClick={go} data-bulk-confirm>{busy ? 'Working…' : `Apply to ${count}`}</button></div>
    </Modal>
  )
}

// ── Person drawer ───────────────────────────────────────────────────────────

const CONVO = { email_out: 'Email sent', reply_in: 'Reply received', reply_out: 'Reply sent' }
const EMAIL_STATE = { sent: 'sent', queued: 'sending', failed: 'failed', skipped: 'not sent' }
const ACTION_TEXT = {
  assigned: 'Owner changed', next_action: 'Next step set', note_added: 'Note added', contact_logged: 'Contact logged',
  interview_outcome: 'Interview outcome recorded', onboarding_opened: 'Onboarding opened', status: 'Status changed',
  schedule_stage: 'Zoom step changed', email_opt_out: 'Opted out of email', email_opt_in: 'Email allowed again',
  staff_email: 'Email sent by staff', onboarding_task_done: 'Onboarding task done', onboarding_task_added: 'Onboarding task added',
}

export function ApplicantDrawer({ orgId, serial, canWrite, onClose }) {
  const [d, setD] = useState(null)
  const [err, setErr] = useState('')
  const [form, setForm] = useState(null)
  const [busy, setBusy] = useState(false)
  const [compose, setCompose] = useState(false)
  const [noteText, setNoteText] = useState('')
  const url = `/volt/ops/${orgId}/applicants/${serial}`
  const take = (x) => { setD(x); setForm({ assigned_user_id: x.assigned_user_id || '', next_action: x.next_action || '', next_action_due: x.next_action_due || '', next_action_note: x.next_action_note || '' }) }
  useEffect(() => { api.get(url).then(take).catch((e) => setErr(msg(e))) }, [url])
  useEffect(() => { const k = (e) => { if (e.key === 'Escape' && !compose) onClose() }; document.addEventListener('keydown', k); return () => document.removeEventListener('keydown', k) }, [compose, onClose])
  async function call(fn) { setBusy(true); setErr(''); try { take(await fn()) } catch (e) { setErr(msg(e)) } finally { setBusy(false) } }
  const save = () => call(() => api.patch(`${url}/work`, { ...form, assigned_user_id: form.assigned_user_id || null, next_action: form.next_action || null, mark_read: true }))
  const logCall = () => call(() => api.patch(`${url}/work`, { log_contact: 'call' }))
  return (
    <div className="v-drawer-bg" onClick={(e) => { if (e.target === e.currentTarget) onClose() }}>
      <aside className="v-drawer va-drawer" role="dialog" aria-modal="true" aria-labelledby="va-person-h" data-applicant-drawer={serial}>
        <div className="va-dhead"><div><h2 id="va-person-h">{d?.name || 'Loading…'} <span className="va-rep v-mono">{d?.rep_id}</span></h2>
          {d && <div className="va-dchips">{d.applications.map((a) => <span key={a.id} className="va-dchip">{(a.project_key || '').toUpperCase()} · {a.stage_label}</span>)}
            {!d.applications.length && <span className="va-dchip">No application</span>}</div>}</div>
          <button type="button" className="va-x" aria-label="Close" onClick={onClose}>×</button></div>
        <Err>{err}</Err>
        {d && form && <>
          <ul className="va-contact">
            <li>📞 {d.phone ? <a href={`tel:${d.phone}`}>{d.phone}</a> : <span className="v-muted">No phone on file</span>}</li>
            <li>✉ {d.email || <span className="v-muted">No email on file</span>}{d.email_opt_out && <span className="v-tag v-tag--line" style={{ marginLeft: 6 }}>Opted out of recruiting email</span>}</li>
            {(d.city || d.state) && <li>📍 {[d.city, d.state].filter(Boolean).join(', ')}</li>}
            <li>👥 {d.referral || 'Direct signup'}</li>
            <li>🗂 Recruiter directory: {d.recruiter_directory ? 'listed' : 'not listed'} <span className="v-muted">(separate from their application stage)</span></li>
            <li>Signed up {fmtDate(d.signed_up_at)}</li>
          </ul>
          <div className="va-actions">
            <button type="button" className="va-act" disabled title={d.channels.text.reason} aria-describedby="va-text-why">💬 Text</button>
            <button type="button" className="va-act" disabled={!canWrite || !d.channels.email.available} title={d.channels.email.reason || ''} onClick={() => setCompose(true)} data-email>✉ Email</button>
            {d.channels.call.available ? <a className="va-act" href={`tel:${d.phone}`} onClick={() => canWrite && logCall()} data-call>📞 Call</a>
              : <button type="button" className="va-act" disabled title={d.channels.call.reason}>📞 Call</button>}
          </div>
          <p className="v-small v-muted" id="va-text-why">Text: {d.channels.text.reason}{!d.channels.email.available && <> · Email: {d.channels.email.reason}</>}</p>

          <section className="va-sec"><h3>Next step</h3>
            <dl className="va-dl">
              <dt>Stage</dt><dd><StageChip stage={d.stage} label={d.stage_label} /></dd>
              <dt>Last contact</dt><dd>{when(d.last_contact_at)}<br /><span className="v-muted">{d.last_contact || 'No contact yet'}</span></dd>
              {d.unread_replies > 0 && <><dt>Replies</dt><dd><b>{d.unread_replies} unread</b> · <Link to={`/volt-ops/${orgId}/email`}>Open support email</Link></dd></>}
            </dl>
            <fieldset className="va-form" disabled={!canWrite || busy}>
              <label className="v-label">Owner<select value={form.assigned_user_id} onChange={(e) => setForm({ ...form, assigned_user_id: e.target.value })} data-owner>
                <option value="">Unassigned</option>{d.staff.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select></label>
              <label className="v-label">Next action<select value={form.next_action} onChange={(e) => setForm({ ...form, next_action: e.target.value })} data-next-action>
                <option value="">None</option>{d.next_actions.map((s) => <option key={s.key} value={s.key}>{s.label}</option>)}</select></label>
              <label className="v-label">Due<input type="date" value={form.next_action_due} onChange={(e) => setForm({ ...form, next_action_due: e.target.value })} /></label>
              <label className="v-label">Note<input value={form.next_action_note} maxLength={1000} onChange={(e) => setForm({ ...form, next_action_note: e.target.value })} /></label>
              <button type="button" className="v-btn v-btn--red va-save" onClick={save} data-save-next>Save next step</button>
            </fieldset>
          </section>

          {d.applications.map((a) => <AppBlock key={a.id} orgId={orgId} serial={serial} a={a} outcomes={d.outcomes} canWrite={canWrite} busy={busy} call={call} />)}

          <section className="va-sec"><h3>Notes</h3>
            {canWrite && <div className="va-note-new"><textarea rows={2} value={noteText} maxLength={4000} placeholder="Add a note for the team" onChange={(e) => setNoteText(e.target.value)} aria-label="New note" />
              <button type="button" className="v-btn v-btn--black v-btn--sm" disabled={!noteText.trim() || busy} onClick={() => call(() => api.post(`${url}/notes`, { body: noteText })).then(() => setNoteText(''))}>Add note</button></div>}
            {d.notes.length === 0 ? <p className="v-small v-muted">No notes yet.</p> : d.notes.map((n) => <div key={n.id} className="va-note"><p>{n.body}</p><span className="v-small v-muted">{n.by} · {when(n.at)}</span></div>)}
          </section>

          <section className="va-sec"><h3>Conversation</h3>
            {d.conversation.length === 0 ? <p className="v-small v-muted">No emails yet.</p> : <ul className="va-convo">{d.conversation.map((m, i) => (
              <li key={i} className={`va-convo--${m.kind}`}><b>{CONVO[m.kind]}</b>{m.kind === 'email_out' && <span className="v-muted"> ({EMAIL_STATE[m.state] || m.state})</span>} · <span className="v-muted">{when(m.at)}</span><br />
                <span>{m.subject}</span>{m.preview && <p className="v-small">{m.preview}</p>}{m.error && m.state !== 'sent' && <p className="v-small v-muted">{m.error}</p>}</li>))}</ul>}
          </section>

          <section className="va-sec"><h3>Campaigns</h3>
            {d.campaigns.length === 0 ? <p className="v-small v-muted">Not in any campaign.</p> : d.campaigns.map((c) => (
              <p key={c.campaign_id} className="v-small"><Link to={`/volt-ops/${orgId}/campaigns/${c.campaign_id}`}>{c.name}</Link> · {c.state.replace('_', ' ')}{c.state_reason ? ` (${c.state_reason})` : ''}</p>))}
            {canWrite && <button type="button" className="v-btn v-btn--link" onClick={() => call(() => api.post(`${url}/email-preference`, { opt_out: !d.email_opt_out }))}>
              {d.email_opt_out ? 'Allow recruiting email again (they asked)' : 'Stop recruiting email to this person'}</button>}
          </section>

          <section className="va-sec"><h3>Activity</h3>
            <ul className="va-activity">{d.history.slice(0, 30).map((h, i) => (
              <li key={i}><b>{ACTION_TEXT[h.action] || h.action.replace(/_/g, ' ')}</b>{h.new && !['note_added'].includes(h.action) ? ` · ${h.new}` : ''}<br /><span className="v-small v-muted">{when(h.at)} · {h.by || 'System'}</span></li>))}
              <li><b>Signed up</b><br /><span className="v-small v-muted">{when(d.signed_up_at)}</span></li></ul>
          </section>
        </>}
        {compose && d && <ComposeEmail orgId={orgId} d={d} onClose={() => setCompose(false)} onSent={(x) => { take(x); setCompose(false) }} />}
      </aside>
    </div>
  )
}

function AppBlock({ orgId, serial, a, outcomes, canWrite, busy, call }) {
  const url = `/volt/ops/${orgId}/applicants/${serial}/applications/${a.id}`
  const [oc, setOc] = useState({ outcome: 'move_forward', note: '', close_application: false })
  const [task, setTask] = useState('')
  const interviewed = a.sessions.some((s) => s.kind === 'interview')
  return (
    <section className="va-sec va-app" data-app={a.project_key}>
      <h3>{a.project} <span className="v-mono v-small">{a.ref}</span></h3>
      <p><StageChip stage={a.stage} label={a.stage_label} /> <span className="v-small v-muted">Status: {a.status_label}{a.return_reason ? ` · returned: ${a.return_reason}` : ''}</span></p>
      <h4>Readiness checklist</h4>
      <ul className="va-ready">{a.readiness.map((r) => <li key={r.label} className={r.done ? 'is-done' : ''}><span aria-hidden="true">{r.done ? '☑' : '☐'}</span> {r.label}<span className="v-sr">{r.done ? ' (done)' : ' (not yet)'}</span></li>)}</ul>
      {a.unfinished?.length > 0 && <p className="v-small">Still to finish: {a.unfinished.join('; ')}</p>}
      <h4>Documents</h4>
      {a.documents.length === 0 ? <p className="v-small v-muted">None required.</p> : <ul className="va-docs">{a.documents.map((x) => (
        <li key={x.key}>{x.label}: <b>{{ requested: 'not uploaded', under_review: 'waiting for review', accepted: 'accepted', replace: 'replacement needed' }[x.state] || x.state}</b>{x.reason && <span className="v-muted"> ({x.reason})</span>}</li>))}</ul>}
      <h4>Interview</h4>
      {a.sessions.length === 0 ? <p className="v-small v-muted">{a.schedule_stage ? `Zoom ${a.schedule_stage} step is open; no time booked.` : 'No interview scheduled.'}</p>
        : a.sessions.map((s) => <p key={s.session_id} className="v-small">{s.kind} · {when(s.starts_at)} · booking {s.booking}{s.attendance ? ` · ${s.attendance.replace('_', '-')}` : ''}</p>)}
      {a.outcome ? <p className="v-small">Outcome: <b>{a.outcome.label}</b>{a.outcome.note ? ` — ${a.outcome.note}` : ''} <span className="v-muted">({a.outcome.by}, {when(a.outcome.at)})</span></p>
        : canWrite && ['submitted', 'approved'].includes(a.status) && (interviewed || a.status === 'approved') && (
          <fieldset className="va-outcome" disabled={busy}><legend className="v-small"><b>Record interview outcome</b></legend>
            <select value={oc.outcome} onChange={(e) => setOc({ ...oc, outcome: e.target.value })} aria-label="Outcome">{outcomes.map((o) => <option key={o.key} value={o.key}>{o.label}</option>)}</select>
            <input placeholder="Note (optional)" value={oc.note} onChange={(e) => setOc({ ...oc, note: e.target.value })} aria-label="Outcome note" />
            {oc.outcome === 'not_moving_forward' && <label className="v-check"><input type="checkbox" checked={oc.close_application} onChange={(e) => setOc({ ...oc, close_application: e.target.checked })} /> Also close this application</label>}
            <button type="button" className="v-btn v-btn--black v-btn--sm" onClick={() => call(() => api.post(`${url}/outcome`, oc))}>Save outcome</button>
            {oc.outcome === 'move_forward' && <p className="v-small v-muted">Moving forward approves the application (if it isn't already) and opens three onboarding tasks you can edit. It does not mark anyone Started.</p>}
          </fieldset>)}
      {(a.onboarding.length > 0 || a.status === 'approved') && <>
        <h4>Onboarding</h4>
        <ul className="va-tasks">{a.onboarding.map((t) => (
          <li key={t.id}><label className="v-check"><input type="checkbox" checked={!!t.done_at} disabled={!canWrite || busy || a.status === 'started'}
            onChange={(e) => call(() => api.post(`${url}/onboarding`, { task_id: t.id, done: e.target.checked }))} /> {t.label}</label>
            {t.done_at && <span className="v-small v-muted"> · {t.done_by}, {when(t.done_at)}</span>}</li>))}</ul>
        {canWrite && a.status === 'approved' && <div className="va-note-new"><input value={task} placeholder="Add an onboarding task" onChange={(e) => setTask(e.target.value)} aria-label="New onboarding task" />
          <button type="button" className="v-btn v-btn--line v-btn--sm" disabled={!task.trim() || busy} onClick={() => call(() => api.post(`${url}/onboarding`, { add: task })).then(() => setTask(''))}>Add</button></div>}
        {canWrite && a.status === 'approved' && <button type="button" className="v-btn v-btn--red v-btn--sm" disabled={!a.can_start || busy}
          title={a.can_start ? '' : 'Every onboarding task must be done first'} onClick={() => call(() => api.post(`${url}/start`, {}))} data-start>Mark Started</button>}
      </>}
      <p className="v-small"><Link to={`/volt-ops/${orgId}/review?app=${a.id}`}>Open the full application file</Link> to review answers, documents and status.</p>
    </section>
  )
}

function ComposeEmail({ orgId, d, onClose, onSent }) {
  const [v, setV] = useState({ subject: '', text: `Hi ${(d.name || '').split(' ')[0]},\n\n` })
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const key = useMemo(() => Math.random().toString(36).slice(2) + Date.now(), [])
  async function send() {
    setBusy(true); setErr('')
    try {
      const r = await api.post(`/volt/ops/${orgId}/applicants/${d.serial}/email`, { ...v, idempotency_key: key })
      if (r.state !== 'sent' && r.state !== 'skipped') setErr(`Not sent yet: ${r.error || r.state}. It will retry automatically.`)
      onSent(r.person)
    } catch (e) { setErr(msg(e)) } finally { setBusy(false) }
  }
  return (
    <Modal title={`Email ${d.name}`} onClose={onClose} name="compose">
      <p className="v-small v-muted">From {d.channels.email.via} to {d.email}. Their reply lands in Support email.</p>
      <label className="v-label">Subject<input value={v.subject} maxLength={200} onChange={(e) => setV({ ...v, subject: e.target.value })} data-autofocus /></label>
      <label className="v-label">Message<textarea rows={8} value={v.text} onChange={(e) => setV({ ...v, text: e.target.value })} /></label>
      <Err>{err}</Err>
      <div className="v-row"><button type="button" className="v-btn v-btn--line" onClick={onClose}>Cancel</button>
        <button type="button" className="v-btn v-btn--red" disabled={busy || !v.subject.trim() || !v.text.trim()} onClick={send}>{busy ? 'Sending…' : 'Send email'}</button></div>
    </Modal>
  )
}

// ── Campaigns ───────────────────────────────────────────────────────────────

const CAMP_STATE = { draft: 'Draft', active: 'Sending', paused: 'Paused', completed: 'Completed', canceled: 'Canceled' }
const REC_STATE = { active: 'In sequence', paused_reply: 'Replied (paused)', completed: 'Did it', finished: 'All messages sent', stopped: 'Stopped' }
const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']

export function Campaigns({ orgId, ops }) {
  const { cid } = useParams()
  const base = `/volt-ops/${orgId}/campaigns`
  const [list, setList] = useState(null)
  const [err, setErr] = useState('')
  const canWrite = ops.home?.access === 'owner' || ops.home?.access === 'staff'
  const load = useCallback(() => api.get(`/volt/ops/${orgId}/campaigns`).then(setList).catch((e) => setErr(msg(e))), [orgId])
  useEffect(() => { load() }, [load, cid])
  if (cid === 'new') return <Composer orgId={orgId} meta={list} canWrite={canWrite} />
  if (cid) return <CampaignView orgId={orgId} cid={cid} meta={list} canWrite={canWrite} />
  return (
    <div className="va" data-page="campaigns">
      <div className="va-top"><div><h2 className="va-h1">Campaigns</h2><p className="va-sub">Email a group of applicants for one purpose. Replies pause, bookings stop reminders.</p></div>
        {canWrite && <Link className="v-btn v-btn--red va-cta" to={`${base}/new`}>📣 Create campaign</Link>}</div>
      <Err>{err}</Err>
      <div className="va-table-wrap"><table className="va-table" data-table="campaigns">
        <thead><tr><th>Campaign</th><th>Status</th><th>People</th><th>Messages</th><th>Launched</th></tr></thead>
        <tbody>
          {list && list.items.length === 0 && <tr><td colSpan="5" className="v-muted">No campaigns yet.</td></tr>}
          {list?.items.map((c) => (
            <tr key={c.id}><td><Link to={`${base}/${c.id}`}><b>{c.name}</b></Link><br /><span className="v-small v-muted">{c.purpose_label} · {c.channel === 'email' ? 'Email' : 'Text'}{c.project_key ? ` · ${c.project_key.toUpperCase()}` : ''}</span></td>
              <td><span className={`va-stage va-camp--${c.status}`}>{CAMP_STATE[c.status]}</span></td>
              <td className="va-small">{c.people.enrolled} enrolled<br /><span className="v-muted">{c.people.replied} replied · {c.people.completed} did it · {c.people.stopped} stopped</span></td>
              <td className="va-small">{c.messages.sent} sent · {c.messages.queued} waiting<br /><span className="v-muted">{c.messages.failed} failed</span></td>
              <td className="va-small">{c.launched_at ? when(c.launched_at) : '—'}{c.launched_by && <><br /><span className="v-muted">{c.launched_by}</span></>}</td></tr>))}
        </tbody></table></div>
    </div>
  )
}

function Composer({ orgId, meta, canWrite }) {
  const loc = useLocation()
  const navigate = useNavigate()
  const fromList = loc.state?.audience
  const [v, setV] = useState(null)
  const [prev, setPrev] = useState(null)
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const [confirm, setConfirm] = useState(false)
  const launchKey = useMemo(() => Math.random().toString(36).slice(2) + Date.now(), [])
  useEffect(() => {
    if (!meta || v) return
    const p = meta.purposes[0]
    setV({ purpose: p.key, name: p.label, channel: 'email', project_key: '', steps: p.steps.map((s) => ({ ...s })),
      send_window: { ...meta.default_window }, audience: fromList || { filters: { view: 'new' } } })
  }, [meta]) // eslint-disable-line react-hooks/exhaustive-deps
  if (!canWrite) return <p className="v-muted">View-only access can't create campaigns.</p>
  if (!v) return <p className="v-muted">Loading…</p>
  const usePeople = Array.isArray(v.audience.serials)
  function setPurpose(key) {
    const p = meta.purposes.find((x) => x.key === key)
    setV({ ...v, purpose: key, name: v.name === meta.purposes.find((x) => x.key === v.purpose)?.label ? p.label : v.name, steps: p.steps.map((s) => ({ ...s })) })
    setPrev(null)
  }
  const step = (i, patch) => { setV({ ...v, steps: v.steps.map((s, j) => (j === i ? { ...s, ...patch } : s)) }); setPrev(null) }
  async function review() {
    setBusy(true); setErr('')
    try {
      const body = { ...v, project_key: v.project_key || null, steps: v.steps.map((s, i) => ({ ...s, delay_hours: i === 0 ? 0 : Number(s.delay_hours) })) }
      const r = prev ? await api.patch(`/volt/ops/${orgId}/campaigns/${prev.campaign.id}`, body) : await api.post(`/volt/ops/${orgId}/campaigns`, body)
      setPrev(r)
    } catch (e) { setErr(msg(e)) } finally { setBusy(false) }
  }
  async function launch() {
    setBusy(true); setErr('')
    try {
      await api.post(`/volt/ops/${orgId}/campaigns/${prev.campaign.id}/launch`, { confirm_count: prev.audience.count, launch_key: launchKey })
      navigate(`/volt-ops/${orgId}/campaigns/${prev.campaign.id}`)
    } catch (e) { setConfirm(false); setErr(msg(e)); if (e.detail?.code === 'audience_changed') review() } finally { setBusy(false) }
  }
  const purpose = meta.purposes.find((x) => x.key === v.purpose)
  return (
    <div className="va va-composer" data-page="composer">
      <p className="v-small"><Link to={`/volt-ops/${orgId}/campaigns`}>← Campaigns</Link></p>
      <h2 className="va-h1">New campaign</h2>
      <div className="va-comp-grid">
        <div className="va-comp-form">
          <label className="v-label">What is it for?<select value={v.purpose} onChange={(e) => setPurpose(e.target.value)} data-purpose>
            {meta.purposes.map((p) => <option key={p.key} value={p.key}>{p.label}</option>)}</select></label>
          <p className="v-small v-muted">Goes to people at: {purpose.eligible.join(', ')}. Anyone else in the audience is listed as excluded.</p>
          <label className="v-label">Name<input value={v.name} maxLength={120} onChange={(e) => setV({ ...v, name: e.target.value })} /></label>
          <div className="va-two">
            <label className="v-label">Channel<select value={v.channel} onChange={(e) => { setV({ ...v, channel: e.target.value }); setPrev(null) }}>
              {meta.channels.map((c) => <option key={c.key} value={c.key}>{c.label}{c.available ? '' : ' (not set up)'}</option>)}</select></label>
            <label className="v-label">Project<select value={v.project_key} onChange={(e) => { setV({ ...v, project_key: e.target.value }); setPrev(null) }}>
              <option value="">Their most advanced application</option><option value="aca">ACA</option><option value="fiber">Fiber</option></select></label>
          </div>
          {v.channel === 'text' && <div className="v-alert v-alert--info">{meta.channels.find((c) => c.key === 'text').reason} Text campaigns can't be launched.</div>}
          <fieldset className="v-fieldset"><legend><b>Audience</b></legend>
            {usePeople ? <p>{v.audience.serials.length} selected {v.audience.serials.length === 1 ? 'person' : 'people'} from the Applicants list.
              <button type="button" className="v-btn v-btn--link" onClick={() => { setV({ ...v, audience: { filters: { view: 'new' } } }); setPrev(null) }}>Use a saved view instead</button></p>
              : <label className="v-label">Saved view<select value={v.audience.filters?.view || 'all'} onChange={(e) => { setV({ ...v, audience: { filters: { ...(v.audience.filters || {}), view: e.target.value } } }); setPrev(null) }} data-audience-view>
                {['all', 'new', 'incomplete', 'missing_documents', 'awaiting_response', 'interview_ready', 'interview_booked', 'onboarding', 'unassigned'].map((k) => <option key={k} value={k}>{k.replace(/_/g, ' ')}</option>)}</select>
                {v.audience.filters && Object.keys(v.audience.filters).length > 1 && <span className="v-small v-muted">Plus the filters you had on the Applicants list.</span>}</label>}
          </fieldset>
          <fieldset className="v-fieldset"><legend><b>Messages</b> <span className="v-small v-muted">Fill-ins: {meta.fields.map((x) => `{${x}}`).join(' ')}</span></legend>
            {v.steps.map((s, i) => (
              <div key={i} className="va-step" data-step={i + 1}>
                <div className="va-two"><b>Message {i + 1}</b>{i === 0 ? <span className="v-small v-muted">Sends at launch (inside the sending window)</span>
                  : <label className="v-small">Wait <input type="number" min="1" max="720" value={s.delay_hours} onChange={(e) => step(i, { delay_hours: e.target.value })} style={{ width: 70 }} /> hours after the previous one</label>}</div>
                <input aria-label={`Subject ${i + 1}`} value={s.subject} onChange={(e) => step(i, { subject: e.target.value })} />
                <textarea aria-label={`Message ${i + 1}`} rows={6} value={s.body} onChange={(e) => step(i, { body: e.target.value })} />
                {v.steps.length > 1 && <button type="button" className="v-btn v-btn--link" onClick={() => { setV({ ...v, steps: v.steps.filter((_, j) => j !== i) }); setPrev(null) }}>Remove message</button>}
              </div>))}
            {v.steps.length < 5 && <button type="button" className="v-btn v-btn--line v-btn--sm" onClick={() => { setV({ ...v, steps: [...v.steps, { delay_hours: 48, subject: '', body: '' }] }); setPrev(null) }}>+ Add a follow-up</button>}
          </fieldset>
          <fieldset className="v-fieldset"><legend><b>Sending window</b> <span className="v-small v-muted">Central time</span></legend>
            <div className="va-two"><label className="v-small">From <select value={v.send_window.start} onChange={(e) => { setV({ ...v, send_window: { ...v.send_window, start: Number(e.target.value) } }); setPrev(null) }}>
              {Array.from({ length: 24 }, (_, h) => <option key={h} value={h}>{h}:00</option>)}</select></label>
              <label className="v-small">to <select value={v.send_window.end} onChange={(e) => { setV({ ...v, send_window: { ...v.send_window, end: Number(e.target.value) } }); setPrev(null) }}>
                {Array.from({ length: 24 }, (_, h) => <option key={h + 1} value={h + 1}>{h + 1}:00</option>)}</select></label></div>
            <div className="va-days">{DAYS.map((dn, i) => <label key={dn} className="v-check"><input type="checkbox" checked={v.send_window.days.includes(i)}
              onChange={(e) => { setV({ ...v, send_window: { ...v.send_window, days: e.target.checked ? [...v.send_window.days, i] : v.send_window.days.filter((x) => x !== i) } }); setPrev(null) }} /> {dn}</label>)}</div>
          </fieldset>
          <Err>{err}</Err>
          <button type="button" className="v-btn v-btn--black" onClick={review} disabled={busy} data-review>{busy ? 'Checking…' : prev ? 'Update preview' : 'Review audience and preview'}</button>
        </div>
        <div className="va-comp-preview" aria-live="polite">
          {!prev ? <div className="v-card"><p className="v-muted">Review the audience to see exactly who gets this, who is left out and why, and the message as each person will see it. Nothing sends until you press Launch.</p></div> : <>
            <div className="v-card va-aud" data-audience-count={prev.audience.count}>
              <p className="va-big"><b>{prev.audience.count}</b> {prev.audience.count === 1 ? 'person' : 'people'} will get message 1</p>
              <p className="v-small v-muted">{prev.audience.requested} in the audience · {prev.audience.excluded.length} excluded · duplicates removed · each person is checked again before every message</p>
              <p className="v-small">From: <b>{prev.sender}</b> · Channel: {prev.campaign.channel === 'email' ? 'Email' : 'Text'}</p>
              {prev.channel_problem && <div className="v-alert v-alert--err">{prev.channel_problem}</div>}
              {prev.audience.excluded.length > 0 && <details><summary className="v-small">Excluded ({prev.audience.excluded.length})</summary>
                <ul className="va-excl">{prev.audience.excluded.map((x) => <li key={x.serial}>{x.name || x.rep_id} <span className="v-mono">{x.rep_id}</span>: {x.reason}</li>)}</ul></details>}
              {prev.audience.eligible.length > 0 && <details><summary className="v-small">Recipients ({prev.audience.eligible.length})</summary>
                <ul className="va-excl">{prev.audience.eligible.map((x) => <li key={x.serial}>{x.name} <span className="v-mono">{x.rep_id}</span> · {x.stage_label}</li>)}</ul></details>}
            </div>
            {prev.preview_for && <p className="v-small v-muted">Preview for {prev.preview_for.name} ({prev.preview_for.rep_id})</p>}
            {prev.messages.map((m) => (
              <div key={m.step} className="v-card va-msg"><p className="v-small v-muted">Message {m.step} · {m.after_hours === 0 ? 'at launch' : `${m.after_hours} hours after launch`} (inside the window)</p>
                <iframe title={`Message ${m.step} preview`} sandbox="" srcDoc={m.html} className="va-frame" /></div>))}
            <button type="button" className="v-btn v-btn--red va-launch" disabled={busy || !prev.audience.count || !prev.channel_ready} onClick={() => setConfirm(true)} data-launch>Launch to {prev.audience.count}</button>
            <p className="v-small v-muted">Saved as a draft. You can leave and come back from the Campaigns list.</p>
          </>}
        </div>
      </div>
      {confirm && prev && <Modal title="Launch this campaign?" onClose={() => setConfirm(false)} name="launch">
        <p>Email <b>{prev.audience.count} {prev.audience.count === 1 ? 'person' : 'people'}</b> from {prev.sender}, {v.steps.length} message{v.steps.length === 1 ? '' : 's'}, {DAYS.filter((_, i) => v.send_window.days.includes(i)).join(' ')} {v.send_window.start}:00–{v.send_window.end}:00 Central.</p>
        <p className="v-small v-muted">If the audience changed since this preview, nothing is sent and you'll see the new count.</p>
        <div className="v-row"><button type="button" className="v-btn v-btn--line" onClick={() => setConfirm(false)}>Cancel</button>
          <button type="button" className="v-btn v-btn--red" disabled={busy} onClick={launch} data-launch-confirm>{busy ? 'Launching…' : `Launch to ${prev.audience.count}`}</button></div>
      </Modal>}
    </div>
  )
}

function CampaignView({ orgId, cid, canWrite }) {
  const [d, setD] = useState(null)
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const url = `/volt/ops/${orgId}/campaigns/${cid}`
  const load = useCallback(() => api.get(url).then(setD).catch((e) => setErr(msg(e))), [url])
  useEffect(() => { load() }, [load])
  async function act(fn) { setBusy(true); setErr(''); try { await fn(); await load() } catch (e) { setErr(msg(e)) } finally { setBusy(false) } }
  if (!d) return <><Err>{err}</Err><p className="v-muted">Loading…</p></>
  const c = d.campaign
  return (
    <div className="va" data-page="campaign" data-campaign={c.id}>
      <p className="v-small"><Link to={`/volt-ops/${orgId}/campaigns`}>← Campaigns</Link></p>
      <div className="va-top"><div><h2 className="va-h1">{c.name}</h2><p className="va-sub">{c.purpose_label} · <span className={`va-stage va-camp--${c.status}`}>{CAMP_STATE[c.status]}</span>{c.launched_at && <> · launched {when(c.launched_at)} by {c.launched_by}</>}</p></div>
        {canWrite && <span className="va-bulk-btns">
          {c.status === 'active' && <button type="button" className="v-btn v-btn--line" disabled={busy} onClick={() => act(() => api.post(`${url}/status`, { status: 'paused' }))}>Pause</button>}
          {c.status === 'paused' && <button type="button" className="v-btn v-btn--black" disabled={busy} onClick={() => act(() => api.post(`${url}/status`, { status: 'active' }))}>Resume</button>}
          {c.messages.failed > 0 && <button type="button" className="v-btn v-btn--line" disabled={busy} onClick={() => act(() => api.post(`${url}/retry`))}>Retry {c.messages.failed} failed</button>}
          {['draft', 'active', 'paused'].includes(c.status) && <button type="button" className="v-btn v-btn--line" disabled={busy} onClick={() => act(() => api.post(`${url}/status`, { status: 'canceled' }))}>Cancel campaign</button>}
          {c.status === 'draft' && <Link className="v-btn v-btn--red" to={`/volt-ops/${orgId}/campaigns/new`}>New draft</Link>}</span>}
      </div>
      <Err>{err}</Err>
      <div className="va-tiles">
        {[['Enrolled', c.people.enrolled], ['Replied', c.people.replied], ['Did it', c.people.completed], ['Stopped', c.people.stopped], ['Sent', c.messages.sent], ['Waiting', c.messages.queued], ['Failed', c.messages.failed]].map(([l, n]) => (
          <div key={l} className="va-tile va-tile--flat"><span><span className="va-tile-l">{l}</span><b>{n}</b></span></div>))}
      </div>
      <p className="v-small v-muted">{c.delivery_note}</p>
      {c.status === 'draft' && d.audience && <p>Draft: {d.audience.count} would get it now. <Link to={`/volt-ops/${orgId}/campaigns/new`}>Start a new draft</Link> to change it.</p>}
      <div className="va-table-wrap"><table className="va-table" data-table="recipients">
        <thead><tr><th>Person</th><th>State</th><th>Messages</th><th>Next</th></tr></thead>
        <tbody>{d.recipients.length === 0 && <tr><td colSpan="4" className="v-muted">Nobody enrolled yet.</td></tr>}
          {d.recipients.map((r) => (
            <tr key={r.serial}><td><b>{r.name}</b><br /><span className="v-mono v-small">{r.rep_id}</span></td>
              <td className="va-small">{REC_STATE[r.state] || r.state}{r.reason && <><br /><span className="v-muted">{r.reason}</span></>}
                {r.state === 'paused_reply' && canWrite && <><br /><button type="button" className="v-btn v-btn--link" onClick={() => act(() => api.post(`${url}/recipients/${r.serial}/resume`))}>Resume their messages</button></>}</td>
              <td className="va-small">{r.messages.length === 0 ? <span className="v-muted">None yet</span> : r.messages.map((m) => <Fragment key={m.step}>#{m.step} {EMAIL_STATE[m.state] || m.state}{m.sent_at ? ` ${when(m.sent_at)}` : ''}{m.error && m.state === 'failed' ? ` (${m.error})` : ''}<br /></Fragment>)}</td>
              <td className="va-small">{r.state === 'active' && r.next_send_at ? `Message ${r.next_step} · ${when(r.next_send_at)}` : '—'}</td></tr>))}
        </tbody></table></div>
      <details className="va-sec"><summary><b>Messages and window</b></summary>
        {c.steps.map((s, i) => <div key={i} className="v-card va-msg"><p className="v-small v-muted">Message {i + 1}{i ? ` · ${s.delay_hours} h after the previous` : ' · at launch'}</p><b>{s.subject}</b><pre className="va-pre">{s.body}</pre></div>)}
        <p className="v-small">Window: {DAYS.filter((_, i) => c.send_window.days.includes(i)).join(' ')} {c.send_window.start}:00–{c.send_window.end}:00 Central</p></details>
    </div>
  )
}

// ── public unsubscribe page (/volt/optout/:slug?t=…) ────────────────────────

export function VoltOptOut() {
  const { slug } = useParams()
  const [sp] = useSearchParams()
  const t = sp.get('t') || ''
  const [state, setState] = useState(null)
  const [err, setErr] = useState('')
  useEffect(() => { api.get(`/volt/public/${slug}/optout`, { params: { t } }).then(setState).catch((e) => setErr(msg(e))) }, [slug, t])
  async function stop() { try { setState(await api.post(`/volt/public/${slug}/optout`, { t })) } catch (e) { setErr(msg(e)) } }
  return (
    <div className="volt"><div className="v-wrap v-center"><div className="v-card" style={{ maxWidth: 480 }}>
      <h2>VOLT Marketing emails</h2>
      <Err>{err}</Err>
      {state && (state.opted_out
        ? <p data-opted-out>You won't get recruiting emails from VOLT Marketing anymore. Messages about an application you're actively working on may still reach you; reply to any of them if you have questions.</p>
        : <><p>Stop recruiting emails from VOLT Marketing?</p><button type="button" className="v-btn v-btn--red" onClick={stop} data-optout>Unsubscribe</button></>)}
    </div></div></div>
  )
}
