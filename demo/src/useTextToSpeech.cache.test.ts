/**
 * The demo keeps Bede's spoken lines in memory for the session only, and
 * reads fewer pieces ahead while the voice is slow (speechCache.ts, the same
 * file the app has; speechCache.test.ts checks the two agree). Driven through
 * the real hook and the real speakViaBackend.
 */
import { act, renderHook, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { useTextToSpeech } from './useTextToSpeech'
import { clearSpeechCache, governor, speechCache, SLOW_PIECE_MS } from './speechCache'

const LINE = 'Glory be to the Father, and to the Son, and to the Holy Spirit.'
let calls: string[] = []
let status = 200
let plays: HTMLAudioElement[] = []

beforeEach(() => {
  localStorage.clear(); sessionStorage.clear()
  calls = []; plays = []; status = 200
  vi.stubGlobal('fetch', vi.fn(async (_u: string, init?: RequestInit) => {
    calls.push(JSON.parse(String(init?.body)).text)
    return { status, headers: new Headers({ 'X-TTS-Configured': 'True' }), blob: async () => new Blob(['a' + calls.length]) }
  }))
  let n = 0
  URL.createObjectURL = vi.fn(() => `blob:${++n}`)
  URL.revokeObjectURL = vi.fn()
  window.HTMLMediaElement.prototype.play = vi.fn(function (this: HTMLAudioElement) {
    if (!this.src.startsWith('data:')) plays.push(this)
    return Promise.resolve()
  })
  window.HTMLMediaElement.prototype.pause = vi.fn()
})
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks() })

async function say(r: { current: ReturnType<typeof useTextToSpeech> }, text = LINE) {
  const before = plays.length
  act(() => { void r.current.speak(text) })
  await waitFor(() => expect(plays.length).toBe(before + 1))
  act(() => { plays[plays.length - 1].onended?.(new Event('ended')) })
  await waitFor(() => expect(r.current.isSpeaking).toBe(false))
}

describe("the demo's session speech cache", () => {
  it('asks once for a repeated line, again for another sign-in or speed, and not at all after sign-out clears it', async () => {
    const { result } = renderHook(() => useTextToSpeech('code-a'))
    await say(result); await say(result)
    expect(calls.length).toBe(1)
    const b = renderHook(() => useTextToSpeech('code-b'))
    await say(b.result)
    expect(calls.length).toBe(2)
    localStorage.setItem('bede-voice-speed', 'slow')
    await say(result)
    expect(calls.length).toBe(3)
    clearSpeechCache()
    await say(result)
    expect(calls.length).toBe(4)
  })

  it('keeps nothing silent, and writes to no storage', async () => {
    const { result } = renderHook(() => useTextToSpeech('code-a'))
    status = 204
    act(() => { void result.current.speak(LINE) })
    await waitFor(() => expect(calls.length).toBe(1))
    await new Promise((r) => setTimeout(r, 30))
    expect(speechCache.size).toBe(0)
    status = 200
    const setItem = vi.spyOn(Storage.prototype, 'setItem')
    await say(result)
    expect(setItem).not.toHaveBeenCalled()
  })

  it('reads one piece ahead after a slow piece', async () => {
    let now = 0
    vi.spyOn(performance, 'now').mockImplementation(() => now)
    vi.stubGlobal('fetch', vi.fn(async (_u: string, init?: RequestInit) => {
      calls.push(JSON.parse(String(init?.body)).text)
      now += SLOW_PIECE_MS + 1
      return { status: 200, headers: new Headers({ 'X-TTS-Configured': 'True' }), blob: async () => new Blob(['x']) }
    }))
    const reply = Array.from({ length: 10 }, (_, i) => `Sentence number ${i + 1} tells the story of the sea and the ships and the sailors.`).join(' ')
    const { result } = renderHook(() => useTextToSpeech('code-a'))
    act(() => { void result.current.speak(reply) })
    await waitFor(() => expect(plays.length).toBe(1))
    await new Promise((r) => setTimeout(r, 30))
    expect(governor.ahead()).toBeLessThan(2)
    expect(calls.length).toBeLessThanOrEqual(2) // the playing piece and at most one ahead
  })
})
