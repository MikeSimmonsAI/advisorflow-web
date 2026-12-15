// VOLT recruiting prospects (2026-12-15) - OWNER PREVIEW.
// People known only by a name and phone number (for example a group chat's
// members). Each import is its own campaign list. Nothing here sends a
// message: staff record status, interest and notes. The server refuses every
// request from a login that is not the owner.
import { useCallback, useEffect, useState } from 'react'
import { api } from '../../api/client'
import './volt-applicants.css'

const msg = (e) => e?.message || 'Something went wrong.'
const when = (iso) => (iso ? new Date(iso).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' }) : '—')

function ImportPanel({ orgId, onDone }) {
  const [open, setOpen] = useState(false)
  const [name, setName] = useState('')
  const [source, setSource] = useState('')
  const [csv, setCsv] = useState('')
  const [busy, setBusy] = useState(false)
  const [out, setOut] = useState(null)
  const [err, setErr] = useState('')
  const readFile = (e) => { const f = e.target.files?.[0]; if (f) f.text().then(setCsv) }
  const go = () => {
    setBusy(true); setErr(''); setOut(null)
    api.post(`/volt/ops/${orgId}/prospects/import`, { list_name: name, source, csv })
      .then((r) => { setOut(r); setCsv(''); onDone(r.list_name) })
      .catch((e) => setErr(msg(e))).finally(() => setBusy(false))
  }
  if (!open) return <button type="button" className="v-btn v-btn--red va-cta" onClick={() => setOpen(true)}>＋ Import a list</button>
  return (
    <div className="v-panel" data-panel="prospect-import" style={{ marginBottom: 16 }}>
      <h3 style={{ marginTop: 0 }}>Import a list into its own campaign</h3>
      <p className="v-small v-muted">CSV with a Phone column, and Name / Profile name if you have them. A number already in the campaign is skipped.</p>
      <label className="v-label">Campaign name<input className="v-input" value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. WhatsApp Group - Fiber and Pest" /></label>
      <label className="v-label">Where the list came from<input className="v-input" value={source} onChange={(e) => setSource(e.target.value)} placeholder="e.g. WhatsApp group" /></label>
      <label className="v-label">CSV file<input type="file" accept=".csv,text/csv" onChange={readFile} /></label>
      {err && <div className="v-alert v-alert--err" role="alert">{err}</div>}
      {out && <p className="v-small" data-import-result>{out.added} added · {out.already_in_campaign} already in the campaign · {out.no_phone} without a phone number</p>}
      <div className="v-row" style={{ gap: 8 }}>
        <button type="button" className="v-btn v-btn--red" disabled={busy || !name.trim() || !csv} onClick={go}>{busy ? 'Importing…' : 'Import'}</button>
        <button type="button" className="v-btn v-btn--line" onClick={() => setOpen(false)}>Close</button>
      </div>
    </div>
  )
}

function ProspectRow({ orgId, p, meta, onSaved }) {
  const [notes, setNotes] = useState(p.notes || '')
  const [err, setErr] = useState('')
  const save = (patch) => api.patch(`/volt/ops/${orgId}/prospects/${p.id}`, patch).then(onSaved).catch((e) => setErr(msg(e)))
  return (
    <tr data-prospect={p.id}>
      <td><b>{p.name || <span className="v-muted">No name shown</span>}</b>{p.profile_name && <><br /><span className="v-small v-muted">{p.profile_name}</span></>}</td>
      <td className="va-small"><a href={`tel:+${p.phone_digits}`}>{p.phone}</a></td>
      <td><select aria-label="Status" value={p.status} onChange={(e) => save({ status: e.target.value })}>
        {Object.entries(meta.statuses).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></td>
      <td><select aria-label="Interested in" value={p.interest || ''} onChange={(e) => save({ interest: e.target.value })}>
        <option value="">—</option>{Object.entries(meta.interests).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></td>
      <td><select aria-label="Door-to-door experience" value={p.d2d_experience || ''} onChange={(e) => save({ d2d_experience: e.target.value })}>
        <option value="">—</option><option value="yes">Yes</option><option value="no">No</option><option value="unknown">Unknown</option></select></td>
      <td><input className="v-input" aria-label="Notes" value={notes} onChange={(e) => setNotes(e.target.value)}
        onBlur={() => { if ((p.notes || '') !== notes) save({ notes }) }} placeholder="Notes" />
        {err && <span className="v-small" role="alert" style={{ color: '#c0152f' }}>{err}</span>}</td>
    </tr>
  )
}

export default function Prospects({ orgId }) {
  const [meta, setMeta] = useState(null)
  const [active, setActive] = useState('')
  const [rows, setRows] = useState(null)
  const [f, setF] = useState({ q: '', status: '', interest: '' })
  const [err, setErr] = useState('')
  const loadLists = useCallback(() => api.get(`/volt/ops/${orgId}/prospects/lists`)
    .then((m) => { setMeta(m); setActive((a) => a || m.items[0]?.list_name || '') })
    .catch((e) => setErr(msg(e))), [orgId])
  const loadRows = useCallback(() => {
    if (!active) { setRows(null); return }
    const params = { list: active }
    Object.entries(f).forEach(([k, v]) => { if (v) params[k] = v })
    api.get(`/volt/ops/${orgId}/prospects`, { params }).then(setRows).catch((e) => setErr(msg(e)))
  }, [orgId, active, f])
  useEffect(() => { loadLists() }, [loadLists])
  useEffect(() => { loadRows() }, [loadRows])
  const saved = (p) => { setRows((r) => r && { ...r, items: r.items.map((x) => (x.id === p.id ? p : x)) }); loadLists() }
  const list = meta?.items.find((x) => x.list_name === active)
  return (
    <div className="va" data-page="prospects">
      <div className="va-top"><div><h2 className="va-h1">Prospects <span className="v-tag v-tag--line">Owner preview</span></h2>
        <p className="va-sub">People who haven’t applied yet, kept by campaign. Nothing here sends a message.</p></div>
        <ImportPanel orgId={orgId} onDone={(name) => { setActive(name); loadLists(); loadRows() }} /></div>
      {err && <div className="v-alert v-alert--err" role="alert">{err}</div>}
      {meta && meta.items.length === 0 && <p className="v-muted">No prospect lists yet.</p>}
      {meta && meta.items.length > 0 && (
        <div className="v-row" style={{ gap: 8, flexWrap: 'wrap', marginBottom: 12 }} data-prospect-lists>
          {meta.items.map((x) => (
            <button key={x.list_name} type="button" className={`v-btn v-btn--sm ${x.list_name === active ? 'v-btn--red' : 'v-btn--line'}`}
              onClick={() => setActive(x.list_name)}>{x.list_name} · {x.total}</button>))}
        </div>)}
      {list && (
        <p className="v-small" data-list-summary>
          {list.source ? `${list.source} · ` : ''}imported {when(list.created_at)} · {Object.entries(list.by_status).map(([k, n]) => `${n} ${(meta.statuses[k] || k).toLowerCase()}`).join(' · ')}
        </p>)}
      {active && meta && (
        <div className="v-panel v-filters" style={{ marginBottom: 12 }}>
          <label>Search<input value={f.q} placeholder="Name or number" onChange={(e) => setF({ ...f, q: e.target.value })} /></label>
          <label>Status<select value={f.status} onChange={(e) => setF({ ...f, status: e.target.value })}>
            <option value="">Any</option>{Object.entries(meta.statuses).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
          <label>Interested in<select value={f.interest} onChange={(e) => setF({ ...f, interest: e.target.value })}>
            <option value="">Any</option>{Object.entries(meta.interests).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
        </div>)}
      {rows && meta && (
        <div className="va-table-wrap"><table className="va-table" data-table="prospects">
          <thead><tr><th>Name</th><th>Phone</th><th>Status</th><th>Interested in</th><th>Door-to-door</th><th>Notes</th></tr></thead>
          <tbody>
            {rows.items.length === 0 && <tr><td colSpan="6" className="v-muted">No one matches.</td></tr>}
            {rows.items.map((p) => <ProspectRow key={p.id} orgId={orgId} p={p} meta={meta} onSaved={saved} />)}
          </tbody></table></div>)}
    </div>
  )
}
