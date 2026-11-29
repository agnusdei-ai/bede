// jsdom evaluates no layout, so this pins the class contract that keeps the
// header's controls on a phone screen; the rendering itself was measured in
// real Chromium at 375, 390 and 820 px (every header button inside the
// viewport, none under the fixed text-size button, 820 px unchanged).
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

const app = readFileSync(resolve(import.meta.dirname, 'App.tsx'), 'utf8')

// The top bar was rebuilt on 2026-11-29 (owner direction: one row, labelled
// buttons, the rest in a More menu); measured again in real Chromium at
// 375 px (100% and 175% text) and 1280 px: no control off screen, none
// under the text-size button, no sideways scroll.
describe('chat header on a phone', () => {
  it('is one row from sm up and gives the subject its own full row on a phone', () => {
    expect(app).toContain('flex flex-wrap items-center gap-2 sm:flex-nowrap')
    expect(app).toContain('order-last flex basis-full items-center gap-2 min-w-0 sm:order-none sm:basis-auto sm:flex-1')
  })
  it('keeps clear of the fixed text-size button at any text size', () => {
    // rem, so the reserved space grows with the text exactly as the button does.
    expect(app).toContain('shrink-0 pl-4 pr-14 py-2">')
  })
  it('keeps Finish the demo reachable, in the More menu', () => {
    expect(app).toContain("onClick={() => { close(); onFinishDemo() }}")
    expect(app).toContain("{t('header.finishDemo')}")
  })
  it('gives the message box its own row on a phone', () => {
    expect(app).toContain('flex min-w-0 basis-full items-end gap-2 sm:basis-auto sm:flex-1')
  })
  it('puts the debug toggle in the adult controls menu, not the header', () => {
    const menu = readFileSync(resolve(import.meta.dirname, 'ParentControls.tsx'), 'utf8')
    expect(menu).toContain('onToggleDebug')
    expect(app).toContain('onToggleDebug={() => setShowDebug((v) => !v)}')
    expect(app).not.toContain('<Bug ')
  })
})
