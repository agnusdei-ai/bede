/**
 * The demo moves to the subject the visitor asked for.
 *
 * Owner report (2026-12-05), on agnusdei.ai/bede/: "Can you switch me to
 * math?" was answered "Let's switch subjects together", and the lesson
 * moved to Science, the next subject in order, because the switch could not
 * name a subject. The server now sends `next_subject` with
 * `subject_complete` (homeschool-api tests/test_subject_switch_and_day_notes.py);
 * these tests drive the real ChatScreen and read which subject the next
 * lesson opens in.
 */
import { createRef } from 'react'
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { StreamChunk, Subject } from './api'
import i18n from './i18n'

vi.mock('./useHybridVoiceInput', () => ({
  useHybridVoiceInput: () => ({
    isListening: false, isTranscribing: false, interim: '', micError: null, clearMicError: () => {},
    isSupported: true, start: vi.fn(), startHold: vi.fn(), release: () => {},
    stop: vi.fn(), prewarm: vi.fn(), cancelPrewarm: () => {},
  }),
}))

import { ChatScreen, subjectAfter } from './App'

type RunChat = Parameters<typeof ChatScreen>[0]['runChat']
const PLAN: Subject[] = ['morning_time', 'language_arts', 'science', 'mathematics']

let switchChunk: Partial<StreamChunk> = {}
const opened: Subject[] = []
const runChat: RunChat = async function* (subject, _h, message) {
  if (message === '[START]') opened.push(subject)
  if (message === 'Can you switch me to math?') {
    yield { type: 'subject_complete', reason: 'mastery', content: 'Let us go.', ...switchChunk } as StreamChunk
  } else {
    yield { type: 'text', content: `Reply to ${message}` } as StreamChunk
  }
  yield { type: 'done' } as StreamChunk
}

async function wait(ms: number) {
  await act(async () => { await vi.advanceTimersByTimeAsync(ms) })
}

async function askForMath() {
  render(
    <ChatScreen
      displayName="Norah" grade="3" subjects={PLAN} runChat={runChat}
      token="demo-token" code="ABC123" header={null}
      onFinishDemo={vi.fn()} onSessionInvalid={vi.fn()}
      sessionStateRef={createRef() as never} sessionStartedAt={Date.now()}
    />,
  )
  await screen.findByText(/Reply to \[START\]/)
  const box = screen.getAllByRole('textbox')[0]
  fireEvent.change(box, { target: { value: 'Can you switch me to math?' } })
  fireEvent.keyDown(box, { key: 'Enter' })
  await screen.findByText('Let us go.')
  await wait(4000)  // the move waits 2.5 s after the turn ends
}

beforeEach(() => {
  i18n.changeLanguage('en')
  sessionStorage.clear(); localStorage.clear()
  opened.length = 0
  Element.prototype.scrollIntoView = vi.fn()
  vi.stubGlobal('fetch', vi.fn(async () => new Response('{}', { status: 404 })))
  vi.useFakeTimers({ shouldAdvanceTime: true })
})
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); sessionStorage.clear(); localStorage.clear() })

describe('switching to the subject the visitor asked for', () => {
  // From Morning Time the next subject in order is Language Arts, so opening
  // Mathematics can only come from the subject Bede named.
  it('opens the subject Bede named, not the next one in order', async () => {
    switchChunk = { reason: 'child_asked', next_subject: 'mathematics' }
    await askForMath()
    await waitFor(() => expect(opened).toEqual(['morning_time', 'mathematics']))
  })

  it('control: with no subject named, it still opens the next one in order', async () => {
    switchChunk = {}
    await askForMath()
    await waitFor(() => expect(opened).toEqual(['morning_time', 'language_arts']))
  })
})

describe('subjectAfter', () => {
  it('uses a named subject only when it is in the session and not the current one', () => {
    expect(subjectAfter(PLAN, 'science', 'mathematics')).toBe('mathematics')
    expect(subjectAfter(PLAN, 'science', 'history')).toBe('mathematics')
    expect(subjectAfter(PLAN, 'morning_time', 'morning_time')).toBe('language_arts')
    expect(subjectAfter(PLAN, 'mathematics')).toBeUndefined()
  })
})
