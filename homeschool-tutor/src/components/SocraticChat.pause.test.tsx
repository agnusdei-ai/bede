/**
 * Bede stays paused until the child is ready.
 *
 * Owner report: "Bede also doesn't stay paused and auto-resumes even after
 * asked to stay paused in voice & text mode when you ask him to pause." There
 * was no paused state: the 60-second silence timer sent [CONTINUE] and Bede
 * started talking again. These tests drive the real SocraticChat:
 *
 *   * typing "pause" (the server answers with one line and a `pause` chunk)
 *     leaves the chat silent through minutes of waiting, then a typed message
 *     resumes it;
 *   * the Pause button does the same with no words at all;
 *   * "Keep going" sends [RESUME] and Bede's next turn arrives;
 *   * in Voice-on mode the mic does not start on its own while paused, and a
 *     tap on the mic brings it back;
 *   * a mandatory break arriving while paused is still honored.
 * The control test (no pause) proves the harness DOES send [CONTINUE], so
 * the silence in the others is the pause and not a broken timer.
 */
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import i18n from '../i18n'
import en from '../i18n/locales/en.json'
import { useSessionStore } from '../store/sessionStore'
import type { SessionConfig } from '../types'
import { resetVoiceGateForTests } from '../hooks/useTextToSpeech'

const voice = vi.hoisted(() => ({ start: vi.fn(), prewarm: vi.fn(), stop: vi.fn() }))
vi.mock('../hooks/useHybridVoiceInput', () => ({
  useHybridVoiceInput: () => ({
    isListening: false, isTranscribing: false, interim: '', micError: null, clearMicError: () => {},
    isSupported: true, start: voice.start, startHold: voice.start, release: () => {},
    stop: voice.stop, prewarm: voice.prewarm, cancelPrewarm: () => {},
  }),
}))

import SocraticChat from './SocraticChat'

const CONFIG = {
  student_name: 'Ada', grade: '4', grade_stage: '3-5', subjects: ['science'],
} as unknown as SessionConfig

const ACK = "Of course. We'll pause right here. When you're ready, tap “Keep going,” or just talk or type to me."

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
function sse(chunks: object[]): Response {
  const body = chunks.map((c) => `data: ${JSON.stringify(c)}\n\n`).join('')
  return new Response(body, { status: 200, headers: { 'Content-Type': 'text/event-stream' } })
}

const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  const u = String(url)
  if (u.includes('/tutor/chat')) {
    const msg = JSON.parse(String(init?.body ?? '{}')).child_message as string
    if (msg === 'pause') return sse([{ type: 'text', content: ACK }, { type: 'pause' }, { type: 'done' }])
    if (msg === '[RESUME]') return sse([{ type: 'text', content: 'We were looking at the roots.' }, { type: 'done' }])
    return sse([{ type: 'text', content: `Reply to ${msg}` }, { type: 'done' }])
  }
  if (u.includes('/tutor/voice')) return json({ configured: false, where: null, available: false })
  return new Response('{}', { status: 404 })
})
const sentMessages = () => fetchMock.mock.calls
  .filter(([u]) => String(u).includes('/tutor/chat'))
  .map(([, i]) => JSON.parse(String(i?.body ?? '{}')).child_message as string)

async function wait(ms: number) {
  await act(async () => { await vi.advanceTimersByTimeAsync(ms) })
}

async function opened() {
  render(<SocraticChat />)
  await screen.findByText(/Reply to \[START\]/)
  await wait(10)
}

async function type(text: string) {
  fireEvent.change(screen.getByRole('textbox'), { target: { value: text } })
  fireEvent.keyDown(screen.getByRole('textbox'), { key: 'Enter' })
  await wait(10)
}

beforeEach(() => {
  i18n.changeLanguage('en')
  sessionStorage.clear()
  localStorage.clear()
  fetchMock.mockClear()
  voice.start.mockClear(); voice.prewarm.mockClear(); voice.stop.mockClear()
  vi.stubGlobal('fetch', fetchMock)
  resetVoiceGateForTests()
  Element.prototype.scrollIntoView = vi.fn()
  vi.useFakeTimers({ shouldAdvanceTime: true })
  act(() => {
    useSessionStore.getState().logout()
    useSessionStore.getState().setAuth('child-token', 'child')
    useSessionStore.getState().setSessionConfig(CONFIG)
    useSessionStore.getState().startSession()
  })
})
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); sessionStorage.clear(); localStorage.clear() })

describe('a paused lesson stays paused', () => {
  it('control: without a pause, a quiet minute brings [CONTINUE]', async () => {
    await opened()
    await wait(65_000)
    await waitFor(() => expect(sentMessages()).toContain('[CONTINUE]'))
  })

  it('a typed "pause" gets one acknowledgment, then nothing for minutes; a typed message resumes', async () => {
    await opened()
    await type('pause')
    expect(await screen.findByText(ACK)).toBeTruthy()
    expect(screen.getByRole('button', { name: en.chat.pauseKeepGoing })).toBeTruthy()
    expect(screen.getByRole('status').textContent).toBe(en.chat.pausedNotice)
    await wait(5 * 60_000)
    expect(sentMessages()).toEqual(['[START]', 'pause'])

    await type('Roots drink water')
    expect(sentMessages()).toEqual(['[START]', 'pause', 'Roots drink water'])
    expect(await screen.findByText(/Reply to Roots drink water/)).toBeTruthy()
    expect(screen.queryByRole('button', { name: en.chat.pauseKeepGoing })).toBeNull()
    // Back to normal: a quiet minute brings [CONTINUE] again.
    await wait(65_000)
    await waitFor(() => expect(sentMessages()).toContain('[CONTINUE]'))
  })

  it('Voice-on: the Pause button keeps the mic off too', async () => {
    localStorage.setItem('bede-voice-mode', 'continuous')
    await opened()
    await waitFor(() => expect(voice.start).toHaveBeenCalled())
    await wait(2000)
    voice.start.mockClear()
    voice.stop.mockClear()
    fireEvent.click(screen.getByRole('button', { name: en.chat.pauseLesson }))
    await wait(3 * 60_000)
    expect(voice.start).not.toHaveBeenCalled()
    expect(voice.stop).toHaveBeenCalled()  // a mic that was listening is stopped
  })

  it('the Pause button pauses with no words at all', async () => {
    await opened()
    fireEvent.click(screen.getByRole('button', { name: en.chat.pauseLesson }))
    expect(screen.getByRole('button', { name: en.chat.pauseKeepGoing })).toBeTruthy()
    await wait(5 * 60_000)
    expect(sentMessages()).toEqual(['[START]'])
  })

  it('"Keep going" sends [RESUME] once and Bede\'s next turn arrives', async () => {
    await opened()
    fireEvent.click(screen.getByRole('button', { name: en.chat.pauseLesson }))
    fireEvent.click(screen.getByRole('button', { name: en.chat.pauseKeepGoing }))
    expect(await screen.findByText('We were looking at the roots.')).toBeTruthy()
    expect(sentMessages()).toEqual(['[START]', '[RESUME]'])
    expect(screen.getByRole('button', { name: en.chat.pauseLesson })).toBeTruthy()
  })

  it('a pause that began before the silence timer fired still stops it', async () => {
    await opened()
    await wait(50_000)  // the [CONTINUE] timer is armed and 10 s from firing
    fireEvent.click(screen.getByRole('button', { name: en.chat.pauseLesson }))
    await wait(3 * 60_000)
    expect(sentMessages()).toEqual(['[START]'])
  })

  it('no mic prewarm while paused in hold-to-talk mode', async () => {
    await opened()
    await waitFor(() => expect(voice.prewarm).toHaveBeenCalled())  // control: it prewarms on the child's turn
    voice.prewarm.mockClear()
    await type('pause')  // the turn ends with the child's turn again, now paused
    await screen.findByText(ACK)
    await wait(2 * 60_000)
    expect(voice.prewarm).not.toHaveBeenCalled()
  })

  it('Voice-on: the mic does not start on its own after "pause"; a tap on the mic resumes it', async () => {
    localStorage.setItem('bede-voice-mode', 'continuous')
    await opened()
    await waitFor(() => expect(voice.start).toHaveBeenCalled())
    voice.start.mockClear()
    await wait(2000)  // past MIN_MS_BETWEEN_AUTO_STARTS, so only the pause can hold it back
    await type('pause')  // what Voice-on's onFinal sends when the child says "pause"
    await screen.findByText(ACK)
    await wait(5 * 60_000)
    expect(voice.start).not.toHaveBeenCalled()
    expect(sentMessages()).toEqual(['[START]', 'pause'])

    fireEvent.click(screen.getByTitle(en.chat.micContinuousWaiting))
    await wait(1000)
    expect(voice.start).toHaveBeenCalled()
    expect(screen.queryByRole('button', { name: en.chat.pauseKeepGoing })).toBeNull()
  })

  it('a mandatory break arriving while paused is honored, and the lesson is still paused after it', async () => {
    const { rerender } = render(<SocraticChat />)
    await screen.findByText(/Reply to \[START\]/)
    fireEvent.click(screen.getByRole('button', { name: en.chat.pauseLesson }))
    rerender(<SocraticChat breakActive />)
    expect(screen.queryByRole('button', { name: en.chat.pauseKeepGoing })).toBeNull()
    expect((screen.getByRole('textbox') as HTMLTextAreaElement).disabled).toBe(true)
    rerender(<SocraticChat />)
    expect(screen.getByRole('button', { name: en.chat.pauseKeepGoing })).toBeTruthy()
    await wait(3 * 60_000)
    expect(sentMessages()).toEqual(['[START]'])
  })
})
