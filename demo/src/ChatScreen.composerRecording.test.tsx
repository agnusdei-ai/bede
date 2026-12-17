/**
 * The demo's Art & Music lesson shows the same plain "Listen to a free
 * recording" link as the app, only when the server returned one, and parity
 * with the app's link component is byte for byte.
 */
import { createRef } from 'react'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

import { ChatScreen } from './App'
import type { StreamChunk } from './api'
import i18n from './i18n'

const RECORDING = {
  title: 'A free recording', performer: null, year: null,
  url: 'https://commons.wikimedia.org/wiki/File:Sample.ogg', host: 'commons.wikimedia.org',
  licence: 'public domain', composer: 'Johann Sebastian Bach', work_title: 'Sample Suite', movement: 'Air',
}
let answer: unknown = { recording: RECORDING }
const fetchMock = vi.fn(async (url: string) => {
  const u = String(url)
  if (u.includes('/tutor/composer-recording')) return new Response(JSON.stringify(answer), { status: 200 })
  if (u.includes('/tutor/voice')) return new Response(JSON.stringify({ configured: false }), { status: 200 })
  return new Response('{}', { status: 404 })
})

type RunChat = Parameters<typeof ChatScreen>[0]['runChat']
const runChat: RunChat = async function* () { yield { type: 'done' } as StreamChunk }

function screenFor(subject: 'art_music' | 'history') {
  return (
    <ChatScreen
      displayName="Sam" grade="4" subjects={[subject]} runChat={runChat}
      token="demo-token" code="ABC123" speakToken="demo-token" header={null}
      onFinishDemo={vi.fn()} onSessionInvalid={vi.fn()}
      sessionStateRef={createRef() as never} sessionStartedAt={Date.now()}
    />
  )
}

beforeEach(() => {
  i18n.changeLanguage('en')
  answer = { recording: RECORDING }
  fetchMock.mockClear()
  vi.stubGlobal('fetch', fetchMock)
  sessionStorage.clear(); localStorage.clear()
  Element.prototype.scrollIntoView = vi.fn()
})
afterEach(() => { cleanup(); vi.unstubAllGlobals(); sessionStorage.clear(); localStorage.clear() })

describe('the demo\'s free recording link', () => {
  it('is a plain new-tab link on Art & Music', async () => {
    render(screenFor('art_music'))
    const link = await screen.findByRole('link', { name: /Listen to a free recording of Sample Suite on commons\.wikimedia\.org/ })
    expect(link.getAttribute('target')).toBe('_blank')
    expect(link.getAttribute('rel')).toBe('noopener noreferrer')
    expect(document.querySelector('audio, video, iframe, embed, object')).toBeNull()
  })

  it('shows nothing without a recording, and nothing on another subject', async () => {
    answer = { recording: null }
    render(screenFor('art_music'))
    await waitFor(() => expect(fetchMock.mock.calls.some(([u]) => String(u).includes('/tutor/composer-recording'))).toBe(true))
    expect(screen.queryByTestId('composer-recording')).toBeNull()
    cleanup()
    answer = { recording: RECORDING }
    fetchMock.mockClear()
    render(screenFor('history'))
    await new Promise((r) => setTimeout(r, 30))
    expect(screen.queryByTestId('composer-recording')).toBeNull()
    expect(fetchMock.mock.calls.some(([u]) => String(u).includes('/tutor/composer-recording'))).toBe(false)
  })

  it('carries the app\'s link component byte for byte', () => {
    const here = readFileSync(join(__dirname, 'ComposerRecordingLink.tsx'), 'utf8')
    const app = readFileSync(join(__dirname, '..', '..', 'homeschool-tutor', 'src', 'components', 'ComposerRecordingLink.tsx'), 'utf8')
    expect(here).toBe(app)
  })
})
