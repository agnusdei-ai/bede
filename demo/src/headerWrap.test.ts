// jsdom evaluates no layout, so this pins the class contract that keeps the
// header's controls on a phone screen; the rendering itself is measured in
// real Chromium (scripts noted in the pull request). The header now uses the
// app's rem-based layout (lessonHeaderLayout.ts, a byte-for-byte copy checked
// by lessonHeaderLayout.test.ts), so the old viewport `sm:` classes are gone.
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

import { HEADER_CLASS, HEADER_ROW_CLASS, LESSON_CLASS } from './lessonHeaderLayout'

const app = readFileSync(resolve(import.meta.dirname, 'App.tsx'), 'utf8')

describe('chat header on a phone', () => {
  it('lays the bar out by its own width in rem, from the app layout', () => {
    expect(app).toContain('<header className={`relative z-30 ${HEADER_CLASS}`}')
    expect(app).toContain('<div className={HEADER_ROW_CLASS}>')
    expect(app).toContain('<div className={LESSON_CLASS}>')
    expect(app).toContain('<div className={BRAND_CLASS}>')
    // The viewport breakpoints the old header used cannot see the text size.
    expect(app.slice(app.indexOf('<header className={`relative z-30'), app.indexOf('</header>'))).not.toMatch(/\bsm:/)
  })

  it('wraps the subject to its own row on a phone, and keeps the bar one row when wide', () => {
    expect(HEADER_ROW_CLASS).toContain('flex-wrap')
    expect(LESSON_CLASS).toContain('basis-full')
    expect(LESSON_CLASS).toContain('[@container(max-width:11.99rem)]:contents')
  })

  it('keeps clear of the fixed text-size button at any text size', () => {
    // The header's right padding is in rem and clears the 44px floor of the button.
    expect(HEADER_CLASS).toContain('pr-[max(3.75rem,calc(1rem_+_44px))]')
  })

  it('keeps Finish the demo reachable, as an ordinary row in More', () => {
    expect(app).toContain("onClick={() => { close(); onFinishDemo() }}")
    expect(app).toContain("{t('header.finishDemo')}")
  })

  it('gives the message box its own row on a phone', () => {
    expect(app).toContain('flex min-w-0 basis-full items-end gap-2 short:basis-auto short:flex-1 sm:basis-auto sm:flex-1')
  })

  it('puts the debug toggle in the adult controls menu, not the header', () => {
    const menu = readFileSync(resolve(import.meta.dirname, 'ParentControls.tsx'), 'utf8')
    expect(menu).toContain('onToggleDebug')
    expect(app).toContain('onToggleDebug={() => setShowDebug((v) => !v)}')
    expect(app).not.toContain('<Bug ')
  })
})
