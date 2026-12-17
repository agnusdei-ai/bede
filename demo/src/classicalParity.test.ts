/**
 * Latin and Greek practice in the demo is the household app's screen, byte for
 * byte but for its imports, with the same wire types and copy (owner ruling
 * 2026-12-10). The demo hands it only Bede's own voice, and Bede's card opens
 * it. Its right answers go to the demo session's work record only; the server
 * side of that is homeschool-api/tests/test_classical_practice_demo.py.
 */
import { readFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

const app = resolve(__dirname, '../../homeschool-tutor/src')
const demo = __dirname
const source = (root: string, path: string) => readFileSync(join(root, path), 'utf8')

describe('demo Latin and Greek practice mirrors the household app', () => {
  it('keeps the screen and the wire types identical', () => {
    expect(source(demo, 'ClassicalPractice.tsx')).toBe(source(app, 'components/ClassicalPractice.tsx')
      .replaceAll('../services/classicalPracticeTypes', './classicalPracticeTypes')
      .replace('./routine/RoutineShell', './RoutineShell'))
    expect(source(demo, 'classicalPracticeTypes.ts')).toBe(source(app, 'services/classicalPracticeTypes.ts'))
  })

  it('carries the same copy in both languages', () => {
    for (const lang of ['en', 'es']) {
      const appCopy = JSON.parse(source(app, `i18n/locales/${lang}.json`))
      const demoCopy = JSON.parse(source(demo, `i18n/locales/${lang}.json`))
      expect(demoCopy.classicalPractice).toEqual(appCopy.classicalPractice)
    }
  })

  it("is opened by Bede's card and speaks only in Bede's own voice", () => {
    const demoApp = source(demo, 'App.tsx')
    expect(demoApp).toContain("if (chunk.tool === 'invite_classical_practice'")
    expect(demoApp).toContain('setClassicalLanguage(chunk.language)')
    const block = demoApp.slice(demoApp.indexOf('<ClassicalPractice'), demoApp.indexOf('/>', demoApp.indexOf('<ClassicalPractice')))
    expect(block).toContain('transport={demoClassicalTransport(token, classicalLanguage)}')
    expect(block).toContain('onSpeak={ttsEnabled ? speakNumberTime : undefined}')
    expect(source(demo, 'api.ts')).toMatch(/\/classical-practice\/demo\/\$\{language\}\$\{path\}/)
  })
})
