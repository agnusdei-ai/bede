/**
 * The lesson top bar's layout classes (lessonHeaderLayout.ts). jsdom runs no
 * CSS, so what these pin is the contract the layout rests on; the layout
 * itself was measured in real Chromium (child and parent, 375/390/820/1280
 * px, 87.5%/100%/200% text: no sideways scroll, no control off screen or
 * under the text-size button, every tap target at least 44 px).
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

import * as layout from './lessonHeaderLayout'

const classes = Object.entries(layout).filter(([, v]) => typeof v === 'string') as [string, string][]
const src = (p: string) => readFileSync(resolve(__dirname, p), 'utf8')

describe('the lesson bar is laid out by its own width in rem', () => {
  it('uses only the named thresholds, each written as the number it names', () => {
    const allowed = new Set([layout.NARROW_REM, layout.NAME_REM, layout.WIDE_REM, layout.ORATOR_WORD_REM])
    for (const [name, value] of classes) {
      for (const m of value.matchAll(/@container\(min-width:([\d.]+)rem\)/g)) {
        expect(allowed.has(Number(m[1])), `${name}: ${m[0]}`).toBe(true)
      }
      for (const m of value.matchAll(/@container\(max-width:([\d.]+)rem\)/g)) {
        // NARROW is "below 12rem", written so it never overlaps min-width 12rem.
        expect(Number(m[1]), `${name}: ${m[0]}`).toBe(layout.NARROW_REM - 0.01)
      }
    }
  })

  it('puts each switch at the threshold its name says', () => {
    expect(layout.NAME_CLASS).toContain(`[@container(min-width:${layout.NAME_REM}rem)]:block`)
    // More's word is shown at every width: no switch, and never screen-reader-only.
    expect(layout.MORE_WORD_CLASS).not.toContain('sr-only')
    expect(layout.MORE_WORD_CLASS).not.toContain('@container')
    expect(layout.ORATOR_LABEL_CLASS).toContain(`[@container(min-width:${layout.ORATOR_WORD_REM}rem)]:inline`)
    expect(layout.ESSAY_FULL_LABEL_CLASS).toContain(`[@container(min-width:${layout.WIDE_REM}rem)]:inline`)
    // One row from WIDE, and the name gives way before the subject does.
    expect(layout.HEADER_ROW_CLASS).toContain(`[@container(min-width:${layout.WIDE_REM}rem)]:flex-nowrap`)
    expect(layout.BRAND_CLASS).toContain(`[@container(min-width:${layout.WIDE_REM}rem)]:flex-[0_8_auto]`)
    expect(layout.SUBJECT_BUTTON_CLASS).toContain(`[@container(min-width:${layout.WIDE_REM}rem)]:flex-[0_1_auto]`)
    expect(layout.BRAND_CLASS).toContain(`[@container(min-width:${layout.NARROW_REM}rem)]:flex`)
    expect(layout.ORATOR_MENU_SLOT_CLASS).toBe(`[@container(min-width:${layout.NARROW_REM}rem)]:hidden short:!block`)
  })

  it('uses no viewport breakpoint, which cannot see the text size', () => {
    for (const [name, value] of classes) {
      expect(value, name).not.toMatch(/(^|\s)(sm|md|lg|xl|2xl):/)
    }
  })

  it('makes the header the size container every query is measured against', () => {
    expect(layout.HEADER_CLASS).toContain('[container-type:inline-size]')
  })

  it('in NARROW, Orator\'s Studio leaves the bar exactly where its More row appears', () => {
    const below = `[@container(max-width:${layout.NARROW_REM - 0.01}rem)]:hidden`
    const from = `[@container(min-width:${layout.NARROW_REM}rem)]:hidden`
    // A short screen (a landscape phone) moves Orator's Studio into More too.
    expect(layout.ORATOR_SLOT_CLASS).toBe(`${below} short:!hidden`)
    expect(layout.ORATOR_MENU_SLOT_CLASS).toBe(`${from} short:!block`)
  })
})

describe('the bar keeps clear of the floating text-size button', () => {
  // TextSizeControl's collapsed button: top-3 right-3, w-11/h-11 with a 44px
  // floor. If that changes, the bar's clearance has to change with it.
  const control = src('../components/TextSizeControl.tsx')
  const collapsed = control.match(/className="fixed top-3 right-3 z-40[^"]*"/)?.[0] ?? ''

  it('still floats where the clearance assumes, at the size it assumes', () => {
    expect(collapsed).toContain('w-11')
    expect(collapsed).toContain('h-11')
    expect(collapsed).toContain('min-w-[44px]')
    expect(collapsed).toContain('min-h-[44px]')
  })

  it('reserves right-3 + max(w-11, 44px) + a quarter rem, at any text size', () => {
    // 0.75rem + max(2.75rem, 44px) + 0.25rem = max(3.75rem, 1rem + 44px)
    expect(layout.HEADER_CLASS).toContain('pr-[max(3.75rem,calc(1rem_+_44px))]')
  })

  it('opens More below the button, by the same clearance plus the safe area', () => {
    expect(layout.MORE_PANEL_TOP_CLASS).toContain('top-[calc(max(3.75rem,calc(1rem_+_44px))_+_env(safe-area-inset-top,0px))]')
    // ...and runs to the bottom of the screen rather than stopping short.
    expect(layout.MORE_PANEL_TOP_CLASS).toContain('max-h-[calc(100dvh_-_max(3.75rem,calc(1rem_+_44px))_-_env(safe-area-inset-top,0px)_-_0.5rem)]')
  })
})

describe('popovers opened from the bar', () => {
  it('are clamped to the screen at any text size', () => {
    expect(layout.BAR_PANEL_CLASS).toContain('fixed')
    expect(layout.BAR_PANEL_CLASS).toContain('inset-x-2')
    expect(layout.BAR_PANEL_CLASS).toContain('w-[min(24rem,calc(100vw_-_1rem))]')
  })
})
