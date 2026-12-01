/**
 * The narrow phone layout (a content width under 12rem: a 390 px phone at
 * 200% text) is two rows, not three. Row one holds the subject and the clock,
 * row two holds More (with its word) and Essay (icon). The clock comes before
 * More in the order, because More (125 px at 200%) only fits on a line of its
 * own beside Essay; the first cut had More first and the header grew from
 * 124 px on main to 216 px, which pushed the conversation under the 25%
 * floor the browser journeys check.
 *
 * Measured in Chromium at 390x844 (see the pull request for the numbers).
 * jsdom evaluates no layout, so these pin the classes that do the work.
 */
import { describe, expect, it } from 'vitest'

import * as layout from './lessonHeaderLayout'

const NARROW = '[@container(max-width:11.99rem)]'

describe('on a narrow phone the header is two rows, not three', () => {
  it('puts the clock before More in the narrow order', () => {
    expect(layout.STATUS_CLASS).toContain(`${NARROW}:order-2`)
    expect(layout.MORE_SLOT_CLASS).toContain(`${NARROW}:order-3`)
  })

  it('lets the subject shrink beside the clock, so More wraps to its own line', () => {
    // A 60% basis made the subject plus the clock too wide for one line, so the
    // clock wrapped and More went to a third row (header 173 px on a 390 px
    // phone at 200%, against main's 128 px). A zero basis lets the subject take
    // what the clock leaves.
    expect(layout.SUBJECT_BUTTON_CLASS).toContain(`${NARROW}:flex-[1_1_0%]`)
  })

  it('keeps More showing its word, with the short padding and leading that fit the row', () => {
    expect(layout.MORE_WORD_CLASS).not.toContain('sr-only')
    expect(layout.NARROW_BUTTON_PADDING_CLASS).toContain(`${NARROW}:py-1`)
    expect(layout.NARROW_BUTTON_PADDING_CLASS).toContain(`${NARROW}:leading-none`)
  })

  it('tightens the subject pill to the same line height in the narrow layout', () => {
    expect(layout.SUBJECT_PILL_CLASS).toContain(`${NARROW}:leading-none`)
  })

  it('keeps a 3rem floor on the subject, so the clock stays beside it and More does not', () => {
    // Without a floor, at 175% the subject shrank to 13 px because More fitted
    // on the first line. Above 3rem (96 px at 200%) the clock wraps, and the
    // header grows back to three rows.
    expect(layout.SUBJECT_BUTTON_CLASS).toContain(`${NARROW}:min-w-[3rem]`)
  })
})

describe('on a short screen (a landscape phone) the bar keeps every action reachable', () => {
  it('moves Orator\'s Studio into More, where the bar has no room for it', () => {
    // Measured in the real chat page at 568x320 and 200%: with Orator's Studio in
    // the bar the subject button was 0 px wide.
    expect(layout.ORATOR_SLOT_CLASS).toContain('short:!hidden')
    expect(layout.ORATOR_MENU_SLOT_CLASS).toContain('short:!block')
  })

  it('keeps the subject button at the 44px target height', () => {
    expect(layout.SUBJECT_BUTTON_CLASS).toContain('min-h-[44px]')
  })

  it('tightens the gaps between the bar groups, not the controls themselves', () => {
    expect(layout.LESSON_CLASS).toContain('short:gap-1')
    expect(layout.ACTIONS_CLASS).toContain('short:gap-1')
    expect(layout.STATUS_CLASS).toContain('short:gap-1')
  })
})
