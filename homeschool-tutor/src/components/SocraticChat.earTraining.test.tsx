/**
 * Bede's invite_ear_training card actually opens Ear Training: the chat
 * mounts EarTraining when the tool chunk streams in, the round loads its
 * lesson from the music practice route, closing returns to the chat, and the
 * card's own button reopens it.
 */
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../i18n'
import en from '../i18n/locales/en.json'
import { useSessionStore } from '../store/sessionStore'
import type { SessionConfig } from '../types'
import SocraticChat from './SocraticChat'
import { resetVoiceGateForTests } from '../hooks/useTextToSpeech'

const CONFIG = {
  student_name: 'Ava', grade: '5', grade_stage: '3-5', subjects: ['art_music'],
} as unknown as SessionConfig

const CARD = '👂 *Ear Training* — A few short listening questions.'
const LESSON = {
  lesson_id: 'E1', level: '3', your_turn_tries: 2,
  watch: {
    kind: 'higher_lower', lines: ['Press Play.'], question: 'Which sound was higher?',
    tones: [{ note: 'C4', ms: 600, gap_ms: 350 }, { note: 'G4', ms: 600, gap_ms: 0 }],
    written: { question: 'Look at the notes.', figure: { type: 'notes', clef: 'treble', positions: [-2, 2] } },
    choices: [{ id: 'first', words: 'The first one' }, { id: 'second', words: 'The second one' }],
    answer: 'second', why: 'The second was higher.',
  },
  together: [], your_turn: [],
}

function sse(chunks: object[]): Response {
  const body = chunks.map((c) => `data: ${JSON.stringify(c)}\n\n`).join('')
  return new Response(body, { status: 200, headers: { 'Content-Type': 'text/event-stream' } })
}

const fetchMock = vi.fn(async (url: string) => {
  if (String(url).includes('/tutor/chat')) {
    return sse([{ type: 'tool', tool: 'invite_ear_training', content: CARD }, { type: 'done' }])
  }
  if (String(url).includes('/tutor/voice')) {
    return new Response(JSON.stringify({ configured: false, where: null, available: false }), { status: 200 })
  }
  if (String(url).includes('/ear-training/')) {
    return new Response(JSON.stringify(LESSON), { status: 200, headers: { 'Content-Type': 'application/json' } })
  }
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

describe('the invite_ear_training card', () => {
  it('opens Ear Training, which loads its lesson from the music practice route', async () => {
    render(<SocraticChat />)
    expect(await screen.findByRole('dialog', { name: en.earTraining.title })).toBeTruthy()
    const urls = fetchMock.mock.calls.map(([u]) => String(u))
    expect(urls.some((u) => u.includes('/ear-training/Ava/lesson'))).toBe(true)
    fireEvent.click(screen.getByRole('button', { name: en.routine.back }))
    expect(screen.queryByRole('dialog', { name: en.earTraining.title })).toBeNull()
    fireEvent.click(await screen.findByRole('button', { name: en.earTraining.open }))
    expect(await screen.findByRole('dialog', { name: en.earTraining.title })).toBeTruthy()
  })

  it('does not play a tone on its own when the round opens', async () => {
    const created: unknown[] = []
    vi.stubGlobal('AudioContext', class { constructor() { created.push(this) } })
    render(<SocraticChat />)
    await screen.findByRole('dialog', { name: en.earTraining.title })
    expect(created).toHaveLength(0)
  })
})
