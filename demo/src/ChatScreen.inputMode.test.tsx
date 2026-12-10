/**
 * The demo chat hands each turn's input mode to the stream, as the app does
 * (SocraticChat.inputMode.test.tsx): typed in the box, said into the
 * microphone (held or Voice on), nothing for Bede's own opener.
 */
import { createRef } from 'react'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import en from './i18n/locales/en.json'
import type { StreamChunk } from './api'
import i18n from './i18n'

const voice = vi.hoisted(() => ({ opts: null as null | { onFinal: (t: string) => void } }))
vi.mock('./useHybridVoiceInput', () => ({
  useHybridVoiceInput: (opts: { onFinal: (t: string) => void }) => {
    voice.opts = opts
    return {
      isListening: false, isTranscribing: false, interim: '', micError: null, clearMicError: () => {},
      isSupported: true, start: () => {}, startHold: () => {}, release: () => {},
      stop: () => {}, prewarm: () => {}, cancelPrewarm: () => {},
    }
  },
}))

import { ChatScreen } from './App'

type RunChat = Parameters<typeof ChatScreen>[0]['runChat']
const sent: Array<[string, string | null | undefined]> = []
const runChat: RunChat = async function* (_s, _h, message, _d, _sig, _p, inputMode) {
  sent.push([message, inputMode])
  yield { type: 'text', content: `Reply to ${message}` } as StreamChunk
  yield { type: 'done' } as StreamChunk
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
}

beforeEach(() => {
  i18n.changeLanguage('en')
  sessionStorage.clear()
  localStorage.clear()
  sent.length = 0
  voice.opts = null
  Element.prototype.scrollIntoView = vi.fn()
  vi.stubGlobal('fetch', vi.fn(async () => new Response('{}', { status: 404 })))
})
afterEach(() => { cleanup(); vi.unstubAllGlobals(); sessionStorage.clear(); localStorage.clear() })

describe('each demo turn says how the visitor answered', () => {
  it("Bede's opener carries none", async () => {
    await opened()
    expect(sent[0][0]).toBe('[START]')
    expect(sent[0][1] ?? null).toBeNull()
  })

  it('typed is typed', async () => {
    await opened()
    const box = screen.getAllByRole('textbox')[0]
    fireEvent.change(box, { target: { value: 'seven' } })
    fireEvent.keyDown(box, { key: 'Enter' })
    await waitFor(() => expect(sent).toContainEqual(['seven', 'typed']))
  })

  it('a held voice answer, confirmed, is spoken', async () => {
    await opened()
    act(() => voice.opts!.onFinal('seven'))
    const review = (await screen.findByText('seven')).parentElement as HTMLElement
    fireEvent.click(within(review).getByRole('button', { name: en.chatScreen.voiceReviewSend }))
    await waitFor(() => expect(sent).toContainEqual(['seven', 'spoken']))
  })

  it('a Voice on answer is spoken', async () => {
    localStorage.setItem('bede-voice-mode', 'continuous')
    await opened()
    act(() => voice.opts!.onFinal('eight'))
    await waitFor(() => expect(sent).toContainEqual(['eight', 'spoken']))
  })
})
