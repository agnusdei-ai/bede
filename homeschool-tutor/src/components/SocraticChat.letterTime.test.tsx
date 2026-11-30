/**
 * Bede's invite_practice card with area "handwriting" opens Letter Time in
 * the real chat: the chat reads the server's `area` off the tool chunk,
 * mounts K2HandwritingPractice, which loads its lesson from the handwriting
 * route; the card reopens it; and finishing sends only "the round was
 * finished" (the lesson id and a count), never anything the child wrote.
 */
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../i18n'
import { useSessionStore } from '../store/sessionStore'
import type { SessionConfig } from '../types'
import SocraticChat from './SocraticChat'
import { resetVoiceGateForTests } from '../hooks/useTextToSpeech'

const CONFIG = {
  student_name: 'Ada', grade: 'K', grade_stage: 'K-2', subjects: ['language_arts'],
} as unknown as SessionConfig

const CARD = '✏️ *Letter Time* — Let’s write some letters.'
const item = (char: string, phase?: 'together' | 'your_turn', index?: number) => ({
  text: char, phase, index,
  prompt: { key: 'letter', args: { text: char } },
  view: [-40, -18, 130, 186],
  glyphs: [{ char, x: 0, advance: 0, strokes: [
    { d: 'M 0 0 L 0 100', start: [0, 0], heading: [0, 1], say: { start: 'top', moves: ['down'] } },
  ] }],
})
const LESSON = {
  lesson_id: 'K-0-7-20261130-1-abc', area: 'handwriting', level: 'K', script: 'pre_cursive',
  lines: { top: 0, middle: 50, base: 100, descender: 150 },
  watch: item('l'),
  together: [item('i', 'together', 0), item('t', 'together', 1)],
  your_turn: [item('l', 'your_turn', 0), item('i', 'your_turn', 1), item('t', 'your_turn', 2)],
}

function sse(chunks: object[]): Response {
  const body = chunks.map((c) => `data: ${JSON.stringify(c)}\n\n`).join('')
  return new Response(body, { status: 200, headers: { 'Content-Type': 'text/event-stream' } })
}

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
const fetchMock = vi.fn(async (url: string, _init?: RequestInit) => {
  const u = String(url)
  if (u.includes('/tutor/chat')) {
    return sse([{ type: 'tool', tool: 'invite_practice', area: 'handwriting', content: CARD }, { type: 'done' }])
  }
  if (u.includes('/tutor/voice')) return json({ configured: true, where: 'cloud', available: true })
  if (u.includes('/tutor/speak')) return new Response(null, { status: 204, headers: { 'X-TTS-Configured': 'True' } })
  if (u.includes('/k2-practice/Ada/handwriting/lessons/')) return json({ recorded: true })
  if (u.includes('/k2-practice/Ada/handwriting/lesson')) return json(LESSON)
  return new Response('{}', { status: 404 })
})

beforeEach(() => {
  i18n.changeLanguage('en')
  sessionStorage.clear()
  fetchMock.mockClear()
  vi.stubGlobal('fetch', fetchMock)
  resetVoiceGateForTests()
  Element.prototype.scrollIntoView = vi.fn()
  act(() => {
    useSessionStore.getState().logout()
    useSessionStore.getState().setAuth('child-token', 'child')
    useSessionStore.getState().setSessionConfig(CONFIG)
    useSessionStore.getState().startSession()
  })
})
afterEach(() => { cleanup(); vi.unstubAllGlobals(); sessionStorage.clear() })

describe('the Letter Time card', () => {
  it('opens Letter Time, which loads from the handwriting route, and the card reopens it', async () => {
    render(<SocraticChat />)
    expect(await screen.findByRole('dialog', { name: 'Letter Time' })).toBeTruthy()
    const urls = fetchMock.mock.calls.map(([u]) => String(u))
    expect(urls.some((u) => u.includes('/k2-practice/Ada/handwriting/lesson'))).toBe(true)
    // The Watch line is spoken in Bede's own voice (/tutor/speak).
    await waitFor(() => expect(fetchMock.mock.calls.some(([u, init]) => String(u).includes('/tutor/speak')
      && JSON.parse(String((init as RequestInit).body)).text.startsWith('Watch me write the letter l.'))).toBe(true))
    fireEvent.click(screen.getByRole('button', { name: 'Back to Bede' }))
    expect(screen.queryByRole('dialog', { name: 'Letter Time' })).toBeNull()
    // Reopened by its own button, not mistaken for Sound Time.
    expect(screen.queryByRole('button', { name: 'Start Sound Time' })).toBeNull()
    fireEvent.click(await screen.findByRole('button', { name: 'Start Letter Time' }))
    expect(await screen.findByRole('dialog', { name: 'Letter Time' })).toBeTruthy()
  })

  it('finishing sends the lesson id and a count, and nothing the child wrote', async () => {
    render(<SocraticChat />)
    await screen.findByRole('dialog', { name: 'Letter Time' })
    fireEvent.click(await screen.findByRole('button', { name: 'Let’s try one' }))
    for (let i = 0; i < 2; i += 1) fireEvent.click(screen.getByRole('button', { name: 'I traced it' }))
    for (let i = 0; i < 3; i += 1) {
      fireEvent.click(screen.getByRole('button', { name: 'I wrote it' }))
      fireEvent.click(screen.getByRole('button', { name: 'Next' }))
    }
    expect(await screen.findByText('You finished Letter Time!')).toBeTruthy()
    const done = fetchMock.mock.calls.filter(([u]) => String(u).includes('/handwriting/lessons/'))
    expect(done.length).toBe(1)
    expect(String(done[0][0])).toContain(`/handwriting/lessons/${encodeURIComponent(LESSON.lesson_id)}/done`)
    expect(JSON.parse(String((done[0][1] as RequestInit).body))).toEqual({ written: 3 })
    // No other request carried anything from the round.
    const practice = fetchMock.mock.calls.filter(([u]) => String(u).includes('/k2-practice/'))
    expect(practice.length).toBe(2)
  })
})
