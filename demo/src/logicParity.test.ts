/**
 * Reasoning Practice in the demo is the household app's screen, byte for byte
 * but for its imports, with the same wire types and copy (owner ruling
 * 2026-12-10). The demo hands it only Bede's own voice, and Bede's card opens
 * it. Its right answers go to the demo session's work record only; the server
 * side of that is homeschool-api/tests/test_logic_practice_demo.py.
 */
import { readFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

const app = resolve(__dirname, '../../homeschool-tutor/src')
const demo = __dirname
const source = (root: string, path: string) => readFileSync(join(root, path), 'utf8')

describe('demo Reasoning Practice mirrors the household app', () => {
  it('keeps the screen and the wire types identical', () => {
    expect(source(demo, 'LogicPractice.tsx')).toBe(source(app, 'components/LogicPractice.tsx')
      .replace('../services/logicPracticeTypes', './logicPracticeTypes')
      .replace('./routine/RoutineShell', './RoutineShell'))
    expect(source(demo, 'logicPracticeTypes.ts')).toBe(source(app, 'services/logicPracticeTypes.ts'))
  })

  it('carries the same copy in both languages', () => {
    for (const lang of ['en', 'es']) {
      const appCopy = JSON.parse(source(app, `i18n/locales/${lang}.json`))
      const demoCopy = JSON.parse(source(demo, `i18n/locales/${lang}.json`))
      expect(demoCopy.logicPractice).toEqual(appCopy.logicPractice)
    }
  })

  it("is opened by Bede's card and speaks only in Bede's own voice", () => {
    const demoApp = source(demo, 'App.tsx')
    expect(demoApp).toContain("if (chunk.tool === 'invite_logic_practice') setShowLogic(true)")
    const block = demoApp.slice(demoApp.indexOf('<LogicPractice'), demoApp.indexOf('/>', demoApp.indexOf('<LogicPractice')))
    expect(block).toContain('transport={demoLogicTransport(token)}')
    expect(block).toContain('onSpeak={ttsEnabled ? speakNumberTime : undefined}')
    expect(source(demo, 'api.ts')).toMatch(/\/logic-practice\/demo\$\{path\}/)
  })
})
