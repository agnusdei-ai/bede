/**
 * The chat box row fits a phone (utils/chatBarLayout.ts).
 *
 * jsdom does no layout, so the fit itself was measured in real Chromium
 * (320, 375 and 390 px portrait, 844 px landscape, 100/150/200% text; see the
 * pull request). What this file pins is the contract that makes the fit work,
 * on the real rendered row: the row wraps, the text box and Send are one group
 * with a minimum width, the mic is the last button before that group, and
 * every button is a fixed 44 px square.
 */
import { act, cleanup, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../i18n'
import { useSessionStore } from '../store/sessionStore'
import type { SessionConfig } from '../types'
import SocraticChat from './SocraticChat'
import { CHAT_ROW, CHAT_TARGET, TEXT_GROUP } from '../utils/chatBarLayout'

beforeEach(() => {
  i18n.changeLanguage('en')
  sessionStorage.clear()
  vi.stubGlobal('fetch', vi.fn(async () => new Response('data: {"type":"text","content":"Hello."}\n\ndata: {"type":"done"}\n\n', { status: 200 })))
  Element.prototype.scrollIntoView = vi.fn()
  // The mic only renders where the browser can record.
  vi.stubGlobal('AudioContext', class {})
  Object.defineProperty(navigator, 'mediaDevices', { value: { getUserMedia: vi.fn(() => new Promise(() => {})) }, configurable: true })
  act(() => {
    useSessionStore.getState().logout()
    useSessionStore.getState().setAuth('child-token', 'child')
    useSessionStore.getState().setSessionConfig({ student_name: 'Ada', grade: '4', grade_stage: '3-5', subjects: ['living_books'] } as unknown as SessionConfig)
    useSessionStore.getState().startSession()
  })
})

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const classes = (s: string) => s.split(/\s+/).filter(Boolean)

describe('the chat box row', () => {
  it('wraps, with the text box and Send kept together at a minimum width', () => {
    render(<SocraticChat />)
    const row = screen.getByTestId('chat-input-row')
    expect(classes(row.className)).toEqual(expect.arrayContaining(['flex', 'flex-wrap']))
    expect(classes(CHAT_ROW)).not.toContain('flex-nowrap')
    expect(TEXT_GROUP).toContain('min-w-[min(100%,15rem)]')

    const box = screen.getAllByRole('textbox').at(-1) as HTMLTextAreaElement
    const group = box.parentElement as HTMLElement
    expect(group.className).toBe(TEXT_GROUP)
    expect(group.parentElement).toBe(row)
    // Send lives in the same group as the box, so the two never split.
    expect(group.querySelector(`button[title="${i18n.t('chat.sendMessage')}"]`)).not.toBeNull()
  })

  it('makes every button in the row a fixed 44 px target', () => {
    render(<SocraticChat />)
    const row = screen.getByTestId('chat-input-row')
    const buttons = [...row.querySelectorAll('button')]
    expect(buttons.length).toBeGreaterThanOrEqual(4)
    for (const b of buttons) {
      // The labelled Pause / Resume button is wider than a square, never
      // smaller than 44 px (utils/lessonPause.ts).
      if (b.dataset.testid === 'pause-toggle') {
        expect(classes(b.className)).toEqual(expect.arrayContaining(['min-h-[44px]', 'min-w-[44px]']))
        continue
      }
      expect(classes(b.className)).toEqual(expect.arrayContaining(classes(CHAT_TARGET)))
      // No rem padding on a target: it would grow it at 200% text.
      expect(b.className).not.toMatch(/(^|\s)p-(2\.5|3)(\s|$)/)
    }
  })

  it('puts the mic straight before the text box group', () => {
    render(<SocraticChat />)
    const row = screen.getByTestId('chat-input-row')
    const box = screen.getAllByRole('textbox').at(-1) as HTMLTextAreaElement
    const mic = row.querySelector('button.touch-none')
    expect(mic).not.toBeNull()
    expect(mic!.nextElementSibling).toBe(box.parentElement)
  })
})
