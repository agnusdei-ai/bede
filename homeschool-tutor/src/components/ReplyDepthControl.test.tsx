/** The learner's "Answer faster / Let Bede choose / Think longer" for this sitting: held in
 *  the session store (never persisted), reset by sign-out and a new session, and sent with
 *  each turn (services/api.ts). Only these three values exist; the server caps at medium. */
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../i18n'
import en from '../i18n/locales/en.json'
import es from '../i18n/locales/es.json'
import { useSessionStore } from '../store/sessionStore'
import ReplyDepthControl, { REPLY_DEPTHS } from './ReplyDepthControl'

beforeEach(() => { i18n.changeLanguage('en'); act(() => useSessionStore.getState().logout()) })
afterEach(() => { cleanup(); vi.restoreAllMocks() })

describe('ReplyDepthControl', () => {
  it('starts on Let Bede choose and records a tap', () => {
    render(<ReplyDepthControl />)
    const auto = screen.getByRole('button', { name: en.replyDepth.auto })
    expect(auto.getAttribute('aria-pressed')).toBe('true')
    fireEvent.click(screen.getByRole('button', { name: en.replyDepth.deeper }))
    expect(useSessionStore.getState().replyDepth).toBe('deeper')
    expect(screen.getByRole('button', { name: en.replyDepth.deeper }).getAttribute('aria-pressed')).toBe('true')
  })

  it('offers exactly three choices, every one translated', () => {
    expect([...REPLY_DEPTHS]).toEqual(['quicker', 'auto', 'deeper'])
    for (const locale of [en, es]) {
      for (const key of ['label', 'hint', ...REPLY_DEPTHS, ...REPLY_DEPTHS.map((d) => `${d}Hint`)]) {
        expect((locale.replyDepth as Record<string, string>)[key], key).toBeTruthy()
      }
    }
  })

  it('is reset by signing out and by a new session, and is never persisted', () => {
    act(() => useSessionStore.getState().setReplyDepth('quicker'))
    act(() => useSessionStore.getState().logout())
    expect(useSessionStore.getState().replyDepth).toBe('auto')
    act(() => useSessionStore.getState().setReplyDepth('deeper'))
    expect(JSON.stringify(sessionStorage)).not.toContain('replyDepth')
  })

  it('is sent with each lesson turn, and Automatic sends nothing', async () => {
    const { streamTutorChat } = await import('../services/api')
    const bodies: Record<string, unknown>[] = []
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (_url, init) => {
      bodies.push(JSON.parse(String((init as RequestInit).body)))
      return new Response('data: {"type":"done"}\n\n', { headers: { 'content-type': 'text/event-stream' } })
    })
    const cfg = { student_name: 'Ava', grade: '3', grade_stage: '3-5', subjects: ['history'] } as never
    for (const depth of ['deeper', 'auto'] as const) {
      for await (const chunk of streamTutorChat('t', cfg, 'history', [], 'hi', undefined, null, null, null,
        null, null, null, null, depth)) { void chunk }
    }
    expect(bodies.map((b) => b.reply_depth)).toEqual(['deeper', null])
  })
})
