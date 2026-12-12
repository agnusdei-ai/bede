/**
 * Ear Training in the demo is the household app's screen, byte for byte but
 * for its imports, with the same wire types and copy (owner decision
 * 2026-12-11). The demo hands it only Bede's own voice and the tone engine,
 * and Bede's card opens it. The tones are made by the visitor's browser; the
 * server side of the demo is homeschool-api/tests/test_ear_training_demo.py.
 */
import { readFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

const app = resolve(__dirname, '../../homeschool-tutor/src')
const demo = __dirname
const source = (root: string, path: string) => readFileSync(join(root, path), 'utf8')

describe('demo Ear Training mirrors the household app', () => {
  it('keeps the screen, the picture and the wire types identical', () => {
    expect(source(demo, 'EarTraining.tsx')).toBe(source(app, 'components/EarTraining.tsx')
      .replace('../services/earTrainingTypes', './earTrainingTypes')
      .replace('./routine/RoutineShell', './RoutineShell')
      .replace('../utils/toneEngine', './toneEngine'))
    expect(source(demo, 'EarFigure.tsx')).toBe(source(app, 'components/EarFigure.tsx')
      .replace('../services/earTrainingTypes', './earTrainingTypes'))
    expect(source(demo, 'earTrainingTypes.ts')).toBe(source(app, 'services/earTrainingTypes.ts'))
  })

  it('carries the same copy in both languages', () => {
    for (const lang of ['en', 'es']) {
      const appCopy = JSON.parse(source(app, `i18n/locales/${lang}.json`))
      const demoCopy = JSON.parse(source(demo, `i18n/locales/${lang}.json`))
      expect(demoCopy.earTraining).toEqual(appCopy.earTraining)
    }
  })

  it("is opened by Bede's card, speaks only in Bede's own voice and uses the one tone engine", () => {
    const demoApp = source(demo, 'App.tsx')
    expect(demoApp).toContain("if (chunk.tool === 'invite_ear_training') setShowEar(true)")
    const block = demoApp.slice(demoApp.indexOf('<EarTraining'), demoApp.indexOf('/>', demoApp.indexOf('<EarTraining')))
    expect(block).toContain('transport={demoEarTransport(token)}')
    expect(block).toContain('onSpeak={ttsEnabled ? speakNumberTime : undefined}')
    expect(block).toContain('voice={toneVoice}')
    expect(source(demo, 'api.ts')).toMatch(/\/ear-training\/demo\$\{path\}/)
    // The screens make no sound themselves: only the tone engine does.
    for (const name of ['EarTraining.tsx', 'EarFigure.tsx']) {
      expect(source(demo, name), name).not.toMatch(/AudioContext|createOscillator|new Audio\(|<audio|speechSynthesis/)
    }
  })
})
