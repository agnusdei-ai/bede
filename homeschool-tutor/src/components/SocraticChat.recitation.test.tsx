/**
 * The "Practice reciting" entry in the real SocraticChat: shown on Art &
 * Music, where Shakespeare recitation lives, and not on other subjects; it
 * opens the recitation screen, which speaks the passage in Bede's own voice.
 */
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import i18n from '../i18n'
import en from '../i18n/locales/en.json'
import { useSessionStore } from '../store/sessionStore'
import type { SessionConfig } from '../types'
import SocraticChat from './SocraticChat'
import { resetVoiceGateForTests } from '../hooks/useTextToSpeech'

const CONFIG = { student_name: 'Ada', grade: '4', grade_stage: '3-5', subjects: ['art_music', 'history'] } as unknown as SessionConfig
const PASSAGE = {
  id: 'greenwood', title: 'Under the greenwood tree', play: 'As You Like It', speaker: 'Amiens', act: 2, scene: 5,
  lines: 1, note: '', first_line: 2, last_line: 2, text: ['Under the greenwood tree'],
}

const fetchMock = vi.fn(async (url: string, _init?: RequestInit) => {
  const u = String(url)
  if (u.includes('/tutor/chat')) return new Response('data: {"type":"done"}\n\n', { status: 200, headers: { 'Content-Type': 'text/event-stream' } })
  if (u.includes('/tutor/voice')) return new Response(JSON.stringify({ configured: true, where: 'local', available: true }), { status: 200 })
  if (u.includes('/tutor/speak')) return new Response(null, { status: 204, headers: { 'X-TTS-Configured': 'True' } })
  if (u.includes('/recitation/Ada/passage')) return new Response(JSON.stringify(PASSAGE), { status: 200 })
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

describe('Practice reciting', () => {
  it('opens the recitation screen from Art & Music and speaks in Bede\'s voice', async () => {
    render(<SocraticChat />)
    const open = await screen.findByRole('button', { name: en.recitation.open })
    await waitFor(() => expect((open as HTMLButtonElement).disabled).toBe(false))
    fireEvent.click(open)
    expect(await screen.findByText('Under the greenwood tree', { selector: 'p' })).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: en.recitation.hear }))
    await waitFor(() => expect(fetchMock.mock.calls.some(([u, i]) =>
      String(u).includes('/tutor/speak') && JSON.parse(String((i as RequestInit).body)).text === 'Under the greenwood tree')).toBe(true))
  })

  it('is not offered on another subject', async () => {
    act(() => useSessionStore.getState().nextSubject())
    render(<SocraticChat />)
    await new Promise((r) => setTimeout(r, 30))
    expect(screen.queryByTestId('recitation-entry')).toBeNull()
  })
})
