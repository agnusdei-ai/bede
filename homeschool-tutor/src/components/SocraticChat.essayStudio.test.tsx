/**
 * Bede's invite_essay_studio card in the chat: it renders its buttons, the
 * studio opens only when the student presses one (never as the card streams
 * in), the prompt comes from the chunk's own `essay_prompt` field, and while
 * the studio is open the chat stays quiet: no idle [CONTINUE] turn. A break
 * closes the studio so it never sits above the break card.
 */
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import i18n from '../i18n'
import { useSessionStore } from '../store/sessionStore'
import type { SessionConfig } from '../types'
import SocraticChat from './SocraticChat'
import { resetVoiceGateForTests } from '../hooks/useTextToSpeech'

const CONFIG = {
  student_name: 'Ada', grade: '7', grade_stage: '6-8', subjects: ['language_arts'],
} as unknown as SessionConfig

const CARD = '📝 *Essay Studio* — Was Brutus right to join the conspiracy?'
const DRAFT = {
  id: 'd1', subject: 'language_arts', exercise: 'refutation', prompt: 'Was Brutus right to join the conspiracy?',
  title: 'Was Brutus right', stage: 'draft', status: 'active', model_source: '', model_observation: '',
  position: '', opposing_view: '', plan: [], text: '', reflection: '', next_step: null, version: 1,
  word_count: 0, paragraph_count: 0, typed_chars: 0, pasted_chars: 0, coaching: null,
  reflect_questions: [], uses_opposing_view: true, criteria: [], persistence: 'saved',
  created_at: 'now', updated_at: 'now',
}

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
function sse(chunks: object[]): Response {
  const body = chunks.map((c) => `data: ${JSON.stringify(c)}\n\n`).join('')
  return new Response(body, { status: 200, headers: { 'Content-Type': 'text/event-stream' } })
}

let active: object | null
const fetchMock = vi.fn(async (url: string, _init?: RequestInit) => {
  const u = String(url)
  if (u.includes('/tutor/chat')) {
    return sse([{ type: 'tool', tool: 'invite_essay_studio', content: CARD, essay_prompt: 'Brutus and the conspiracy', exercise: 'refutation' }, { type: 'done' }])
  }
  if (u.includes('/tutor/voice')) return json({ configured: false, where: null, available: false })
  if (u.includes('/essay-studio/') && u.includes('/status')) {
    return json({ available: true, reason: null, persistence: 'saved', stage_band: 'logic',
      exercises: [{ id: 'narrative', label: 'Narrative' }, { id: 'refutation', label: 'Refutation' }], active })
  }
  if (u.includes('/essay-studio/') && _init?.method === 'POST') return json(DRAFT)
  if (u.includes('/essay-studio/')) return json(DRAFT)
  return new Response('{}', { status: 404 })
})
const chatCalls = () => fetchMock.mock.calls.filter(([u]) => String(u).includes('/tutor/chat'))
const sentContinue = () => chatCalls().some(([, i]) => String(i?.body ?? '').includes('[CONTINUE]'))

beforeEach(() => {
  i18n.changeLanguage('en')
  sessionStorage.clear()
  fetchMock.mockClear()
  vi.stubGlobal('fetch', fetchMock)
  resetVoiceGateForTests()
  active = null
  Element.prototype.scrollIntoView = vi.fn()
  act(() => {
    useSessionStore.getState().logout()
    useSessionStore.getState().setAuth('child-token', 'child')
    useSessionStore.getState().setSessionConfig(CONFIG)
    useSessionStore.getState().startSession()
  })
})
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); sessionStorage.clear() })

describe('the invite_essay_studio card', () => {
  it('renders the card and its buttons without opening the studio', async () => {
    render(<SocraticChat />)
    expect(await screen.findByRole('button', { name: 'Start an essay' })).toBeTruthy()
    expect(screen.getByText(/Was Brutus right to join the conspiracy/)).toBeTruthy()
    await act(async () => { await new Promise((r) => setTimeout(r, 30)) })
    expect(screen.queryByRole('dialog', { name: 'Essay Studio' })).toBeNull()
  })

  it('starts with the prompt and exercise from the chunk, not from the card text', async () => {
    render(<SocraticChat />)
    expect((await screen.findByRole('radio', { name: 'Refutation' }) as HTMLInputElement).checked).toBe(true)
    fireEvent.click(screen.getByRole('button', { name: 'Start an essay' }))
    expect(await screen.findByRole('dialog', { name: 'Essay Studio' })).toBeTruthy()
    const post = fetchMock.mock.calls.find(([u, i]) => String(u).includes('/essay-studio/') && i?.method === 'POST')!
    expect(JSON.parse(String(post[1]!.body))).toMatchObject({ prompt: 'Brutus and the conspiracy', exercise: 'refutation' })
  })

  it('sends no idle [CONTINUE] while the studio is open, and does once it is closed', async () => {
    active = { id: 'd1', title: 'Was Brutus right', exercise: 'refutation', stage: 'draft', status: 'active', word_count: 0, updated_at: 'now' }
    vi.useFakeTimers({ shouldAdvanceTime: true })
    render(<SocraticChat />)
    fireEvent.click(await screen.findByRole('button', { name: 'Continue writing' }))
    expect(await screen.findByRole('dialog', { name: 'Essay Studio' })).toBeTruthy()
    await act(async () => { await vi.advanceTimersByTimeAsync(65_000) })
    expect(sentContinue()).toBe(false)
    fireEvent.click(screen.getByRole('button', { name: 'Back to Bede' }))
    await act(async () => { await vi.advanceTimersByTimeAsync(65_000) })
    await waitFor(() => expect(sentContinue()).toBe(true))
  })

  it('a break closes the studio', async () => {
    active = { id: 'd1', title: 'Was Brutus right', exercise: 'refutation', stage: 'draft', status: 'active', word_count: 0, updated_at: 'now' }
    const { rerender } = render(<SocraticChat />)
    fireEvent.click(await screen.findByRole('button', { name: 'Continue writing' }))
    expect(await screen.findByRole('dialog', { name: 'Essay Studio' })).toBeTruthy()
    rerender(<SocraticChat breakActive />)
    expect(screen.queryByRole('dialog', { name: 'Essay Studio' })).toBeNull()
  })
})
