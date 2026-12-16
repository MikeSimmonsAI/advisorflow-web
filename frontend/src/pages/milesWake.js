/**
 * Wake word for Miles (Mike's Intelligent Life and Executive Support).
 *
 * Used only when the owner turns on desktop listening; the microphone is off by
 * default and tap-to-talk never needs a wake word.
 *
 * "Miles" is also an everyday word ("ten miles out"), so it only counts at the
 * START of what was heard, optionally after "hey", "hi", "okay" or "yo".
 * Speech engines often write it "Myles" or "Mile's". "Jarvis" is still accepted
 * the same way, so the old habit keeps working.
 *
 * parseWake(text) -> null              not talking to Miles
 *                 -> { command: '' }   just the name: Miles should answer and listen
 *                 -> { command: '…' }  the request that followed the name
 */
const LEAD = String.raw`^\s*(?:(?:hey|hi|okay|ok|yo)[\s,]+)?`
const NAMES = String.raw`(?:miles|myles|mile's|mials|jarvis|jervis|jarvas)`
const WAKE_AT_START = new RegExp(LEAD + NAMES + String.raw`\b[\s,.!?:;-]*`, 'i')

export const WAKE_WORD = 'Miles'

export function parseWake(text) {
  const t = String(text || '')
  const m = t.match(WAKE_AT_START)
  if (!m) return null
  return { command: t.slice(m[0].length).trim() }
}
