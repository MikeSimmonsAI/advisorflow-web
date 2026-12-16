// Miles (formerly J.A.R.V.I.S.): wake word, branding and Anthony safety guards.
// Plain `node --test`, no bundler.
import assert from 'node:assert/strict'
import test from 'node:test'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { parseWake, WAKE_WORD } from '../src/pages/milesWake.js'

const page = readFileSync(new URL('../src/pages/Jarvis.jsx', import.meta.url), 'utf8')
const menu = readFileSync(new URL('../src/pages/program/v2/CommandCenter.jsx', import.meta.url), 'utf8')

test('"Miles" is the wake word, only at the start of what was heard', () => {
  assert.equal(WAKE_WORD, 'Miles')
  assert.deepEqual(parseWake('Miles, any hot replies?'), { command: 'any hot replies?' })
  assert.deepEqual(parseWake('hey Myles what is booked tomorrow'), { command: 'what is booked tomorrow' })
  assert.deepEqual(parseWake('Okay, Miles.'), { command: '' })
  assert.deepEqual(parseWake('miles'), { command: '' })
  assert.deepEqual(parseWake('Jarvis, brief me'), { command: 'brief me' })   // old habit still works
  assert.equal(parseWake('the family lives ten miles out'), null)
  assert.equal(parseWake('milestone report'), null)
  assert.equal(parseWake(''), null)
  assert.equal(parseWake(null), null)
})

test('the screen, controls and menu say Miles', () => {
  assert.match(page, /className="jv-title"[^>]*>Miles</)
  assert.match(page, /Mike’s Intelligent Life and Executive Support|Mike's Intelligent Life and Executive Support/)
  assert.match(page, /aria-label="Type to Miles"/)
  assert.match(page, /Listen for “Miles”/)
  assert.doesNotMatch(page, /J\.A\.R\.V\.I\.S\.<|>J\.A\.R\.V\.I\.S\./)
  assert.doesNotMatch(page, /, sir/)
  assert.match(menu, /data-nav="jarvis"[^>]*>.*Miles/)
  assert.doesNotMatch(menu, />\s*J\.A\.R\.V\.I\.S\./)
})

test('microphone listening is off until the owner turns it on', () => {
  assert.match(page, /const \[always, setAlways\] = useState\(false\)/)
  assert.match(page, /const alwaysRef = useRef\(false\)/)
})

test('Anthony: LiveAvatar mic and AI stay off; he only repeats Miles', () => {
  assert.match(page, /voiceChat: \{ autoStart: false \}/)
  assert.match(page, /\.repeat\(text\)/)
  assert.doesNotMatch(page, /\.message\(|startListening\(\)\s*;?\s*\/\/\s*avatar|voiceChat\.start\(/)
  assert.doesNotMatch(page, /user\.start_push_to_talk|startPushToTalk/)
})

test('no LiveAvatar key or direct LiveAvatar token call anywhere in the frontend', () => {
  const walk = (dir) => readdirSync(dir).flatMap(n => {
    const p = join(dir, n)
    return statSync(p).isDirectory() ? walk(p) : [p]
  })
  for (const f of walk(new URL('../src', import.meta.url).pathname)) {
    const src = readFileSync(f, 'utf8')
    assert.doesNotMatch(src, /LIVEAVATAR_API_KEY|X-API-KEY|v1\/sessions\/token/, f)
  }
})
