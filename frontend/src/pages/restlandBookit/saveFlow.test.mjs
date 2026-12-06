import test from 'node:test'
import assert from 'node:assert/strict'
import { saveReviewFlow } from './saveFlow.js'

const counter = () => { const c = { n: 0 }; return c }

test('outcome fails: the review is not submitted and nothing is reported as saved', async () => {
  const sub = counter()
  const r = await saveReviewFlow({ outcome: { dirty: true, save: async () => ({ ok: false, error: 'network timeout.' }) },
    review: { has: true, submit: async () => { sub.n++; return {} } } })
  assert.equal(r.ok, false)
  assert.equal(sub.n, 0)
  assert.equal(r.state.outcome, 'failed')
  assert.match(r.lines[0], /^Outcome not saved: network timeout\. The review was not submitted/)
})

test('outcome saves, review fails: both results shown separately', async () => {
  const r = await saveReviewFlow({ outcome: { dirty: true, label: 'Showed', save: async () => ({ ok: true }) },
    review: { has: true, submit: async (prefix) => { prefix.push('Saved as a draft. To submit, add what was discussed.'); return null } } })
  assert.deepEqual(r.state, { outcome: 'saved', review: 'failed' })
  assert.equal(r.lines[0], 'Outcome saved (Showed).')
  assert.match(r.lines[1], /To submit/)
})

test('retry after a partial save only does the unfinished part', async () => {
  const oc = counter(); const sub = counter()
  const outcome = { dirty: true, save: async () => { oc.n++; outcome.dirty = false; return { ok: true } } }
  let fail = true
  const review = { has: true, submit: async () => { sub.n++; if (fail) return null; return { ok: true } } }
  await saveReviewFlow({ outcome, review })
  fail = false
  const r2 = await saveReviewFlow({ outcome, review })
  assert.equal(oc.n, 1)            // the outcome is not written again
  assert.equal(sub.n, 2)           // only the review is retried
  assert.equal(r2.ok, true)
  assert.equal(r2.lines.some(l => l.startsWith('Outcome')), false)
})

test('nothing changed: nothing is written', async () => {
  const oc = counter()
  const r = await saveReviewFlow({ outcome: { dirty: false, save: async () => { oc.n++; return { ok: true } } }, review: { has: false } })
  assert.equal(oc.n, 0)
  assert.deepEqual(r.lines, ['Nothing to save yet.'])
})
