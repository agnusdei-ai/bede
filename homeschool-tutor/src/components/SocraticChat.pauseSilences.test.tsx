/**
 * Pause silences Bede at once, and nothing stale comes back afterwards.
 *
 * Drives the real SocraticChat with the real useTextToSpeech (only the mic
 * hook is stood in). jsdom plays nothing, so the shared audio element is
 * given a real notion of "audible", as in useTextToSpeech.bargeIn.test.ts:
 * play() makes it audible, pause() silences it. Bede's reply is four
 * long sentences, so while the first plays the next pieces are being fetched
 * ahead. Pressing Pause must:
 *   * silence the element at once;
 *   * drop the pieces still being fetched (the debug line says `dropped`);
 *   * never play a piece whose fetch resolves after the pause, even one that
 *     ignored the abort;
 *   * stay silent through Resume and minutes after it.
 */
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import i18n from '../i18n'
import { useSessionStore } from '../store/sessionStore'
import type { SessionConfig } from '../types'
import { clearDebugEntries, getDebugEntries } from '../hooks/debugBus'
import { resetVoiceGateForTests } from '../hooks/useTextToSpeech'

vi.mock('../hooks/useHybridVoiceInput', () => ({
  useHybridVoiceInput: () => ({
    isListening: false, isMicLive: false, isTranscribing: false, interim: '', micError: null, clearMicError: () => {},
    isSupported: true, start: vi.fn(), startHold: vi.fn(), release: () => {},
    stop: vi.fn(), prewarm: vi.fn(), cancelPrewarm: () => {},
  }),
}))

import SocraticChat from './SocraticChat'

const REPLY = 'Roots drink water from the soil, a little at a time, all day long and all through the night as well. '
  + 'They also hold the whole plant firmly in the ground, so that the wind and the rain cannot knock it over. '
  + 'Some roots, like the carrot and the beet, even keep food stored away for the plant to use later on. '
  + 'If you looked closely at a root with a magnifying glass, what do you think you would see there?'

let audible = false
let plays = 0
// Each /tutor/speak request waits here until the test lets it answer.
let pending: { resolve: () => void; ignoresAbort: boolean }[] = []

function sse(chunks: object[]): Response {
  return new Response(chunks.map((c) => `data: ${JSON.stringify(c)}\n\n`).join(''), { status: 200, headers: { 'Content-Type': 'text/event-stream' } })
}

const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  const u = String(url)
  if (u.includes('/tutor/chat')) return sse([{ type: 'text', content: REPLY }, { type: 'done' }])
  if (u.includes('/tutor/voice')) return new Response(JSON.stringify({ configured: true, where: 'cloud', available: true }), { status: 200, headers: { 'Content-Type': 'application/json' } })
  if (u.includes('/tutor/speak')) {
    // The first piece answers at once; the rest wait. The second ignores
    // its abort and answers late anyway, the worst case for stale audio.
    const answer = () => ({ ok: true, status: 200, headers: new Headers({ 'X-TTS-Configured': 'True' }), blob: async () => new Blob(['sample-audio'], { type: 'audio/aac' }) }) as unknown as Response
    const index = fetchMock.mock.calls.filter(([x]) => String(x).includes('/tutor/speak')).length
    if (index === 1) return answer()
    const ignoresAbort = index === 2
    return new Promise<Response>((resolve, reject) => {
      pending.push({ resolve: () => resolve(answer()), ignoresAbort })
      if (!ignoresAbort) init?.signal?.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')))
    })
  }
  return new Response('{}', { status: 404 })
})

beforeEach(() => {
  i18n.changeLanguage('en')
  sessionStorage.clear(); localStorage.clear()
  fetchMock.mockClear()
  pending = []; audible = false; plays = 0
  resetVoiceGateForTests()
  clearDebugEntries()
  vi.stubGlobal('fetch', fetchMock)
  Element.prototype.scrollIntoView = vi.fn()
  URL.createObjectURL = vi.fn(() => `blob:piece-${Math.random()}`)
  URL.revokeObjectURL = vi.fn()
  window.HTMLMediaElement.prototype.play = vi.fn(function (this: HTMLAudioElement) {
    if (this.getAttribute('src')?.startsWith('data:')) return Promise.resolve()
    Object.defineProperty(this, 'paused', { configurable: true, get: () => !audible })
    audible = true
    plays += 1
    return Promise.resolve()
  })
  window.HTMLMediaElement.prototype.pause = vi.fn(function () { audible = false })
  act(() => {
    useSessionStore.getState().logout()
    useSessionStore.getState().setAuth('child-token', 'child')
    useSessionStore.getState().setSessionConfig({ student_name: 'Ada', grade: '4', grade_stage: '3-5', subjects: ['science'] } as unknown as SessionConfig)
    useSessionStore.getState().startSession()
  })
})
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks() })

describe('Pause silences Bede', () => {
  it('stops his voice at once and nothing queued or late plays afterwards', async () => {
    render(<SocraticChat />)
    await waitFor(() => expect(audible).toBe(true))
    await waitFor(() => expect(pending.length).toBeGreaterThanOrEqual(2))  // pieces fetched ahead
    const playsBefore = plays

    fireEvent.click(screen.getByTestId('pause-toggle'))
    expect(audible).toBe(false)

    // Every piece still being fetched answers now, one of them ignoring
    // its abort. None of them may play.
    await act(async () => { for (const p of pending) p.resolve(); await new Promise((r) => setTimeout(r, 50)) })
    expect(audible).toBe(false)
    expect(plays).toBe(playsBefore)
    expect(getDebugEntries().some((e) => /TTS piece fetched .* dropped/.test(e.message))).toBe(true)

    // Resume brings the lesson back without a word from Bede.
    fireEvent.click(screen.getByTestId('pause-toggle'))
    await act(async () => { await new Promise((r) => setTimeout(r, 200)) })
    expect(audible).toBe(false)
    expect(plays).toBe(playsBefore)
    expect(fetchMock.mock.calls.filter(([u]) => String(u).includes('/tutor/chat'))).toHaveLength(1)
  })
})
