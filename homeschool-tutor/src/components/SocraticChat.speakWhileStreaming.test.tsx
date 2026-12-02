/**
 * The chat speaks Bede's reply while it streams (owner direction
 * 2026-11-30): the first clause is sent to Bede's voice while the rest of the
 * reply is still arriving, and a turn that opens a practice round stops
 * speaking at once and says nothing more, so Bede never talks over the round.
 * Drives the real SocraticChat stream consumer and the real voice hook.
 */
import { act, cleanup, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../i18n'
import { useSessionStore } from '../store/sessionStore'
import type { SessionConfig } from '../types'
import SocraticChat from './SocraticChat'
import { resetVoiceGateForTests } from '../hooks/useTextToSpeech'

vi.mock('./K2PhonicsPractice', () => ({ default: () => <div data-testid="phonics-round" /> }))

const CONFIG = {
  student_name: 'Ada', grade: '1', grade_stage: 'K-2', subjects: ['language_arts'],
} as unknown as SessionConfig

let send: ((chunk: object) => void) | null = null
let close: (() => void) | null = null
let spoken: { text: string; signal: AbortSignal }[] = []

const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  const u = String(url)
  if (u.includes('/tutor/chat')) {
    const enc = new TextEncoder()
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        send = (c) => controller.enqueue(enc.encode(`data: ${JSON.stringify(c)}\n\n`))
        let closed = false
        close = () => { if (!closed) { closed = true; controller.close() } }
      },
    })
    return new Response(body, { status: 200, headers: { 'Content-Type': 'text/event-stream' } })
  }
  if (u.includes('/tutor/voice')) {
    return new Response(JSON.stringify({ configured: true, where: 'local', available: true }), { status: 200 })
  }
  if (u.includes('/tutor/speak')) {
    spoken.push({ text: JSON.parse(String(init?.body)).text, signal: init!.signal! })
    return new Promise<Response>(() => {}) // Bede is still speaking
  }
  return new Response('{}', { status: 404 })
})

beforeEach(() => {
  i18n.changeLanguage('en')
  sessionStorage.clear()
  fetchMock.mockClear()
  vi.stubGlobal('fetch', fetchMock)
  resetVoiceGateForTests()
  send = null
  close = null
  spoken = []
  Element.prototype.scrollIntoView = vi.fn()
  act(() => {
    useSessionStore.getState().logout()
    useSessionStore.getState().setAuth('child-token', 'child')
    useSessionStore.getState().setSessionConfig(CONFIG)
    useSessionStore.getState().startSession()
  })
})
afterEach(() => { act(() => close?.()); cleanup(); vi.unstubAllGlobals(); sessionStorage.clear() })

describe("the chat speaks Bede's reply while it streams", () => {
  it('sends the first sentences to Bede\'s voice before the reply has finished', async () => {
    render(<SocraticChat />)
    await waitFor(() => expect(send).not.toBeNull())
    act(() => send!({ type: 'text', content: 'Good morning, Ada! Shall we read our story together today? ' }))
    await waitFor(() => expect(spoken.length).toBe(1))
    expect(spoken[0].text).toBe('Good morning, Ada! Shall we read our story together today?')
    // The reply is still streaming: no 'done' has arrived.
    act(() => send!({ type: 'text', content: 'Slowly and with care.' }))
    act(() => send!({ type: 'done' }))
    act(() => close!())
    expect(await screen.findByText(/Slowly and with care/)).toBeTruthy()
  })

  it('a turn that opens a practice round stops speaking and says nothing more', async () => {
    render(<SocraticChat />)
    await waitFor(() => expect(send).not.toBeNull())
    act(() => send!({ type: 'text', content: 'Good morning, Ada! Shall we read our story together today? ' }))
    await waitFor(() => expect(spoken.length).toBe(1))
    act(() => send!({ type: 'tool', tool: 'invite_practice', area: 'phonics', content: '🔤 Sound Time! Let us play a sound game together now.' }))
    act(() => send!({ type: 'text', content: 'Listen for the first sound in each word. Ready?' }))
    act(() => send!({ type: 'done' }))
    act(() => close!())
    await waitFor(() => expect(spoken[0].signal.aborted).toBe(true))
    await new Promise((r) => setTimeout(r, 30))
    expect(spoken.map((s) => s.text)).toEqual(['Good morning, Ada! Shall we read our story together today?'])
  })
})
