/**
 * How a child answered (input_mode) and shown answers (answers_shown) are for
 * the parent's work ledger only. A child is never shown either: nothing on a
 * child's screen reads them, and the one card that does (WorkLedger) is
 * mounted only on Progress, a parent-only route. The server side (never in a
 * prompt) is homeschool-api/tests/test_evidence_exposure_and_mode.py.
 *
 * SocraticChat is the one child screen allowed to mention input_mode, because
 * it SENDS the value; it must never render it, which the second test checks.
 */
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'
import { describe, expect, it } from 'vitest'

const SRC = __dirname
const NAMES = /\binput_modes?\b|\banswers_shown\b|\bturnInputMode\b|\/inputMode'|workLedger\.(inputMode|answersShown|answeredBy|totalAnswersShown)/

/** Every file allowed to name these values, and why. */
const ALLOWED = new Set([
  'types/index.ts',            // the parent ledger's wire type
  'services/api.ts',           // sends input_mode with a lesson turn
  'utils/inputMode.ts',        // works the mode out
  'components/SocraticChat.tsx', // passes the mode to the request, never renders it
  'components/WorkLedger.tsx', // the parent-only card
])

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) return name === 'i18n' ? [] : sources(path)
    return /\.(ts|tsx)$/.test(name) && !/\.test\.tsx?$/.test(name) ? [path] : []
  })
}

describe('input mode and shown answers stay off the child screens', () => {
  it('only the parent card, the request path and their types name them', () => {
    const naming = sources(SRC).filter((f) => NAMES.test(readFileSync(f, 'utf8'))).map((f) => relative(SRC, f))
    expect(naming.length).toBeGreaterThan(0)
    for (const file of naming) expect(ALLOWED.has(file), file).toBe(true)
  })

  it('the chat only sends the mode and never renders it', () => {
    const chat = readFileSync(join(SRC, 'components/SocraticChat.tsx'), 'utf8')
    for (const line of chat.split('\n').filter((l) => /inputMode|input_mode/.test(l))) {
      expect(line, line).not.toMatch(/[{>]\s*inputMode\s*[}<]|t\(['"]workLedger/)
    }
    expect(chat).not.toMatch(/workLedger\./)
  })

  it('the card that shows them is mounted only on the parent-only Progress page', () => {
    const importers = sources(SRC)
      .filter((f) => /import WorkLedger\b|from '[^']*\/WorkLedger'/.test(readFileSync(f, 'utf8')))
      .map((f) => relative(SRC, f))
    expect(importers).toEqual(['pages/Progress.tsx'])
    const app = readFileSync(join(SRC, 'App.tsx'), 'utf8')
    expect(app).toMatch(/<RequireAuth allowedRole="parent">\s*<Progress \/>/)
  })
})
