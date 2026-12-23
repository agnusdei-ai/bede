/**
 * Music Practice in the demo is the household app's screen, byte for byte but
 * for its imports, with the same wire types and copy (owner decision
 * 2026-12-11). The demo hands it only Bede's own voice, and Bede's card opens
 * it. It plays no sound. Its right answers go to the demo session's work
 * record only, for grades 3-8; the server side of that is
 * homeschool-api/tests/test_music_practice_demo.py.
 */
import { readFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

const app = resolve(__dirname, '../../homeschool-tutor/src')
const demo = __dirname
const source = (root: string, path: string) => readFileSync(join(root, path), 'utf8')

describe('demo Music Practice mirrors the household app', () => {
  it('keeps the screen, the pictures and the wire types identical', () => {
    expect(source(demo, 'MusicPractice.tsx')).toBe(source(app, 'components/MusicPractice.tsx')
      .replace('../services/musicPracticeTypes', './musicPracticeTypes')
      .replace('./routine/RoutineShell', './RoutineShell'))
    for (const name of ['MusicFigure.tsx', 'MusicStaff.tsx']) {
      expect(source(demo, name), name).toBe(source(app, `components/${name}`)
        .replace('../services/musicPracticeTypes', './musicPracticeTypes')
        .replace('../services/instrumentPracticeTypes', './instrumentPracticeTypes'))
    }
    expect(source(demo, 'MusicKeyboard.tsx')).toBe(source(app, 'components/MusicKeyboard.tsx')
      .replace('../services/instrumentPracticeTypes', './instrumentPracticeTypes'))
    expect(source(demo, 'musicPracticeTypes.ts')).toBe(source(app, 'services/musicPracticeTypes.ts'))
  })

  it('carries the same copy in both languages', () => {
    for (const lang of ['en', 'es']) {
      const appCopy = JSON.parse(source(app, `i18n/locales/${lang}.json`))
      const demoCopy = JSON.parse(source(demo, `i18n/locales/${lang}.json`))
      expect(demoCopy.musicPractice).toEqual(appCopy.musicPractice)
    }
  })

  it("is opened by Bede's card and speaks only in Bede's own voice", () => {
    const demoApp = source(demo, 'App.tsx')
    expect(demoApp).toContain("if (chunk.tool === 'invite_music_practice') setShowMusic(true)")
    const block = demoApp.slice(demoApp.indexOf('<MusicPractice'), demoApp.indexOf('/>', demoApp.indexOf('<MusicPractice')))
    expect(block).toContain('transport={demoMusicTransport(token)}')
    expect(block).toContain('onSpeak={ttsEnabled ? speakNumberTime : undefined}')
    expect(source(demo, 'api.ts')).toMatch(/\/music-practice\/demo\$\{path\}/)
  })

  it('plays no sound of its own', () => {
    for (const name of ['MusicPractice.tsx', 'MusicFigure.tsx', 'MusicStaff.tsx', 'MusicKeyboard.tsx']) {
      expect(source(demo, name), name).not.toMatch(/AudioContext|createOscillator|new Audio\(|<audio|speechSynthesis/)
    }
  })
})
