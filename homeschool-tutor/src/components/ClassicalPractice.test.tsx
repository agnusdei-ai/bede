/**
 * Latin and Greek practice: the screen draws what the server sends, asks the
 * server whether a tap is right, and speaks only fixed instruction lines in
 * Bede's voice, never Greek letters. And Bede's invite_classical_practice
 * card opens the right language's round in the real chat.
 */
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../i18n'
import { useSessionStore } from '../store/sessionStore'
import type { SessionConfig } from '../types'
import type { ClassicalAnswerResult, ClassicalLesson, ClassicalPracticeTransport } from '../services/classicalPracticeApi'
import { hasGreek } from '../services/classicalPracticeApi'
import ClassicalPractice, { lineToSay } from './ClassicalPractice'
import SocraticChat from './SocraticChat'
import { resetVoiceGateForTests } from '../hooks/useTextToSpeech'

const GREEK: ClassicalLesson = {
  lesson_id: 'G1', language: 'greek', band: '3-5', your_turn_tries: 2,
  watch: {
    kind: 'meaning', shown: 'λόγος', translit: 'logos', ref: '', choices: ['word, reason', 'hope', 'life'],
    prompt: { key: 'meaning_greek', args: { word: 'logos' } }, answer: { choice: 'word, reason' },
  },
  together: [{
    kind: 'transliteration', shown: 'ἀγάπη', translit: '', ref: '', choices: ['agapē', 'hodos', 'zōē'],
    prompt: { key: 'transliteration_greek', args: {} },
  }],
  your_turn: [{
    kind: 'meaning', shown: 'φῶς', translit: 'phōs', ref: '', choices: ['light', 'peace', 'God'],
    prompt: { key: 'meaning_greek', args: { word: 'phōs' } },
  }],
}

function transport(answers: ClassicalAnswerResult[] = []): ClassicalPracticeTransport & { answer: ReturnType<typeof vi.fn> } {
  const queue = [...answers]
  return {
    load: vi.fn(async () => GREEK),
    answer: vi.fn(async (): Promise<ClassicalAnswerResult> => queue.shift() ?? { understood: true, correct: true, recorded: true }),
  }
}

beforeEach(() => { i18n.changeLanguage('en') })
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

describe('the round', () => {
  it('shows the Greek and its transliteration, and never hands the voice Greek', async () => {
    const spoken: string[] = []
    render(<ClassicalPractice language="greek" transport={transport()} onClose={() => {}} onSpeak={(l) => spoken.push(l)} />)
    expect((await screen.findByTestId('classical-shown')).textContent).toBe('λόγος')
    expect(screen.getByText('In our letters: logos')).toBeTruthy()
    expect(screen.getByTestId('classical-line').textContent).toBe('This Greek word, logos, means word, reason.')
    await waitFor(() => expect(spoken).toContain('This Greek word, logos, means word, reason.'))
    fireEvent.click(screen.getByRole('button', { name: "Let's try" }))
    await screen.findByText('ἀγάπη')
    expect(spoken.length).toBeGreaterThan(1)
    expect(spoken.every((l) => !hasGreek(l))).toBe(true)
  })

  it('refuses a line carrying Greek letters even if one arrived', () => {
    expect(lineToSay('What does ἀγάπη mean?')).toBe('')
    expect(lineToSay('What does agapē mean?')).toBe('What does agapē mean?')
  })

  it('checks with the server and shows the answer after a miss, then goes on to Your turn', async () => {
    const tr = transport([{ understood: true, correct: false, reveal: { choice: 'agapē' } }])
    render(<ClassicalPractice language="greek" transport={tr} onClose={() => {}} />)
    fireEvent.click(await screen.findByRole('button', { name: "Let's try" }))
    fireEvent.click(await screen.findByRole('button', { name: 'hodos' }))
    expect(await screen.findByText("Here's the answer. Have a look at it.")).toBeTruthy()
    expect(tr.answer).toHaveBeenCalledWith('G1', 'together', 0, 'hodos')
    expect(screen.getByRole('button', { name: /agapē/ }).hasAttribute('data-revealed')).toBe(true)
    fireEvent.click(screen.getByRole('button', { name: 'Next' }))
    fireEvent.click(await screen.findByRole('button', { name: 'light' }))
    expect(await screen.findByText("That's it!")).toBeTruthy()
    expect(tr.answer).toHaveBeenLastCalledWith('G1', 'your_turn', 0, 'light')
    fireEvent.click(screen.getByRole('button', { name: 'Next' }))
    expect(await screen.findByText('All done. Well worked!')).toBeTruthy()
  })

  it('reads in Spanish for a Spanish session', async () => {
    await i18n.changeLanguage('es')
    render(<ClassicalPractice language="greek" transport={transport()} onClose={() => {}} />)
    expect(await screen.findByRole('dialog', { name: 'Práctica de Griego' })).toBeTruthy()
    expect(screen.getByTestId('classical-line').textContent).toBe('Esta palabra griega, logos, significa word, reason.')
  })
})

// ── The card opens the round in the real chat ────────────────────────────

const CONFIG = { student_name: 'Ada', grade: '5', grade_stage: '3-5', subjects: ['latin', 'greek'] } as unknown as SessionConfig
let language: 'latin' | 'greek' = 'latin'
const CARDS = { latin: '🏛️ *Latin Practice* — Let’s practice.', greek: '🏺 *Greek Practice* — Let’s practice.' }

const fetchMock = vi.fn(async (url: string) => {
  const u = String(url)
  if (u.includes('/tutor/chat')) {
    const body = [{ type: 'tool', tool: 'invite_classical_practice', language, content: CARDS[language] }, { type: 'done' }]
      .map((c) => `data: ${JSON.stringify(c)}\n\n`).join('')
    return new Response(body, { status: 200, headers: { 'Content-Type': 'text/event-stream' } })
  }
  if (u.includes('/tutor/voice')) {
    return new Response(JSON.stringify({ configured: false, where: null, available: false }), { status: 200 })
  }
  if (u.includes('/classical-practice/')) {
    return new Response(JSON.stringify({ ...GREEK, language }), { status: 200, headers: { 'Content-Type': 'application/json' } })
  }
  return new Response('{}', { status: 404 })
})

describe('the invite_classical_practice card', () => {
  beforeEach(() => {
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

  it.each(['latin', 'greek'] as const)('opens the %s round from the lesson route, and the card reopens it', async (lang) => {
    language = lang
    act(() => {
      useSessionStore.getState().setSessionConfig({ ...CONFIG, subjects: [lang] } as SessionConfig)
      useSessionStore.getState().startSession()
    })
    render(<SocraticChat />)
    const title = lang === 'latin' ? 'Latin Practice' : 'Greek Practice'
    expect(await screen.findByRole('dialog', { name: title })).toBeTruthy()
    const urls = fetchMock.mock.calls.map(([u]) => String(u))
    expect(urls.some((u) => u.includes(`/classical-practice/Ada/${lang}/lesson`))).toBe(true)
    fireEvent.click(screen.getByRole('button', { name: 'Back to Bede' }))
    await waitFor(() => expect(screen.queryByRole('dialog', { name: title })).toBeNull())
    fireEvent.click(await screen.findByRole('button', { name: 'Start practice' }))
    expect(await screen.findByRole('dialog', { name: title })).toBeTruthy()
  })
})
