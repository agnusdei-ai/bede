/**
 * The "Listen to a free recording" link in the real SocraticChat: shown on Art
 * & Music only when the server returned a recording for this week's work, as a
 * plain new-tab link (no player, no frame, no autoplay), and nowhere else.
 */
import { act, cleanup, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import i18n from '../i18n'
import en from '../i18n/locales/en.json'
import { useSessionStore } from '../store/sessionStore'
import type { SessionConfig } from '../types'
import SocraticChat from './SocraticChat'
import { resetVoiceGateForTests } from '../hooks/useTextToSpeech'

const CONFIG = { student_name: 'Ada', grade: '4', grade_stage: '3-5', subjects: ['art_music', 'history'] } as unknown as SessionConfig
const RECORDING = {
  title: 'A free recording', performer: 'Sample Players', year: '2020',
  url: 'https://commons.wikimedia.org/wiki/File:Sample.ogg', host: 'commons.wikimedia.org',
  licence: 'CC BY 4.0', composer: 'Johann Sebastian Bach', work_title: 'Sample Suite', movement: 'Air',
}
let answer: unknown = { recording: RECORDING }

const fetchMock = vi.fn(async (url: string, _init?: RequestInit) => {
  const u = String(url)
  if (u.includes('/tutor/chat')) return new Response('data: {"type":"done"}\n\n', { status: 200, headers: { 'Content-Type': 'text/event-stream' } })
  if (u.includes('/tutor/voice')) return new Response(JSON.stringify({ configured: false, where: null }), { status: 200 })
  if (u.includes('/tutor/composer-recording')) return new Response(JSON.stringify(answer), { status: 200 })
  return new Response('{}', { status: 404 })
})

beforeEach(() => {
  i18n.changeLanguage('en')
  answer = { recording: RECORDING }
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

describe('Listen to a free recording', () => {
  it('shows a plain new-tab link, named for the work and the host, with no player', async () => {
    render(<SocraticChat />)
    const link = await screen.findByRole('link', { name: /Listen to a free recording of Sample Suite on commons\.wikimedia\.org/ })
    expect(link.getAttribute('href')).toBe(RECORDING.url)
    expect(link.getAttribute('target')).toBe('_blank')
    expect(link.getAttribute('rel')).toBe('noopener noreferrer')
    expect(link.textContent).toContain(en.composerRecording.link)
    expect(document.querySelector('audio, video, iframe, embed, object')).toBeNull()
    expect(document.querySelector('[autoplay]')).toBeNull()
    const asked = fetchMock.mock.calls.map(([u]) => String(u)).find((u) => u.includes('/tutor/composer-recording'))!
    expect(asked).toContain('grade=4')
    expect(asked).not.toContain('Ada')
  })

  it('shows nothing when the server has no recording to offer', async () => {
    answer = { recording: null }
    render(<SocraticChat />)
    await waitFor(() => expect(fetchMock.mock.calls.some(([u]) => String(u).includes('/tutor/composer-recording'))).toBe(true))
    await new Promise((r) => setTimeout(r, 30))
    expect(screen.queryByTestId('composer-recording')).toBeNull()
  })

  it('never shows a link that is not https', async () => {
    answer = { recording: { ...RECORDING, url: 'http://commons.wikimedia.org/wiki/File:Sample.ogg' } }
    render(<SocraticChat />)
    await new Promise((r) => setTimeout(r, 30))
    expect(screen.queryByTestId('composer-recording')).toBeNull()
  })

  it('is not asked for, or shown, on another subject', async () => {
    act(() => useSessionStore.getState().nextSubject())
    render(<SocraticChat />)
    await new Promise((r) => setTimeout(r, 30))
    expect(screen.queryByTestId('composer-recording')).toBeNull()
    expect(fetchMock.mock.calls.some(([u]) => String(u).includes('/tutor/composer-recording'))).toBe(false)
  })
})
