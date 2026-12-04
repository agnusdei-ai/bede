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
 *   * one labelled button pauses and, pressed again (now "Resume"), brings
 *     the lesson back: the same element, so focus stays on it;
 *   * Pause stops Bede at once: his voice (with nothing stale playing later),
 *     a reply still arriving, and a listening mic;
 *   * Resume sends nothing and starts nothing: no request, no voice, no mic
 *     for minutes, until the child talks, types or presses the mic
 *     (owner ruling 2026-12-02);
 *   * in Voice-on mode the mic does not start on its own while paused or
 *     after Resume, and a tap on the mic brings it back;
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

const ACK = "Of course. We'll pause right here. When you're ready, tap “Resume,” or just talk or type to me."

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

const toggle = () => screen.getByTestId('pause-toggle') as HTMLButtonElement
const notice = () => screen.getByTestId('paused-notice')

describe('a paused lesson stays paused', () => {
  it('control: without a pause, a quiet minute brings [CONTINUE]', async () => {
    await opened()
    await wait(65_000)
    await waitFor(() => expect(sentMessages()).toContain('[CONTINUE]'))
  })

  it('one labelled button: Pause, then Resume, the same element keeping focus', async () => {
    await opened()
    const button = toggle()
    expect(button.textContent).toBe(en.chat.pauseLesson)
    // A visible word, not an icon with a hidden name.
    expect(button.getAttribute('aria-label')).toBeNull()
    expect(screen.getByRole('button', { name: en.chat.pauseLesson })).toBe(button)
    // The live region is on the page before anything is paused.
    expect(notice().getAttribute('aria-live')).toBe('polite')
    expect(notice().textContent).toBe('')

    button.focus()
    fireEvent.click(button)
    expect(toggle()).toBe(button)
    expect(document.activeElement).toBe(button)
    expect(button.textContent).toBe(en.chat.resumeLesson)
    expect(notice().textContent).toBe(en.chat.pausedNotice)

    fireEvent.click(button)
    expect(toggle()).toBe(button)
    expect(document.activeElement).toBe(button)
    expect(button.textContent).toBe(en.chat.pauseLesson)
    expect(notice().textContent).toBe('')
  })

  it('says Pausar and Continuar in Spanish', async () => {
    await i18n.changeLanguage('es')
    await opened()
    expect(toggle().textContent).toBe('Pausar')
    fireEvent.click(toggle())
    expect(toggle().textContent).toBe('Continuar')
  })

  it('a typed "pause" gets one acknowledgment, then nothing for minutes; a typed message resumes', async () => {
    await opened()
    await type('pause')
    expect(await screen.findByText(ACK)).toBeTruthy()
    expect(toggle().textContent).toBe(en.chat.resumeLesson)
    expect(notice().textContent).toBe(en.chat.pausedNotice)
    await wait(5 * 60_000)
    expect(sentMessages()).toEqual(['[START]', 'pause'])

    await type('Roots drink water')
    expect(sentMessages()).toEqual(['[START]', 'pause', 'Roots drink water'])
    expect(await screen.findByText(/Reply to Roots drink water/)).toBeTruthy()
    expect(toggle().textContent).toBe(en.chat.pauseLesson)
    // Back to normal: a quiet minute brings [CONTINUE] again.
    await wait(65_000)
    await waitFor(() => expect(sentMessages()).toContain('[CONTINUE]'))
  })

  it('Pause, then Resume, sends nothing and starts nothing for minutes', async () => {
    await opened()
    await waitFor(() => expect(voice.prewarm).toHaveBeenCalled())  // control: it prewarms on the child's turn
    fireEvent.click(toggle())
    voice.prewarm.mockClear(); voice.start.mockClear()
    fireEvent.click(toggle())  // Resume
    await wait(4 * 60_000)
    expect(sentMessages()).toEqual(['[START]'])
    expect(voice.prewarm).not.toHaveBeenCalled()
    expect(voice.start).not.toHaveBeenCalled()
    // The lesson is still there.
    expect(screen.getByText(/Reply to \[START\]/)).toBeTruthy()

    // The child's own words start the next turn, and the usual rhythm returns.
    await type('Roots drink water')
    expect(await screen.findByText(/Reply to Roots drink water/)).toBeTruthy()
    await waitFor(() => expect(voice.prewarm).toHaveBeenCalled())
    await wait(65_000)
    await waitFor(() => expect(sentMessages()).toContain('[CONTINUE]'))
  })

  it('pressing the mic after Resume is the child coming back', async () => {
    await opened()
    fireEvent.click(toggle())
    fireEvent.click(toggle())
    voice.start.mockClear()
    const mic = document.querySelector('button.touch-none') as HTMLButtonElement
    fireEvent.pointerDown(mic, { pointerId: 1, button: 0 })
    expect(voice.start).toHaveBeenCalledTimes(1)
  })

  it('Voice-on: Pause stops the mic and Resume does not start it again', async () => {
    localStorage.setItem('bede-voice-mode', 'continuous')
    await opened()
    await waitFor(() => expect(voice.start).toHaveBeenCalled())
    await wait(2000)
    voice.start.mockClear()
    voice.stop.mockClear()
    fireEvent.click(toggle())
    expect(voice.stop).toHaveBeenCalled()  // a mic that was listening is stopped
    await wait(60_000)
    fireEvent.click(toggle())  // Resume
    await wait(3 * 60_000)
    expect(voice.start).not.toHaveBeenCalled()
    expect(sentMessages()).toEqual(['[START]'])
    // The next mic start is the child's tap.
    fireEvent.click(screen.getByTitle(en.chat.micContinuousWaiting))
    expect(voice.start).toHaveBeenCalledTimes(1)
  })

  it('Pause cancels a reply that is still arriving', async () => {
    await opened()
    let requested = false
    let cancelled = false
    const normal = fetchMock.getMockImplementation()!
    fetchMock.mockImplementation(async (u: string, init?: RequestInit) => {
      if (!String(u).includes('/tutor/chat')) return normal(u, init)
      requested = true
      return new Response(new ReadableStream({ start() {}, cancel() { cancelled = true } }), { status: 200, headers: { 'Content-Type': 'text/event-stream' } })
    })
    try {
      await type('Tell me about roots')
      await waitFor(() => expect(requested).toBe(true))
      await wait(10)
      expect(useSessionStore.getState().isStreaming).toBe(true)
      expect(cancelled).toBe(false)
      fireEvent.click(toggle())
      await waitFor(() => expect(cancelled).toBe(true))
      await waitFor(() => expect(useSessionStore.getState().isStreaming).toBe(false))
    } finally {
      fetchMock.mockImplementation(normal)
    }
  })

  it('a pause that began before the silence timer fired still stops it', async () => {
    await opened()
    await wait(50_000)  // the [CONTINUE] timer is armed and 10 s from firing
    fireEvent.click(toggle())
    await wait(3 * 60_000)
    expect(sentMessages()).toEqual(['[START]'])
  })

  it('no mic prewarm while paused in hold-to-talk mode, and the mic stops calling', async () => {
    await opened()
    await waitFor(() => expect(voice.prewarm).toHaveBeenCalled())
    const mic = () => document.querySelector('button.touch-none') as HTMLButtonElement
    expect(mic().className).toContain('animate-pulse-soft')  // control: it calls for the child
    voice.prewarm.mockClear()
    await type('pause')
    await screen.findByText(ACK)
    await wait(2 * 60_000)
    expect(voice.prewarm).not.toHaveBeenCalled()
    expect(mic().className).not.toContain('animate-pulse')
  })

  it('a mandatory break arriving while paused is honored, and the lesson is still paused after it', async () => {
    const { rerender } = render(<SocraticChat />)
    await screen.findByText(/Reply to \[START\]/)
    fireEvent.click(toggle())
    rerender(<SocraticChat breakActive />)
    expect(toggle().disabled).toBe(true)
    expect(notice().textContent).toBe('')
    expect((screen.getByRole('textbox') as HTMLTextAreaElement).disabled).toBe(true)
    rerender(<SocraticChat />)
    expect(toggle().textContent).toBe(en.chat.resumeLesson)
    expect(notice().textContent).toBe(en.chat.pausedNotice)
    await wait(3 * 60_000)
    expect(sentMessages()).toEqual(['[START]'])
  })
})
