/**
 * Bede moves to the subject the child asked for.
 *
 * Owner report (2026-12-05): the child asked "Can you switch me to math?",
 * Bede said "Let's switch subjects together", and the lesson moved to
 * Science, the next subject in order, because the switch could not name a
 * subject. The server now sends `next_subject` with `subject_complete`
 * (homeschool-api tests/test_subject_switch_and_day_notes.py); these tests
 * drive the real SocraticChat and store to prove the app goes there, and
 * still moves in order when Bede names nothing.
 */
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import i18n from '../i18n'
import { nextSubjectIndex, useSessionStore } from '../store/sessionStore'
import type { SessionConfig, Subject } from '../types'
import { resetVoiceGateForTests } from '../hooks/useTextToSpeech'

vi.mock('../hooks/useHybridVoiceInput', () => ({
  useHybridVoiceInput: () => ({
    isListening: false, isTranscribing: false, interim: '', micError: null, clearMicError: () => {},
    isSupported: true, start: vi.fn(), startHold: vi.fn(), release: () => {},
    stop: vi.fn(), prewarm: vi.fn(), cancelPrewarm: () => {},
  }),
}))

import SocraticChat from './SocraticChat'

const PLAN: Subject[] = ['morning_time', 'language_arts', 'science', 'mathematics']
const CONFIG = {
  student_name: 'Norah', grade: '3', grade_stage: '3-5', subjects: PLAN,
} as unknown as SessionConfig

let switchChunk: object = {}
const sse = (chunks: object[]) => new Response(
  chunks.map((c) => `data: ${JSON.stringify(c)}\n\n`).join(''),
  { status: 200, headers: { 'Content-Type': 'text/event-stream' } },
)
const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  const u = String(url)
  if (u.includes('/tutor/chat')) {
    const msg = JSON.parse(String(init?.body ?? '{}')).child_message as string
    if (msg === 'Can you switch me to math?') {
      // A real reply takes a moment; an instant one lets React batch the
      // turn's start and end together, which no real network does.
      await new Promise((r) => setTimeout(r, 300))
      return sse([{ type: 'subject_complete', content: 'Let us go.', ...switchChunk }, { type: 'done' }])
    }
    return sse([{ type: 'text', content: `Reply to ${msg}` }, { type: 'done' }])
  }
  if (u.includes('/tutor/voice')) {
    return new Response(JSON.stringify({ configured: false, where: null, available: false }),
      { status: 200, headers: { 'Content-Type': 'application/json' } })
  }
  return new Response('{}', { status: 404 })
})

async function wait(ms: number) {
  await act(async () => { await vi.advanceTimersByTimeAsync(ms) })
}

beforeEach(() => {
  i18n.changeLanguage('en')
  sessionStorage.clear(); localStorage.clear()
  fetchMock.mockClear()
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

async function askForMath() {
  render(<SocraticChat />)
  await screen.findByText(/Reply to \[START\]/)
  fireEvent.change(screen.getByRole('textbox'), { target: { value: 'Can you switch me to math?' } })
  fireEvent.keyDown(screen.getByRole('textbox'), { key: 'Enter' })
  await screen.findByText('Let us go.')
  await waitFor(() => expect(useSessionStore.getState().isStreaming).toBe(false))
  await wait(2000)  // the move waits 1.2 s after the turn ends
}

describe('switching to the subject the child asked for', () => {
  // In Morning Time the next subject in order is Language Arts, so landing
  // on Mathematics can only come from the subject Bede named.
  it('goes to the subject Bede named, not the next one in order', async () => {
    switchChunk = { reason: 'child_asked', next_subject: 'mathematics' }
    await askForMath()
    await waitFor(() => expect(useSessionStore.getState().currentSubject).toBe('mathematics'))
  })

  it('control: with no subject named, it still moves to the next one in order', async () => {
    switchChunk = { reason: 'mastery' }
    await askForMath()
    await waitFor(() => expect(useSessionStore.getState().currentSubject).toBe('language_arts'))
  })
})

describe('nextSubjectIndex', () => {
  it('uses a named subject only when it is in the plan, not current and not done', () => {
    expect(nextSubjectIndex(PLAN, 1, ['morning_time'], 'mathematics')).toBe(3)
    expect(nextSubjectIndex(PLAN, 1, ['morning_time'], 'history')).toBe(2)
    expect(nextSubjectIndex(PLAN, 1, ['morning_time'], 'language_arts')).toBe(2)
    expect(nextSubjectIndex(PLAN, 1, ['morning_time'], 'morning_time')).toBe(2)
  })

  it('after a jump ahead, the subjects it passed are still reached', () => {
    // Jumped from Language Arts to Mathematics; Science is still to do.
    expect(nextSubjectIndex(PLAN, 3, ['morning_time', 'language_arts'])).toBe(2)
    expect(nextSubjectIndex(PLAN, 2, ['morning_time', 'language_arts', 'mathematics'])).toBe(4)
  })
})

describe('the "moving to" line is in the reader\'s language', () => {
  it('names the next subject in Spanish in a Spanish lesson', async () => {
    await act(async () => { await i18n.changeLanguage('es') })
    act(() => useSessionStore.getState().nextSubject('science'))
    const last = useSessionStore.getState().displayMessages.at(-1)?.content
    expect(last).toBe(`✅ Pasamos a ${i18n.t('subjects.science')}`)
    expect(last).not.toMatch(/Moving to|Science/)
  })
})
