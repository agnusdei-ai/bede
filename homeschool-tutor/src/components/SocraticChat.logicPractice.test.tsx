/**
 * Bede's invite_logic_practice card actually opens Reasoning Practice: the
 * chat mounts LogicPractice when the tool chunk streams in, the round loads
 * its lesson from the logic practice route, closing returns to the chat, and
 * the card's own button reopens it.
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
  student_name: 'Ava', grade: '7', grade_stage: '6-8', subjects: ['logic'],
} as unknown as SessionConfig

const CARD = '🧩 *Reasoning Practice* — A few short questions about how arguments work.'
const LESSON = {
  lesson_id: 'G1', level: 'formal', focus: 'conditional_arguments', your_turn_tries: 2,
  watch: {
    kind: 'validity', lines: ['If it is raining, the ground is wet.', 'It is raining.', 'Therefore the ground is wet.'],
    question: 'Does the conclusion follow from the premises?',
    choices: [{ id: 'valid', words: 'Yes' }, { id: 'invalid', words: 'No' }], answer: 'valid', why: 'Safe move.',
  },
  together: [], your_turn: [],
}

function sse(chunks: object[]): Response {
  const body = chunks.map((c) => `data: ${JSON.stringify(c)}\n\n`).join('')
  return new Response(body, { status: 200, headers: { 'Content-Type': 'text/event-stream' } })
}

const fetchMock = vi.fn(async (url: string) => {
  if (String(url).includes('/tutor/chat')) {
    return sse([{ type: 'tool', tool: 'invite_logic_practice', content: CARD }, { type: 'done' }])
  }
  if (String(url).includes('/tutor/voice')) {
    return new Response(JSON.stringify({ configured: false, where: null, available: false }), { status: 200 })
  }
  if (String(url).includes('/logic-practice/')) {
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

describe('the invite_logic_practice card', () => {
  it('opens Reasoning Practice, which loads its lesson from the logic practice route', async () => {
    render(<SocraticChat />)
    expect(await screen.findByRole('dialog', { name: en.logicPractice.title })).toBeTruthy()
    const urls = fetchMock.mock.calls.map(([u]) => String(u))
    expect(urls.some((u) => u.includes('/logic-practice/Ava/lesson'))).toBe(true)
    fireEvent.click(screen.getByRole('button', { name: en.routine.back }))
    expect(screen.queryByRole('dialog', { name: en.logicPractice.title })).toBeNull()
    fireEvent.click(await screen.findByRole('button', { name: en.logicPractice.open }))
    expect(await screen.findByRole('dialog', { name: en.logicPractice.title })).toBeTruthy()
  })
})
