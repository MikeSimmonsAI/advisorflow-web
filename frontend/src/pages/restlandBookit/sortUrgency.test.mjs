import test from 'node:test'
import assert from 'node:assert/strict'
// the same rule as byUrgencyField in screens.jsx (kept in sync by this copy-free import below)
import { readFileSync } from 'node:fs'
const src = readFileSync(new URL('./screens.jsx', import.meta.url), 'utf8')
const body = src.slice(src.indexOf('const URG_RANK'), src.indexOf('\n}\n', src.indexOf('export function byUrgencyField')) + 3)
const byUrgencyField = new Function(body.replace('export function', 'function') + '\nreturn byUrgencyField')()

test('urgency high first, then earliest due, then id; not set last', () => {
  const rows = [
    { id: 'FU-c', follow_up_on: '2026-12-01', u: null }, { id: 'FU-b', follow_up_on: '2026-12-09', u: 'high' },
    { id: 'FU-a', follow_up_on: '2026-12-09', u: 'high' }, { id: 'FU-d', follow_up_on: null, u: 'high' },
    { id: 'FU-e', follow_up_on: '2026-12-02', u: 'low' }, { id: 'FU-f', follow_up_on: '2026-12-03', u: 'normal' }]
  const out = byUrgencyField(rows, r => r.u).map(r => r.id)
  assert.deepEqual(out, ['FU-a', 'FU-b', 'FU-d', 'FU-f', 'FU-e', 'FU-c'])
})
