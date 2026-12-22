/**
 * Bede's invite_music_practice card actually opens Music Practice: the chat
 * mounts MusicPractice when the tool chunk streams in, the round loads its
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

const CARD = '🎼 *Music Practice* — A few short questions about reading music.'
const LESSON = {
  lesson_id: 'M1', level: '3', focus: 'musical_elements', your_turn_tries: 2,
  watch: {
    kind: 'term', lines: [], figure: null, question: 'What does the word allegro tell the player?',
    choices: [{ id: 'allegro', words: 'fast and lively' }, { id: 'largo', words: 'very slow and broad' }],
    answer: 'allegro', why: 'allegro means “fast and lively”.',
  },
  together: [], your_turn: [],
}

function sse(chunks: object[]): Response {
  const body = chunks.map((c) => `data: ${JSON.stringify(c)}\n\n`).join('')
  return new Response(body, { status: 200, headers: { 'Content-Type': 'text/event-stream' } })
}

const fetchMock = vi.fn(async (url: string) => {
  if (String(url).includes('/tutor/chat')) {
    return sse([{ type: 'tool', tool: 'invite_music_practice', content: CARD }, { type: 'done' }])
  }
  if (String(url).includes('/tutor/voice')) {
    return new Response(JSON.stringify({ configured: false, where: null, available: false }), { status: 200 })
  }
  if (String(url).includes('/music-practice/')) {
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

describe('the invite_music_practice card', () => {
  it('opens Music Practice, which loads its lesson from the music practice route', async () => {
    render(<SocraticChat />)
    expect(await screen.findByRole('dialog', { name: en.musicPractice.title })).toBeTruthy()
    const urls = fetchMock.mock.calls.map(([u]) => String(u))
    expect(urls.some((u) => u.includes('/music-practice/Ava/lesson'))).toBe(true)
    fireEvent.click(screen.getByRole('button', { name: en.routine.back }))
    expect(screen.queryByRole('dialog', { name: en.musicPractice.title })).toBeNull()
    fireEvent.click(await screen.findByRole('button', { name: en.musicPractice.open }))
    expect(await screen.findByRole('dialog', { name: en.musicPractice.title })).toBeTruthy()
  })
})
