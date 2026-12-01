/**
 * The demo's top-bar layout is the app's, byte for byte. The demo's header,
 * Essay Studio's button and its More menu all size themselves with these
 * classes, so a drifted copy would lay the demo out differently from the
 * product it sells. Comparing the whole file, not a list of names, means a
 * class added to the app later fails here until it is mirrored.
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

import * as demoLayout from './lessonHeaderLayout'

const app = resolve(__dirname, '../../homeschool-tutor/src')
const read = (path: string) => readFileSync(path, 'utf8')

describe('the demo mirrors the app top bar layout', () => {
  it('lessonHeaderLayout.ts is the app file, byte for byte', () => {
    expect(read(resolve(__dirname, 'lessonHeaderLayout.ts'))).toBe(read(resolve(app, 'utils/lessonHeaderLayout.ts')))
  })

  it('MoreMenu.tsx is the app file with only its imports pointing at the demo copy', () => {
    const appMenu = read(resolve(app, 'components/MoreMenu.tsx'))
    const expected = appMenu.split("from '../utils/lessonHeaderLayout'").join("from './lessonHeaderLayout'")
    expect(appMenu).toContain("from '../utils/lessonHeaderLayout'")
    expect(read(resolve(__dirname, 'MoreMenu.tsx'))).toBe(expected)
  })

  it('carries every class the mirrored Essay Studio button imports', () => {
    const entry = read(resolve(__dirname, 'EssayStudioEntry.tsx'))
    const imported = entry.match(/import \{([^}]*)\} from '\.\/lessonHeaderLayout'/)?.[1] ?? ''
    expect(imported).not.toBe('')
    for (const name of imported.split(',').map((s) => s.trim()).filter(Boolean)) {
      expect(Object.keys(demoLayout), name).toContain(name)
    }
  })

  it('gives the demo top bar the size container the classes are measured against', () => {
    const appSource = read(resolve(__dirname, 'App.tsx'))
    expect(appSource).toContain('<header className={`relative z-30 ${HEADER_CLASS}`}')
    expect(demoLayout.HEADER_CLASS).toContain('[container-type:inline-size]')
  })

  it('never imports the household app at runtime', () => {
    for (const file of ['lessonHeaderLayout.ts', 'MoreMenu.tsx', 'EssayStudioEntry.tsx']) {
      expect(read(resolve(__dirname, file)), file).not.toMatch(/from ['"][^'"]*homeschool-tutor/)
    }
  })
})
