/* VOLT Instagram outreach (2026-11-29).
 *
 * Light and manual: paste handles in, work them a small batch at a time.
 * "Copy & open chat" copies the person's message and opens their Instagram
 * chat in a new tab; staff paste, send from VOLT's own Instagram account and
 * mark the result here. Nothing on this page sends a message by itself.
 * Owner preview until the owner turns on "Show to VOLT staff"; the server
 * enforces that on every request.
 */
import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../../api/client'
import { fmtDate } from './voltApi'

function msg(e) { return e?.message || 'Something went wrong.' }

const VIEWS = [['batch', 'Work a batch'], ['add', 'Add handles'], ['all', 'All handles'], ['message', 'Message & settings']]

export default function IgOutreach({ orgId, canWrite }) {
  const base = `/volt/ops/${orgId}/ig-outreach`
  const [sum, setSum] = useState(null)
  const [err, setErr] = useState('')
  const [view, setView] = useState('batch')
  const loadSum = useCallback(() => api.get(base).then(setSum).catch((e) => setErr(msg(e))), [base])
  useEffect(() => { loadSum() }, [loadSum])

  const c = sum?.counts || {}
  return (
    <>
      <div className="v-row"><h2 style={{ fontSize: 30, letterSpacing: '-.04em' }}>Instagram outreach</h2></div>
      <p className="v-small v-muted">Paste Instagram handles, then work them a few at a time. Each person gets your message with their name filled in. One click copies it and opens their chat. You paste and send from the VOLT Instagram account, then mark what happened.</p>
      {err && <div className="v-alert v-alert--err" role="alert">{err}</div>}
      {sum && (
        <div className="v-kpis" data-ig-counts>
          <div className="v-kpi" style={{ cursor: 'default' }}><b>{c.new ?? 0}</b><span>Not messaged</span></div>
          <div className="v-kpi" style={{ cursor: 'default' }}><b>{c.sent ?? 0}</b><span>Sent</span></div>
          <div className="v-kpi" style={{ cursor: 'default' }}><b>{c.replied ?? 0}</b><span>Replied</span></div>
          <div className="v-kpi" style={{ cursor: 'default' }}><b>{c.not_interested ?? 0}</b><span>Not interested</span></div>
          <div className="v-kpi" style={{ cursor: 'default' }}><b>{sum.sent_last_24h}</b><span>Sent in last 24 hours</span></div>
        </div>
      )}
      {sum?.can_change_visibility && (
        <div className="v-panel" style={{ display: 'flex', gap: 12, alignItems: 'center', flexWrap: 'wrap' }}>
          <label style={{ display: 'flex', gap: 8, alignItems: 'center', fontWeight: 600, margin: 0 }}>
            <input type="checkbox" style={{ width: 'auto', minHeight: 0, margin: 0 }} data-ig-staff-visible
              checked={!!sum.settings.staff_visible}
              onChange={(e) => api.put(`${base}/settings`, { staff_visible: e.target.checked }).then(setSum).catch((x) => setErr(msg(x)))} />
            Show this tab to VOLT staff
          </label>
          <span className="v-small v-muted">{sum.settings.staff_visible ? 'Staff (including D\'Angelo) can see and use it.' : 'Owner preview: only God Mode and the platform login see this tab right now.'}</span>
        </div>
      )}
      <nav className="v-tabs" aria-label="Instagram outreach sections" style={{ marginTop: 8 }}>
        {VIEWS.map(([k, label]) => (
          <button key={k} type="button" className={`v-tab${view === k ? ' active' : ''}`} aria-current={view === k ? 'page' : undefined}
            data-ig-view={k} onClick={() => setView(k)}>{label}</button>))}
      </nav>
      {view === 'batch' && sum && <Batch base={base} sum={sum} canWrite={canWrite} onChange={loadSum} />}
      {view === 'add' && <AddHandles base={base} canWrite={canWrite} onDone={loadSum} />}
      {view === 'all' && sum && <AllHandles base={base} sum={sum} canWrite={canWrite} onChange={loadSum} />}
      {view === 'message' && sum && <Settings base={base} sum={sum} canWrite={canWrite} onSaved={setSum} />}
    </>
  )
}

function Batch({ base, sum, canWrite, onChange }) {
  const [size, setSize] = useState(sum.settings.batch_size || 10)
  const [items, setItems] = useState(null)
  const [opened, setOpened] = useState({})
  const [edits, setEdits] = useState({})
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState('')
  const load = useCallback((n) => {
    setErr(''); setOpened({}); setEdits({})
    return api.get(`${base}/batch`, { params: { size: n } }).then((x) => setItems(x.items)).catch((e) => setErr(msg(e)))
  }, [base])
  useEffect(() => { load(size) }, []) // eslint-disable-line react-hooks/exhaustive-deps

  function copyOpen(p) {
    const text = edits[p.id] ?? p.message
    window.open(p.dm_url, '_blank', 'noopener')
    if (navigator.clipboard?.writeText) navigator.clipboard.writeText(text).catch(() => {})
    setOpened({ ...opened, [p.id]: true })
  }
  async function mark(p, status) {
    setBusy(p.id)
    try {
      await api.post(`${base}/prospects/${p.id}/status`, { status })
      setItems((list) => list.filter((x) => x.id !== p.id))
      onChange()
    } catch (e) { setErr(msg(e)) } finally { setBusy('') }
  }

  return (
    <>
      <div className="v-panel v-filters" style={{ alignItems: 'end' }}>
        <label>People per batch<select value={size} onChange={(e) => setSize(Number(e.target.value))} data-ig-size>
          {sum.batch_sizes.map((n) => <option key={n} value={n}>{n}</option>)}</select></label>
        <button type="button" className="v-btn v-btn--black" onClick={() => load(size)} data-ig-load>Load next batch</button>
      </div>
      <p className="v-small v-muted">Tip: Instagram limits accounts that message lots of strangers, especially new accounts. Keep it to roughly 20–30 new people a day from the VOLT account and change the wording now and then.</p>
      {err && <div className="v-alert v-alert--err" role="alert">{err}</div>}
      {items && items.length === 0 && <div className="v-panel v-muted">Nobody left to message. Add more handles in “Add handles.”</div>}
      <div style={{ display: 'grid', gap: 12 }} data-ig-batch>
        {(items || []).map((p, i) => (
          <div key={p.id} className="v-panel" data-ig-card={p.handle}>
            <div className="v-row" style={{ gap: 8, flexWrap: 'wrap' }}>
              <div><span className="v-small v-muted">{i + 1}.</span> <a href={p.profile_url} target="_blank" rel="noopener noreferrer"><b>@{p.handle}</b></a>
                {p.name && <> · {p.name}</>}{p.source && <> <span className="v-tag v-tag--line">{p.source}</span></>}</div>
              {opened[p.id] && <span className="v-tag v-tag--ok">Chat opened · message copied</span>}
            </div>
            <textarea rows={3} style={{ width: '100%', marginTop: 8 }} value={edits[p.id] ?? p.message}
              onChange={(e) => setEdits({ ...edits, [p.id]: e.target.value })} aria-label={`Message for @${p.handle}`} />
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginTop: 8 }}>
              <button type="button" className="v-btn v-btn--red v-btn--sm" onClick={() => copyOpen(p)} data-ig-open>Copy &amp; open chat ↗</button>
              {canWrite && <>
                <button type="button" className="v-btn v-btn--black v-btn--sm" disabled={busy === p.id} onClick={() => mark(p, 'sent')} data-ig-sent>Mark sent</button>
                <button type="button" className="v-btn v-btn--line v-btn--sm" disabled={busy === p.id} onClick={() => mark(p, 'skipped')}>Skip</button>
              </>}
            </div>
          </div>))}
      </div>
    </>
  )
}

function AddHandles({ base, canWrite, onDone }) {
  const [text, setText] = useState('')
  const [source, setSource] = useState('')
  const [res, setRes] = useState(null)
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  async function go() {
    setBusy(true); setErr(''); setRes(null)
    try { const r = await api.post(`${base}/import`, { text, source }); setRes(r); setText(''); onDone() } catch (e) { setErr(msg(e)) } finally { setBusy(false) }
  }
  if (!canWrite) return <div className="v-panel v-muted">Your VOLT access is view-only.</div>
  return (
    <div className="v-panel">
      <label className="v-label" htmlFor="ig-handles">Handles</label>
      <p className="v-small v-muted">One per line. Works with <span className="v-mono">@handle</span>, <span className="v-mono">handle</span> or a profile link. Add a name after a comma to fill in their first name, e.g. <span className="v-mono">kylefuchs_, Kyle Fuchs</span>. People already on the list are skipped.</p>
      <textarea id="ig-handles" rows={10} style={{ width: '100%' }} value={text} onChange={(e) => setText(e.target.value)} data-ig-import-text
        placeholder={'@cory_the_fiber_guy_\nfranciscocolonlife, Francisco Colon\nhttps://www.instagram.com/zayisiah/'} />
      <label style={{ marginTop: 8, display: 'block' }}>Where they came from (optional)
        <input value={source} onChange={(e) => setSource(e.target.value)} placeholder="e.g. #fibersales commenters" /></label>
      <div style={{ marginTop: 10 }}><button type="button" className="v-btn v-btn--black" disabled={busy || !text.trim()} onClick={go} data-ig-import>{busy ? 'Adding…' : 'Add to list'}</button></div>
      {err && <div className="v-alert v-alert--err" role="alert" style={{ marginTop: 10 }}>{err}</div>}
      {res && <div className="v-alert v-alert--ok" role="status" style={{ marginTop: 10 }} data-ig-import-result>
        Added {res.added}. Already on the list: {res.already}{res.names_filled ? ` (filled in ${res.names_filled} name${res.names_filled === 1 ? '' : 's'})` : ''}.
        {res.rejected_count > 0 && <> Couldn't read {res.rejected_count}: <span className="v-mono">{res.rejected.slice(0, 10).join(', ')}</span>{res.rejected_count > 10 ? '…' : ''}</>}
      </div>}
    </div>
  )
}

function AllHandles({ base, sum, canWrite, onChange }) {
  const [f, setF] = useState({ status: '', q: '', page: 1 })
  const [data, setData] = useState(null)
  const [err, setErr] = useState('')
  const seq = useRef(0)
  const load = useCallback(() => {
    const n = ++seq.current
    return api.get(`${base}/prospects`, { params: f }).then((x) => { if (n === seq.current) setData(x) }).catch((e) => setErr(msg(e)))
  }, [base, f])
  useEffect(() => { const t = setTimeout(load, 200); return () => clearTimeout(t) }, [load])
  async function change(p, status) {
    try { await api.post(`${base}/prospects/${p.id}/status`, { status }); load(); onChange() } catch (e) { setErr(msg(e)) }
  }
  const pages = data ? Math.max(1, Math.ceil(data.count / data.page_size)) : 1
  return (
    <>
      <div className="v-panel v-filters">
        <label>Search<input value={f.q} placeholder="Handle or name" onChange={(e) => setF({ ...f, q: e.target.value, page: 1 })} /></label>
        <label>Status<select value={f.status} onChange={(e) => setF({ ...f, status: e.target.value, page: 1 })}>
          <option value="">Everyone</option>
          {Object.entries(sum.status_labels).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
      </div>
      {err && <div className="v-alert v-alert--err" role="alert">{err}</div>}
      <p className="v-small v-muted">{data ? `${data.count} ${data.count === 1 ? 'person' : 'people'}` : 'Loading…'}</p>
      <div className="v-panel v-scroll">
        <table className="v-table" data-table="ig-outreach">
          <thead><tr><th>Handle</th><th>Name</th><th>Source</th><th>Status</th><th>Sent</th><th>Added</th></tr></thead>
          <tbody>
            {data?.items.length === 0 && <tr><td colSpan="6" className="v-muted">Nobody here.</td></tr>}
            {data?.items.map((p) => (
              <tr key={p.id}>
                <td><a href={p.profile_url} target="_blank" rel="noopener noreferrer">@{p.handle}</a></td>
                <td>{p.name || '—'}</td><td>{p.source || '—'}</td>
                <td>{canWrite
                  ? <select value={p.status} onChange={(e) => change(p, e.target.value)} aria-label={`Status for @${p.handle}`}>
                    {Object.entries(sum.status_labels).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
                  : p.status_label}</td>
                <td>{p.sent_at ? fmtDate(p.sent_at) : '—'}</td><td>{fmtDate(p.created_at)}</td>
              </tr>))}
          </tbody>
        </table>
      </div>
      {pages > 1 && <div style={{ display: 'flex', gap: 8, alignItems: 'center', marginTop: 8 }}>
        <button type="button" className="v-btn v-btn--line v-btn--sm" disabled={f.page <= 1} onClick={() => setF({ ...f, page: f.page - 1 })}>← Prev</button>
        <span className="v-small">Page {f.page} of {pages}</span>
        <button type="button" className="v-btn v-btn--line v-btn--sm" disabled={f.page >= pages} onClick={() => setF({ ...f, page: f.page + 1 })}>Next →</button>
      </div>}
    </>
  )
}

function Settings({ base, sum, canWrite, onSaved }) {
  const [t, setT] = useState(sum.settings.template)
  const [b, setB] = useState(sum.settings.batch_size)
  const [err, setErr] = useState('')
  const [ok, setOk] = useState(false)
  async function save() {
    setErr(''); setOk(false)
    try { onSaved(await api.put(`${base}/settings`, { template: t, batch_size: b })); setOk(true) } catch (e) { setErr(msg(e)) }
  }
  return (
    <div className="v-panel">
      <label className="v-label" htmlFor="ig-template">Message</label>
      <p className="v-small v-muted">These fill in for each person: <span className="v-mono">{sum.placeholders.join('  ')}</span>. If there's no name, <span className="v-mono">{'{first_name}'}</span> becomes “there.” You can still change any single message before you send it.</p>
      <textarea id="ig-template" rows={5} style={{ width: '100%' }} value={t} disabled={!canWrite} onChange={(e) => setT(e.target.value)} data-ig-template />
      <label style={{ marginTop: 8, display: 'block', maxWidth: 240 }}>Default people per batch
        <select value={b} disabled={!canWrite} onChange={(e) => setB(Number(e.target.value))}>
          {sum.batch_sizes.map((n) => <option key={n} value={n}>{n}</option>)}</select></label>
      {canWrite && <div style={{ marginTop: 10 }}><button type="button" className="v-btn v-btn--black" onClick={save} data-ig-save>Save</button></div>}
      {err && <div className="v-alert v-alert--err" role="alert" style={{ marginTop: 10 }}>{err}</div>}
      {ok && <div className="v-alert v-alert--ok" role="status" style={{ marginTop: 10 }}>Saved.</div>}
    </div>
  )
}
