/**
 * Instrument Practice in the demo is the household app's screen, byte for byte
 * but for its imports, with the same wire types, tone adapter and copy (owner
 * decision 2026-12-11). The tones come from the demo's own copy of the tone
 * engine (toneParity.test.ts). Right phrases go to the demo session's work
 * record only, for kindergarten to grade 8; the server side of that is
 * homeschool-api/tests/test_instrument_practice.py.
 */
import { readFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

const app = resolve(__dirname, '../../homeschool-tutor/src')
const demo = __dirname
const source = (root: string, path: string) => readFileSync(join(root, path), 'utf8')

describe('demo Instrument Practice mirrors the household app', () => {
  it('keeps the screen, the adapter and the wire types identical', () => {
    expect(source(demo, 'InstrumentPractice.tsx')).toBe(source(app, 'components/InstrumentPractice.tsx')
      .replace('../services/instrumentPracticeTypes', './instrumentPracticeTypes')
      .replace('./routine/RoutineShell', './RoutineShell')
      .replace('../utils/instrumentTones', './instrumentTones')
      .replace('../utils/toneEngine', './toneEngine'))
    expect(source(demo, 'instrumentTones.ts')).toBe(source(app, 'utils/instrumentTones.ts'))
    expect(source(demo, 'instrumentPracticeTypes.ts')).toBe(source(app, 'services/instrumentPracticeTypes.ts'))
  })

  it('carries the same copy in both languages', () => {
    for (const lang of ['en', 'es']) {
      const appCopy = JSON.parse(source(app, `i18n/locales/${lang}.json`))
      const demoCopy = JSON.parse(source(demo, `i18n/locales/${lang}.json`))
      expect(demoCopy.instrumentPractice).toEqual(appCopy.instrumentPractice)
    }
  })

  it("is opened by Bede's card and speaks only in Bede's own voice", () => {
    const demoApp = source(demo, 'App.tsx')
    expect(demoApp).toContain("if (chunk.tool === 'invite_instrument_practice') setShowInstrument(true)")
    const block = demoApp.slice(demoApp.indexOf('<InstrumentPractice'), demoApp.indexOf('/>', demoApp.indexOf('<InstrumentPractice')))
    expect(block).toContain('transport={demoInstrumentTransport(token)}')
    expect(block).toContain('onSpeak={ttsEnabled ? speakNumberTime : undefined}')
    expect(block).toContain('voice={toneVoice}')
    expect(source(demo, 'api.ts')).toMatch(/\/instrument-practice\/demo\$\{path\}/)
  })

  it('makes no audio of its own and never listens', () => {
    for (const name of ['InstrumentPractice.tsx', 'instrumentTones.ts', 'MusicKeyboard.tsx', 'MusicStaff.tsx']) {
      expect(source(demo, name), name).not.toMatch(/AudioContext|createOscillator|new Audio\(|<audio|speechSynthesis|getUserMedia|MediaRecorder/)
    }
  })
})
