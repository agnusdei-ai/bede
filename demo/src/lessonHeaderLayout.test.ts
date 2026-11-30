/**
 * The demo's copy of the top-bar layout classes Essay Studio's button uses
 * must equal the app's (the endpointing.ts pattern: import both, compare).
 * A drifted copy would lay the demo's button out differently from the
 * product's, which essayParity.test.ts cannot see because it only compares
 * the component files.
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

import * as app from '../../homeschool-tutor/src/utils/lessonHeaderLayout'
import * as demo from './lessonHeaderLayout'

describe('the demo mirrors the app top bar layout classes', () => {
  it('has the same value for every class it carries', () => {
    const names = Object.keys(demo)
    expect(names.sort()).toEqual(['BAR_PANEL_CLASS', 'ESSAY_FULL_LABEL_CLASS', 'ESSAY_SHORT_LABEL_CLASS', 'NARROW_BUTTON_PADDING_CLASS'])
    for (const name of names) {
      expect(demo[name as keyof typeof demo], name).toBe(app[name as keyof typeof app])
    }
  })

  it('carries every class the mirrored Essay Studio button imports', () => {
    const entry = readFileSync(resolve(__dirname, 'EssayStudioEntry.tsx'), 'utf8')
    const imported = entry.match(/import \{([^}]*)\} from '\.\/lessonHeaderLayout'/)?.[1] ?? ''
    for (const name of imported.split(',').map((s) => s.trim()).filter(Boolean)) {
      expect(Object.keys(demo), name).toContain(name)
    }
    expect(imported).not.toBe('')
  })

  it('gives the demo top bar the size container the classes are measured against', () => {
    const appSource = readFileSync(resolve(__dirname, 'App.tsx'), 'utf8')
    const header = appSource.match(/<header className="([^"]*)"/)?.[1] ?? ''
    expect(header).toContain('[container-type:inline-size]')
  })

  it('never imports the household app at runtime', () => {
    for (const file of ['lessonHeaderLayout.ts', 'EssayStudioEntry.tsx']) {
      expect(readFileSync(resolve(__dirname, file), 'utf8'), file).not.toMatch(/from ['"][^'"]*homeschool-tutor/)
    }
  })
})
