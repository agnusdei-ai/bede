/**
 * "Hear it again" in Orator's Studio is instant the second time (owner ruling
 * 2026-12-11: spoken lines are kept in the browser's memory for the session).
 * The studio's own button calls the real useTextToSpeech speak(), exactly as
 * SocraticChat wires it, and what reaches /api/tutor/speak is counted.
 */
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../i18n'
import en from '../i18n/locales/en.json'

vi.mock('../hooks/useHybridVoiceInput', () => ({
  useHybridVoiceInput: () => ({
    isListening: false, isTranscribing: false, interim: '', micError: null, clearMicError: () => {},
    isSupported: false, start: vi.fn(), startHold: vi.fn(), release: vi.fn(), stop: vi.fn(),
    prewarm: () => {}, cancelPrewarm: () => {},
  }),
}))

import OratorsStudio from './OratorsStudio'
import { householdOratorTransport } from '../services/oratorsStudioApi'
import { useTextToSpeech } from '../hooks/useTextToSpeech'

const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })
const SUMMARY = { id: 'scene.witches', title: 'When shall we three meet again', kind: 'scene', source: 's', lang: 'en',
  parts: ['First Witch', 'Second Witch'], checks: true, aids: true, lines: 2 }
const PASSAGE = { ...SUMMARY, note: '', turns: [
  { speaker: 'First Witch', lines: ['When shall we three meet again', 'In thunder, lightning, or in rain?'] },
  { speaker: 'Second Witch', lines: ["When the hurlyburly's done,"] },
] }
let speakRequests = 0
let clipsPlayed = 0

beforeEach(() => {
  i18n.changeLanguage('en')
  speakRequests = 0
  clipsPlayed = 0
  vi.stubGlobal('fetch', vi.fn(async (url: string) => {
    const u = String(url)
    if (u.includes('/tutor/voice')) return json({ configured: true, available: true })
    if (u.includes('/tutor/speak')) {
      speakRequests += 1
      return { status: 200, headers: new Headers({ 'X-TTS-Configured': 'True' }), blob: async () => new Blob(['x']) }
    }
    if (u.endsWith('/passages')) return json({ suggested: null, passages: [SUMMARY] })
    if (u.endsWith('/passages/scene.witches')) return json(PASSAGE)
    return new Response('{}', { status: 404 })
  }))
  let n = 0
  URL.createObjectURL = vi.fn(() => `blob:${++n}`)
  URL.revokeObjectURL = vi.fn()
  window.HTMLMediaElement.prototype.play = vi.fn(function (this: HTMLAudioElement) {
    // The clip ends as soon as it plays, so the next "hear again" can start.
    if (!this.src.startsWith('data:')) clipsPlayed += 1
    if (!this.src.startsWith('data:')) setTimeout(() => this.onended?.(new Event('ended')), 0)
    return Promise.resolve()
  })
  window.HTMLMediaElement.prototype.pause = vi.fn()
})
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

function Studio() {
  const { speak } = useTextToSpeech('sample-token')
  return <OratorsStudio token="t" transport={householdOratorTransport('t', 'Ada')} onClose={() => {}} onSpeak={speak} />
}

describe("Orator's Studio, hear it again", () => {
  it('asks the voice once however many times a turn is heard again', async () => {
    render(<Studio />)
    fireEvent.click(await screen.findByRole('button', { name: /When shall we three/ }))
    fireEvent.click(await screen.findByRole('button', { name: 'Second Witch' }))
    // Bede reads the First Witch on arrival.
    await waitFor(() => expect(clipsPlayed).toBe(1))
    for (let i = 0; i < 3; i++) {
      fireEvent.click(screen.getByRole('button', { name: en.oratorsStudio.hearAgain }))
      await waitFor(() => expect(clipsPlayed).toBe(i + 2))
    }
    expect(speakRequests).toBe(1)
  })
})
