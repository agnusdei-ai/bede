/**
 * The chat tells the server how the child answered on each turn
 * (TutorRequest.input_mode, utils/inputMode.ts), from what the app already
 * knows: typed in the box, said into the microphone (held or Voice on), or a
 * picture attached. Bede's own opener and text read out of an uploaded file
 * are none of these and send nothing. Drives the real SocraticChat and reads
 * the request bodies it actually sends.
 */
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import i18n from '../i18n'
import en from '../i18n/locales/en.json'
import { useSessionStore } from '../store/sessionStore'
import type { SessionConfig } from '../types'
import { resetVoiceGateForTests } from '../hooks/useTextToSpeech'

const voice = vi.hoisted(() => ({
  opts: null as null | { onFinal: (t: string) => void },
}))
vi.mock('../hooks/useHybridVoiceInput', () => ({
  useHybridVoiceInput: (opts: { onFinal: (t: string) => void }) => {
    voice.opts = opts
    return {
      isListening: false, isTranscribing: false, interim: '', micError: null, clearMicError: () => {},
      isSupported: true, start: () => {}, startHold: () => {}, release: () => {},
      stop: () => {}, prewarm: () => {}, cancelPrewarm: () => {},
    }
  },
}))

import SocraticChat from './SocraticChat'

const CONFIG = {
  student_name: 'Ada', grade: '4', grade_stage: '3-5', subjects: ['science'],
} as unknown as SessionConfig

function sse(chunks: object[]): Response {
  const body = chunks.map((c) => `data: ${JSON.stringify(c)}\n\n`).join('')
  return new Response(body, { status: 200, headers: { 'Content-Type': 'text/event-stream' } })
}

const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  const u = String(url)
  if (u.includes('/tutor/chat')) {
    const msg = JSON.parse(String(init?.body ?? '{}')).child_message as string
    return sse([{ type: 'text', content: `Reply to ${msg}` }, { type: 'done' }])
  }
  if (u.includes('/tutor/extract-narration')) {
    return new Response(JSON.stringify({ text: 'The fox ran home.' }), { status: 200 })
  }
  if (u.includes('/tutor/voice')) {
    return new Response(JSON.stringify({ configured: false, where: null, available: false }), { status: 200 })
  }
  return new Response('{}', { status: 404 })
})

/** (child_message, input_mode) for every turn sent, in order. */
const turns = () => fetchMock.mock.calls
  .filter(([u]) => String(u).includes('/tutor/chat'))
  .map(([, i]) => {
    const body = JSON.parse(String(i?.body ?? '{}'))
    return [body.child_message as string, body.input_mode as string | null]
  })

async function opened() {
  render(<SocraticChat />)
  await screen.findByText(/Reply to \[START\]/)
}

beforeEach(() => {
  i18n.changeLanguage('en')
  sessionStorage.clear()
  localStorage.clear()
  fetchMock.mockClear()
  voice.opts = null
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
afterEach(() => { cleanup(); vi.unstubAllGlobals(); sessionStorage.clear(); localStorage.clear() })

describe('each turn says how the child answered', () => {
  it("Bede's opener carries no mode", async () => {
    await opened()
    expect(turns()[0]).toEqual(['[START]', null])
  })

  it('typed in the box is typed', async () => {
    await opened()
    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'seven' } })
    fireEvent.keyDown(screen.getByRole('textbox'), { key: 'Enter' })
    await waitFor(() => expect(turns()).toContainEqual(['seven', 'typed']))
  })

  it('a held voice answer, confirmed, is spoken', async () => {
    await opened()
    act(() => voice.opts!.onFinal('seven'))
    // The review bubble's own Send (the chat box has a Send too).
    const review = (await screen.findByText('seven')).parentElement as HTMLElement
    fireEvent.click(within(review).getByRole('button', { name: en.chat.voiceReviewSend }))
    await waitFor(() => expect(turns()).toContainEqual(['seven', 'spoken']))
  })

  it('a Voice on answer, sent straight through, is spoken', async () => {
    localStorage.setItem('bede-voice-mode', 'continuous')
    await opened()
    act(() => voice.opts!.onFinal('eight'))
    await waitFor(() => expect(turns()).toContainEqual(['eight', 'spoken']))
  })

  it('a turn with a picture attached is drawn', async () => {
    await opened()
    const png = new File([new Uint8Array([137, 80, 78, 71])], 'page.png', { type: 'image/png' })
    fireEvent.change(screen.getByLabelText(en.chat.choosePhotoOrPdf), { target: { files: [png] } })
    const sendButton = screen.getByTitle(en.chat.sendMessage) as HTMLButtonElement
    await waitFor(() => expect(sendButton.disabled).toBe(false))
    fireEvent.click(sendButton)
    await waitFor(() => expect(turns().some(([msg, mode]) => (msg ?? '').includes('[✏️ Drawing]') && mode === 'drawn')).toBe(true))
  })

  it('text read out of an uploaded narration file is none of the three', async () => {
    await opened()
    const txt = new File(['The fox ran home.'], 'narration.txt', { type: 'text/plain' })
    const input = document.querySelector('input[accept=".txt,.pdf"]') as HTMLInputElement
    fireEvent.change(input, { target: { files: [txt] } })
    await waitFor(() => expect((screen.getByRole('textbox') as HTMLTextAreaElement).value).toBe('The fox ran home.'))
    fireEvent.keyDown(screen.getByRole('textbox'), { key: 'Enter' })
    await waitFor(() => expect(turns()).toContainEqual(['The fox ran home.', null]))
    // The next typed turn is typed again.
    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'and then' } })
    fireEvent.keyDown(screen.getByRole('textbox'), { key: 'Enter' })
    await waitFor(() => expect(turns()).toContainEqual(['and then', 'typed']))
  })
})
