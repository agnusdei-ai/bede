/**
 * The demo's Essay Studio is the household app's, not a second copy that
 * drifts (owner direction 2026-11-29). Each screen and the API module are
 * the app's own source with only the substitutions below: imports point at
 * the demo's local modules, and the routes are the demo visitor's own under
 * /essay-studio/demo. Change the app's file, then mirror it with the same
 * substitutions; this fails until the two agree.
 */
import { readFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

import appEn from '../../homeschool-tutor/src/i18n/locales/en.json'
import appEs from '../../homeschool-tutor/src/i18n/locales/es.json'
import demoEn from './i18n/locales/en.json'
import demoEs from './i18n/locales/es.json'

const app = resolve(__dirname, '../../homeschool-tutor/src')
const demo = __dirname
const read = (root: string, path: string) => readFileSync(join(root, path), 'utf8')

const COMPONENT_SUBS: [string, string][] = [
  ["from '../services/api'", "from './essayShared'"],
  ["from '../services/essayStudioApi'", "from './essayStudioApi'"],
  // The app's sign-out waits for a closing essay's last save; the demo has no such sign-out.
  ["from '../services/openSessions'", "from './essayShared'"],
  ["from '../types'", "from './essayShared'"],
  // The top-bar layout classes: a demo-local copy, held equal to the app's
  // by lessonHeaderLayout.test.ts.
  ["from '../utils/lessonHeaderLayout'", "from './lessonHeaderLayout'"],
]
const API_SUBS: [string, string][] = [
  ["from '../types'", "from './essayShared'"],
  ["from './api'", "from './essayShared'"],
  ["from '../utils/requestFailure'", "from './essayShared'"],
  ["const BASE = '/api/essay-studio'\n", "import { DEMO_ESSAY_BASE } from './essayShared'\nconst BASE = DEMO_ESSAY_BASE\n"],
  ['const root = (studentName: string) => `${BASE}/${encodeURIComponent(studentName)}`', 'const root = (_studentName: string) => BASE'],
]
const apply = (source: string, subs: [string, string][]) => subs.reduce((s, [a, b]) => s.split(a).join(b), source)

describe('the demo Essay Studio mirrors the household app', () => {
  it.each(['EssayStudio.tsx', 'EssayStudioCardActions.tsx', 'EssayStudioEntry.tsx', 'EssayStudioApproval.tsx'])(
    '%s is the app screen with only its imports changed', (file) => {
      expect(read(demo, file)).toBe(apply(read(app, `components/${file}`), COMPONENT_SUBS))
    })

  it('the API module differs only in its imports and where the routes live', () => {
    const appApi = read(app, 'services/essayStudioApi.ts')
    for (const [a] of API_SUBS) expect(appApi).toContain(a)
    expect(read(demo, 'essayStudioApi.ts')).toBe(apply(appApi, API_SUBS))
  })

  it('the routes are the demo visitor\'s own, never a family\'s', () => {
    const api = read(demo, 'essayStudioApi.ts')
    expect(api).toContain('const root = (_studentName: string) => BASE')
    expect(read(demo, 'essayShared.ts')).toMatch(/\/essay-studio\/demo`/)
    expect(api).not.toContain("'/api/essay-studio'")
  })

  it('speaks the same words in both locales', () => {
    expect(demoEn.essayStudio).toEqual(appEn.essayStudio)
    expect(demoEs.essayStudio).toEqual(appEs.essayStudio)
  })
})
