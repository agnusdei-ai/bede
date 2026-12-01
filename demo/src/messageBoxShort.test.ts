/**
 * The demo's chat message box on a short screen (a landscape phone): one row
 * of tools, field and Send, with the field 2.5rem tall and tight padding, so
 * the conversation keeps a reading area at 200% text. Every control keeps the
 * 44px floor. The app's own box (homeschool-tutor SocraticChat.tsx) carries the
 * matching textarea class; this file pins the demo's copy.
 *
 * Measured in Chromium (demo ChatScreen, 568x320, 200% text): box 113 px,
 * textarea 184x80, conversation 133 px (about 42% of the screen). jsdom
 * evaluates no layout, so these pin the classes that do the work.
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

const app = readFileSync(resolve(__dirname, 'App.tsx'), 'utf8')

// The message box is the block between its opening wrapper and the Essay
// Studio panel that follows it.
const start = app.indexOf('px-4 py-3 short:py-2 bg-parchment-50 border-t border-sage-200">')
const end = app.indexOf('{essayDraftId && (', start)
const box = app.slice(start, end)

describe("the demo's message box on a short screen", () => {
  it('is found in ChatScreen', () => {
    expect(start).toBeGreaterThan(-1)
    expect(end).toBeGreaterThan(start)
    expect(box).toContain('<textarea')
  })

  it('tightens the strip and keeps the tools and the field on one row', () => {
    expect(box).toContain('short:py-2')
    expect(box).toContain('short:flex-nowrap')
    expect(box).toContain('short:gap-1')
    expect(box).toContain('short:basis-auto short:flex-1')
  })

  it('makes the field 2.5rem tall, not two lines', () => {
    expect(box).toContain('short:h-[2.5rem]')
    expect(box).toContain('short:leading-tight')
  })

  it('tightens the tool buttons but keeps the 44px floor on every one', () => {
    expect(box).toContain('short:p-1.5 min-h-[44px] min-w-[44px]')
    expect(box).toContain('p-3 short:p-1.5 min-w-[44px] min-h-[44px]')
    // The send button is one of the four p-2.5 buttons that carry the tight class.
    expect((box.match(/short:p-1\.5 min-h-\[44px\] min-w-\[44px\]/g) ?? []).length).toBeGreaterThanOrEqual(4)
  })

  it('does not use a viewport width breakpoint for the short-screen rules', () => {
    const shortRules = box.split(/\s+/).filter((c) => c.startsWith('short:'))
    expect(shortRules.length).toBeGreaterThan(0)
    for (const c of shortRules) expect(c).toMatch(/^short:/)
    expect(box.split(/\s+/).some((c) => /^(sm|md|lg|xl):short:/.test(c))).toBe(false)
  })
})
