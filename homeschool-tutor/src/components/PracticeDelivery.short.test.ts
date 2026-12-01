/**
 * The approved-practice card is capped at a quarter of the screen height, and
 * on a short screen (a landscape phone, max-height 500px) at a fifteenth, so a
 * landscape phone at 200% text keeps room for the conversation (measured in the
 * real chat page: the card at 25% took 80 of 320 px). Only the short screen
 * changes; the card's controls keep their 44px floor, and the card scrolls
 * inside itself. jsdom evaluates no layout, so this pins the classes.
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

const source = readFileSync(resolve(__dirname, 'PracticeDelivery.tsx'), 'utf8')
const card = source.match(/<section\s[\s\S]*?className="([^"]*)"/)?.[1] ?? ''

describe('the approved-practice card on a short screen', () => {
  it('keeps the quarter-height cap on every other screen', () => {
    expect(card).toContain('max-h-[25dvh]')
  })

  it('lowers the cap to a fifteenth on the short screen only', () => {
    expect(card).toContain('short:max-h-[15dvh]')
    expect(card.split(/\s+/).filter((c) => c.includes('max-h-')).every((c) => c === 'max-h-[25dvh]' || c === 'short:max-h-[15dvh]')).toBe(true)
  })

  it('still scrolls inside itself, so nothing is cut off', () => {
    expect(card).toContain('overflow-y-auto')
    expect(card).toContain('shrink-0')
  })

  it('keeps the answer controls at the 44px floor', () => {
    expect(source).toContain('min-h-[44px] items-center gap-2 rounded-lg bg-sage-700')
    expect(source).toContain('min-h-[44px] items-center gap-2 rounded-lg px-2 font-medium text-sage-900')
  })
})
