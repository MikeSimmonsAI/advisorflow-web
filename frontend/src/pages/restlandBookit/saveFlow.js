// The family file's one "Save review" (owner, Dec 6): two server writes in a
// fixed order. Kept free of React so it can be tested on its own
// (saveFlow.test.mjs, run with `node --test`).
//
//  1. Outcome (appointment list / ticket path) - only if it has unsaved changes.
//     If it fails: stop. The review is NOT submitted; every entry stays.
//  2. Review (its own record, submitted with a submit key that is reused on a
//     retry, so a timeout after the server saved it returns the first result).
//  A retry only does what is still unsaved: a saved outcome is no longer dirty.
export async function saveReviewFlow({ outcome, review }) {
  const lines = []
  const state = { outcome: '', review: '' }
  if (outcome && outcome.dirty) {
    const r = await outcome.save()
    state.outcome = r.ok ? 'saved' : 'failed'
    if (!r.ok) {
      lines.push('Outcome not saved: ' + r.error + ' The review was not submitted. Your entries are still here; saving again is safe.')
      return { lines, state, ok: false }
    }
    lines.push('Outcome saved' + (outcome.label ? ' (' + outcome.label + ')' : '') + '.')
  }
  if (review && review.has) {
    const r = await review.submit(lines)
    state.review = r ? 'saved' : 'failed'
    return { lines, state, ok: !!r, reviewHandled: true }
  }
  if (!lines.length) lines.push('Nothing to save yet.')
  return { lines, state, ok: true }
}
