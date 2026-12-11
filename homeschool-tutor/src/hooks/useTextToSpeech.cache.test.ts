/**
 * Spoken lines are kept in the browser's memory for the session (owner ruling
 * 2026-12-11), and the voice reads fewer pieces ahead while it is slow.
 *
 * Every test drives the real hook through its real speak() call and counts
 * what actually reaches /api/tutor/speak: the second time Bede says a line,
 * nothing does. Nothing is written to any storage; the cache goes at sign-out.
 */
import { act, renderHook, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { resetVoiceGateForTests, splitForSpeech, useTextToSpeech } from './useTextToSpeech'
import { resetVoiceSpeedForTests } from './useVoiceSpeed'
import { useSessionStore } from '../store/sessionStore'
import { speechCache, governor, SLOW_PIECE_MS } from '../utils/speechCache'

const LINE = 'Glory be to the Father, and to the Son, and to the Holy Spirit.'
let speakCalls: { text: string; token: string }[] = []
let status = 200
let plays: { src: string; el: HTMLAudioElement }[] = []

beforeEach(() => {
  localStorage.clear(); sessionStorage.clear()
  resetVoiceSpeedForTests(); resetVoiceGateForTests()
  speakCalls = []; plays = []; status = 200
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    if (String(url).includes('/tutor/voice')) return { ok: true, json: async () => ({ configured: true, available: true }) }
    speakCalls.push({ text: JSON.parse(String(init?.body)).text, token: String((init?.headers as Record<string, string>).Authorization) })
    if (init?.signal?.aborted) throw new DOMException('aborted', 'AbortError')
    return {
      status, headers: new Headers({ 'X-TTS-Configured': 'True' }),
      blob: async () => new Blob(['audio-of-' + speakCalls.length], { type: 'audio/aac' }),
    }
  }))
  let n = 0
  URL.createObjectURL = vi.fn(() => `blob:${++n}`)
  URL.revokeObjectURL = vi.fn()
  window.HTMLMediaElement.prototype.play = vi.fn(function (this: HTMLAudioElement) {
    if (!this.src.startsWith('data:')) plays.push({ src: this.src, el: this })
    return Promise.resolve()
  })
  window.HTMLMediaElement.prototype.pause = vi.fn()
})
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); localStorage.clear(); sessionStorage.clear() })

const endCurrent = () => act(() => { plays[plays.length - 1].el.onended?.(new Event('ended')) })
const settle = () => new Promise((r) => setTimeout(r, 30))

async function sayOnce(result: { current: ReturnType<typeof useTextToSpeech> }, text = LINE) {
  const before = plays.length
  act(() => { result.current.speak(text) })
  await waitFor(() => expect(plays.length).toBe(before + 1))
  endCurrent()
  await waitFor(() => expect(result.current.isSpeaking).toBe(false))
}

describe('a line said before is said again without asking the server', () => {
  it('asks once for a repeated line and plays it both times', async () => {
    const { result } = renderHook(() => useTextToSpeech('sample-token'))
    await sayOnce(result)
    await sayOnce(result)
    await sayOnce(result)
    expect(speakCalls.length).toBe(1)
    expect(plays.length).toBe(3)
  })

  it('a different line, or a changed speed, is asked for again', async () => {
    const { result } = renderHook(() => useTextToSpeech('sample-token'))
    await sayOnce(result)
    await sayOnce(result, 'A different line altogether.')
    expect(speakCalls.length).toBe(2)
    localStorage.setItem('bede-voice-speed', 'slow')
    await sayOnce(result)
    expect(speakCalls.length).toBe(3) // a new speed is a miss
    await sayOnce(result)
    expect(speakCalls.length).toBe(3) // and is then kept at that speed
  })

  it('never lets one sign-in hear another sign-in\'s audio', async () => {
    const a = renderHook(() => useTextToSpeech('token-a'))
    await sayOnce(a.result)
    const b = renderHook(() => useTextToSpeech('token-b'))
    await sayOnce(b.result)
    expect(speakCalls.map((c) => c.token)).toEqual(['Bearer token-a', 'Bearer token-b'])
  })

  it('does not keep a silent (204) or failed answer', async () => {
    const { result } = renderHook(() => useTextToSpeech('sample-token'))
    status = 204
    act(() => { result.current.speak(LINE) })
    await waitFor(() => expect(speakCalls.length).toBe(1))
    await settle()
    expect(speechCache.size).toBe(0)
    status = 200
    await sayOnce(result)
    expect(speakCalls.length).toBe(2) // asked again, and now kept
    expect(speechCache.size).toBe(1)
  })

  it('a kept line from a stopped turn never plays late', async () => {
    const { result } = renderHook(() => useTextToSpeech('sample-token'))
    await sayOnce(result)
    act(() => { result.current.speak(LINE); result.current.stop() })
    await settle()
    expect(plays.length).toBe(1) // only the first, real playing
    expect(speakCalls.length).toBe(1)
    await sayOnce(result) // and the next turn still plays it
    expect(plays.length).toBe(2)
  })

  it('goes at sign-out', async () => {
    const { result } = renderHook(() => useTextToSpeech('sample-token'))
    await sayOnce(result)
    expect(speechCache.size).toBe(1)
    act(() => { useSessionStore.getState().logout() })
    expect(speechCache.size).toBe(0)
    await sayOnce(result)
    expect(speakCalls.length).toBe(2)
  })

  it('writes nothing to any storage', async () => {
    const { result } = renderHook(() => useTextToSpeech('sample-token'))
    const setItem = vi.spyOn(Storage.prototype, 'setItem')
    await sayOnce(result)
    await sayOnce(result)
    expect(setItem).not.toHaveBeenCalled()
    expect(localStorage.length + sessionStorage.length).toBe(0)
  })
})

describe('the voice reads fewer pieces ahead while it is slow', () => {
  const REPLY = Array.from({ length: 10 }, (_, i) =>
    `Sentence number ${i + 1} tells the story of the sea, the ships, and the patient sailors who crossed it long ago.`).join(' ')

  it('goes from two ahead to one after a slow piece, and back after quick ones', async () => {
    const pieces = splitForSpeech(REPLY)
    expect(pieces.length).toBeGreaterThan(5)
    let now = 0
    vi.spyOn(performance, 'now').mockImplementation(() => now)
    const slowFirst = vi.fn(async (url: string, init?: RequestInit) => {
      if (String(url).includes('/tutor/voice')) return { ok: true, json: async () => ({ configured: true, available: true }) }
      const text = JSON.parse(String(init?.body)).text
      speakCalls.push({ text, token: '' })
      now += speakCalls.length === 1 ? SLOW_PIECE_MS + 500 : 100
      return { status: 200, headers: new Headers({ 'X-TTS-Configured': 'True' }), blob: async () => new Blob([text]) }
    })
    vi.stubGlobal('fetch', slowFirst)
    const { result } = renderHook(() => useTextToSpeech('sample-token'))
    act(() => { result.current.speak(REPLY) })
    await waitFor(() => expect(plays.length).toBe(1))
    expect(governor.ahead()).toBe(1)
    // One piece ahead of the one playing: pieces 0 and 1 asked for, not 2.
    await waitFor(() => expect(speakCalls.length).toBe(2))
    await settle()
    expect(speakCalls.length).toBe(2)
    for (let i = 1; i < 5; i++) {
      endCurrent()
      await waitFor(() => expect(plays.length).toBe(i + 1))
    }
    expect(governor.ahead()).toBe(2) // three quick pieces in a row
    expect(speakCalls.map((c) => c.text)).toEqual(pieces.slice(0, speakCalls.length)) // order unchanged
  })

  it('a piece that times out lowers it too, and a stop() does not', async () => {
    const { result } = renderHook(() => useTextToSpeech('sample-token'))
    status = 204
    act(() => { result.current.speak(LINE) })
    await waitFor(() => expect(speakCalls.length).toBe(1))
    await settle()
    expect(governor.ahead()).toBe(1)
    governor.reset()
    vi.stubGlobal('fetch', vi.fn((url: string, init?: RequestInit) => {
      if (String(url).includes('/tutor/voice')) return Promise.resolve({ ok: true, json: async () => ({ configured: true, available: true }) })
      return new Promise((_r, reject) => init!.signal!.addEventListener('abort', () => reject(new DOMException('a', 'AbortError'))))
    }))
    act(() => { result.current.speak('Another line to say.') })
    await settle()
    act(() => { result.current.stop() })
    await settle()
    expect(governor.ahead()).toBe(2)
  })
})
