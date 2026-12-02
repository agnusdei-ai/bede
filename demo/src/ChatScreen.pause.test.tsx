/**
 * Bede stays paused until the visitor is ready. Mirrors homeschool-tutor's
 * SocraticChat.pause.test.tsx: the demo sells the app, so a demo that kept
 * talking after "wait" would be demoing a bug the family no longer has.
 */
import { createRef } from 'react'
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import en from './i18n/locales/en.json'
import es from './i18n/locales/es.json'
import { IDLE_TIMEOUT_MS, IDLE_WARNING_MS } from './idleTimeout'
import type { StreamChunk } from './api'
import i18n from './i18n'

const voice = vi.hoisted(() => ({ start: vi.fn(), prewarm: vi.fn(), stop: vi.fn() }))
vi.mock('./useHybridVoiceInput', () => ({
  useHybridVoiceInput: () => ({
    isListening: false, isTranscribing: false, interim: '', micError: null, clearMicError: () => {},
    isSupported: true, start: voice.start, startHold: voice.start, release: () => {},
    stop: voice.stop, prewarm: voice.prewarm, cancelPrewarm: () => {},
  }),
}))

import App, { ChatScreen } from './App'

type RunChat = Parameters<typeof ChatScreen>[0]['runChat']
const ACK = "Of course. We'll pause right here. When you're ready, tap “Keep going,” or just talk or type to me."

const sent: string[] = []
const runChat: RunChat = async function* (_s, _h, message) {
  sent.push(message)
  if (message === 'pause') {
    yield { type: 'text', content: ACK } as StreamChunk
    yield { type: 'pause' } as StreamChunk
  } else if (message === '[RESUME]') {
    yield { type: 'text', content: 'We were looking at the roots.' } as StreamChunk
  } else {
    yield { type: 'text', content: `Reply to ${message}` } as StreamChunk
  }
  yield { type: 'done' } as StreamChunk
}

async function wait(ms: number) {
  await act(async () => { await vi.advanceTimersByTimeAsync(ms) })
}

async function opened() {
  render(
    <ChatScreen
      displayName="Sam" grade="4" subjects={['science']} runChat={runChat}
      token="demo-token" code="ABC123" header={null}
      onFinishDemo={vi.fn()} onSessionInvalid={vi.fn()}
      sessionStateRef={createRef() as never} sessionStartedAt={Date.now()}
    />,
  )
  await screen.findByText(/Reply to \[START\]/)
  await wait(10)
}

async function type(text: string) {
  const box = screen.getAllByRole('textbox')[0]
  fireEvent.change(box, { target: { value: text } })
  fireEvent.keyDown(box, { key: 'Enter' })
  await wait(10)
}

beforeEach(() => {
  i18n.changeLanguage('en')
  sessionStorage.clear()
  localStorage.clear()
  sent.length = 0
  voice.start.mockClear(); voice.prewarm.mockClear(); voice.stop.mockClear()
  Element.prototype.scrollIntoView = vi.fn()
  vi.stubGlobal('fetch', vi.fn(async () => new Response('{}', { status: 404 })))
  vi.useFakeTimers({ shouldAdvanceTime: true })
})
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); sessionStorage.clear(); localStorage.clear() })

describe('a paused demo lesson stays paused', () => {
  it('control: without a pause, a quiet minute brings [CONTINUE]', async () => {
    await opened()
    await wait(65_000)
    await waitFor(() => expect(sent).toContain('[CONTINUE]'))
  })

  it('a typed "pause" gets one acknowledgment, then nothing for minutes; a typed message resumes', async () => {
    await opened()
    await type('pause')
    expect(await screen.findByText(ACK)).toBeTruthy()
    expect(screen.getByRole('button', { name: en.chatScreen.pauseKeepGoing })).toBeTruthy()
    await wait(5 * 60_000)
    expect(sent).toEqual(['[START]', 'pause'])
    await type('Roots drink water')
    expect(await screen.findByText(/Reply to Roots drink water/)).toBeTruthy()
    expect(screen.queryByRole('button', { name: en.chatScreen.pauseKeepGoing })).toBeNull()
    await wait(65_000)
    await waitFor(() => expect(sent).toContain('[CONTINUE]'))
  })

  it('Voice-on: the Pause button keeps the mic off too, and stops one that was listening', async () => {
    localStorage.setItem('bede-voice-mode', 'continuous')
    await opened()
    await waitFor(() => expect(voice.start).toHaveBeenCalled())
    await wait(2000)
    voice.start.mockClear()
    voice.stop.mockClear()
    fireEvent.click(screen.getByRole('button', { name: en.chatScreen.pauseLesson }))
    await wait(3 * 60_000)
    expect(voice.start).not.toHaveBeenCalled()
    expect(voice.stop).toHaveBeenCalled()
  })

  it('the Pause button pauses with no words at all', async () => {
    await opened()
    fireEvent.click(screen.getByRole('button', { name: en.chatScreen.pauseLesson }))
    await wait(5 * 60_000)
    expect(sent).toEqual(['[START]'])
  })

  it('"Keep going" sends [RESUME] once and Bede\'s next turn arrives', async () => {
    await opened()
    fireEvent.click(screen.getByRole('button', { name: en.chatScreen.pauseLesson }))
    fireEvent.click(screen.getByRole('button', { name: en.chatScreen.pauseKeepGoing }))
    expect(await screen.findByText('We were looking at the roots.')).toBeTruthy()
    expect(sent).toEqual(['[START]', '[RESUME]'])
  })

  it('no mic prewarm while paused', async () => {
    await opened()
    await waitFor(() => expect(voice.prewarm).toHaveBeenCalled())  // control: it prewarms on the visitor's turn
    voice.prewarm.mockClear()
    await type('pause')
    await screen.findByText(ACK)
    await wait(2 * 60_000)
    expect(voice.prewarm).not.toHaveBeenCalled()
  })

  it('Voice-on: the mic does not start on its own while paused; a press on the mic resumes it', async () => {
    localStorage.setItem('bede-voice-mode', 'continuous')
    await opened()
    await waitFor(() => expect(voice.start).toHaveBeenCalled())
    voice.start.mockClear()
    await wait(2000)  // past MIN_MS_BETWEEN_AUTO_STARTS, so only the pause can hold it back
    await type('pause')
    await screen.findByText(ACK)
    await wait(5 * 60_000)
    expect(voice.start).not.toHaveBeenCalled()
    expect(sent).toEqual(['[START]', 'pause'])

    fireEvent.pointerDown(screen.getByTitle(en.chatScreen.micHoldToTalk), { pointerId: 1 })
    await wait(1000)
    expect(voice.start).toHaveBeenCalled()
    expect(screen.queryByRole('button', { name: en.chatScreen.pauseKeepGoing })).toBeNull()
  })
})

describe('a paused demo lesson left alone signs out (owner direction, PR #990)', () => {
  async function pausedScreen(onPausedIdle: () => void) {
    render(
      <ChatScreen
        displayName="Sam" grade="4" subjects={['science']} runChat={runChat}
        token="demo-token" code="ABC123" header={null}
        onFinishDemo={vi.fn()} onSessionInvalid={vi.fn()} onPausedIdle={onPausedIdle}
        sessionStateRef={createRef() as never} sessionStartedAt={Date.now()}
      />,
    )
    await screen.findByText(/Reply to \[START\]/)
    await wait(10)
  }

  it('paused and untouched: the warning, then the sign-out at the idle time', async () => {
    const onPausedIdle = vi.fn()
    await pausedScreen(onPausedIdle)
    fireEvent.click(screen.getByRole('button', { name: en.chatScreen.pauseLesson }))
    await wait(IDLE_TIMEOUT_MS - IDLE_WARNING_MS + 20_000)
    expect(screen.getByText(en.chatScreen.pausedIdleWarning)).toBeTruthy()
    expect(onPausedIdle).not.toHaveBeenCalled()
    await wait(IDLE_WARNING_MS)
    expect(onPausedIdle).toHaveBeenCalledTimes(1)
    expect(sent).toEqual(['[START]'])  // signing out sent no lesson turn
  })

  it('a touch during the warning clears it and starts the clock again', async () => {
    const onPausedIdle = vi.fn()
    await pausedScreen(onPausedIdle)
    fireEvent.click(screen.getByRole('button', { name: en.chatScreen.pauseLesson }))
    await wait(IDLE_TIMEOUT_MS - IDLE_WARNING_MS + 20_000)
    fireEvent.pointerDown(window)
    await wait(15_000)
    expect(screen.queryByText(en.chatScreen.pausedIdleWarning)).toBeNull()
    await wait(IDLE_WARNING_MS)
    expect(onPausedIdle).not.toHaveBeenCalled()
  })

  it('not paused: no warning and no sign-out, as before', async () => {
    const onPausedIdle = vi.fn()
    await pausedScreen(onPausedIdle)
    await wait(IDLE_TIMEOUT_MS + 5 * 60_000)
    expect(onPausedIdle).not.toHaveBeenCalled()
    expect(screen.queryByText(en.chatScreen.pausedIdleWarning)).toBeNull()
  })

  it('the messages name the same number of minutes as the idle time', () => {
    const minutes = String(IDLE_TIMEOUT_MS / 60_000)
    for (const lang of [en, es]) {
      expect(lang.codeScreen.signedOutPausedIdle).toContain(minutes)
    }
  })
})

describe('the whole demo: signed out the normal way, with a reason on the code screen', () => {
  it('ends the session on the server, clears the lesson, and says why', async () => {
    const calls: string[] = []
    vi.stubGlobal('fetch', vi.fn(async (url: string) => {
      const u = String(url)
      calls.push(u)
      if (u.includes('/tutor/demo-config')) {
        return new Response(JSON.stringify({ student_name: 'Sam', grade: '4', grade_stage: '3-5', subjects: ['science'] }), { status: 200, headers: { 'Content-Type': 'application/json' } })
      }
      if (u.includes('/tutor/chat')) {
        return new Response('data: {"type":"text","content":"Hello from Bede."}\n\ndata: {"type":"done"}\n\n', { status: 200, headers: { 'Content-Type': 'text/event-stream' } })
      }
      return new Response('{}', { status: 404 })
    }))
    sessionStorage.setItem('bede-demo-auth', JSON.stringify({ token: 'demo-token', code: 'ABC123' }))
    render(<App />)
    await screen.findByText('Hello from Bede.')
    fireEvent.click(screen.getByRole('button', { name: en.chatScreen.pauseLesson }))
    await wait(IDLE_TIMEOUT_MS + 30_000)
    expect(calls.some((u) => u.includes('/auth/logout'))).toBe(true)
    expect(sessionStorage.getItem('bede-demo-auth')).toBeNull()
    expect(sessionStorage.getItem('bede-demo-chat-ABC123')).toBeNull()
    expect(await screen.findByText(en.codeScreen.signedOutPausedIdle)).toBeTruthy()
  })
})
