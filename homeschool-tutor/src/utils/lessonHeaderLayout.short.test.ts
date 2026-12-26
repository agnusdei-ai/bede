/**
 * The short-screen contract: on a landscape phone (max-height 500px, the
 * `short` screen) the top bar is one row, and the chat's message box is a
 * short strip, so the conversation keeps a reading area at 200% text.
 *
 * Measured in Chromium at 568x320 (see the pull request for the numbers).
 * jsdom evaluates no layout, so these pin the classes that do the work, and
 * the `!` (important) on the display and screen-reader rules is asserted
 * because a container-query variant on the same element otherwise wins.
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

import * as layout from './lessonHeaderLayout'
import * as bar from './chatBarLayout'

const chat = readFileSync(resolve(__dirname, '../components/SocraticChat.tsx'), 'utf8')

describe('on a short screen the top bar is one row', () => {
  it('lets the header row stay on one line', () => {
    expect(layout.HEADER_ROW_CLASS).toContain('short:flex-nowrap')
  })

  it('hides the Bede picture and name line (important, so the container query cannot show it again)', () => {
    expect(layout.BRAND_CLASS).toContain('short:!hidden')
  })

  it('puts the subject beside the actions, not on a second row', () => {
    expect(layout.LESSON_CLASS).toContain('short:basis-auto')
    expect(layout.LESSON_CLASS).toContain('short:order-none')
    expect(layout.LESSON_CLASS).toContain('short:flex-nowrap')
  })

  it('shows Essay as an icon, with its name kept for screen readers', () => {
    // sr-only, not hidden: a display:none label drops out of the accessible name.
    expect(layout.ESSAY_SHORT_LABEL_CLASS).toContain('short:!sr-only')
    expect(layout.ESSAY_SHORT_LABEL_CLASS).not.toContain('short:!hidden')
  })

  it('keeps the subject name in its accessible name when its small label is hidden', () => {
    expect(layout.SUBJECT_LABEL_CLASS).toContain('short:sr-only')
    expect(layout.SUBJECT_LABEL_CLASS).not.toContain('short:hidden')
  })

  it('keeps the subject from taking a second row beside Essay and More', () => {
    expect(layout.SUBJECT_BUTTON_CLASS).toContain('short:flex-[1_1_4rem]')
  })

  it('keeps the More button at the 44px floor on short screens', () => {
    // The button's own classes live in MoreMenu.tsx; the padding that changes
    // here must not drop the minimum height below 44px.
    const menu = readFileSync(resolve(__dirname, '../components/MoreMenu.tsx'), 'utf8')
    expect(menu).toContain('min-h-[44px]')
    expect(menu).toContain('short:py-1')
  })
})

describe("on a short screen the chat's message box is a short strip", () => {
  it('shortens the box and its textarea (SocraticChat.tsx)', () => {
    expect(bar.CHAT_BAR).toContain('short:py-2')
    expect(chat).toContain('className={CHAT_BAR}')
    expect(chat).toContain('short:h-[2.5rem]')
  })

  it('keeps the send and mic controls at their own 44px floor', () => {
    // Every chat-row button is a fixed 44 px square now, at every screen
    // size (utils/chatBarLayout.ts; SocraticChat.chatBar.test.tsx pins the
    // rendered row).
    expect(bar.CHAT_TARGET).toContain('h-[44px] w-[44px]')
    expect(chat).toContain('rounded-lg ${CHAT_TARGET} bg-sage-500 text-white')
  })
})

describe('the short-screen rules use no viewport width breakpoint', () => {
  it('uses only the height screen, never sm/md/lg', () => {
    const shortClasses = [
      layout.HEADER_ROW_CLASS, layout.BRAND_CLASS, layout.LESSON_CLASS, layout.SUBJECT_BUTTON_CLASS,
      layout.ESSAY_SHORT_LABEL_CLASS, layout.SUBJECT_LABEL_CLASS,
    ].join(' ')
    expect(shortClasses).not.toMatch(/(^|\s)(sm|md|lg|xl|2xl):/)
  })
})
