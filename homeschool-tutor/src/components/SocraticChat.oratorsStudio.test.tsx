/**
 * Orator's Studio in the real SocraticChat: Bede's card shows a button that
 * opens the studio (never the card arriving on its own), the header's
 * store flag opens the same screen, and in a scene Bede reads the other part
 * through /tutor/speak, Bede's own voice.
 */
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import i18n from '../i18n'
import en from '../i18n/locales/en.json'
import { useSessionStore } from '../store/sessionStore'
import type { SessionConfig } from '../types'
import SocraticChat from './SocraticChat'
import { resetVoiceGateForTests } from '../hooks/useTextToSpeech'

const CONFIG = { student_name: 'Ada', grade: '7', grade_stage: '6-8', subjects: ['art_music', 'language_arts'] } as unknown as SessionConfig
const CARD = "\u{1F3AD} *Orator's Studio* — Choose a passage, learn it by heart, and say it aloud."
const LIBRARY = { suggested: null, passages: [{ id: 'scene.casting', title: 'Is all our company here?', source: 'A Midsummer Night\'s Dream, Act 1, Scene 2', kind: 'scene', lang: 'en', parts: ['Quince', 'Bottom'], checks: true, lines: 2 }] }
const SCENE = { ...LIBRARY.passages[0], note: '', turns: [{ speaker: 'Quince', lines: ['Is all our company here?'] }, { speaker: 'Bottom', lines: ['You were best to call them generally, man by man,'] }] }

let chat = `data: ${JSON.stringify({ type: 'tool', tool: 'invite_orators_studio', content: CARD })}\n\ndata: {"type":"done"}\n\n`
const fetchMock = vi.fn(async (url: string, _init?: RequestInit) => {
  const u = String(url)
  if (u.includes('/tutor/chat')) return new Response(chat, { status: 200, headers: { 'Content-Type': 'text/event-stream' } })
  if (u.includes('/tutor/voice')) return new Response(JSON.stringify({ configured: true, where: 'cloud', available: true }), { status: 200 })
  if (u.includes('/tutor/speak')) return new Response(null, { status: 204, headers: { 'X-TTS-Configured': 'True' } })
  if (u.endsWith('/orators-studio/Ada/passages')) return new Response(JSON.stringify(LIBRARY), { status: 200 })
  if (u.endsWith('/orators-studio/Ada/passages/scene.casting')) return new Response(JSON.stringify(SCENE), { status: 200 })
  return new Response('{}', { status: 404 })
})

beforeEach(() => {
  i18n.changeLanguage('en')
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

describe("Orator's Studio in the chat", () => {
  it("opens from Bede's card, and Bede reads the other part in Bede's own voice", async () => {
    render(<SocraticChat />)
    const open = await screen.findByRole('button', { name: en.oratorsStudio.open })
    expect(screen.queryByRole('dialog', { name: en.oratorsStudio.title })).toBeNull()
    await waitFor(() => expect(useSessionStore.getState().isStreaming).toBe(false))
    fireEvent.click(screen.getByRole('button', { name: en.oratorsStudio.open }))
    expect(open).toBeTruthy()
    expect(await screen.findByRole('dialog', { name: en.oratorsStudio.title })).toBeTruthy()
    fireEvent.click(await screen.findByRole('button', { name: /Is all our company here/ }))
    fireEvent.click(await screen.findByRole('button', { name: 'Bottom' }))
    await waitFor(() => expect(fetchMock.mock.calls.some(([u, i]) =>
      String(u).includes('/tutor/speak') && JSON.parse(String((i as RequestInit).body)).text === 'Is all our company here?')).toBe(true))
    fireEvent.click(screen.getByRole('button', { name: en.oratorsStudio.backToBede }))
    expect(useSessionStore.getState().oratorsStudioOpen).toBe(false)
  })

  it('a button in Art & Music and Language Arts opens it too, from grade 3', async () => {
    chat = 'data: {"type":"done"}\n\n'
    render(<SocraticChat />)
    const entry = await screen.findByTestId('orator-lesson-entry')
    await waitFor(() => expect((entry as HTMLButtonElement).disabled).toBe(false))
    fireEvent.click(entry)
    expect(await screen.findByRole('dialog', { name: en.oratorsStudio.title })).toBeTruthy()
    cleanup()
    act(() => {
      useSessionStore.getState().setOratorsStudioOpen(false)
      useSessionStore.getState().nextSubject()
    })
    expect(useSessionStore.getState().currentSubject).toBe('language_arts')
    render(<SocraticChat />)
    expect(await screen.findByTestId('orator-lesson-entry')).toBeTruthy()
    cleanup()
    act(() => {
      useSessionStore.getState().setSessionConfig({ ...CONFIG, grade: '2', grade_stage: 'K-2' } as SessionConfig)
      useSessionStore.getState().startSession()
    })
    render(<SocraticChat />)
    await screen.findByTestId('recitation-entry')
    expect(screen.queryByTestId('orator-lesson-entry')).toBeNull()
  })

  it('the header flag opens the same studio, and a break closes it', async () => {
    chat = 'data: {"type":"done"}\n\n'
    render(<SocraticChat />)
    act(() => useSessionStore.getState().setOratorsStudioOpen(true))
    expect(await screen.findByRole('dialog', { name: en.oratorsStudio.title })).toBeTruthy()
    cleanup()
    render(<SocraticChat breakActive />)
    await waitFor(() => expect(useSessionStore.getState().oratorsStudioOpen).toBe(false))
  })
})
